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
it never splits inside a figure.
"""

import re

from pipeline.config import LimitsConfig

__all__ = [
    "check_brief",
    "check_bullets",
    "check_source_reason",
    "count_words",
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

_CLOSERS = "\"')]" + chr(0x201D) + chr(0x2019)
_OPENERS = "\"'([" + chr(0x201C) + chr(0x2018)
_END = re.compile(rf"[.!?]+[{re.escape(_CLOSERS)}]*\s+")
# What may start a sentence: an opening quote or bracket, then a capital or a digit.
_START = re.compile(rf"[{re.escape(_OPENERS)}]*[A-Z0-9]")
_LAST_WORD = re.compile(rf"([^\s{re.escape(_OPENERS)}]+)$")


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


def split_sentences(text: str) -> list[str]:
    """The sentences of `text`, whitespace collapsed, in order. Empty text has none."""
    text = " ".join(text.split())
    sentences: list[str] = []
    start = 0
    for match in _END.finditer(text):
        stop = match.end()
        if _START.match(text, stop) is None:
            continue
        if text[match.start()] == "." and _is_abbreviation(text[start : match.start()]):
            continue
        sentences.append(text[start:stop].strip())
        start = stop
    rest = text[start:].strip()
    if rest:
        sentences.append(rest)
    return sentences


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
        if len(split_sentences(bullet)) > rules.max_sentences:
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
