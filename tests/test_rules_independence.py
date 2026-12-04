"""Independence: owner groups, republished copies, counts (TRD §7.2, FR-SRC-05, T-M1-08).

Bar-critical. Every case checks that a place is never counted more than once: same-owner
outlets merge, republished and wire copies count once for the original, and discovery items
never count as evidence.
"""

import hashlib
import itertools
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from pipeline.config import CONFIG_DIR, GroupingConfig, load_file
from pipeline.rules.independence import (
    WIRE_CREDITS,
    evidence_groups,
    independent_count,
    place_groups,
    places_found,
    tag_republished,
    wire_credit_group,
)
from pipeline.schemas import Item

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
THRESHOLD = load_file(CONFIG_DIR / "grouping.yaml", GroupingConfig).republished_similarity


def make(
    name: str,
    owner: str,
    role: str = "evidence",
    *,
    minutes: int = 0,
    headline: str | None = None,
    excerpt: str = "",
    republished_of: str | None = None,
    kept: bool = True,
) -> Item:
    return Item.model_validate(
        {
            "id": item_id(name),
            "source_id": owner,
            "role": role,
            "url": f"https://{owner}.example/{name}",
            "headline": headline or f"Headline {name}",
            "excerpt": excerpt,
            "published_at": T0 + timedelta(minutes=minutes),
            "owner_group": owner,
            "republished_of": republished_of,
            "kept": kept,
            "drop_reason": None if kept else "label:opinion",
            "section_hints": [],
        }
    )


def item_id(name: str) -> str:
    return hashlib.sha256(name.encode()).hexdigest()[:12]


def by_text(a: Item, b: Item) -> float:
    """Fake similarity: 1.0 for identical headlines, else 0.0."""
    return 1.0 if a.headline == b.headline else 0.0


def links(items: Sequence[Item]) -> dict[str, str | None]:
    return {item.id: item.republished_of for item in items}


# ---- PRD FR-SRC-05 acceptance --------------------------------------------------------------


def test_fr_src_05_same_owner_and_wire_copy() -> None:
    """3 items from 2 outlets of one owner + 1 wire copy -> 1 (+ the original wire)."""
    wired = make("wired-1", "conde-nast", minutes=10)
    wired2 = make("wired-2", "conde-nast", minutes=20)
    arstechnica = make("ars-1", "conde-nast", minutes=30)
    original = make("reuters-1", "thomson-reuters", headline="Acme releases Atlas 2")
    copy = make(
        "cnbc-copy",
        "cnbc",
        minutes=40,
        headline="Acme releases Atlas 2",
        excerpt="SAN FRANCISCO (Reuters) - Acme released Atlas 2 on Wednesday.",
    )
    same_owner = [wired, wired2, arstechnica]

    assert independent_count(same_owner) == 1
    tagged = tag_republished([*same_owner, copy, original], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged)[copy.id] == original.id
    assert independent_count(tagged) == 2  # Condé Nast + the original wire
    assert places_found(tagged) == 2
    # Without the original in the story, the copy still counts only for Reuters' place.
    assert independent_count([*same_owner, copy]) == 2


# ---- Owner groups --------------------------------------------------------------------------


def test_same_owner_counts_once() -> None:
    items = [make("nature-1", "springer-nature"), make("sciam-1", "springer-nature", minutes=5)]
    assert independent_count(items) == 1
    assert places_found(items) == 1


def test_seed_owner_groups_merge_outlets() -> None:
    seed = yaml.safe_load((CONFIG_DIR / "seed_sources.yaml").read_text(encoding="utf-8"))
    owners = {s["id"]: s["owner_group"] for s in seed["sources"]}
    nature, sciam = owners["nature"], owners["sciam"]
    items = [make("n", nature), make("s", sciam, minutes=1)]
    assert nature == sciam
    assert independent_count(items) == 1


