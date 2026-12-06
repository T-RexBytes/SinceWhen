"""Similarity thresholds for grouping items into stories (TRD §7.3).

One event = one story (FR-CNT-09). A3 Grouper supplies vectors, entity keys and article text.
This module reads no model, file, clock or network.

Link rule for two items (thresholds from `config/grouping.yaml`):

- published more than `window_hours` apart -> `DIFFERENT` (never compared);
- similarity `>= same_story` and at least `min_shared_entities` shared key entities -> `SAME`;
- similarity `>= same_story` but too few shared entities -> `UNCERTAIN`: the texts are close but
  share too few names for this rule to decide;
- similarity from `uncertain_min` up to `same_story` -> `UNCERTAIN`;
- below `uncertain_min` -> `DIFFERENT`.

`group_items` clusters the baseline `SAME` links and splits overlong clusters at their largest
gaps. It then considers joins corroborated by headline overlap. Each such join needs a direct match
for every pair across the two clusters and must respect `max_span_hours`. Remaining `UNCERTAIN`
links across clusters form the doubtful groups for the deferred `group_confirm` AI job.
"""

import itertools
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from math import fsum, log, sqrt

from pipeline.config import DoubtfulMatch, GroupingConfig
from pipeline.local_models.embed import Vector, cosine
from pipeline.local_models.ner import Entity
from pipeline.rules.numbers import (
    Comparison,
    Quantity,
    compare,
    figure_spans,
    parse_quantity,
    word_figure_spans,
)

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
    headline: str = ""
    excerpt: str = ""
    named_entities: tuple[tuple[Entity, str], ...] = ()  # model mentions and alias-resolved keys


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


# ---- corroboration for doubtful pairs --------------------------------------------------------

# Keep this tokenisation aligned with the saved-day threshold measurement.
_HEADLINE_WORD = re.compile(r"[a-z0-9]+")
_HEADLINE_STOP = frozenset({
    "the", "a", "an", "of", "in", "on", "to", "for", "and", "or", "with", "at", "by", "from",
    "as", "is", "are", "was", "were", "be", "been", "it", "its", "his", "her", "their", "he",
    "she", "they", "that", "this", "after", "over", "into", "new", "says", "say", "said",
    "will", "has", "have", "had", "not", "but", "who", "what", "how", "why", "more", "than",
    "about", "up", "out", "amid", "us",
})  # fmt: skip
_NON_PLACE_LABELS = frozenset({"PERSON", "ORG", "PRODUCT", "EVENT", "WORK_OF_ART"})
_REACTION = re.compile(
    r"\b(?:condemn(?:s|ed|ing|ation[s]?)?|reject(?:s|ed|ing|ion[s]?)?|"
    r"den(?:y|ies|ied|ying|ial[s]?)|blam(?:e|es|ed|ing)|react(?:s|ed|ing|ion[s]?)?|"
    r"explain(?:s|ed|ing|er[s]?)?|who(?:\s+is|['\u2019]s)|what\s+we\s+know)\b",
    re.IGNORECASE,
)
_OPPOSITES = tuple(
    (re.compile(rf"\b(?:{one})\b", re.IGNORECASE), re.compile(rf"\b(?:{other})\b", re.IGNORECASE))
    for one, other in (
        (r"wins?|winners?|winning|won", r"los(?:e|es|ing|t)|loss(?:es)?"),
        (r"open(?:s|ed|ing)?|hir(?:e|es|ed|ing)", r"clos(?:e|es|ed|ing|ure[s]?)|shut(?:s|ting)?"),
        (
            r"back(?:s|ed|ing)?|support(?:s|ed|ing)?|endorse[sd]?",
            r"oppos(?:e|es|ed|ing)|su(?:e|es|ed|ing)|challenge[sd]?",
        ),
    )
)
_WORD_BEFORE = re.compile(r"(\w+)\s*$")
_WORD_AFTER = re.compile(r"\s*(\w+)")
_ROLE_PREPOSITIONS = frozenset({"at", "by", "for", "from", "in", "of", "to"})


