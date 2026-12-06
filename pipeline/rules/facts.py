"""Fact labels: Confirmed, Figures differ, Claim (TRD §7.6, FR-BAR-04/05/06).

Bar-critical. Pure functions: no I/O, no clock, no network, no AI. The AI only proposes facts
(PROMPTS.md §3, `extract_facts`); A4 matches every quote back to its source text (FR-BAR-07,
T-M1-14) and then hands each fact here, as a `FactCandidate` whose `statements` are the matched
quotes. The rules below decide the label. Independence comes only from `independence.py`, numbers
only from `numbers.py`, names only from `entities.py`.

**Which statements count.** Only kept **evidence** items (discovery items are never fact sources,
FR-SRC-02). Each quote is read on its own: an item *states the fact* when ONE of its quotes
mentions every entity of the fact (`EntityMatcher.mentions`, so aliases count) and, for every
figure in the fact (its `number`, and every figure in its text), contains a figure that
`numbers.compare` calls `AGREE` or the whole written form of an unread figure (FR-BAR-04/07).
Entities in one quote and the figure in another do not add up. A fact no item states is
discarded (`None`). A4 also checks every capitalised name in the fact against the stating quotes.

**Each item's figure** for the fact (in the unit of the fact's `number`; none without one):
the agreeing figure if the item states the fact; otherwise its only figure in that unit (or
several that all agree).
An item with figures in that unit that disagree with each other has an *unclear* figure.

**Labels**, checked in this order:

1. `figures_differ` (FR-BAR-05): two items whose figures `numbers.compare` calls `DIFFER` and
   that count as two independent evidence owner groups (`independence.independent_count` of the
   pair is 2), both plain figures (not a range or a bound, which the `values` list cannot hold).
   Every item with a plain figure is kept in `values` with its own value; `value` is null.
2. `claim` whenever any of these holds (each only ever removes a Confirmed):
   - the fact is attributed (`attributed_to`, e.g. "the company said"): a statement from only
     one side stays a claim however many outlets repeat it (FR-BAR-06);
   - the fact has no entities (with nothing to match, any quote would "contain" it);
   - the fact's number cannot be read by `numbers.py`; or, with or without a `number`, its
     text or any matched evidence quote holds a number `numbers.py` does not read: a number
     word ("two million"), an ordinal or multiplier matched by stem and suffix ("second",
     "eleventh", "hundredth", "doubling", "quintuple", "tenfold", "half"), or digits it
     cannot parse ("1,5", "GPT-5"), since such figures could disagree unseen. Figures it does
     parse ("7bn", "7 billion") are not unread;
   - an item's figure differs from a stating item's, or an item's figure is unclear, but no
     independent pair of plain figures differs (e.g. two outlets of one owner group, or a copy of
     a discovery item);
   - the stating items count as fewer than 2 independent evidence owner groups (same owner group,
     wire and republished copies count once for the original, a copy of a discovery item adds
     nothing: all from `independence.py`);
   - the stating items' figures do not all agree with each other (rounding to the coarser
     precision is not transitive).
3. `confirmed` (FR-BAR-04) otherwise.

`claimed_by` is `attributed_to` when given, else the outlet of the earliest stating item. A
claim's `source_item_ids` are the stating items only: items whose figures conflict are left out
(A7/A8 must not present a Claim as uncontested). Rules do not detect contradictions that are not
figures ("Wednesday" against "Friday").
Item lists in a `Fact` are ordered by publish time, then item ID, so the result does not depend
on the order of the statements.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field
from itertools import combinations

from pipeline.rules.entities import EntityMatcher, capitalised_names
from pipeline.rules.independence import CopyEvidence, WireCredit, independent_count
from pipeline.rules.matchback import normalise_for_match
from pipeline.rules.numbers import (
    Comparison,
    Qualifier,
    Quantity,
    compare,
    find_quantities,
    parse_quantity,
    word_figure_spans,
)
from pipeline.schemas.item import Item
from pipeline.schemas.story import Fact, FactValue

__all__ = ["FactCandidate", "LabelRules", "Statement", "label_fact", "label_facts"]


@dataclass(frozen=True)
class Statement:
    """One source's quote for a fact, already matched to that source's text (FR-BAR-07)."""

    item: Item
    quote: str


@dataclass(frozen=True)
class FactCandidate:
    """A fact as `extract_facts` proposes it (PROMPTS.md §3), with its matched quotes."""

    id: str
    text: str
    entities: tuple[str, ...]
    number: str | None  # `number.raw`: the figure as written in a source; None if no number
    attributed_to: str | None
    statements: tuple[Statement, ...]


@dataclass(frozen=True)
class LabelRules:
    """What the labels depend on besides the fact itself.

    `evidence_owners` = owner groups of the evidence sources in the registry in use;
    `outlets` = source ID -> outlet name (for `claimed_by`); `lookup` = any other items the
    statements' `republished_of` links may point at (normally every item of the edition).
    """

    wire_credits: Sequence[WireCredit]
    evidence_owners: AbstractSet[str]
    matcher: EntityMatcher
    outlets: Mapping[str, str]
    lookup: Mapping[str, Item] = field(default_factory=dict)
    # What the downloaded pages say about agency copies (`independence.CopyEvidence`): the same
    # evidence as the bar uses, so a fact is never confirmed by two copies of one report.
    copies: CopyEvidence = field(default_factory=CopyEvidence)


@dataclass(frozen=True)
class _Source:
    item: Item
    stating_quotes: tuple[str, ...]  # quotes containing the entities and every figure
    figure: Quantity | None  # its figure in the unit of the fact's number
    unclear: bool  # it has figures in that unit, but they disagree with each other


def _agrees(a: Quantity, b: Quantity) -> bool:
    return compare(a, b) is Comparison.AGREE


def _plain(quantity: Quantity) -> bool:
    """A single figure (exact or approximate), which `FactValue.value` can hold."""
    return not quantity.is_range and quantity.qualifier in (Qualifier.EXACT, Qualifier.APPROX)


def _fact_figures(candidate: FactCandidate) -> tuple[Quantity | None, list[Quantity], bool]:
    """The fact's main figure, every figure a source must state, and whether all were read.

    The main figure is `number` (None without one: then the fact has no value, and no figures
    can differ). Every figure in the text is required too ("Atlas 2" included), so a fact's
    numbers are confirmed only together (FR-BAR-04).
    """
    in_text = find_quantities(candidate.text)
    if candidate.number is None or not candidate.number.strip():
        return None, in_text, True
    main = parse_quantity(candidate.number)
    if main is None:
        found = find_quantities(candidate.number)
        main = found[0] if len(found) == 1 else None
        if main is None:
            return None, [*in_text, *found], False
    required = list(in_text)
    if not any(_agrees(main, figure) for figure in in_text):
        required.append(main)
    return main, required, True


def _order_key(item: Item) -> tuple[str, str]:
    # `published_at` is always UTC (TRD §3.2), so ISO text sorts as time; the ID breaks ties.
    return (item.published_at.isoformat(), item.id)


_DIGIT_TOKEN = re.compile(r"\S*\d\S*")
_TOKEN_EDGES = "\"'()[]{}.,;:!?" + chr(0x201C) + chr(0x201D) + chr(0x2018) + chr(0x2019)


def _unread_numbers(text: str) -> set[str]:
    """Whole unread figures, including consecutive number words and malformed digit tokens."""
    text = normalise_for_match(text).casefold()
    numbers = {text[start:end] for start, end in word_figure_spans(text)}
    for match in _DIGIT_TOKEN.finditer(text):
        token = match.group().strip(_TOKEN_EDGES)
        if any(ch.isdigit() for ch in token) and not find_quantities(token):
            numbers.add(token)
    return numbers


def _evidence_quotes(candidate: FactCandidate) -> list[tuple[Item, list[str]]]:
    """Kept evidence items with their quotes, earliest first; discovery items are ignored."""
    quotes: dict[str, list[str]] = {}
    items: dict[str, Item] = {}
    for statement in candidate.statements:
        item = statement.item
        if item.kept and item.role == "evidence":
            if items.setdefault(item.id, item) != item:
                raise ValueError(f"two different items have the ID {item.id}")
            quotes.setdefault(item.id, []).append(statement.quote)
    return [(item, quotes[item.id]) for item in sorted(items.values(), key=_order_key)]


def _sources(
    candidate: FactCandidate,
    rules: LabelRules,
    evidence: Sequence[tuple[Item, list[str]]],
    main: Quantity | None,
    required: Sequence[Quantity],
    unread: set[str],
    names: Sequence[str],
) -> list[_Source]:
    """Every item with a quote that mentions all the fact's entities, earliest first.

    Each quote is read on its own: an item states the fact only when ONE quote mentions every
    entity and contains every required figure.
    """
    sources: list[_Source] = []
    for item, quotes in evidence:
        named = [q for q in quotes if all(rules.matcher.mentions(q, n) for n in candidate.entities)]
        if not named:
            continue
        stating_quotes: list[str] = []
        stating_figures: list[Quantity] = []
        same_unit: list[Quantity] = []
        for quote in named:
            if unread and not unread.issubset(_unread_numbers(quote)):
                continue
            if not all(rules.matcher.mentions(quote, name) for name in names):
                continue  # each quote that states the fact holds every name in its text
            figures = find_quantities(quote)
            if all(any(_agrees(f, need) for f in figures) for need in required):
                stating_quotes.append(quote)
                stating_figures.extend(figures)
            if main is not None:
                same_unit.extend(f for f in figures if f.unit == main.unit)
        figure: Quantity | None = None
        unclear = False
        if main is not None:
            agreeing = [f for f in stating_figures if _agrees(f, main)]
            if agreeing:
                figure = agreeing[0]
            elif same_unit and all(_agrees(a, b) for a, b in combinations(same_unit, 2)):
                figure = same_unit[0]
            elif same_unit:
                unclear = True
        sources.append(_Source(item, tuple(stating_quotes), figure, unclear))
    return sources


def _independent(items: Iterable[Item], rules: LabelRules) -> int:
    return independent_count(
        list(items),
        wire_credits=rules.wire_credits,
        evidence_owners=rules.evidence_owners,
        lookup=rules.lookup,
        copies=rules.copies,
    )


def _outlet(item: Item, rules: LabelRules) -> str:
    try:
        return rules.outlets[item.source_id]
    except KeyError:
        raise ValueError(f"no outlet name for source {item.source_id!r}") from None


def _fact(
    candidate: FactCandidate,
    *,
    label: str,
    items: Sequence[Item],
    main: Quantity | None,
    claimed_by: str | None = None,
    values: Sequence[FactValue] = (),
) -> Fact:
    return Fact.model_validate(
        {
            "id": candidate.id,
            "text": candidate.text,
            "entities": list(candidate.entities),
            "value": None if main is None or label == "figures_differ" else main.value,
            "unit": None if main is None else main.unit,
            "label": label,
            "claimed_by": claimed_by,
            "values": list(values),
            "source_item_ids": [item.id for item in items],
        }
    )


def label_fact(
    candidate: FactCandidate,
    rules: LabelRules,
    *,
    name_stop_words: Iterable[str] | None = None,
) -> Fact | None:
    """The labelled fact (TRD §7.6), or `None` if no evidence item states it."""
    main, required, readable = _fact_figures(candidate)
    evidence = _evidence_quotes(candidate)
    unread = _unread_numbers(candidate.text)
    if candidate.number is not None:
        unread.update(_unread_numbers(candidate.number))
    if not readable and not unread and not find_quantities(candidate.number or ""):
        return None
    readable = (
        readable
        and not unread
        and not any(_unread_numbers(quote) for _, quotes in evidence for quote in quotes)
    )
    names = (
        capitalised_names(candidate.text, name_stop_words) if name_stop_words is not None else ()
    )
    sources = _sources(candidate, rules, evidence, main, required, unread, names)
    stating = [s for s in sources if s.stating_quotes]
    if not stating:
        return None

    with_figure = [s for s in sources if s.figure is not None]
    if main is not None:
        plain = [s for s in with_figure if s.figure is not None and _plain(s.figure)]
        differ = any(
            a.figure is not None
            and b.figure is not None
            and compare(a.figure, b.figure) is Comparison.DIFFER
            and _independent((a.item, b.item), rules) == 2
            for a, b in combinations(plain, 2)
        )
        if differ:
            values = [
                FactValue(value=s.figure.value, unit=s.figure.unit, source_item_id=s.item.id)
                for s in plain
                if s.figure is not None and s.figure.value is not None
            ]
            return _fact(
                candidate,
                label="figures_differ",
                items=[s.item for s in with_figure],
                main=main,
                values=values,
            )

    stated_figures = [s.figure for s in stating if s.figure is not None]
    contradicted = any(s.unclear for s in sources) or any(
        compare(s.figure, f) is Comparison.DIFFER
        for s in with_figure
        if s.figure is not None
        for f in stated_figures
    )
    consistent = all(_agrees(a, b) for a, b in combinations(stated_figures, 2))
    attributed_to = (candidate.attributed_to or "").strip()
    items = [s.item for s in stating]
    if (
        readable
        and candidate.entities
        and not attributed_to
        and not contradicted
        and consistent
        and _independent(items, rules) >= 2
    ):
        return _fact(candidate, label="confirmed", items=items, main=main)

    claimant = attributed_to or _outlet(items[0], rules)
    return _fact(candidate, label="claim", items=items, main=main, claimed_by=claimant)


def label_facts(candidates: Iterable[FactCandidate], rules: LabelRules) -> list[Fact]:
    """Every fact that some evidence item states, labelled; the others are discarded."""
    return [fact for c in candidates if (fact := label_fact(c, rules)) is not None]
