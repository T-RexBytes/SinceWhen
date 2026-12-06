"""Agency copies found in downloaded article pages (TRD §7.2, FR-SRC-05, FR-BAR-01, FR-BAR-08).

Pure functions: no I/O, no clock, no network, no AI. Everything tunable comes from
`config/grouping.yaml` `agency_copies` (agency names with their owner groups, the zones where a
credit is looked for, the same-text measure and its threshold). The result is a `CopyEvidence`
(`independence.py`), which counting uses only to merge owner groups: it can lower an independent
count and never raise one.

**Signal 1, an agency credit for the whole report.** In the article text:

- a *dateline* at the start of a paragraph in the first `head_chars` characters:
  `PARIS (AFP) -`, `LONDON, Dec 6 (Reuters) -`, `Mumbai (Maharashtra) [India], Dec 6 (ANI):`;
- a *credit line* in the first `head_chars` or the last `tail_chars` characters: a whole line of at
  most `max_credit_line_chars` characters that is nothing but the credit: `By Reuters Staff`,
  `Associated Press`, `Source: AFP`, `PTI | December 6, 2026`, `- PTI`, `(AFP)`,
  `(FRANCE 24 with AFP)`, `(With Bloomberg and Reuters inputs)`.

A passing attribution inside the outlet's own reporting ("told Reuters", "Reuters reported",
"according to AFP", "Photo: Reuters", "The Associated Press contributed to this report") is never
a credit: a name must open a dateline or be the whole of a short line.

**Signal 2, substantially the same text.** Both pages must have at least `min_words` words. A
text's fingerprint is the set of its `shingle_words`-word sequences (case, punctuation and
spacing ignored). The *share* of two texts is the number of sequences they have in common divided
by the sequence count of the shorter one, so a trimmed reprint of a longer article still matches
fully; two texts are the same when the share is at least `same_text_containment`. Two outlets
that report one event independently share only quotes and names, a small fraction of the
sequences (at most 0.15 in the 2026-12-06 sample); a reprint with a new headline and lead shares
most of them.
"""

import re
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import combinations
from typing import Self

from pipeline.config import AgencyCopiesConfig
from pipeline.rules.independence import CopyEvidence

__all__ = [
    "AgencyRules",
    "credited_agencies",
    "find_copies",
    "same_text_share",
    "shingles",
]

_DASHES = r"\-\u2013\u2014"
_STAFF = r"(?:\s+(?:Staff|Staffers|News|Reporters?|Wire|Service|Newswire|Correspondents?|Desk))?"
_LEAD = (
    r"(?:(?:By|From|Source|Credit|Courtesy of|Courtesy|Reported by|Report by|Written by)"
    r"\s*:?\s*|[" + _DASHES + r"]{1,3}\s*)?(?:The\s+)?"
)
_DATE = (
    r"(?:Updated:?\s*|Published:?\s*|First published:?\s*)?"
    r"(?:[A-Z][a-z]{2,8}\.?\s+\d{1,2}(?:,?\s+\d{4})?|\d{1,2}\s+[A-Z][a-z]{2,8}(?:\s+\d{4})?)"
    r"[\w ,:.+()-]{0,30}"
)
_TRAIL = r"[\s.,;:|·•" + _DASHES + r"]*"
_PLACE = r"[A-Z][\w .,'\u2019()\[\]/-]{0,70}?"
_LEADING_WORDS = r"(?:[\w .&'\u2019-]{1,40}?\s+[Ww]ith\s+|[Ww]ith\s+)"