def _headline_words(text: str) -> set[str]:
    folded = text.casefold().replace("\u2019", "'").replace("'s", "")
    return {
        word[:-1] if len(word) > 4 and word.endswith("s") else word
        for word in _HEADLINE_WORD.findall(folded)
        if len(word) > 2 and word not in _HEADLINE_STOP
    }


def _headline_vectors(items: Sequence[GroupItem]) -> dict[str, dict[str, float]]:
    frequency = Counter(
        word for item in items for word in _headline_words(f"{item.headline} {item.excerpt}")
    )
    weights = {word: log(len(items) / count) for word, count in frequency.items()}
    vectors = {}
    for item in items:
        terms = {word: weights[word] for word in _headline_words(item.headline)}
        norm = sqrt(fsum(weight**2 for weight in terms.values())) or 1.0
        vectors[item.id] = {word: weight / norm for word, weight in terms.items()}
    return vectors


def _headline_score(a: dict[str, float], b: dict[str, float]) -> float:
    return min(1.0, fsum(a[word] * b[word] for word in a.keys() & b.keys()))


type _Role = tuple[str, str]


def _roles(headline: str, start: int, end: int) -> Iterator[_Role]:
    # A shared adjacent content word can anchor a role: "buys <name>" or "magnitude <figure>".
    before = _WORD_BEFORE.search(headline[:start])
    if before and (word := before[1].casefold()).isalpha():
        if word not in _HEADLINE_STOP:
            yield "after", word
        elif word in _ROLE_PREPOSITIONS:
            context = _WORD_BEFORE.search(headline[: before.start()])
            if context and context[1].isalpha():
                yield "after", f"{context[1].casefold()} {word}"
    after = _WORD_AFTER.match(headline, end)
    if after and (word := after[1].casefold()) not in _HEADLINE_STOP and word.isalpha():
        yield "before", word


@dataclass(frozen=True, slots=True)
class _HeadlineClues:
    non_places: frozenset[str]
    reaction: bool
    outcomes: tuple[int, ...]
    names: dict[_Role, set[str]]
    figures: dict[_Role, set[Quantity | str]]


def _headline_clues(item: GroupItem) -> _HeadlineClues:
    headline = " ".join(item.headline.split())
    non_places = frozenset(
        key for entity, key in item.named_entities if key and entity.label in _NON_PLACE_LABELS
    )
    places = {key for entity, key in item.named_entities if entity.label in {"GPE", "LOC", "FAC"}}
    names: dict[_Role, set[str]] = defaultdict(set)
    for entity, key in item.named_entities:
        if not key:
            continue
        # Treat a possessive ending as part of the name when locating its neighbour.
        for match in re.finditer(
            rf"(?<!\w){re.escape(entity.text)}(?!\w)(?:['\u2019]s\b)?", headline, re.IGNORECASE
        ):
            for role in _roles(headline, *match.span()):
                names[role].add(key)
    figures: dict[_Role, set[Quantity | str]] = defaultdict(set)
    for start, end in itertools.chain(figure_spans(headline), word_figure_spans(headline)):
        written = headline[start:end].rstrip()
        figure = parse_quantity(written) or written.casefold()
        for role in _roles(headline, start, start + len(written)):
            figures[role].add(figure)
    outcomes = tuple(
        bool(positive.search(headline)) - bool(negative.search(headline))
        for positive, negative in _OPPOSITES
    )
    return _HeadlineClues(
        non_places - places, bool(_REACTION.search(headline)), outcomes, names, figures
    )


def _different_figures(a: Quantity | str, b: Quantity | str) -> bool:
    if isinstance(a, Quantity) and isinstance(b, Quantity):
        return compare(a, b) is Comparison.DIFFER
    # Unparsed number words are only comparable as written. Leave a doubtful pair separate
    # when its otherwise aligned quantities use different wording.
    return a != b