def test_different_owners_count_separately() -> None:
    items = [make("a", "bbc"), make("b", "npr"), make("c", "dw")]
    assert independent_count(items) == 3
    assert places_found(items) == 3


# ---- Discovery -----------------------------------------------------------------------------


def test_discovery_counts_as_a_place_never_as_evidence() -> None:
    items = [make("hn", "y-combinator", "discovery"), make("r", "reddit", "discovery")]
    assert places_found(items) == 2
    assert independent_count(items) == 0
    assert evidence_groups(items) == frozenset()


def test_one_discovery_and_one_evidence_place() -> None:
    items = [make("hn", "y-combinator", "discovery"), make("bbc", "bbc")]
    assert places_found(items) == 2
    assert independent_count(items) == 1


def test_discovery_sources_of_one_company_are_one_place() -> None:
    items = [
        make("gh-trending", "microsoft", "discovery"),
        make("github-blog", "microsoft", "discovery", minutes=1),
        make("ms-blog", "microsoft", "discovery", minutes=2),
    ]
    assert places_found(items) == 1


def test_discovery_and_evidence_of_one_owner_are_one_place() -> None:
    items = [make("blog", "acme", "discovery"), make("news", "acme", minutes=1)]
    assert places_found(items) == 1
    assert independent_count(items) == 1


def test_evidence_copy_of_a_discovery_post_adds_no_place() -> None:
    blog = make("blog", "google", "discovery", headline="Introducing Atlas 2")
    copy = make("tc", "techcrunch", minutes=5, headline="Introducing Atlas 2")
    tagged = tag_republished([blog, copy], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged)[copy.id] == blog.id
    assert places_found(tagged) == 1
    assert independent_count(tagged) == 1


def test_two_outlets_copying_one_blog_post_are_one_place() -> None:
    blog = make("blog", "google", "discovery", headline="Introducing Atlas 2")
    tc = make("tc", "techcrunch", minutes=5, headline="Introducing Atlas 2")
    vb = make("vb", "venturebeat", minutes=6, headline="Introducing Atlas 2")
    tagged = tag_republished([vb, tc, blog], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged) == {blog.id: None, tc.id: blog.id, vb.id: blog.id}
    assert places_found(tagged) == 1
    assert independent_count(tagged) == 1


# ---- Republished copies ---------------------------------------------------------------------


def test_wire_story_and_three_copies_are_one_place() -> None:
    """a4-verifier.md fixture: wire story + 3 republished copies, nothing else -> 1 place."""
    wire = make("ap-1", "associated-press", headline="Quake hits coast")
    copies = [
        make(f"copy-{owner}", owner, minutes=5 + n, headline="Quake hits coast")
        for n, owner in enumerate(["npr", "guardian-media-group", "the-hindu-group"])
    ]
    tagged = tag_republished([*copies, wire], similarity=by_text, threshold=THRESHOLD)
    assert all(links(tagged)[c.id] == wire.id for c in copies)
    assert links(tagged)[wire.id] is None
    assert places_found(tagged) == 1
    assert independent_count(tagged) == 1


@pytest.mark.parametrize(
    ("text", "group"),
    [
        ("LONDON (Reuters) - Prices rose.", "thomson-reuters"),
        ("WASHINGTON (AP) \u2014 Congress voted.", "associated-press"),
        ("Congress voted on Tuesday. \u2014 AP", "associated-press"),
        ("Congress voted on Tuesday. \u2013 AP", "associated-press"),
        ("Congress voted on Tuesday. - AP", "associated-press"),
        ("Talks resumed, AFP reported.", "afp"),
        ("Plain report with no credit.", None),
        ("Reuters reported that prices rose.", None),
        ("The APAC market grew.", None),
        ("Snap-AP pairs", None),
        ("CHAFP and AFPs", None),
    ],
)
def test_wire_credit_detection(text: str, group: str | None) -> None:
    assert wire_credit_group(make("x", "bbc", excerpt=text)) == group


