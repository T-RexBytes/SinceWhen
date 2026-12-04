"""Grouping rules (TRD §7.3, FR-CNT-09, T-M1-11): thresholds, clusters, doubt, properties.

Texts go through the deterministic fakes of `pipeline.local_models.fakes`, so these tests load
no model; the rules themselves only ever see vectors and entity keys.
"""

import itertools
import random
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from pipeline.config import GroupingConfig, load_config
from pipeline.local_models import cosine
from pipeline.local_models.fakes import FakeEmbedder, FakeEntityExtractor
from pipeline.rules.entities import EntityMatcher
from pipeline.rules.grouping import (
    DoubtfulGroup,
    Grouping,
    GroupItem,
    LinkKind,
    apply_confirmed,
    group_items,
    link,
)

PROPERTY = settings(max_examples=150, suppress_health_check=[HealthCheck.function_scoped_fixture])

T0 = datetime(2026, 12, 3, 6, 0, tzinfo=UTC)
CONFIG = load_config().grouping
KNOWN = {"OpenAI": "ORG", "GPT-5": "PRODUCT", "Mumbai": "GPT"}
MATCHER = EntityMatcher({"OpenAI": ["Open AI"]})
EMBEDDER = FakeEmbedder()
EXTRACTOR = FakeEntityExtractor(KNOWN)


def at(hours: float) -> datetime:
    return T0 + timedelta(hours=hours)


def item(item_id: str, text: str, hours: float = 0) -> GroupItem:
    """An item built from text with the fake models, as A3 will build them."""
    (vector,) = EMBEDDER.embed([text])
    (found,) = EXTRACTOR.extract([text])
    return GroupItem(item_id, vector, at(hours), MATCHER.key_entities(text, found))


def raw(item_id: str, vector: tuple[float, ...], hours: float = 0, *entities: str) -> GroupItem:
    return GroupItem(item_id, vector, at(hours), frozenset(entities))


def config(**changes: float) -> GroupingConfig:
    return CONFIG.model_copy(update=changes)


RELEASE = "OpenAI releases GPT-5 with a larger context window"
SAME_EVENT = [
    ("a", f"{RELEASE} today"),
    ("b", f"{RELEASE} Tuesday"),
    ("c", f"{RELEASE} officially"),
    ("d", f"{RELEASE} reports"),
    ("e", f"{RELEASE} globally"),
]
LAWSUIT = "OpenAI sued over GPT-5 training data by authors"
RAIN = "Heavy rain floods Mumbai railway lines"


# ---- the link rule --------------------------------------------------------------------------


def test_the_config_has_the_bands_of_trd_7_3() -> None:
    assert (CONFIG.same_story, CONFIG.uncertain_min) == (0.80, 0.65)
    assert (CONFIG.min_shared_entities, CONFIG.window_hours, CONFIG.max_span_hours) == (1, 48, 72)


def test_close_texts_sharing_an_entity_are_the_same_event() -> None:
    result = link(item("a", RELEASE), item("b", RELEASE.replace("releases", "launches")), CONFIG)
    assert result.kind is LinkKind.SAME
    assert result.similarity >= 0.80
    assert result.shared_entities == {"openai", "gpt 5"}


def test_texts_in_the_middle_band_are_uncertain() -> None:
    a = item("a", RELEASE)
    b = item("b", "OpenAI unveils GPT-5 featuring a larger context window today")
    result = link(a, b, CONFIG)
    assert 0.65 <= result.similarity < 0.80
    assert result.kind is LinkKind.UNCERTAIN


def test_texts_below_the_band_are_different_stories() -> None:
    result = link(item("a", RELEASE), item("b", LAWSUIT), CONFIG)
    assert result.similarity < 0.65
    assert result.kind is LinkKind.DIFFERENT


def test_a_release_and_a_lawsuit_about_one_product_are_two_stories() -> None:
    grouping = group_items([item("a", RELEASE), item("b", LAWSUIT, 1)], CONFIG)
    assert grouping.clusters == (("a",), ("b",))
    assert grouping.doubtful == ()


