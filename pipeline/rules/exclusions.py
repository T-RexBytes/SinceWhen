"""Exclusion rules for opinion, clickbait and similar items (TRD §7.1, FR-SRC-04).

Pure functions: no I/O, no clock, no network, no AI. The patterns come from
`config/exclusions.yaml` (`ExclusionsConfig`), compiled once with `ExclusionRules.from_config`.

Signals (docs/blocks/a2-gatekeeper.md step 3):

- **Strong** (evidence items only): a URL path segment from `url_path_patterns`, or a feed
  category / section label containing a configured label as a whole word. Strong -> `drop`.
- **Weak** (every item): the headline ends with `?`, opens like a listicle, or contains a
  clickbait phrase. Exactly one weak signal -> `unsure` (the `gate_unsure` AI job decides);
  two or more -> `drop` (TRD §7.1: only a *single* weak signal is unsure).

Discovery items get the headline rules only; the opinion/analysis checks (URL and label) apply
to evidence items (a2-gatekeeper.md). An unsure item is kept only if the AI says `news`; if AI is
unavailable it is dropped (strict by default), see `final_drop_reason`.

Drop reasons: `url_pattern:/opinion/`, `label:opinion`, `headline_question`,
`headline_listicle`, `headline_clickbait:<phrase>`; several weak signals are joined with `+`;
an unsure item becomes `unsure_no_ai:<signal>` (AI unavailable) or `gate_unsure:<type>`.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal
from urllib.parse import unquote, urlsplit

from pipeline.config import ExclusionsConfig
from pipeline.schemas.common import SourceRole

Decision = Literal["keep", "unsure", "drop"]

# Characters stripped from the ends of a headline before the question and listicle checks, so
# that `Is it over?"`, `(Is it over?)` and `Is it over?!` still count as questions.
_EDGE = " \t\r\n\"'\u201c\u201d\u2018\u2019\u00ab\u00bb()[]{}"
_TRAILING = _EDGE + "!"
# Curly and other apostrophes become ', so a curly "won't" matches the configured phrase.
_APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'", "\u02bc": "'", "\u2032": "'"})


def _normalise_text(text: str) -> str:
    """Casefold, straighten curly apostrophes and collapse whitespace."""
    return " ".join(text.translate(_APOSTROPHES).casefold().split())


def _whole_phrase(phrase: str) -> re.Pattern[str]:
    """Match `phrase` (normalised) only where it is not part of a longer word."""
    return re.compile(r"(?<!\w)" + re.escape(_normalise_text(phrase)) + r"(?!\w)")


@dataclass(frozen=True)
class ExclusionRules:
    """`config/exclusions.yaml`, compiled for matching."""

    url_segments: tuple[str, ...]
    labels: tuple[tuple[str, re.Pattern[str]], ...]
    listicle_patterns: tuple[re.Pattern[str], ...]
    clickbait_phrases: tuple[tuple[str, re.Pattern[str]], ...]

    @classmethod
    def from_config(cls, config: ExclusionsConfig) -> "ExclusionRules":
        return cls(
            # The config validates each pattern as one path segment: "/opinion/" -> "opinion".
            url_segments=tuple(p.strip("/").casefold() for p in config.url_path_patterns),
            labels=tuple((label, _whole_phrase(label)) for label in config.labels),
            listicle_patterns=tuple(re.compile(p) for p in config.headline.listicle_patterns),
            clickbait_phrases=tuple(
                (phrase, _whole_phrase(phrase)) for phrase in config.headline.clickbait_phrases
            ),
        )


@dataclass(frozen=True)
class Verdict:
    """What the rules say about one item: the decision and every signal found."""

    decision: Decision
    strong: tuple[str, ...]
    weak: tuple[str, ...]

    @property
    def drop_reason(self) -> str | None:
        """The reason when the rules alone drop the item; None for `keep` and `unsure`."""
        if self.decision != "drop":
            return None
        if self.strong:
            return self.strong[0]
        return "+".join(self.weak)


def url_signals(url: str, rules: ExclusionRules) -> tuple[str, ...]:
    """Configured path segments present in the URL's path (not its host, query or fragment)."""
    path = unquote(urlsplit(url).path).casefold()
    segments = {segment for segment in path.split("/") if segment}
    return tuple(f"url_pattern:/{s}/" for s in rules.url_segments if s in segments)


def label_signals(labels: Sequence[str], rules: ExclusionRules) -> tuple[str, ...]:
    """Configured labels appearing as a whole word in any feed category or section label."""
    normalised = [_normalise_text(label) for label in labels]
    return tuple(
        f"label:{name}"
        for name, pattern in rules.labels
        if any(pattern.search(label) for label in normalised)
    )


def headline_signals(headline: str, rules: ExclusionRules) -> tuple[str, ...]:
    """Weak signals in the headline: question, listicle opener, clickbait phrases."""
    signals: list[str] = []
    if headline.rstrip(_TRAILING).endswith("?"):
        signals.append("headline_question")
    opener = headline.lstrip(_EDGE)
    if any(pattern.search(opener) for pattern in rules.listicle_patterns):
        signals.append("headline_listicle")
    text = _normalise_text(headline)
    signals.extend(
        f"headline_clickbait:{phrase}"
        for phrase, pattern in rules.clickbait_phrases
        if pattern.search(text)
    )
    return tuple(signals)


def classify(
    *,
    url: str,
    headline: str,
    labels: Sequence[str],
    role: SourceRole,
    rules: ExclusionRules,
) -> Verdict:
    """Apply TRD §7.1 to one item. Discovery items get the headline rules only."""
    strong: tuple[str, ...] = ()
    if role == "evidence":
        strong = url_signals(url, rules) + label_signals(labels, rules)
    weak = headline_signals(headline, rules)
    decision: Decision
    if strong or len(weak) >= 2:
        decision = "drop"
    elif weak:
        decision = "unsure"
    else:
        decision = "keep"
    return Verdict(decision=decision, strong=strong, weak=weak)


def final_drop_reason(verdict: Verdict, ai_type: str | None) -> str | None:
    """The item's final `drop_reason` (None = kept) once `gate_unsure` has run.

    `ai_type` is the `gate_unsure` type for an unsure item (PROMPTS.md §1), or None when AI is
    unavailable. Only `news` keeps an unsure item; no AI answer drops it (strict by default).
    The AI never overrides a rules drop and is ignored for items the rules keep.
    """
    if verdict.decision == "keep":
        return None
    if verdict.decision == "drop":
        return verdict.drop_reason
    if ai_type == "news":
        return None
    if ai_type is None:
        return f"unsure_no_ai:{verdict.weak[0]}"
    return f"gate_unsure:{ai_type}"