def test_wire_credit_in_headline() -> None:
    item = make("x", "bbc", headline="Quake hits coast (AP)")
    assert wire_credit_group(item) == "associated-press"


def test_own_credit_is_not_a_copy() -> None:
    item = make("x", "thomson-reuters", excerpt="LONDON (Reuters) - AFP said talks resumed.")
    assert wire_credit_group(item) is None


def test_first_credit_in_the_text_wins() -> None:
    item = make("x", "bbc", excerpt="PARIS (AFP) - Officials, quoted by (Reuters), said...")
    assert wire_credit_group(item) == "afp"


def test_wire_credit_groups_exist_in_the_seed_registry() -> None:
    seed = yaml.safe_load((CONFIG_DIR / "seed_sources.yaml").read_text(encoding="utf-8"))
    wire_groups = {s["owner_group"] for s in seed["sources"] if s["category"] == "wire"}
    assert {credit.owner_group for credit in WIRE_CREDITS} <= wire_groups


def test_wire_copy_links_to_the_earliest_wire_item_even_if_published_later() -> None:
    copy = make("copy", "cnbc", excerpt="(Reuters) - Prices rose.")
    reuters_late = make("r2", "thomson-reuters", minutes=30)
    reuters_early = make("r1", "thomson-reuters", minutes=10)
    tagged = tag_republished(
        [copy, reuters_late, reuters_early], similarity=by_text, threshold=THRESHOLD
    )
    assert links(tagged)[copy.id] == reuters_early.id
    assert independent_count(tagged) == 1


def test_wire_copy_without_the_original_counts_for_the_wire() -> None:
    copy = make("copy", "cnbc", excerpt="(Reuters) - Prices rose.")
    reuters = make("r", "thomson-reuters", minutes=5)
    tagged = tag_republished([copy], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged)[copy.id] is None
    # Alone it is one place; with Reuters' own item it is still one.
    assert independent_count(tagged) == 1
    assert independent_count([*tagged, reuters]) == 1


def test_a_copy_never_adds_a_place() -> None:
    """An outlet's own report and its copy of a wire story: one place (strictest reading)."""
    own = make("own", "cnbc")
    copy = make("copy", "cnbc", minutes=1, excerpt="(Reuters) - Prices rose.")
    copy_afp = make("copy2", "cnbc", minutes=2, excerpt="Talks resumed, AFP said.")
    assert independent_count([own, copy, copy_afp]) == 1
    assert places_found([own, copy, copy_afp]) == 1


def test_near_identical_text_links_only_to_an_earlier_item() -> None:
    first = make("first", "bbc", headline="Same text")
    second = make("second", "npr", minutes=5, headline="Same text")
    tagged = tag_republished([second, first], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged) == {second.id: first.id, first.id: None}


def test_similarity_threshold_is_inclusive_and_from_config() -> None:
    first = make("first", "bbc")
    second = make("second", "npr", minutes=5)

    tagged = tag_republished(
        [first, second], similarity=lambda a, b: THRESHOLD, threshold=THRESHOLD
    )
    assert links(tagged)[second.id] == first.id
    below = tag_republished(
        [first, second], similarity=lambda a, b: THRESHOLD - 1e-9, threshold=THRESHOLD
    )
    assert links(below)[second.id] is None
    assert independent_count(below) == 2


def test_same_owner_similar_items_are_not_linked() -> None:
    first = make("first", "bbc", headline="Same text")
    second = make("second", "bbc", minutes=5, headline="Same text")
    tagged = tag_republished([first, second], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged) == {first.id: None, second.id: None}
    assert independent_count(tagged) == 1


def test_simultaneous_copies_break_ties_by_id() -> None:
    a = make("a", "bbc", headline="Same text")
    b = make("b", "npr", headline="Same text")
    tagged = tag_republished([a, b], similarity=by_text, threshold=THRESHOLD)
    first, second = sorted([a, b], key=lambda i: i.id)
    assert links(tagged) == {first.id: None, second.id: first.id}


