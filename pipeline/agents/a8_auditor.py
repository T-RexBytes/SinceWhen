"""A8 Auditor: rule checks, AI review, rewrite or fallback (docs/blocks/a8-auditor.md).

**This file holds the plain fallback writer only (T-M1-16).** The rule checks on an AI draft and
the AI second review are T-M2-10.

## Plain fallback (`write_plain`)

Builds a story's text from the evidence items' own words, with no AI wording and nothing
invented. It is bar-adjacent: it must never state anything the evidence does not say.

- **Headline.** The candidates are the headlines of the story's evidence items, tier 1 first
  (then tier 2, then the earliest), each cleaned of a trailing outlet name ("... - Reuters").
  The first candidate that passes all seven checks of TRD §7.8 (`rules/headlines.py`) is used.
  A claim in it already carries the source's own attribution, because check 6 rejects a
  candidate that states a `claim` fact without one. The headline is never cut or reworded.
- **Bullets.** Three sentences taken whole from the evidence text, or the text of confirmed
  facts, ranked by word overlap with the event (the A3 event hint and the headline). They come
  from at least two different sources when the evidence allows it. A sentence is used only if it
  is a complete sentence, one sentence of at most 140 characters, has no `?`, `!` or banned
  word, does not repeat the headline or another bullet, does not open with a pronoun or a
  connective (it would need the sentence before it), carries every number of a confirmed fact
  only, states no `claim` fact without the source's attribution and the claimant's name, and
  states no value of a `figures_differ` fact. Nothing is shortened or joined.
- **Brief.** Unless the story is a card only (`card_only`), *what* is the lead sentences of the
  best source, taken while each passes the same sentence checks, and *why* is left out. A brief
  without a *why* is the short brief of TRD §4.5 (30 to 60 words, from `limits.yaml`); a source
  with too little text gives no brief (`brief = None`, a card) rather than invented text.
- **Source lines.** "Report from {outlet}" for every evidence source.
- `written_by = plain`.

## When nothing passes

If no candidate headline passes, or fewer than three bullets pass, the story has no plain text
and the result says why (`FallbackResult.text is None`): the caller drops it (a8-auditor.md
"plain fallback fails rules -> drop", logged). The bar does not move: this never prints a story
with weaker text. A Forming story at quality level 1 and above is a card (`card_only`): the
same headline and bullets, with no brief (TRD §6.6).

## Facts

With no facts (the AI is off, so A4 extracted none), no number can pass the headline's check 5
and no claim is known. Headlines and sentences with numbers are then rejected, and the rest
are the sources' own unlabelled statements; the evidence still comes from the independent
sources that put the story over the bar.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

from pipeline.agents.a4_verifier import VerifiedCandidate
from pipeline.config import Config, LimitsConfig
from pipeline.rules.entities import normalise_name
from pipeline.rules.headlines import (
    HeadlineRules,
    attributed,
    check_headline,
    clean_headline,
    states_fact,
    unconfirmed_numbers,
    unsupported_terms,
)
from pipeline.rules.text_limits import (
    check_brief,
    check_bullets,
    check_source_reason,
    count_words,
    split_sentences,
)
from pipeline.schemas import Item, Registry, Source
from pipeline.schemas.story import Brief, Fact, SourceRef

__all__ = ["FallbackResult", "FallbackRules", "PlainText", "write_plain"]

_NO_TIER = 99  # sorts after tier 1 and 2
_WORDS = re.compile(r"[^\W\d_]{3,}")
_CLOSERS = "\"')]" + chr(0x201D) + chr(0x2019)
_OPENERS = "\"'([" + chr(0x201C) + chr(0x2018)
_TERMINATED = re.compile(rf"[.!?][{re.escape(_CLOSERS)}]*$")
_CUT = ("..", chr(0x2026))  # a sentence that ends like this was cut short
# A sentence that starts with one of these leans on the sentence before it.
_LEANS = frozenset(
    {
        "he",
        "she",
        "it",
        "they",
        "this",
        "that",
        "these",
        "those",
        "his",
        "her",
        "its",
        "their",
        "but",
        "however",
        "and",
        "also",
        "meanwhile",
        "then",
        "yet",
        "still",
        "so",
    }
)
_REASON_FALLBACK = "Source report"


@dataclass(frozen=True)
class FallbackRules:
    """The rules the fallback applies, built once from the config."""

    headlines: HeadlineRules
    limits: LimitsConfig

    @classmethod
    def from_config(cls, config: Config) -> "FallbackRules":
        return cls(
            HeadlineRules.from_config(config.banned_words, config.limits.headline, config.aliases),
            config.limits,
        )


@dataclass(frozen=True, slots=True)
class PlainText:
    """A story's plain text. `headline_item_id` is the evidence item the headline came from."""

    headline: str
    bullets: tuple[str, ...]
    brief: Brief | None
    sources: tuple[SourceRef, ...]
    headline_item_id: str
    written_by: Literal["plain"] = "plain"


