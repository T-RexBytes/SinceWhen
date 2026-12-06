"""Headline checks: sharp, and never false (TRD §7.8, FR-CNT-02, FR-CNT-03).

Pure functions: no I/O, no clock, no network, no AI. Thresholds and word lists come from
`config/limits.yaml` (length) and `config/banned_words.yaml` (hype words, vague openers); names
are compared with `entities.EntityMatcher` and figures with `numbers.compare`. A headline passes
only if **all seven** checks hold (`check_headline` reports every check that fails):

1. 6 to 14 words and at most 90 characters;
2. no `?` or `!`;
3. no banned (loaded or hype) word or phrase;
4. every name and number appears in the story's evidence text;
5. every number matches a **confirmed** fact for the same quantity and qualifier (a `claim` or
   `figures_differ` fact never makes a number printable in a headline);
6. a headline that states a `claim` fact carries an attribution (`says`, `said`, `claims`,
   `according to`) with the claimant as the speaker, right beside the attribution word;
7. it starts with a concrete subject, not a vague opener (`This`, `Here's`, `Why`, `How`,
   `What`) and not an unresolved pronoun (`It`, `They`, `He`, `She`, ...; `banned_words.yaml`).

**Strict readings** (each only ever rejects a headline, never accepts one more, so the bar stays
strict; a rejected candidate means the next candidate, or the drop path, never a looser text):

- *Names* are runs of capitalised words (`entities.capitalised_names`, with the `stop_words` of
  `config/aliases.yaml`) plus any names the caller passes (for example spaCy entities). A
  Title Case headline reads as one long name, which the evidence must contain whole.
- *Numbers* are the figures `numbers.py` reads, every number word (`two`, `first`, `half`,
  `doubling`) and every bare digit token it cannot read (`1,5`). Number words and unread digits
  can never match a confirmed fact (the label rules turn any fact holding one into a `claim`),
  so a headline with one fails check 5. A token that mixes letters and digits (`GPT-5`, `H100`,
  `Q3`) is a name: check 4 only; a digit ordinal (`5th`, `21st`) is a number. Years are figures
  too (`2026` needs a confirmed fact).
- *The same quantity* (check 5): a confirmed fact holds a headline figure only if the figures
  agree (same unit and qualifier: "more than 312" is not an exact 312) and measure the same
  thing: a figure followed by a noun ("312 homes") needs that noun in the fact; otherwise the
  nearest content word before it must be among the fact's words before its figure ("death
  toll ... 312"). A fact with a `value` but no readable figure in its text holds an exact
  figure of that value only when what it measures is a word of the fact. When unsure, it
  rejects.
- *A headline states a fact* (`states_fact`) when it mentions every entity of the fact and holds
  an agreeing figure for every figure in it. A fact with no entities and no figures is stated
  when the headline holds all its words of four letters or more. A claim with a common entity
  can therefore make a headline need an attribution it would not strictly need; that costs a
  candidate, never accuracy.
- *A headline states a claim* (`states_claim`) also when it holds the claim's proposition
  without naming the claimant: at least half (and two) of the claim's key words, compared by
  their first four letters with the claimant's name set aside, or one of them with every
  figure of the claim.
- *Attribution* (`attributed`): the claimant must be the speaker. It stands right before
  `says`, `said` or `claims` (up to three words, no other name between), or right after one
  that follows a comma or dash ("..., says Acme"), or right after `according to`. "Acme model
  beats rivals, Beta says after Acme launch" is attributed to Beta only.
- With no facts at all (no AI extraction), no number can pass check 5 and no claim is known, so
  check 6 cannot fire. The caller must say so when it matters (the plain fallback does not
  weaken any check for it).
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import ceil
from typing import Self

from pipeline.config import AliasesConfig, BannedWordsConfig, HeadlineLimits
from pipeline.rules.entities import EntityMatcher, capitalised_names, normalise_name
from pipeline.rules.matchback import normalise_for_match
from pipeline.rules.numbers import (
    Comparison,
    Qualifier,
    Quantity,
    compare,
    figure_spans,
    find_quantities,
    word_figure_spans,
)
from pipeline.schemas.story import Fact

__all__ = [
    "ATTRIBUTION_REACH",
    "ATTRIBUTION_WORDS",
    "CHECK_NAMES",
    "Figures",
    "HeadlineRules",
    "HeadlineVerdict",
    "NumberSupport",
    "attributed",
    "check_headline",
    "clean_headline",
    "figures",
    "has_attribution_word",
    "key_stems",
    "number_support",
    "states_claim",
    "states_fact",
    "unconfirmed_numbers",
    "unsupported_numbers",
    "unsupported_terms",
]

# TRD §7.8 check 6.
ATTRIBUTION_WORDS = ("says", "said", "claims", "according to")

# How many words either side of an attribution word may hold the claimant (check 6).
ATTRIBUTION_REACH = 3

CHECK_NAMES = {
    1: "length",
    2: "punctuation",
    3: "banned_word",
    4: "unsupported",
    5: "unconfirmed_number",
    6: "unattributed_claim",
    7: "vague_opener",
}

_APOSTROPHES = str.maketrans(dict.fromkeys(map(chr, (0x2019, 0x2018, 0x02BC, 0x2032)), "'"))
# Question and exclamation marks, with their full-width forms and the interrobang.
_MARKS = ("?", "!", chr(0xFF1F), chr(0xFF01), chr(0x203D))
_ATTRIBUTION = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(word) for word in ATTRIBUTION_WORDS) + r")(?!\w)",
    re.IGNORECASE,
)
_FIRST_WORD = re.compile(r"[^\w]*([\w']+)")
_DIGIT_TOKEN = re.compile(r"\S*\d\S*")
_TOKEN_EDGES = "\"'()[]{}.,;:!?" + "".join(map(chr, (0x201C, 0x201D, 0x2018, 0x2019)))
_CONTENT_WORD = re.compile(r"[^\W\d_]{4,}")
_CONTEXT_WORD = re.compile(r"[^\W\d_]{3,}")
# A digit ordinal ("5th", "21st", "1,022nd") is a number, never a name.
_ORDINAL = re.compile(r"[\d,.]*\d(?:st|nd|rd|th)", re.IGNORECASE)
_ARTICLES = frozenset({"the", "a", "an"})
# What may end the words before an inverted attribution ("..., says Acme").
_PUNCTUATION_BREAKS = (",", ";", ":", "-", chr(0x2013), chr(0x2014))
# How many content words before a figure say what it measures (check 5).
_CONTEXT_BEFORE = 3
_NEXT_WORD = re.compile(r"\s+([^\W\d_]+)")
# Words that say nothing about what a claim or a figure is about.
_FUNCTION = frozenset(
    [
        "the",
        "and",
        "for",
        "but",
        "was",
        "has",
        "had",
        "its",
        "not",
        "are",
        "can",
        "may",
        "his",
        "her",
        "who",
        "how",
        "why",
        "per",
        "off",
        "out",
        "all",
        "any",
        "now",
        "that",
        "this",
        "with",
        "from",
        "have",
        "were",
        "been",
        "will",
        "would",
        "could",
        "their",
        "there",
        "than",
        "then",
        "they",
        "them",
        "into",
        "over",
        "after",
        "before",
        "also",
        "said",
        "says",
        "claims",
        "according",
        "about",
        "which",
        "while",
        "when",
        "where",
        "what",
        "amid",
        "more",
        "most",
        "less",
        "least",
        "under",
        "such",
        "only",
        "just",
        "even",
        "very",
        "much",
        "many",
        "some",
        "other",
        "these",
        "those",
    ]
)
# Verbs that fit any figure ("reached 312", "leaves 312"): they do not say which quantity.
_WEAK_VERBS = frozenset(
    [
        "reach",
        "reached",
        "reaches",
        "reaching",
        "hit",
        "hits",
        "rise",
        "rises",
        "rose",
        "risen",
        "rising",
        "climb",
        "climbs",
        "climbed",
        "top",
        "tops",
        "topped",
        "leave",
        "leaves",
        "left",
        "raise",
        "raises",
        "raised",
        "put",
        "puts",
        "stand",
        "stands",
        "stood",
        "show",
        "shows",
        "showed",
        "take",
        "takes",
        "took",
        "make",
        "makes",
        "made",
        "get",
        "gets",
        "got",
        "go",
        "goes",
        "went",
        "come",
        "comes",
        "came",
        "see",
        "sees",
        "saw",
    ]
)
# Separators that put an outlet name after a headline ("Title - Reuters", "Title | BBC News").
_DASHES = "-" + chr(0x2013) + chr(0x2014) + "|" + chr(0xB7)
_OUTLET_SEPARATOR = re.compile(rf"\s+[{re.escape(_DASHES)}]\s+")


def _fold(text: str) -> str:
    return " ".join(text.translate(_APOSTROPHES).casefold().split())


def _whole_phrase(phrase: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)" + re.escape(_fold(phrase)) + r"(?!\w)")


@dataclass(frozen=True)
class HeadlineRules:
    """`limits.yaml` (headline), `banned_words.yaml` and `aliases.yaml`, ready for matching."""

    limits: HeadlineLimits
    banned: tuple[tuple[str, re.Pattern[str]], ...]
    vague_openers: frozenset[str]
    matcher: EntityMatcher
    stop_words: tuple[str, ...]

    @classmethod
    def from_config(
        cls, banned: BannedWordsConfig, limits: HeadlineLimits, aliases: AliasesConfig
    ) -> Self:
        return cls(
            limits=limits,
            banned=tuple((word, _whole_phrase(word)) for word in banned.words),
            vague_openers=frozenset(_fold(word) for word in banned.vague_openers),
            matcher=EntityMatcher.from_config(aliases),
            stop_words=tuple(aliases.stop_words),
        )


@dataclass(frozen=True, slots=True)
class HeadlineVerdict:
    """The result of the seven checks: the numbers of the failed ones, and why."""

    failed: tuple[int, ...]
    details: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.failed


# ---- Figures --------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Figures:
    """Every number in a text.

    `quantities` are the figures `numbers.py` reads. `unread` are number words and bare digit
    tokens it cannot read (case-folded, as written). `codes` are tokens mixing letters and digits
    (`gpt-5`), which are names rather than figures.
    """

    quantities: tuple[Quantity, ...]
    unread: frozenset[str]
    codes: frozenset[str]


def _unread_tokens(folded: str) -> tuple[list[tuple[int, int, str]], set[str]]:
    """The number words and bare digit tokens `numbers.py` cannot read (with their places in
    `folded`), and the tokens that mix letters and digits (`gpt-5`), which are names."""
    unread = [(start, end, folded[start:end]) for start, end in word_figure_spans(folded)]
    codes: set[str] = set()
    for match in _DIGIT_TOKEN.finditer(folded):
        token = match.group().strip(_TOKEN_EDGES)
        if not any(ch.isdigit() for ch in token) or find_quantities(token):
            continue
        if any(ch.isalpha() for ch in token) and not _ORDINAL.fullmatch(token):
            codes.add(token)
        else:
            unread.append((match.start(), match.end(), token))
    return unread, codes


def figures(text: str) -> Figures:
    """The figures in `text`, read the same way `rules/facts.py` reads them."""
    folded = normalise_for_match(text).casefold()
    unread, codes = _unread_tokens(folded)
    return Figures(
        tuple(find_quantities(folded)), frozenset(token for _, _, token in unread), frozenset(codes)
    )


def _label(quantity: Quantity) -> str:
    return f"figure {float(quantity.low):g}"


def _agrees(quantity: Quantity, others: Iterable[Quantity]) -> bool:
    return any(compare(quantity, other) is Comparison.AGREE for other in others)


def unsupported_terms(
    text: str,
    evidence: Sequence[str],
    rules: HeadlineRules,
    names: Iterable[str] = (),
) -> tuple[str, ...]:
    """Names and numbers in `text` that no evidence text has (check 4; FR-CNT-06).

    A name is supported when some evidence text mentions it (aliases count). A figure is
    supported when some evidence text holds an agreeing figure; a number word, an unread digit
    token or a code is supported only when some evidence text has it as written.
    """
    missing: list[str] = []
    found = list(dict.fromkeys((*capitalised_names(text, rules.stop_words), *names)))
    have = [figures(item) for item in evidence]
    for name in found:
        if not any(rules.matcher.mentions(item, name) for item in evidence):
            missing.append(name)
    wanted = figures(text)
    quantities = [quantity for item in have for quantity in item.quantities]
    for quantity in wanted.quantities:
        if not _agrees(quantity, quantities):
            missing.append(_label(quantity))
    for token in sorted(wanted.unread):
        if not any(token in item.unread for item in have):
            missing.append(token)
    for token in sorted(wanted.codes):
        if not any(rules.matcher.mentions(item, token) for item in evidence):
            missing.append(token)
    return tuple(missing)


def _context_words(text: str) -> list[str]:
    """The words of `text` that say what it is about, in order."""
    return [
        word
        for word in _CONTEXT_WORD.findall(text)
        if word not in _FUNCTION and word not in _WEAK_VERBS
    ]


def _stem(word: str) -> str:
    return word[:4]


@dataclass(frozen=True, slots=True)
class _Occurrence:
    """A figure and what it measures: the word right after it, or the words before it."""

    quantity: Quantity
    noun: str | None  # stem of a content word right after the figure ("312 homes" -> "home")
    before: tuple[str, ...]  # stems of the last content words before it, nearest last


def _occurrences(text: str) -> list[_Occurrence]:
    folded = normalise_for_match(text).casefold()
    found = find_quantities(folded)
    occurrences: list[_Occurrence] = []
    for quantity, (start, stop) in zip(found, figure_spans(folded), strict=True):
        before = _context_words(folded[:start])[-_CONTEXT_BEFORE:]
        following = _NEXT_WORD.match(folded, stop)
        word = following.group(1) if following else ""
        noun = _stem(word) if _context_words(word) else None
        occurrences.append(_Occurrence(quantity, noun, tuple(_stem(word) for word in before)))
    return occurrences


def _same_quantity(wanted: _Occurrence, held: _Occurrence) -> bool:
    """Whether two figures measure the same thing.

    A figure followed by a noun measures that noun ("312 homes"): the other figure must be
    followed by it, or have it before the figure. Otherwise a figure measures what precedes it
    ("death toll rose to 312"): the nearest content word of one must be among the words
    before the other, so a topic word they both have ("flood") is not enough.
    """
    if wanted.noun is not None:
        return wanted.noun == held.noun or wanted.noun in held.before
    if held.noun is not None:
        return held.noun in wanted.before
    nearest = (wanted.before[-1:], held.before[-1:])
    return any(word in held.before for word in nearest[0]) or any(
        word in wanted.before for word in nearest[1]
    )


def _confirms(wanted: _Occurrence, fact: Fact) -> bool:
    """Whether a confirmed fact holds this figure *for the same quantity*.

    The figures must agree (same unit and qualifier: "more than 312" is not an exact 312) and
    measure the same thing (`_same_quantity`), so a death toll of 312 never clears "312 homes".
    A fact whose text holds no figure the rules read, but whose `value` is set, confirms an
    exact figure of that value and unit when what the figure measures is a word of the fact.
    """
    held = _occurrences(fact.text)
    if any(
        compare(wanted.quantity, other.quantity) is Comparison.AGREE
        and _same_quantity(wanted, other)
        for other in held
    ):
        return True
    if held or fact.value is None:
        return False
    stems = {_stem(word) for word in _context_words(_fold(fact.text))}
    measured = wanted.noun if wanted.noun is not None else (wanted.before[-1:] or (None,))[0]
    return (
        wanted.quantity.value == fact.value
        and wanted.quantity.unit == fact.unit
        and wanted.quantity.qualifier is Qualifier.EXACT
        and measured in stems
    )


def unconfirmed_numbers(text: str, facts: Sequence[Fact]) -> tuple[str, ...]:
    """Numbers in `text` that no confirmed fact holds (check 5).

    A figure is held when a confirmed fact has an agreeing figure (same unit and qualifier)
    for the same quantity (see `_confirms`); a number word or an unread digit token is held
    only when a confirmed fact has it as written.
    """
    return unsupported_numbers(text, [fact for fact in facts if fact.label == "confirmed"])


def unsupported_numbers(text: str, facts: Sequence[Fact]) -> tuple[str, ...]:
    """Numbers without a match for the same quantity in the caller's eligible facts."""
    held = [figures(fact.text) for fact in facts]
    wanted = figures(text)
    missing: list[str] = []
    for occurrence in _occurrences(text):
        if not any(_confirms(occurrence, fact) for fact in facts):
            missing.append(_label(occurrence.quantity))
    for token in sorted(wanted.unread):
        if not any(token in item.unread for item in held):
            missing.append(token)
    return tuple(missing)


