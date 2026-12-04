"""Owner groups, republished copies and independent counts (TRD §7.2, FR-SRC-05).

Pure functions: no I/O, no clock, no network, no AI. The similarity threshold comes from
`config/grouping.yaml` (`republished_similarity`); the similarity itself is passed in as a
function (A2 computes it from local embeddings of headline + excerpt).

**Republished copies** (`tag_republished`, run by A2):

- *Wire credit*: the headline or excerpt credits a wire (`(Reuters)`, `— AP`, `AFP`, see
  `WIRE_CREDITS`) whose owner group is not the item's own -> a copy of that wire's story. It is
  linked to the earliest kept item from the wire's owner group, if there is one.
- *Near-identical text*: headline + excerpt similarity >= the threshold with an earlier kept
  item from a different owner group -> linked to the earliest such item.
- Links always point at the root original (never at another copy, never at the item itself).

**Counting** (`places_found`, `independent_count`, used by A4): owner groups are merged when
one kept item is a republished copy of another (`republished_of`) or credits a wire. Each
merged group of owner groups is one place, so a copy counts once, for its original, and can
never add a place (FR-SRC-05). Then:

- `places_found` = merged groups containing any kept item (discovery + evidence);
- `independent_count` = merged groups containing a kept **evidence** item. Discovery items
  never count as evidence, so they can never verify a story or confirm a fact (FR-SRC-02).

Dropped items (`kept = False`) never count and are never originals.
"""

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from pipeline.schemas.item import Item


@dataclass(frozen=True)
class WireCredit:
    """A credit line in an item's text that marks it as a copy of a wire's story."""

    pattern: re.Pattern[str]
    owner_group: str


# TRD §7.2 / a2-gatekeeper.md step 5 name the credit lines; the owner groups are those of the
# wire sources in config/seed_sources.yaml (a test checks they exist there).
WIRE_CREDITS: tuple[WireCredit, ...] = (
    WireCredit(re.compile(r"\(Reuters\)"), "thomson-reuters"),
    WireCredit(re.compile(r"\(AP\)"), "associated-press"),
    WireCredit(re.compile(r"(?:^|\s)[\u2014\u2013-]\s*AP\b"), "associated-press"),
    WireCredit(re.compile(r"\bAFP\b"), "afp"),
)

Similarity = Callable[[Item, Item], float]


def wire_credit_group(item: Item, wire_credits: Sequence[WireCredit] = WIRE_CREDITS) -> str | None:
    """Owner group of the wire this item credits, or None.

    An item that credits its own owner group is an original (a Reuters story carries
    "(Reuters)"), not a copy. Otherwise the credit found first in headline + excerpt wins.
    """
    text = f"{item.headline}\n{item.excerpt}"
    found: list[tuple[int, int, str]] = []
    for order, credit in enumerate(wire_credits):
        match = credit.pattern.search(text)
        if match:
            if credit.owner_group == item.owner_group:
                return None
            found.append((match.start(), order, credit.owner_group))
    return min(found)[2] if found else None


def _order_key(item: Item) -> tuple[str, str]:
    # Earliest first; the item ID breaks ties so the result never depends on input order.
    # `published_at` is always UTC (TRD §3.2), so ISO text sorts as time.
    return (item.published_at.isoformat(), item.id)


def _check_unique_ids(items: Iterable[Item]) -> None:
    seen: set[str] = set()
    for item in items:
        if item.id in seen:
            raise ValueError(f"item {item.id} appears more than once")
        seen.add(item.id)