@dataclass(frozen=True, slots=True)
class FallbackResult:
    """Plain text, or `text = None` with the reasons nothing could be written (drop the story)."""

    text: PlainText | None
    reasons: tuple[str, ...] = ()

    @property
    def dropped(self) -> bool:
        return self.text is None


@dataclass(frozen=True)
class _Evidence:
    """One evidence item with the text its sentences come from and the text it is checked on."""

    item: Item
    source: Source
    body: str
    full: str

    @property
    def order(self) -> tuple[int, str, str]:
        return (self.source.tier or _NO_TIER, self.item.published_at.isoformat(), self.item.id)


@dataclass(frozen=True)
class _Pool:
    """A candidate bullet: where it came from and how well it matches the event."""

    text: str
    origin: str
    overlap: float
    order: tuple[int, str, str, int]


def _evidence(
    candidate: VerifiedCandidate, items: Iterable[Item], registry: Registry
) -> list[_Evidence]:
    """The story's kept evidence items of registered evidence sources, in priority order."""
    sources = {source.id: source for source in registry.sources}
    wanted = set(candidate.item_ids)
    found: list[_Evidence] = []
    for item in items:
        source = sources.get(item.source_id)
        if (
            item.id not in wanted
            or not item.kept
            or item.role != "evidence"
            or source is None
            or source.role != "evidence"
        ):
            continue
        article = candidate.texts.get(item.id)
        article_text = article.text if article is not None and article.origin == "article" else ""
        found.append(
            _Evidence(
                item=item,
                source=source,
                body=article_text or item.excerpt,
                full="\n".join(
                    part for part in (item.headline, item.excerpt, article_text) if part
                ),
            )
        )
    return sorted(found, key=lambda evidence: evidence.order)


def _tokens(text: str) -> set[str]:
    return set(_WORDS.findall(text.casefold()))


def _overlap(text: str, event: set[str]) -> float:
    """Jaccard overlap of the words of `text` and the event."""
    words = _tokens(text)
    union = words | event
    return len(words & event) / len(union) if union else 0.0


def _same_words(a: str, b: str) -> bool:
    """Whether one text holds the other's words (case and punctuation aside)."""
    x, y = normalise_name(a), normalise_name(b)
    return bool(x) and bool(y) and (x in y or y in x)


# ---- Sentence rules -------------------------------------------------------------------------


