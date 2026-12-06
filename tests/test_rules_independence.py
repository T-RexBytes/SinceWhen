"""Independence: owner groups, republished copies, counts (TRD §7.2, FR-SRC-05, T-M1-08).

Bar-critical. Every case checks that a place is never counted more than once: same-owner
outlets merge, republished and wire copies count once for the original, and discovery items
never count as evidence.
"""

import hashlib
import itertools
import random
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from hypothesis import given, settings
from hypothesis import strategies as st

from pipeline.config import CONFIG_DIR, GroupingConfig, WireCreditConfig, load_file
from pipeline.rules import independence
from pipeline.rules.independence import Similarity, compile_wire_credits
from pipeline.schemas import Item

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
GROUPING = load_file(CONFIG_DIR / "grouping.yaml", GroupingConfig)
THRESHOLD = GROUPING.republished_similarity
CREDITS = compile_wire_credits(GROUPING.wire_credits)


# The rules take the wire credits from config; these wrappers pass the committed ones.
def wire_credit_group(item: Item) -> str | None:
    return independence.wire_credit_group(item, CREDITS)


def tag_republished(
    items: Sequence[Item], *, similarity: Similarity, threshold: float
) -> list[Item]:
    return independence.tag_republished(
        items, similarity=similarity, threshold=threshold, wire_credits=CREDITS
    )


# Owner groups of the evidence sources in the registry in use (the seed list here).
_SEED = yaml.safe_load((CONFIG_DIR / "seed_sources.yaml").read_text(encoding="utf-8"))
SEED_EVIDENCE_OWNERS = frozenset(
    s["owner_group"] for s in _SEED["sources"] if s["role"] == "evidence"
)


def independent_count(items: Sequence[Item], lookup: Mapping[str, Item] | None = None) -> int:
    return independence.independent_count(
        items, wire_credits=CREDITS, evidence_owners=SEED_EVIDENCE_OWNERS, lookup=lookup
    )


def places_found(items: Sequence[Item], lookup: Mapping[str, Item] | None = None) -> int:
    return independence.places_found(items, wire_credits=CREDITS, lookup=lookup)


def place_groups(items: Sequence[Item]) -> frozenset[str]:
    return independence.place_groups(items, wire_credits=CREDITS)


def evidence_groups(items: Sequence[Item]) -> frozenset[str]:
    return independence.evidence_groups(
        items, wire_credits=CREDITS, evidence_owners=SEED_EVIDENCE_OWNERS
    )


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
            "labels": [],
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


def test_evidence_copy_of_a_discovery_post_is_never_evidence() -> None:
    blog = make("blog", "google", "discovery", headline="Introducing Atlas 2")
    copy = make("tc", "techcrunch", minutes=5, headline="Introducing Atlas 2")
    tagged = tag_republished([blog, copy], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged)[copy.id] == blog.id
    assert place_groups(tagged) == frozenset({"google"})
    assert independent_count(tagged) == 0


def test_own_report_plus_copy_of_a_discovery_post() -> None:
    """X's own report + X's copy of a Google post: independent_count = 1 (X only)."""
    blog = make("blog", "google", "discovery", headline="Introducing Atlas 2")
    own = make("own", "techcrunch", minutes=3, headline="TechCrunch tests Atlas 2")
    copy = make("copy", "techcrunch", minutes=5, headline="Introducing Atlas 2")
    tagged = tag_republished([blog, own, copy], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged)[copy.id] == blog.id
    assert evidence_groups(tagged) == frozenset({"techcrunch"})
    assert independent_count(tagged) == 1
    assert place_groups(tagged) == frozenset({"google", "techcrunch"})


def test_copy_of_a_discovery_post_found_through_lookup_is_not_evidence() -> None:
    blog = make("blog", "google", "discovery")
    copy = make("copy", "techcrunch", minutes=5, republished_of=blog.id)
    assert independent_count([copy], lookup={blog.id: blog}) == 0
    assert places_found([copy], lookup={blog.id: blog}) == 1


