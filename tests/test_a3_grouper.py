"""A3 Grouper on fixtures (T-M1-12, FR-CNT-09, docs/blocks/a3-grouper.md).

The deterministic fake models stand in for the real ones, so no model is loaded and nothing
touches the network. `fixtures/grouping/items.json` holds one event reported by five outlets
(one of them a discovery source), a lawsuit about the same product, an unrelated item and a late
repeat of the first event.
"""

import io
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from math import sqrt
from pathlib import Path

import pytest
from ai_stubs import NullRouter

from pipeline.agents.a3_grouper import Candidate, group, run
from pipeline.clock import FrozenClock
from pipeline.config import Config, load_config
from pipeline.context import RunContext
from pipeline.local_models import Vector
from pipeline.local_models.fakes import FakeEmbedder, FakeEntityExtractor
from pipeline.schemas import Item

ROOT = Path(__file__).resolve().parent.parent
RAW = json.loads((ROOT / "fixtures" / "grouping" / "items.json").read_text(encoding="utf-8"))
CONFIG: Config = load_config()
START = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
KNOWN = {"OpenAI": "ORG", "GPT-5": "PRODUCT", "Authors Guild": "ORG"}


def make(raw: dict[str, object], *, kept: bool = True) -> Item:
    url = str(raw["url"])
    return Item(
        id=sha256(url.encode()).hexdigest()[:12],
        source_id=str(raw["source_id"]),
        role=raw["role"],  # type: ignore[arg-type]
        url=url,
        headline=str(raw["headline"]),
        excerpt=str(raw["excerpt"]),
        published_at=START + timedelta(hours=float(str(raw["hours"]))),
        owner_group=str(raw["owner_group"]),
        republished_of=None,
        kept=kept,
        drop_reason=None if kept else "excluded",
        section_hints=[],
        labels=[],
    )


ITEMS = {str(r["n"]): make(r) for r in RAW}


def do_group(items: list[Item]) -> list[Candidate]:
    result = group(items, CONFIG, FakeEmbedder(), FakeEntityExtractor(KNOWN))
    return list(result.candidates)


def ids(*names: str) -> tuple[str, ...]:
    return tuple(ITEMS[n].id for n in names)


def test_duplicate_event_from_five_outlets_is_one_candidate() -> None:
    found = do_group([ITEMS[n] for n in ("r1", "r2", "r3", "r4", "r5")])
    assert len(found) == 1
    assert found[0].item_ids == ids("r1", "r2", "r3", "r4", "r5")


def test_related_but_different_events_stay_apart() -> None:
    found = do_group([ITEMS[n] for n in ("r1", "r2", "l1", "l2")])
    assert sorted(c.item_ids for c in found) == sorted([ids("r1", "r2"), ids("l1", "l2")])


def test_whole_fixture_groups_into_expected_stories() -> None:
    found = do_group(list(ITEMS.values()))
    assert {c.item_ids for c in found} == {
        ids("r1", "r2", "r3", "r4", "r5"),
        ids("l1", "l2"),
        ids("u1"),
        ids("late"),
    }


def test_event_hint_is_earliest_evidence_headline() -> None:
    first = do_group([ITEMS[n] for n in ("r5", "r2", "r3")])[0]
    assert first.event_hint == ITEMS["r2"].headline  # r5 is discovery, r2 the earliest evidence


def test_event_hint_falls_back_to_earliest_item_without_evidence() -> None:
    only = do_group([ITEMS["r5"]])[0]
    assert only.event_hint == ITEMS["r5"].headline


def test_dropped_items_are_ignored() -> None:
    dropped = make(RAW[0], kept=False)
    assert do_group([dropped]) == []


def test_empty_input() -> None:
    assert do_group([]) == []


def test_duplicate_item_id_is_refused() -> None:
    with pytest.raises(ValueError, match="more than once"):
        do_group([ITEMS["r1"], ITEMS["r1"]])


