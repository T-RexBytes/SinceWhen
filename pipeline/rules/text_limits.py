"""Bullet, brief and source-reason limits (TRD §7.9, FR-CNT-01, FR-CNT-03, FR-CNT-04).

Pure functions: no I/O, no clock, no network, no AI. Every number comes from
`config/limits.yaml` (`LimitsConfig`), never from this file. Each check returns a tuple of
problem codes; an empty tuple means the text is within its limits:

- `bullets.count`, `bullets[i].empty`, `bullets[i].sentences`, `bullets[i].chars`;
- `what.words`, `why.words`, `why.present` (a full brief needs a Why), `why.absent` (a short
  brief has none);
- `source_reason.chars`.

**Sentences** are counted with `split_sentences`, a deliberately simple splitter: a sentence ends
at `.`, `!` or `?` (with any closing quotes or brackets) followed by a space and a capital letter,
a digit or an opening quote. A full stop after a known abbreviation (`Dr.`, `Inc.`, `U.S.`) or a
single capital letter (an initial) does not end one, and neither does a full stop inside a number
(`1.2`). It can undercount when an abbreviation ends a sentence ("... in the U.S. The firm ...");
it never splits inside a figure. `has_ambiguous_boundary` flags exactly that case (a capital
letter or a digit after an abbreviation that is not a title, an initial or a month before a
date), and `check_bullets` rejects such a bullet as `bullets[i].sentences`, because its
sentences cannot be counted with certainty.
"""

import re

from pipeline.config import LimitsConfig

__all__ = [
    "check_brief",
    "check_bullets",
    "check_source_reason",
    "count_words",
    "has_ambiguous_boundary",
    "split_paragraph_sentences",
    "split_sentences",
]

# Words whose full stop does not end a sentence. Lower case, without the final stop.
_ABBREVIATIONS = frozenset(
    {
        "mr",
        "mrs",
        "ms",
        "dr",
        "prof",
        "sr",
        "jr",
        "st",
        "mt",
        "gen",
        "col",
        "lt",
        "sgt",
        "capt",
        "cmdr",
        "gov",
        "sen",
        "rep",
        "hon",
        "rev",
        "inc",
        "ltd",
        "co",
        "corp",
        "plc",
        "vs",
        "etc",
        "approx",
        "dept",
        "u.s",
        "u.k",
        "u.n",
        "e.u",
        "e.g",
        "i.e",
        "a.m",
        "p.m",
        "jan",
        "feb",
        "mar",
        "apr",
        "jun",
        "jul",
        "aug",
        "sep",
        "sept",
        "oct",
        "nov",
        "dec",
    }
)

# Abbreviations that are always followed by a name, so they never end a sentence.
_TITLES = frozenset(
    [
        "mr",
        "mrs",
        "ms",
        "dr",
        "prof",
        "st",
        "mt",
        "gen",
        "col",
        "lt",
        "sgt",
        "capt",
        "cmdr",
        "gov",
        "sen",
        "rep",
        "hon",
        "rev",
        "vs",
    ]
)
_MONTHS = frozenset(
    ["jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"]
)
_CLOSERS = "\"')]" + chr(0x201D) + chr(0x2019)
_OPENERS = "\"'([" + chr(0x201C) + chr(0x2018)
_END = re.compile(rf"[.!?]+[{re.escape(_CLOSERS)}]*\s+")
# What may start a sentence: an opening quote or bracket, then a capital or a digit.
_START = re.compile(rf"[{re.escape(_OPENERS)}]*[A-Z0-9]")
_ENDS = re.compile(rf"[.!?][{re.escape(_CLOSERS)}]*$")
_LAST_WORD = re.compile(rf"([^\s{re.escape(_OPENERS)}]+)$")


def _may_end_a_sentence(before: str, after: str) -> bool:
    """Whether the abbreviation that ends `before` could also end a sentence before `after`.

    Titles and initials ("Dr. Rao", "J. Smith") always have a name after them. A month before a
    digit ("Jan. 5") is a date. Anything else followed by a capital letter or an opening quote
    (or a digit, except after a month) is a possible new sentence.
    """
    found = _LAST_WORD.search(before)
    word = found.group(1).rstrip(".").lower() if found else ""
    if word in _TITLES or (len(word) == 1 and word.isalpha()):
        return False
    return not (word in _MONTHS and after.lstrip(_OPENERS)[:1].isdigit())


