"""Agency copies found in downloaded article pages (TRD §7.2, FR-SRC-05, FR-BAR-01, FR-BAR-08).

Bar-critical. Detection only ever merges owner groups, so an independent count can only fall:
a Forming story never becomes Print and a Claim never becomes Confirmed. Every text here is a
short invented excerpt, never real article text.
"""

import hashlib
import random
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from pipeline.config import CONFIG_DIR, GroupingConfig, load_file
from pipeline.rules import independence
from pipeline.rules.bar import assess_bar
from pipeline.rules.copies import (
    AgencyRules,
    credited_agencies,
    find_copies,
    same_text_share,
    shingles,
)
from pipeline.rules.independence import CopyEvidence, compile_wire_credits
from pipeline.schemas import Item

T0 = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
GROUPING = load_file(CONFIG_DIR / "grouping.yaml", GroupingConfig)
CFG = GROUPING.agency_copies
RULES = AgencyRules.from_config(CFG)
CREDITS = compile_wire_credits(GROUPING.wire_credits)
EVIDENCE = frozenset({"thomson-reuters", "associated-press", "afp", "g1", "g2", "g3", "bloomberg"})

REUTERS = "thomson-reuters"
AP = "associated-press"
AFP = "afp"
PTI = "press-trust-of-india"
ANI = "asian-news-international"


def sentences(topic: str, count: int) -> list[str]:
    """`count` invented sentences about `topic`: no two share a run of words, across topics too."""
    return [" ".join(f"{topic}{n}w{j}" for j in range(12)) + "." for n in range(count)]


def article(
    topic: str, count: int = 14, *, head: Sequence[str] = (), tail: Sequence[str] = ()
) -> str:
    return "\n".join([*head, *sentences(topic, count), *tail])


# ---- Config -----------------------------------------------------------------------------------


def test_every_wire_credit_names_a_listed_agency() -> None:
    listed = {a.owner_group for a in CFG.agencies}
    assert {c.owner_group for c in GROUPING.wire_credits} <= listed


def test_config_lists_the_agencies_of_the_owner_decision() -> None:
    names = {n for a in CFG.agencies for n in a.names}
    assert {"Reuters", "AP", "AFP", "PTI", "ANI"} <= names


def test_config_rejects_a_name_listed_twice() -> None:
    data = GROUPING.model_dump()
    data["agency_copies"]["agencies"][1]["names"].append("reuters")
    with pytest.raises(ValidationError, match="more than once"):
        GroupingConfig.model_validate(data)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("same_text_containment", 0),
        ("same_text_containment", 1.5),
        ("shingle_words", 2),
        ("min_words", 4),
        ("head_chars", 0),
    ],
)
def test_config_rejects_bad_thresholds(field: str, value: float) -> None:
    data = GROUPING.model_dump()
    data["agency_copies"][field] = value
    with pytest.raises(ValidationError):
        GroupingConfig.model_validate(data)


# ---- Signal 1: an agency credit for the whole report ---------------------------------------------


def credited(text: str) -> frozenset[str]:
    return credited_agencies(text, RULES)


@pytest.mark.parametrize(
    ("head", "group"),
    [
        ("LONDON (Reuters) - Rescuers found the lantern buoy on Friday.", REUTERS),
        ("LONDON, Dec 6 (Reuters) - Rescuers found the lantern buoy.", REUTERS),
        ("(Reuters) - Rescuers found the lantern buoy on Friday.", REUTERS),
        ("NEW YORK (AP) — Rescuers found the lantern buoy.", AP),
        ("PARIS (AFP) - Rescuers found the lantern buoy.", AFP),
        (
            "New Delhi, Dec 6 (PTI) Rescuers found the lantern buoy.",
            None,
        ),  # no dash: not a dateline
        ("New Delhi, Dec 6 (PTI) - Rescuers found the lantern buoy.", PTI),
        ("Mumbai (Maharashtra) [India], December 6 (ANI): Rescuers found the buoy.", ANI),
        ("By Reuters Staff", REUTERS),
        ("By The Associated Press", AP),
        ("Associated Press", AP),
        ("AFP", AFP),
        ("PTI | December 6, 2026", PTI),
        ("Source: AFP", AFP),
        ("PTI", PTI),
    ],
)
def test_a_dateline_or_byline_credit_marks_a_copy(head: str, group: str | None) -> None:
    found = credited(article("buoy", head=[head]))
    assert found == (frozenset({group}) if group else frozenset())


