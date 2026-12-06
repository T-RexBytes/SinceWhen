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

**Support (finding 2).** A quote that mentions the entities and holds a matching figure still
states the fact only if it supports the statement itself: every content word of the fact text (not
an entity name, function word, figure or unit word) occurs in the quote, by stem ("cut" and "cuts"
match, "cut" and "reduced" do not; "up", "down", "over" and "under" are content words), both or
neither deny it ("not", "failed to") and hedge it ("may", "plans to"), and each figure of the fact
text is bound to the fact's words around it: the quote has an agreeing figure in a clause (cut at
punctuation and at "and", "but", "while", "which", ...) that holds every content word of the fact's
clause of that figure. "Acme cut costs by 20%" does not state "Acme grew revenue by 20%", and nor
does "Acme cut costs by 20% and grew revenue by 5%". A paraphrase with other words is therefore
weaker, never stronger. (A fact with no entities is a claim at best and is not tested for support.)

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
   - the fact is attributed (`attributed_to`, e.g. "the company said"), or a stating quote
     carries an attribution itself ("says", "said", "according to", "announced", "told", ...)
     whatever `attributed_to` says: a statement from only one side stays a claim however many
     outlets repeat it (FR-BAR-06);
   - the fact has no entities (with nothing to match, any quote would "contain" it);
   - the fact's number cannot be read by `numbers.py`; or, with or without a `number`, its
     text or any matched evidence quote holds a number `numbers.py` does not read: a number
     word ("two million"), an ordinal or multiplier matched by stem and suffix ("second",
     "eleventh", "hundredth", "doubling", "quintuple", "tenfold", "half"), or digits it
     cannot parse ("1,5", "GPT-5"), since such figures could disagree unseen. Figures it does
     parse ("7bn", "7 billion") are not unread. A fraction ("1/2", "3 / 4", a vulgar fraction)
     is unread too, never two integers;
   - for ANY figure of the fact text (not only `number`), an item's figure differs from a
     stating item's, an item's figure is unclear, or the stating items' figures do not all agree
     ("1,160,000" and "1,240,000" both match "1.2 million", but not each other), but no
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
    figure_spans,
    find_quantities,
    parse_quantity,
    word_figure_spans,
)
from pipeline.schemas.item import Item
from pipeline.schemas.story import Fact, FactValue

__all__ = ["FactCandidate", "LabelRules", "Statement", "denies", "label_fact", "label_facts"]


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


_FRACTION = re.compile(r"\d[\d.,]*\s*/\s*\d[\d.,]*|\d*[¼-¾⅐-⅞]")


def _unread_numbers(text: str) -> set[str]:
    """Whole unread figures: number words, malformed digit tokens and fractions ("1/2" is one
    quantity this module cannot compare, never the integers 1 and 2)."""
    text = normalise_for_match(text).casefold()
    numbers = {text[start:end] for start, end in word_figure_spans(text)}
    numbers.update("".join(match.group().split()) for match in _FRACTION.finditer(text))
    for match in _DIGIT_TOKEN.finditer(text):
        token = match.group().strip(_TOKEN_EDGES)
        if any(ch.isdigit() for ch in token) and not find_quantities(token):
            numbers.add(token)
    return numbers


# ---- Support: a quote must state the statement itself (finding 2) ---------------------------

_TOKEN = re.compile(r"[^\W_]+|[,;:.!?()\u2014\u2013]")
_BREAK_TEXT = (
    "and but while whereas though although which who whom whose that as after before when "
    "because since so then"
)
_CLAUSE_BREAKS = frozenset(_BREAK_TEXT.split())
_FUNCTION_TEXT = (
    "the a an of in on at to for from by with into onto about between during "
    "is are was were be been being am has have had having do does "
    "did it its this that these those there their they them he she his her him we our you your "
    "or yet also still just only than too very much many some any each every all both other "
    "another such own same will would shall should can could may "
    "might must per via vs new now then again once here what whose "
    "percent cent dollar dollars rupee rupees euro euros pound pounds million billion trillion "
    "thousand hundred lakh crore dozen"
)
_FUNCTION_WORDS = frozenset(_FUNCTION_TEXT.split())
_SHORT_CONTENT = frozenset({"up"})  # directions count even when they are short