@dataclass(frozen=True)
class _Judge:
    """What a sentence must satisfy to be printed as a bullet or in the brief."""

    rules: FallbackRules
    facts: tuple[Fact, ...]

    def problem(self, sentence: str, *, evidence: Sequence[str] | None = None) -> str | None:
        """Why `sentence` cannot be used, or `None`. `evidence` is given for text that is not
        a verbatim sentence of a source (a fact's text), which must be checked against it."""
        rules = self.rules.headlines
        opener = re.match(r"[^\w]*([\w']+)", sentence)
        first = sentence.lstrip(_OPENERS)[:1]
        if not _TERMINATED.search(sentence) or sentence.rstrip(_CLOSERS).endswith(_CUT):
            return "incomplete"
        if "?" in sentence or "!" in sentence:
            return "mark"
        if not (first.isupper() or first.isdigit()):
            return "fragment"
        if opener is not None and opener.group(1).casefold() in _LEANS:
            return "leans_on_context"
        folded = " ".join(sentence.casefold().split())
        if any(pattern.search(folded) for _, pattern in rules.banned):
            return "banned_word"
        if evidence is not None and unsupported_terms(sentence, evidence, rules):
            return "unsupported"
        if unconfirmed_numbers(sentence, self.facts):
            return "unconfirmed_number"
        for fact in self.facts:
            if fact.label == "figures_differ" and states_fact(sentence, fact, rules):
                return "figures_differ"
            if (
                fact.label == "claim"
                and fact.claimed_by is not None
                and states_fact(sentence, fact, rules)
                and not attributed(sentence, fact.claimed_by, rules)
            ):
                return "unattributed_claim"
        return None


# ---- The writer -----------------------------------------------------------------------------


def _headline(
    evidence: Sequence[_Evidence],
    candidate: VerifiedCandidate,
    registry: Registry,
    rules: FallbackRules,
) -> tuple[tuple[str, str] | None, list[int]]:
    """The first candidate headline that passes all seven checks, with its item ID.

    Without one, the numbers of the checks the candidates failed.
    """
    outlets = [source.name for source in registry.sources]
    texts = [entry.full for entry in evidence]
    failed: set[int] = set()
    seen: set[str] = set()
    for entry in evidence:
        headline = clean_headline(entry.item.headline, outlets)
        if headline.casefold() in seen:
            continue
        seen.add(headline.casefold())
        verdict = check_headline(headline, texts, candidate.facts, rules.headlines)
        if verdict.passed:
            return (headline, entry.item.id), []
        failed.update(verdict.failed)
    return None, sorted(failed)


def _bullets(
    evidence: Sequence[_Evidence],
    candidate: VerifiedCandidate,
    headline: str,
    judge: _Judge,
) -> list[_Pool]:
    """Up to `bullets.count` bullets, best first, from at least two sources where possible."""
    limits = judge.rules.limits
    one = _one(limits)
    event = _tokens(f"{candidate.event_hint} {headline}")
    texts = [source.full for source in evidence]
    titles = [source.item.headline for source in evidence]
    pool: list[_Pool] = []
    for source in evidence:
        for index, sentence in enumerate(split_sentences(source.body)):
            if check_bullets([sentence], one) or judge.problem(sentence) is not None:
                continue
            pool.append(
                _Pool(sentence, source.item.id, _overlap(sentence, event), (*source.order, index))
            )
    for index, fact in enumerate(candidate.facts):
        text = fact.text.strip()
        if (
            fact.label == "confirmed"
            and not check_bullets([text], one)
            and judge.problem(_terminated(text), evidence=texts) is None
        ):
            pool.append(
                _Pool(_terminated(text), "facts", _overlap(text, event), (0, "", "", index))
            )
    pool.sort(key=lambda entry: (-entry.overlap, entry.order))
    wanted = limits.bullets.count
    chosen: list[_Pool] = []
    for entry in pool:
        if _same_words(entry.text, headline) or any(_same_words(entry.text, t) for t in titles):
            continue
        if any(_same_words(entry.text, other.text) for other in chosen):
            continue
        chosen.append(entry)
        if len(chosen) == wanted:
            break
    if len(chosen) == wanted and len({entry.origin for entry in chosen}) == 1:
        # Prefer a second source over a third sentence from the same one.
        keep = chosen[: wanted - 1]
        other = next(
            (
                entry
                for entry in pool
                if entry.origin != chosen[0].origin
                and not _same_words(entry.text, headline)
                and not any(_same_words(entry.text, t) for t in titles)
                and not any(_same_words(entry.text, kept.text) for kept in keep)
            ),
            None,
        )
        if other is not None:
            chosen = sorted([*keep, other], key=lambda entry: (-entry.overlap, entry.order))
    return chosen


