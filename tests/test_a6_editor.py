"""Offline A6 layout fixtures (T-M1-15, FR-SEC-01..05)."""

from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from io import StringIO
from json import loads
from pathlib import Path

import pytest
from ai_stubs import NullRouter

from pipeline.agents.a4_verifier import VerifiedCandidate
from pipeline.agents.a6_editor import Layout, run
from pipeline.clock import FrozenClock
from pipeline.config import SectionId, load_config
from pipeline.context import RunContext
from pipeline.rules.bar import decide_bar
from pipeline.rules.grouping import DoubtfulGroup
from pipeline.schemas import Edition, Item, Registry

NOW = datetime(2026, 12, 4, 1, tzinfo=UTC)
CONFIG = load_config()
EXAMPLE = Path(__file__).resolve().parents[1] / "fixtures/schemas/edition.json"
type Entry = tuple[VerifiedCandidate, list[Item]]


@pytest.fixture
def ctx() -> RunContext:
    return RunContext.create(
        "2026-12-04-daily",
        config=CONFIG,
        stores=object(),
        ai=NullRouter(),
        clock=FrozenClock(NOW),
        environ={},
    )


def _entry(
    number: int,
    headline: str,
    *,
    age: int = 0,
    places: int = 2,
    independent: int = 2,
) -> Entry:
    decision = decide_bar(places, independent)
    items = [
        Item(
            id=f"{number:08x}{i:04x}",
            source_id=f"source-{i}",
            owner_group=f"owner-{i}",
            role="evidence" if i < independent else "discovery",
            url=f"https://source-{i}.example/{number}",
            headline=headline,
            excerpt="",
            published_at=NOW - timedelta(minutes=age - i),
            republished_of=None,
            kept=True,
            drop_reason=None,
            section_hints=[],
            labels=[],
        )
        for i in range(places)
    ]
    return VerifiedCandidate(
        candidate_id=f"{number:012x}",
        event_hint=headline,
        item_ids=tuple(item.id for item in items),
        places_found=places,
        independent_count=independent,
        verified=decision.verified,
        bar=decision.bar,
    ), items


def _run(ctx: RunContext, *entries: Entry) -> Layout:
    return run(ctx, (story for story, _ in entries), (i for _, items in entries for i in items))


def _ids(entries: list[Entry]) -> list[str]:
    return [candidate.candidate_id for candidate, _ in entries]


@pytest.mark.parametrize("custom_caps", [False, True])
def test_layout_caps_no_padding_no_story_twice_and_section_order(
    ctx: RunContext,
    custom_caps: bool,
) -> None:
    if custom_caps:
        sections = ctx.config.sections.model_copy(
            update={"trending_size": 2, "section_cap": 4, "forming_cap": 2, "important_top_n": 1}
        )
        ctx = replace(ctx, config=ctx.config.model_copy(update={"sections": sections}))
    config = ctx.config.sections
    world = _entry(1, "An election result", age=2, places=3, independent=3)
    world[1][0].section_hints.append("world")
    tech = [_entry(i, "Acme releases a model", age=i) for i in range(10, 24)]
    research = [_entry(i, "Researchers publish a paper", age=i) for i in range(30, 33)]
    forming = [
        _entry(i, "Unconfirmed outage", age=i, places=6, independent=0) for i in range(40, 47)
    ]
    entries = [world, *tech, *research, *forming]
    result = _run(ctx, *reversed(entries))

    trending_tech = config.trending_size - 1
    assert result.trending == _ids([world, *tech[:trending_tech]])
    assert list(result.sections) == ["world", "tools_agents", "research", "tech", "industry_policy"]
    assert result.sections["world"] == result.sections["tools_agents"] == []
    assert result.sections["industry_policy"] == []
    assert result.sections["tech"] == _ids(tech[trending_tech : trending_tech + config.section_cap])
    assert result.sections["research"] == _ids(research)
    assert result.forming == _ids(forming[: config.forming_cap])
    assert all(result.stories[story_id].section == "tech" for story_id in result.trending[1:])
    shown = [
        *result.trending,
        *(s for ids in result.sections.values() for s in ids),
        *result.forming,
    ]
    assert len(shown) == len(set(shown))
    assert {key for key, story in result.stories.items() if story.important} == {
        *result.trending,
        *(key for ids in result.sections.values() for key in ids[: config.important_top_n]),
    }

    edition = Edition.model_validate_json(EXAMPLE.read_bytes())
    template = edition.trending[0]
    stories = {
        candidate.candidate_id: template.model_dump()
        | asdict(result.stories[candidate.candidate_id])
        | {
            "id": candidate.candidate_id[-10:],  # A9 publishes StoryIds, which are 10 hex digits.
            "bar": candidate.bar,
            "item_ids": list(candidate.item_ids),
            "independent_count": candidate.independent_count,
            "places_found": candidate.places_found,
            "verified": candidate.verified,
            "facts": [],
            "sources": [],
            "brief": None,
        }
        for candidate, _ in entries
    }
    Edition.model_validate(
        edition.model_dump()
        | {
            "trending": [stories[key] for key in result.trending],
            "sections": {
                section: [stories[key] for key in ids] for section, ids in result.sections.items()
            },
            "forming": [stories[key] for key in result.forming],
            "sections_unreachable": [],
        }
    )


