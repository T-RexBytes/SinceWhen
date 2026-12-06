"""A2 Gatekeeper (T-M1-09, FR-SRC-04, FR-SRC-05, docs/blocks/a2-gatekeeper.md).

Rules only: the `gate_unsure` AI job is the M1 stub that keeps every unsure item, or a fake passed
in by the test. No network: items come from `fixtures/rules/exclusions.json` (one case per
exclusion) and are built in the test; similarity uses the `FakeEmbedder`.
"""

import io
import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from ai_stubs import NullRouter

from pipeline.agents import a2_gatekeeper
from pipeline.agents.a2_gatekeeper import GateResult, gate, keep_unsure, run
from pipeline.clock import FrozenClock
from pipeline.config import load_config
from pipeline.context import RunContext
from pipeline.errors import ConfigError, DeadlineReached, ProviderError, QuotaExhausted
from pipeline.fetch import normalise_url
from pipeline.local_models import MODEL_CACHE_ENV
from pipeline.local_models.fakes import FakeEmbedder
from pipeline.rules.independence import compile_wire_credits, independent_count, places_found
from pipeline.schemas import Item, Registry
from pipeline.stores import Stores

ROOT = Path(__file__).resolve().parent.parent
CONFIG = load_config()
CASES: list[dict[str, Any]] = json.loads(
    (ROOT / "fixtures" / "rules" / "exclusions.json").read_text(encoding="utf-8")
)["cases"]
REGISTRY = Registry.model_validate_json(
    (ROOT / "fixtures" / "collector" / "registry.json").read_text(encoding="utf-8")
)
_BY_ID = {s.id: s for s in REGISTRY.sources}
# Outlets the fixture registry does not have: a wire and a newspaper that republishes it.
REGISTRY = REGISTRY.model_copy(
    update={
        "sources": [
            *REGISTRY.sources,
            _BY_ID["wire"].model_copy(update={"id": "reuters", "owner_group": "thomson-reuters"}),
            _BY_ID["specialist"].model_copy(update={"id": "cnbc", "owner_group": "cnbc"}),
        ]
    }
)
EVIDENCE_OWNERS = frozenset(s.owner_group for s in REGISTRY.sources if s.role == "evidence")
CREDITS = compile_wire_credits(CONFIG.grouping.wire_credits)
KEY = "2026-12-04-daily"
NOW = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
T0 = datetime(2026, 12, 3, 20, 0, tzinfo=UTC)
# The source each fixture role is read from.
SOURCE_FOR_ROLE = {"evidence": "specialist", "discovery": "hn"}


def make_ctx(*, no_ai: bool = False, clock: FrozenClock | None = None, stores: Any = None) -> Any:
    """A context for the step; `.log_stream` holds its JSON log lines."""
    stream = io.StringIO()
    ctx = RunContext.create(
        KEY,
        config=CONFIG,
        stores=stores if stores is not None else object(),
        ai=NullRouter(),
        clock=clock if clock is not None else FrozenClock(NOW),
        environ={},
        log_stream=stream,
        log_level="debug",
        no_ai=no_ai,
    )
    object.__setattr__(ctx, "log_stream", stream)  # for the assertions on log lines
    return ctx


def make_item(
    url: str,
    *,
    source: str = "specialist",
    headline: str = "Acme releases the Atlas 2 language model",
    excerpt: str = "",
    labels: Sequence[str] = (),
    minutes: int = 0,
    kept: bool = True,
    drop_reason: str | None = None,
) -> Item:
    from pipeline.agents.a1_collector import _item_id  # the A1 rule for Item IDs (TRD §3.5)

    src = next(s for s in REGISTRY.sources if s.id == source)
    normalised = normalise_url(url, CONFIG.fetch.tracking_params)
    return Item(
        id=_item_id(normalised),
        source_id=src.id,
        role=src.role,
        url=normalised,
        headline=headline,
        excerpt=excerpt,
        published_at=T0 + timedelta(minutes=minutes),
        owner_group=src.owner_group,
        republished_of=None,
        kept=kept,
        drop_reason=drop_reason,
        section_hints=list(src.sections),
        labels=list(labels),
    )


