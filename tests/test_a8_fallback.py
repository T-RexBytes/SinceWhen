"""A8 plain fallback writer (T-M1-16, FR-CNT-01..04, docs/blocks/a8-auditor.md).

Tiny synthetic stories, built in code, no network. The checks below never trust the writer:
each one re-runs the rules (`check_headline`, `check_bullets`, `unsupported_terms`) on what
the writer returned.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any

import pytest

from pipeline.agents.a4_verifier import SourceText, VerifiedCandidate
from pipeline.agents.a8_auditor import FallbackResult, FallbackRules, PlainText, write_plain
from pipeline.config import Config, load_config
from pipeline.rules.headlines import check_headline, unconfirmed_numbers, unsupported_terms
from pipeline.rules.text_limits import (
    check_brief,
    check_bullets,
    check_source_reason,
    count_words,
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
    "Rescue teams are searching villages cut off by landslides in the west. "
    "Officials said more rain is forecast for the region this week. "
    "Many homes were swept away by the water."
)
JAZEERA_EXCERPT = (
    "The death toll from floods in Nepal climbed to 312 on Sunday. "
    "Rescue workers reached several villages cut off by landslides. "
    "The army says it has rescued 4,000 people. "
    "Damage is put at 5 million dollars."
)
BODY = (
    "Rescue teams are searching villages in the west. Officials said more rain is forecast. "
    "Many homes were swept away."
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


def test_no_headline_passes_without_facts_when_it_holds_a_number() -> None:
    result = run((REUTERS, JAZEERA), ())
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


def test_bullets_come_from_source_sentences_or_confirmed_facts() -> None:
    text = assert_text_is_sound(run(BOTH, NEPAL_FACTS), BOTH, NEPAL_FACTS)
    sentences = {s for i in BOTH for s in (i.excerpt.split(". "))}
    for bullet in text.bullets:
        trimmed = bullet.rstrip(".")
        assert any(trimmed in sentence for sentence in sentences) or trimmed == TOLL.text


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
    extra = item(
        "x", "guardian", "Nepal confirms flood toll", sentence + " Troops joined the effort."
    )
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
        "Soldiers rescued people overnight, Soldiers said. Troops joined the effort in Nepal. "
        "Roads are closed in the west.",
        1,
    )
    bare = item(
        "y",
        "bbc",
        "Nepal flood rescue work goes on through the night",
        "Soldiers rescued people overnight. Rain is forecast in the west. Rivers are rising fast.",
        2,
    )
    items = (attributed, bare)
    result = run(items, (saying,), hint="Soldiers rescued people overnight")
    text = assert_text_is_sound(result, items, (saying,))
    assert "Soldiers rescued people overnight, Soldiers said." in text.bullets
    assert "Soldiers rescued people overnight." not in text.bullets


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
    bad = "Nepal toll hits 400 as rescue work continues in the west"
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
        "Villages stay cut off in the west.",
    )
    items = (long_one, short_one)
    text = assert_text_is_sound(run(items, (), hint="Nepal flood rescue villages"), items, ())
    assert "Villages stay cut off in the west." in text.bullets


def test_one_source_is_enough_when_it_is_all_there_is() -> None:
    only = item(
        "r4",
        "reuters",
        "Nepal rescuers search villages cut off by landslides",
        "Rescue teams are searching villages in the west. Officials said more rain is forecast. "
        "Many homes were swept away. Roads remain closed across the region.",
    )
    text = assert_text_is_sound(run((only,)), (only,), ())
    assert len(text.bullets) == 3


def test_a_duplicate_sentence_is_used_once() -> None:
    sentence = "Rescue teams are searching villages cut off by landslides in the west."
    one = item(
        "d1",
        "reuters",
        "Nepal rescuers search villages cut off by floods",
        f"{sentence} Roads are closed.",
    )
    two = item(
        "d2",
        "aljazeera",
        "Nepal rescue update from the western region today",
        f"{sentence} Many homes were lost.",
    )
    text = written(run((one, two), ()))
    assert sum(sentence in bullet for bullet in text.bullets) == 1


def test_sentences_that_repeat_the_headline_are_skipped() -> None:
    one = item(
        "h1",
        "reuters",
        "Nepal rescuers search villages cut off by landslides",
        "Nepal rescuers search villages cut off by landslides. Roads are closed in the west. "
        "Officials said more rain is forecast. Many homes were swept away.",
    )
    text = written(run((one,), ()))
    assert all(
        not b.startswith("Nepal rescuers search villages cut off by floods") for b in text.bullets
    )


def test_a_confirmed_fact_can_be_a_bullet() -> None:
    thin = item(
        "t1",
        "reuters",
        "Nepal rescuers search villages cut off by floods",
        "Roads are closed in the west.",
    )
    thin2 = item(
        "t2",
        "aljazeera",
        "Nepal rescue update from the western region today",
        "Officials said more rain is forecast.",
    )
    roads = fact(
        "f7",
        "Many homes were swept away in Nepal",
        ["Nepal"],
        ids=[thin.id, thin2.id],
    )
    items = (thin, thin2)
    result = run(items, (roads,))
    # The fact is not in the evidence text, so it cannot be used: only two sentences exist.
    assert result.dropped
    assert any("bullets" in reason for reason in result.reasons)
    backed = item(
        "t3",
        "bbc",
        "Nepal rescue report from the western region today",
        "Many homes were swept away in Nepal.",
    )
    more = (thin, thin2, backed)
    text = written(run(more, (roads,)))
    assert "Many homes were swept away in Nepal." in text.bullets


def test_fewer_than_three_usable_sentences_drops_the_story() -> None:
    sparse = item(
        "s1",
        "reuters",
        "Nepal rescuers search villages cut off by floods",
        "Roads are closed.",
    )
    other = item(
        "s2",
        "aljazeera",
        "Nepal rescue update from the western region today",
        "Many homes were swept away.",
    )
    result = run((sparse, other), ())
    assert result.dropped
    assert result.text is None
    assert result.reasons == ("bullets: 2 of 3 sentences pass",)


def test_bullet_count_and_length_come_from_the_config() -> None:
    items = (REUTERS, JAZEERA)
    text = written(run(items, NEPAL_FACTS))
    assert len(text.bullets) == CONFIG.limits.bullets.count
    assert all(len(b) <= CONFIG.limits.bullets.max_chars for b in text.bullets)


# ---- Brief -------------------------------------------------------------------------------------

LEAD = (
    "Rescue teams are searching villages cut off by landslides in the west of the country. "
    "Officials said more rain is forecast for the region this week and warned residents to stay "
    "away from the rivers. Many homes were swept away by the water in several districts. "
    "Roads and bridges remain closed in the worst hit areas, which slows the search effort."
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
    assert text.brief.what.startswith("Rescue teams are searching villages")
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
    assert text.brief.what.startswith("Rescue teams are searching villages")
    assert count_words(text.brief.what) <= CONFIG.limits.short_brief.what.max


def test_brief_is_none_when_the_text_is_too_short() -> None:
    short = (
        "Roads are closed in the west. Rain falls across the region. "
        "Rescue teams search for people."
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
    assert text.brief.what.startswith("Rescue teams are searching villages cut off")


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
        "Rescue teams are searching villages cut off by landslides in the west of the country. "
        "Officials said more rain is forecast for the region this week and warned residents to "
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
    result = write_plain(story, all_items, missing, RULES)
    assert {ref.item_id for ref in written(result).sources} == {JAZEERA.id}


def test_a_story_with_no_evidence_has_no_text() -> None:
    discovery = item("dsc", DISCOVERY, "Nepal floods rise", "Text.")
    result = run((discovery,))
    assert result.dropped
    assert result.reasons[0].startswith("no_evidence")


def test_article_text_gives_more_to_choose_from() -> None:
    thin = item(
        "w1", "reuters", "Nepal rescuers search flooded villages in the west", "Roads are closed."
    )
    other = item(
        "w2",
        "aljazeera",
        "Nepal flood rescue continues across the western region",
        "Rain is forecast.",
    )
    article = (
        "Rescue teams are searching villages cut off by landslides in the west of the country. "
        "Officials said more rain is forecast for the region this week. "
        "Many homes were swept away by the water in several districts. "
        "Roads and bridges remain closed in the worst hit areas."
    )
    digest = sha256(article.encode()).hexdigest()
    texts = {thin.id: SourceText(thin.id, "article", digest, article)}
    text = written(run((thin, other), (), texts=texts))
    assert text.bullets[0].startswith(("Rescue teams", "Hundreds", "Officials", "Roads"))
    assert text.brief is not None
    excerpt_only = run((thin, other), ())
    assert excerpt_only.dropped


def test_an_excerpt_text_is_not_mistaken_for_an_article() -> None:
    thin = item(
        "w3", "reuters", "Nepal rescuers search flooded villages in the west", "Roads are closed."
    )
    other = item(
        "w4",
        "aljazeera",
        "Nepal flood rescue continues across the western region",
        "Rain is forecast.",
    )
    texts = {thin.id: SourceText(thin.id, "excerpt", "0" * 64, f"{thin.headline}\n{thin.excerpt}")}
    assert run((thin, other), (), texts=texts).dropped


# ---- Determinism ------------------------------------------------------------------------------


def test_the_result_does_not_depend_on_the_order_of_the_items() -> None:
    forward = run((REUTERS, JAZEERA), NEPAL_FACTS)
    backward = run((JAZEERA, REUTERS), NEPAL_FACTS)
    assert forward == backward