@pytest.mark.parametrize(
    ("headline", "expected"),
    [
        ("Acme raises $50M", "industry_policy"),
        ("Acme RELEASES a model", "tech"),
        ("Acme sued over its model", "industry_policy"),
        ("Court hears a lawsuit as Acme ships a model", "industry_policy"),
        ("Researchers find a signal", "research"),
        ("Acme launches a coding agent", "tech"),
        ("Acme ships a refined model", "tech"),
    ],
)
def test_section_keyword_rules(ctx: RunContext, headline: str, expected: SectionId) -> None:
    entry = _entry(1, headline)
    layout = _run(ctx, entry)
    assert layout.trending == _ids([entry])
    assert layout.stories[layout.trending[0]].section == expected


@pytest.mark.parametrize(
    ("headline", "expected"),
    [
        ("Acme was sued over its model", "industry_policy"),
        ("Acme acquired a startup", "industry_policy"),
        ("Acme launched a model", "tech"),
        ("Acme shipped a model", "tech"),
        ("Acme unveiled a model", "tech"),
        ("Acme rolled out a model", "tech"),
    ],
)
def test_section_matches_past_tense_keywords(
    ctx: RunContext, headline: str, expected: SectionId
) -> None:
    entry = _entry(1, headline)
    assert _run(ctx, entry).stories[entry[0].candidate_id].section == expected


def test_company_agent_launch_beats_tools_source_hints(ctx: RunContext) -> None:
    entry = _entry(1, "Acme launched a coding agent")
    for item in entry[1]:
        item.section_hints.append("tools_agents")
    assert _run(ctx, entry).stories[entry[0].candidate_id].section == "tech"


@pytest.mark.parametrize("keyword", ["agent", "agents"])
def test_agent_keywords_beat_unrelated_source_hints(ctx: RunContext, keyword: str) -> None:
    entry = _entry(1, f"Coding {keyword} for offline diagrams")
    for item in entry[1]:
        item.section_hints.append("tech")
    assert _run(ctx, entry).stories[entry[0].candidate_id].section == "tools_agents"


@pytest.mark.parametrize(
    ("source_ids", "expected"),
    [
        (("bbc", "dw"), "world"),
        (("theverge", "techcrunch"), "tools_agents"),
    ],
)
def test_section_checks_world_news_sources_before_fallback(
    ctx: RunContext, source_ids: tuple[str, str], expected: SectionId
) -> None:
    candidate, items = _entry(1, "A result arrives overnight")
    items = [
        item.model_copy(update={"source_id": source_id})
        for item, source_id in zip(items, source_ids, strict=True)
    ]
    layout = run(ctx, [candidate], items)
    assert layout.stories[candidate.candidate_id].section == expected


def test_section_checks_current_registry_for_world_news_sources(ctx: RunContext) -> None:
    registry = Registry.model_validate_json(EXAMPLE.with_name("registry.json").read_bytes())
    source = registry.sources[0].model_copy(update={"id": "new-wire"})
    registry = Registry(schema_version=1, sources=[source])
    candidate, items = _entry(1, "A result arrives overnight")
    items[0] = items[0].model_copy(update={"source_id": source.id})

    layout = run(ctx, [candidate], items, registry=registry)

    assert layout.stories[candidate.candidate_id].section == "world"