@pytest.mark.parametrize(
    ("tail", "groups"),
    [
        ("(Reuters)", {REUTERS}),
        ("(AFP)", {AFP}),
        ("(FRANCE 24 with AFP)", {AFP}),
        ("(FRANCE 24 with AFP).", {AFP}),
        ("(With Bloomberg and Reuters inputs)", {"bloomberg", REUTERS}),
        ("(With PTI inputs)", {PTI}),
        ("— AP", {AP}),
        ("- PTI", {PTI}),
        ("-- ANI", {ANI}),
        ("— The Associated Press", {AP}),
        ("Reuters", {REUTERS}),
        ("(ANI)", {ANI}),
    ],
)
def test_a_closing_credit_line_marks_a_copy(tail: str, groups: set[str]) -> None:
    assert credited(article("buoy", tail=[tail])) == frozenset(groups)


@pytest.mark.parametrize(
    "line",
    [
        "Divers told Reuters that the lantern buoy had drifted far from its mooring.",
        "The harbour master told the Associated Press the buoy was found on Friday.",
        "Reuters reported that the lantern buoy had been found.",
        "As per Reuters, the crew logged a reading beside the pier.",
        "According to AFP, rescuers found the lantern buoy.",
        "The Associated Press report also quoted a survivor.",
        "Photo: Reuters",
        "(Photo: Reuters)",
        "Reuters/Jane Roe",
        "— The Associated Press contributed to this report.",
        "Our own reporter spoke to the PTI correspondent in the harbour on Friday evening.",
        "Reuters said the lantern buoy was found, and the harbour master later confirmed that "
        "it had drifted.",
    ],
)
def test_a_passing_attribution_is_not_a_copy_credit(line: str) -> None:
    for text in (
        article("buoy", head=[line]),
        article("buoy", tail=[line]),
        article("buoy", head=["A plain standfirst."], tail=[line]),
    ):
        assert credited(text) == frozenset(), line


def test_a_credit_in_the_middle_of_the_article_is_not_a_copy_credit() -> None:
    body = sentences("buoy", 60)
    body.insert(30, "Reuters")
    body.insert(31, "PARIS (AFP) - The lantern buoy was found.")
    assert credited("\n".join(body)) == frozenset()


def test_a_long_line_is_not_a_credit_line() -> None:
    padding = "x" * (CFG.max_credit_line_chars + 5)
    line = f"By Reuters Staff {padding}"
    assert credited(article("buoy", head=[line])) == frozenset()


def test_a_dateline_may_follow_a_standfirst_inside_the_head_zone() -> None:
    text = article(
        "buoy", head=["Lantern buoy found", "A short standfirst.", "ROME (AFP) - Found."]
    )
    assert credited(text) == frozenset({AFP})


def test_a_dateline_far_from_the_start_is_not_a_copy_credit() -> None:
    filler = ["Filler words " * 20] * 8  # well past head_chars
    text = article("buoy", head=[*filler, "ROME (AFP) - Found."])
    assert credited(text) == frozenset()


def test_several_agencies_in_one_credit_all_count() -> None:
    assert credited(article("buoy", tail=["(Reuters and AFP)"])) == frozenset({REUTERS, AFP})


def test_names_match_whole_words_and_case_sensitively() -> None:
    assert credited(article("buoy", head=["By MAPLE"])) == frozenset()
    assert credited(article("buoy", head=["ROME (reuters) - Found."])) == frozenset()
    assert credited(article("buoy", head=["ROME (NOTAFP) - Found."])) == frozenset()


def test_agency_names_come_from_config() -> None:
    other = load_file(CONFIG_DIR / "grouping.yaml", GroupingConfig).model_dump()
    other["agency_copies"]["agencies"].append({"owner_group": "xinhua", "names": ["Xinhua"]})
    rules = AgencyRules.from_config(GroupingConfig.model_validate(other).agency_copies)
    text = article("buoy", head=["BEIJING (Xinhua) - Found."])
    assert credited_agencies(text, RULES) == frozenset()
    assert credited_agencies(text, rules) == frozenset({"xinhua"})


