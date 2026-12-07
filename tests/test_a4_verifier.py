"""A4 Verifier on fixtures (T-M1-14, FR-BAR-01/02/03/07/08, FR-SRC-09, docs/blocks/a4-verifier.md).

Bar-critical. `fixtures/verifier/cases.json` holds the bar and fact cases (tiny synthetic text,
never real article text). Pages are served by an `httpx.MockTransport`, so the real `SafeFetcher`
(robots.txt, size cap, redirects) runs and nothing touches the network. The AI is never called:
the extractor is a fake that returns the proposals of the case, and the Print decision is checked
to be the same with the extractor absent, returning nothing, returning garbage, or failing.
"""

import io
import json
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import httpx
import pydantic
import pytest
import trafilatura
from ai_stubs import NullRouter
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from pipeline.agents import a4_verifier
from pipeline.agents.a3_grouper import Candidate
from pipeline.agents.a4_verifier import (
    ExtractionRequest,
    FactExtractor,
    ProposedFact,
    ProposedQuote,
    VerifiedCandidate,
    article_text_from_page,
    run,
)
from pipeline.clock import FrozenClock
from pipeline.config import Config, load_config
from pipeline.context import RunContext
from pipeline.errors import DeadlineReached, ProviderError, QuotaExhausted
from pipeline.fetch import SafeFetcher
from pipeline.rules.bar import assess_bar
from pipeline.rules.independence import compile_wire_credits
from pipeline.schemas import Item, Registry, Source
from pipeline.schemas.source import SourceHealth

ROOT = Path(__file__).resolve().parent.parent
RAW: dict[str, Any] = json.loads((ROOT / "fixtures" / "verifier" / "cases.json").read_text("utf-8"))
BAR_CASES: list[dict[str, Any]] = RAW["bar_cases"]
FACT_CASES: list[dict[str, Any]] = RAW["fact_cases"]
CONFIG: Config = load_config()
KEY = "2026-12-04-daily"
NOW = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
T0 = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)

# ---- Registry, items and the pretend web ------------------------------------------------------


def _registry() -> Registry:
    sources = [
        Source(
            id=s.id,
            name=s.name,
            homepage=s.homepage,
            feed_url=None,
            kind=s.kind,
            role=s.role,
            category=s.category,
            sections=s.sections,
            owner_group=s.owner_group,
            tier=s.tier,
            paywalled=s.paywalled,
            language=s.language,
            reason_accepted="fixture",
            added_at=T0,
            health=SourceHealth(last_ok=None, fail_streak=0, items_7d=0, corroboration_rate=0),
        )
        for s in CONFIG.seed_sources.sources
    ]
    return Registry(schema_version=1, sources=sources)


REGISTRY = _registry()
SOURCES = {s.id: s for s in REGISTRY.sources}


def item_id(name: str) -> str:
    return sha256(name.encode()).hexdigest()[:12]


def make_item(spec: dict[str, Any]) -> Item:
    source = SOURCES[spec["source"]]
    kept = spec.get("kept", True)
    original = spec.get("republished_of")
    return Item.model_validate(
        {
            "id": item_id(spec["name"]),
            "source_id": source.id,
            "role": source.role,
            "url": f"https://{source.id}.example/{spec['name']}",
            "headline": spec.get("headline", f"Headline {spec['name']}"),
            "excerpt": spec.get("excerpt", ""),
            "published_at": T0 + timedelta(minutes=spec["minutes"]),
            "owner_group": source.owner_group,
            "republished_of": item_id(original) if original else None,
            "kept": kept,
            "drop_reason": None if kept else "label:opinion",
            "section_hints": [],
            "labels": [],
        }
    )


def page_html(paragraphs: Sequence[str]) -> bytes:
    body = "".join(f"<p>{p}</p>" for p in paragraphs)
    return (
        f"<html><head><title>Page</title></head><body><article>{body}</article></body></html>"
    ).encode()


@dataclass
class Web:
    """The pretend internet: what each host serves, and every request made to it."""

    specs: Sequence[dict[str, Any]]
    pages: dict[tuple[str, str], httpx.Response] = field(default_factory=dict)
    robots: dict[str, str] = field(default_factory=dict)
    requests: list[str] = field(default_factory=list)
    on_request: Callable[[httpx.Request], None] | None = None

    def __post_init__(self) -> None:
        for spec in self.specs:
            host = f"{spec['source']}.example"
            if spec.get("robots"):
                self.robots[host] = spec["robots"]
            paragraphs = spec.get("page")
            if paragraphs is not None:
                self.pages[(host, f"/{spec['name']}")] = httpx.Response(
                    spec.get("status", 200),
                    content=page_html(paragraphs),
                    headers={"content-type": "text/html; charset=utf-8"},
                )

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        self.requests.append(f"{host}{path}")
        if self.on_request is not None:
            self.on_request(request)
        if path == "/robots.txt":
            text = self.robots.get(host)
            return httpx.Response(200, text=text) if text else httpx.Response(404)
        return self.pages.get((host, path), httpx.Response(404))

    def fetched(self, name: str) -> bool:
        return any(r.endswith(f"/{name}") and not r.endswith("robots.txt") for r in self.requests)


def make_fetcher(web: Callable[[httpx.Request], httpx.Response], ctx: RunContext) -> SafeFetcher:
    client = httpx.Client(transport=httpx.MockTransport(web))
    return SafeFetcher(
        CONFIG.fetch,
        clock=ctx.clock,
        log=ctx.log,
        client=client,
        resolver=lambda _host: ["1.1.1.1"],
        sleep=lambda _s: None,
    )


def make_ctx(
    *, no_ai: bool = False, clock: FrozenClock | None = None, config: Config = CONFIG
) -> RunContext:
    stream = io.StringIO()
    ctx = RunContext.create(
        KEY,
        config=config,
        stores=object(),
        ai=NullRouter(),
        clock=clock if clock is not None else FrozenClock(NOW),
        environ={},
        log_stream=stream,
        log_level="debug",
        no_ai=no_ai,
    ).for_step("a4_verifier")
    object.__setattr__(ctx, "log_stream", stream)
    return ctx


def log_lines(ctx: RunContext) -> list[dict[str, Any]]:
    stream: io.StringIO = ctx.log_stream  # type: ignore[attr-defined]
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def log_event(ctx: RunContext, event: str) -> dict[str, Any]:
    found = [line for line in log_lines(ctx) if line["event"] == event]
    assert len(found) == 1, f"{event}: {len(found)} log lines"
    data: dict[str, Any] = found[0]["data"]
    return data


class FakeExtractor:
    """Stands in for `extract_facts`: returns `proposals`, or raises `error`."""

    def __init__(
        self,
        proposals: Sequence[ProposedFact] = (),
        *,
        error: Exception | None = None,
        during: Callable[[], None] | None = None,
    ) -> None:
        self.proposals = proposals
        self.error = error
        self.during = during
        self.requests: list[ExtractionRequest] = []

    def extract(self, request: ExtractionRequest) -> Sequence[ProposedFact]:
        self.requests.append(request)
        if self.during is not None:
            self.during()
        if self.error is not None:
            raise self.error
        return self.proposals


def proposals_of(case: dict[str, Any]) -> list[ProposedFact]:
    return [
        ProposedFact(
            text=f["text"],
            entities=tuple(f["entities"]),
            number=f["number"],
            attributed_to=f["attributed_to"],
            stated_by=tuple(ProposedQuote(item_id(s["item"]), s["quote"]) for s in f["stated_by"]),
        )
        for f in case["facts"]
    ]