@pytest.mark.parametrize(
    ("event_hint", "evidence_headline", "first_hints", "second_hints", "source_ids", "expected"),
    [
        (
            "FBI warns AI can automate attacks",
            "Officials warn of automated attacks",
            ["world"],
            ["world"],
            ("bbc", "dw"),
            "tech",
        ),
        (
            "Companies vow to speed up a security upgrade",
            "Anthropic and OpenAI promise faster encryption upgrades",
            ["world", "industry_policy"],
            ["world", "research"],
            ("bbc", "dw"),
            "tech",
        ),
        (
            "Officials assess a DATA BREACH",
            "Officials assess the incident",
            ["world", "industry_policy"],
            ["world"],
            ("bbc", "dw"),
            "industry_policy",
        ),
        (
            "Landmark skyscraper in Riyadh hit by Houthi rebels",
            "Rebels hit a skyscraper in Riyadh",
            ["world", "industry_policy"],
            ["industry_policy"],
            ("bbc", "ft"),
            "world",
        ),
        (
            "Stock exchange closes early",
            "Trading ends early at the stock exchange",
            ["world", "industry_policy"],
            ["industry_policy"],
            ("cnbc", "ft"),
            "industry_policy",
        ),
        (
            "Officials report an AIR strike",
            "AID convoy crosses border near Ai",
            ["world", "industry_policy"],
            ["industry_policy"],
            ("bbc", "ft"),
            "world",
        ),
        (
            "Apple growers assess crop damage in Taiwan",
            "Aid teams target a town under a cloud of ash",
            ["world", "industry_policy"],
            ["industry_policy"],
            ("bbc", "ft"),
            "world",
        ),
        (
            "Parliament holds an emergency session",
            "Lawmakers meet overnight",
            ["industry_policy"],
            ["world", "industry_policy"],
            ("bbc", "ft"),
            "industry_policy",
        ),
        (
            "Court hears a border dispute",
            "Judges hear arguments in the dispute",
            ["world"],
            ["world"],
            ("bbc", "dw"),
            "industry_policy",
        ),
        (
            "Officials issue an update after the earthquake",
            "Officials assess earthquake damage",
            ["world"],
            ["world"],
            ("bbc", "dw"),
            "world",
        ),
    ],
)
def test_section_topic_and_source_rules(
    ctx: RunContext,
    event_hint: str,
    evidence_headline: str,
    first_hints: list[SectionId],
    second_hints: list[SectionId],
    source_ids: tuple[str, str],
    expected: SectionId,
) -> None:
    candidate, items = _entry(1, event_hint)
    items = [
        item.model_copy(
            update={"headline": evidence_headline, "source_id": source_id, "section_hints": hints}
        )
        for item, source_id, hints in zip(
            items, source_ids, (first_hints, second_hints), strict=True
        )
    ]
    assert _run(ctx, (candidate, items)).stories[candidate.candidate_id].section == expected


def test_tech_topics_keep_stories_in_layout_when_world_is_full(ctx: RunContext) -> None:
    config = ctx.config.sections
    world_count = config.trending_size + config.section_cap
    world = [_entry(i, "Voters go to the polls", age=i) for i in range(world_count)]
    tech = [
        _entry(world_count, "FBI warns AI is helping hackers automate attacks", age=world_count),
        _entry(world_count + 1, "Two companies plan faster encryption", age=world_count + 1),
    ]
    for _, items in [*world, *tech]:
        items[0] = items[0].model_copy(update={"source_id": "bbc", "section_hints": ["world"]})

    layout = _run(ctx, *world, *tech)

    assert layout.trending == _ids(world[: config.trending_size])
    assert layout.sections["world"] == _ids(world[config.trending_size :])
    assert layout.sections["tech"] == _ids(tech)
    shown = [
        *layout.trending,
        *(key for ids in layout.sections.values() for key in ids),
        *layout.forming,
    ]
    assert sorted(shown) == sorted(_ids([*world, *tech]))


