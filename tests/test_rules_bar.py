"""The bar: Print or Forming from owner-group counts (FR-BAR-01/02/03/08).

Bar-critical. The counting itself is `independence.py`'s (tested in test_rules_independence.py);
these tests check the decision on top of it, and that it routes every combination of counts.
"""

import hashlib
from datetime import UTC, datetime, timedelta
from itertools import product

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pipeline.config import WireCreditConfig
from pipeline.rules.bar import BarDecision, assess_bar, decide_bar
from pipeline.rules.independence import compile_wire_credits, tag_republished
from pipeline.schemas import Item

T0 = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
CREDITS = compile_wire_credits([WireCreditConfig(text="(Reuters)", owner_group="reuters-group")])
OWNERS = frozenset({"reuters-group", "bbc-group", "ft-group"})


def item(
    name: str,
    owner: str,
    role: str = "evidence",
    *,
    minutes: int = 0,
    copy_of: str | None = None,
    kept: bool = True,
    headline: str | None = None,
) -> Item:
    return Item.model_validate(
        {
            "id": hashlib.sha256(name.encode()).hexdigest()[:12],
            "source_id": f"source-{name}",
            "role": role,
            "url": f"https://{name}.example/story",
            "headline": headline or f"Headline {name}",
            "excerpt": "",
            "published_at": T0 + timedelta(minutes=minutes),
            "owner_group": owner,
            "republished_of": hashlib.sha256(copy_of.encode()).hexdigest()[:12]
            if copy_of
            else None,
            "kept": kept,
            "drop_reason": None if kept else "dropped",
            "section_hints": [],
            "labels": [],
        }
    )


def assess(*items: Item) -> BarDecision:
    return assess_bar(
        list(items),
        wire_credits=CREDITS,
        evidence_owners=OWNERS,
        lookup={i.id: i for i in items},
    )


# ---- decide_bar: every combination of counts ------------------------------------------------


@pytest.mark.parametrize(
    ("places", "independent", "bar"),
    [
        (1, 0, "forming"),  # one place, discovery only
        (1, 1, "forming"),  # found in 1 place
        (2, 0, "forming"),  # 2 discovery places, no evidence (FR-BAR-01: not verified)
        (2, 1, "print"),  # 1 discovery + 1 evidence
        (2, 2, "print"),
        (3, 0, "forming"),
        (3, 1, "print"),
        (5, 5, "print"),
    ],
)
def test_decide_bar_table(places: int, independent: int, bar: str) -> None:
    decision = decide_bar(places, independent)
    assert decision == BarDecision(places, independent, independent >= 1, bar)  # type: ignore[arg-type]


def test_decide_bar_every_small_combination() -> None:
    for places, independent in product(range(1, 8), range(0, 8)):
        if independent > places:
            continue
        expected = "print" if places >= 2 and independent >= 1 else "forming"
        assert decide_bar(places, independent).bar == expected


@pytest.mark.parametrize(("places", "independent"), [(0, 0), (-1, 0), (2, 3), (2, -1)])
def test_impossible_counts_are_refused(places: int, independent: int) -> None:
    with pytest.raises(ValueError, match=r"at least one place|between 0 and"):
        decide_bar(places, independent)


@given(st.integers(1, 50), st.integers(0, 50))
def test_print_needs_two_places_and_one_evidence_owner(places: int, independent: int) -> None:
    if independent > places:
        return
    decision = decide_bar(places, independent)
    assert (decision.bar == "print") == (places >= 2 and independent >= 1)
    assert decision.verified == (independent >= 1)


# ---- assess_bar: the FR-BAR cases on items --------------------------------------------------


def test_found_in_one_place_is_forming() -> None:
    d = assess(item("a", "bbc-group"))
    assert (d.places_found, d.independent_count, d.verified, d.bar) == (1, 1, True, "forming")


def test_two_discovery_places_without_evidence_is_forming() -> None:
    d = assess(item("a", "hn", "discovery"), item("b", "reddit", "discovery"))
    assert (d.places_found, d.independent_count, d.verified, d.bar) == (2, 0, False, "forming")