def candidate_of(specs: Sequence[dict[str, Any]], name: str = "c1") -> Candidate:
    ordered = sorted((s for s in specs if s.get("kept", True)), key=lambda s: s["minutes"])
    ids = tuple(item_id(s["name"]) for s in ordered)
    return Candidate(candidate_id=name, item_ids=ids, event_hint="Lantern launched")


@dataclass
class Outcome:
    results: list[VerifiedCandidate]
    ctx: RunContext
    web: Web
    extractor: Any


def verify(
    specs: Sequence[dict[str, Any]],
    *,
    extractor: FactExtractor | None = None,
    no_ai: bool = False,
    candidates: Sequence[Candidate] | None = None,
    ctx: RunContext | None = None,
    web: Web | None = None,
) -> Outcome:
    ctx = ctx if ctx is not None else make_ctx(no_ai=no_ai)
    web = web if web is not None else Web(specs)
    items = [make_item(s) for s in specs]
    results = run(
        ctx,
        candidates if candidates is not None else [candidate_of(specs)],
        items,
        REGISTRY,
        fetcher=make_fetcher(web, ctx),
        extractor=extractor,
    )
    return Outcome(results, ctx, web, extractor)


# ---- Bar fixtures (FR-BAR-01/02/03) -----------------------------------------------------------


def bar_view(result: VerifiedCandidate) -> dict[str, Any]:
    return {
        "places_found": result.places_found,
        "independent_count": result.independent_count,
        "verified": result.verified,
        "bar": result.bar,
    }


@pytest.mark.parametrize("case", BAR_CASES, ids=[c["name"] for c in BAR_CASES])
def test_bar_fixture_routes_correctly_with_the_ai_off(case: dict[str, Any]) -> None:
    out = verify(case["items"])
    assert len(out.results) == 1
    assert bar_view(out.results[0]) == case["expect"]
    assert out.results[0].facts == ()
    assert not out.results[0].extracted


@pytest.mark.parametrize("case", BAR_CASES, ids=[c["name"] for c in BAR_CASES])
def test_bar_fixture_is_the_same_with_the_ai_on_off_or_failing(case: dict[str, Any]) -> None:
    garbage = [
        ProposedFact(
            text="Anything",
            entities=("Anything",),
            number=None,
            attributed_to=None,
            stated_by=tuple(ProposedQuote(item_id(s["name"]), "Anything") for s in case["items"]),
        )
    ]
    variants: list[tuple[FakeExtractor | None, bool]] = [
        (None, False),
        (None, True),
        (FakeExtractor(), False),
        (FakeExtractor(garbage), False),
        (FakeExtractor(garbage), True),
        (FakeExtractor(error=ProviderError("down")), False),
        (FakeExtractor(error=QuotaExhausted("none left")), False),
    ]
    views = [bar_view(verify(case["items"], extractor=e, no_ai=n).results[0]) for e, n in variants]
    assert all(view == case["expect"] for view in views)


def test_forming_stories_are_not_fetched_and_carry_no_texts() -> None:
    for case in BAR_CASES:
        out = verify(case["items"])
        result = out.results[0]
        if result.bar == "forming":
            assert out.web.requests == [], case["name"]
            assert dict(result.texts) == {}
        else:
            assert dict(result.texts), case["name"]


def test_print_story_carries_text_hashes_for_its_evidence_sources_only() -> None:
    case = next(c for c in BAR_CASES if c["name"] == "1 discovery + 1 evidence, different owners")
    out = verify(case["items"])
    (result,) = out.results
    assert set(result.texts) == {item_id("bbc1")}  # the Hacker News item is never a text source
    text = result.texts[item_id("bbc1")]
    assert text.origin == "excerpt"  # no page was served for it: 404
    assert len(text.sha256) == 64


def test_fixtures_cover_every_bar_case_in_trd_15_3() -> None:
    tags = {tag for case in BAR_CASES for tag in case["tags"]}
    assert {
        "one_place",
        "no_evidence",
        "same_owner",
        "wire_copy",
        "print",
        "discovery_copy",
        "paywalled",
        "dropped",
    } <= tags
    bars = {case["expect"]["bar"] for case in BAR_CASES}
    assert bars == {"print", "forming"}


# ---- Fact fixtures (FR-BAR-04..07, FR-SRC-09) -------------------------------------------------


def names(ids: Sequence[str], specs: Sequence[dict[str, Any]]) -> list[str]:
    by_id = {item_id(s["name"]): s["name"] for s in specs}
    return [by_id[i] for i in ids]


def fact_view(result: VerifiedCandidate, specs: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "label": fact.label,
            "claimed_by": fact.claimed_by,
            "source_items": names(fact.source_item_ids, specs),
            "value": fact.value,
            "unit": fact.unit,
            "values": [
                {"item": names([v.source_item_id], specs)[0], "value": v.value, "unit": v.unit}
                for v in fact.values
            ],
        }
        for fact in result.facts
    ]


@pytest.mark.parametrize("case", FACT_CASES, ids=[c["name"] for c in FACT_CASES])
def test_fact_fixture(case: dict[str, Any]) -> None:
    specs = case["items"]
    extractor = FakeExtractor(proposals_of(case))
    out = verify(specs, extractor=extractor)
    (result,) = out.results
    assert result.bar == "print", "fact cases are Print stories"
    assert result.extracted
    assert fact_view(result, specs) == [e for e in case["expect"] if e != "discarded"]
    for name in case.get("not_fetched", []):
        assert not out.web.fetched(name), f"{name} must not be fetched"
    for name, origin in case.get("origins", {}).items():
        assert result.texts[item_id(name)].origin == origin


def test_fixtures_cover_every_fact_case_in_trd_15_3() -> None:
    tags = {tag for case in FACT_CASES for tag in case["tags"]}
    assert {
        "confirmed",
        "claim",
        "figures_differ",
        "hallucinated",
        "discovery_only",
        "attributed",
        "same_owner",
        "wire_copy",
        "paywalled",
        "robots",
        "excerpt_fallback",
    } <= tags
    for case in FACT_CASES:
        labels = {e if e == "discarded" else e["label"] for e in case["expect"]}
        assert labels <= {"confirmed", "claim", "figures_differ", "discarded"}


def test_the_ai_off_path_gives_no_facts_but_still_fetches_and_hashes() -> None:
    case = next(c for c in FACT_CASES if c["name"].startswith("same figure in 2"))
    extractor = FakeExtractor(proposals_of(case))
    out = verify(case["items"], extractor=extractor, no_ai=True)
    (result,) = out.results
    assert extractor.requests == []  # ctx.no_ai: the hook is never called
    assert result.bar == "print"
    assert result.facts == ()
    assert not result.extracted
    assert {t.origin for t in result.texts.values()} == {"article"}
    plain = verify(case["items"])  # no extractor at all
    assert plain.results == out.results


def test_the_extractor_sees_one_source_per_owner_group_with_its_text() -> None:
    case = next(c for c in FACT_CASES if c["name"].startswith("same figure in 2"))
    extractor = FakeExtractor()
    verify(case["items"], extractor=extractor)
    (request,) = extractor.requests
    assert request.candidate_id == "c1"
    assert request.event == "Lantern launched"
    assert request.max_facts == CONFIG.budget.max_facts_per_story
    assert [s.item_id for s in request.sources] == [item_id("r1"), item_id("bbc1")]
    first = request.sources[0]
    assert first.outlet == "Reuters"
    assert first.origin == "article"
    assert "The model has 40 billion parameters." in first.text
    assert "The model has" not in repr(first)  # article text stays out of reprs