def test_high_similarity_without_a_shared_entity_is_not_decided_by_rules() -> None:
    a = raw("a", (1.0, 0.0), 0, "openai")
    b = raw("b", (1.0, 0.0), 0, "mumbai")
    assert link(a, b, CONFIG).kind is LinkKind.UNCERTAIN


def test_the_number_of_shared_entities_needed_comes_from_config() -> None:
    a = raw("a", (1.0, 0.0), 0, "x", "y")
    b = raw("b", (1.0, 0.0), 0, "x", "z")
    assert link(a, b, CONFIG).kind is LinkKind.SAME
    assert link(a, b, config(min_shared_entities=2)).kind is LinkKind.UNCERTAIN


def test_thresholds_are_inclusive_at_the_lower_edge_of_each_band() -> None:
    a = raw("a", (1.0, 0.0), 0, "x")
    b = raw("b", (0.6, 0.8), 0, "x")
    similarity = cosine(a.vector, b.vector)
    assert link(a, b, config(same_story=similarity, uncertain_min=0.1)).kind is LinkKind.SAME
    just_above = similarity + 1e-9
    assert link(a, b, config(same_story=just_above, uncertain_min=0.1)).kind is LinkKind.UNCERTAIN
    assert link(a, b, config(same_story=0.99, uncertain_min=similarity)).kind is LinkKind.UNCERTAIN
    assert link(a, b, config(same_story=0.99, uncertain_min=just_above)).kind is LinkKind.DIFFERENT


def test_items_further_apart_than_the_window_are_never_linked() -> None:
    a, same_time = raw("a", (1.0, 0.0), 0, "x"), raw("b", (1.0, 0.0), 48, "x")
    assert link(a, same_time, CONFIG).kind is LinkKind.SAME  # exactly 48 hours: still compared
    assert link(a, raw("c", (1.0, 0.0), 48.01, "x"), CONFIG).kind is LinkKind.DIFFERENT
    assert link(raw("c", (1.0, 0.0), 48.01, "x"), a, CONFIG).kind is LinkKind.DIFFERENT


@PROPERTY
@given(
    st.lists(st.integers(-5, 5), min_size=3, max_size=3).filter(any),
    st.lists(st.integers(-5, 5), min_size=3, max_size=3).filter(any),
    st.integers(0, 100),
    st.sets(st.sampled_from("abc")),
    st.sets(st.sampled_from("abc")),
)
def test_property_the_link_is_symmetric(
    u: list[int], v: list[int], hours: int, left: set[str], right: set[str]
) -> None:
    a = raw("a", tuple(map(float, u)), 0, *left)
    b = raw("b", tuple(map(float, v)), hours, *right)
    assert link(a, b, CONFIG) == link(b, a, CONFIG)


# ---- clusters -------------------------------------------------------------------------------


def test_one_event_from_five_outlets_is_one_story() -> None:
    """FR-CNT-09."""
    items = [item(i, text, n) for n, (i, text) in enumerate(SAME_EVENT)]
    grouping = group_items(items, CONFIG)
    assert grouping.clusters == (("a", "b", "c", "d", "e"),)
    assert grouping.doubtful == ()


def test_unrelated_events_stay_apart_and_clusters_are_ordered_by_their_oldest_item() -> None:
    items = [item("rain", RAIN, 5), item("b", f"{RELEASE} Tuesday", 2), item("a", RELEASE, 1)]
    assert group_items(items, CONFIG).clusters == (("a", "b"), ("rain",))


def test_items_are_ordered_by_time_then_id_inside_a_cluster() -> None:
    items = [item("z", RELEASE, 1), item("y", RELEASE, 1), item("x", RELEASE, 3)]
    assert group_items(items, CONFIG).clusters == (("y", "z", "x"),)


def test_the_same_story_a_week_later_is_a_new_story() -> None:
    grouping = group_items([item("a", RELEASE), item("b", RELEASE, 24 * 7)], CONFIG)
    assert grouping.clusters == (("a",), ("b",))


def test_links_chain_into_one_cluster_within_the_span() -> None:
    items = [raw(f"i{n}", (1.0, 0.0), n * 30, "x") for n in range(3)]  # 0, 30, 60 hours
    assert group_items(items, CONFIG).clusters == (("i0", "i1", "i2"),)