# ---- Numbers two independent outlets both state (the AI-off headline path) ------------------


@dataclass(frozen=True, slots=True)
class NumberSupport:
    """For one number of a headline: the evidence items that state it for the same thing, and
    the ones that give another figure for that thing."""

    label: str
    supporters: frozenset[str]
    conflicts: frozenset[str]


@dataclass(frozen=True, slots=True)
class _Spot:
    """A number in a statement and what it is bound to."""

    quantity: Quantity | None
    token: str | None  # a number word or unread digit token, as written
    year: bool
    noun: str | None  # stem of the word right after it ("80 killed")
    head: str | None  # stem of the nearest content word before it ("death toll ... 312")
    names: frozenset[str]  # stems of the names in the statement (years only)

    @property
    def label(self) -> str:
        return self.token if self.token is not None else _label(_known(self.quantity))


def _known(quantity: Quantity | None) -> Quantity:
    if quantity is None:
        raise ValueError("no quantity")
    return quantity


def _is_year(quantity: Quantity, written: str) -> bool:
    """A four-digit year: no unit or scale, no qualifier, written with exactly four digits."""
    return (
        written.isdigit()
        and len(written) == 4
        and quantity.unit is None
        and quantity.qualifier is Qualifier.EXACT
        and not quantity.is_range
        and 1900 <= quantity.low <= 2100
    )


