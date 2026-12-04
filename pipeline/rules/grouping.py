"""Similarity thresholds for grouping items into stories (TRD §7.3).

One event = one story (FR-CNT-09). A3 Grouper embeds every kept item and extracts its key
entities (`entities.EntityMatcher.key_entities`); this module decides, from those vectors and
entity keys alone, which items are the same event. It reads no model, file, clock or network.

Link rule for two items (thresholds from `config/grouping.yaml`):

- published more than `window_hours` apart -> `DIFFERENT` (never compared);
- similarity `>= same_story` and at least `min_shared_entities` shared key entities -> `SAME`;
- similarity `>= same_story` but too few shared entities -> `UNCERTAIN`: the texts are close but
  share no name, which rules cannot judge (TRD §7.3 is silent here; the safe reading is to ask
  the AI and, without it, keep the items apart);
- similarity from `uncertain_min` up to `same_story` -> `UNCERTAIN`;
- below `uncertain_min` -> `DIFFERENT`.

`group_items` joins `SAME` links into clusters (connected components), then splits any cluster
whose publish times span more than `max_span_hours` at its largest gap, again and again until
none does. The `UNCERTAIN` links between different clusters form *doubtful groups*: the question
for the `group_confirm` AI job. `apply_confirmed` merges the clusters the AI confirms. If the AI
is unavailable nothing is merged: never merge on doubt. The result depends only on the set of
items, not on their order.
"""

import itertools
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from pipeline.config import GroupingConfig
from pipeline.local_models.embed import Vector, cosine

__all__ = [
    "DoubtfulGroup",
    "GroupItem",
    "Grouping",
    "Link",
    "LinkKind",
    "apply_confirmed",
    "group_items",
    "link",
]


@dataclass(frozen=True, slots=True)
class GroupItem:
    """What grouping needs to know about one item."""

    id: str
    vector: Vector
    published_at: datetime
    entities: frozenset[str]


class LinkKind(StrEnum):
    SAME = "same"
    UNCERTAIN = "uncertain"
    DIFFERENT = "different"


@dataclass(frozen=True, slots=True)
class Link:
    kind: LinkKind
    similarity: float
    shared_entities: frozenset[str]


@dataclass(frozen=True, slots=True)
class DoubtfulGroup:
    """Clusters that uncertain links would join if the AI confirms them."""

    clusters: tuple[tuple[str, ...], ...]

    @property
    def item_ids(self) -> tuple[str, ...]:
        return tuple(item_id for cluster in self.clusters for item_id in cluster)


@dataclass(frozen=True, slots=True)
class Grouping:
    """`clusters` hold item IDs, oldest first; clusters are ordered by their oldest item."""

    clusters: tuple[tuple[str, ...], ...]
    doubtful: tuple[DoubtfulGroup, ...]


def link(a: GroupItem, b: GroupItem, config: GroupingConfig) -> Link:
    """How two items relate under TRD §7.3."""
    similarity = cosine(a.vector, b.vector)
    shared = a.entities & b.entities
    if abs(a.published_at - b.published_at) > timedelta(hours=config.window_hours):
        return Link(LinkKind.DIFFERENT, similarity, shared)
    if similarity >= config.same_story:
        enough = len(shared) >= config.min_shared_entities
        return Link(LinkKind.SAME if enough else LinkKind.UNCERTAIN, similarity, shared)
    if similarity >= config.uncertain_min:
        return Link(LinkKind.UNCERTAIN, similarity, shared)
    return Link(LinkKind.DIFFERENT, similarity, shared)


# ---- clustering -----------------------------------------------------------------------------


def _order(item: GroupItem) -> tuple[datetime, str]:
    return item.published_at, item.id


def _check(items: Iterable[GroupItem]) -> list[GroupItem]:
    ordered = sorted(items, key=_order)
    seen: set[str] = set()
    for item in ordered:
        if item.id in seen:
            raise ValueError(f"item {item.id!r} appears more than once")
        if item.published_at.tzinfo is None:
            raise ValueError(f"item {item.id!r}: published_at has no time zone offset")
        seen.add(item.id)
    return ordered


class _Components[K: (str, int)]:
    """Union-find: the smallest key of a component is its root."""

    def __init__(self, keys: Iterable[K]) -> None:
        self._parent: dict[K, K] = {key: key for key in keys}

    def find(self, key: K) -> K:
        while self._parent[key] != key:
            self._parent[key] = self._parent[self._parent[key]]
            key = self._parent[key]
        return key

    def union(self, a: K, b: K) -> None:
        root_a, root_b = self.find(a), self.find(b)
        if root_a != root_b:
            self._parent[max(root_a, root_b)] = min(root_a, root_b)

    def groups(self) -> dict[K, list[K]]:
        found: dict[K, list[K]] = {}
        for key in self._parent:
            found.setdefault(self.find(key), []).append(key)
        return found