def test_one_source_per_owner_group_tier_one_first_then_earliest() -> None:
    specs = [
        {"name": "ars1", "source": "arstechnica", "minutes": 0, "page": ["Ars text."]},
        {"name": "wired1", "source": "wired", "minutes": 20, "page": ["Wired text."]},
        {"name": "hn1", "source": "hn", "minutes": 40},
    ]
    (result,) = verify(specs).results
    # Two outlets of one owner group count once, plus the discovery place.
    assert (result.bar, result.places_found, result.independent_count) == ("print", 2, 1)
    assert set(result.texts) == {item_id("ars1")}  # same tier: the earliest of the group


@pytest.mark.parametrize(
    ("moved_source", "current_owner"),
    [("bbc", "reuters"), ("hn", "reuters"), ("reuters", "bbc")],
)
def test_registry_owner_merger_collapses_checkpointed_places(
    moved_source: str, current_owner: str
) -> None:
    second_source = "hn" if moved_source == "hn" else "bbc"
    specs = [
        {"name": "r1", "source": "reuters", "minutes": 0, "headline": "Lantern launched (Reuters)"},
        {"name": "second", "source": second_source, "minutes": 10},
    ]
    registry = Registry(
        schema_version=1,
        sources=[
            source.model_copy(update={"owner_group": SOURCES[current_owner].owner_group})
            if source.id == moved_source
            else source
            for source in REGISTRY.sources
        ],
    )
    ctx = make_ctx(no_ai=True)
    web = Web(specs)
    (result,) = run(
        ctx, [candidate_of(specs)], map(make_item, specs), registry, fetcher=make_fetcher(web, ctx)
    )
    assert (result.bar, result.places_found, result.independent_count) == ("forming", 1, 1)
    assert web.requests == []


def test_linked_wire_copy_listed_first_yields_to_original() -> None:
    specs = [
        {"name": "copy", "source": "bbc", "minutes": 0, "republished_of": "r1"},
        {"name": "r1", "source": "reuters", "minutes": 0, "page": ["Wire original text."]},
        {"name": "hn1", "source": "hn", "minutes": 10},
    ]
    # The copy also wins the ID tiebreaker when ranked as an independent fetch candidate.
    assert item_id("copy") < item_id("r1")
    out = verify(specs)
    assert out.web.fetched("r1")
    assert not out.web.fetched("copy")
    assert set(out.results[0].texts) == {item_id("r1")}


def test_an_original_outside_the_candidate_only_gives_its_owner_group() -> None:
    specs = [
        {"name": "factory", "source": "reuters", "minutes": 0, "page": ["Factory fire text."]},
        {
            "name": "copy",
            "source": "bbc",
            "minutes": 5,
            "republished_of": "factory",
            "page": ["Lantern text."],
        },
        {"name": "hn1", "source": "hn", "minutes": 10},
    ]
    inside = ("copy", "hn1")
    candidate = Candidate(
        candidate_id="c1", item_ids=tuple(item_id(n) for n in inside), event_hint="Lantern"
    )
    stray = ProposedFact(
        text="Lantern fire",
        entities=("Lantern",),
        number=None,
        attributed_to=None,
        stated_by=(ProposedQuote(item_id("factory"), "Factory fire text."),),
    )
    extractor = FakeExtractor([stray])
    out = verify(specs, candidates=[candidate], extractor=extractor)
    (result,) = out.results
    assert not out.web.fetched("factory")
    assert set(result.texts) <= set(candidate.item_ids)
    assert {s.item_id for s in extractor.requests[0].sources} <= set(candidate.item_ids)
    assert result.facts == ()
    assert (result.places_found, result.independent_count) == (2, 1)  # the group still counts


@pytest.mark.parametrize(
    "name", ["same figure in 2", "different numbers in 2", "a fact in 1 evidence source"]
)
def test_fact_fixture_labels_come_from_rules_alone_and_the_ai_off_gives_no_facts(
    name: str,
) -> None:
    case = next(c for c in FACT_CASES if c["name"].startswith(name))
    specs = case["items"]
    on = verify(specs, extractor=FakeExtractor(proposals_of(case)))
    hook = FakeExtractor(proposals_of(case))
    off = verify(specs, no_ai=True, extractor=hook)
    assert hook.requests == []
    assert off.results[0].facts == ()
    assert not off.results[0].extracted
    assert fact_view(on.results[0], specs) == [e for e in case["expect"] if e != "discarded"]
    assert bar_view(on.results[0]) == bar_view(off.results[0])


def test_run_has_no_way_to_pass_proposals_around_the_ai_switch() -> None:
    import inspect

    assert "proposer" not in inspect.signature(run).parameters
    case = next(c for c in FACT_CASES if c["name"].startswith("same figure in 2"))
    hook = FakeExtractor(proposals_of(case))
    out = verify(case["items"], extractor=hook, no_ai=True)
    assert hook.requests == []
    assert out.results[0].facts == ()


def test_a_tier_one_item_beats_an_earlier_tier_two_item_of_its_group() -> None:
    specs = [
        {"name": "hindustan1", "source": "hindustantimes", "minutes": 0, "page": ["HT text."]},
        {"name": "mint1", "source": "mint", "minutes": 20, "excerpt": "Mint excerpt."},
        {"name": "hn1", "source": "hn", "minutes": 40},
    ]
    (result,) = verify(specs).results
    assert set(result.texts) == {item_id("mint1")}  # tier 1, though later and paywalled
    assert result.texts[item_id("mint1")].origin == "excerpt"


def test_facts_are_cut_to_max_facts_before_match_back() -> None:
    case = next(c for c in FACT_CASES if c["name"].startswith("same figure in 2"))
    good = proposals_of(case)[0]
    second = ProposedFact(
        text="Northwind Labs released Lantern on Monday",
        entities=("Northwind Labs", "Lantern"),
        number=None,
        attributed_to=None,
        stated_by=(ProposedQuote(item_id("r1"), "Northwind Labs released Lantern on Monday."),),
    )
    third = ProposedFact(
        text="Lantern has 40 billion parameters",
        entities=("Lantern",),
        number="40 billion parameters",
        attributed_to=None,
        stated_by=(
            ProposedQuote(
                item_id("r1"),
                "Northwind Labs released Lantern on Monday. The model has 40 billion parameters.",
            ),
        ),
    )
    capped = CONFIG.model_copy(
        update={"budget": CONFIG.budget.model_copy(update={"max_facts_per_story": 2})}
    )
    ctx = make_ctx(config=capped)
    extractor = FakeExtractor([good, second, third])
    out = verify(case["items"], extractor=extractor, ctx=ctx)
    (result,) = out.results
    assert extractor.requests[0].max_facts == 2
    assert [f.id for f in result.facts] == ["f1", "f2"]  # the third, valid fact was cut
    assert log_event(ctx, "verify.facts")["extracted"] == 3
    assert log_event(ctx, "verify.facts")["discarded"] == 1


