"""Headline checks: sharp, and never false (TRD §7.8, FR-CNT-02, FR-CNT-03).

Pure functions: no I/O, no clock, no network, no AI. Thresholds and word lists come from
`config/limits.yaml` (length) and `config/banned_words.yaml` (hype words, vague openers); names
are compared with `entities.EntityMatcher` and figures with `numbers.compare`. A headline passes
only if **all seven** checks hold (`check_headline` reports every check that fails):

1. 6 to 14 words and at most 90 characters;
2. no `?` or `!`;
3. no banned (loaded or hype) word or phrase;
4. every name and number appears in the story's evidence text;
5. every number matches a **confirmed** fact (a `claim` or `figures_differ` fact never makes a
   number printable in a headline);
6. a headline that states a `claim` fact carries an attribution (`says`, `said`, `claims`,
   `according to`) with the claimant named beside it (within three words);
7. it starts with a concrete subject, not a vague opener (`This`, `Here's`, `Why`, `How`, `What`).

**Strict readings** (each only ever rejects a headline, never accepts one more, so the bar stays
strict; a rejected candidate means the next candidate, or the drop path, never a looser text):

- *Names* are runs of capitalised words (`entities.capitalised_names`, with the `stop_words` of
  `config/aliases.yaml`) plus any names the caller passes (for example spaCy entities). A
  Title Case headline reads as one long name, which the evidence must contain whole.
- *Numbers* are the figures `numbers.py` reads, every number word (`two`, `first`, `half`,
  `doubling`) and every bare digit token it cannot read (`1,5`). Number words and unread digits
  can never match a confirmed fact (the label rules turn any fact holding one into a `claim`),
  so a headline with one fails check 5. A token that mixes letters and digits (`GPT-5`, `H100`,
  `Q3`) is a name: check 4 only. Years are figures too (`2026` needs a confirmed fact).
- *A headline states a fact* (`states_fact`) when it mentions every entity of the fact and holds
  an agreeing figure for every figure in it. A fact with no entities and no figures is stated
  when the headline holds all its words of four letters or more. A claim with a common entity
  can therefore make a headline need an attribution it would not strictly need; that costs a
  candidate, never accuracy.
- With no facts at all (no AI extraction), no number can pass check 5 and no claim is known, so
  check 6 cannot fire. The caller must say so when it matters (the plain fallback does not
  weaken any check for it).
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Self

from pipeline.config import AliasesConfig, BannedWordsConfig, HeadlineLimits
from pipeline.rules.entities import EntityMatcher, capitalised_names, normalise_name
from pipeline.rules.matchback import normalise_for_match
from pipeline.rules.numbers import (
    Comparison,
    Quantity,
    compare,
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
    "attributed",
    "check_headline",
    "clean_headline",
    "figures",
    "has_attribution_word",
    "states_fact",
    "unconfirmed_numbers",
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


def figures(text: str) -> Figures:
    """The figures in `text`, read the same way `rules/facts.py` reads them."""
    folded = normalise_for_match(text).casefold()
    unread = {folded[start:end] for start, end in word_figure_spans(folded)}
    codes: set[str] = set()
    for match in _DIGIT_TOKEN.finditer(folded):
        token = match.group().strip(_TOKEN_EDGES)
        if not any(ch.isdigit() for ch in token) or find_quantities(token):
            continue
        (codes if any(ch.isalpha() for ch in token) else unread).add(token)
    return Figures(tuple(find_quantities(folded)), frozenset(unread), frozenset(codes))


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


def unconfirmed_numbers(text: str, facts: Sequence[Fact]) -> tuple[str, ...]:
    """Numbers in `text` that no confirmed fact holds (check 5)."""
    confirmed = [fact for fact in facts if fact.label == "confirmed"]
    held = [figures(fact.text) for fact in confirmed]
    quantities = [quantity for item in held for quantity in item.quantities]
    wanted = figures(text)
    missing: list[str] = []
    for quantity in wanted.quantities:
        if _agrees(quantity, quantities):
            continue
        if any(
            quantity.value is not None
            and fact.value == quantity.value
            and fact.unit == quantity.unit
            for fact in confirmed
        ):
            continue
        missing.append(_label(quantity))
    for token in sorted(wanted.unread):
        if not any(token in item.unread for item in held):
            missing.append(token)
    return tuple(missing)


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


def _agrees_all(wanted: Sequence[Quantity], have: Sequence[Quantity]) -> bool:
    return all(_agrees(quantity, have) for quantity in wanted)


def has_attribution_word(text: str) -> bool:
    """Whether `text` holds `says`, `said`, `claims` or `according to` as whole words."""
    return _ATTRIBUTION.search(text) is not None


def attributed(text: str, claimant: str, rules: HeadlineRules) -> bool:
    """Whether `text` attributes a statement to `claimant`.

    An attribution word (`says`, `said`, `claims`, `according to`) must have the claimant within
    `ATTRIBUTION_REACH` words of it, on either side ("..., Amazon says", "Amazon says ...",
    "according to Amazon"). The claimant named somewhere else in the text does not count, so
    "Amazon model beats rivals, Apple says" is not attributed to Amazon.
    """
    for match in _ATTRIBUTION.finditer(text):
        before = text[: match.start()].split()[-ATTRIBUTION_REACH:]
        after = text[match.end() :].split()[:ATTRIBUTION_REACH]
        if rules.matcher.mentions(" ".join((*before, match.group(), *after)), claimant):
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
        and states_fact(headline, fact, rules)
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