def do_gate(
    items: Sequence[Item],
    *,
    ctx: Any = None,
    unsure_gate: a2_gatekeeper.UnsureGate = keep_unsure,
    registry: Registry = REGISTRY,
) -> GateResult:
    return gate(
        ctx if ctx is not None else make_ctx(),
        items,
        registry,
        embedder=FakeEmbedder(),
        unsure_gate=unsure_gate,
    )


def by_id(result: GateResult) -> dict[str, Item]:
    return {item.id: item for item in result.items}


def case_item(case: dict[str, Any]) -> Item:
    return make_item(
        case["url"],
        source=SOURCE_FOR_ROLE[case["role"]],
        headline=case["headline"],
        labels=case["labels"],
    )


# ---- Exclusions: every fixture (FR-SRC-04) ---------------------------------------------------


def test_every_exclusion_fixture_is_dropped_with_its_reason() -> None:
    drops = [c for c in CASES if c["expect"] == "drop"]
    assert len(drops) >= 30
    items = [case_item(c) for c in drops]
    assert len({i.id for i in items}) == len(items)
    result = do_gate(items)
    got = by_id(result)
    for case, item in zip(drops, items, strict=True):
        assert not got[item.id].kept, case["name"]
        assert got[item.id].drop_reason == case["reason"], case["name"]


def test_near_misses_are_kept() -> None:
    keeps = [c for c in CASES if c["expect"] == "keep"]
    result = do_gate([case_item(c) for c in keeps])
    assert [i.kept for i in result.items] == [True] * len(keeps)
    assert all(i.drop_reason is None for i in result.items)


@pytest.mark.parametrize(
    ("headline", "path", "labels", "reason"),
    [
        (
            "The best deals on keyboards",
            "keyboards",
            (),
            "unsure_no_ai:headline_clickbait:best deals",
        ),
        (
            "This graphics card is 25% off today",
            "graphics-card",
            (),
            "unsure_no_ai:headline_listicle",
        ),
        (
            "Laptop review: excellent battery life",
            "laptop",
            (),
            "unsure_no_ai:headline_clickbait:review:",
        ),
        ("Save on a new monitor", "deals/monitor", (), "url_pattern:/deals/"),
        (
            "Testing the latest processors",
            "benchmarks",
            ("Product Reviews",),
            "label:product reviews",
        ),
        ("Regulator reviews chip export rules", "export-rules", (), None),
        ("Chip shipments rise by 25% in October", "shipments", (), None),
    ],
)
def test_deal_and_product_review_signals_at_the_gate(
    headline: str, path: str, labels: tuple[str, ...], reason: str | None
) -> None:
    item = make_item(f"https://tech.example.org/{path}", headline=headline, labels=labels)
    (gated,) = do_gate([item], ctx=make_ctx(no_ai=True)).items
    assert gated.kept is (reason is None)
    assert gated.drop_reason == reason


def test_unsure_items_are_kept_by_the_stub() -> None:
    unsure = [c for c in CASES if c["expect"] == "unsure"]
    items = [case_item(c) for c in unsure]
    result = do_gate(items)
    assert all(i.kept and i.drop_reason is None for i in result.items)
    assert result.unsure == len(unsure)
    assert result.ai_calls == 1


def test_whole_fixture_in_one_run() -> None:
    items = [case_item(c) for c in CASES]
    result = do_gate(items)
    got = by_id(result)
    for case, item in zip(CASES, items, strict=True):
        assert got[item.id].kept == (case["expect"] != "drop"), case["name"]
    counts = result.counts()
    expected_drops = sum(1 for c in CASES if c["expect"] == "drop")
    assert counts["items_in"] == len(CASES)
    assert counts["dropped"] == expected_drops
    assert counts["kept"] == len(CASES) - expected_drops
    assert counts["unsure"] == sum(1 for c in CASES if c["expect"] == "unsure")
    assert sum(result.drops().values()) == expected_drops