def _one(limits: LimitsConfig) -> LimitsConfig:
    """`limits` with one bullet expected, so a single sentence can be checked on its own."""
    return limits.model_copy(update={"bullets": limits.bullets.model_copy(update={"count": 1})})


def _terminated(text: str) -> str:
    return text if _TERMINATED.search(text) else f"{text}."


def _brief_what(evidence: Sequence[_Evidence], judge: _Judge, limits: LimitsConfig) -> str | None:
    """The lead sentences of the best source that give a short brief's *what*, or `None`."""
    words = limits.short_brief.what
    for entry in evidence:
        taken: list[str] = []
        total = 0
        for sentence in split_sentences(entry.body):
            size = count_words(sentence)
            if judge.problem(sentence) is not None or total + size > words.max:
                break
            taken.append(sentence)
            total += size
        what = " ".join(taken)
        if what and not check_brief(what, None, limits, short=True):
            return what
    return None


def _source_ref(entry: _Evidence, limits: LimitsConfig) -> SourceRef:
    reason = f"Report from {entry.source.name}"
    if check_source_reason(reason, limits):
        reason = _REASON_FALLBACK
    return SourceRef(
        outlet=entry.source.name,
        url=entry.item.url,
        title=entry.item.headline,
        published_at=entry.item.published_at,
        why=reason,
        item_id=entry.item.id,
    )


def write_plain(
    candidate: VerifiedCandidate,
    items: Iterable[Item],
    registry: Registry,
    rules: FallbackRules,
    *,
    card_only: bool = False,
) -> FallbackResult:
    """Write a story's plain text from its evidence items (see the module notes).

    `items` are the edition's items (those of `candidate.item_ids` are used), `registry` names
    the outlets and tiers, and `candidate.facts` and `candidate.texts` (A4's output) give the
    labelled facts and the article text. `card_only` writes no brief (a Forming card).
    """
    evidence = _evidence(candidate, items, registry)
    if not evidence:
        return FallbackResult(None, ("no_evidence: the story has no usable evidence item",))
    found, failed = _headline(evidence, candidate, registry, rules)
    if found is None:
        return FallbackResult(None, (f"headline: every candidate failed checks {failed}",))
    return _finish(candidate, evidence, found, rules, card_only)


def _finish(
    candidate: VerifiedCandidate,
    evidence: Sequence[_Evidence],
    found: tuple[str, str],
    rules: FallbackRules,
    card_only: bool,
) -> FallbackResult:
    headline, headline_item = found
    judge = _Judge(rules, candidate.facts)
    chosen = _bullets(evidence, candidate, headline, judge)
    bullets = tuple(entry.text for entry in chosen)
    if len(bullets) != rules.limits.bullets.count or check_bullets(bullets, rules.limits):
        return FallbackResult(
            None, (f"bullets: {len(bullets)} of {rules.limits.bullets.count} sentences pass",)
        )
    what = None if card_only else _brief_what(evidence, judge, rules.limits)
    brief = None
    if what is not None:
        brief = _brief(what, (headline, *bullets), candidate.facts, rules)
    sources = tuple(_source_ref(entry, rules.limits) for entry in evidence)
    return FallbackResult(PlainText(headline, bullets, brief, sources, headline_item))


def _brief(what: str, shown: Sequence[str], facts: Sequence[Fact], rules: FallbackRules) -> Brief:
    """A short brief: `what`, no `why`, and the facts the shown text states."""
    text = " ".join((*shown, what))
    stated = [fact for fact in facts if states_fact(text, fact, rules.headlines)]
    return Brief(
        what=what,
        why=None,
        numbers=[fact.id for fact in stated if fact.value is not None or fact.values],
        confirmed=[fact.id for fact in stated if fact.label == "confirmed"],
        claimed=[fact.id for fact in stated if fact.label == "claim"],
    )
