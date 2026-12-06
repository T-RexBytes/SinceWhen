"""Owner groups, republished copies and independent counts (TRD §7.2, FR-SRC-05).

Pure functions: no I/O, no clock, no network, no AI. Everything tunable comes from
`config/grouping.yaml`: the similarity threshold (`republished_similarity`) and the wire credit
lines (`wire_credits`, compiled with `compile_wire_credits`). The similarity itself is passed in
as a function (A2 computes it from local embeddings of headline + excerpt).

**Republished copies** (`tag_republished`, run by A2):

- *Wire credit*: the headline or excerpt contains a configured credit line (`(Reuters)`,
  `— AP`, `AFP`) whose owner group is not the item's own -> a copy of that wire's story. It is
  linked to the earliest kept item from the wire's owner group, if there is one.
- *Near-identical text*: headline + excerpt similarity >= the threshold with an earlier kept
  item from a different owner group -> linked to the earliest such item.
- Links always point at the root original (never at another copy, never at the item itself).

**Counting** (`places_found`, `independent_count`, used by A4). A republished copy counts for
its original's owner group, instead of its publisher's (TRD §7.2, FR-SRC-05,
a4-verifier.md Part 1): the original is the item `republished_of` points at, or, for a wire
copy with no linked original, the credited wire's owner group. Every other kept item counts
for its own owner group. Each owner group counts at most once:

- `places_found` = distinct counted owner groups across discovery + evidence items;
- `independent_count` = distinct counted owner groups across **evidence** items. Discovery
  items never count as evidence, so they can never verify a story or confirm a fact (FR-SRC-02).
  An evidence item's copy of a discovery item (e.g. a republished company blog post) counts
  for the discovery owner group as a place only: it adds nothing to `independent_count`, and
  does not count for its publisher either.

**Merging** (a second, merge-only step; it can only lower a count, never below 1 when the plain
count is at least 1; `places_found` and `independent_count` only, `place_groups` and
`evidence_groups` stay the plain counted groups). Within one story's items, a union-find over
the counted owner groups joins:

- the counted groups of any two kept items whose normalised headlines are identical (case,
  whitespace, quotes, punctuation and word order ignored; whatever the excerpts say), because two
  outlets that each wrote their own excerpt under one headline are copies, not two places;
- an item's counted group with the wire it explicitly credits (`(Reuters)`, `— AP`, `AFP`), so a
  credited copy linked through an unrelated wire item to another agency is still one place with
  its wire.

The unions are built from all kept items (discovery and evidence) and the same components serve
both counts: the count is the number of distinct components among the counted groups.

**Copies found in article pages** (`CopyEvidence`, built by `rules/copies.py` from the pages A4
downloads): a third kind of union, again merge-only. Within one story, the counted group of an
item whose page credits an agency for the whole report is joined with that agency's owner group
(with several agencies credited, the one most named in the story, so two agencies never merge
through an outlet that cites both),
and the counted groups of two items whose pages carry substantially the same text are joined.
Evidence naming an item that is not in the story's kept items is ignored. With no evidence (a
page that could not be downloaded) counting is exactly as above.

Dropped items (`kept = False`) never count and are never originals.
"""

import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field

from pipeline.config import WireCreditConfig
from pipeline.schemas.item import Item


@dataclass(frozen=True)
class WireCredit:
    """A credit line in an item's text that marks it as a copy of a wire's story."""

    pattern: re.Pattern[str]
    owner_group: str


def compile_wire_credits(credits: Iterable[WireCreditConfig]) -> tuple[WireCredit, ...]:
    """`grouping.yaml` `wire_credits`: each text matched literally, never inside a longer word."""
    compiled: list[WireCredit] = []
    for credit in credits:
        before = r"(?<!\w)" if re.match(r"\w", credit.text) else ""
        after = r"(?!\w)" if re.search(r"\w$", credit.text) else ""
        pattern = re.compile(before + re.escape(credit.text) + after)
        compiled.append(WireCredit(pattern, credit.owner_group))
    return tuple(compiled)