def _spots(sentence: str, rules: HeadlineRules) -> list[_Spot]:
    """Every number of `sentence`, each with the words it is bound to."""
    folded = normalise_for_match(sentence).casefold()
    names = frozenset(
        stem for name in capitalised_names(sentence, rules.stop_words) for stem in key_stems(name)
    )

    def bound(start: int, stop: int) -> tuple[str | None, str | None]:
        before = _context_words(folded[:start])[-1:]
        following = _NEXT_WORD.match(folded, stop)
        word = following.group(1) if following else ""
        return (
            _stem(word) if _context_words(word) else None,
            _stem(before[0]) if before else None,
        )

    spots: list[_Spot] = []
    for quantity, (start, stop) in zip(find_quantities(folded), figure_spans(folded), strict=True):
        noun, head = bound(start, stop)
        year = _is_year(quantity, folded[start:stop])
        spots.append(_Spot(quantity, None, year, noun, head, names if year else frozenset()))
    unread, _ = _unread_tokens(folded)
    for start, stop, token in unread:
        noun, head = bound(start, stop)
        spots.append(_Spot(None, token, False, noun, head, frozenset()))
    return spots


def _binds(wanted: _Spot, other: _Spot) -> bool:
    """Whether two numbers are about the same thing, by strict reading: the same noun right
    after them ("80 killed"), else the same nearest word before them ("death toll ... 312"),
    and for a year the same event word and a shared name. Anything less is unclear: no."""
    if wanted.year != other.year or (wanted.quantity is None) != (other.quantity is None):
        return False
    if wanted.year:
        return (
            wanted.head is not None
            and wanted.head == other.head
            and bool(wanted.names & other.names)
        )
    if wanted.noun is not None or other.noun is not None:
        return wanted.noun is not None and wanted.noun == other.noun
    return wanted.head is not None and wanted.head == other.head