def test_uncertain_pair_is_kept_separate_without_ai() -> None:
    # Same words, so very similar, but no shared name: rules do not decide it.
    a = make({**RAW[7], "n": "x1", "url": "https://a.example.com/x1"})
    b = make({**RAW[7], "n": "x2", "url": "https://b.example.com/x2", "hours": 3.5})
    a2 = a.model_copy(update={"headline": "Rains arrive early in the south"})
    b2 = b.model_copy(update={"headline": "Early rains arrive in the south"})
    result = group([a2, b2], CONFIG, FakeEmbedder(), FakeEntityExtractor(KNOWN))
    assert len(result.candidates) == 2
    assert result.ai_calls == 0
    assert len(result.grouping.doubtful) >= 1


def test_same_input_same_output_in_any_order() -> None:
    items = list(ITEMS.values())
    forward = do_group(items)
    assert do_group(list(reversed(items))) == forward
    assert do_group(items) == forward


def test_candidate_ids_are_stable_and_unique() -> None:
    found = do_group(list(ITEMS.values()))
    assert len({c.candidate_id for c in found}) == len(found)
    assert all(len(c.candidate_id) == 12 for c in found)
    assert [c.candidate_id for c in do_group(list(ITEMS.values()))] == [
        c.candidate_id for c in found
    ]


def test_run_logs_group_end() -> None:
    stream = io.StringIO()
    ctx = RunContext.create(
        "2026-12-04-daily",
        config=CONFIG,
        stores=object(),
        ai=NullRouter(),
        clock=FrozenClock(START),
        log_stream=stream,
    ).for_step("a3_grouper")
    out = run(ctx, list(ITEMS.values()), FakeEmbedder(), FakeEntityExtractor(KNOWN))
    assert len(out) == 4
    line = json.loads(next(ln for ln in stream.getvalue().splitlines() if '"group.end"' in ln))
    assert line["data"] == {"items": 9, "candidates": 4, "uncertain_groups": 0, "ai_calls": 0}


def test_candidate_id_is_a_known_literal_and_ignores_input_order() -> None:
    items = [ITEMS[n] for n in ("r1", "r2", "r3", "r4", "r5")]
    expected = "38eabce65cb6"
    assert do_group(items)[0].candidate_id == expected
    assert do_group(list(reversed(items)))[0].candidate_id == expected


def test_run_logs_under_a3_grouper_when_given_another_step_context() -> None:
    stream = io.StringIO()
    ctx = RunContext.create(
        "2026-12-04-daily",
        config=CONFIG,
        stores=object(),
        ai=NullRouter(),
        clock=FrozenClock(START),
        log_stream=stream,
    ).for_step("a1_collector")
    run(ctx, list(ITEMS.values()), FakeEmbedder(), FakeEntityExtractor(KNOWN))
    line = json.loads(next(ln for ln in stream.getvalue().splitlines() if '"group.end"' in ln))
    assert line["block"] == "a3_grouper"


class HeadlineVectors(FakeEmbedder):
    def __init__(self, vectors: dict[str, Vector]) -> None:
        self._vectors = vectors

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        return [self._vectors[text] for text in texts]