def test_a_cluster_spanning_more_than_72_hours_is_split_at_its_largest_gap() -> None:
    hours = [0, 10, 20, 70, 80, 90]  # 90 hours; the 20 -> 70 gap is 50 hours
    items = [raw(f"i{n}", (1.0, 0.0), h, "x") for n, h in enumerate(hours)]
    result = group_items(items, config(window_hours=50))
    assert result.clusters == (("i0", "i1", "i2"), ("i3", "i4", "i5"))


def test_a_split_keeps_going_until_every_part_is_short_enough() -> None:
    hours = [0, 20, 40, 100, 120, 140, 200, 220]  # gaps of 20 hours and three of 60
    items = [raw(f"i{n}", (1.0, 0.0), h, "x") for n, h in enumerate(hours)]
    result = group_items(items, config(window_hours=60))
    assert result.clusters == (("i0", "i1", "i2"), ("i3", "i4", "i5"), ("i6", "i7"))


def test_equal_gaps_split_at_the_earliest_one_and_keep_splitting() -> None:
    items = [raw(f"i{n}", (1.0, 0.0), n * 30, "x") for n in range(6)]  # 0, 30 ... 150 hours
    assert group_items(items, CONFIG).clusters == (("i0",), ("i1",), ("i2",), ("i3", "i4", "i5"))


def test_an_empty_input_has_no_clusters() -> None:
    assert group_items([], CONFIG) == Grouping((), ())


def test_two_items_with_the_same_id_are_refused() -> None:
    with pytest.raises(ValueError, match="more than once"):
        group_items([item("a", RELEASE), item("a", RAIN)], CONFIG)


def test_a_time_without_an_offset_is_refused() -> None:
    naive = GroupItem("a", (1.0,), datetime(2026, 12, 3, 6, 0), frozenset())  # noqa: DTZ001
    with pytest.raises(ValueError, match="no time zone offset"):
        group_items([naive], CONFIG)


# ---- doubt ----------------------------------------------------------------------------------


def doubtful_items() -> list[GroupItem]:
    """Two stories the rules cannot tell apart (similarity in the uncertain band), one apart."""
    return [
        item("a", RELEASE, 0),
        item("b", "OpenAI unveils GPT-5 featuring a larger context window today", 1),
        item("rain", RAIN, 2),
    ]


def test_uncertain_pairs_stay_separate_and_are_reported_as_a_doubtful_group() -> None:
    grouping = group_items(doubtful_items(), CONFIG)
    assert grouping.clusters == (("a",), ("b",), ("rain",))
    assert grouping.doubtful == (DoubtfulGroup((("a",), ("b",))),)
    assert grouping.doubtful[0].item_ids == ("a", "b")


def test_a_doubtful_group_joins_whole_clusters() -> None:
    items = [
        item("a1", RELEASE, 0),
        item("a2", RELEASE.replace("releases", "launches"), 1),
        item("b", "OpenAI unveils GPT-5 featuring a larger context window today", 2),
    ]
    grouping = group_items(items, CONFIG)
    assert grouping.clusters == (("a1", "a2"), ("b",))
    assert grouping.doubtful == (DoubtfulGroup((("a1", "a2"), ("b",))),)


def test_uncertain_links_inside_one_cluster_are_not_doubt() -> None:
    a, b, c = raw("a", (1.0, 0.0), 0, "x"), raw("b", (1.0, 0.0), 1, "x"), raw("c", (0.7, 0.7), 2)
    grouping = group_items([a, b, c], config(uncertain_min=0.6))
    assert grouping.clusters == (("a", "b"), ("c",))
    assert grouping.doubtful == (DoubtfulGroup((("a", "b"), ("c",))),)
    # a-b are SAME; both a-c and b-c are uncertain, but they make one doubtful group, not two.
    assert len(grouping.doubtful) == 1


def test_without_the_ai_nothing_is_merged() -> None:
    """The grouping is final as it stands: doubt never merges anything by itself."""
    grouping = group_items(doubtful_items(), CONFIG)
    assert all(len(cluster) == 1 for cluster in grouping.clusters)


