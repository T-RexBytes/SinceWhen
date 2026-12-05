"""Match a quoted fact back to its source text (FR-BAR-07, a4-verifier.md Part 2 step 4).

Bar-critical. Pure functions: no I/O, no clock, no network, no AI. The AI proposes a fact with
the exact words of the source that state it (`extract_facts`, PROMPTS.md §3); this module decides
whether those words are really in that source's text. A quote that is not found is removed, and a
fact left with no quote is discarded, so nothing a model invented can be printed.

**Normalisation** (both sides alike): Unicode NFC; typographic single and double quotes become
`'` and `"`; every run of whitespace (line breaks and non-breaking spaces included) becomes one
space. Nothing else is loosened: case, dashes, spelling and word order must match.

**Whole words and whole figures.** A quote must not start or end in the middle of a word or a
figure, or "40 billion" would be found in "140 billion", "1.2" in "1.25" and "5%" in "15%":

- an edge that is a letter or digit must not touch another letter or digit in the text;
- an edge that is a digit must also not be joined to another digit by `.`, `,`, `-`, the minus
  sign, `/` or `:` ("0.5", "1,200", "3-5", "10/12", "9:30"), so "5 billion" is not found in
  "0.5 billion";
- an edge must not fall inside a figure recognised by the number rules, including prefixes,
  signs, magnitudes and ranges.

Every check can only reject a quote, never accept one, so the bar stays strict.
"""

import unicodedata
from collections.abc import Iterable

from pipeline.rules.entities import EntityMatcher, capitalised_names
from pipeline.rules.numbers import figure_spans, word_figure_spans

__all__ = ["normalise_for_match", "quote_in_text", "unsupported_names"]

# Typographic quotes by code point (numbers, so no look-alike character is in this file): the
# curly single quotes, the modifier apostrophe and the prime become `'`; the curly double quotes
# and the double prime become `"`.
_SINGLE = (0x2018, 0x2019, 0x201A, 0x201B, 0x02BC, 0x2032)
_DOUBLE = (0x201C, 0x201D, 0x201E, 0x201F, 0x2033)
_QUOTE_MAP = {**dict.fromkeys(_SINGLE, "'"), **dict.fromkeys(_DOUBLE, '"')}
# Characters that join digits: punctuation, minus sign, en dash and em dash.
_JOINERS = frozenset(".,-/:\u2212\u2013\u2014")
_SIGNS = frozenset("+-\u2212")


def normalise_for_match(text: str) -> str:
    """`text` as quotes are compared: NFC, straight quotes, single spaces (module doc)."""
    return " ".join(unicodedata.normalize("NFC", text).translate(_QUOTE_MAP).split())


def _starts_cleanly(text: str, start: int) -> bool:
    if start == 0 or not text[start].isalnum():
        return True
    before = text[start - 1]
    if before.isalnum():
        return False
    return not (
        text[start].isdigit() and before in _JOINERS and start >= 2 and text[start - 2].isdigit()
    )


def _ends_cleanly(text: str, end: int) -> bool:
    """`end` is the index just after the match."""
    if end >= len(text) or not text[end - 1].isalnum():
        return True
    after = text[end]
    if after.isalnum():
        return False
    return not (
        text[end - 1].isdigit()
        and after in _JOINERS
        and end + 1 < len(text)
        and text[end + 1].isdigit()
    )


def _splits_figure(text: str, start: int, end: int, spans: Iterable[tuple[int, int]]) -> bool:
    for left, right in spans:
        # Include attached symbols even when the number parser cannot represent the notation
        # (e.g. +$5, or a currency symbol before the sign).
        while left and (text[left - 1] in _SIGNS or unicodedata.category(text[left - 1]) == "Sc"):
            left -= 1
        if left < start < right or left < end < right:
            return True
    return False


def quote_in_text(quote: str, texts: Iterable[str]) -> bool:
    """Whether `quote` appears whole in any one of `texts` (module doc).

    Each text is searched on its own: a quote never matches across the boundary between two
    texts. An empty quote (after normalising) never matches.
    """
    wanted = normalise_for_match(quote)
    if not wanted:
        return False
    for text in texts:
        haystack = normalise_for_match(text)
        position = haystack.find(wanted)
        spans = None
        while position != -1:
            end = position + len(wanted)
            if _starts_cleanly(haystack, position) and _ends_cleanly(haystack, end):
                if spans is None:
                    spans = (*figure_spans(haystack), *word_figure_spans(haystack))
                if not _splits_figure(haystack, position, end, spans):
                    return True
            position = haystack.find(wanted, position + 1)
    return False


def unsupported_names(
    text: str,
    quotes: Iterable[str],
    matcher: EntityMatcher,
    stop_words: Iterable[str] = (),
) -> tuple[str, ...]:
    """Names in a fact's `text` that none of its matched `quotes` mentions.

    The AI's own `entities` list proves nothing about the sentence it wrote, so every capitalised
    name in the text itself (`entities.capitalised_names`, aliases count) must be in at least one
    matched quote, or the fact says something no source did ("after buying Globex"). A fact with
    any such name is discarded. This check can only discard.
    """
    quoted = list(quotes)
    return tuple(
        name
        for name in capitalised_names(text, stop_words)
        if not any(matcher.mentions(quote, name) for quote in quoted)
    )