BACKGROUND = (
    ("Library restores its oldest maps", "Conservators repaired paper damaged by damp."),
    ("County weighs changes to bus routes", "Drivers raised concerns about the winter schedule."),
    ("New wetland opens to walkers", "Volunteers built a raised trail near the river."),
    ("Pianist wins chamber music prize", "Judges praised the choice of contemporary works."),
    ("Farmers switch to cover crops", "The pilot project monitored soil moisture."),
    ("Storm forces airport closure", "Heavy snow blocked roads and cut electricity."),
    ("City delays vote on rental standards", "Tenants petitioned for mold inspections."),
    ("Archivists digitise theatre programmes", "The collection spans eight decades."),
    ("Free ferry service returns for summer", "Tickets can be booked at the terminal."),
    ("Restaurant workers negotiate new wages", "The agreement covers three districts."),
    ("Survey finds fewer nesting seabirds", "Biologists tracked colonies along the coast."),
    ("University opens a public telescope", "Evening sessions are already booked."),
    ("Chamber approves school repair funds", "The budget covers wiring and ventilation."),
    ("Power prices fall as demand eases", "Mild weather reduced consumption."),
    ("Regional orchestra hires conductor", "The season starts with a concert for schools."),
    ("Bridge builders finish safety checks", "Engineers will monitor traffic over the weekend."),
    ("Cycling race moves to coastal road", "The old course is undergoing repairs."),
    ("Hospital expands weekend hours", "The clinic will now take walk-in appointments."),
    ("Rail operator tests quieter brakes", "The upgrades are meant to reduce noise."),
    ("Museum acquires rare textile collection", "The gallery will display it next spring."),
    ("Recycling centre adds paint dropoffs", "Residents can bring unused cans twice a month."),
    ("Craft fair draws record crowds", "Organisers added stalls along the main street."),
    ("Fish market unveils ice storage plan", "Traders expect less spoilage next summer."),
    ("Highway tunnel closes for inspection", "Crews will divert traffic to the old road."),
)
EVENT_ENTITIES = {
    "Mira Sen": "PERSON",
    "Westgate": "GPE",
    "Harbor City": "ORG",
    "Solstice Club": "ORG",
    "Fern Labs": "ORG",
    "Bracken Labs": "ORG",
    "Nera Island": "GPE",
    "Geological Survey": "ORG",
    "Kestrel Energy": "ORG",
    "Alder Power": "ORG",
    "Cedar Power": "ORG",
    "Oriole Observatory": "ORG",
    "Sable Systems": "ORG",
    "Juniper Works": "ORG",
    "Lumen One": "PRODUCT",
    "Lumen Pro": "PRODUCT",
    "Northbridge Capital": "ORG",
    "Cedar Card": "PRODUCT",
    "Maple Card": "PRODUCT",
    "Bank Alder": "ORG",
    "Bank Birch": "ORG",
    "Eastgate": "GPE",
    "Financial Authority": "ORG",
}


def group_headlines(
    headlines: tuple[str, ...],
    vectors: list[Vector],
    hours: tuple[float, ...] = (0, 1),
    *,
    background: tuple[tuple[str, str], ...] = BACKGROUND,
    excerpts: tuple[str, ...] | None = None,
) -> tuple[tuple[str, ...], ...]:
    reports = list(zip(headlines, excerpts or ("",) * len(headlines), hours, strict=True))
    reports.extend((headline, excerpt, 0) for headline, excerpt in background)
    items = [
        make(
            {
                **RAW[0],
                "url": f"https://outlet{n}.example.com/story",
                "headline": headline,
                "excerpt": excerpt,
                "hours": hour,
            }
        )
        for n, (headline, excerpt, hour) in enumerate(reports)
    ]
    padded = [(*vector, 0.0) for vector in vectors] + [(0.0, 0.0, 1.0)] * len(background)
    texts = [f"{item.headline} {item.excerpt}".strip() for item in items]
    embedder = HeadlineVectors(dict(zip(texts, padded, strict=True)))
    extractor = FakeEntityExtractor(KNOWN | EVENT_ENTITIES)
    result = group(items, CONFIG, embedder, extractor)
    assert result == group(reversed(items), CONFIG, embedder, extractor)
    by_id = {item.id: item.headline for item in items[: len(headlines)]}
    return tuple(
        tuple(by_id[item_id] for item_id in candidate.item_ids)
        for candidate in result.candidates
        if candidate.item_ids[0] in by_id
    )


def pair_vectors(similarity: float = 0.74) -> list[Vector]:
    return [(1.0, 0.0), (similarity, sqrt(1 - similarity**2))]