@dataclass(frozen=True)
class CopyEvidence:
    """What the downloaded article pages of one story (or edition) say about copies.

    `credits`: item ID -> owner groups of the agencies its page credits for the whole report.
    `same_text`: pairs of item IDs whose pages carry substantially the same text. Counting only
    ever merges owner groups with it (`_merged_components`), so it can only lower a count.
    """

    credits: Mapping[str, frozenset[str]] = field(default_factory=dict)
    same_text: tuple[tuple[str, str], ...] = ()

    @property
    def empty(self) -> bool:
        return not self.credits and not self.same_text


Similarity = Callable[[Item, Item], float]


def wire_credit_group(item: Item, wire_credits: Sequence[WireCredit]) -> str | None:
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
    wire_credits: Sequence[WireCredit],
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


def resolve_original(item: Item, known: Mapping[str, Item]) -> tuple[Item, bool]:
    """Follow republished links to the original and check every item's evidence role."""
    node = item
    visited = {node.id}
    evidence = item.role == "evidence"
    while node.republished_of is not None:
        original = known.get(node.republished_of)
        if original is None:
            raise ValueError(
                f"item {node.id} is a copy of {node.republished_of}, which was not given; "
                "pass every item of the edition as `lookup`"
            )
        if original.id in visited:
            raise ValueError(f"republished_of forms a cycle at item {original.id}")
        if not original.kept:
            raise ValueError(
                f"item {node.id} is a copy of {original.id}, which was dropped; "
                "dropped items are never originals"
            )
        visited.add(original.id)
        evidence = evidence and original.role == "evidence"
        node = original
    return node, evidence


def counted_group(
    item: Item,
    known: Mapping[str, Item],
    wire_credits: Sequence[WireCredit],
) -> tuple[str, bool, bool]:
    """The owner group an item counts for, whether it may count as evidence, and whether the
    group comes from a wire credit line (TRD §7.2).

    A copy counts for its original's owner group (following `republished_of` to the root);
    an unlinked wire copy counts for the credited wire; anything else for its own group.
    Only an evidence item whose originals are all evidence may count as evidence: a copy of a
    discovery item counts for the discovery owner group as a place and never as evidence
    (discovery sources never confirm, FR-SRC-02). A dropped original is an error: dropped
    items are never originals.
    """
    node, evidence = resolve_original(item, known)
    credited = wire_credit_group(node, wire_credits)
    if credited is not None:
        return credited, evidence, True
    return node.owner_group, evidence, False


_QUOTES = re.compile(
    "[\"'`\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f\u00ab\u00bb\u2039\u203a]"
)
_NOT_WORD = re.compile(r"[\W_]+")


def normalised_headline(headline: str) -> str:
    """The headline with case, whitespace, quote style and punctuation ignored (TRD §7.2).

    Quote marks and apostrophes are removed (`don't` -> `dont`); any other run of punctuation or
    whitespace becomes one space.
    """
    text = unicodedata.normalize("NFKC", headline).casefold()
    return _NOT_WORD.sub(" ", _QUOTES.sub("", text)).strip()


def _merged_components(
    counted: Mapping[str, str],
    items: Sequence[Item],
    wire_credits: Sequence[WireCredit],
    copies: CopyEvidence | None = None,
) -> dict[str, str]:
    """Union-find over owner groups within one story: group -> its component's representative.

    Only merges (TRD §7.2): starting from each kept item's counted group, join the counted groups
    of any two kept items whose normalised headlines are identical, and join an item's counted
    group with the wire it explicitly credits. With `copies`, also join the counted group of an
    item with each agency its page credits, and the counted groups of two items whose pages carry
    the same text. Built from every kept item, discovery and evidence, so places and independent
    counts use the same components.
    """
    parent: dict[str, str] = {}

    def find(group: str) -> str:
        parent.setdefault(group, group)
        while parent[group] != group:
            parent[group] = parent[parent[group]]
            group = parent[group]
        return group

    def union(a: str, b: str) -> None:
        root_a, root_b = find(a), find(b)
        if root_a != root_b:
            # The smaller name is the representative, so the result never depends on item order.
            parent[max(root_a, root_b)] = min(root_a, root_b)

    first_by_headline: dict[str, str] = {}
    for item in items:
        if not item.kept:
            continue
        group = counted[item.id]
        find(group)
        # The same words in another order are one agency report with a lightly edited headline.
        words = " ".join(sorted(normalised_headline(item.headline).split()))
        union(group, first_by_headline.setdefault(words, group))
        credited = wire_credit_group(item, wire_credits)
        if credited is not None:
            union(group, credited)
    if copies is not None:
        # Only unions, and only between items that are in this story: counts can only fall.
        credited_items = {i: a for i, a in copies.credits.items() if i in counted}
        # An item crediting several agencies depends on them but does not make them one place,
        # so it joins only one: the agency most named in this story (as a place or in a credit),
        # ties by name, which never depends on item order.
        named = Counter(counted.values())
        named.update(agency for agencies in credited_items.values() for agency in agencies)
        for item_id, agencies in sorted(credited_items.items()):
            if agencies:
                union(counted[item_id], min(agencies, key=lambda a: (-named[a], a)))
        for first, second in copies.same_text:
            if first in counted and second in counted:
                union(counted[first], counted[second])
    return {group: find(group) for group in list(parent)}


