"""Fact labels: Confirmed, Figures differ, Claim (TRD §7.6, FR-BAR-04/05/06, T-M1-13).

Bar-critical. `fixtures/rules/facts.json` holds one case per label path and the required edge
cases (conflicting numbers, two outlets of one owner group, wire copies, discovery-only
support); a test checks they are all there. Independence, numbers and names come from the
committed config through `independence.py`, `numbers.py` and `entities.py`.
"""

import dataclasses
import hashlib
import json
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from pipeline.config import CONFIG_DIR, AliasesConfig, GroupingConfig, load_file
from pipeline.rules import independence
from pipeline.rules.entities import EntityMatcher
from pipeline.rules.facts import FactCandidate, LabelRules, Statement, label_fact, label_facts
from pipeline.rules.independence import compile_wire_credits
from pipeline.schemas import Item
from pipeline.schemas.story import Fact

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "fixtures" / "rules" / "facts.json"
CASES: list[dict[str, Any]] = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
T0 = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)

_SEED = yaml.safe_load((CONFIG_DIR / "seed_sources.yaml").read_text(encoding="utf-8"))
SOURCES: dict[str, dict[str, Any]] = {s["id"]: s for s in _SEED["sources"]}
CREDITS = compile_wire_credits(load_file(CONFIG_DIR / "grouping.yaml", GroupingConfig).wire_credits)
EVIDENCE_OWNERS = frozenset(s["owner_group"] for s in SOURCES.values() if s["role"] == "evidence")
MATCHER = EntityMatcher.from_config(load_file(CONFIG_DIR / "aliases.yaml", AliasesConfig))
OUTLETS = {source_id: s["name"] for source_id, s in SOURCES.items()}