def test_section_hints_break_ties_then_evidence_hints_win(ctx: RunContext) -> None:
    entry = _entry(1, "Researchers release a study on developer tools", places=3, independent=1)
    evidence, discovery, other = entry[1]
    evidence.section_hints.append("research")
    discovery.section_hints.append("tools_agents")
    assert _run(ctx, entry).stories[entry[0].candidate_id].section == "research"
    other.section_hints.append("tools_agents")
    assert _run(ctx, entry).stories[entry[0].candidate_id].section == "tools_agents"


def test_rank_ties_use_earliest_item_then_candidate_id(ctx: RunContext) -> None:
    config = ctx.config.sections
    scoring = config.scoring.model_copy(
        update={"weights": config.scoring.weights.model_copy(update={"recency": 0.0})}
    )
    sections = config.model_copy(update={"scoring": scoring})
    ctx = replace(ctx, config=ctx.config.model_copy(update={"sections": sections}))
    later = _entry(1, "Acme releases a model", age=10)
    first = _entry(2, "Acme releases a model", age=30)
    second = _entry(3, "Acme releases a model", age=30)
    first = replace(first[0], item_ids=tuple(reversed(first[0].item_ids))), first[1]
    assert _run(ctx, later, second, first).trending == _ids([first, second, later])


def test_rank_counts_only_confirmed_facts_and_updates_of_important(ctx: RunContext) -> None:
    template = Edition.model_validate_json(EXAMPLE.read_bytes()).trending[0]
    entry = _entry(1, "Acme releases a model", age=0)
    candidate = replace(entry[0], facts=tuple(template.facts))
    result = run(ctx, [candidate], entry[1], updates_of_important={candidate.candidate_id})
    weights = ctx.config.sections.scoring.weights
    assert result.stories[candidate.candidate_id].rank_score == pytest.approx(
        2 * weights.independent_count
        + 2 * weights.places_found
        + 2 * weights.coverage
        + weights.recency
        + weights.update_of_important
        + 2 * weights.confirmed_facts
    )


def test_coverage_counts_capped_evidence_owners_without_changing_bar(ctx: RunContext) -> None:
    entries = [
        _entry(1, "A ferry route reopens", age=60),
        _entry(2, "Ferries resume island services", places=1, independent=1),
        _entry(3, "An airport adds flights", places=3),
        _entry(4, "Commuters report ferries running again", places=1, independent=0),
    ]
    printed, forming, unrelated, discovery = (candidate for candidate, _ in entries)
    items = [item for _, members in entries for item in members]
    # The other clusters have one new evidence owner and one discovery owner.
    items[2] = items[2].model_copy(update={"owner_group": "owner-new"})
    items[-1] = items[-1].model_copy(update={"owner_group": "owner-discovery"})
    group = DoubtfulGroup((printed.item_ids, forming.item_ids, discovery.item_ids))
    candidates = [printed, forming, unrelated, discovery]
    original = [(c.bar, c.independent_count, c.verified) for c in candidates]
    baseline = run(ctx, candidates, items)
    ranked = run(ctx, candidates, items, doubtful_groups=[group])

    assert baseline.trending == _ids([entries[2], entries[0]])
    assert ranked.trending == _ids([entries[0], entries[2]])
    weight = ctx.config.sections.scoring.weights.coverage
    assert ranked.stories[printed.candidate_id].rank_score == pytest.approx(
        baseline.stories[printed.candidate_id].rank_score + weight
    )
    assert ranked.stories[forming.candidate_id].rank_score == pytest.approx(
        baseline.stories[forming.candidate_id].rank_score + 2 * weight
    )
    assert ranked.stories[unrelated.candidate_id] == baseline.stories[unrelated.candidate_id]
    assert [(c.bar, c.independent_count, c.verified) for c in candidates] == original
    assert original == [
        ("print", 2, True),
        ("forming", 1, True),
        ("print", 2, True),
        ("forming", 0, False),
    ]

    sections = ctx.config.sections
    scoring = sections.scoring.model_copy(update={"coverage_cap": 2})
    config = ctx.config.model_copy(
        update={"sections": sections.model_copy(update={"scoring": scoring})}
    )
    capped = run(replace(ctx, config=config), candidates, items, doubtful_groups=[group])
    assert (
        capped.stories[printed.candidate_id].rank_score
        == baseline.stories[printed.candidate_id].rank_score
    )


