"""A5 Historian and the Story Memory write (T-M4-01/02/03): offline, FakeProvider only."""

import io
import json
from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from pipeline.agents.a4_verifier import VerifiedCandidate
from pipeline.agents.a5_historian import HistoryResult, run
from pipeline.ai.jobs import build_jobs
from pipeline.ai.providers import ProviderSet
from pipeline.ai.providers.fake import FakeProvider, Outcome, ok, unavailable
from pipeline.ai.router import Router
from pipeline.clock import FrozenClock, edition_key_at
from pipeline.config import load_config
from pipeline.context import RunContext
from pipeline.local_models.fakes import FakeEmbedder, FakeEntityExtractor
from pipeline.rules.bar import decide_bar
from pipeline.schemas import Fact, Item, Registry, SourceRef, Story, StoryMemory
from pipeline.schemas.story import TimelineEntry
from pipeline.stores import MemoryStore, Stores
from pipeline.stores.memory import remember

CONFIG = load_config()
DAY = timedelta(days=1)
D1 = datetime(2026, 12, 7, 1, tzinfo=UTC)
EMPTY = StoryMemory(schema_version=1, stories=[])
_EXAMPLE = Registry.model_validate_json(
    (Path(__file__).resolve().parents[1] / "fixtures/schemas/registry.json").read_bytes()
)
OWNERS = ["owner-0", "owner-1", "owner-2"]
_EVIDENCE = next(s for s in _EXAMPLE.sources if s.role == "evidence")
REGISTRY = _EXAMPLE.model_copy(
    update={
        "sources": [
            _EVIDENCE.model_copy(update={"id": f"source-{n}", "owner_group": owner})
            for n, owner in enumerate(OWNERS)
        ]
    }
)
NAMES = FakeEntityExtractor(
    dict.fromkeys(("Acme", "Borealis", "Texas", "Ohio", "Zenith", "Atlas"), "ORG")
)
BASE = "Acme agrees to buy chip maker Borealis"
OFFER = "Acme will buy Borealis for $5 billion"
RAISED = "Acme raised its Borealis offer to $6 billion"
type Entry = tuple[VerifiedCandidate, list[Item]]


def entry(
    number: int,
    headlines: Sequence[str],
    at: datetime,
    *,
    facts: Sequence[Fact] = (),
    old: Sequence[Item] = (),
) -> Entry:
    """A candidate with one new evidence article per headline (each its own owner) plus `old`."""
    new = [
        Item(
            id=f"{number:08x}{n:04x}",
            source_id=f"source-{n}",
            owner_group=OWNERS[n],
            role="evidence",
            url=f"https://source-{n}.example/{number}",
            headline=headline,
            excerpt="",
            published_at=at - timedelta(hours=2),
            republished_of=None,
            kept=True,
            drop_reason=None,
            section_hints=[],
            labels=[],
        )
        for n, headline in enumerate(headlines, len(old))
    ]
    items = [*old, *new]
    decision = decide_bar(len(items), len(items))
    candidate = VerifiedCandidate(
        candidate_id=f"{number:012x}",
        event_hint=items[-1].headline,
        item_ids=tuple(i.id for i in items),
        places_found=len(items),
        independent_count=len(items),
        verified=decision.verified,
        bar=decision.bar,
        facts=tuple(facts),
    )
    return candidate, items


def fact(number: int, text: str, fid: str = "f1", claimed_by: str | None = None) -> Fact:
    return Fact(
        id=fid,
        text=text,
        entities=["Acme", "Borealis"],
        value=None,
        unit=None,
        label="claim" if claimed_by else "confirmed",
        claimed_by=claimed_by,
        values=[],
        source_item_ids=[f"{number:08x}0000", f"{number:08x}0001"],
    )


def history(
    memory: StoryMemory, at: datetime, *entries: Entry, ai: Sequence[Outcome] | None = None
) -> tuple[HistoryResult, int, str]:
    """The result, the number of provider calls and the log. `ai` None is a build without AI."""
    providers = CONFIG.providers
    fakes: dict[str, FakeProvider] = {
        name: FakeProvider(name, maker=name) for name in providers.providers
    }
    for fake in fakes.values():
        fake.script(*(ai or ()))
    stream = io.StringIO()
    clock = FrozenClock(at)
    router = Router(
        providers, ProviderSet(dict(fakes), {}), build_jobs(), clock=clock, sleep=lambda _s: None
    )
    ctx = RunContext.create(
        edition_key_at(at),
        config=CONFIG,
        stores=object(),
        ai=router,
        clock=clock,
        environ={},
        log_stream=stream,
        no_ai=ai is None,
    )
    result = run(
        ctx,
        [c for c, _ in entries],
        [i for _, items in entries for i in items],
        REGISTRY,
        memory,
        embedder=FakeEmbedder(),
        extractor=NAMES,
    )
    return result, sum(len(f.calls) for f in fakes.values()), stream.getvalue()