def item_id(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()[:12]


def make_item(spec: dict[str, Any]) -> Item:
    source = SOURCES[spec["source"]]
    kept = spec.get("kept", True)
    original = spec.get("republished_of")
    return Item.model_validate(
        {
            "id": item_id(spec["name"]),
            "source_id": source["id"],
            "role": source["role"],
            "url": f"https://{source['id']}.example/{spec['name']}",
            "headline": spec.get("headline", f"Headline {spec['name']}"),
            "excerpt": spec.get("excerpt", ""),
            "published_at": T0 + timedelta(minutes=spec["minutes"]),
            "owner_group": source["owner_group"],
            "republished_of": item_id(original) if original else None,
            "kept": kept,
            "drop_reason": None if kept else "label:opinion",
            "section_hints": [],
            "labels": [],
        }
    )


def build(case: dict[str, Any]) -> tuple[FactCandidate, LabelRules]:
    items = {spec["name"]: make_item(spec) for spec in case["items"]}
    fact = case["fact"]
    candidate = FactCandidate(
        id="f1",
        text=fact["text"],
        entities=tuple(fact["entities"]),
        number=fact["number"],
        attributed_to=fact["attributed_to"],
        statements=tuple(Statement(items[s["item"]], s["quote"]) for s in fact["stated_by"]),
    )
    rules = LabelRules(
        wire_credits=CREDITS,
        evidence_owners=EVIDENCE_OWNERS,
        matcher=MATCHER,
        outlets=OUTLETS,
        lookup={item.id: item for item in items.values()},
    )
    return candidate, rules


def ids(names: list[str]) -> list[str]:
    return [item_id(name) for name in names]


# ---- Every fixture -----------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_fixture_label(case: dict[str, Any]) -> None:
    candidate, rules = build(case)
    fact = label_fact(candidate, rules)
    expect = case["expect"]
    if expect == "discarded":
        assert fact is None
        return
    assert fact is not None
    assert fact.label == expect["label"]
    assert fact.claimed_by == expect["claimed_by"]
    assert fact.source_item_ids == ids(expect["source_items"])
    assert fact.value == expect["value"]
    assert fact.unit == expect["unit"]
    assert [(v.source_item_id, v.value, v.unit) for v in fact.values] == [
        (item_id(v["item"]), v["value"], v["unit"]) for v in expect["values"]
    ]
    assert fact.text == candidate.text
    assert fact.entities == list(candidate.entities)


def test_fixtures_cover_every_label_and_edge_case() -> None:
    tags = {tag for case in CASES for tag in case["tags"]}
    required = {
        "confirmed",
        "figures_differ",
        "claim",
        "discarded",
        "conflicting_numbers",
        "same_owner_group",
        "wire_copy",
        "discovery_only",
        "no_entities",
        "unread_number",
        "same_quote",
    }
    assert required <= tags
    for case in CASES:
        expected = "discarded" if case["expect"] == "discarded" else case["expect"]["label"]
        assert expected in case["tags"], case["name"]


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_fixture_invariants(case: dict[str, Any]) -> None:
    """Whatever the label: only evidence items are sources, and Confirmed / Figures differ need
    two independent evidence owner groups counted by `independence.py` (FR-BAR-04/05)."""
    candidate, rules = build(case)
    fact = label_fact(candidate, rules)
    if fact is None:
        return
    by_id = {s.item.id: s.item for s in candidate.statements}
    sources = [by_id[i] for i in fact.source_item_ids]
    assert all(item.role == "evidence" and item.kept for item in sources)
    count = independence.independent_count(
        sources, wire_credits=CREDITS, evidence_owners=EVIDENCE_OWNERS, lookup=rules.lookup
    )
    if fact.label in ("confirmed", "figures_differ"):
        assert count >= 2
        assert fact.claimed_by is None
    if fact.label == "confirmed":
        assert not (candidate.attributed_to or "").strip()
        assert candidate.entities
    Fact.model_validate_json(fact.model_dump_json())


@settings(max_examples=60, deadline=None)
@given(st.sampled_from(CASES), st.randoms(use_true_random=False))
def test_label_does_not_depend_on_statement_order(case: dict[str, Any], rng: random.Random) -> None:
    candidate, rules = build(case)
    shuffled = list(candidate.statements)
    rng.shuffle(shuffled)
    other = FactCandidate(
        candidate.id,
        candidate.text,
        candidate.entities,
        candidate.number,
        candidate.attributed_to,
        tuple(shuffled),
    )
    assert label_fact(other, rules) == label_fact(candidate, rules)


# ---- Individual rules ----------------------------------------------------------------------


def _case(name: str) -> dict[str, Any]:
    return next(case for case in CASES if case["name"] == name)


def _with(candidate: FactCandidate, **changes: Any) -> FactCandidate:
    return dataclasses.replace(candidate, **changes)


CONFIRMED = "two independent evidence sources, same figure in different forms"


def test_label_facts_drops_discarded_facts() -> None:
    kept, rules = build(_case(CONFIRMED))
    dropped, _ = build(_case("invented figure: no source states the number"))
    facts = label_facts([dropped, kept], rules)
    assert [fact.label for fact in facts] == ["confirmed"]


def test_blank_attribution_is_no_attribution() -> None:
    candidate, rules = build(_case(CONFIRMED))
    fact = label_fact(_with(candidate, attributed_to="  "), rules)
    assert fact is not None
    assert fact.label == "confirmed"


def test_one_source_claim_uses_the_attributed_party() -> None:
    candidate, rules = build(_case("fact in one evidence source"))
    fact = label_fact(_with(candidate, attributed_to=" Acme "), rules)
    assert fact is not None
    assert (fact.label, fact.claimed_by) == ("claim", "Acme")


def test_number_with_extra_words_is_read() -> None:
    candidate, rules = build(_case(CONFIRMED))
    fact = label_fact(_with(candidate, number="7bn parameters, the company says"), rules)
    assert fact is not None
    assert fact.label == "confirmed"
    assert fact.value == 7e9


def test_number_with_two_figures_cannot_be_read() -> None:
    candidate, rules = build(_case(CONFIRMED))
    candidate = _with(candidate, number="7bn parameters, up from 3bn parameters")
    assert label_fact(candidate, rules) is None
    statements = tuple(
        Statement(statement.item, f"{statement.quote}, up from 3bn parameters")
        for statement in candidate.statements
    )
    fact = label_fact(_with(candidate, statements=statements), rules)
    assert fact is not None
    assert fact.label == "claim"
    assert (fact.value, fact.unit) == (None, None)


def test_number_missing_from_the_text_must_be_stated_too() -> None:
    candidate, rules = build(_case("fact without a number in two independent sources"))
    fact = label_fact(_with(candidate, number="12 percent"), rules)
    assert fact is None  # no source states the 12 percent


def test_blank_number_is_no_number() -> None:
    candidate, rules = build(_case("fact without a number in two independent sources"))
    fact = label_fact(_with(candidate, number=" "), rules)
    assert fact is not None
    assert fact.label == "confirmed"
    assert fact.value is None


def test_missing_outlet_name_is_an_error() -> None:
    candidate, rules = build(_case("fact in one evidence source"))
    bare = LabelRules(
        wire_credits=rules.wire_credits,
        evidence_owners=rules.evidence_owners,
        matcher=rules.matcher,
        outlets={},
        lookup=rules.lookup,
    )
    with pytest.raises(ValueError, match="no outlet name"):
        label_fact(candidate, bare)


def test_two_items_with_one_id_are_an_error() -> None:
    candidate, rules = build(_case(CONFIRMED))
    first = candidate.statements[0].item
    twin = first.model_copy(update={"headline": "Another headline"})
    statements = (*candidate.statements, Statement(twin, "Atlas 2 has 7 billion parameters"))
    with pytest.raises(ValueError, match="two different items"):
        label_fact(_with(candidate, statements=statements), rules)


def test_wire_credit_naming_a_non_evidence_group_adds_nothing() -> None:
    """With the wire missing from the registry's evidence owners, its copies are no evidence."""
    candidate, rules = build(
        _case("an unlinked wire copy counts for the wire, independent of another outlet")
    )
    demoted = LabelRules(
        wire_credits=rules.wire_credits,
        evidence_owners=rules.evidence_owners - {"thomson-reuters"},
        matcher=rules.matcher,
        outlets=rules.outlets,
        lookup=rules.lookup,
    )
    fact = label_fact(candidate, demoted)
    assert fact is not None
    assert fact.label == "claim"


def test_rounding_that_is_not_transitive_never_confirms() -> None:
    """1.2 billion agrees with both, but the two exact figures differ: one owner group holds
    the differing pair, so nothing differs independently, and nothing is confirmed either."""
    items = [
        make_item({"name": "wired-1", "source": "wired", "minutes": 0}),
        make_item({"name": "ars-1", "source": "arstechnica", "minutes": 5}),
        make_item({"name": "verge-1", "source": "theverge", "minutes": 9}),
    ]
    candidate = FactCandidate(
        id="f1",
        text="Acme raised $1.2 billion",
        entities=("Acme",),
        number="$1.2 billion",
        attributed_to=None,
        statements=(
            Statement(items[0], "Acme raised $1,160,000,000"),
            Statement(items[1], "Acme raised $1,249,000,000"),
            Statement(items[2], "Acme raised $1.2 billion"),
        ),
    )
    rules = LabelRules(CREDITS, EVIDENCE_OWNERS, MATCHER, OUTLETS)
    fact = label_fact(candidate, rules)
    assert fact is not None
    assert fact.label == "claim"
    assert fact.claimed_by == "Wired"


@pytest.mark.parametrize(
    ("quote", "label"),
    [
        ("Acme released Atlas 2 worth 1 lakh crore rupees", "confirmed"),
        ("Acme released Atlas 2 for 8-10 million users", "confirmed"),
        ("Acme released Atlas 2, one of many models", "claim"),
        ("Acme released Atlas 2 to millions of users", "claim"),
        ("Acme released Atlas 2 with GPT-5 support", "claim"),
        ("Acme released Atlas 2, eleventh of them", "claim"),
        ("Acme released Atlas 2, twelfth of them", "claim"),
        ("Acme released Atlas 2, hundredth of them", "claim"),
        ("Acme released Atlas 2, thousandth of them", "claim"),
        ("Acme released Atlas 2, twentieth of them", "claim"),
        ("Acme released Atlas 2, fourteenth of them", "claim"),
        ("Acme released Atlas 2, thirds of them", "claim"),
        ("Acme released Atlas 2, doubling of them", "claim"),
        ("Acme released Atlas 2, tripling of them", "claim"),
        ("Acme released Atlas 2, triples of them", "claim"),
        ("Acme released Atlas 2, doubles of them", "claim"),
        ("Acme released Atlas 2, quadruple of them", "claim"),
        ("Acme released Atlas 2, quintuple of them", "claim"),
        ("Acme released Atlas 2, tenfold of them", "claim"),
        ("Acme released Atlas 2, halved of them", "claim"),
        ("Acme released Atlas 2, thrice of them", "claim"),
        ("Acme released Atlas 2, eighty of them", "claim"),
        ("Acme released Atlas 2, nineteen of them", "claim"),
        # A number word right after a digit is unread unless it is a scale word.
        ("Acme released Atlas 2 doubled in speed", "claim"),
        ("Acme released Atlas 2 tripled in speed", "claim"),
        ("Acme released Atlas 2 hundredth in line", "claim"),
        ("Acme released Atlas 2 twentieth in line", "claim"),
        ("Acme released Atlas 2 five times faster", "claim"),
        ("Acme released Atlas 2, septuple of them", "claim"),
        ("Acme released Atlas 2, octuple of them", "claim"),
    ],
)
def test_unread_numbers_in_quotes_block_confirmation(quote: str, label: str) -> None:
    """Figures `numbers.py` reads are fine; number words and unparsed digits keep a Claim."""
    candidate, rules = build(
        _case("an unlinked wire copy counts for the wire, independent of another outlet")
    )
    first, second = candidate.statements
    fact = label_fact(_with(candidate, statements=(first, Statement(second.item, quote))), rules)
    assert fact is not None
    assert fact.label == label


def test_two_outlets_with_one_headline_do_not_confirm_a_fact() -> None:
    """Identical headlines are one place (TRD §7.2): the fact stays a claim."""
    case = next(c for c in CASES if c["name"].startswith("two independent evidence sources, same"))
    assert label_fact(*build(case)) is not None
    assert label_fact(*build(case)).label == "confirmed"  # type: ignore[union-attr]
    same = {
        **case,
        "items": [{**spec, "headline": "Acme opens Atlas 2!"} for spec in case["items"]],
    }
    fact = label_fact(*build(same))
    assert fact is not None
    assert fact.label == "claim"


# ---- Review findings 2 to 6: a fact is Confirmed only for what the quotes say -----------------


def label_two(
    text: str,
    quote_a: str,
    quote_b: str,
    *,
    number: str | None = None,
    attributed_to: str | None = None,
    entities: tuple[str, ...] = ("Acme",),
) -> str | None:
    """The label of a fact whose two quotes come from independent outlets (None = discarded)."""
    a = make_item({"name": "a", "source": "reuters", "minutes": 0})
    b = make_item({"name": "b", "source": "bbc", "minutes": 20})
    candidate = FactCandidate(
        "f1", text, entities, number, attributed_to, (Statement(a, quote_a), Statement(b, quote_b))
    )
    rules = LabelRules(
        wire_credits=CREDITS,
        evidence_owners=EVIDENCE_OWNERS,
        matcher=MATCHER,
        outlets=OUTLETS,
        lookup={a.id: a, b.id: b},
    )
    fact = label_fact(candidate, rules, name_stop_words=())
    return None if fact is None else fact.label


def test_baseline_two_outlets_confirm_a_plain_fact() -> None:
    assert (
        label_two("Acme grew revenue by 20%", "Acme grew revenue by 20%.", "Acme grew revenue 20%")
        == "confirmed"
    )


def test_a_quote_about_another_predicate_does_not_state_the_fact() -> None:
    """Finding 2: names and the figure are shared, the statement is not."""
    label = label_two(
        "Acme grew revenue by 20%",
        "Acme cut costs by 20%",
        "Acme grew revenue by 20%",
        number="20%",
    )
    assert label == "claim"  # only one outlet says it
    assert (
        label_two("Acme grew revenue by 20%", "Acme cut costs by 20%", "Acme cut costs by 20%")
        is None
    )


@pytest.mark.parametrize(
    ("text", "quote"),
    [
        ("Acme approved the merger", "Acme has not approved the merger"),
        ("Acme approved the merger", "Acme hasn\u2019t approved the merger"),
        ("Acme approved the merger", "Acme never approved the merger"),
        ("Acme did not approve the merger", "Acme did approve the merger"),
        ("Acme signed the treaty", "Acme failed to get the treaty signed"),
        ("Acme buys Beta", "Acme may buy Beta"),
        ("Acme buys Beta", "Acme plans to buy Beta"),
        ("Acme closed its plant", "Acme will have closed its plant"),
        ("Acme shares are up 5%", "Acme shares are down 5%"),
        ("Acme shares are down 5%", "Acme shares are up 5%"),
        ("Acme has over 500 staff", "Acme has under 500 staff"),
        ("Acme resigned before the vote", "Acme resigned after the vote"),
    ],
)
def test_a_denied_hedged_or_reversed_quote_does_not_state_the_fact(text: str, quote: str) -> None:
    assert label_two(text, quote, quote) != "confirmed"
    assert label_two(text, quote, text) != "confirmed"


def test_a_source_that_words_a_different_figure_differently_still_blocks_confirmed() -> None:
    items = [
        make_item({"name": source, "source": source, "minutes": n})
        for n, source in enumerate(("reuters", "bbc", "guardian"))
    ]
    quotes = ("Acme cut costs by 20%", "Acme cut costs by 20%", "Acme reduced its costs by 30%")
    statements = tuple(Statement(i, q) for i, q in zip(items, quotes, strict=True))
    rules = LabelRules(
        wire_credits=CREDITS,
        evidence_owners=EVIDENCE_OWNERS,
        matcher=MATCHER,
        outlets=OUTLETS,
        lookup={i.id: i for i in items},
    )
    labels = []
    for used in (statements[:2], statements):
        candidate = FactCandidate("f1", "Acme cut costs by 20%", ("Acme",), "20%", None, used)
        fact = label_fact(candidate, rules, name_stop_words=())
        labels.append(None if fact is None else fact.label)
    assert labels[0] == "confirmed"
    assert labels[1] != "confirmed"


def test_the_figure_must_be_bound_to_the_predicate_in_its_quote() -> None:
    quote = "Acme cut costs by 20% and grew revenue by 5%"
    assert label_two("Acme grew revenue by 20%", quote, "Acme grew revenue by 20%") == "claim"
    assert label_two("Acme grew revenue by 20%", quote, quote) != "confirmed"


@pytest.mark.parametrize(
    "quote", ["Acme says its plant is safe", "According to Acme, its plant is safe"]
)
def test_an_attribution_in_the_quotes_keeps_a_one_sided_fact_a_claim(quote: str) -> None:
    """Finding 4: `attributed_to` left out does not make the party's own statement a fact."""
    assert label_two("Acme's plant is safe", quote, quote) == "claim"
    assert label_two("Acme's plant is safe", quote, "Acme's plant is safe") == "claim"
    assert (
        label_two("Acme's plant is safe", "Acme's plant is safe", "Acme plant is safe")
        == "confirmed"
    )


def test_every_figure_of_the_text_is_compared_even_without_a_number() -> None:
    """Finding 5: 1,160,000 and 1,240,000 both round to 1.2 million but are not equal."""
    text = "Acme has 1.2 million users"
    one, two = "Acme has 1,160,000 users", "Acme has 1,240,000 users"
    for number in (None, "1.2 million users"):
        assert label_two(text, one, two, number=number) in {"claim", "figures_differ"}
    assert label_two(text, one, one) == "confirmed"
    assert label_two(text, "Acme has 1.2 million users", one) == "confirmed"


def test_a_second_figure_in_the_text_is_compared_too() -> None:
    text = "Acme grew revenue by 20% to 5 billion dollars"
    a = "Acme grew revenue by 20% to 5 billion dollars"
    b = "Acme grew revenue by 20% to 6 billion dollars"
    assert label_two(text, a, a, number="20%") == "confirmed"
    assert label_two(text, a, b, number="20%") != "confirmed"


def test_a_fraction_is_one_quantity_never_two_integers() -> None:
    """Finding 6."""
    half = "Acme owns 1/2 share"
    assert label_two("Acme owns 1 share", half, half) != "confirmed"
    assert label_two("Acme owns 2 share", half, half) != "confirmed"
    assert label_two("Acme owns 1 share", "Acme owns 1 / 2 share", half) != "confirmed"
    assert (
        label_two("Acme owns 1 share", "Acme owns 1\u00bd share", "Acme owns 1 share")
        != "confirmed"
    )
    assert label_two("Acme owns 1 share", "Acme owns 1 share", "Acme owns 1 share") == "confirmed"


_PREDICATES = [
    "grew revenue",
    "cut costs",
    "hired staff",
    "sold shares",
    "opened plants",
    "paid debts",
]


@settings(max_examples=60, deadline=None)
@given(
    st.sampled_from(_PREDICATES),
    st.sampled_from(_PREDICATES),
    st.integers(2, 90),
)
def test_property_a_different_predicate_never_confirms(p: str, q: str, n: int) -> None:
    text = f"Acme {p} by {n}%"
    label = label_two(text, f"Acme {p} by {n}%", f"Acme {q} by {n}%")
    if p == q:
        assert label == "confirmed"
    else:
        assert label != "confirmed"


@settings(max_examples=60, deadline=None)
@given(
    st.sampled_from(["says", "said", "claims", "announced", "told reporters", "according to Acme"]),
    st.sampled_from(_PREDICATES),
)
def test_property_an_attribution_marker_never_confirms(marker: str, p: str) -> None:
    plain = f"Acme {p} in 2026"
    marked = f"Acme {marker} it {p} in 2026"
    for quotes in ((marked, marked), (marked, plain), (plain, marked)):
        assert label_two(f"Acme {p} in 2026", *quotes) != "confirmed"


@settings(max_examples=60, deadline=None)
@given(st.integers(1_150_000, 1_249_999), st.integers(1_150_000, 1_249_999))
def test_property_figures_that_differ_never_confirm_through_a_rounded_text(a: int, b: int) -> None:
    """Both figures round to the text's "1.2 million"; they still must agree with each other."""
    text = "Acme has 1.2 million users"
    label = label_two(text, f"Acme has {a:,} users", f"Acme has {b:,} users")
    if a != b:
        assert label != "confirmed"


@settings(max_examples=40, deadline=None)
@given(st.integers(1, 9), st.integers(2, 9))
def test_property_a_fraction_never_confirms_either_of_its_integers(a: int, b: int) -> None:
    quote = f"Acme owns {a}/{b} share"
    for whole in (a, b):
        assert label_two(f"Acme owns {whole} share", quote, quote) != "confirmed"