def _split_span(members: list[GroupItem], max_span: timedelta) -> list[list[GroupItem]]:
    """Split a cluster (oldest first) at its largest time gap until no part spans too long."""
    if members[-1].published_at - members[0].published_at <= max_span:
        return [members]
    gaps = [
        later.published_at - earlier.published_at for earlier, later in itertools.pairwise(members)
    ]
    cut = gaps.index(max(gaps)) + 1  # the earliest of equal gaps
    return _split_span(members[:cut], max_span) + _split_span(members[cut:], max_span)


def _clusters(
    groups: Iterable[Iterable[GroupItem]], max_span: timedelta
) -> tuple[tuple[str, ...], ...]:
    parts = [
        part for members in groups for part in _split_span(sorted(members, key=_order), max_span)
    ]
    parts.sort(key=lambda part: _order(part[0]))
    return tuple(tuple(item.id for item in part) for part in parts)


def _doubtful(
    clusters: tuple[tuple[str, ...], ...], uncertain: Iterable[tuple[str, str]]
) -> tuple[DoubtfulGroup, ...]:
    """Clusters joined by uncertain links between their items, as groups."""
    index = {item_id: n for n, cluster in enumerate(clusters) for item_id in cluster}
    joined = _Components(range(len(clusters)))
    touched: set[int] = set()
    for a, b in uncertain:
        if index[a] != index[b]:
            joined.union(index[a], index[b])
            touched.update((index[a], index[b]))
    by_root: dict[int, list[int]] = {}
    for n in sorted(touched):
        by_root.setdefault(joined.find(n), []).append(n)
    groups = sorted(by_root.values(), key=lambda numbers: numbers[0])
    return tuple(DoubtfulGroup(tuple(clusters[n] for n in numbers)) for numbers in groups)


def group_items(items: Iterable[GroupItem], config: GroupingConfig) -> Grouping:
    """Cluster items into events and find the clusters that are in doubt (see the module doc)."""
    ordered = _check(items)
    same = _Components([item.id for item in ordered])
    uncertain: list[tuple[str, str]] = []
    window = timedelta(hours=config.window_hours)
    for n, a in enumerate(ordered):
        for b in ordered[n + 1 :]:
            if b.published_at - a.published_at > window:
                break  # ordered by time: every later item is further away still
            kind = link(a, b, config).kind
            if kind is LinkKind.SAME:
                same.union(a.id, b.id)
            elif kind is LinkKind.UNCERTAIN:
                uncertain.append((a.id, b.id))
    by_id = {item.id: item for item in ordered}
    groups = [[by_id[i] for i in ids] for ids in same.groups().values()]
    clusters = _clusters(groups, timedelta(hours=config.max_span_hours))
    return Grouping(clusters, _doubtful(clusters, uncertain))


def apply_confirmed(
    grouping: Grouping,
    items: Iterable[GroupItem],
    confirmed: Sequence[Sequence[str]],
    config: GroupingConfig,
) -> Grouping:
    """Merge the clusters of each confirmed set of item IDs (the `group_confirm` answer).

    Each set must lie within one doubtful group of `grouping`; anything else raises
    `ValueError`, and the caller should then treat the AI answer as unavailable (merge nothing).
    A merged cluster that spans too many hours is split again. The result has no doubtful
    groups: every doubt is settled, by the AI or by keeping the clusters apart.
    """
    by_id = {item.id: item for item in _check(items)}
    cluster_of = {i: n for n, cluster in enumerate(grouping.clusters) for i in cluster}
    allowed = [{cluster_of[i] for i in group.item_ids} for group in grouping.doubtful]
    merged = _Components(range(len(grouping.clusters)))
    for ids in confirmed:
        unknown = [i for i in ids if i not in cluster_of]
        if unknown:
            raise ValueError(f"confirmed group names unknown items {sorted(unknown)}")
        numbers = sorted({cluster_of[i] for i in ids})
        if not any(set(numbers) <= doubtful for doubtful in allowed):
            raise ValueError(f"confirmed group {sorted(ids)} is not within one doubtful group")
        for other in numbers[1:]:
            merged.union(numbers[0], other)
    groups = [
        [by_id[i] for n in numbers for i in grouping.clusters[n]]
        for numbers in merged.groups().values()
    ]
    return Grouping(_clusters(groups, timedelta(hours=config.max_span_hours)), ())