def test_confirming_a_doubtful_pair_merges_its_clusters() -> None:
    items = doubtful_items()
    grouping = group_items(items, CONFIG)
    merged = apply_confirmed(grouping, items, [["a", "b"]], CONFIG)
    assert merged.clusters == (("a", "b"), ("rain",))
    assert merged.doubtful == ()


def test_any_item_of_a_cluster_stands_for_the_whole_cluster() -> None:
    items = [
        item("a1", RELEASE, 0),
        item("a2", RELEASE.replace("releases", "launches"), 1),
        item("b", "OpenAI unveils GPT-5 featuring a larger context window today", 2),
    ]
    grouping = group_items(items, CONFIG)
    merged = apply_confirmed(grouping, items, [["a2", "b"]], CONFIG)
    assert merged.clusters == (("a1", "a2", "b"),)


def test_declining_every_doubt_settles_it_separately() -> None:
    items = doubtful_items()
    settled = apply_confirmed(group_items(items, CONFIG), items, [], CONFIG)
    assert settled.clusters == (("a",), ("b",), ("rain",))
    assert settled.doubtful == ()


def test_a_group_of_one_cluster_changes_nothing() -> None:
    items = doubtful_items()
    settled = apply_confirmed(group_items(items, CONFIG), items, [["a"], []], CONFIG)
    assert settled.clusters == (("a",), ("b",), ("rain",))


def test_confirming_things_that_were_not_in_doubt_is_refused() -> None:
    items = doubtful_items()
    grouping = group_items(items, CONFIG)
    with pytest.raises(ValueError, match="not within one doubtful group"):
        apply_confirmed(grouping, items, [["a", "rain"]], CONFIG)
    with pytest.raises(ValueError, match="unknown items"):
        apply_confirmed(grouping, items, [["a", "nope"]], CONFIG)


def test_a_merge_that_spans_too_long_is_split_again() -> None:
    items = [raw("a", (1.0, 0.0), 0, "x"), raw("b", (0.7, 0.7), 40, "y"), raw("c", (1.0, 0.0), 80)]
    narrow = config(uncertain_min=0.6, max_span_hours=72)
    grouping = group_items(items, narrow)
    merged = apply_confirmed(grouping, items, [["a", "b", "c"]], narrow)
    assert merged.clusters == (("a",), ("b", "c"))  # 80 hours > 72: split at the first 40-hour gap


# ---- the pipeline of A3 on fakes ------------------------------------------------------------


def test_texts_to_stories_end_to_end_on_the_fakes() -> None:
    texts = [
        *SAME_EVENT,
        ("lawsuit", LAWSUIT),
        ("rain1", RAIN),
        ("rain2", f"{RAIN} today"),
    ]
    items = [item(i, text, n) for n, (i, text) in enumerate(texts)]
    grouping = group_items(items, CONFIG)
    assert grouping.clusters == (
        ("a", "b", "c", "d", "e"),
        ("lawsuit",),
        ("rain1", "rain2"),
    )
    assert grouping.doubtful == ()
    assert group_items(items, CONFIG) == grouping  # deterministic


# ---- properties -----------------------------------------------------------------------------


@st.composite
def item_sets(draw: st.DrawFn) -> list[GroupItem]:
    count = draw(st.integers(min_value=0, max_value=9))
    items = []
    for n in range(count):
        vector = tuple(float(x) for x in draw(st.lists(st.integers(-2, 2), min_size=3, max_size=3)))
        items.append(
            GroupItem(
                f"i{n}",
                vector if any(vector) else (1.0, 0.0, 0.0),
                at(draw(st.integers(0, 200))),
                frozenset(draw(st.sets(st.sampled_from("abc")))),
            )
        )
    return items


@st.composite
def configs(draw: st.DrawFn) -> GroupingConfig:
    same = draw(st.floats(0.5, 0.99))
    return config(
        same_story=same,
        uncertain_min=draw(st.floats(0.0, same - 0.01)),
        window_hours=draw(st.integers(1, 120)),
        max_span_hours=draw(st.integers(1, 200)),
        min_shared_entities=draw(st.integers(1, 3)),
    )