def _is_abbreviation(before: str) -> bool:
    """Whether the text before a full stop ends in an abbreviation or an initial."""
    found = _LAST_WORD.search(before)
    if found is None:
        return False
    word = found.group(1).rstrip(".").lower()
    if word in _ABBREVIATIONS:
        return True
    # A single letter is an initial ("J. Smith"); a dotted run such as "u.s" is listed above.
    return len(word) == 1 and word.isalpha()


def _split(text: str) -> tuple[list[str], bool]:
    """The sentences of `text`, and whether an abbreviation may have hidden a boundary."""
    text = " ".join(text.split())
    sentences: list[str] = []
    ambiguous = False
    start = 0
    for match in _END.finditer(text):
        stop = match.end()
        if _START.match(text, stop) is None:
            continue
        if text[match.start()] == "." and _is_abbreviation(text[start : match.start()]):
            ambiguous = ambiguous or _may_end_a_sentence(text[start : match.start()], text[stop:])
            continue
        sentences.append(text[start:stop].strip())
        start = stop
    rest = text[start:].strip()
    if rest:
        sentences.append(rest)
    return sentences, ambiguous


def split_sentences(text: str) -> list[str]:
    """The sentences of `text`, whitespace collapsed, in order. Empty text has none."""
    return _split(text)[0]


def split_paragraph_sentences(text: str) -> list[str]:
    """The sentences of article `text`, where every line is a paragraph.

    A paragraph break is a hard sentence boundary: the end of one paragraph never joins the
    start of the next. A paragraph that does not end with `.`, `!` or `?` (a heading, a
    caption, a byline, a cut excerpt) loses its last piece: a heading alone gives no sentence,
    and "Why the warning comes now" never glues to the paragraph under it.
    """
    sentences: list[str] = []
    for line in text.splitlines():
        found = split_sentences(line)
        if found and not _ENDS.search(found[-1]):
            found.pop()
        sentences.extend(found)
    return sentences


def has_ambiguous_boundary(text: str) -> bool:
    """Whether a capital letter follows an abbreviation that could end a sentence.

    "The firm moved to the U.S. The board approved." has two sentences, but `split_sentences`
    keeps it whole, because "U.S. Treasury" does not end one. Such a text cannot be counted
    with certainty, so a bullet that has one is rejected (`check_bullets`).
    """
    return _split(text)[1]


def count_words(text: str) -> int:
    """Words as whitespace-separated pieces (`open-weight` is one word)."""
    return len(text.split())


def check_bullets(bullets: list[str] | tuple[str, ...], limits: LimitsConfig) -> tuple[str, ...]:
    """Exactly `bullets.count` bullets, each within `max_sentences` and `max_chars`."""
    rules = limits.bullets
    problems: list[str] = []
    if len(bullets) != rules.count:
        problems.append("bullets.count")
    for index, bullet in enumerate(bullets):
        if not bullet.strip():
            problems.append(f"bullets[{index}].empty")
            continue
        sentences, ambiguous = _split(bullet)
        if len(sentences) > rules.max_sentences or ambiguous:
            problems.append(f"bullets[{index}].sentences")
        if len(bullet) > rules.max_chars:
            problems.append(f"bullets[{index}].chars")
    return tuple(problems)


def check_brief(
    what: str, why: str | None, limits: LimitsConfig, *, short: bool = False
) -> tuple[str, ...]:
    """A full brief (What and Why) or a short brief (quality level 2: a shorter What, no Why)."""
    problems: list[str] = []
    what_range = limits.short_brief.what if short else limits.brief.what
    if not what_range.min <= count_words(what) <= what_range.max:
        problems.append("what.words")
    if short:
        if why is not None:
            problems.append("why.absent")
    elif why is None:
        problems.append("why.present")
    elif not limits.brief.why.min <= count_words(why) <= limits.brief.why.max:
        problems.append("why.words")
    return tuple(problems)


def check_source_reason(reason: str, limits: LimitsConfig) -> tuple[str, ...]:
    """A source line (`sources[].why`): not empty, at most `source_reason_max_chars`."""
    if not reason.strip() or len(reason) > limits.source_reason_max_chars:
        return ("source_reason.chars",)
    return ()