def test_discovery_items_skip_the_evidence_only_rules() -> None:
    hn = make_item(
        "https://blog.example-company.com/opinion/atlas-2",
        source="hn",
        headline="Introducing Atlas 2",
        labels=["Opinion", "Analysis"],
    )
    result = do_gate([hn])
    kept = result.items[0]
    assert kept.kept
    assert kept.drop_reason is None
    assert kept.role == "discovery"  # a role never changes
    # The same URL and labels from an evidence source are dropped.
    evidence = make_item(hn.url, headline="Introducing Atlas 2", labels=["Opinion"])
    assert do_gate([evidence]).items[0].drop_reason == "url_pattern:/opinion/"


def test_discovery_items_still_get_the_headline_rules() -> None:
    hn = make_item(
        "https://news.example.org/a1",
        source="hn",
        headline="10 things you won't believe about Atlas 2",
    )
    assert (
        do_gate([hn]).items[0].drop_reason
        == "headline_listicle+headline_clickbait:you won't believe"
    )


# ---- Unsure items and the AI job (step 4) ----------------------------------------------------


def unsure_item(n: int) -> Item:
    return make_item(f"https://news.example.org/story-{n}", headline=f"Is Atlas {n} any good?")


def test_unsure_dropped_when_ai_is_off() -> None:
    item = unsure_item(1)
    calls: list[int] = []

    def never(ctx: RunContext, batch: Sequence[Item]) -> Mapping[str, str]:
        calls.append(len(batch))
        return {}

    result = do_gate([item], ctx=make_ctx(no_ai=True), unsure_gate=never)
    assert result.items[0].drop_reason == "unsure_no_ai:headline_question"
    assert calls == []
    assert result.ai_calls == 0
    assert result.unsure == 1


@pytest.mark.parametrize("error", [QuotaExhausted("none left"), ProviderError("500")])
def test_unsure_dropped_when_ai_is_unavailable(error: Exception) -> None:
    def broken(ctx: RunContext, batch: Sequence[Item]) -> Mapping[str, str]:
        raise error

    ctx = make_ctx()
    result = do_gate([unsure_item(1), unsure_item(2)], ctx=ctx, unsure_gate=broken)
    assert [i.drop_reason for i in result.items] == ["unsure_no_ai:headline_question"] * 2
    assert result.ai_calls == 1  # attempted, so counted
    assert "gate.ai_unavailable" in ctx.log_stream.getvalue()


def test_unsure_follows_the_ai_answer() -> None:
    news, opinion, silent = unsure_item(1), unsure_item(2), unsure_item(3)

    def judge(ctx: RunContext, batch: Sequence[Item]) -> Mapping[str, str]:
        return {news.id: "news", opinion.id: "opinion"}  # nothing for `silent`

    result = do_gate([news, opinion, silent], unsure_gate=judge)
    got = by_id(result)
    assert got[news.id].kept
    assert got[opinion.id].drop_reason == "gate_unsure:opinion"
    assert got[silent.id].drop_reason == "unsure_no_ai:headline_question"
    assert result.ai_calls == 1


def test_ai_never_overrides_a_rules_drop_or_keep() -> None:
    dropped = make_item("https://news.example.org/opinion/x", headline="Why Atlas 2 matters")
    kept = make_item("https://news.example.org/n/y", headline="Acme ships Atlas 2")
    asked: list[str] = []

    def always_news(ctx: RunContext, batch: Sequence[Item]) -> Mapping[str, str]:
        asked.extend(i.id for i in batch)
        return {i.id: "news" for i in batch}

    result = do_gate([dropped, kept], unsure_gate=always_news)
    assert asked == []
    assert [i.kept for i in result.items] == [False, True]
    assert result.ai_calls == 0