def test_a_remapped_agency_group_follows_the_registry() -> None:
    rules = AgencyRules.from_config(CFG, {REUTERS: "reuters-current"})
    assert credited_agencies(article("buoy", head=["By Reuters Staff"]), rules) == frozenset(
        {"reuters-current"}
    )


# ---- Signal 2: substantially the same article text -----------------------------------------------


def share(a: str, b: str) -> float:
    left, right = shingles(a, RULES), shingles(b, RULES)
    assert left is not None
    assert right is not None
    return same_text_share(left, right)


def test_identical_text_is_the_same_text() -> None:
    text = article("buoy")
    assert share(text, text) == 1.0


def test_a_lightly_edited_reprint_is_the_same_text() -> None:
    original = sentences("buoy", 16)
    reprint = [*sentences("other", 2), *original[2:15], "A closing line of the second outlet."]
    assert share("\n".join(original), "\n".join(reprint)) >= CFG.same_text_containment


def test_a_trimmed_copy_is_the_same_text_as_the_longer_article() -> None:
    original = sentences("buoy", 20)
    assert share("\n".join(original), "\n".join(original[4:14])) == 1.0


def test_case_punctuation_and_spacing_do_not_matter() -> None:
    text = article("buoy")
    changed = text.upper().replace(".", " ;").replace(" ", "  ")
    assert share(text, changed) == 1.0


def test_two_independent_reports_sharing_a_quote_are_not_the_same_text() -> None:
    quote = "We will not rest until every reading beside every pier is checked twice by the crew."
    one = "\n".join([quote, *sentences("harbour", 14)])
    two = "\n".join([*sentences("estuary", 14), quote])
    assert 0 < share(one, two) < CFG.same_text_containment
    assert share(one, two) < 0.1


def test_text_shorter_than_min_words_has_no_fingerprint() -> None:
    assert shingles("Lantern buoy found. " * 5, RULES) is None
    assert shingles(" ".join(["word"] * (CFG.min_words - 1)), RULES) is None
    assert shingles(" ".join(f"w{n}" for n in range(CFG.min_words)), RULES) is not None


def rules_with(containment: float) -> AgencyRules:
    data = GROUPING.model_dump()
    data["agency_copies"]["same_text_containment"] = containment
    return AgencyRules.from_config(GroupingConfig.model_validate(data).agency_copies)


def test_the_threshold_is_inclusive_and_read_from_config() -> None:
    """A text sharing exactly half of its sequences with a longer one: 60 of its 120."""
    k, m = CFG.shingle_words, 60
    base = [f"w{n}" for n in range(300)]
    other = base[: m + k - 1] + [f"z{n}" for n in range(m)]
    texts = {"a": " ".join(base), "b": " ".join(other)}
    assert share(texts["a"], texts["b"]) == 0.5
    assert find_copies(texts, rules_with(0.5)).same_text == (("a", "b"),)
    assert find_copies(texts, rules_with(0.51)).same_text == ()


# ---- find_copies ------------------------------------------------------------------------------


def test_find_copies_reports_credits_and_same_text_pairs() -> None:
    texts = {
        "a": article("buoy", head=["PARIS (AFP) - Found."]),
        "b": article("buoy", head=["Our standfirst."]),
        "c": article("harbour", tail=["(FRANCE 24 with AFP)"]),
        "d": article("estuary"),
    }
    found = find_copies(texts, RULES)
    assert found.credits == {"a": frozenset({AFP}), "c": frozenset({AFP})}
    assert found.same_text == (("a", "b"),)


def test_find_copies_ignores_texts_that_are_too_short() -> None:
    short = "Lantern buoy found. " * 5
    found = find_copies({"a": short, "b": short}, RULES)
    assert found.same_text == ()


def test_find_copies_does_not_depend_on_order() -> None:
    texts = {k: article(t) for k, t in [("a", "buoy"), ("b", "buoy"), ("c", "buoy"), ("d", "x")]}
    forward = find_copies(texts, RULES)
    backward = find_copies(dict(reversed(list(texts.items()))), RULES)
    assert forward == backward
    assert forward.same_text == (("a", "b"), ("a", "c"), ("b", "c"))