def test_two_outlets_of_one_owner_is_forming() -> None:
    d = assess(item("a", "bbc-group"), item("b", "bbc-group", minutes=5))
    assert (d.places_found, d.independent_count, d.bar) == (1, 1, "forming")


def test_wire_story_and_three_republished_copies_count_as_one_place() -> None:
    wire = item("wire", "reuters-group")
    copies = [
        item(f"c{n}", owner, minutes=n, copy_of="wire")
        for n, owner in ((1, "bbc-group"), (2, "ft-group"), (3, "bbc-group"))
    ]
    d = assess(wire, *copies)
    assert (d.places_found, d.independent_count, d.bar) == (1, 1, "forming")


def test_unlinked_wire_credit_counts_for_the_wire() -> None:
    d = assess(item("a", "bbc-group", headline="Atlas launched (Reuters)"))
    assert (d.places_found, d.independent_count, d.bar) == (1, 1, "forming")


def test_one_discovery_and_one_evidence_place_is_printed() -> None:
    d = assess(item("a", "hn", "discovery"), item("b", "bbc-group", minutes=5))
    assert (d.places_found, d.independent_count, d.verified, d.bar) == (2, 1, True, "print")


def test_two_independent_evidence_places_are_printed() -> None:
    d = assess(item("a", "bbc-group"), item("b", "ft-group", minutes=5))
    assert (d.places_found, d.independent_count, d.bar) == (2, 2, "print")


def test_a_copy_of_a_discovery_item_adds_no_evidence() -> None:
    # The evidence outlet only republishes the discovery item: one place, never verified.
    d = assess(item("a", "hn", "discovery"), item("b", "bbc-group", minutes=5, copy_of="a"))
    assert (d.places_found, d.independent_count, d.verified, d.bar) == (1, 0, False, "forming")


def test_dropped_items_never_count() -> None:
    d = assess(item("a", "bbc-group"), item("b", "ft-group", minutes=5, kept=False))
    assert (d.places_found, d.bar) == (1, "forming")


def test_nothing_kept_is_refused() -> None:
    with pytest.raises(ValueError, match="at least one place"):
        assess(item("a", "bbc-group", kept=False))


def test_credited_copy_never_makes_two_places_with_its_wire_original() -> None:
    """The wire group's first item is an unrelated reprint of another agency's story. A credited
    copy is linked to it, so it counts for that agency; the explicit credit merges it back with
    the wire, so the original plus its own copy are one place: Forming, not Print."""
    credits = compile_wire_credits(
        [
            WireCreditConfig(text="(Reuters)", owner_group="reuters-group"),
            WireCreditConfig(text="(AP)", owner_group="ap-group"),
        ]
    )
    owners = frozenset({"reuters-group", "ap-group", "bbc-group"})
    agency = item("agency", "ap-group", headline="Dam bursts in the north")
    reprint = item("reprint", "reuters-group", minutes=1, headline="Dam bursts in the north")
    original = item("original", "reuters-group", minutes=2, headline="Harbour shut as storm")
    copy = item("copy", "bbc-group", minutes=3, headline="Harbour closes as storm nears")
    reprint = reprint.model_copy(update={"excerpt": "(AP) - A dam burst."})
    copy = copy.model_copy(update={"excerpt": "(Reuters) - The harbour closed."})

    tagged = tag_republished(
        [agency, reprint, original, copy],
        similarity=lambda a, b: 0.0,
        threshold=0.92,
        wire_credits=credits,
    )
    by_id = {i.id: i for i in tagged}
    assert by_id[copy.id].republished_of == agency.id  # A2's link on main, unchanged

    d = assess_bar(
        [by_id[original.id], by_id[copy.id]],
        wire_credits=credits,
        evidence_owners=owners,
        lookup=by_id,
    )
    assert (d.places_found, d.independent_count, d.bar) == (1, 1, "forming")


def test_identical_headlines_from_two_owners_are_forming() -> None:
    first = item("a", "bbc-group", headline="Harbour closes as storm nears")
    second = item("b", "ft-group", minutes=5, headline="HARBOUR CLOSES, as storm nears")
    d = assess(first, second)
    assert (d.places_found, d.independent_count, d.bar) == (1, 1, "forming")