def test_unsure_items_are_batched_by_config() -> None:
    size = CONFIG.exclusions.unsure_batch_size
    assert size == 25
    items = [unsure_item(n) for n in range(2 * size + 10)]
    sizes: list[int] = []

    def record(ctx: RunContext, batch: Sequence[Item]) -> Mapping[str, str]:
        sizes.append(len(batch))
        return keep_unsure(ctx, batch)

    result = do_gate(items, unsure_gate=record)
    assert sizes == [size, size, 10]
    assert result.ai_calls == 3
    assert all(i.kept for i in result.items)


def test_quota_running_out_mid_run_drops_only_the_rest() -> None:
    size = CONFIG.exclusions.unsure_batch_size
    items = [unsure_item(n) for n in range(size + 5)]
    calls: list[int] = []

    def once(ctx: RunContext, batch: Sequence[Item]) -> Mapping[str, str]:
        calls.append(len(batch))
        if len(calls) > 1:
            raise QuotaExhausted("used up")
        return keep_unsure(ctx, batch)

    result = do_gate(items, unsure_gate=once)
    assert calls == [size, 5]
    assert result.ai_calls == 2
    assert sum(i.kept for i in result.items) == size
    assert result.drops() == {"unsure_no_ai:headline_question": 5}


def test_an_expired_deadline_stops_a2_before_any_work() -> None:
    clock = FrozenClock(NOW)
    ctx = make_ctx(clock=clock).for_step("a2_gatekeeper", timedelta(minutes=3))
    clock.advance(timedelta(minutes=4))
    calls: list[int] = []

    def record(ctx: RunContext, batch: Sequence[Item]) -> Mapping[str, str]:
        calls.append(len(batch))
        return keep_unsure(ctx, batch)

    # TRD §5: DeadlineReached ends the step and the Orchestrator moves on.
    with pytest.raises(DeadlineReached):
        do_gate([unsure_item(1)], ctx=ctx, unsure_gate=record)
    assert calls == []


def test_the_deadline_applies_to_a_context_from_another_step() -> None:
    clock = FrozenClock(NOW)
    ctx = make_ctx(clock=clock)  # not yet an a2_gatekeeper step
    clock.advance(timedelta(hours=3))  # past the edition cutoff
    with pytest.raises(DeadlineReached):
        do_gate([unsure_item(1)], ctx=ctx)
    with pytest.raises(DeadlineReached):
        run(ctx, [])


def test_the_deadline_is_checked_before_each_batch() -> None:
    clock = FrozenClock(NOW)
    ctx = make_ctx(clock=clock).for_step("a2_gatekeeper", timedelta(minutes=3))
    size = CONFIG.exclusions.unsure_batch_size
    calls: list[int] = []

    def slow(ctx: RunContext, batch: Sequence[Item]) -> Mapping[str, str]:
        calls.append(len(batch))
        clock.advance(timedelta(minutes=4))
        return keep_unsure(ctx, batch)

    with pytest.raises(DeadlineReached):
        do_gate([unsure_item(n) for n in range(size + 1)], ctx=ctx, unsure_gate=slow)
    assert calls == [size]


def test_the_deadline_is_checked_before_copy_detection() -> None:
    clock = FrozenClock(NOW)
    ctx = make_ctx(clock=clock).for_step("a2_gatekeeper", timedelta(minutes=3))

    def slow(ctx: RunContext, batch: Sequence[Item]) -> Mapping[str, str]:
        clock.advance(timedelta(minutes=4))
        return keep_unsure(ctx, batch)

    with pytest.raises(DeadlineReached):
        do_gate([unsure_item(1)], ctx=ctx, unsure_gate=slow)