def test_topic_caps_refill_slots_and_count_hidden_candidates() -> None:
    log = StringIO()
    sections = CONFIG.sections.model_copy(update={"trending_size": 1, "section_cap": 1})
    ctx = RunContext.create(
        "2026-12-04-daily",
        config=CONFIG.model_copy(update={"sections": sections}),
        stores=object(),
        ai=NullRouter(),
        clock=FrozenClock(NOW),
        environ={},
        log_stream=log,
    )
    winner = _entry(1, "A storm shuts a bridge")
    runner_up = _entry(2, "Storm closes a crossing", age=1)
    hidden = _entry(3, "Traffic stops at a flooded bridge", places=1, independent=1)
    replacement = _entry(4, "A hospital opens a new ward", age=2)
    over_cap = _entry(5, "A bus route reopens", age=3)
    can_form = _entry(6, "A bus operator resumes service", places=1, independent=1)
    duplicate_forming = _entry(
        7, "Buses run again near the terminal", places=1, independent=1, age=1
    )
    groups = [
        DoubtfulGroup(tuple(c.item_ids for c, _ in [winner, runner_up, hidden])),
        DoubtfulGroup(tuple(c.item_ids for c, _ in [over_cap, can_form, duplicate_forming])),
    ]
    entries = [winner, runner_up, hidden, replacement, over_cap, can_form, duplicate_forming]
    result = run(
        ctx,
        [c for c, _ in entries],
        [i for _, members in entries for i in members],
        doubtful_groups=groups,
    )

    assert result.trending == _ids([winner])
    assert result.sections["tools_agents"] == _ids([replacement])
    assert result.forming == _ids([can_form])
    event = loads(log.getvalue().splitlines()[-1])
    assert event["data"]["over_topic"] == 3
    assert event["data"]["over_cap"] == 1


def test_forming_writer_attempts_only_eligible_cards_until_full(ctx: RunContext) -> None:
    sections = ctx.config.sections.model_copy(update={"forming_cap": 2})
    ctx = replace(ctx, config=ctx.config.model_copy(update={"sections": sections}))
    printed = _entry(1, "Ballot counting begins")
    duplicate = _entry(2, "Officials begin counting ballots", places=1, independent=1)
    failed = _entry(3, "A storm shuts the port", age=1, places=1, independent=1)
    fallback = _entry(4, "The port closes during the storm", age=2, places=1, independent=1)
    next_topic = _entry(5, "A bus route reopens", age=3, places=1, independent=1)
    over_cap = _entry(6, "A school closes", age=4, places=1, independent=1)
    entries = [printed, duplicate, failed, fallback, next_topic, over_cap]
    attempts: list[str] = []

    def write(key: str) -> bool:
        attempts.append(key)
        return key != failed[0].candidate_id

    result = run(
        ctx,
        [c for c, _ in entries],
        [i for _, members in entries for i in members],
        doubtful_groups=[
            DoubtfulGroup((printed[0].item_ids, duplicate[0].item_ids)),
            DoubtfulGroup((failed[0].item_ids, fallback[0].item_ids)),
        ],
        accept_forming=write,
    )

    assert result.forming == _ids([fallback, next_topic])
    assert attempts == _ids([failed, fallback, next_topic])