def components(
    items: Iterable[GroupItem], kinds: set[LinkKind], cfg: GroupingConfig
) -> set[frozenset[str]]:
    """Reference implementation: connected components by a plain search."""
    ordered = list(items)
    edges: dict[str, set[str]] = {i.id: set() for i in ordered}
    for a, b in itertools.combinations(ordered, 2):
        if link(a, b, cfg).kind in kinds:
            edges[a.id].add(b.id)
            edges[b.id].add(a.id)
    seen: set[str] = set()
    found: set[frozenset[str]] = set()
    for start in edges:
        if start in seen:
            continue
        stack, part = [start], set()
        while stack:
            current = stack.pop()
            if current not in part:
                part.add(current)
                stack.extend(edges[current] - part)
        seen |= part
        found.add(frozenset(part))
    return found


@PROPERTY
@given(item_sets(), configs())
def test_property_every_item_is_in_exactly_one_cluster(
    items: list[GroupItem], cfg: GroupingConfig
) -> None:
    grouping = group_items(items, cfg)
    placed = [i for cluster in grouping.clusters for i in cluster]
    assert sorted(placed) == sorted(item.id for item in items)
    assert all(cluster for cluster in grouping.clusters)


@PROPERTY
@given(item_sets(), configs(), st.randoms(use_true_random=False))
def test_property_the_order_of_the_input_does_not_matter(
    items: list[GroupItem], cfg: GroupingConfig, rng: random.Random
) -> None:
    shuffled = list(items)
    rng.shuffle(shuffled)
    assert group_items(shuffled, cfg) == group_items(items, cfg)


@PROPERTY
@given(item_sets(), configs())
def test_property_no_cluster_spans_more_than_the_maximum(
    items: list[GroupItem], cfg: GroupingConfig
) -> None:
    by_id = {item.id: item for item in items}
    for cluster in group_items(items, cfg).clusters:
        times = [by_id[i].published_at for i in cluster]
        assert times == sorted(times)
        assert max(times) - min(times) <= timedelta(hours=cfg.max_span_hours)


@PROPERTY
@given(item_sets(), configs())
def test_property_without_the_span_guard_clusters_are_the_components_of_same_links(
    items: list[GroupItem], cfg: GroupingConfig
) -> None:
    unbounded = cfg.model_copy(update={"max_span_hours": 10**6})
    grouping = group_items(items, unbounded)
    assert {frozenset(c) for c in grouping.clusters} == components(
        items, {LinkKind.SAME}, unbounded
    )


@PROPERTY
@given(item_sets(), configs())
def test_property_confirming_every_doubt_joins_same_and_uncertain_links(
    items: list[GroupItem], cfg: GroupingConfig
) -> None:
    unbounded = cfg.model_copy(update={"max_span_hours": 10**6})
    grouping = group_items(items, unbounded)
    everything = [list(group.item_ids) for group in grouping.doubtful]
    merged = apply_confirmed(grouping, items, everything, unbounded)
    expected = components(items, {LinkKind.SAME, LinkKind.UNCERTAIN}, unbounded)
    assert {frozenset(c) for c in merged.clusters} == expected
    assert merged.doubtful == ()


@PROPERTY
@given(item_sets(), configs())
def test_property_declining_all_doubt_leaves_the_clusters_alone(
    items: list[GroupItem], cfg: GroupingConfig
) -> None:
    grouping = group_items(items, cfg)
    settled = apply_confirmed(grouping, items, [], cfg)
    assert settled.clusters == grouping.clusters


@PROPERTY
@given(item_sets(), configs())
def test_property_doubtful_groups_are_disjoint_runs_of_two_or_more_clusters(
    items: list[GroupItem], cfg: GroupingConfig
) -> None:
    grouping = group_items(items, cfg)
    seen: set[str] = set()
    for group in grouping.doubtful:
        assert len(group.clusters) >= 2
        assert all(cluster in grouping.clusters for cluster in group.clusters)
        assert seen.isdisjoint(group.item_ids)
        seen.update(group.item_ids)