def test_two_outlets_copying_one_blog_post_are_one_place() -> None:
    blog = make("blog", "google", "discovery", headline="Introducing Atlas 2")
    tc = make("tc", "techcrunch", minutes=5, headline="Introducing Atlas 2")
    vb = make("vb", "venturebeat", minutes=6, headline="Introducing Atlas 2")
    tagged = tag_republished([vb, tc, blog], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged) == {blog.id: None, tc.id: blog.id, vb.id: blog.id}
    assert places_found(tagged) == 1
    assert independent_count(tagged) == 0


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
        ("Congress voted on Tuesday. \u2014 AP", "associated-press"),
        ("WASHINGTON (AP) \u2014 Congress voted.", "associated-press"),
        ("Congress voted on Tuesday. \u2013 AP", "associated-press"),
        ("Congress voted on Tuesday. - AP", "associated-press"),
        ("Snap-AP pairs", None),
        ("Results - APAC region", None),
        ("Talks resumed, AFP reported.", "afp"),
        ("Plain report with no credit.", None),
        ("Reuters reported that prices rose.", None),
        ("(reuters) lower case", None),
        ("The APAC market grew. \u2014 APAC", None),
        ("CHAFP and AFPs", None),
        ("Afp in lower case", None),
    ],
)
def test_wire_credit_detection(text: str, group: str | None) -> None:
    assert wire_credit_group(make("x", "bbc", excerpt=text)) == group


def test_wire_credit_in_headline() -> None:
    item = make("x", "bbc", headline="Quake hits coast \u2014 AP")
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
    assert {credit.owner_group for credit in GROUPING.wire_credits} <= wire_groups


def test_wire_credits_are_the_trd_list() -> None:
    texts = [credit.text for credit in GROUPING.wire_credits]
    assert texts == ["(Reuters)", "(AP)", "\u2014 AP", "\u2013 AP", "- AP", "AFP"]


def test_compiled_credits_match_literally() -> None:
    credits = compile_wire_credits([WireCreditConfig(text="a.b", owner_group="x")])
    assert credits[0].pattern.search("see a.b now")
    assert not credits[0].pattern.search("see axb now")
    assert not credits[0].pattern.search("see a.bc now")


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


def test_copy_counts_for_the_original_and_own_report_for_the_publisher() -> None:
    """TRD §7.2: Reuters report + X's own report + X's Reuters copy = {Reuters, X} = 2."""
    reuters = make("r", "thomson-reuters", headline="Prices rise")
    own = make("own", "cnbc", minutes=1, headline="CNBC's own report")
    copy = make("copy", "cnbc", minutes=2, headline="Prices rise", excerpt="(Reuters) - x")
    tagged = tag_republished([reuters, own, copy], similarity=by_text, threshold=THRESHOLD)
    assert links(tagged)[copy.id] == reuters.id
    assert evidence_groups(tagged) == frozenset({"thomson-reuters", "cnbc"})
    assert independent_count(tagged) == 2
    assert places_found(tagged) == 2


def test_a_copy_alone_counts_only_for_its_original() -> None:
    reuters = make("r", "thomson-reuters", headline="Prices rise")
    copy = make("copy", "cnbc", minutes=2, headline="Prices rise")
    tagged = tag_republished([reuters, copy], similarity=by_text, threshold=THRESHOLD)
    assert evidence_groups(tagged) == frozenset({"thomson-reuters"})


def test_each_owner_group_counts_once() -> None:
    items = [
        make("own", "cnbc"),
        make("own2", "cnbc", minutes=1),
        make("copy", "bbc", minutes=2, excerpt="(Reuters) - x"),
        make("copy2", "npr", minutes=3, excerpt="(Reuters) - y"),
        make("r", "thomson-reuters", minutes=4),
    ]
    assert independent_count(items) == 2  # cnbc + thomson-reuters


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


def test_dropped_original_fails_loudly() -> None:
    original = make("orig", "bbc", kept=False)
    copy = make("copy", "npr", minutes=5, republished_of=original.id)
    with pytest.raises(ValueError, match="dropped"):
        places_found([original, copy])
    with pytest.raises(ValueError, match="dropped"):
        independent_count([copy], lookup={original.id: original})