def test_proposals_the_schema_cannot_hold_are_discarded() -> None:
    case = next(c for c in FACT_CASES if c["name"].startswith("same figure in 2"))
    valid = proposals_of(case)[0]
    quote = ProposedQuote(item_id("r1"), "The model has 40 billion parameters.")
    bad = [
        ProposedFact("", ("Lantern",), None, None, (quote,)),  # no text
        ProposedFact("x" * 301, ("Lantern",), None, None, (quote,)),  # over 300 characters
        ProposedFact("Lantern has 40 billion parameters", ("Lantern",), None, None, ()),  # no quote
        ProposedFact(
            "Lantern has 40 billion parameters",
            ("Lantern",),
            None,
            None,
            (ProposedQuote("0" * 12, "The model has 40 billion parameters."),),  # unknown item
        ),
        ProposedFact(
            "Lantern has 40 billion parameters",
            ("Lantern",),
            None,
            None,
            (ProposedQuote(item_id("r1"), ""),),  # empty quote
        ),
    ]
    out = verify(case["items"], extractor=FakeExtractor([*bad, valid]))
    assert [f.label for f in out.results[0].facts] == ["confirmed"]
    assert log_event(out.ctx, "verify.facts")["discarded"] == len(bad)


def test_a_fact_the_schema_refuses_is_dropped_not_fatal(monkeypatch: pytest.MonkeyPatch) -> None:
    case = next(c for c in FACT_CASES if c["name"].startswith("same figure in 2"))

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise pydantic.ValidationError.from_exception_data("Fact", [])

    monkeypatch.setattr(a4_verifier, "label_fact", refuse)
    out = verify(case["items"], extractor=FakeExtractor(proposals_of(case)))
    assert out.results[0].facts == ()
    assert out.results[0].bar == "print"


@pytest.mark.parametrize("error", [ProviderError("down"), QuotaExhausted("none left")])
def test_an_unavailable_ai_gives_no_facts_and_the_story_still_prints(error: Exception) -> None:
    case = next(c for c in FACT_CASES if c["name"].startswith("same figure in 2"))
    out = verify(case["items"], extractor=FakeExtractor(error=error))
    (result,) = out.results
    assert result.bar == "print"
    assert result.facts == ()
    assert not result.extracted
    assert dict(result.texts)  # the article text is still there for the plain writer
    unavailable = [e for e in log_lines(out.ctx) if e["event"] == "verify.ai_unavailable"]
    assert unavailable[0]["data"]["error_type"] == type(error).__name__


# ---- Article text safety (FR-SRC-09, FR-LEG-06, SEC-08) ----------------------------------------


def one_print_story(page: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "name": "r1",
            "source": "reuters",
            "minutes": 0,
            "excerpt": "Excerpt of the story.",
            **page,
        },
        {"name": "hn1", "source": "hn", "minutes": 10},
    ]


def serve(specs: list[dict[str, Any]], response: httpx.Response) -> Web:
    web = Web(specs)
    web.pages[("reuters.example", "/r1")] = response
    return web


def test_an_oversize_page_falls_back_to_the_excerpt() -> None:
    specs = one_print_story({})
    huge = httpx.Response(
        200,
        content=b"<html><body><p>"
        + b"x" * (CONFIG.fetch.max_response_bytes + 10)
        + b"</p></body></html>",
        headers={"content-type": "text/html"},
    )
    out = verify(specs, web=serve(specs, huge))
    text = out.results[0].texts[item_id("r1")]
    assert text.origin == "excerpt"
    assert log_event(out.ctx, "verify.fetch") == {
        "allowed": 0,
        "blocked_robots": 0,
        "paywalled": 0,
        "failed": 1,
    }


def test_a_page_that_declares_an_entity_is_refused() -> None:
    specs = one_print_story({})
    hostile = (
        b'<?xml version="1.0"?><!DOCTYPE html [<!ENTITY secret SYSTEM "file:///etc/passwd">]>'
        b"<html><body><article><p>&secret; Northwind Labs released Lantern on Monday and the "
        b"model has 40 billion parameters according to the company.</p></article></body></html>"
    )
    response = httpx.Response(200, content=hostile, headers={"content-type": "text/html"})
    out = verify(specs, web=serve(specs, response))
    text = out.results[0].texts[item_id("r1")]
    assert text.origin == "excerpt"
    assert "Northwind" not in text.text
    assert log_event(out.ctx, "verify.fetch")["failed"] == 1


@pytest.mark.parametrize(
    ("doctype", "content_type"),
    [
        (
            '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN"'
            ' "http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">',
            "application/xhtml+xml",
        ),
        ('<!DOCTYPE html SYSTEM "about:legacy-compat">', "application/xhtml+xml"),
        ("<!DOCTYPE html [<!ELEMENT p ANY>]>", "application/xhtml+xml"),
        ("<!DOCTYPE html [<!ELEMENT p ANY>]>", "text/html"),
    ],
)
def test_a_dtd_without_entities_is_refused(doctype: str, content_type: str) -> None:
    page = doctype.encode() + page_html(["Northwind Labs released Lantern on Monday."])
    assert article_text_from_page(page, content_type) is None
    specs = one_print_story({})
    response = httpx.Response(200, content=page, headers={"content-type": content_type})
    out = verify(specs, web=serve(specs, response))
    assert out.results[0].texts[item_id("r1")].origin == "excerpt"
    assert log_event(out.ctx, "verify.fetch")["failed"] == 1


def test_a_plain_html_doctype_is_still_read() -> None:
    page = b"<!DOCTYPE html>" + page_html(["Northwind Labs released Lantern on Monday."])
    for content_type in ("text/html", "application/xhtml+xml"):
        assert "Northwind Labs" in (article_text_from_page(page, content_type) or "")


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-16-be"])
def test_utf16_entity_declaration_is_refused(encoding: str) -> None:
    specs = one_print_story({})
    page = page_html(["Northwind Labs released Lantern on Monday."]).decode()
    hostile = '<!DOCTYPE html [<!ENTITY example "synthetic">]>\n' + page
    response = httpx.Response(
        200,
        content=hostile.encode(encoding),
        headers={"content-type": f"text/html; charset={encoding}"},
    )
    out = verify(specs, web=serve(specs, response))
    assert out.results[0].texts[item_id("r1")].origin == "excerpt"
    assert log_event(out.ctx, "verify.fetch")["failed"] == 1
    assert "Northwind Labs" in (
        article_text_from_page(page.encode(encoding), f"text/html; charset={encoding}") or ""
    )


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"%PDF-1.7 ...", headers={"content-type": "application/pdf"}),
        httpx.Response(200, content=b"<html></html>", headers={"content-type": "text/html"}),
        httpx.Response(500),
        httpx.Response(403),
        httpx.Response(404),
        httpx.Response(302, headers={"location": "http://reuters.example/plain"}),
        httpx.Response(302, headers={"location": "https://127.0.0.1/admin"}),
    ],
    ids=["pdf", "no-text", "500", "403", "404", "redirect-to-http", "redirect-to-private-ip"],
)
def test_unusable_pages_fall_back_to_the_excerpt(response: httpx.Response) -> None:
    specs = one_print_story({})
    out = verify(specs, web=serve(specs, response))
    assert out.results[0].texts[item_id("r1")].origin == "excerpt"
    assert out.results[0].bar == "print"
    assert log_event(out.ctx, "verify.fetch")["failed"] == 1


def test_a_parser_failure_is_a_missing_page_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*_args: object, **_kwargs: object) -> str:
        raise RecursionError("deeply nested markup")

    monkeypatch.setattr(trafilatura, "extract", explode)
    assert article_text_from_page(page_html(["Some text."]), "text/html") is None
    specs = one_print_story({"page": ["Northwind Labs released Lantern."]})
    out = verify(specs)
    assert out.results[0].texts[item_id("r1")].origin == "excerpt"