# A quote that denies or hedges a statement does not state it, and a fact that does so is not
# stated by a quote that does not. "May" is matched in lower case only: the other is a month.
_NEGATION = re.compile(
    r"\b(?i:not|no|never|nor|neither|none|nobody|nothing|without|cannot|fail(?:s|ed|ing)?|"
    r"refus(?:es?|ed|ing))\b|(?i:n['\u2019]t)\b"
)
_HEDGE = re.compile(
    r"\bmay\b|\b(?i:might|could|would|should|if|unless|whether|likely|unlikely|possibly|perhaps|"
    r"plan(?:s|ned|ning)?|consider(?:s|ed|ing)?|propos(?:es?|ed|al|als|ing)|seek(?:s|ing)?|"
    r"sought|aim(?:s|ed|ing)?|hop(?:es?|ed|ing)|will|shall|almost|nearly)\b"
)


def denies(text: str) -> bool:
    """Whether `text` holds a denial ("not", "never", "failed to")."""
    return _NEGATION.search(text) is not None


def _same_polarity(text: str, quote: str) -> bool:
    """Both deny or neither does, both hedge or neither does, and the quote has the fact's order
    in time ("before", "after")."""
    said = set(_TOKEN.findall(quote.casefold()))
    if not {"before", "after"}.intersection(_TOKEN.findall(text.casefold())) <= said:
        return False
    return all(
        (pattern.search(text) is None) == (pattern.search(quote) is None)
        for pattern in (_NEGATION, _HEDGE)
    )


_STEM_SUFFIXES = ("ations", "ation", "ings", "ing", "ies", "ied", "ed", "es", "s", "ly")


def _stem(word: str) -> str:
    for suffix in _STEM_SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def _same_word(a: str, b: str) -> bool:
    sa, sb = _stem(a), _stem(b)
    if sa == sb:
        return True
    return min(len(sa), len(sb)) >= 4 and (sa.startswith(sb) or sb.startswith(sa))


@dataclass(frozen=True)
class _Reading:
    """A text as clauses of lower-case words, each figure replaced by a `qty<n>` word."""

    clauses: tuple[tuple[str, ...], ...]
    quantities: tuple[Quantity, ...]


def _read(text: str) -> _Reading:
    spans = list(figure_spans(text))
    quantities = find_quantities(text)
    pieces: list[str] = []
    position = 0
    for index, (start, end) in enumerate(spans):
        pieces.append(text[position:start])
        pieces.append(f" qty{index} ")
        position = end
    pieces.append(text[position:])
    clauses: list[list[str]] = [[]]
    for token in _TOKEN.findall("".join(pieces).casefold()):
        if not token[0].isalnum() or token in _CLAUSE_BREAKS:
            if clauses[-1]:
                clauses.append([])
        else:
            clauses[-1].append(token)
    return _Reading(
        tuple(tuple(c) for c in clauses if c),
        tuple(quantities) if len(spans) == len(quantities) else (),
    )


def _is_qty(word: str) -> bool:
    return word.startswith("qty") and word[3:].isdigit()


def _content(words: Iterable[str], skip: AbstractSet[str]) -> list[str]:
    return [
        w
        for w in words
        if (len(w) >= 3 or w in _SHORT_CONTENT)
        and not any(ch.isdigit() for ch in w)
        and w not in _FUNCTION_WORDS
        and w not in skip
        and _ATTRIBUTION.fullmatch(w) is None  # who said it is checked apart (finding 4)
    ]


def _has_word(words: Iterable[str], wanted: str) -> bool:
    return any(_same_word(wanted, w) for w in words)


@dataclass(frozen=True)
class _Claimed:
    """What the fact text says besides names: content words and, per figure, its clause words."""

    words: tuple[str, ...]
    bound: tuple[tuple[Quantity, tuple[str, ...]], ...]


def _claimed(text: str, skip: AbstractSet[str]) -> _Claimed:
    reading = _read(text)
    words = [w for clause in reading.clauses for w in _content(clause, skip)]
    bound: list[tuple[Quantity, tuple[str, ...]]] = []
    for clause in reading.clauses:
        at = [n for n, w in enumerate(clause) if _is_qty(w)]
        for k, n in enumerate(at):
            low = at[k - 1] + 1 if k else 0
            high = at[k + 1] if k + 1 < len(at) else len(clause)
            index = int(clause[n][3:])
            if index < len(reading.quantities):
                bound.append((reading.quantities[index], tuple(_content(clause[low:high], skip))))
    return _Claimed(tuple(words), tuple(bound))