def _same_figure(wanted: _Spot, other: _Spot) -> bool:
    if wanted.quantity is not None and other.quantity is not None:
        return compare(wanted.quantity, other.quantity) is Comparison.AGREE
    return wanted.token == other.token


def number_support(
    headline: str, statements: Mapping[str, Sequence[str]], rules: HeadlineRules
) -> tuple[NumberSupport, ...]:
    """For every number of `headline` (figures, number words, ordinals), which items state it.

    `statements` maps an evidence item to its sentences. A statement supports a number when it
    holds the same figure (the same value, unit, scale and qualifier by `numbers.compare`, or the
    same word as written) bound to the same thing (`_binds`). A statement that binds to the
    same thing but gives another figure (or a bound, "more than 80", against an exact one) is a
    conflict. The caller decides who is independent; this only reads.
    """
    found: list[NumberSupport] = []
    others = {
        item: [spot for sentence in sentences for spot in _spots(sentence, rules)]
        for item, sentences in statements.items()
    }
    for wanted in _spots(headline, rules):
        supporters: set[str] = set()
        conflicts: set[str] = set()
        for item, spots in others.items():
            for other in spots:
                if not _binds(wanted, other):
                    continue
                (supporters if _same_figure(wanted, other) else conflicts).add(item)
        found.append(NumberSupport(wanted.label, frozenset(supporters), frozenset(conflicts)))
    return tuple(found)