def test_chains_link_to_the_root_original() -> None:
    a = make("a", "bbc", headline="Text A")
    b = make("b", "npr", minutes=1, headline="Text A")
    c = make("c", "dw", minutes=2, headline="Text C")

    def sim(x: Item, y: Item) -> float:
        # c is near-identical to b only.
        pair = {x.id, y.id}
        if pair == {b.id, c.id}:
            return 1.0
        return by_text(x, y)

    tagged = tag_republished([c, b, a], similarity=sim, threshold=THRESHOLD)
    assert links(tagged) == {a.id: None, b.id: a.id, c.id: a.id}
    assert places_found(tagged) == 1


def test_a_wire_item_matching_its_own_earlier_copy_is_not_linked_back() -> None:
    copy = make("copy", "cnbc", headline="Prices rise", excerpt="(Reuters) - Prices rose.")
    reuters = make("r", "thomson-reuters", minutes=5, headline="Prices rise")
    tagged = tag_republished([copy, reuters], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged) == {copy.id: reuters.id, reuters.id: None}
    assert independent_count(tagged) == 1


def test_wire_copy_falls_back_to_similarity_when_no_wire_item() -> None:
    bbc = make("bbc", "bbc", headline="Prices rise")
    copy = make("copy", "cnbc", minutes=5, headline="Prices rise", excerpt="(Reuters) - x")
    tagged = tag_republished([bbc, copy], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged)[copy.id] == bbc.id
    assert places_found(tagged) == 1


def test_existing_links_are_recomputed() -> None:
    a = make("a", "bbc")
    b = make("b", "npr", minutes=5, republished_of=item_id("a"))
    tagged = tag_republished([a, b], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged)[b.id] is None


# ---- Dropped items -------------------------------------------------------------------------


def test_dropped_items_never_count_and_are_never_originals() -> None:
    dropped = make("op", "ft", headline="Same text", kept=False)
    kept = make("news", "bbc", minutes=5, headline="Same text")
    tagged = tag_republished([dropped, kept], similarity=by_text, threshold=THRESHOLD)
    assert tagged[0] is dropped
    assert links(tagged)[kept.id] is None
    assert places_found(tagged) == 1
    assert independent_count([dropped]) == 0
    assert places_found([dropped]) == 0


# ---- Lookup across stories -----------------------------------------------------------------


def test_original_outside_the_story_is_found_through_lookup() -> None:
    original = make("orig", "bbc")
    copy = make("copy", "npr", minutes=5, republished_of=original.id)
    other = make("other", "bbc", minutes=6)
    assert independent_count([copy, other], lookup={original.id: original}) == 1


def test_missing_original_fails_loudly() -> None:
    copy = make("copy", "npr", republished_of=item_id("nowhere"))
    with pytest.raises(ValueError, match="not given"):
        independent_count([copy])


def test_cycle_fails_loudly() -> None:
    a = make("a", "bbc", republished_of=item_id("b"))
    b = make("b", "npr", republished_of=item_id("a"))
    with pytest.raises(ValueError, match="cycle"):
        places_found([a, b])


def test_duplicate_ids_fail() -> None:
    a = make("a", "bbc")
    with pytest.raises(ValueError, match="more than once"):
        places_found([a, a])
    with pytest.raises(ValueError, match="more than once"):
        tag_republished([a, a], similarity=by_text, threshold=THRESHOLD)


def test_place_groups_are_deterministic_representatives() -> None:
    copy = make("copy", "npr", excerpt="(AP) \u2014 x")
    assert place_groups([copy]) == frozenset({"associated-press"})


# ---- Properties ----------------------------------------------------------------------------

OWNERS = ["bbc", "npr", "thomson-reuters", "associated-press", "afp", "reddit", "google"]
TEXTS = ["Text A", "Text B", "Text C"]
EXCERPTS = ["", "(Reuters) - x", "(AP) \u2014 x", "AFP said", "plain"]