def test_no_copy_evidence_is_empty() -> None:
    assert CopyEvidence().empty
    assert not find_copies({"a": article("buoy", head=["By AFP"])}, RULES).empty


# ---- Counting with copy evidence -----------------------------------------------------------


def item_id(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()[:12]


def make(name: str, owner: str, role: str = "evidence", *, minutes: int = 0) -> Item:
    return Item.model_validate(
        {
            "id": item_id(name),
            "source_id": owner,
            "role": role,
            "url": f"https://{owner}.example/{name}",
            "headline": f"Headline {name}",
            "excerpt": "",
            "published_at": T0 + timedelta(minutes=minutes),
            "owner_group": owner,
            "republished_of": None,
            "kept": True,
            "drop_reason": None,
            "section_hints": [],
            "labels": [],
        }
    )


def count(items: Sequence[Item], copies: CopyEvidence | None) -> tuple[int, int]:
    return (
        independence.places_found(items, wire_credits=CREDITS, copies=copies),
        independence.independent_count(
            items, wire_credits=CREDITS, evidence_owners=EVIDENCE, copies=copies
        ),
    )


def test_two_outlets_crediting_one_agency_page_are_one_place() -> None:
    a, b = make("a", "g1"), make("b", "g2", minutes=1)
    copies = CopyEvidence({a.id: frozenset({PTI}), b.id: frozenset({PTI})})
    assert count([a, b], None) == (2, 2)
    assert count([a, b], copies) == (1, 1)


def test_an_outlet_crediting_a_wire_merges_with_the_wire_item() -> None:
    wire, copy = make("w", REUTERS), make("c", "g1", minutes=1)
    copies = CopyEvidence({copy.id: frozenset({REUTERS})})
    assert count([wire, copy], copies) == (1, 1)


def test_an_outlet_crediting_two_agencies_never_merges_the_two_agencies() -> None:
    """ "With Bloomberg and Reuters inputs" makes the outlet depend on them, not them on each
    other: both agencies stay places of their own."""
    bloomberg, reuters = make("b", "bloomberg"), make("r", REUTERS, minutes=1)
    outlet = make("x", "g1", minutes=2)
    copies = CopyEvidence({outlet.id: frozenset({"bloomberg", REUTERS})})
    assert count([bloomberg, reuters, outlet], None) == (3, 3)
    assert count([bloomberg, reuters, outlet], copies) == (2, 2)
    assert count([bloomberg, outlet], copies) == (1, 1)
    assert count([reuters, outlet], copies) == (1, 1)


def test_two_outlets_each_naming_two_agencies_join_on_the_one_they_share() -> None:
    a, b = make("a", "g1"), make("b", "g2", minutes=1)
    copies = CopyEvidence(
        {a.id: frozenset({"bloomberg", REUTERS}), b.id: frozenset({REUTERS, PTI})}
    )
    assert count([a, b], copies) == (1, 1)


def test_different_agencies_do_not_merge() -> None:
    a, b = make("a", "g1"), make("b", "g2", minutes=1)
    copies = CopyEvidence({a.id: frozenset({PTI}), b.id: frozenset({ANI})})
    assert count([a, b], copies) == (2, 2)


def test_same_text_merges_two_outlets_whatever_the_credit() -> None:
    a, b, c = make("a", "g1"), make("b", "g2", minutes=1), make("c", "g3", minutes=2)
    copies = CopyEvidence(same_text=((a.id, b.id),))
    assert count([a, b, c], copies) == (2, 2)


def test_evidence_that_names_an_item_outside_the_story_changes_nothing() -> None:
    a, b = make("a", "g1"), make("b", "g2", minutes=1)
    copies = CopyEvidence({"nope": frozenset({PTI})}, same_text=((a.id, "nope"),))
    assert count([a, b], copies) == (2, 2)


def test_a_discovery_outlet_is_merged_with_the_evidence_copy() -> None:
    a, d = make("a", "g1"), make("d", "d1", "discovery", minutes=1)
    copies = CopyEvidence(same_text=((a.id, d.id),))
    assert count([a, d], None) == (2, 1)
    places, independent = count([a, d], copies)
    assert (places, independent) == (1, 1)
    assert (
        assess_bar([a, d], wire_credits=CREDITS, evidence_owners=EVIDENCE, copies=copies).bar
        == "forming"
    )


def test_the_bar_prints_only_when_the_merged_counts_allow() -> None:
    a, b = make("a", "g1"), make("b", "g2", minutes=1)
    plain = assess_bar([a, b], wire_credits=CREDITS, evidence_owners=EVIDENCE)
    copies = CopyEvidence(same_text=((a.id, b.id),))
    merged = assess_bar([a, b], wire_credits=CREDITS, evidence_owners=EVIDENCE, copies=copies)
    assert plain.bar == "print"
    assert merged.bar == "forming"
    assert (merged.places_found, merged.independent_count) == (1, 1)


# ---- Property: detection can only lower a count (FR-BAR-08) --------------------------------

_GROUPS = ["g1", "g2", "g3", REUTERS, AP, "d1"]
_AGENCY_GROUPS = [REUTERS, AP, AFP, PTI, ANI, "g1", "d1"]


@st.composite
def stories_with_evidence(draw: st.DrawFn) -> tuple[list[Item], CopyEvidence]:
    count_ = draw(st.integers(min_value=1, max_value=7))
    items: list[Item] = []
    for n in range(count_):
        owner = draw(st.sampled_from(_GROUPS))
        items.append(make(f"p{n}", owner, "discovery" if owner == "d1" else "evidence", minutes=n))
    ids = [i.id for i in items] + ["outside"]
    credits = {
        i: frozenset(draw(st.lists(st.sampled_from(_AGENCY_GROUPS), min_size=1, max_size=2)))
        for i in ids
        if draw(st.booleans())
    }
    pairs = draw(st.lists(st.tuples(st.sampled_from(ids), st.sampled_from(ids)), max_size=6))
    return items, CopyEvidence(credits, tuple(sorted(pairs)))


@settings(max_examples=500, deadline=None)
@given(stories_with_evidence())
def test_copy_evidence_only_lowers_counts_and_never_below_one(
    story: tuple[list[Item], CopyEvidence],
) -> None:
    items, copies = story
    plain_places, plain_evidence = count(items, None)
    places, evidence = count(items, copies)
    assert places <= plain_places
    assert evidence <= plain_evidence
    assert (places >= 1) == (plain_places >= 1)
    assert (evidence >= 1) == (plain_evidence >= 1)
    assert evidence <= places


@settings(max_examples=500, deadline=None)
@given(stories_with_evidence())
def test_copy_evidence_never_turns_forming_into_print(
    story: tuple[list[Item], CopyEvidence],
) -> None:
    items, copies = story
    plain = assess_bar(items, wire_credits=CREDITS, evidence_owners=EVIDENCE)
    merged = assess_bar(items, wire_credits=CREDITS, evidence_owners=EVIDENCE, copies=copies)
    if plain.bar == "forming":
        assert merged.bar == "forming"
    if merged.bar == "print":
        assert plain.bar == "print"
    assert merged.verified == plain.verified


@settings(max_examples=300, deadline=None)
@given(stories_with_evidence())
def test_any_subset_of_items_is_never_counted_above_the_plain_count(
    story: tuple[list[Item], CopyEvidence],
) -> None:
    """A fact is counted over the items that state it: for every such subset, with any part of
    the evidence, the count is at most the plain one, so Confirmed never appears where the
    plain count gives a Claim."""
    items, copies = story
    half = CopyEvidence(dict(list(copies.credits.items())[::2]), tuple(copies.same_text[::2]))
    for subset in (items, items[::2], items[1::2]):
        if not subset:
            continue
        plain = count(subset, None)
        for evidence in (copies, half):
            places, independent = count(subset, evidence)
            assert independent <= plain[1]
            assert places <= plain[0]
            assert (independent >= 1) == (plain[1] >= 1)


@settings(max_examples=200, deadline=None)
@given(stories_with_evidence(), st.randoms(use_true_random=False))
def test_counts_with_copy_evidence_do_not_depend_on_item_order(
    story: tuple[list[Item], CopyEvidence], rnd: random.Random
) -> None:
    items, copies = story
    shuffled = list(items)
    rnd.shuffle(shuffled)
    assert count(shuffled, copies) == count(items, copies)