@pytest.mark.parametrize(
    ("headline", "path"),
    [
        ("The club names a new coach", "/NEWS/Sport/result"),
        ("The club names a new coach", "/news/football"),
        ("Readers choose a favorite café", "/lifestyle/story"),
        ("A singer announces a tour", "/celebrity/story"),
        ("Taxes should rise this year", "/opinion/story"),
        ("How the bridge was built", "/news/story"),
        ("What we know about the ballot", "/news/story"),
        ("Who is the next mayor", "/news/story"),
        ("Robin Ellis: A former pilot returns home", "/news/story"),
    ],
)
def test_soft_majority_yields_trending_and_forming_slots(
    ctx: RunContext, headline: str, path: str
) -> None:
    sections = ctx.config.sections.model_copy(update={"trending_size": 2, "forming_cap": 2})
    ctx = replace(ctx, config=ctx.config.model_copy(update={"sections": sections}))
    hard = _entry(1, "Officials reopen a bridge", age=60)
    tied = _entry(2, "Voters return to the polls", age=30, places=3, independent=2)
    tied[1][0] = tied[1][0].model_copy(
        update={"headline": headline, "url": f"https://example.com{path}"}
    )
    tied[1][2] = tied[1][0].model_copy(update={"id": tied[1][2].id, "role": "discovery"})
    soft = _entry(3, headline, places=6, independent=6)
    soft[1][:] = [item.model_copy(update={"url": f"https://example.com{path}"}) for item in soft[1]]
    hard_forming = _entry(4, "The bridge reopens to buses", age=60, places=1, independent=1)
    soft_forming = _entry(5, headline, places=1, independent=1)
    soft_forming[1][0] = soft_forming[1][0].model_copy(update={"url": f"https://example.com{path}"})
    extra_forming = _entry(6, "A hospital changes visiting hours", age=60, places=1, independent=1)

    layout = _run(ctx, hard, tied, soft, hard_forming, soft_forming, extra_forming)

    assert set(layout.trending) == set(_ids([hard, tied]))
    assert (
        layout.stories[soft[0].candidate_id].rank_score
        > layout.stories[hard[0].candidate_id].rank_score
    )
    assert soft[0].candidate_id in layout.sections["tools_agents"]
    assert layout.forming == _ids([hard_forming, extra_forming])
    fallback = _run(ctx, hard, soft, hard_forming, soft_forming)
    assert fallback.trending == _ids([hard, soft])
    assert fallback.forming == _ids([hard_forming, soft_forming])


@pytest.mark.parametrize("hint", ["tech", "tools_agents", "research"])
@pytest.mark.parametrize(("sources", "expected"), [("bbc", "world"), ("ft", "industry_policy")])
def test_only_tech_hints_cannot_move_general_business_evidence(
    ctx: RunContext, hint: SectionId, sources: str, expected: SectionId
) -> None:
    candidate, items = _entry(1, "A ferry approaches an island")
    items = [
        item.model_copy(update={"source_id": sources, "section_hints": [hint]}) for item in items
    ]
    assert _run(ctx, (candidate, items)).stories[candidate.candidate_id].section == expected


@pytest.mark.parametrize("topic", ["zero-day", "vulnerability", "ransomware", "spacecraft"])
def test_general_tech_topics_override_world_hints(ctx: RunContext, topic: str) -> None:
    candidate, items = _entry(1, f"Officials issue a statement about the {topic}")
    items[0] = items[0].model_copy(update={"source_id": "bbc", "section_hints": ["world"]})
    assert _run(ctx, (candidate, items)).stories[candidate.candidate_id].section == "tech"


def test_duplicate_candidate_id_is_rejected(ctx: RunContext) -> None:
    candidate, items = _entry(1, "Acme releases a model")
    with pytest.raises(ValueError, match=r"candidate ID.*appears more than once"):
        run(ctx, [candidate, candidate], items)


@pytest.mark.parametrize(
    ("headline", "source_ids", "expected"),
    [
        ("Founders charged in fraud: arrest update", ("bbc", "cnbc"), "world"),
        ("Cathedral windows unveiled after a long feud", ("bbc", "guardian"), "world"),
        ("Border agent hurt in crash", ("bbc", "guardian"), "world"),
        ("Samsung unveiled a folding tablet", ("bbc", "guardian"), "tech"),
        ("Acme unveiled a folding tablet", ("bbc", "theverge"), "tech"),
        ("Acme and Orbit call off merger", ("bbc", "guardian"), "industry_policy"),
    ],
)
def test_everyday_words_in_general_news_are_not_tech(
    ctx: RunContext, headline: str, source_ids: tuple[str, str], expected: SectionId
) -> None:
    candidate, items = _entry(1, headline)
    items = [
        item.model_copy(update={"source_id": source_id, "section_hints": ["world"]})
        for item, source_id in zip(items, source_ids, strict=True)
    ]
    assert run(ctx, [candidate], items).stories[candidate.candidate_id].section == expected