def _conflicting_claims(a: _HeadlineClues, b: _HeadlineClues) -> bool:
    if any(x * y < 0 for x, y in zip(a.outcomes, b.outcomes, strict=True)):
        return True
    for role in a.names.keys() & b.names.keys():
        if len(a.names[role]) == len(b.names[role]) == 1 and a.names[role] != b.names[role]:
            return True
    for role in a.figures.keys() & b.figures.keys():
        left, right = a.figures[role], b.figures[role]
        if len(left) == len(right) == 1 and _different_figures(next(iter(left)), next(iter(right))):
            return True
    return False


def _corroborated(
    a: GroupItem,
    b: GroupItem,
    clues: dict[str, _HeadlineClues],
    headlines: dict[str, dict[str, float]],
    thresholds: DoubtfulMatch,
) -> bool:
    left, right = clues[a.id], clues[b.id]
    return (
        b.published_at - a.published_at <= timedelta(hours=thresholds.window_hours)
        and bool(left.non_places & right.non_places)
        and left.reaction == right.reaction
        and _headline_score(headlines[a.id], headlines[b.id]) >= thresholds.headline_min
        and not _conflicting_claims(left, right)
    )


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


def _join_corroborated(
    clusters: tuple[tuple[str, ...], ...],
    matches: list[tuple[float, str, str]],
    compatible: dict[str, set[str]],
    by_id: dict[str, GroupItem],
    max_span: timedelta,
) -> tuple[tuple[str, ...], ...]:
    """Strongest corroborated pairs first; every cross-cluster pair must support the join."""
    members = {cluster[0]: cluster for cluster in clusters}
    cluster_of = {item_id: cluster[0] for cluster in clusters for item_id in cluster}
    for _, a, b in sorted(matches, key=lambda match: (-match[0], match[1], match[2])):
        left, right = cluster_of[a], cluster_of[b]
        if left == right or not all(
            j in compatible[i] for i in members[left] for j in members[right]
        ):
            continue
        combined = tuple(sorted(members[left] + members[right], key=lambda i: _order(by_id[i])))
        if by_id[combined[-1]].published_at - by_id[combined[0]].published_at > max_span:
            continue
        del members[right]
        members[left] = combined
        for item_id in combined:
            cluster_of[item_id] = left
    return tuple(sorted(members.values(), key=lambda cluster: _order(by_id[cluster[0]])))


def group_items(items: Iterable[GroupItem], config: GroupingConfig) -> Grouping:
    """Cluster items into events and find the clusters that are in doubt (see the module doc)."""
    ordered = _check(items)
    same = _Components([item.id for item in ordered])
    uncertain: list[tuple[str, str]] = []
    matches: list[tuple[float, str, str]] = []
    compatible: dict[str, set[str]] = {item.id: set() for item in ordered}
    thresholds = config.doubtful_match
    if thresholds is not None and len(ordered) < thresholds.min_items:
        thresholds = None
    headlines = _headline_vectors(ordered) if thresholds is not None else {}
    clues = {item.id: _headline_clues(item) for item in ordered} if thresholds is not None else {}
    window = timedelta(hours=config.window_hours)
    for n, a in enumerate(ordered):
        for b in ordered[n + 1 :]:
            if b.published_at - a.published_at > window:
                break  # ordered by time: every later item is further away still
            edge = link(a, b, config)
            if edge.kind is LinkKind.SAME:
                same.union(a.id, b.id)
            else:
                if edge.kind is not LinkKind.UNCERTAIN:
                    continue
                uncertain.append((a.id, b.id))
                if (
                    thresholds is None
                    or edge.similarity >= config.same_story
                    or not _corroborated(a, b, clues, headlines, thresholds)
                ):
                    continue
                matches.append((edge.similarity, a.id, b.id))
            compatible[a.id].add(b.id)
            compatible[b.id].add(a.id)
    by_id = {item.id: item for item in ordered}
    groups = [[by_id[i] for i in ids] for ids in same.groups().values()]
    max_span = timedelta(hours=config.max_span_hours)
    clusters = _clusters(groups, max_span)
    if matches:
        clusters = _join_corroborated(clusters, matches, compatible, by_id, max_span)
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