def _supports(claimed: _Claimed, quote: str) -> bool:
    """Whether `quote` says what the fact text says (words), ignoring figures and names."""
    reading = _read(quote)
    quote_words = [w for clause in reading.clauses for w in clause]
    return all(_has_word(quote_words, w) for w in claimed.words)


def _bound(claimed: _Claimed, quote: str) -> bool:
    """Every figure of the fact text is, in the quote, in a clause that holds the fact's words
    around that figure (an agreeing figure in another clause does not count)."""
    reading = _read(quote)
    for figure, anchors in claimed.bound:
        found = False
        for clause in reading.clauses:
            words = list(clause)
            for w in words:
                if not _is_qty(w) or int(w[3:]) >= len(reading.quantities):
                    continue
                if _agrees(figure, reading.quantities[int(w[3:])]) and all(
                    _has_word(words, a) for a in anchors
                ):
                    found = True
        if not found:
            return False
    return True


_ATTRIBUTION = re.compile(
    r"\b(?:says?|said|saying|according\s+to|claims?|claimed|claiming|told|stated?|states|"
    r"announc\w*|reported(?:ly)?|reports?|alleg\w*|argu(?:es?|ed)|insist\w*|den(?:y|ies|ied)|"
    r"assert\w*|declar\w*|warn\w*|added|noted|confirm\w*|spokes\w*|wrote|tweeted|posted|"
    r"testif\w*|disclos\w*|reveal\w*|acknowledg\w*|admit\w*|pledg\w*|promis\w*|vow\w*|"
    r"believes?|believed|expects?|expected|sources?\s+(?:say|said|familiar))\b",
    re.IGNORECASE,
)


def _attributed_in(quote: str) -> bool:
    """A quote that itself puts the statement in someone's mouth (finding 4)."""
    return _ATTRIBUTION.search(normalise_for_match(quote)) is not None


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
    claimed: _Claimed,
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
            if all(any(_agrees(f, need) for f in figures) for need in required) and (
                not candidate.entities
                or (
                    _same_polarity(candidate.text, quote)
                    and _supports(claimed, quote)
                    and _bound(claimed, quote)
                )
            ):
                # A quote that fails these still gives its figure below, so a source that words
                # a different figure differently keeps vetoing Confirmed.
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


def _figures_hold(sources: Sequence[_Source]) -> bool:
    """For one main figure: no source's figure differs from or is unclear against the stating
    sources', and the stating sources' figures all agree."""
    stating = [s for s in sources if s.stating_quotes]
    stated = [s.figure for s in stating if s.figure is not None]
    contradicted = any(s.unclear for s in sources) or any(
        not _agrees(s.figure, f) for s in sources if s.figure is not None for f in stated
    )
    return not contradicted


def _every_figure_holds(
    candidate: FactCandidate,
    rules: LabelRules,
    evidence: Sequence[tuple[Item, list[str]]],
    required: Sequence[Quantity],
    unread: set[str],
    names: Sequence[str],
    claimed: _Claimed,
    main: Quantity | None,
) -> bool:
    """`_figures_hold` for every figure of the fact text, not only `number` (finding 5)."""
    for figure in find_quantities(candidate.text):
        if main is not None and figure == main:
            continue
        sources = _sources(candidate, rules, evidence, figure, required, unread, names, claimed)
        if not _figures_hold(sources):
            return False
    return True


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
    skip = {
        word for name in (*candidate.entities, *names) for word in _TOKEN.findall(name.casefold())
    }
    claimed = _claimed(candidate.text, skip)
    sources = _sources(candidate, rules, evidence, main, required, unread, names, claimed)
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

    items = [s.item for s in stating]
    attributed_to = (candidate.attributed_to or "").strip()
    if (
        readable
        and candidate.entities
        and not attributed_to
        and not any(_attributed_in(q) for s in stating for q in s.stating_quotes)
        and _figures_hold(sources)
        and _every_figure_holds(candidate, rules, evidence, required, unread, names, claimed, main)
        and _independent(items, rules) >= 2
    ):
        return _fact(candidate, label="confirmed", items=items, main=main)

    claimant = attributed_to or _outlet(items[0], rules)
    return _fact(candidate, label="claim", items=items, main=main, claimed_by=claimant)


def label_facts(candidates: Iterable[FactCandidate], rules: LabelRules) -> list[Fact]:
    """Every fact that some evidence item states, labelled; the others are discarded."""
    return [fact for c in candidates if (fact := label_fact(c, rules)) is not None]