def stories_of(
    result: HistoryResult, entries: Sequence[Entry], at: datetime, *, important: bool = True
) -> list[Story]:
    """What the orchestrator makes of A5's result."""
    by_id = {c.candidate_id: items for c, items in entries}
    out = []
    for c in result.kept:
        past, items = result.stories[c.candidate_id], by_id[c.candidate_id]
        first = min(i.published_at for i in items)
        sources = [
            SourceRef(
                outlet=i.source_id,
                url=i.url,
                title=i.headline,
                published_at=i.published_at,
                why="Reports it",
                item_id=i.id,
            )
            for i in items
        ]
        out.append(
            Story(
                id=past.story_id,
                section="tech",
                status=past.status,
                important=important,
                first_seen=min(first, past.first_seen or first),
                updated=max(i.published_at for i in items),
                item_ids=list(c.item_ids),
                independent_count=c.independent_count,
                places_found=c.places_found,
                verified=c.verified,
                bar=c.bar,
                facts=list(c.facts),
                timeline=list(past.timeline) or [TimelineEntry(at=at, text=c.event_hint)],
                headline=c.event_hint,
                bullets=[],
                sources=sources,
                written_by="plain",
                ai_provider=None,
                rank_score=1.0,
                previous_edition=past.previous_edition,
                brief=None,
            )
        )
    return out


def save(memory: StoryMemory, stories: Sequence[Story], at: datetime) -> StoryMemory:
    return remember(memory, stories, now=at, retention_days=7, max_facts=84)


def printed(first: Entry, *, important: bool = True) -> StoryMemory:
    """Memory after edition D1 printed `first`."""
    result, _, _ = history(EMPTY, D1, first)
    return save(EMPTY, stories_of(result, [first], D1, important=important), D1)


# ---- With facts -----------------------------------------------------------------------------


def test_three_edition_sequence() -> None:
    memory = printed(entry(1, [BASE, BASE], D1, facts=[fact(1, OFFER)]))

    d2 = D1 + DAY
    e2 = entry(2, [BASE, BASE], d2, facts=[fact(2, RAISED)])
    reply = ok(json.dumps({"y": True, "n": ["f1"], "c": "Acme raised the offer to $6 billion."}))
    r2, calls, _ = history(memory, d2, e2, ai=[reply])
    (story,) = stories_of(r2, [e2], d2)
    assert calls == 1
    assert r2.updates == {e2[0].candidate_id}
    assert story.id == memory.stories[0].id
    assert story.status == "update"
    assert story.previous_edition == "2026-12-07-daily"
    assert story.first_seen == memory.stories[0].first_seen
    assert [t.text for t in story.timeline] == ["Acme raised the offer to $6 billion.", BASE]
    memory = save(memory, [story], d2)
    assert save(memory, [story], d2) == memory
    assert [f.text for f in memory.stories[0].facts] == [RAISED, OFFER]
    assert len({f.id for f in memory.stories[0].facts}) == 2

    # E3: both known facts reworded, the older one included. No AI call is needed.
    d3 = d2 + DAY
    reworded = [
        fact(3, "Acme's bid for Borealis is now $6bn"),
        fact(3, "Acme at the start offered $5bn for Borealis", "f2"),
    ]
    r3, calls, _ = history(memory, d3, entry(3, [BASE, BASE], d3, facts=reworded), ai=[reply])
    assert calls == 0
    assert r3.kept == ()
    assert r3.repeats[0].story_id == story.id


def test_minor_story_with_new_facts_is_new_and_unlinked() -> None:
    memory = printed(entry(1, [BASE, BASE], D1, facts=[fact(1, OFFER)]), important=False)
    e2 = entry(1, [BASE, BASE], D1 + DAY, facts=[fact(1, RAISED)])  # even with its candidate ID
    reply = ok('{"y": true, "n": ["f1"], "c": "x"}')
    result, _, _ = history(memory, D1 + DAY, e2, ai=[reply])
    past = result.stories[e2[0].candidate_id]
    assert past.status == "new"
    assert past.timeline == ()
    assert past.previous_edition is None
    assert past.story_id != memory.stories[0].id
    assert history(memory, D1 + DAY, e2, ai=[reply])[0].stories == result.stories


def test_ai_saying_nothing_new_is_a_repeat() -> None:
    memory = printed(entry(1, [BASE, BASE], D1, facts=[fact(1, OFFER)]))
    e2 = entry(2, [BASE, BASE], D1 + DAY, facts=[fact(2, RAISED)])
    result, calls, _ = history(memory, D1 + DAY, e2, ai=[ok('{"y": false}')])
    assert calls == 1
    assert result.kept == ()