def test_the_deadline_is_checked_before_embedding() -> None:
    clock = FrozenClock(NOW)
    ctx = make_ctx(clock=clock).for_step("a2_gatekeeper", timedelta(minutes=3))

    class SlowEmbedder(FakeEmbedder):
        def embed(self, texts: Sequence[str]) -> Any:
            raise AssertionError("must not embed after the deadline")

    first = make_item("https://a.example.org/1", minutes=0)
    second = make_item("https://a.example.org/2", source="hn", minutes=1)
    clock.advance(timedelta(minutes=4))
    sim = a2_gatekeeper._EmbeddingSimilarity([first, second], SlowEmbedder(), ctx)
    with pytest.raises(DeadlineReached):
        sim(first, second)


def test_unsure_items_over_the_cap_are_dropped() -> None:
    cap = CONFIG.exclusions.max_unsure_per_run
    items = [unsure_item(n) for n in range(cap + 3)]
    asked: list[str] = []

    def record(ctx: RunContext, batch: Sequence[Item]) -> Mapping[str, str]:
        asked.extend(i.id for i in batch)
        return keep_unsure(ctx, batch)

    result = do_gate(items, unsure_gate=record)
    assert asked == [i.id for i in items[:cap]]
    assert [i.kept for i in result.items] == [True] * cap + [False] * 3
    assert {i.drop_reason for i in result.items[cap:]} == {"unsure_over_cap"}
    assert result.drops() == {"unsure_over_cap": 3}
    assert result.unsure == cap + 3
    assert result.ai_calls == -(-cap // CONFIG.exclusions.unsure_batch_size)


def test_the_cap_does_not_hide_the_no_ai_reason() -> None:
    cap = CONFIG.exclusions.max_unsure_per_run
    result = do_gate([unsure_item(n) for n in range(cap + 1)], ctx=make_ctx(no_ai=True))
    assert result.drops() == {"unsure_no_ai:headline_question": cap + 1}


def test_keep_unsure_says_news_for_every_item() -> None:
    items = [unsure_item(1), unsure_item(2)]
    assert keep_unsure(make_ctx(), items) == {i.id: "news" for i in items}


# ---- Registry and duplicates (steps 1 and 2) -------------------------------------------------


def test_source_not_in_registry_is_dropped() -> None:
    gone = make_item("https://old.example.org/a", source="down")
    smaller = REGISTRY.model_copy(
        update={"sources": [s for s in REGISTRY.sources if s.id != "down"]}
    )
    result = do_gate([gone, make_item("https://ok.example.org/b")], registry=smaller)
    assert result.items[0].drop_reason == "not_in_registry"
    assert result.items[1].kept


def test_duplicate_urls_keep_the_earliest_and_remove_the_rest() -> None:
    url = "https://www.example-news.com/tech/atlas-2"
    hn = make_item(url, source="hn", headline="Atlas 2 is out", minutes=10)
    evidence = make_item(url, headline="Acme releases Atlas 2", minutes=30)
    other = make_item("https://www.example-news.com/tech/other", minutes=20)
    assert hn.id == evidence.id
    result = do_gate([evidence, other, hn])
    assert [(i.source_id, i.url) for i in result.items] == [
        (other.source_id, other.url),
        ("hn", url),
    ]
    assert len({i.id for i in result.items}) == len(result.items)
    assert result.duplicates == 1
    assert result.drops() == {"duplicate_url": 1}
    assert result.counts()["dropped"] == 1
    assert result.counts()["kept"] == 2


def test_the_evidence_copy_is_not_preferred() -> None:
    url = "https://www.example-news.com/tech/atlas-2"
    evidence = make_item(url, minutes=5)
    hn = make_item(url, source="hn", minutes=50)
    assert [i.source_id for i in do_gate([hn, evidence]).items] == ["specialist"]
    early_hn = make_item(url, source="hn", minutes=1)
    assert [i.source_id for i in do_gate([evidence, early_hn]).items] == ["hn"]


def test_a_tie_goes_to_the_lowest_source_id_whatever_the_order() -> None:
    url = "https://www.example-news.com/tech/atlas-2"
    a = make_item(url, source="wire")
    b = make_item(url, source="specialist")
    c = make_item(url, source="hn")
    for order in ([a, b, c], [c, b, a], [b, a, c]):
        result = do_gate(order)
        assert [i.source_id for i in result.items] == ["hn"]
        assert result.duplicates == 2


def test_a_copy_from_a_source_not_in_the_registry_never_wins() -> None:
    url = "https://www.example-news.com/tech/atlas-2"
    gone = make_item(url, source="down", minutes=0)
    live = make_item(url, source="specialist", minutes=60)
    smaller = REGISTRY.model_copy(
        update={"sources": [s for s in REGISTRY.sources if s.id != "down"]}
    )
    result = do_gate([gone, live], registry=smaller)
    assert [(i.source_id, i.kept) for i in result.items] == [("specialist", True)]
    # With no copy in the registry, one is kept, as `not_in_registry`.
    only_gone = do_gate(
        [gone, make_item(url, minutes=3).model_copy(update={"source_id": "nowhere"})],
        registry=smaller,
    )
    assert [(i.source_id, i.drop_reason) for i in only_gone.items] == [("down", "not_in_registry")]
    assert only_gone.drops() == {"not_in_registry": 2}


def test_not_in_registry_wins_over_duplicate_url() -> None:
    url = "https://www.example-news.com/tech/atlas-2"
    smaller = REGISTRY.model_copy(
        update={"sources": [s for s in REGISTRY.sources if s.id != "down"]}
    )
    gone = make_item(url, source="down", minutes=0)
    live = make_item(url, source="specialist", minutes=60)
    # The removed copy is from an unregistered source: `not_in_registry`, not `duplicate_url`.
    result = do_gate([gone, live], registry=smaller)
    assert result.drops() == {"not_in_registry": 1}
    assert result.duplicates == 0
    # A registered duplicate is still `duplicate_url`.
    twin = make_item(url, source="hn", minutes=90)
    assert do_gate([live, twin], registry=smaller).drops() == {"duplicate_url": 1}


def test_an_item_from_an_unregistered_tabloid_is_dropped() -> None:
    # FR-SRC-04: outlet types are enforced by the registry; A2 has no outlet rules.
    tabloid = make_item(
        "https://daily-gossip.example.com/shock-news", headline="Atlas 2 is out", source="down"
    ).model_copy(update={"source_id": "daily-gossip-tabloid"})
    result = do_gate([tabloid])
    assert result.items[0].drop_reason == "not_in_registry"
    assert not result.items[0].kept


def test_duplicates_do_not_break_the_independence_functions() -> None:
    """HN + evidence copy of one URL, plus a wire copy: counting runs on the output."""
    url = "https://www.example-news.com/tech/atlas-2"
    hn = make_item(url, source="hn", headline="Atlas 2 is out", minutes=10)
    evidence = make_item(url, source="specialist", headline="Atlas 2 is out", minutes=12)
    original = make_item(
        "https://reuters.example.com/atlas", source="reuters", headline="Atlas 2 is out", minutes=1
    )
    result = do_gate([hn, evidence, original])
    kept = result.kept
    assert len({i.id for i in kept}) == len(kept)
    assert places_found(result.items, wire_credits=CREDITS) >= 1
    assert (
        independent_count(result.items, wire_credits=CREDITS, evidence_owners=EVIDENCE_OWNERS) >= 1
    )


def test_items_already_dropped_stay_dropped_and_untouched() -> None:
    old = make_item("https://x.example.org/a", kept=False, drop_reason="label:opinion")
    result = do_gate([old])
    assert result.items == [old]
    assert result.drops() == {"label:opinion": 1}


# ---- Republished copies (step 5, FR-SRC-05) --------------------------------------------------


def test_wire_credit_copy_is_linked_to_the_wire_original() -> None:
    original = make_item(
        "https://reuters.example.com/atlas",
        source="reuters",
        headline="Acme releases Atlas 2",
        minutes=0,
    )
    copy = make_item(
        "https://cnbc.example.com/atlas",
        source="cnbc",
        headline="Acme releases Atlas 2",
        excerpt="SAN FRANCISCO (Reuters) - Acme released Atlas 2 on Wednesday.",
        minutes=40,
    )
    result = do_gate([copy, original])
    got = by_id(result)
    assert got[copy.id].republished_of == original.id
    assert got[original.id].republished_of is None
    assert result.counts()["republished"] == 1
    assert (
        independent_count(result.items, wire_credits=CREDITS, evidence_owners=EVIDENCE_OWNERS) == 1
    )


def test_near_identical_text_from_another_owner_is_a_copy_of_the_earliest() -> None:
    text: dict[str, Any] = {
        "headline": "Acme releases the Atlas 2 language model",
        "excerpt": "Acme said it ships",
    }
    first = make_item("https://wire.example.com/a", source="wire", minutes=0, **text)
    second = make_item("https://cnbc.example.com/a", source="cnbc", minutes=30, **text)
    third = make_item("https://specialist.example.org/a", source="specialist", minutes=60, **text)
    got = by_id(do_gate([third, second, first]))
    assert got[first.id].republished_of is None
    assert got[second.id].republished_of == first.id
    assert got[third.id].republished_of == first.id  # the root original, never a copy


def test_same_owner_items_are_not_copies_of_each_other() -> None:
    text: dict[str, Any] = {
        "headline": "Acme releases the Atlas 2 language model",
        "excerpt": "Acme said",
    }
    one = make_item("https://wire.example.com/a", source="wire", minutes=0, **text)
    two = make_item("https://wire.example.com/b", source="wire", minutes=10, **text)
    result = do_gate([one, two])
    assert [i.republished_of for i in result.items] == [None, None]


def test_different_stories_are_not_linked() -> None:
    one = make_item(
        "https://wire.example.com/a", source="wire", headline="Acme releases Atlas 2", minutes=0
    )
    two = make_item(
        "https://cnbc.example.com/b", source="cnbc", headline="Regulator fines Globex", minutes=5
    )
    assert [i.republished_of for i in do_gate([one, two]).items] == [None, None]


def test_dropped_items_are_never_originals_or_tagged() -> None:
    text: dict[str, Any] = {
        "headline": "Acme releases the Atlas 2 language model",
        "excerpt": "Acme said",
    }
    opinion = make_item(
        "https://wire.example.com/opinion/a", source="wire", minutes=0, labels=["Opinion"], **text
    )
    later = make_item("https://cnbc.example.com/a", source="cnbc", minutes=30, **text)
    result = do_gate([opinion, later])
    got = by_id(result)
    assert not got[opinion.id].kept
    assert got[opinion.id].republished_of is None
    assert got[later.id].kept
    assert got[later.id].republished_of is None


def test_a_discovery_copy_of_evidence_keeps_its_role() -> None:
    text: dict[str, Any] = {
        "headline": "Acme releases the Atlas 2 language model",
        "excerpt": "Acme said",
    }
    evidence = make_item("https://wire.example.com/a", source="wire", minutes=0, **text)
    hn = make_item("https://news.example.org/atlas-2-discussion", source="hn", minutes=10, **text)
    result = do_gate([evidence, hn])
    assert [i.role for i in result.items] == ["evidence", "discovery"]
    assert (
        independent_count(result.items, wire_credits=CREDITS, evidence_owners=EVIDENCE_OWNERS) == 1
    )


def test_nothing_is_embedded_when_no_pair_is_compared() -> None:
    embedder = FakeEmbedder()
    only = make_item("https://wire.example.com/a", source="wire")
    gate(make_ctx(), [only], REGISTRY, embedder=embedder)
    assert embedder.calls == []


def test_similar_items_are_embedded_once_together() -> None:
    embedder = FakeEmbedder()
    items = [
        make_item(f"https://s{n}.example.com/a", source=s, minutes=n)
        for n, s in enumerate(["wire", "cnbc", "specialist"])
    ]
    gate(make_ctx(), items, REGISTRY, embedder=embedder)
    assert len(embedder.calls) == 1
    assert len(embedder.calls[0]) == 3


# ---- Run Log ---------------------------------------------------------------------------------


def test_counts_drops_and_the_gate_end_line() -> None:
    url = "https://www.example-news.com/tech/atlas-2"
    items = [
        make_item("https://a.example.org/opinion/x", headline="Why Atlas 2 matters"),
        make_item("https://a.example.org/b", headline="Is Atlas 2 any good?"),
        make_item("https://a.example.org/c", headline="Acme ships Atlas 2", labels=["Opinion"]),
        make_item("https://a.example.org/d", headline="Acme ships Atlas 3"),
        make_item(url, source="hn", minutes=5),
        make_item(url, source="specialist", minutes=9),
        make_item("https://gone.example.org/e", source="down"),
    ]
    registry = REGISTRY.model_copy(
        update={"sources": [s for s in REGISTRY.sources if s.id != "down"]}
    )
    ctx = make_ctx()
    result = do_gate(items, ctx=ctx, registry=registry)
    assert result.counts() == {
        "items_in": 7,
        "kept": 3,  # the unsure item (stub), the plain one, the HN copy
        "dropped": 4,
        "unsure": 1,
        "republished": 0,
        "ai_calls": 1,
    }
    assert result.drops() == {
        "url_pattern:/opinion/": 1,
        "label:opinion": 1,
        "not_in_registry": 1,
        "duplicate_url": 1,
    }
    assert len(result.items) == 6
    lines = [json.loads(line) for line in ctx.log_stream.getvalue().splitlines()]
    end = next(line for line in lines if line["event"] == "gate.end")
    assert end["block"] == "a2_gatekeeper"
    assert end["data"] == {
        "kept": 3,
        "dropped": result.drops(),
        "unsure": 1,
        "ai_calls": 1,
    }
    assert next(line for line in lines if line["event"] == "gate.start")["data"]["items"] == 7


def test_an_empty_run() -> None:
    result = do_gate([])
    assert result.items == []
    assert result.drops() == {}
    assert result.counts()["items_in"] == 0


# ---- The agent entry point -------------------------------------------------------------------


def test_run_reads_the_registry_and_uses_the_local_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stores = Stores.open(tmp_path / "data", CONFIG)
    stores.registry.write(REGISTRY)
    monkeypatch.setenv(MODEL_CACHE_ENV, str(tmp_path / "models"))
    opened: list[Path] = []

    def fake_model(config: Any, cache_dir: Path) -> FakeEmbedder:
        opened.append(cache_dir)
        return FakeEmbedder()

    monkeypatch.setattr(a2_gatekeeper, "SentenceTransformerEmbedder", fake_model)
    text: dict[str, Any] = {
        "headline": "Acme releases the Atlas 2 language model",
        "excerpt": "Acme said",
    }
    first = make_item("https://wire.example.com/a", source="wire", minutes=0, **text)
    second = make_item("https://cnbc.example.com/a", source="cnbc", minutes=5, **text)
    gone = make_item("https://nowhere.example.com/a").model_copy(update={"source_id": "nowhere"})
    out = run(make_ctx(stores=stores), [second, first, gone])
    assert [(i.source_id, i.republished_of) for i in out] == [
        ("cnbc", first.id),
        ("wire", None),
        ("nowhere", None),
    ]
    assert opened == [tmp_path / "models"]


def test_run_needs_the_stores() -> None:
    with pytest.raises(ConfigError, match="registry"):
        run(make_ctx(), [])