def test_article_text_from_page() -> None:
    html = page_html(
        ["Northwind Labs released Lantern on Monday.", "It has 40 billion parameters."]
    )
    text = article_text_from_page(html, "text/html; charset=utf-8")
    assert text is not None
    assert "Northwind Labs released Lantern on Monday." in text
    assert "40 billion parameters" in text
    assert article_text_from_page(html, None) == text  # a missing content type is accepted
    assert article_text_from_page(html, "application/xhtml+xml") == text
    assert article_text_from_page(html, "application/json") is None
    assert article_text_from_page(b"<html><body></body></html>", "text/html") is None
    assert article_text_from_page(b"<!DOCTYPE x [<!ENTITY a 'b'>]><p>hi</p>", "text/html") is None


def test_text_hash_is_stable_across_whitespace_and_changes_with_words() -> None:
    def hash_of(paragraph: str) -> str:
        specs = one_print_story({"page": [paragraph]})
        return verify(specs).results[0].texts[item_id("r1")].sha256

    assert hash_of("Northwind  Labs released\nLantern.") == hash_of(
        "Northwind Labs released Lantern."
    )
    assert hash_of("Northwind Labs released Lantern.") != hash_of("Northwind Labs sold Lantern.")


def test_fetch_counts_are_logged() -> None:
    specs = [
        {"name": "r1", "source": "reuters", "minutes": 0, "page": ["Fine page."]},
        {
            "name": "bbc1",
            "source": "bbc",
            "minutes": 5,
            "page": ["Fine page."],
            "robots": "User-agent: *\nDisallow: /",
        },
        {"name": "ft1", "source": "ft", "minutes": 10, "excerpt": "Paywalled."},
        {"name": "dw1", "source": "dw", "minutes": 15},
    ]
    out = verify(specs)
    assert log_event(out.ctx, "verify.fetch") == {
        "allowed": 1,
        "blocked_robots": 1,
        "paywalled": 1,
        "failed": 1,
    }


# ---- Logs and checkpoints hold no article text (TRD §3.4, §9.1, SEC-06) ------------------------


def test_no_article_text_in_logs_or_reprs() -> None:
    marker = "ZEBRAQUOKKAMARKER"
    specs = [
        {
            "name": "r1",
            "source": "reuters",
            "minutes": 0,
            "excerpt": "Excerpt.",
            "page": [f"Northwind Labs released Lantern. {marker} appears in this sentence."],
        },
        {
            "name": "bbc1",
            "source": "bbc",
            "minutes": 5,
            "excerpt": "Excerpt.",
            "page": [f"Lantern, released by Northwind Labs, is out. {marker} again here."],
        },
    ]
    proposal = ProposedFact(
        text="Northwind Labs released Lantern",
        entities=("Northwind Labs", "Lantern"),
        number=None,
        attributed_to=None,
        stated_by=(
            ProposedQuote(item_id("r1"), f"Northwind Labs released Lantern. {marker}"),
            ProposedQuote(
                item_id("bbc1"), f"Lantern, released by Northwind Labs, is out. {marker}"
            ),
        ),
    )
    out = verify(specs, extractor=FakeExtractor([proposal]))
    (result,) = out.results
    assert [f.label for f in result.facts] == ["confirmed"]
    assert any(marker in t.text for t in result.texts.values())  # it is held in memory...
    stream: io.StringIO = out.ctx.log_stream  # type: ignore[attr-defined]
    assert marker not in stream.getvalue()  # ...and nowhere in the log
    assert marker not in repr(result)
    assert marker not in repr(out.extractor.requests if out.extractor else "")
    events = {line["event"] for line in log_lines(out.ctx)}
    assert {"verify.story", "verify.fetch", "verify.facts"} <= events


def test_article_parser_keeps_page_text_out_of_debug_logs(caplog: pytest.LogCaptureFixture) -> None:
    marker = "SyntheticParserLogMarker"
    page = page_html([f"A short opening paragraph.</p><custom>{marker}</custom><p>More text."])
    with caplog.at_level(logging.DEBUG):
        assert article_text_from_page(page, "text/html") is not None
    assert marker not in caplog.text


def test_log_lines_follow_the_block_doc() -> None:
    case = next(c for c in FACT_CASES if c["name"].startswith("same figure in 2"))
    out = verify(case["items"], extractor=FakeExtractor(proposals_of(case)))
    story = log_event(out.ctx, "verify.story")
    assert story == {
        "candidate_id": "c1",
        "places_found": 2,
        "independent_count": 2,
        "bar": "print",
    }
    assert log_event(out.ctx, "verify.facts") == {
        "extracted": 1,
        "matched": 1,
        "discarded": 0,
        "labels": {"confirmed": 1},
        "paragraphs_deduped": 0,
    }
    assert all(line["block"] == "a4_verifier" for line in log_lines(out.ctx))


# ---- Deadline -------------------------------------------------------------------------------


def _thirty_minutes_pass(clock: FrozenClock) -> None:
    clock.advance(timedelta(minutes=30))


def two_print_stories() -> tuple[list[dict[str, Any]], list[Candidate]]:
    specs = [
        {"name": "r1", "source": "reuters", "minutes": 0, "page": ["First story text."]},
        {"name": "bbc1", "source": "bbc", "minutes": 5, "page": ["First story text."]},
        {"name": "ap1", "source": "ap", "minutes": 100, "page": ["Second story text."]},
        {"name": "dw1", "source": "dw", "minutes": 105, "page": ["Second story text."]},
    ]
    first = candidate_of(specs[:2], "c1")
    second = candidate_of(specs[2:], "c2")
    return specs, [first, second]