def tag_republished(
    items: Sequence[Item],
    *,
    similarity: Similarity,
    threshold: float,
    wire_credits: Sequence[WireCredit] = WIRE_CREDITS,
) -> list[Item]:
    """Set `republished_of` on every kept item (TRD §7.2); dropped items come back unchanged.

    The result is in input order and does not depend on it. Any `republished_of` already set
    on a kept item is recomputed.
    """
    _check_unique_ids(items)
    ordered = sorted((item for item in items if item.kept), key=_order_key)
    links: dict[str, str] = {}

    def root(item_id: str) -> str:
        while item_id in links:
            item_id = links[item_id]
        return item_id

    for position, item in enumerate(ordered):
        target: Item | None = None
        credited = wire_credit_group(item, wire_credits)
        if credited is not None:
            target = next(
                (o for o in ordered if o.owner_group == credited and o.id != item.id), None
            )
        if target is None:
            target = next(
                (
                    earlier
                    for earlier in ordered[:position]
                    if earlier.owner_group != item.owner_group
                    and similarity(item, earlier) >= threshold
                ),
                None,
            )
        if target is not None:
            original = root(target.id)
            if original != item.id:
                links[item.id] = original

    return [
        item.model_copy(update={"republished_of": root(item.id) if item.id in links else None})
        if item.kept
        else item
        for item in items
    ]


class _Merge:
    """Union-find over owner groups."""

    def __init__(self) -> None:
        self._parent: dict[str, str] = {}

    def find(self, group: str) -> str:
        self._parent.setdefault(group, group)
        while self._parent[group] != group:
            self._parent[group] = self._parent[self._parent[group]]
            group = self._parent[group]
        return group

    def union(self, a: str, b: str) -> None:
        root_a, root_b = self.find(a), self.find(b)
        if root_a != root_b:
            # Deterministic: the smaller name becomes the root.
            low, high = sorted((root_a, root_b))
            self._parent[high] = low


def _merged(
    items: Sequence[Item],
    lookup: Mapping[str, Item] | None,
    wire_credits: Sequence[WireCredit],
) -> tuple[list[Item], _Merge]:
    _check_unique_ids(items)
    known: dict[str, Item] = dict(lookup or {})
    known.update((item.id, item) for item in items)
    kept = [item for item in items if item.kept]
    merge = _Merge()
    for item in kept:
        node = item
        visited = {node.id}
        while True:
            merge.find(node.owner_group)
            credited = wire_credit_group(node, wire_credits)
            if credited is not None:
                merge.union(node.owner_group, credited)
            if node.republished_of is None:
                break
            original = known.get(node.republished_of)
            if original is None:
                raise ValueError(
                    f"item {node.id} is a copy of {node.republished_of}, which was not given; "
                    "pass every item of the edition as `lookup`"
                )
            if original.id in visited:
                raise ValueError(f"republished_of forms a cycle at item {original.id}")
            visited.add(original.id)
            merge.union(node.owner_group, original.owner_group)
            node = original
    return kept, merge


def place_groups(
    items: Sequence[Item],
    *,
    lookup: Mapping[str, Item] | None = None,
    wire_credits: Sequence[WireCredit] = WIRE_CREDITS,
) -> frozenset[str]:
    """One representative owner group per independent place among the kept items."""
    kept, merge = _merged(items, lookup, wire_credits)
    return frozenset(merge.find(item.owner_group) for item in kept)


def evidence_groups(
    items: Sequence[Item],
    *,
    lookup: Mapping[str, Item] | None = None,
    wire_credits: Sequence[WireCredit] = WIRE_CREDITS,
) -> frozenset[str]:
    """One representative owner group per independent place with a kept evidence item."""
    kept, merge = _merged(items, lookup, wire_credits)
    return frozenset(merge.find(item.owner_group) for item in kept if item.role == "evidence")


def places_found(
    items: Sequence[Item],
    *,
    lookup: Mapping[str, Item] | None = None,
    wire_credits: Sequence[WireCredit] = WIRE_CREDITS,
) -> int:
    """Distinct owner groups across discovery + evidence items, after merging (TRD §7.2).

    `items` are one story's items; `lookup` holds any other items their `republished_of` links
    may point at (normally every item of the edition).
    """
    return len(place_groups(items, lookup=lookup, wire_credits=wire_credits))


def independent_count(
    items: Sequence[Item],
    *,
    lookup: Mapping[str, Item] | None = None,
    wire_credits: Sequence[WireCredit] = WIRE_CREDITS,
) -> int:
    """Distinct owner groups among evidence items, after merging (TRD §7.2).

    For a fact, pass the items stating it: the fact is backed by this many independent
    evidence sources (TRD §7.6). Discovery items never count.
    """
    return len(evidence_groups(items, lookup=lookup, wire_credits=wire_credits))