@pytest.mark.parametrize(
    ("first", "same", "near_miss"),
    [
        pytest.param(
            "Mira Sen wins Westgate mayoral primary",
            "Mira Sen wins mayoral primary in Westgate",
            "Mira Sen wins seat on Westgate library board",
            id="politics",
        ),
        pytest.param(
            "Harbor City wins cup semifinal against Solstice Club",
            "Harbor City wins semifinal cup match against Solstice Club",
            "Harbor City loses cup semifinal against Solstice Club",
            id="sport",
        ),
        pytest.param(
            "Court dismisses Fern Labs patent suit over battery design",
            "Judge dismisses Fern Labs battery design patent suit",
            "Court dismisses Bracken Labs patent suit over battery design",
            id="courts",
        ),
        pytest.param(
            "Geological Survey records magnitude 5 quake near Nera Island",
            "Nera Island shaken by magnitude 5 quake, Geological Survey reports",
            "Geological Survey records magnitude 7 quake near Nera Island",
            id="disasters",
        ),
        pytest.param(
            "Kestrel Energy buys Alder Power in clean energy deal",
            "Kestrel Energy buys Alder Power to expand clean energy business",
            "Kestrel Energy buys Cedar Power in clean energy deal",
            id="company-deals",
        ),
        pytest.param(
            "Oriole Observatory detects water vapour in nearby planet atmosphere",
            "Oriole Observatory detects water vapour in atmosphere of nearby planet",
            "What we know about Oriole Observatory detecting water vapour in planet atmosphere",
            id="science",
        ),
        pytest.param(
            "Sable Systems discloses payroll breach exposing employee records",
            "Sable Systems discloses breach of payroll employee records",
            "Sable Systems denies payroll breach exposing employee records",
            id="security",
        ),
        pytest.param(
            "Juniper Works launches Lumen One wireless speaker",
            "Juniper Works launches wireless speaker Lumen One",
            "Juniper Works launches Lumen Pro wireless speaker",
            id="product-launches",
        ),
    ],
)
def test_headline_corroboration_across_topics(first: str, same: str, near_miss: str) -> None:
    assert group_headlines((first, same), pair_vectors()) == ((first, same),)
    assert group_headlines((first, near_miss), pair_vectors()) == ((first,), (near_miss,))


@pytest.mark.parametrize(
    "headlines",
    [
        ("Mira Sen wins mayoral primary", "Mira Sen wins seat on library board"),
        ("Mira Sen opens Westgate hospital", "Mira Sen closes Westgate clinic"),
        ("Mira Sen backs plan for Westgate station", "Mira Sen sued over Westgate station plan"),
        ("Northbridge Capital unveils Cedar Card", "Northbridge Capital unveils Maple Card"),
        ("Northbridge Capital starts branch closures", "Northbridge Capital starts branch hiring"),
    ],
)
def test_doubtful_lookalike_headlines_stay_apart(headlines: tuple[str, str]) -> None:
    assert group_headlines(headlines, pair_vectors(), excerpts=("Westgate", "Westgate")) == (
        (headlines[0],),
        (headlines[1],),
    )


@pytest.mark.parametrize(
    "reaction",
    [
        "condemns the",
        "rejects reports of the",
        "denies the",
        "blames contractors for the",
        "reacts to the",
        "explains the",
        "discusses what we know about the",
    ],
)
def test_reaction_or_explanation_stays_apart_from_event(reaction: str) -> None:
    a = "Sable Systems discloses payroll breach exposing employee records"
    b = f"Sable Systems {reaction} payroll breach exposing employee records"
    assert group_headlines((a, b), pair_vectors()) == ((a,), (b,))


@pytest.mark.parametrize("opener", ["Who is", "Who\u2019s"])
def test_who_is_explainer_stays_apart_from_event(opener: str) -> None:
    a = "Mira Sen wins Westgate mayoral primary after close race"
    b = f"{opener} Mira Sen? Westgate mayoral primary winner after close race"
    assert group_headlines((a, b), pair_vectors()) == ((a,), (b,))