# ---- Claims ---------------------------------------------------------------------------------


def states_fact(text: str, fact: Fact, rules: HeadlineRules) -> bool:
    """Whether `text` states `fact` (see the module notes for the strict reading)."""
    entities = [name for name in fact.entities if normalise_name(name)]
    if not all(rules.matcher.mentions(text, name) for name in entities):
        return False
    wanted = figures(fact.text)
    have = figures(text)
    if fact.label == "figures_differ":
        # Stating any one of the differing values states the fact.
        values = {(entry.value, entry.unit) for entry in fact.values}
        return any((q.value, q.unit) in values for q in have.quantities) or any(
            _agrees(q, have.quantities) for q in wanted.quantities
        )
    if not _agrees_all(wanted.quantities, have.quantities):
        return False
    if not wanted.unread <= have.unread:
        return False
    if entities or wanted.quantities or wanted.unread:
        return True
    words = set(_CONTENT_WORD.findall(_fold(fact.text)))
    return bool(words) and words <= set(_CONTENT_WORD.findall(_fold(text)))


def key_stems(text: str, drop: str = "") -> frozenset[str]:
    """Stems of the key words of `text` (four letters or more, no function words).

    The words of `drop` (the claimant's name, an outlet's name) are left out.
    """
    named = set(_CONTENT_WORD.findall(_fold(drop)))
    return frozenset(
        _stem(word)
        for word in _CONTENT_WORD.findall(_fold(text))
        if word not in _FUNCTION and word not in named
    )