@dataclass(frozen=True)
class AgencyRules:
    """The compiled `agency_copies` config."""

    names: re.Pattern[str]  # any one agency name, whole words, case-sensitive
    group_of: Mapping[str, str]  # agency name -> owner group
    byline: re.Pattern[str]  # a whole line that is only a credit
    dateline: re.Pattern[str]  # a paragraph that opens with a dateline credit
    head_chars: int
    tail_chars: int
    max_line_chars: int
    shingle_words: int
    min_words: int
    containment: float

    @classmethod
    def from_config(
        cls, config: AgencyCopiesConfig, remap: Mapping[str, str] | None = None
    ) -> Self:
        """Compile `config`. `remap` sends a configured owner group to the group the registry in
        use now gives that agency (a wire whose sources merged into another owner group)."""
        group_of: dict[str, str] = {}
        for agency in config.agencies:
            group = (remap or {}).get(agency.owner_group, agency.owner_group)
            for name in agency.names:
                group_of[name] = group
        # Longest first, so "Thomson Reuters" is found before "Reuters".
        alternation = "|".join(re.escape(n) for n in sorted(group_of, key=lambda n: (-len(n), n)))
        name = rf"(?<!\w)(?:{alternation})(?!\w)"
        names = re.compile(name)
        listed = rf"{name}(?:\s*(?:,|/|&|and)\s*{name})*"
        inner = rf"(?:{_LEADING_WORDS})?{listed}(?:\s+(?:inputs|reports?|wires?|agencies))?"
        line = (
            rf"^(?:{_LEAD}{listed}{_STAFF}(?:\s*[|·•,{_DASHES}]\s*{_DATE})?{_TRAIL}"
            rf"|\(\s*(?:{_LEAD})?{inner}\s*\){_TRAIL})$"
        )
        dateline = rf"^(?:{_PLACE})?\(\s*{listed}\s*\)\s*[{_DASHES}:]"
        return cls(
            names=names,
            group_of=group_of,
            byline=re.compile(line),
            dateline=re.compile(dateline),
            head_chars=config.head_chars,
            tail_chars=config.tail_chars,
            max_line_chars=config.max_credit_line_chars,
            shingle_words=config.shingle_words,
            min_words=config.min_words,
            containment=config.same_text_containment,
        )


def credited_agencies(text: str, rules: AgencyRules) -> frozenset[str]:
    """Owner groups of the agencies credited for the whole report in `text` (signal 1)."""
    text = unicodedata.normalize("NFKC", text)
    found: set[str] = set()
    offset = 0
    for raw in text.split("\n"):
        start, offset = offset, offset + len(raw) + 1
        line = raw.strip()
        if not line:
            continue
        in_head = start < rules.head_chars
        in_tail = offset - 1 > len(text) - rules.tail_chars
        if not (in_head or in_tail):
            continue
        part: str | None = None
        if len(line) <= rules.max_line_chars and rules.byline.match(line):
            part = line
        elif in_head:
            dateline = rules.dateline.match(line)
            if dateline is not None:
                # The agency sits in the last brackets of the dateline, not in the place before.
                part = dateline.group(0).rsplit("(", 1)[-1]
        if part is not None:
            found.update(rules.group_of[m.group(0)] for m in rules.names.finditer(part))
    return frozenset(found)


_WORD = re.compile(r"\w+")


def _words(text: str) -> list[str]:
    return _WORD.findall(unicodedata.normalize("NFKC", text).casefold())


def shingles(text: str, rules: AgencyRules) -> frozenset[str] | None:
    """The fingerprint of `text` (signal 2), or None when it has fewer than `min_words` words."""
    words = _words(text)
    if len(words) < rules.min_words:
        return None
    k = rules.shingle_words
    return frozenset(" ".join(words[i : i + k]) for i in range(len(words) - k + 1))


def same_text_share(first: frozenset[str], second: frozenset[str]) -> float:
    """Shared sequences over the sequence count of the shorter text; 0 for an empty one."""
    smaller = min(len(first), len(second))
    if smaller == 0:
        return 0.0
    return len(first & second) / smaller


def find_copies(texts: Mapping[str, str], rules: AgencyRules) -> CopyEvidence:
    """What the article texts (item ID -> text) say about copies: credits and same-text pairs.

    Deterministic: it does not depend on the order of `texts`.
    """
    credits: dict[str, frozenset[str]] = {}
    prints: dict[str, frozenset[str]] = {}
    for item_id in sorted(texts):
        agencies = credited_agencies(texts[item_id], rules)
        if agencies:
            credits[item_id] = agencies
        fingerprint = shingles(texts[item_id], rules)
        if fingerprint is not None:
            prints[item_id] = fingerprint
    pairs = tuple(
        (first, second)
        for first, second in combinations(sorted(prints), 2)
        if same_text_share(prints[first], prints[second]) >= rules.containment
    )
    return CopyEvidence(credits, pairs)