def test_doubtful_matches_cannot_chain_through_a_middle_report() -> None:
    a = "Harbor City wins cup semifinal against Solstice Club in extra time"
    b = "Harbor City wins cup semifinal against Solstice Club"
    c = "Harbor City wins cup semifinal against Solstice Club after penalties"
    side = sqrt(1 - 0.72**2)
    assert group_headlines(
        (a, b, c), [(0.73, sqrt(1 - 0.73**2)), (1.0, 0.0), (0.72, -side)], (0, 1, 2)
    ) == ((a, b), (c,))


def test_doubtful_headlines_require_an_uncertain_embedding_link_and_close_times() -> None:
    a = "Sable Systems discloses payroll breach exposing employee records"
    b = "Sable Systems discloses breach of payroll employee records"
    assert group_headlines((a, b), pair_vectors(), (0, 24)) == ((a, b),)
    assert group_headlines((a, b), pair_vectors(), (0, 24.01)) == ((a,), (b,))
    assert group_headlines((a, b), pair_vectors(0.649)) == ((a,), (b,))


def test_doubtful_headlines_need_enough_kept_items_and_a_non_place_entity() -> None:
    a = "Sable Systems discloses payroll breach exposing employee records"
    b = "Sable Systems discloses breach of payroll employee records"
    minimum = CONFIG.grouping.doubtful_match
    assert minimum is not None
    assert group_headlines(
        (a, b), pair_vectors(), background=BACKGROUND[: minimum.min_items - 3]
    ) == (
        (a,),
        (b,),
    )
    assert group_headlines(
        (a, b), pair_vectors(), background=BACKGROUND[: minimum.min_items - 2]
    ) == ((a, b),)
    a = "Nera Island flood cuts power to coastal villages"
    b = "Nera Island flood cuts electricity to coastal villages"
    assert group_headlines((a, b), pair_vectors()) == ((a,), (b,))


def test_headline_idf_uses_excerpt_document_frequency() -> None:
    a = "Sable Systems reports breach exposing payroll records"
    b = "Sable Systems reports breach exposing medical charts"
    assert group_headlines((a, b), pair_vectors()) == ((a, b),)
    common = tuple(
        (headline, f"{excerpt} Sable Systems reports breach exposing.")
        for headline, excerpt in BACKGROUND
    )
    assert group_headlines((a, b), pair_vectors(), background=common) == ((a,), (b,))


def test_doubtful_reports_need_agreeing_names_in_the_same_role() -> None:
    a = "Bank Alder mobile banking outage affects thousands of customers in Westgate"
    b = "Bank Birch mobile banking outage affects thousands of customers in Westgate"
    excerpts = ("Financial Authority is investigating.",) * 2
    assert group_headlines((a, b), pair_vectors(), excerpts=excerpts) == ((a,), (b,))

    b = a.replace("Westgate", "Eastgate")
    assert group_headlines((a, b), pair_vectors()) == ((a,), (b,))


def test_doubtful_reports_detect_conflicting_possessive_names() -> None:
    a = "Bank Alder\u2019s mobile banking outage affects thousands of customers in Westgate"
    b = "Bank Birch's mobile banking outage affects thousands of customers in Westgate"
    excerpts = ("Financial Authority is investigating.",) * 2
    assert group_headlines((a, b), pair_vectors(), excerpts=excerpts) == ((a,), (b,))
    same = b.replace("Birch", "Alder")
    assert group_headlines((a, same), pair_vectors(), excerpts=excerpts) == ((a, same),)


def test_doubtful_reports_need_agreeing_figures_in_the_same_role() -> None:
    a = "Sable Systems discloses payroll breach exposing 5 million employee records"
    matching = "Sable Systems discloses breach exposing 5m payroll employee records"
    assert group_headlines((a, matching), pair_vectors()) == ((a, matching),)
    for figure in ("7 million", "seven million"):
        b = a.replace("5 million", figure)
        assert group_headlines((a, b), pair_vectors()) == ((a,), (b,))


def test_doubtful_reports_in_the_same_reaction_class_can_join() -> None:
    a = "Sable Systems denies payroll breach exposing employee records"
    b = "Sable Systems denies breach exposing payroll employee records"
    assert group_headlines((a, b), pair_vectors()) == ((a, b),)