def test_a_wire_no_longer_evidence_contributes_nothing() -> None:
    """A wire demoted to discovery after the config loaded: its credits add no evidence."""
    copy = make("copy", "cnbc", excerpt="(Reuters) - Prices rose.")
    own = make("own", "bbc", minutes=1)
    demoted = SEED_EVIDENCE_OWNERS - {"thomson-reuters"}
    groups = independence.evidence_groups(
        [copy, own], wire_credits=CREDITS, evidence_owners=demoted
    )
    assert groups == frozenset({"bbc"})
    assert (
        independence.independent_count([copy], wire_credits=CREDITS, evidence_owners=demoted) == 0
    )
    # Still a place (the copy counts for the wire, never for its publisher).
    assert place_groups([copy]) == frozenset({"thomson-reuters"})
    # With the wire still evidence, the same copy counts for it.
    assert evidence_groups([copy, own]) == frozenset({"bbc", "thomson-reuters"})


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


def test_unlinked_wire_copy_counts_for_the_wire() -> None:
    copy = make("copy", "npr", excerpt="x \u2014 AP")
    assert place_groups([copy]) == frozenset({"associated-press"})


# ---- Properties ----------------------------------------------------------------------------

OWNERS = ["bbc", "npr", "thomson-reuters", "associated-press", "afp", "reddit", "google"]
# As in the registry, an owner group's sources share one role.
DISCOVERY_OWNERS = frozenset({"reddit", "google"})
TEXTS = ["Text A", "Text B", "Text C"]
EXCERPTS = ["", "(Reuters) - x", "x \u2014 AP", "AFP said", "plain"]