def states_claim(text: str, fact: Fact, rules: HeadlineRules) -> bool:
    """Whether `text` states the proposition of `fact`, whether or not it names the claimant.

    True when `states_fact` is, or when `text` shares enough of the fact's key words with the
    claimant's own name set aside ("New bridge opens after months of repairs" states what
    "Mayor Patel says the new bridge opens after months of repairs" claims). Key words are
    compared by their first four letters. It needs at least half of them (and at least two,
    or all of a shorter list), or one of them together with every figure of the fact. It is
    deliberately loose: a headline taken for a claim only has to say who said it.
    """
    if states_fact(text, fact, rules):
        return True
    key = key_stems(fact.text, fact.claimed_by or "")
    shared = key & key_stems(text)
    wanted = figures(fact.text)
    if shared and wanted.quantities:
        have = figures(text)
        if _agrees_all(wanted.quantities, have.quantities) and wanted.unread <= have.unread:
            return True
    return bool(key) and len(shared) >= min(len(key), max(2, ceil(len(key) / 2)))


def _agrees_all(wanted: Sequence[Quantity], have: Sequence[Quantity]) -> bool:
    return all(_agrees(quantity, have) for quantity in wanted)


def has_attribution_word(text: str) -> bool:
    """Whether `text` holds `says`, `said`, `claims` or `according to` as whole words."""
    return _ATTRIBUTION.search(text) is not None


def _belongs(window: str, claimant: str, rules: HeadlineRules) -> bool:
    """Whether every name in `window` is (part of) the claimant, so no other speaker is in it."""
    return all(
        rules.matcher.mentions(claimant, name) or rules.matcher.same_entity(name, claimant)
        for name in capitalised_names(window, rules.stop_words)
    )


def _speaks_before(words: Sequence[str], claimant: str, rules: HeadlineRules) -> bool:
    """Whether the words just before the verb are the claimant ("..., Acme spokesperson says")."""
    for size in range(1, min(ATTRIBUTION_REACH, len(words)) + 1):
        window = " ".join(words[-size:])
        if rules.matcher.mentions(window, claimant):
            return _belongs(window, claimant, rules)
    return False


def _speaks_after(words: Sequence[str], claimant: str, rules: HeadlineRules) -> bool:
    """Whether the words just after the verb start with the claimant ("says Acme")."""
    rest = list(words)
    while rest and rest[0].casefold().strip(_TOKEN_EDGES) in _ARTICLES:
        rest.pop(0)
    for size in range(1, min(ATTRIBUTION_REACH, len(rest)) + 1):
        window = " ".join(rest[:size])
        if rules.matcher.mentions(window, claimant):
            # The claimant starts the window: dropping its first word loses it.
            starts = size == 1 or not rules.matcher.mentions(" ".join(rest[1:size]), claimant)
            return starts and _belongs(window, claimant, rules)
    return False