def test_deadline_between_stories_carries_decided_stories_as_decided(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    specs, candidates = two_print_stories()
    clock = FrozenClock(NOW)
    ctx = make_ctx(clock=clock)
    extractor = FakeExtractor()
    enrich = a4_verifier._enrich

    def finish_then_advance(*args: Any, **kwargs: Any) -> VerifiedCandidate:
        result = enrich(*args, **kwargs)
        _thirty_minutes_pass(clock)
        return result

    monkeypatch.setattr(a4_verifier, "_enrich", finish_then_advance)
    out = verify(specs, extractor=extractor, candidates=candidates, ctx=ctx)
    first, second = out.results
    assert (first.bar, first.extracted) == ("print", True)  # finished before the time ran out
    assert dict(first.texts)
    assert (second.bar, second.places_found, second.independent_count) == ("print", 2, 2)
    assert (second.facts, dict(second.texts), second.extracted) == ((), {}, False)
    assert not out.web.fetched("ap1")
    assert len(extractor.requests) == 1
    assert log_event(ctx, "verify.deadline")["unenriched"] == 1


def test_deadline_in_the_middle_of_a_story_leaves_it_with_no_partial_work() -> None:
    specs, candidates = two_print_stories()
    clock = FrozenClock(NOW)
    ctx = make_ctx(clock=clock)

    def on_request(request: httpx.Request) -> None:
        if request.url.path == "/r1":
            clock.advance(timedelta(minutes=30))  # time runs out after the first page

    web = Web(specs, on_request=on_request)
    extractor = FakeExtractor()
    out = verify(specs, extractor=extractor, candidates=candidates, ctx=ctx, web=web)
    first, second = out.results
    for result in (first, second):
        assert result.bar == "print"
        assert (result.facts, dict(result.texts), result.extracted) == ((), {}, False)
    assert extractor.requests == []
    assert not out.web.fetched("bbc1")
    assert log_event(ctx, "verify.deadline")["unenriched"] == 2


def test_final_fetch_after_deadline_discards_enrichment() -> None:
    specs = one_print_story({"page": ["Northwind Labs released Lantern."]})
    clock = FrozenClock(NOW)
    ctx = make_ctx(no_ai=True, clock=clock)

    def on_request(request: httpx.Request) -> None:
        if request.url.path == "/r1":
            _thirty_minutes_pass(clock)

    web = Web(specs, on_request=on_request)
    out = verify(specs, ctx=ctx, web=web)
    (result,) = out.results
    assert web.fetched("r1")
    assert result.bar == "print"
    assert (result.facts, dict(result.texts), result.extracted) == ((), {}, False)
    assert log_event(ctx, "verify.deadline")["unenriched"] == 1


def test_deadline_during_extraction_leaves_the_story_unenriched() -> None:
    specs, candidates = two_print_stories()
    clock = FrozenClock(NOW)
    ctx = make_ctx(clock=clock)

    def late() -> None:
        clock.advance(timedelta(minutes=30))
        raise DeadlineReached("time is up")

    out = verify(specs, extractor=FakeExtractor(during=late), candidates=candidates, ctx=ctx)
    assert [(r.bar, r.extracted, r.facts) for r in out.results] == [("print", False, ())] * 2


def test_deadline_already_reached_still_decides_the_bar_for_every_candidate() -> None:
    specs, candidates = two_print_stories()
    lone = {"name": "lone1", "source": "cbc", "minutes": 200}
    specs = [*specs, lone]
    candidates = [*candidates, candidate_of([lone], "c3")]
    clock = FrozenClock(NOW)
    ctx = make_ctx(clock=clock)
    clock.advance(timedelta(minutes=30))
    out = verify(specs, candidates=candidates, ctx=ctx)
    assert [(r.candidate_id, r.bar) for r in out.results] == [
        ("c1", "print"),
        ("c2", "print"),
        ("c3", "forming"),
    ]
    for result in out.results:  # nothing was enriched, and nothing is half done
        assert (result.facts, dict(result.texts), result.extracted) == ((), {}, False)
    assert out.web.requests == []
    deadline = log_event(ctx, "verify.deadline")
    assert (deadline["candidates"], deadline["unenriched"]) == (3, 2)


# ---- Run plumbing -----------------------------------------------------------------------------


def test_run_scopes_the_context_to_a4() -> None:
    specs = BAR_CASES[0]["items"]
    stream = io.StringIO()
    ctx = RunContext.create(
        KEY,
        config=CONFIG,
        stores=object(),
        ai=NullRouter(),
        clock=FrozenClock(NOW),
        environ={},
        log_stream=stream,
    )
    web = Web(specs)
    run(
        ctx.for_step("a3_grouper"),
        [candidate_of(specs)],
        [make_item(s) for s in specs],
        REGISTRY,
        fetcher=make_fetcher(web, ctx),
    )
    lines = [json.loads(line) for line in stream.getvalue().splitlines()]
    assert {line["block"] for line in lines} == {"a4_verifier"}


class TrackedFetcher(SafeFetcher):
    """A fetcher that counts how often it is closed."""

    closed = 0

    def close(self) -> None:
        self.closed += 1


def tracked_fetcher(web: Web, ctx: RunContext) -> TrackedFetcher:
    client = httpx.Client(transport=httpx.MockTransport(web))
    return TrackedFetcher(
        CONFIG.fetch,
        clock=ctx.clock,
        log=ctx.log,
        client=client,
        resolver=lambda _host: ["1.1.1.1"],
        sleep=lambda _s: None,
    )


def test_a_fetcher_made_by_run_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    specs = BAR_CASES[5]["items"]  # a Print story, so a fetcher is needed
    ctx = make_ctx()
    made = tracked_fetcher(Web(specs), ctx)
    monkeypatch.setattr(SafeFetcher, "from_context", classmethod(lambda _cls, _c, **_kw: made))
    run(ctx, [candidate_of(specs)], [make_item(s) for s in specs], REGISTRY)
    assert made.closed == 1


def test_a_supplied_fetcher_is_left_open() -> None:
    specs = BAR_CASES[5]["items"]
    ctx = make_ctx()
    supplied = tracked_fetcher(Web(specs), ctx)
    run(ctx, [candidate_of(specs)], [make_item(s) for s in specs], REGISTRY, fetcher=supplied)
    assert supplied.closed == 0


def test_no_fetcher_is_made_when_nothing_is_printed(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> SafeFetcher:
        raise AssertionError("no Print story, so nothing to fetch")

    monkeypatch.setattr(SafeFetcher, "from_context", classmethod(refuse))
    specs = BAR_CASES[0]["items"]
    ctx = make_ctx()
    (result,) = run(ctx, [candidate_of(specs)], [make_item(s) for s in specs], REGISTRY)
    assert result.bar == "forming"


def test_unknown_and_duplicate_items_are_refused() -> None:
    specs = BAR_CASES[0]["items"]
    ctx = make_ctx()
    items = [make_item(s) for s in specs]
    with pytest.raises(ValueError, match="unknown item"):
        run(
            ctx,
            [Candidate("c1", ("0" * 12,), "x")],
            items,
            REGISTRY,
            fetcher=make_fetcher(Web([]), ctx),
        )
    with pytest.raises(ValueError, match="more than once"):
        run(ctx, [], [*items, items[0]], REGISTRY, fetcher=make_fetcher(Web([]), ctx))


def test_evidence_from_a_source_not_in_the_registry_counts_as_discovery() -> None:
    specs = [
        {
            "name": "r1",
            "source": "reuters",
            "minutes": 0,
            "excerpt": "Northwind Labs released Lantern.",
        },
        {"name": "hn1", "source": "hn", "minutes": 10},
    ]
    without_reuters = Registry(
        schema_version=1, sources=[s for s in REGISTRY.sources if s.id != "reuters"]
    )
    ctx = make_ctx()
    items = [make_item(s) for s in specs]
    proposal = ProposedFact(
        text="Northwind Labs released Lantern",
        entities=("Northwind Labs",),
        number=None,
        attributed_to=None,
        stated_by=(ProposedQuote(item_id("r1"), "Northwind Labs released Lantern."),),
    )
    web = Web(specs)
    (result,) = run(
        ctx,
        [candidate_of(specs)],
        items,
        without_reuters,
        fetcher=make_fetcher(web, ctx),
        extractor=FakeExtractor([proposal]),
    )
    # Fail closed: still a place, but not evidence, so the story is unverified and not printed.
    assert (result.places_found, result.independent_count, result.verified) == (2, 0, False)
    assert result.bar == "forming"
    assert result.facts == ()
    assert web.requests == []
    warning = log_event(ctx, "verify.unregistered_evidence")
    assert warning["items"] == 1


def test_evidence_from_a_source_the_registry_calls_discovery_counts_as_discovery() -> None:
    specs = [
        {"name": "r1", "source": "reuters", "minutes": 0},
        {"name": "bbc1", "source": "bbc", "minutes": 10},
    ]
    demoted = [
        s.model_copy(update={"role": "discovery", "tier": None}) if s.id == "bbc" else s
        for s in REGISTRY.sources
    ]
    ctx = make_ctx()
    (result,) = run(
        ctx,
        [candidate_of(specs)],
        [make_item(s) for s in specs],
        Registry(schema_version=1, sources=demoted),
        fetcher=make_fetcher(Web(specs), ctx),
    )
    assert (result.places_found, result.independent_count, result.bar) == (2, 1, "print")
    assert set(result.texts) == {item_id("r1")}


def test_verified_candidate_refuses_a_bar_the_counts_do_not_allow() -> None:
    kwargs: dict[str, Any] = {"candidate_id": "c", "event_hint": "e", "item_ids": ("a",)}
    with pytest.raises(ValueError, match="verified must be true"):
        VerifiedCandidate(
            **kwargs, places_found=2, independent_count=1, verified=False, bar="forming"
        )
    with pytest.raises(ValueError, match="bar = print needs"):
        VerifiedCandidate(**kwargs, places_found=1, independent_count=1, verified=True, bar="print")
    with pytest.raises(ValueError, match="bar = print needs"):
        VerifiedCandidate(
            **kwargs, places_found=2, independent_count=0, verified=False, bar="print"
        )
    VerifiedCandidate(**kwargs, places_found=2, independent_count=1, verified=True, bar="print")


# ---- The Print decision does not depend on anything the AI can do (FR-BAR-03/08) --------------

POOL = ["reuters", "bbc", "ap", "ft", "arstechnica", "wired", "hn", "r-localllama", "openai-blog"]


@st.composite
def stories(draw: st.DrawFn) -> list[dict[str, Any]]:
    size = draw(st.integers(1, 6))
    specs: list[dict[str, Any]] = []
    for n in range(size):
        spec: dict[str, Any] = {
            "name": f"i{n}",
            "source": draw(st.sampled_from(POOL)),
            "minutes": n * 5,
            "kept": draw(st.booleans()),
            "headline": draw(st.sampled_from(["Lantern out", "Lantern out (Reuters)", "Lantern"])),
            "excerpt": "Northwind Labs released Lantern on Monday.",
        }
        originals: list[str] = [str(s["name"]) for s in specs if s["kept"]]
        as_copy: bool = draw(st.booleans())
        if spec["kept"] and originals and as_copy:
            spec["republished_of"] = draw(st.sampled_from(originals))
        specs.append(spec)
    return specs


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(stories(), st.booleans(), st.booleans())
def test_print_decision_is_the_same_whatever_the_extractor_does(
    specs: list[dict[str, Any]], garbage: bool, no_ai: bool
) -> None:
    ids = [item_id(s["name"]) for s in specs]
    quotes = tuple(ProposedQuote(i, "Northwind Labs released Lantern on Monday.") for i in ids)
    invented = ProposedFact("Northwind Labs released Lantern", ("Lantern",), None, None, quotes)
    extractors: list[FakeExtractor | None] = [
        None,
        FakeExtractor(),
        FakeExtractor([invented] * 20 if garbage else []),
        FakeExtractor(error=ProviderError("down")),
    ]
    candidate = Candidate("c1", tuple(ids), "Lantern")
    items = [make_item(s) for s in specs]
    credits = compile_wire_credits(CONFIG.grouping.wire_credits)
    owners = frozenset(s.owner_group for s in REGISTRY.sources if s.role == "evidence")
    expected = (
        assess_bar(
            [i for i in items if i.kept],
            wire_credits=credits,
            evidence_owners=owners,
            lookup={i.id: i for i in items},
        )
        if any(i.kept for i in items)
        else None
    )
    for extractor in extractors:
        ctx = make_ctx(no_ai=no_ai)
        if expected is None:
            with pytest.raises(ValueError, match="at least one place"):
                run(
                    ctx,
                    [candidate],
                    items,
                    REGISTRY,
                    fetcher=make_fetcher(Web(specs), ctx),
                    extractor=extractor,
                )
            continue
        (result,) = run(
            ctx,
            [candidate],
            items,
            REGISTRY,
            fetcher=make_fetcher(Web(specs), ctx),
            extractor=extractor,
        )
        assert (result.places_found, result.independent_count, result.verified, result.bar) == (
            expected.places_found,
            expected.independent_count,
            expected.verified,
            expected.bar,
        )


# ---- Agency copies found in the downloaded pages (FR-SRC-05, FR-BAR-01, FR-BAR-08) --------------


def body(topic: str, count: int = 14) -> list[str]:
    """Invented paragraphs about `topic`; no run of words is shared with another topic."""
    return [" ".join(f"{topic}{n}w{j}" for j in range(12)) + "." for n in range(count)]


def copy_story(
    pages: dict[str, list[str]], *, sources: dict[str, str] | None = None
) -> list[dict[str, Any]]:
    """One story: an evidence outlet per name in `pages`, each serving its own page."""
    chosen = sources or {}
    return [
        {"name": name, "source": chosen.get(name, name), "minutes": 5 * n, "page": page}
        for n, (name, page) in enumerate(pages.items())
    ]


def plain_bar(specs: Sequence[dict[str, Any]]) -> tuple[int, int, str]:
    """Today's bar for the same items: counting with no page evidence."""
    items = [make_item(s) for s in specs if s.get("kept", True)]
    owners = frozenset(s.owner_group for s in REGISTRY.sources if s.role == "evidence")
    credits = compile_wire_credits(CONFIG.grouping.wire_credits)
    decision = assess_bar(
        items, wire_credits=credits, evidence_owners=owners, lookup={i.id: i for i in items}
    )
    return decision.places_found, decision.independent_count, decision.bar


def view(result: VerifiedCandidate) -> tuple[int, int, str]:
    return result.places_found, result.independent_count, result.bar


def test_two_outlets_crediting_one_agency_in_their_pages_are_one_place() -> None:
    specs = copy_story(
        {
            "bbc": ["PARIS (AFP) - " + body("buoy")[0], *body("buoy")[1:]],
            "dw": [*body("harbour"), "(FRANCE 24 with AFP)"],
        }
    )
    assert plain_bar(specs) == (2, 2, "print")  # the headlines and excerpts do not show it
    out = verify(specs)
    (result,) = out.results
    assert view(result) == (1, 1, "forming")
    assert set(result.copies.credits) == {item_id("bbc"), item_id("dw")}
    assert dict(result.texts) == {}  # a Forming story carries the bar only
    assert out.web.fetched("bbc")
    assert out.web.fetched("dw")


def test_a_byline_and_a_dateline_naming_the_same_agency_merge() -> None:
    specs = copy_story(
        {
            "bbc": ["By PTI", *body("buoy")],
            "dw": ["New Delhi, Dec 6 (PTI) - " + body("harbour")[0], *body("harbour")[1:]],
        }
    )
    assert view(verify(specs).results[0]) == (1, 1, "forming")


def test_an_outlet_crediting_the_wire_in_its_page_merges_with_the_wire_item() -> None:
    specs = copy_story(
        {
            "reuters": ["LONDON (Reuters) - " + body("buoy")[0], *body("buoy")[1:]],
            "bbc": [*body("harbour"), "(With Reuters inputs)"],
        }
    )
    assert plain_bar(specs) == (2, 2, "print")
    assert view(verify(specs).results[0]) == (1, 1, "forming")


def test_the_same_text_at_two_outlets_is_one_place_whatever_the_credit() -> None:
    page = body("buoy", 20)
    specs = copy_story({"bbc": page, "dw": [body("lead")[0], *page[2:18], "A closing line."]})
    assert plain_bar(specs) == (2, 2, "print")
    assert view(verify(specs).results[0]) == (1, 1, "forming")


def test_independent_pages_keep_the_story_in_print_with_its_texts() -> None:
    quote = "We will not rest until every reading beside every pier is checked twice."
    specs = copy_story(
        {
            "bbc": [quote, *body("harbour"), "Photo: Reuters"],
            "dw": [*body("estuary"), quote],
        }
    )
    out = verify(specs)
    (result,) = out.results
    assert view(result) == (2, 2, "print") == plain_bar(specs)
    assert result.copies.empty
    assert set(result.texts) == {item_id("bbc"), item_id("dw")}


def test_a_passing_attribution_does_not_make_a_copy() -> None:
    told = "Divers told Reuters the lantern buoy had drifted, and Reuters reported the same."
    specs = copy_story({"bbc": [told, *body("harbour")], "dw": [*body("estuary"), told]})
    assert view(verify(specs).results[0]) == (2, 2, "print")


def test_a_page_that_could_not_be_downloaded_keeps_todays_count() -> None:
    page = ["PARIS (AFP) - " + body("buoy")[0], *body("buoy")[1:]]
    specs = copy_story({"bbc": page, "dw": page})
    web = Web(specs)
    del web.pages[("dw.example", "/dw")]  # dw answers 404
    out = verify(specs, web=web)
    assert view(out.results[0]) == (2, 2, "print") == plain_bar(specs)
    assert set(out.results[0].copies.credits) == {item_id("bbc")}  # one page alone merges nothing


def test_a_paywalled_page_is_not_read_and_keeps_todays_count() -> None:
    paywalled = next(s.id for s in REGISTRY.sources if s.paywalled and s.role == "evidence")
    page = ["PARIS (AFP) - " + body("buoy")[0], *body("buoy")[1:]]
    specs = copy_story({"bbc": page, "wall": page}, sources={"wall": paywalled})
    out = verify(specs)
    assert not out.web.fetched("wall")
    assert view(out.results[0]) == (2, 2, "print")


def test_a_page_blocked_by_robots_is_not_read_and_keeps_todays_count() -> None:
    page = ["PARIS (AFP) - " + body("buoy")[0], *body("buoy")[1:]]
    specs = copy_story({"bbc": page, "dw": page})
    specs[1]["robots"] = "User-agent: *\nDisallow: /"
    out = verify(specs)
    assert not out.web.fetched("dw")
    assert view(out.results[0]) == (2, 2, "print")


def test_an_excerpt_is_never_compared_as_page_text() -> None:
    """The fallback for a failed page is the feed's excerpt: too short to fingerprint, and the
    headline/excerpt credit rules of A2 already ran on it."""
    specs = copy_story({"bbc": body("buoy"), "dw": body("buoy")})
    for spec in specs:
        spec["page"] = None
        spec["excerpt"] = "Short excerpt."
    out = verify(specs)
    assert view(out.results[0]) == plain_bar(specs) == (2, 2, "print")


def test_copies_leave_independent_outlets_in_the_story_counted() -> None:
    specs = copy_story(
        {
            "bbc": ["By PTI", *body("buoy")],
            "dw": ["By PTI", *body("harbour")],
            "cbc": body("estuary"),
        }
    )
    out = verify(specs)
    assert plain_bar(specs) == (3, 3, "print")
    assert view(out.results[0]) == (2, 2, "print")
    assert set(out.results[0].texts) == {item_id(n) for n in ("bbc", "dw", "cbc")}


def test_copy_detection_is_logged_without_page_text() -> None:
    specs = copy_story({"bbc": ["By AFP", *body("buoy")], "dw": ["By AFP", *body("harbour")]})
    out = verify(specs)
    line = log_event(out.ctx, "verify.copies")
    assert line == {
        "checked": 1,
        "with_evidence": 1,
        "lowered": 1,
        "forming": 1,
    }
    assert "buoy" not in "".join(str(entry) for entry in log_lines(out.ctx))


def _fact(items: Sequence[str], quote_by: dict[str, str]) -> ProposedFact:
    return ProposedFact(
        text="Lantern from Northwind Labs has 40 billion parameters",
        entities=("Northwind Labs", "Lantern"),
        number="40 billion parameters",
        attributed_to=None,
        stated_by=tuple(ProposedQuote(item_id(i), quote_by[i]) for i in items),
    )


def _fact_story() -> tuple[list[dict[str, Any]], dict[str, str]]:
    said = {
        "bbc": "Northwind Labs released Lantern, a model with 40 billion parameters.",
        "dw": "Lantern from Northwind Labs has 40 billion parameters, with open weights.",
        "cbc": "Lantern, from Northwind Labs, has 40 billion parameters.",
    }
    specs = copy_story(
        {
            "bbc": ["By PTI", said["bbc"], *body("buoy")],
            "dw": ["By PTI", said["dw"], *body("harbour")],
            "cbc": [said["cbc"], *body("estuary")],
        }
    )
    return specs, said


def test_a_fact_stated_only_by_two_copies_of_one_agency_is_a_claim() -> None:
    specs, said = _fact_story()
    fact = _fact(["bbc", "dw"], said)
    (result,) = verify(specs, extractor=FakeExtractor([fact])).results
    assert view(result) == (2, 2, "print")
    (labelled,) = result.facts
    assert labelled.label == "claim"  # two PTI copies are one source
    # Without the page evidence the same two quotes confirm it: the old count is the ceiling.
    plain = verify(
        [{**s, "page": [p for p in s["page"] if p != "By PTI"]} for s in specs],
        extractor=FakeExtractor([fact]),
    ).results[0]
    assert [f.label for f in plain.facts] == ["confirmed"]


def test_a_fact_stated_by_a_copy_and_an_independent_outlet_is_confirmed() -> None:
    specs, said = _fact_story()
    fact = _fact(["bbc", "cbc"], said)
    (result,) = verify(specs, extractor=FakeExtractor([fact])).results
    assert [f.label for f in result.facts] == ["confirmed"]


def test_copy_detection_is_the_same_with_the_ai_off() -> None:
    specs, _ = _fact_story()
    on = verify(specs, extractor=FakeExtractor()).results[0]
    off = verify(specs, no_ai=True).results[0]
    assert view(on) == view(off)
    assert on.copies == off.copies


@settings(
    max_examples=60,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(stories(), st.data())
def test_page_evidence_never_raises_a_count_or_prints_a_forming_story(
    specs: list[dict[str, Any]], data: st.DataObject
) -> None:
    """FR-BAR-08: whatever the pages say, the counts are at most today's and never Print when
    today's bar is Forming."""
    pages: list[list[str] | None] = [
        None,
        ["Too short to fingerprint."],
        ["By AFP", *body("buoy")],
        ["PARIS (AFP) - " + body("harbour")[0], *body("harbour")[1:]],
        body("buoy"),
        body("estuary"),
    ]
    for spec in specs:
        spec["page"] = data.draw(st.sampled_from(pages))
    if not any(s["kept"] for s in specs):
        return
    plain_places, plain_independent, plain = plain_bar(specs)
    ctx = make_ctx()
    (result,) = run(
        ctx,
        [candidate_of(specs)],
        [make_item(s) for s in specs],
        REGISTRY,
        fetcher=make_fetcher(Web(specs), ctx),
    )
    assert result.places_found <= plain_places
    assert result.independent_count <= plain_independent
    assert (result.places_found >= 1) == (plain_places >= 1)
    assert result.verified == (plain_independent >= 1)
    if plain == "forming":
        assert result.bar == "forming"