def _counted(
    items: Sequence[Item],
    lookup: Mapping[str, Item] | None,
    wire_credits: Sequence[WireCredit],
    evidence_owners: AbstractSet[str] | None,
    copies: CopyEvidence | None = None,
) -> tuple[frozenset[str], int]:
    """The counted owner groups and the number of merged components they fall into.

    With `evidence_owners`, only groups that count as evidence. The components are built from
    all kept items (see `_merged_components`), so places and evidence counts agree on them."""
    _check_unique_ids(items)
    known: dict[str, Item] = dict(lookup or {})
    known.update((item.id, item) for item in items)
    groups: set[str] = set()
    group_of: dict[str, str] = {}
    for item in items:
        if item.kept:
            group, evidence, credited = counted_group(item, known, wire_credits)
            group_of[item.id] = group
            # For evidence, a wire credit counts only if the wire is an evidence owner group in
            # the registry in use now (config load checks only the seed list; a wire demoted
            # to discovery later must contribute nothing).
            counts_as_evidence = evidence and (
                not credited or (evidence_owners is not None and group in evidence_owners)
            )
            if evidence_owners is None or counts_as_evidence:
                groups.add(group)
    component = _merged_components(group_of, items, wire_credits, copies)
    return frozenset(groups), len({component[group] for group in groups})


def place_groups(
    items: Sequence[Item],
    *,
    wire_credits: Sequence[WireCredit],
    lookup: Mapping[str, Item] | None = None,
) -> frozenset[str]:
    """The owner groups the kept items count for, discovery and evidence, before merging."""
    return _counted(items, lookup, wire_credits, None)[0]


def evidence_groups(
    items: Sequence[Item],
    *,
    wire_credits: Sequence[WireCredit],
    evidence_owners: AbstractSet[str],
    lookup: Mapping[str, Item] | None = None,
) -> frozenset[str]:
    """The owner groups the kept evidence items count for, before merging.

    `evidence_owners` = owner groups of the evidence sources in the registry in use.
    """
    return _counted(items, lookup, wire_credits, evidence_owners)[0]


def places_found(
    items: Sequence[Item],
    *,
    wire_credits: Sequence[WireCredit],
    lookup: Mapping[str, Item] | None = None,
    copies: CopyEvidence | None = None,
) -> int:
    """Distinct merged components of the owner groups across discovery + evidence items, copies
    counted for their originals (TRD §7.2); never more than the distinct owner groups.

    `items` are one story's items; `lookup` holds any other items their `republished_of` links
    may point at (normally every item of the edition); `copies` is what the article pages say
    about copies (merge-only).
    """
    return _counted(items, lookup, wire_credits, None, copies)[1]


def independent_count(
    items: Sequence[Item],
    *,
    wire_credits: Sequence[WireCredit],
    evidence_owners: AbstractSet[str],
    lookup: Mapping[str, Item] | None = None,
    copies: CopyEvidence | None = None,
) -> int:
    """Distinct merged components of the owner groups among evidence items, copies counted for
    their originals (TRD §7.2); never more than the distinct evidence owner groups.

    For a fact, pass the items stating it: the fact is backed by this many independent
    evidence sources (TRD §7.6). Discovery items never count. `evidence_owners` = owner
    groups of the evidence sources in the registry in use; a wire credit naming any other
    group adds nothing.
    """
    return _counted(items, lookup, wire_credits, evidence_owners, copies)[1]