def attributed(text: str, claimant: str, rules: HeadlineRules) -> bool:
    """Whether `text` attributes a statement to `claimant`.

    The claimant must be the speaker whose attribution word governs the statement, so it must
    stand right beside that word (within `ATTRIBUTION_REACH` words, with no other name between):
    before `says`, `said` or `claims` ("..., Amazon says", "Amazon spokesperson says ..."), or
    after it when a comma or dash comes first ("..., says Amazon"), or after `according to`.
    The claimant named somewhere else in the text does not count, so "Amazon model beats rivals,
    Apple says" and "Acme model beats rivals, Beta says after Acme launch" are not attributed to
    Amazon or Acme.
    """
    for match in _ATTRIBUTION.finditer(text):
        before = text[: match.start()].split()
        after = text[match.end() :].split()
        if match.group().casefold() == "according to":
            if _speaks_after(after, claimant, rules):
                return True
            continue
        if _speaks_before(before, claimant, rules):
            return True
        if (
            before
            and before[-1].endswith(_PUNCTUATION_BREAKS)
            and _speaks_after(after, claimant, rules)
        ):
            return True
    return False


# ---- The seven checks -----------------------------------------------------------------------


def _first_word(headline: str) -> str:
    found = _FIRST_WORD.match(headline.translate(_APOSTROPHES))
    return found.group(1).casefold() if found else ""


def check_headline(
    headline: str,
    evidence: Sequence[str],
    facts: Sequence[Fact],
    rules: HeadlineRules,
    names: Iterable[str] = (),
) -> HeadlineVerdict:
    """Run all seven checks of TRD §7.8 on `headline`.

    `evidence` is the text of the story's evidence items; `facts` its labelled facts; `names`
    any extra entities found in the headline (for example by spaCy). Every failed check is
    reported, not only the first.
    """
    failed: list[int] = []
    details: list[str] = []

    def fail(number: int, detail: str) -> None:
        failed.append(number)
        details.append(f"{number} {CHECK_NAMES[number]}: {detail}")

    limits = rules.limits
    count = len(headline.split())
    if not limits.words.min <= count <= limits.words.max or len(headline) > limits.max_chars:
        fail(1, f"{count} words, {len(headline)} characters")
    if any(mark in headline for mark in _MARKS):
        fail(2, "a question or exclamation mark")
    folded = _fold(headline)
    hits = [word for word, pattern in rules.banned if pattern.search(folded)]
    if hits:
        fail(3, ", ".join(hits))
    unsupported = unsupported_terms(headline, evidence, rules, names)
    if unsupported:
        fail(4, ", ".join(unsupported))
    unconfirmed = unconfirmed_numbers(headline, facts)
    if unconfirmed:
        fail(5, ", ".join(unconfirmed))
    bare = [
        fact.text
        for fact in facts
        if fact.label == "claim"
        and fact.claimed_by is not None
        and states_claim(headline, fact, rules)
        and not attributed(headline, fact.claimed_by, rules)
    ]
    if bare:
        fail(6, "states a claim without attribution: " + "; ".join(bare))
    opener = _first_word(headline)
    if not opener or opener in rules.vague_openers:
        fail(7, f"starts with {opener!r}" if opener else "no opening word")
    return HeadlineVerdict(tuple(failed), tuple(details))


# ---- Cleaning -------------------------------------------------------------------------------


def _outlet_key(name: str) -> str:
    """A comparable outlet name: no `The` in front, no `News` behind."""
    key = normalise_name(name)
    key = key.removeprefix("the ").removesuffix(" news")
    return key.strip()


def clean_headline(raw: str, outlets: Iterable[str]) -> str:
    """`raw` with whitespace collapsed and any trailing outlet name removed.

    A feed headline often ends with the outlet ("Nepal raises toll to 312 - Reuters",
    "... | BBC News"). The last piece after a separator is removed when it is one of `outlets`
    (compared without case, punctuation, a leading `The` or a trailing `News`); this repeats for
    stacked suffixes. Nothing else is touched, and the text is never cut so that nothing is left.
    """
    text = " ".join(raw.split())
    known = {key for name in outlets if (key := _outlet_key(name))}
    while True:
        parts = _OUTLET_SEPARATOR.split(text)
        if len(parts) < 2 or _outlet_key(parts[-1]) not in known:
            return text
        kept = text[: text.rfind(parts[-1])].rstrip(_DASHES + " ")
        if not kept:
            return text
        text = kept