@pytest.mark.parametrize("ai", [None, [unavailable()] * 20])
@pytest.mark.parametrize(("text", "update"), [(RAISED, True), ("$5bn: Acme, Borealis", False)])
def test_ai_unavailable_uses_the_rule(ai: list[Outcome] | None, text: str, update: bool) -> None:
    memory = printed(entry(1, [BASE, BASE], D1, facts=[fact(1, OFFER)]))
    e2 = entry(2, [BASE, BASE], D1 + DAY, facts=[fact(2, text)])
    result, _, _ = history(memory, D1 + DAY, e2, ai=ai)
    assert bool(result.updates) == update
    assert len(result.repeats) == (not update)
    if update:
        (past,) = result.stories.values()
        assert past.timeline[0].text == RAISED


@pytest.mark.parametrize(
    ("claimed_by", "summary", "expected"),
    [
        (None, "Zenith raised the offer to $6 billion.", RAISED),  # a name no fact has
        (None, "Acme raised the offer to $9 billion.", RAISED),  # a figure no fact has
        ("Acme", "Acme raised the offer to $6 billion.", f"Acme: {RAISED}"),
    ],
)
def test_timeline_never_prints_an_unsupported_summary(
    claimed_by: str | None, summary: str, expected: str
) -> None:
    memory = printed(entry(1, [BASE, BASE], D1, facts=[fact(1, OFFER)]))
    e2 = entry(2, [BASE, BASE], D1 + DAY, facts=[fact(2, RAISED, claimed_by=claimed_by)])
    reply = ok(json.dumps({"y": True, "n": ["f1", "f9"], "c": summary}))
    result, _, _ = history(memory, D1 + DAY, e2, ai=[reply])
    (past,) = result.stories.values()
    assert past.timeline[0].text == expected


def test_one_update_per_printed_story() -> None:
    memory = printed(entry(1, [BASE, BASE], D1, facts=[fact(1, OFFER)]))
    at = D1 + DAY
    entries = [entry(n, [BASE, BASE], at, facts=[fact(n, RAISED)]) for n in (2, 3)]
    result, _, _ = history(memory, at, *entries)
    assert len(result.updates) == 1
    assert len(result.kept) == 2
    assert len({s.story_id for s in result.stories.values()}) == 2


# ---- No facts at all: the live paper without AI ---------------------------------------------


@pytest.mark.parametrize(
    ("headlines", "kept"),
    [
        ([BASE, BASE], 0),  # fresh articles, nothing new in them
        ([f"{BASE} for $6bn", f"{BASE} for $6 billion"], 1),  # a figure two owners agree on
        ([BASE, f"{BASE} for $6bn"], 0),  # only one owner has it
        ([f"{BASE} with Zenith", f"Zenith joins: {BASE}"], 1),  # a name two owners have
    ],
)
def test_without_facts_a_story_returns_only_with_corroborated_news(
    headlines: list[str], kept: int
) -> None:
    memory = printed(entry(1, [BASE, BASE], D1))
    e2 = entry(2, headlines, D1 + DAY)
    result, _, log = history(memory, D1 + DAY, e2)
    assert result.matched == 1
    assert len(result.kept) == kept
    assert not result.updates  # never an Update without facts
    if kept:
        assert result.kept == (e2[0],)  # A4's decision is untouched
    else:
        assert result.repeats[0].unseen_articles == 2  # dropped, but not silently
        assert "history.repeat" in log
        assert headlines[-1] in log


def test_articles_already_printed_are_a_repeat_whatever_the_headline() -> None:
    first = entry(1, [BASE, BASE], D1)
    late = entry(2, ["Chip deal shakes the whole industry"], D1 + DAY, old=first[1][:1])
    result, _, _ = history(printed(first), D1 + DAY, late)
    assert late[0].bar == "print"
    assert result.kept == ()


def test_an_older_article_with_another_figure_is_not_a_development() -> None:
    memory = printed(entry(1, [f"{BASE} for $6bn"] * 2, D1))
    stale, items = entry(2, [f"{BASE} for $5bn"] * 2, D1 + DAY)
    items = [i.model_copy(update={"published_at": D1 - timedelta(hours=5)}) for i in items]
    assert history(memory, D1 + DAY, (stale, items))[0].kept == ()


def test_facts_with_nothing_stored_to_compare_are_not_an_update() -> None:
    memory = printed(entry(1, [BASE, BASE], D1))  # printed without AI
    e2 = entry(2, [BASE, BASE], D1 + DAY, facts=[fact(2, OFFER)])
    result, calls, _ = history(memory, D1 + DAY, e2, ai=[ok('{"y": true, "n": ["f1"]}')])
    assert calls == 0
    assert result.kept == ()