@st.composite
def item_lists(draw: st.DrawFn) -> list[Item]:
    count = draw(st.integers(min_value=0, max_value=8))
    items: list[Item] = []
    for n in range(count):
        items.append(
            make(
                f"item-{n}",
                draw(st.sampled_from(OWNERS)),
                draw(st.sampled_from(["discovery", "evidence"])),
                minutes=draw(st.integers(min_value=0, max_value=3)),
                headline=draw(st.sampled_from(TEXTS)),
                excerpt=draw(st.sampled_from(EXCERPTS)),
                kept=draw(st.booleans()),
            )
        )
    return items


def _counts(items: Sequence[Item]) -> tuple[int, int, frozenset[str], frozenset[str]]:
    return (
        independent_count(items),
        places_found(items),
        place_groups(items),
        evidence_groups(items),
    )


@settings(max_examples=200)
@given(items=item_lists(), data=st.data())
def test_tagging_and_counts_do_not_depend_on_order(items: list[Item], data: st.DataObject) -> None:
    shuffled = data.draw(st.permutations(items))
    tagged = tag_republished(items, similarity=by_text, threshold=THRESHOLD)
    tagged_shuffled = tag_republished(shuffled, similarity=by_text, threshold=THRESHOLD)
    assert links(tagged) == links(tagged_shuffled)
    assert [i.id for i in tagged_shuffled] == [i.id for i in shuffled]
    assert _counts(tagged) == _counts(tagged_shuffled)
    assert _counts(items) == _counts(shuffled)


@settings(max_examples=200)
@given(items=item_lists())
def test_counts_never_exceed_distinct_owner_groups(items: list[Item]) -> None:
    tagged = tag_republished(items, similarity=by_text, threshold=THRESHOLD)
    kept = [i for i in tagged if i.kept]
    for candidate in (items, tagged):
        independent, places, _, _ = _counts(candidate)
        assert independent <= len({i.owner_group for i in kept if i.role == "evidence"})
        assert places <= len({i.owner_group for i in kept})
        assert independent <= places


@settings(max_examples=200)
@given(items=item_lists())
def test_tagging_only_ever_merges(items: list[Item]) -> None:
    """Tagging copies can only lower the counts, never raise them."""
    tagged = tag_republished(items, similarity=by_text, threshold=THRESHOLD)
    assert independent_count(tagged) <= independent_count(items)
    assert places_found(tagged) <= places_found(items)


@settings(max_examples=200)
@given(items=item_lists())
def test_links_point_at_kept_roots_of_other_items(items: list[Item]) -> None:
    tagged = tag_republished(items, similarity=by_text, threshold=THRESHOLD)
    by_id = {i.id: i for i in tagged}
    for item in tagged:
        if item.republished_of is not None:
            original = by_id[item.republished_of]
            assert item.kept
            assert original.kept
            assert original.republished_of is None
            assert original.id != item.id
        elif not item.kept:
            assert item in items


def test_permutations_of_a_mixed_story_agree() -> None:
    items = [
        make("r", "thomson-reuters", headline="Text A"),
        make("c1", "cnbc", minutes=1, headline="Text A"),
        make("c2", "bbc", minutes=2, excerpt="(Reuters) - x"),
        make("hn", "y-combinator", "discovery", minutes=3),
        make("w", "conde-nast", minutes=4),
    ]
    results = {
        tuple(sorted(links(tag_republished(p, similarity=by_text, threshold=THRESHOLD)).items()))
        for p in itertools.permutations(items)
    }
    assert len(results) == 1
    tagged = tag_republished(items, similarity=by_text, threshold=THRESHOLD)
    assert independent_count(tagged) == 2  # Reuters (with its copies) + Condé Nast
    assert places_found(tagged) == 3  # + Hacker News
