"""A8 plain fallback writer (T-M1-16, FR-CNT-01..04, docs/blocks/a8-auditor.md).

Tiny synthetic stories, built in code, no network. The checks below never trust the writer:
each one re-runs the rules (`check_headline`, `check_bullets`, `unsupported_terms`) on what
the writer returned.
"""

import dataclasses
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any

import pytest

from pipeline.agents.a4_verifier import SourceText, VerifiedCandidate
from pipeline.agents.a8_auditor import FallbackResult, FallbackRules, PlainText, write_plain
from pipeline.config import Config, load_config
from pipeline.rules.entities import normalise_name
from pipeline.rules.headlines import check_headline, unconfirmed_numbers, unsupported_terms
from pipeline.rules.independence import CopyEvidence
from pipeline.rules.text_limits import (
    check_brief,
    check_bullets,
    check_source_reason,
    count_words,
    split_sentences,
)
from pipeline.schemas import Item, Registry, Source
from pipeline.schemas.source import SourceHealth
from pipeline.schemas.story import Fact, FactValue, Story

CONFIG: Config = load_config()
RULES = FallbackRules.from_config(CONFIG)
T0 = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)


def _registry(rename: dict[str, str] | None = None) -> Registry:
    names = rename or {}
    sources = [
        Source(
            id=s.id,
            name=names.get(s.id, s.name),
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
DISCOVERY = next(s.id for s in REGISTRY.sources if s.role == "discovery")
assert SOURCES["reuters"].tier == 1
assert SOURCES["aljazeera"].tier == 2


def item(
    name: str, source: str, headline: str, excerpt: str, minutes: int = 0, **extra: Any
) -> Item:
    spec = SOURCES[source]
    fields: dict[str, Any] = {
        "id": sha256(name.encode()).hexdigest()[:12],
        "source_id": spec.id,
        "role": spec.role,
        "url": f"https://{spec.id}.example/{name}",
        "headline": headline,
        "excerpt": excerpt,
        "published_at": T0 + timedelta(minutes=minutes),
        "owner_group": spec.owner_group,
        "republished_of": None,
        "kept": True,
        "drop_reason": None,
        "section_hints": [],
        "labels": [],
    }
    fields.update(extra)
    return Item.model_validate(fields)


def fact(
    fact_id: str,
    text: str,
    entities: list[str],
    label: str = "confirmed",
    *,
    ids: Sequence[str],
    value: float | None = None,
    unit: str | None = None,
    claimed_by: str | None = None,
    values: list[FactValue] | None = None,
) -> Fact:
    return Fact(
        id=fact_id,
        text=text,
        entities=entities,
        value=value,
        unit=unit,
        label=label,  # type: ignore[arg-type]
        claimed_by=claimed_by,
        values=values or [],
        source_item_ids=list(ids),
    )


def candidate(
    items: Sequence[Item],
    facts: Sequence[Fact] = (),
    *,
    hint: str = "Nepal raises flood death toll",
    texts: dict[str, SourceText] | None = None,
    copies: CopyEvidence | None = None,
) -> VerifiedCandidate:
    evidence = {i.owner_group for i in items if i.role == "evidence"}
    return VerifiedCandidate(
        candidate_id="c1",
        event_hint=hint,
        item_ids=tuple(i.id for i in items),
        places_found=max(len(evidence), 1),
        independent_count=len(evidence),
        verified=bool(evidence),
        bar="print" if len(evidence) >= 2 else "forming",
        facts=tuple(facts),
        texts=texts or {},
        copies=copies or CopyEvidence(),
    )


def run(
    items: Sequence[Item],
    facts: Sequence[Fact] = (),
    *,
    registry: Registry = REGISTRY,
    card_only: bool = False,
    **kwargs: Any,
) -> FallbackResult:
    return write_plain(
        candidate(items, facts, **kwargs), items, registry, RULES, card_only=card_only
    )


def evidence_text(items: Sequence[Item]) -> list[str]:
    return [f"{i.headline}\n{i.excerpt}" for i in items if i.role == "evidence"]


def written(result: FallbackResult) -> PlainText:
    assert result.text is not None, result.reasons
    return result.text


# ---- The Nepal story -------------------------------------------------------------------------

REUTERS_EXCERPT = (
    "Nepal's government raised the death toll from floods to 312 on Sunday. "
    "Nepal flood rescue teams are searching villages cut off by landslides in the west. "
    "Nepal officials said more flood rain is forecast for the region this week. "
    "Many Nepal flood homes were swept away by the water."
)
JAZEERA_EXCERPT = (
    "The death toll from floods in Nepal climbed to 312 on Sunday. "
    "Nepal flood rescue workers reached several villages cut off by landslides. "
    "The army says it has rescued 4,000 people. "
    "Damage is put at 5 million dollars."
)
BODY = (
    "Nepal flood rescue teams are searching villages in the west. Nepal officials said more "
    "flood rain is forecast. "
    "Many Nepal flood homes were swept away."
)
REUTERS = item(
    "r",
    "reuters",
    "Nepal raises flood death toll to 312 as search continues - Reuters",
    REUTERS_EXCERPT,
    minutes=10,
)
JAZEERA = item(
    "a",
    "aljazeera",
    "Nepal flood death toll climbs to 312 as rescuers search",
    JAZEERA_EXCERPT,
    minutes=0,
)
BOTH = (REUTERS, JAZEERA)
TOLL = fact(
    "f1",
    "Nepal flood death toll reached 312",
    ["Nepal"],
    ids=[REUTERS.id, JAZEERA.id],
    value=312.0,
)
ARMY = fact(
    "f2",
    "The army says it has rescued 4,000 people",
    ["army"],
    "claim",
    ids=[JAZEERA.id],
    value=4000.0,
    claimed_by="army",
)
NEPAL_FACTS = (TOLL, ARMY)


def assert_text_is_sound(
    result: FallbackResult, items: Sequence[Item], facts: Sequence[Fact]
) -> PlainText:
    """Re-run the rules on the result: nothing the writer says is trusted."""
    text = written(result)
    evidence = evidence_text(items)
    verdict = check_headline(text.headline, evidence, facts, RULES.headlines)
    assert verdict.passed, verdict.details
    assert check_bullets(text.bullets, CONFIG.limits) == ()
    assert len(text.bullets) == CONFIG.limits.bullets.count
    for bullet in text.bullets:
        assert unsupported_terms(bullet, evidence, RULES.headlines) == (), bullet
        assert unconfirmed_numbers(bullet, facts) == (), bullet
    if text.brief is not None:
        assert check_brief(text.brief.what, text.brief.why, CONFIG.limits, short=True) == ()
        assert unsupported_terms(text.brief.what, evidence, RULES.headlines) == ()
        assert unconfirmed_numbers(text.brief.what, facts) == ()
    assert text.written_by == "plain"
    return text


# ---- Headline: candidates, tiers, cleaning, the seven checks -------------------------------------


def test_headline_comes_from_tier_one_first_and_is_cleaned() -> None:
    text = assert_text_is_sound(run(BOTH, NEPAL_FACTS), BOTH, NEPAL_FACTS)
    # Reuters is tier 1 but published later than Al Jazeera (tier 2): the tier decides.
    assert text.headline == "Nepal raises flood death toll to 312 as search continues"
    assert text.headline_item_id == REUTERS.id


def test_a_failing_candidate_gives_way_to_the_next() -> None:
    first = item(
        "r2", "reuters", "Nepal toll hits 400 as rain continues across region", REUTERS_EXCERPT
    )
    result = run((first, JAZEERA), NEPAL_FACTS)
    text = assert_text_is_sound(result, (first, JAZEERA), NEPAL_FACTS)
    assert text.headline == JAZEERA.headline  # 400 is no confirmed fact (check 5)
    assert text.headline_item_id == JAZEERA.id


def test_the_same_tier_is_ordered_by_time() -> None:
    late = item("g", "guardian", "Nepal confirms flood death toll of 312 in the west", BODY, 30)
    early = item("b", "bbc", "Nepal raises flood death toll to 312 after landslides", BODY, 5)
    text = written(run((late, early), (TOLL,)))
    assert text.headline == early.headline


def test_a_claim_keeps_the_attribution_of_its_source() -> None:
    amazon = fact(
        "f3",
        "Amazon's model beats larger rivals on coding tests",
        ["Amazon", "rivals"],
        "claim",
        ids=[REUTERS.id],
        claimed_by="Amazon",
    )
    bare = item("m1", "reuters", "Amazon model beats larger rivals on coding tests today", BODY)
    said = item("m2", "guardian", "Model beats larger rivals on coding tests, Amazon says", BODY)
    both = run((bare, said), (amazon,))
    assert written(both).headline == said.headline
    assert written(both).headline_item_id == said.id
    only = run((bare,), (amazon,))
    assert only.dropped
    assert any("[6]" in reason for reason in only.reasons)


def test_every_fallback_headline_passes_all_seven_checks() -> None:
    cases = [
        (BOTH, NEPAL_FACTS),
        ((REUTERS,), (TOLL,)),
        ((JAZEERA,), ()),
        (
            (item("t", "bbc", "Apple Fined Over Music Streaming Rules In Europe Today", "x"),),
            (),
        ),
    ]
    produced = 0
    for items, facts in cases:
        result = run(items, facts)
        if result.text is None:
            continue
        produced += 1
        verdict = check_headline(result.text.headline, evidence_text(items), facts, RULES.headlines)
        assert verdict.passed, verdict.details
    assert produced >= 2


def test_no_headline_passes_without_facts_when_one_outlet_holds_the_number() -> None:
    result = run((REUTERS,), ())
    assert result.dropped
    assert any("[5]" in reason for reason in result.reasons)


def test_a_headline_without_numbers_needs_no_facts() -> None:
    plain = item(
        "p", "reuters", "Nepal rescuers search villages cut off by landslides", REUTERS_EXCERPT
    )
    other = item("p2", "aljazeera", "Another report", JAZEERA_EXCERPT)
    result = run((plain, other), ())
    assert written(result).headline == plain.headline


# ---- Bullets --------------------------------------------------------------------------------


def source_sentences(items: Sequence[Item]) -> set[str]:
    return {s for i in items for s in split_sentences(f"{i.excerpt}")}


def test_bullets_are_verbatim_source_sentences() -> None:
    text = assert_text_is_sound(run(BOTH, NEPAL_FACTS), BOTH, NEPAL_FACTS)
    assert set(text.bullets) <= source_sentences(BOTH)


def test_a_confirmed_fact_never_becomes_a_bullet_in_its_own_words() -> None:
    # A4 labelled "cancelled" confirmed, but both outlets say "delayed": the fact's text is
    # AI-written and the rules check only its names and numbers, so it is never printed.
    one = item(
        "c1",
        "reuters",
        "Acme expansion plan stirs debate in Ohio",
        "Acme delayed the expansion of its Ohio plant on Monday. Acme workers at the Ohio plant "
        "were told to stay home. Local officials will review the Acme expansion plan next week.",
        5,
    )
    two = item(
        "c2",
        "aljazeera",
        "Ohio plant expansion put off by Acme",
        "The company put off the expansion at its Ohio plant. Acme blamed supply problems at the "
        "Ohio plant. Union leaders asked Acme for a meeting about the expansion.",
        0,
    )
    wrong = fact("f20", "Acme cancelled the expansion", ["Acme"], ids=[one.id, two.id], value=None)
    items = (one, two)
    result = run(items, (wrong,), hint="Acme cancelled the expansion of its Ohio plant")
    text = assert_text_is_sound(result, items, (wrong,))
    assert set(text.bullets) <= source_sentences(items)
    assert all("cancel" not in bullet.casefold() for bullet in text.bullets)
    assert "Acme delayed the expansion of its Ohio plant on Monday." in text.bullets
    assert text.brief is None or "cancel" not in text.brief.what.casefold()


def test_no_bullet_has_a_figure_or_name_absent_from_the_evidence() -> None:
    items = (
        REUTERS,
        JAZEERA,
        item("x", "guardian", "Nepal confirms flood toll", "Ministers met in Kathmandu on Sunday."),
    )
    phantom = fact(
        "f9",
        "Globex pledged 9 million dollars",
        ["Globex"],
        ids=[items[0].id, items[1].id],
        value=9e6,
        unit="USD",
    )
    result = run(items, (*NEPAL_FACTS, phantom))
    text = assert_text_is_sound(result, items, (*NEPAL_FACTS, phantom))
    joined = " ".join(text.bullets)
    assert "Globex" not in joined
    assert "4,000" not in joined  # a claim's figure
    assert "5 million" not in joined  # a figure no confirmed fact holds


BAD_SENTENCES = [
    ("question", "Why did the river burst its banks so quickly?"),
    ("exclamation", "Rescuers worked through the night!"),
    ("hype", "A shocking number of villages were cut off."),
    ("unconfirmed_number", "Damage is put at 9 million dollars."),
    ("unattributed_claim", "Soldiers rescued 4,000 people overnight."),
    ("fragment", "and more rain to come."),
    ("leans", "It rose again overnight in the west."),
    ("cut", "Rescue workers were still searching the…"),
    ("no_stop", "Rescue workers were still searching villages"),
    ("too_long", "Rescue " + "workers searched " * 12 + "villages."),
]


@pytest.mark.parametrize(("reason", "sentence"), BAD_SENTENCES, ids=[r for r, _ in BAD_SENTENCES])
def test_unusable_sentences_never_become_bullets(reason: str, sentence: str) -> None:
    # A sentence with no full stop runs into the next one, so it goes last.
    body = (
        f"Troops joined the effort. {sentence}"
        if reason == "no_stop"
        else f"{sentence} Troops joined the effort."
    )
    extra = item("x", "guardian", "Nepal confirms flood toll", body)
    soldiers = fact(
        "f4",
        "Soldiers rescued 4,000 people overnight",
        ["Soldiers"],
        "claim",
        ids=[extra.id],
        value=4000.0,
        claimed_by="Soldiers",
    )
    items = (REUTERS, JAZEERA, extra)
    facts = (TOLL, ARMY, soldiers)
    text = assert_text_is_sound(run(items, facts), items, facts)
    assert all(sentence.rstrip(".") not in bullet for bullet in text.bullets), reason


def test_an_attributed_claim_sentence_is_used_and_a_bare_one_is_not() -> None:
    saying = fact(
        "f5",
        "Soldiers rescued people overnight",
        ["Soldiers"],
        "claim",
        ids=[JAZEERA.id],
        claimed_by="Soldiers",
    )
    attributed = item(
        "x",
        "guardian",
        "Nepal confirms flood toll as troops join the effort",
        "Soldiers rescued people overnight in Nepal, Soldiers said. Troops joined the effort in "
        "Nepal. "
        "Nepal flood roads are closed in the west.",
        1,
    )
    bare = item(
        "y",
        "bbc",
        "Nepal flood rescue work goes on through the night",
        "Soldiers rescued people overnight in Nepal. Nepal flood rain is forecast in the west. "
        "Nepal flood rivers are rising fast.",
        2,
    )
    items = (attributed, bare)
    result = run(items, (saying,), hint="Soldiers rescued people overnight in Nepal")
    text = assert_text_is_sound(result, items, (saying,))
    assert "Soldiers rescued people overnight in Nepal, Soldiers said." in text.bullets
    assert "Soldiers rescued people overnight in Nepal." not in text.bullets


def test_a_sentence_stating_one_of_differing_figures_is_never_used() -> None:
    values = [
        FactValue(value=312.0, unit=None, source_item_id=REUTERS.id),
        FactValue(value=320.0, unit=None, source_item_id=JAZEERA.id),
    ]
    differ = fact(
        "f6",
        "Nepal flood death toll reached 312",
        ["Nepal"],
        "figures_differ",
        ids=[REUTERS.id, JAZEERA.id],
        values=values,
    )
    extra = item(
        "x",
        "guardian",
        "Nepal flood update from the western region today",
        "The toll in Nepal rose to 320 overnight. " + BODY,
    )
    items = (REUTERS, JAZEERA, extra)
    text = written(run(items, (differ,)))
    # Reuters' headline states 312 and the extra sentence states 320: neither may appear.
    assert text.headline == extra.headline
    shown = " ".join(text.bullets)
    assert "312" not in shown
    assert "320" not in shown


def test_a_figures_differ_fact_blocks_its_sentence_even_beside_a_confirmed_figure() -> None:
    values = [
        FactValue(value=312.0, unit=None, source_item_id=REUTERS.id),
        FactValue(value=320.0, unit=None, source_item_id=JAZEERA.id),
    ]
    differ = fact(
        "f6",
        "Nepal flood death toll reached 312",
        ["Nepal"],
        "figures_differ",
        ids=[REUTERS.id, JAZEERA.id],
        values=values,
    )
    extra = item(
        "x",
        "guardian",
        "Nepal flood update from the western region today",
        "The toll in Nepal rose to 312 overnight. " + BODY,
    )
    items = (extra, JAZEERA)
    text = written(run(items, (TOLL, differ)))
    assert all("312" not in bullet for bullet in text.bullets)


def test_the_same_headline_from_two_sources_is_tried_once() -> None:
    bad = "Nepal flood toll is shocking as rescue work continues in the west"
    one = item("s1", "reuters", f"{bad} - Reuters", BODY)
    two = item("s2", "aljazeera", bad, BODY)
    three = item("s3", "ndtv", "Nepal flood rescue work continues in the west", BODY, 5)
    text = written(run((one, two, three), ()))
    assert text.headline == three.headline
    assert text.headline_item_id == three.id


def test_bullets_come_from_two_sources_where_possible() -> None:
    long_one = item(
        "r3",
        "reuters",
        "Nepal flood toll rises as rescue teams search villages",
        "Nepal flood rescue teams search villages cut off by landslides. "
        "Nepal flood officials said more rain is forecast this week. "
        "Nepal flood teams reached villages in the west of the country.",
    )
    short_one = item(
        "a3",
        "aljazeera",
        "Nepal flood report from the western region today",
        "Nepal flood villages stay cut off in the west.",
    )
    items = (long_one, short_one)
    text = assert_text_is_sound(run(items, (), hint="Nepal flood rescue villages"), items, ())
    assert "Nepal flood villages stay cut off in the west." in text.bullets


def test_one_source_is_enough_when_it_is_all_there_is() -> None:
    only = item(
        "r4",
        "reuters",
        "Nepal rescuers search villages cut off by landslides",
        "Nepal flood rescue teams are searching villages in the west. Nepal officials said more "
        "flood rain is forecast. "
        "Many Nepal flood homes were swept away. Nepal flood roads remain closed across the "
        "region.",
    )
    text = assert_text_is_sound(run((only,)), (only,), ())
    assert len(text.bullets) == 3


def test_a_duplicate_sentence_is_used_once() -> None:
    sentence = "Nepal flood rescue teams are searching villages cut off by landslides in the west."
    one = item(
        "d1",
        "reuters",
        "Nepal rescuers search villages cut off by floods",
        f"{sentence} Nepal flood roads are closed.",
    )
    two = item(
        "d2",
        "aljazeera",
        "Nepal rescue update from the western region today",
        f"{sentence} Many Nepal flood homes were lost.",
    )
    text = written(run((one, two), ()))
    assert sum(sentence in bullet for bullet in text.bullets) == 1


def test_sentences_that_repeat_the_headline_are_skipped() -> None:
    one = item(
        "h1",
        "reuters",
        "Nepal rescuers search villages cut off by landslides",
        "Nepal rescuers search villages cut off by landslides. Nepal flood roads are closed in "
        "the west. "
        "Nepal officials said more flood rain is forecast. Many Nepal flood homes were swept away.",
    )
    assert one.excerpt.startswith(one.headline)  # the excerpt opens with the headline itself
    text = written(run((one,), ()))
    assert text.headline == one.headline
    shown = normalise_name(text.headline)
    assert all(normalise_name(b) != shown for b in text.bullets)
    assert all(shown not in normalise_name(b) for b in text.bullets)
    assert len(text.bullets) == 3


def test_a_source_sentence_that_states_a_confirmed_fact_is_used_verbatim() -> None:
    thin = item(
        "t1",
        "reuters",
        "Nepal rescuers search villages cut off by floods",
        "Nepal flood roads are closed in the west.",
    )
    thin2 = item(
        "t2",
        "aljazeera",
        "Nepal rescue update from the western region today",
        "Nepal officials said more flood rain is forecast.",
    )
    roads = fact(
        "f7",
        "Many Nepal flood homes were swept away in Nepal",
        ["Nepal"],
        ids=[thin.id, thin2.id],
    )
    items = (thin, thin2)
    text = written(run(items, (roads,)))
    assert set(text.bullets) == {thin.excerpt, thin2.excerpt}
    backed = item(
        "t3",
        "bbc",
        "Nepal rescue report from the western region today",
        "Many Nepal flood homes were swept away in Nepal.",
    )
    more = (thin, thin2, backed)
    text = written(run(more, (roads,)))
    assert "Many Nepal flood homes were swept away in Nepal." in text.bullets


def test_bullet_count_and_length_come_from_the_config() -> None:
    items = (REUTERS, JAZEERA)
    text = written(run(items, NEPAL_FACTS))
    assert len(text.bullets) == CONFIG.limits.bullets.count
    assert all(len(b) <= CONFIG.limits.bullets.max_chars for b in text.bullets)


def test_bullets_prefer_a_second_outlet_not_a_second_item() -> None:
    first = item(
        "o1",
        "reuters",
        "Nepal flood rescue teams search cut off villages",
        "Nepal flood rescue teams search villages cut off by landslides. "
        "Nepal flood rescue officials said more rain is forecast this week.",
        10,
    )
    second = item(
        "o2",
        "reuters",
        "Nepal flood rescue teams reach cut off villages",
        "Nepal flood rescue teams reached villages in the west of the country. "
        "Nepal flood rescue roads remain closed across the region.",
        5,
    )
    other = item(
        "o3",
        "bbc",
        "Report from the western region today",
        "Kathmandu is the capital of the country. Nepal flood villages stay cut off in the west.",
        0,
    )
    assert first.owner_group == second.owner_group != other.owner_group
    items = (first, second, other)
    text = assert_text_is_sound(run(items, (), hint="Nepal flood rescue teams villages"), items, ())
    assert "Nepal flood villages stay cut off in the west." in text.bullets


def test_a_sentence_that_may_hide_a_second_sentence_is_never_a_bullet() -> None:
    risky = "Nepal flood rescue teams moved to the U.S. The board approved the move."
    one = item(
        "u1",
        "reuters",
        "Nepal rescuers search villages cut off by landslides",
        f"{risky} Nepal flood roads are closed in the west. Nepal officials said more flood rain "
        f"is forecast. "
        "Many Nepal flood homes were swept away.",
    )
    two = item(
        "u2",
        "aljazeera",
        "Nepal rescue update from the western region today",
        "Nepal flood rescue teams reached several villages. Nepal flood roads are closed in the "
        "west.",
        5,
    )
    text = written(run((one, two), (), hint="Nepal flood rescue teams moved to the U.S. board"))
    assert all("U.S." not in bullet for bullet in text.bullets)


def test_an_ordinary_story_with_no_facts_is_still_written() -> None:
    # The first real paper is built with the AI off: no facts, so no number can be printed, but
    # an ordinary story with number-free headline and sentences must still get its text.
    one = item(
        "n1",
        "reuters",
        "Nepal rescuers search villages cut off by landslides - Reuters",
        "Dr. Rao said Nepal flood rescue teams are searching villages cut off by landslides in "
        "the west. "
        "Nepal officials said more flood rain is forecast for the region this week. "
        "Many Nepal flood homes were swept away by the water in several districts. "
        "Nepal flood roads and bridges remain closed in the worst hit areas, which slows the "
        "search.",
        5,
    )
    two = item(
        "n2",
        "aljazeera",
        "Flooding cuts off villages in western Nepal",
        "Nepal flood rescue workers reached several villages cut off by landslides. "
        "Local leaders asked for more boats and helicopters. Schools stay shut across the west.",
        0,
    )
    items = (one, two)
    text = assert_text_is_sound(run(items, ()), items, ())
    assert text.headline == "Nepal rescuers search villages cut off by landslides"
    assert len(text.bullets) == 3
    assert text.brief is not None


def test_a_claim_headline_without_its_claimant_is_not_used() -> None:
    patel = fact(
        "f21",
        "Mayor Patel says the new bridge opens after months of repairs",
        ["Mayor Patel"],
        "claim",
        ids=[REUTERS.id],
        claimed_by="Mayor Patel",
    )
    said_it = (
        "Mayor Patel said the bridge opens to traffic on Tuesday. "
        "Mayor Patel said months of repairs cost less than planned. "
        "Mayor Patel said the bridge repairs finished on time."
    )
    bare = item("b1", "reuters", "New bridge opens after months of repairs", said_it, 5)
    said = item(
        "b2",
        "aljazeera",
        "New bridge opens after months of repairs, Mayor Patel says",
        said_it,
        0,
    )
    hint = bare.headline
    assert run((bare,), (patel,), hint=hint).dropped
    assert written(run((bare, said), (patel,), hint=hint)).headline == said.headline


# ---- Real article text: notices, bios, headings, broken quotes, context -----------------------

TOPIC = "Nepal flood rescue teams villages"
GOOD_SENTENCES = (
    "Nepal flood rescue teams are searching villages cut off by landslides in the west. "
    "Nepal officials said more flood rain is forecast for the region this week. "
    "Many Nepal flood homes were swept away by the water in several districts."
)


def story(body: str, other: str = GOOD_SENTENCES) -> tuple[Item, Item]:
    """Two outlets; the first article has `body` as its opening paragraph(s)."""
    first = item("q1", "reuters", "Nepal flood rescue teams search villages", body, 5)
    second = item("q2", "aljazeera", "Nepal flood rescue workers reach villages", other, 0)
    return first, second


@pytest.mark.parametrize("count", range(4))
def test_plain_story_keeps_only_passing_bullets(count: int) -> None:
    passing = split_sentences(GOOD_SENTENCES)[:count]
    rejected = "Nepal flood rescue workers reached 300 villages."
    items = story(" ".join([rejected, *passing[:2]]), " ".join([rejected, *passing[2:]]))
    text = written(run(items, hint=TOPIC))
    assert text.headline == items[0].headline
    assert sorted(text.bullets) == sorted(passing)
    assert [source.url for source in text.sources] == [entry.url for entry in items]


def test_plain_story_drops_when_all_headlines_fail() -> None:
    first, second = story(GOOD_SENTENCES)
    items = (
        first.model_copy(update={"headline": f"{first.headline}?"}),
        second.model_copy(update={"headline": f"{second.headline}!"}),
    )
    result = run(items, hint=TOPIC)
    assert result.dropped
    assert result.reasons == ("headline: every candidate failed checks [2]",)


BOILERPLATE = [
    ("site_notice", "To watch this Nepal flood content, you may need to disable it on this site."),
    ("tracking", "To display this Nepal flood video, you must enable advertisement tracking."),
    ("cookies", "Nepal flood rescue teams page: we use cookies to improve your visit."),
    ("newsletter", "Subscribe to our newsletter for Nepal flood rescue teams updates."),
    (
        "bio_role_outlet",
        "Jane Roe is a Senior Content Producer at Reuters, where she covers Nepal flood rescue.",
    ),
    ("bio_frame", "Jane Roe is a reporter who covers Nepal flood rescue teams and villages."),
    (
        "bio_phrase",
        "In her time as a digital journalist, she has covered a Nepal flood rescue election.",
    ),
    ("bio_career", "There were brief periods away from the media industry for Nepal flood rescue."),
    (
        "quote_open",
        'Nepal flood rescue teams wrote in a post on X: "Villages are cut off.',
    ),
    (
        "quote_close",
        f"Our lives are not cheap{chr(0x201D)} a Nepal flood rescue villages official said.",
    ),
    ("bracket", "Nepal flood rescue teams (from several villages searched the west."),
    ("off_topic", "As minors, their names have not been publicly released."),
    ("quote_only", f"{chr(0x201C)}I never celebrate death,{chr(0x201D)} Munley said."),
    ("one_word_only", "Nepal officials spoke on Sunday."),
]


@pytest.mark.parametrize(("reason", "bad"), BOILERPLATE, ids=[r for r, _ in BOILERPLATE])
def test_boilerplate_never_becomes_a_bullet(reason: str, bad: str) -> None:
    # The bad sentence opens the article, so it would be the first bullet if it were allowed.
    items = story(f"{bad} {GOOD_SENTENCES}")
    text = written(run(items, (), hint=TOPIC))
    assert all(bad not in bullet for bullet in text.bullets), reason
    assert text.brief is None or bad not in text.brief.what, reason


def test_a_heading_never_glues_to_the_paragraph_under_it() -> None:
    body = "Why the Nepal flood warning comes now\nNepal flood rescue teams are searching villages."
    items = story(f"{body}\n{GOOD_SENTENCES}")
    text = written(run(items, (), hint=TOPIC))
    assert all("Why the" not in bullet for bullet in text.bullets)
    assert "Nepal flood rescue teams are searching villages." in text.bullets


def test_a_byline_or_caption_gives_no_sentence() -> None:
    body = f"By Jane Roe, Nepal flood reporter\nPhoto: Nepal flood rescue teams\n{GOOD_SENTENCES}"
    text = written(run(story(body), (), hint=TOPIC))
    assert all(not bullet.startswith(("By ", "Photo")) for bullet in text.bullets)


def test_a_paragraph_break_is_a_hard_boundary_even_after_an_abbreviation() -> None:
    moved = "Nepal flood rescue teams moved to the U.S.\nThe board approved the move."
    body = f"{moved}\n{GOOD_SENTENCES}"
    text = written(run(story(body), (), hint=TOPIC))
    assert all("board" not in bullet for bullet in text.bullets)
    assert all(not ("U.S." in bullet and "board" in bullet) for bullet in text.bullets)


def test_a_bullet_must_share_two_key_words_with_the_event_and_a_name() -> None:
    no_name = "Flood rescue teams are searching villages cut off by landslides."
    one_word = "Nepal officials spoke to reporters on Sunday."
    other = (
        "Nepal flood rescue teams reached several villages. "
        "Nepal flood rain is forecast in the west. Many Nepal villages stay cut off."
    )
    items = story(f"{no_name} {one_word} {GOOD_SENTENCES}", other)
    text = written(run(items, (), hint=TOPIC))
    assert no_name not in text.bullets
    assert one_word not in text.bullets


def test_earlier_sentences_come_first_then_the_better_match() -> None:
    late_best = "Nepal flood rescue teams villages: Nepal flood rescue teams reached villages."
    early = "Nepal officials said the flood rain is forecast."
    body = f"{early} {late_best} {GOOD_SENTENCES}"
    other = "Nepal flood homes were lost. Nepal flood rescue teams search villages."
    text = written(run(story(body, other), (), hint=TOPIC))
    assert text.bullets[0] in {early, "Nepal flood homes were lost."}
    assert late_best not in text.bullets[:2]


def test_only_the_first_sentences_of_an_article_are_eligible() -> None:
    limit = CONFIG.limits.bullets.eligible_sentences
    filler = " ".join(f"Nothing happened on day {n}." for n in range(limit))
    late = "Nepal flood rescue teams are searching villages cut off by landslides."
    late_more = "Nepal flood rescue teams reached villages in the west of the country."
    body = f"{filler} {late} {late_more} {GOOD_SENTENCES}"
    first = item("q1", "reuters", "Nepal flood rescue teams search villages", body, 5)
    second = item("q2", "aljazeera", "Nepal flood rescue workers reach villages", "Roads.", 0)
    text = written(run((first, second), (), hint=TOPIC))
    assert text.bullets == ()
    early = " ".join(["Nothing happened today."] * (limit - 1))
    kept = item("q1", "reuters", "Nepal flood rescue teams search villages", f"{early} {late}", 5)
    again = written(run((kept, second), (), hint=TOPIC))
    assert again.bullets == (late,)


def test_the_brief_follows_the_same_sentence_rules() -> None:
    bio = "Jane Roe is a Senior Content Producer at Reuters, where she covers Nepal flood rescue."
    lead = (
        "Nepal flood rescue teams are searching villages cut off by landslides in the west of the "
        "country. Nepal officials said more flood rain is forecast for the region this week and "
        "warned residents to stay away from the rivers. Many Nepal flood homes were swept away by "
        "the water in several districts. Nepal flood roads and bridges remain closed in the worst "
        "hit areas, which slows the search effort."
    )
    items = story(f"{bio}\n{lead}")
    text = written(run(items, (), hint=TOPIC))
    assert text.brief is not None
    assert bio not in text.brief.what
    assert text.brief.what.startswith("Nepal flood rescue teams are searching")


# ---- Numbers in a headline with the AI off (owner decision 2026-12-06) -----------------------

NO_NUMBERS = GOOD_SENTENCES  # bullets never use a number without a confirmed fact


def numbered(
    name: str, source: str, headline: str, lead: str, minutes: int = 0, **extra: Any
) -> Item:
    return item(name, source, headline, f"{lead} {NO_NUMBERS}", minutes, **extra)


def test_two_independent_outlets_with_the_same_toll_let_the_headline_print() -> None:
    one = numbered(
        "k1",
        "reuters",
        "Nepal flood death toll climbs to 312 as rescuers search",
        "Rescuers search.",
        5,
    )
    two = numbered(
        "k2", "aljazeera", "Nepal flood death toll reaches 312 after landslides", "Rescuers search."
    )
    result = run((one, two), (), hint=TOPIC)
    text = written(result)
    assert text.headline == one.headline
    assert all("312" not in bullet for bullet in text.bullets)  # bullets keep the number rule
    assert text.brief is None or "312" not in text.brief.what


def test_the_same_event_in_the_same_year_lets_a_year_print() -> None:
    body = (
        "Schumer told reporters that he will retire from the Senate. "
        "Schumer led the Senate Democratic caucus for many years. "
        "Schumer said the Senate Democratic caucus will choose a new leader."
    )
    one = item("y1", "reuters", "Schumer to retire in 2028 as Senate Democratic leader", body, 5)
    two = item("y2", "aljazeera", "Senate leader Schumer says he will retire in 2028", body, 0)
    hint = "Schumer to retire as Senate Democratic leader"
    assert written(run((one, two), (), hint=hint)).headline == one.headline
    other = item("y3", "bbc", "Schumer will retire in 2029 and not run again in Senate", body, 1)
    assert run((one, two, other), (), hint=hint).dropped or (
        written(run((one, two, other), (), hint=hint)).headline == other.headline and False
    )
    different = item(
        "y4", "bbc", "Schumer will leave office in 2029 as Senate Democratic leader", body, 1
    )
    kept = written(run((one, two, different), (), hint=hint))
    assert kept.headline == one.headline  # another event in another year is no conflict


REJECTED = [
    ("one_outlet", ("reuters", "reuters"), "Nepal flood death toll reaches 312 after landslides"),
    ("different_thing", ("reuters", "aljazeera"), "Nepal floods leave 312 homes without power"),
    ("bound", ("reuters", "aljazeera"), "Nepal flood death toll reaches more than 312 now"),
    ("conflict", ("reuters", "aljazeera"), "Nepal flood death toll reaches 320 after landslides"),
]


@pytest.mark.parametrize(("reason", "sources", "second"), REJECTED, ids=[r[0] for r in REJECTED])
def test_a_headline_number_with_no_independent_support_is_rejected(
    reason: str, sources: tuple[str, str], second: str
) -> None:
    one = numbered(
        "k1", sources[0], "Nepal flood death toll climbs to 312 as rescuers search", "Search on.", 5
    )
    two = numbered("k2", sources[1], second, "Search on.")
    extra: tuple[Item, ...] = ()
    if reason == "conflict":
        extra = (
            numbered("k3", "bbc", "Nepal flood death toll reaches 312 in the west", "Search on."),
        )
    result = run((one, two, *extra), (), hint=TOPIC)
    assert result.dropped, reason
    assert any("[5]" in why for why in result.reasons)


def test_a_wire_copy_counts_for_its_original() -> None:
    one = numbered(
        "k1", "reuters", "Nepal flood death toll climbs to 312 as rescuers search", "Search on.", 5
    )
    copy = numbered(
        "k2",
        "aljazeera",
        "Nepal flood death toll climbs to 312 as rescuers search",
        "Search on.",
        0,
        republished_of=one.id,
    )
    assert run((one, copy), (), hint=TOPIC).dropped


def test_outlets_under_one_identical_headline_are_one_place() -> None:
    headline = "Nepal flood death toll climbs to 312 as rescuers search"
    one = numbered("k1", "reuters", headline, "Search on.", 5)
    two = numbered("k2", "aljazeera", headline, "Search on.")
    assert run((one, two), (), hint=TOPIC).dropped


def test_two_copies_of_one_agency_page_are_one_place_for_a_headline_number() -> None:
    """A4's page evidence (rules/copies.py) counts here exactly as it counts for a fact."""
    one = numbered(
        "k1", "reuters", "Nepal flood death toll climbs to 312 as rescuers search", "Search on.", 5
    )
    two = numbered(
        "k2", "aljazeera", "Nepal flood death toll reaches 312 after landslides", "Search on."
    )
    assert not run((one, two), (), hint=TOPIC).dropped
    copies = CopyEvidence(same_text=((one.id, two.id),))
    result = run((one, two), (), hint=TOPIC, copies=copies)
    assert result.dropped
    assert any("[5]" in why for why in result.reasons)


def test_a_year_tied_to_another_event_is_no_support() -> None:
    body = (
        "Schumer told reporters about the Senate. Schumer led the Senate Democratic caucus. "
        "Schumer said the Senate Democratic caucus will choose a new leader."
    )
    one = item("y1", "reuters", "Schumer to retire in 2028 as Senate Democratic leader", body, 5)
    two = item("y2", "aljazeera", "Schumer leaves office in 2029 as Senate Democratic leader", body)
    assert run((one, two), (), hint="Schumer Senate Democratic leader").dropped


def test_every_number_of_the_headline_must_pass() -> None:
    one = numbered(
        "k1", "reuters", "Nepal flood death toll climbs to 312 as 4,000 flee homes", "Search on.", 5
    )
    two = numbered("k2", "aljazeera", "Nepal flood death toll reaches 312", "Search on.")
    # 312 is stated twice but 4,000 once: the first headline is out, the second is used.
    assert written(run((one, two), (), hint=TOPIC)).headline == two.headline


def test_the_path_is_closed_when_facts_exist_or_extraction_ran() -> None:
    one = numbered(
        "k1", "reuters", "Nepal flood death toll climbs to 312 as rescuers search", "Search on.", 5
    )
    two = numbered("k2", "aljazeera", "Nepal flood death toll reaches 312 after landslides", "Go.")
    unrelated = fact("f30", "Nepal officials met", ["Nepal"], ids=[one.id, two.id])
    assert run((one, two), (unrelated,), hint=TOPIC).dropped
    ran = dataclasses.replace(candidate((one, two), (), hint=TOPIC), extracted=True)
    assert write_plain(ran, (one, two), REGISTRY, RULES).dropped


# ---- Brief -------------------------------------------------------------------------------------

LEAD = (
    "Nepal flood rescue teams are searching villages cut off by landslides in the west of the "
    "country. "
    "Nepal officials said more flood rain is forecast for the region this week and warned "
    "residents to stay "
    "away from the rivers. Many Nepal flood homes were swept away by the water in several "
    "districts. "
    "Nepal flood roads and bridges remain closed in the worst hit areas, which slows the search "
    "effort."
)


def toll_for(items: Sequence[Item]) -> Fact:
    return fact("f1", TOLL.text, ["Nepal"], ids=[i.id for i in items], value=312.0)


def lead_story() -> tuple[Item, Item]:
    first = item("l1", "reuters", "Nepal rescuers search flooded villages in the west", LEAD, 5)
    second = item(
        "l2",
        "aljazeera",
        "Nepal flood rescue continues across the western region",
        JAZEERA_EXCERPT,
        0,
    )
    return first, second


def test_brief_is_the_lead_of_the_best_source_with_no_why() -> None:
    items = lead_story()
    toll = toll_for(items)
    text = assert_text_is_sound(run(items, (toll,)), items, (toll,))
    assert text.brief is not None
    assert text.brief.why is None
    assert text.brief.what.startswith("Nepal flood rescue teams are searching villages")
    assert LEAD.startswith(text.brief.what)
    assert text.brief.what.endswith(".")
    assert check_brief(text.brief.what, None, CONFIG.limits, short=True) == ()


def test_brief_stops_before_a_sentence_that_cannot_be_used() -> None:
    body = LEAD.replace("Many homes", "Soldiers rescued 4,000 people. Many homes")
    first = item("l1", "reuters", "Nepal rescuers search flooded villages in the west", body, 5)
    second = lead_story()[1]
    text = written(run((first, second), (toll_for((first, second)),)))
    assert text.brief is not None
    assert "4,000" not in text.brief.what
    assert text.brief.what.startswith("Nepal flood rescue teams are searching villages")
    assert count_words(text.brief.what) <= CONFIG.limits.short_brief.what.max


def test_brief_is_none_when_the_text_is_too_short() -> None:
    short = (
        "Nepal flood roads are closed in the west. Nepal flood rain falls across the region. "
        "Nepal flood rescue teams search for people."
    )
    one = item("l3", "reuters", "Nepal rescuers search flooded villages in the west", short, 5)
    two = item("l4", "aljazeera", "Nepal flood rescue work continues in the west", short, 0)
    text = written(run((one, two), ()))
    assert text.brief is None
    assert len(text.bullets) == 3


def test_brief_comes_from_the_next_source_when_the_first_is_too_short() -> None:
    thin = item("l7", "reuters", "Nepal rescuers search flooded villages in the west", BODY[:60], 5)
    full = item("l8", "aljazeera", "Nepal flood rescue work continues in the west", LEAD, 0)
    third = item("l9", "bbc", "Nepal flood rescue work goes on in the west", BODY, 1)
    text = written(run((thin, full, third), ()))
    assert text.brief is not None
    assert text.brief.what.startswith("Nepal flood rescue teams are searching villages cut off")


def test_a_card_has_no_brief() -> None:
    items = lead_story()
    toll = toll_for(items)
    result = run(items, (toll,), card_only=True)
    text = assert_text_is_sound(result, items, (toll,))
    assert text.brief is None
    assert text.bullets  # headline and bullets are the same


def test_brief_lists_the_facts_the_text_states() -> None:
    body = (
        "Nepal's government raised the death toll from floods to 312 on Sunday. "
        "Nepal flood rescue teams are searching villages cut off by landslides in the west of "
        "the country. "
        "Nepal officials said more flood rain is forecast for the region this week and warned "
        "residents to "
        "stay away from the rivers."
    )
    first = item("l6", "reuters", "Nepal rescuers search flooded villages in the west", body, 5)
    second = lead_story()[1]
    amazon = fact(
        "f8", "Amazon opened a depot in Nepal", ["Amazon"], "claim", ids=[first.id], claimed_by="X"
    )
    facts = (TOLL, ARMY, amazon)
    text = written(run((first, second), facts))
    assert text.brief is not None
    assert text.brief.confirmed == ["f1"]
    assert text.brief.numbers == ["f1"]
    assert text.brief.claimed == []


def test_plain_text_fits_the_story_schema() -> None:
    items = lead_story()
    facts = (toll_for(items),)
    text = written(run(items, facts))
    story = Story(
        id="a" * 10,
        section="world",
        status="new",
        important=False,
        first_seen=T0,
        updated=T0,
        item_ids=[i.id for i in items],
        independent_count=2,
        places_found=2,
        verified=True,
        bar="print",
        facts=list(facts),
        timeline=[],
        headline=text.headline,
        bullets=list(text.bullets),
        brief=text.brief,
        sources=list(text.sources),
        written_by=text.written_by,
        ai_provider=None,
        rank_score=0.0,
        previous_edition=None,
    )
    assert story.written_by == "plain"


# ---- Source lines -----------------------------------------------------------------------------


def test_one_source_line_per_evidence_item() -> None:
    result = run(BOTH, NEPAL_FACTS)
    text = written(result)
    assert [ref.item_id for ref in text.sources] == [REUTERS.id, JAZEERA.id]  # tier 1 first
    assert [ref.why for ref in text.sources] == ["Report from Reuters", "Report from Al Jazeera"]
    assert text.sources[0].outlet == "Reuters"
    assert text.sources[0].title == REUTERS.headline  # the title is the source's own
    assert str(text.sources[0].url) == REUTERS.url
    assert all(check_source_reason(ref.why, CONFIG.limits) == () for ref in text.sources)


def test_a_very_long_outlet_name_gets_the_short_line() -> None:
    registry = _registry({"reuters": "R" * 120})
    text = written(run(BOTH, NEPAL_FACTS, registry=registry))
    assert text.sources[0].why == "Source report"
    assert check_source_reason(text.sources[0].why, CONFIG.limits) == ()


# ---- Which items count ------------------------------------------------------------------------


def test_discovery_dropped_foreign_and_unregistered_items_are_ignored() -> None:
    discovery = item("dsc", DISCOVERY, "Nepal floods reach record toll of 312 people", "Text.", 1)
    dropped = item(
        "drp",
        "bbc",
        "Nepal floods kill hundreds",
        "Text.",
        2,
        kept=False,
        drop_reason="label:opinion",
    )
    foreign = item("frn", "guardian", "Nepal floods kill many", "Text.", 3)
    text = written(run((discovery, dropped, REUTERS, JAZEERA), NEPAL_FACTS)) if False else None
    story = candidate((discovery, dropped, REUTERS, JAZEERA), NEPAL_FACTS)
    all_items = (discovery, dropped, REUTERS, JAZEERA, foreign)
    result = write_plain(story, all_items, REGISTRY, RULES)
    text = written(result)
    assert {ref.item_id for ref in text.sources} == {REUTERS.id, JAZEERA.id}
    missing = Registry(schema_version=1, sources=[s for s in REGISTRY.sources if s.id != "reuters"])
    rich = item(
        "a",
        "aljazeera",
        JAZEERA.headline,
        JAZEERA_EXCERPT + " Nepal flood roads remain closed in the west.",
    )
    result = write_plain(candidate((rich, REUTERS), NEPAL_FACTS), (rich, REUTERS), missing, RULES)
    assert {ref.item_id for ref in written(result).sources} == {rich.id}


def test_a_story_with_no_evidence_has_no_text() -> None:
    discovery = item("dsc", DISCOVERY, "Nepal floods rise", "Text.")
    result = run((discovery,))
    assert result.dropped
    assert result.reasons[0].startswith("no_evidence")


def test_article_text_gives_more_to_choose_from() -> None:
    thin = item(
        "w1",
        "reuters",
        "Nepal rescuers search flooded villages in the west",
        "Nepal flood roads are closed.",
    )
    other = item(
        "w2",
        "aljazeera",
        "Nepal flood rescue continues across the western region",
        "Rain is forecast.",
    )
    article = (
        "Nepal flood rescue teams are searching villages cut off by landslides in the west of "
        "the country. "
        "Nepal officials said more flood rain is forecast for the region this week. "
        "Many Nepal flood homes were swept away by the water in several districts. "
        "Nepal flood roads and bridges remain closed in the worst hit areas."
    )
    digest = sha256(article.encode()).hexdigest()
    texts = {thin.id: SourceText(thin.id, "article", digest, article)}
    text = written(run((thin, other), (), texts=texts))
    assert text.bullets[0].startswith(
        ("Nepal flood rescue teams", "Nepal officials", "Nepal flood roads")
    )
    assert text.brief is not None
    excerpt_only = written(run((thin, other), ()))
    assert excerpt_only.bullets == (thin.excerpt,)
    assert excerpt_only.brief is None


def test_an_excerpt_text_is_not_mistaken_for_an_article() -> None:
    thin = item(
        "w3",
        "reuters",
        "Nepal rescuers search flooded villages in the west",
        "Nepal flood roads are closed.",
    )
    other = item(
        "w4",
        "aljazeera",
        "Nepal flood rescue continues across the western region",
        "Rain is forecast.",
    )
    texts = {thin.id: SourceText(thin.id, "excerpt", "0" * 64, f"{thin.headline}\n{thin.excerpt}")}
    text = written(run((thin, other), (), texts=texts))
    assert text.bullets == (thin.excerpt,)
    assert text.brief is None


# ---- Determinism ------------------------------------------------------------------------------


def test_the_result_does_not_depend_on_the_order_of_the_items() -> None:
    forward = run((REUTERS, JAZEERA), NEPAL_FACTS)
    backward = run((JAZEERA, REUTERS), NEPAL_FACTS)
    assert forward == backward