@st.composite
def item_lists(draw: st.DrawFn) -> list[Item]:
    count = draw(st.integers(min_value=0, max_value=8))
    items: list[Item] = []
    for n in range(count):
        items.append(
            make(
                f"item-{n}",
                owner := draw(st.sampled_from(OWNERS)),
                "discovery" if owner in DISCOVERY_OWNERS else "evidence",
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


def _evidence_bases(items: Sequence[Item]) -> list[Item]:
    """Kept evidence items that are not copies of a discovery item."""
    by_id = {i.id: i for i in items}
    return [
        i
        for i in items
        if i.kept
        and i.role == "evidence"
        and (i.republished_of is None or by_id[i.republished_of].role == "evidence")
    ]


@settings(max_examples=300)
@given(items=item_lists())
def test_no_discovery_owner_group_is_ever_evidence(items: list[Item]) -> None:
    tagged = tag_republished(items, similarity=by_text, threshold=THRESHOLD)
    for candidate in (items, tagged):
        assert not evidence_groups(candidate) & DISCOVERY_OWNERS


@settings(max_examples=300)
@given(items=item_lists())
def test_counts_never_exceed_distinct_owner_groups(items: list[Item]) -> None:
    """independent_count <= distinct evidence owner groups (plus, only for wire copies with
    no linked original, the wire named in the credit line: TRD §7.2 counts the copy for it)."""
    tagged = tag_republished(items, similarity=by_text, threshold=THRESHOLD)
    for candidate in (items, tagged):
        bases = _evidence_bases(candidate)
        credited = {g for i in bases if (g := wire_credit_group(i)) is not None}
        kept = [i for i in candidate if i.kept]
        independent, places, groups, ev_groups = _counts(candidate)
        assert ev_groups <= {i.owner_group for i in bases} | credited
        all_credited = {g for i in kept if (g := wire_credit_group(i)) is not None}
        assert groups <= {i.owner_group for i in kept} | all_credited
        assert ev_groups <= groups
        assert independent <= places


@settings(max_examples=300)
@given(items=item_lists())
def test_without_credit_lines_counts_never_exceed_owner_groups(items: list[Item]) -> None:
    plain = [i.model_copy(update={"excerpt": ""}) for i in items]
    tagged = tag_republished(plain, similarity=by_text, threshold=THRESHOLD)
    kept = [i for i in tagged if i.kept]
    evidence = {i.owner_group for i in _evidence_bases(tagged)}
    assert independent_count(tagged) <= len(evidence)
    assert evidence_groups(tagged) <= evidence
    assert places_found(tagged) <= len({i.owner_group for i in kept})


@settings(max_examples=200)
@given(items=item_lists())
def test_tagging_never_adds_a_place(items: list[Item]) -> None:
    """A copy moves to its original's owner group, which is already a place."""
    tagged = tag_republished(items, similarity=by_text, threshold=THRESHOLD)
    assert place_groups(tagged) <= place_groups(items)


@settings(max_examples=500)
@given(items=item_lists())
def test_tagging_never_adds_an_evidence_group(items: list[Item]) -> None:
    tagged = tag_republished(items, similarity=by_text, threshold=THRESHOLD)
    assert evidence_groups(tagged) <= evidence_groups(items)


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


# ---- Merge-only counting: identical headlines and wire credits (TRD §7.2, FR-SRC-05) ----------


def plain_groups(items: Sequence[Item], *, evidence_only: bool) -> set[str]:
    """The distinct counted owner groups, as counted before the merge (the upper bound)."""
    known = {i.id: i for i in items}
    groups: set[str] = set()
    for i in items:
        if i.kept:
            group, evidence, credited = independence.counted_group(i, known, CREDITS)
            if not evidence_only or (evidence and (not credited or group in SEED_EVIDENCE_OWNERS)):
                groups.add(group)
    return groups


def test_identical_headlines_from_different_owners_count_once_whatever_the_excerpts() -> None:
    """Each outlet wrote its own excerpt, so the text similarity stays low; the headline decides."""
    first = make("a", "outlet-a", headline="Harbour closes as storm nears", excerpt="Alpha text.")
    second = make(
        "b", "outlet-b", minutes=5, headline="Harbour closes as storm nears", excerpt="Beta words."
    )
    tagged = tag_republished([first, second], similarity=lambda x, y: 0.0, threshold=THRESHOLD)
    assert links(tagged) == {first.id: None, second.id: None}  # A2's links are unchanged
    assert places_found(tagged) == 1
    assert independent_count(tagged) == 1


@pytest.mark.parametrize(
    "variant",
    [
        "HARBOUR CLOSES AS STORM NEARS",
        "  Harbour   closes\tas storm  nears  ",
        "Harbour closes as storm nears.",
        "\u2018Harbour\u2019 closes as \u201cstorm\u201d nears!",
        "Harbour closes as 'storm' nears",
        "Harbour closes, as storm nears",
        "Harbour closes \u2013 as storm nears",
    ],
)
def test_headline_comparison_ignores_case_space_quote_style_and_punctuation(variant: str) -> None:
    first = make("a", "outlet-a", headline="Harbour closes as 'storm' nears")
    second = make("b", "outlet-b", minutes=5, headline=variant)
    assert places_found([first, second]) == 1
    assert independent_count([first, second]) == 1


def test_different_headlines_still_count_separately() -> None:
    first = make("a", "outlet-a", headline="Harbour closes as storm nears")
    second = make("b", "outlet-b", minutes=5, headline="Harbour reopens as storm passes")
    assert places_found([first, second]) == 2
    assert independent_count([first, second]) == 2


def test_headlines_with_the_same_words_in_another_order_count_once() -> None:
    first = make("a", "outlet-a", headline="Search resumes for missing ship, families say")
    second = make(
        "b", "outlet-b", minutes=5, headline="Search for missing ship resumes, families say"
    )
    third = make("c", "outlet-c", minutes=9, headline="Search for missing ship resumes, owners say")
    assert independent_count([first, second]) == 1
    assert independent_count([first, second, third]) == 2


def test_identical_headlines_of_one_owner_change_nothing() -> None:
    first = make("a", "outlet-a", headline="Harbour closes")
    second = make("b", "outlet-a", minutes=5, headline="Harbour closes")
    assert places_found([first, second]) == 1


def test_a_dropped_item_never_merges_anything() -> None:
    dropped = make("a", "outlet-a", headline="Harbour closes", kept=False)
    kept = make("b", "outlet-b", minutes=5, headline="Harbour closes")
    other = make("c", "outlet-c", minutes=6, headline="Port reopens")
    assert places_found([dropped, kept, other]) == 2


def test_identical_headlines_merge_through_a_chain() -> None:
    a = make("a", "outlet-a", headline="Harbour closes")
    b = make("b", "outlet-b", minutes=1, headline="Harbour closes")
    c = make("c", "outlet-b", minutes=2, headline="Port reopens")
    d = make("d", "outlet-c", minutes=3, headline="Port reopens")
    assert places_found([a, b, c, d]) == 1


def test_an_identical_discovery_headline_merges_with_the_evidence_place() -> None:
    post = make("post", "company-blog", "discovery", headline="Atlas 2 is here")
    news = make("news", "outlet-a", minutes=5, headline="Atlas 2 is here!")
    assert places_found([post, news]) == 1
    assert independent_count([post, news]) == 1


def test_credited_copy_joined_through_an_unrelated_link_is_merged_with_the_wire() -> None:
    """A wire's first item is an unrelated reprint of another agency's story (AP). A credited
    copy (Reuters) linked to it counts for AP; the explicit credit merges AP with Reuters."""
    agency = make("agency", "associated-press", headline="Dam bursts in the north")
    reprint = make(
        "reprint",
        "thomson-reuters",
        minutes=1,
        headline="Dam bursts in the north",
        excerpt="(AP) - A dam burst.",
    )
    original = make("original", "thomson-reuters", minutes=2, headline="Harbour shut as storm")
    copy = make(
        "copy",
        "cnbc",
        minutes=3,
        headline="Harbour closes as storm nears",
        excerpt="(Reuters) - The harbour closed.",
    )
    tagged = tag_republished(
        [agency, reprint, original, copy], similarity=lambda x, y: 0.0, threshold=THRESHOLD
    )
    by_id = {i.id: i for i in tagged}
    assert by_id[copy.id].republished_of == agency.id  # the link on main, unchanged
    story = [by_id[original.id], by_id[copy.id]]
    assert places_found(story, by_id) == 1
    assert independent_count(story, by_id) == 1


def test_a_wire_credit_merges_only_the_credited_wire() -> None:
    copy = make("copy", "cnbc", excerpt="(Reuters) - Prices rose.")
    other = make("other", "bbc", minutes=3, headline="Something else")
    assert places_found([copy, other]) == 2


_GROUPS = ["g1", "g2", "g3", "thomson-reuters", "associated-press", "d1"]
_HEADLINES = ["Harbour closes", "harbour closes!", "Port reopens", "Dam bursts"]
_EXCERPTS = ["", "", "(Reuters) - x", "(AP) - x", "AFP report"]


@st.composite
def stories(draw: st.DrawFn) -> list[Item]:
    count = draw(st.integers(min_value=1, max_value=7))
    items: list[Item] = []
    for n in range(count):
        owner = draw(st.sampled_from(_GROUPS))
        original = draw(st.one_of(st.none(), st.integers(min_value=0, max_value=max(n - 1, 0))))
        items.append(
            make(
                f"p{n}",
                owner,
                "discovery" if owner == "d1" else "evidence",
                minutes=n,
                headline=draw(st.sampled_from(_HEADLINES)),
                excerpt=draw(st.sampled_from(_EXCERPTS)),
                republished_of=item_id(f"p{original}") if original is not None and n > 0 else None,
                kept=draw(st.booleans()) if n else True,
            )
        )
    # A copy of a dropped item is an error (dropped items are never originals): relink those.
    kept = {i.id for i in items if i.kept}
    return [
        i.model_copy(update={"republished_of": None})
        if i.republished_of is not None and (i.republished_of not in kept or not i.kept)
        else i
        for i in items
    ]


@settings(max_examples=400, deadline=None)
@given(stories())
def test_merging_never_counts_more_and_never_reaches_zero(items: list[Item]) -> None:
    """The merged counts are <= the plain distinct-group counts, and >= 1 when those are."""
    lookup = {i.id: i for i in items}
    plain_places = len(plain_groups(items, evidence_only=False))
    plain_evidence = len(plain_groups(items, evidence_only=True))
    merged_places = places_found(items, lookup)
    merged_evidence = independent_count(items, lookup)
    assert merged_places <= plain_places
    assert merged_evidence <= plain_evidence
    assert (merged_places >= 1) == (plain_places >= 1)
    assert (merged_evidence >= 1) == (plain_evidence >= 1)
    assert merged_evidence <= merged_places


@settings(max_examples=200, deadline=None)
@given(stories(), st.randoms(use_true_random=False))
def test_merged_counts_do_not_depend_on_item_order(items: list[Item], rnd: random.Random) -> None:
    lookup = {i.id: i for i in items}
    shuffled = list(items)
    rnd.shuffle(shuffled)
    assert places_found(shuffled, lookup) == places_found(items, lookup)
    assert independent_count(shuffled, lookup) == independent_count(items, lookup)