@pytest.mark.parametrize(("headline", "kept"), [(BASE, 0), (f"{BASE} with Zenith", 1)])
def test_forming_card_of_a_printed_story(headline: str, kept: int) -> None:
    card = entry(2, [headline], D1 + DAY)
    result, _, _ = history(printed(entry(1, [BASE, BASE], D1)), D1 + DAY, card)
    assert card[0].bar == "forming"
    assert len(result.kept) == kept
    assert not result.updates


@pytest.mark.parametrize(
    ("first", "second", "matched"),
    [
        ("Acme recalls cars in Texas", "Zenith recalls cars in Ohio", 0),
        # Near-identical wording, but each names a place the other does not.
        (
            "Acme recalls some Atlas cars over faulty brakes in Texas",
            "Acme recalls some Atlas cars over faulty brakes in Ohio",
            0,
        ),
    ],
)
def test_similar_but_different_events_stay_apart(first: str, second: str, matched: int) -> None:
    memory = printed(entry(1, [first, first], D1))
    result, _, _ = history(memory, D1 + DAY, entry(2, [second, second], D1 + DAY))
    (past,) = result.stories.values()
    assert result.matched == matched
    assert past.status == "new"
    assert past.story_id != memory.stories[0].id


# ---- Retention and the store ----------------------------------------------------------------


@pytest.mark.parametrize(("days", "kept"), [(7, 0), (8, 1)])
def test_day_seven_is_a_repeat_and_day_eight_is_new(days: int, kept: int) -> None:
    memory = printed(entry(1, [BASE, BASE], D1))
    at = memory.stories[0].updated + days * DAY
    result, _, _ = history(memory, at, entry(2, [BASE, BASE], at))
    assert len(result.kept) == kept
    assert not result.updates


def test_building_the_same_edition_again_drops_nothing() -> None:
    first = entry(1, [BASE, BASE], D1)
    memory = printed(first)
    result, _, _ = history(memory, D1 + timedelta(hours=1), first)
    assert [s.story_id for s in result.stories.values()] == [memory.stories[0].id]


def test_memory_write_keeps_printed_stories_for_seven_days(tmp_path: Path) -> None:
    store = Stores.open(tmp_path, CONFIG).memory
    entries = [entry(1, [BASE, BASE], D1), entry(2, ["Zenith plans a thing"], D1)]
    stories = stories_of(history(EMPTY, D1, *entries)[0], entries, D1)
    assert len(stories) == 2
    assert store.save_edition(stories, D1)  # no memory file yet
    saved = store.path.read_bytes()
    assert store.save_edition(stories, D1)
    assert store.path.read_bytes() == saved
    assert not store.lkg_path.exists()
    (kept,) = store.read().stories
    assert kept.bar == "print"
    assert kept.important
    assert b'"brief"' not in saved
    assert store.save_edition([], kept.updated + 7 * DAY)
    assert store.read().stories
    assert store.save_edition([], kept.updated + 8 * DAY)
    assert not store.read().stories


def test_facts_of_earlier_versions_are_bounded() -> None:
    memory = printed(entry(1, [BASE, BASE], D1, facts=[fact(1, OFFER)]))
    e2 = entry(2, [BASE, BASE], D1 + DAY, facts=[fact(2, RAISED)])
    stories = stories_of(history(memory, D1 + DAY, e2)[0], [e2], D1 + DAY)
    after = remember(memory, stories, now=D1 + DAY, retention_days=7, max_facts=1)
    assert [f.text for f in after.stories[0].facts] == [RAISED]


@pytest.mark.parametrize("raw", [None, b"{broken", b'{"schema_version": 0, "stories": []}'])
def test_unusable_memory_never_fails_a_build(tmp_path: Path, raw: bytes | None) -> None:
    store = MemoryStore(tmp_path, retention_days=7, max_facts=84)
    if raw is not None:
        store.path.parent.mkdir(parents=True)
        store.path.write_bytes(raw)
    memory = store.load()
    assert memory == EMPTY
    assert store.prune(D1) == 0
    first = entry(1, [BASE, BASE], D1)
    result, _, _ = history(memory, D1, first)
    assert result.kept == (first[0],)
    assert store.save_edition(stories_of(result, [first], D1), D1)
    assert len(store.read().stories) == 1


def test_a_failed_write_is_reported_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = MemoryStore(tmp_path, retention_days=7, max_facts=84)

    def full(_doc: StoryMemory) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(store, "write", full)
    assert store.save_edition([], D1) is False


def test_candidates_are_passed_through_unchanged() -> None:
    first = entry(1, [BASE, BASE], D1)
    changed = replace(first[0], event_hint="Something else")
    result, _, _ = history(EMPTY, D1, (changed, first[1]))
    assert result.kept[0] is changed
