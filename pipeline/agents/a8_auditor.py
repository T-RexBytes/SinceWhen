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
  candidate that states a `claim` fact (with or without naming the claimant) without one.
  The headline is never cut or reworded. **Owner decision 2026-12-06:** when no fact was
  extracted (the AI is off), a headline that fails only check 5 also passes if every number in
  it is stated, for the same thing, by evidence items of two independent owner groups and no
  item gives another figure for it (`headlines.number_support`, A4's independence counting).
  Bullets and the brief never use this path.
- **Bullets.** Three sentences taken verbatim from the evidence text (whitespace collapsed,
  nothing else touched). Each line of an article is a paragraph (a heading with no closing
  punctuation gives no sentence, and nothing glues to the next paragraph) and only its first
  `bullets.eligible_sentences` sentences are eligible. They are ranked by position in the
  article, then by word overlap with the event (the A3 event hint and the headline).
  **A fact's own text is never a bullet**: it is AI-written and the rules check only its
  names and numbers, so a confirmed "Acme cancelled the expansion" over two reports
  that say "delayed" must not be printed. Facts only decide which source sentences are
  allowed. The bullets come from at least two outlets (owner groups, not article IDs) when
  the evidence allows it. A sentence is used only if it is a complete sentence, one sentence
  (an abbreviation followed by a capital letter, as in "the U.S. The board", may hide a
  second one, so it is rejected) of at most 140 characters, has no `?`, `!`, ellipsis or
  banned word, has balanced quotes and brackets, is no site notice or staff bio
  (`banned_words.yaml`), shares two key words with the event and the evidence headlines (one a
  name), does not repeat the headline or another bullet, does not open with a pronoun or a
  connective (it would need the sentence before it), carries only numbers that a
  confirmed fact holds for the same quantity, states no `claim` fact (by its claimant's name
  or by its key words) without the source's attribution, and states no value of a
  `figures_differ` fact. Nothing is shortened or joined.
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
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from pipeline.agents.a4_verifier import VerifiedCandidate
from pipeline.config import Config, LimitsConfig
from pipeline.rules.entities import capitalised_names, normalise_name
from pipeline.rules.headlines import (
    HeadlineRules,
    attributed,
    check_headline,
    clean_headline,
    key_stems,
    number_support,
    states_claim,
    states_fact,
    unconfirmed_numbers,
)
from pipeline.rules.independence import WireCredit, compile_wire_credits, independent_count
from pipeline.rules.text_limits import (
    check_brief,
    check_bullets,
    check_source_reason,
    count_words,
    split_paragraph_sentences,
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
_NUMBER_CHECK = 5  # TRD §7.8 check 5
_MIN_OUTLETS = 2  # independent owner groups that must state a headline number
# "X is a ...", "X works as ...", "X joined ...": how a staff biography introduces a person.
_BIO_FRAME = re.compile(
    r"(?<!\w)(?:(?:is|was|are|were)\s+(?:a|an|the)|(?:works?|worked|serves?|served)\s+as|joined)(?!\w)",
    re.IGNORECASE,
)
_QUOTE_PAIRS = (("(", ")"), ("[", "]"), ("{", "}"), (chr(0x201C), chr(0x201D)))
# Names that are first words of one headline only are not names (a headline starts with a capital).
_NAME_MIN_HEADLINES = 2


@dataclass(frozen=True)
class FallbackRules:
    """The rules the fallback applies, built once from the config."""

    headlines: HeadlineRules
    limits: LimitsConfig
    notices: tuple[re.Pattern[str], ...]
    bio_phrases: tuple[re.Pattern[str], ...]
    bio_roles: tuple[re.Pattern[str], ...]
    wire_credits: tuple[WireCredit, ...]

    @classmethod
    def from_config(cls, config: Config) -> "FallbackRules":
        banned = config.banned_words
        return cls(
            HeadlineRules.from_config(banned, config.limits.headline, config.aliases),
            config.limits,
            _phrases(banned.site_notices),
            _phrases(banned.bio_phrases),
            _phrases(banned.bio_roles),
            compile_wire_credits(config.grouping.wire_credits),
        )


def _phrases(words: Iterable[str]) -> tuple[re.Pattern[str], ...]:
    """Each phrase as a whole-word, case-insensitive pattern."""
    return tuple(re.compile(rf"(?<!\w){re.escape(word)}(?!\w)", re.IGNORECASE) for word in words)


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
    article: str

    @property
    def order(self) -> tuple[int, str, str]:
        return (self.source.tier or _NO_TIER, self.item.published_at.isoformat(), self.item.id)


@dataclass(frozen=True)
class _Pool:
    """A candidate bullet: a source sentence, its outlet and how well it matches the event."""

    text: str
    origin: str  # the outlet's owner group: two articles of one outlet are one place
    overlap: float
    position: int  # the sentence's place in its article: the news comes first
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
                article=article_text,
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
    topic: "_Topic"
    outlets: tuple[re.Pattern[str], ...]

    def problem(self, sentence: str) -> str | None:
        """Why the source `sentence` cannot be used, or `None`."""
        rules = self.rules.headlines
        opener = re.match(r"[^\w]*([\w']+)", sentence)
        first = sentence.lstrip(_OPENERS)[:1]
        if not _TERMINATED.search(sentence) or any(cut in sentence for cut in _CUT):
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
        if _unbalanced(sentence):
            return "unbalanced"
        if any(pattern.search(sentence) for pattern in self.rules.notices):
            return "site_notice"
        if self._is_bio(sentence):
            return "staff_bio"
        if not self.topic.covers(sentence):
            return "off_topic"
        if unconfirmed_numbers(sentence, self.facts):
            return "unconfirmed_number"
        for fact in self.facts:
            if fact.label == "figures_differ" and states_fact(sentence, fact, rules):
                return "figures_differ"
            if (
                fact.label == "claim"
                and fact.claimed_by is not None
                and states_claim(sentence, fact, rules)
                and not attributed(sentence, fact.claimed_by, rules)
            ):
                return "unattributed_claim"
        return None

    def _is_bio(self, sentence: str) -> bool:
        """A staff biography: a bio phrase, or a journalism role beside an outlet's name."""
        rules = self.rules
        if any(pattern.search(sentence) for pattern in rules.bio_phrases):
            return True
        if not any(pattern.search(sentence) for pattern in rules.bio_roles):
            return False
        return _BIO_FRAME.search(sentence) is not None or any(
            pattern.search(sentence) for pattern in self.outlets
        )


def _unbalanced(sentence: str) -> bool:
    """Whether a quote or bracket opens without closing, or closes without opening."""
    if sentence.count('"') % 2:
        return True
    return any(
        sentence.count(opening) != sentence.count(closing) for opening, closing in _QUOTE_PAIRS
    )


@dataclass(frozen=True)
class _Topic:
    """What the story is about: the key words of the event hint and the evidence headlines.

    `stems` are their key words (four-letter stems, the outlets' names left out); `names` are
    those that are names (capitalised inside a headline, or a first word in two headlines).
    """

    stems: frozenset[str]
    names: frozenset[str]

    def covers(self, sentence: str) -> bool:
        """Whether `sentence` shares at least two key words with the topic, one of them a name
        when the headlines have names."""
        shared = key_stems(sentence) & self.stems
        return len(shared) >= 2 and (not self.names or bool(shared & self.names))


def _topic(
    candidate: VerifiedCandidate,
    evidence: Sequence[_Evidence],
    registry: Registry,
    rules: FallbackRules,
) -> _Topic:
    outlets = [source.name for source in registry.sources]
    left_out = " ".join(outlets)
    texts = list(
        dict.fromkeys(
            [candidate.event_hint, *(clean_headline(e.item.headline, outlets) for e in evidence)]
        )
    )
    stems = key_stems(" ".join(texts), left_out)
    inside: set[str] = set()
    first: Counter[str] = Counter()
    for text in texts:
        for name in capitalised_names(text, rules.headlines.stop_words):
            for word in name.split():
                for stem in key_stems(word, left_out):
                    if text.lstrip().startswith(word):
                        first[stem] += 1
                    else:
                        inside.add(stem)
    names = inside | {stem for stem, count in first.items() if count >= _NAME_MIN_HEADLINES}
    return _Topic(stems, frozenset(names & stems))


# ---- The writer -----------------------------------------------------------------------------


def _statements(entry: _Evidence, outlets: Sequence[str]) -> list[str]:
    """What one evidence item says: its headline and the sentences of its text."""
    text = "\n".join(part for part in (entry.item.excerpt, entry.article) if part)
    return [clean_headline(entry.item.headline, outlets), *split_paragraph_sentences(text)]


def _corroborated(
    headline: str,
    evidence: Sequence[_Evidence],
    registry: Registry,
    rules: FallbackRules,
    known: Mapping[str, Item],
) -> bool:
    """Whether every number of `headline` is stated, for the same thing, by evidence items of at
    least two independent owner groups, and no item gives another figure for it.

    Owner decision 2026-12-06 for check 5 when the AI is off. The independence is A4's
    (`independent_count`, the count that backs a fact): a copy counts for its original, a wire
    credit for the wire, and outlets under one identical headline are one place.
    """
    outlets = [source.name for source in registry.sources]
    support = number_support(
        headline, {e.item.id: _statements(e, outlets) for e in evidence}, rules.headlines
    )
    owners = frozenset(s.owner_group for s in registry.sources if s.role == "evidence")
    by_id = {entry.item.id: entry.item for entry in evidence}
    for number in support:
        stating = [by_id[item_id] for item_id in number.supporters]
        backing = independent_count(
            stating, wire_credits=rules.wire_credits, evidence_owners=owners, lookup=known
        )
        if number.conflicts or backing < _MIN_OUTLETS:
            return False
    return bool(support)


def _headline(
    evidence: Sequence[_Evidence],
    candidate: VerifiedCandidate,
    registry: Registry,
    rules: FallbackRules,
    known: Mapping[str, Item],
) -> tuple[tuple[str, str] | None, list[int]]:
    """The first candidate headline that passes all seven checks, with its item ID.

    Without one, the numbers of the checks the candidates failed. When no fact was extracted
    (the AI is off) a headline that fails only check 5 still passes if `_corroborated`.
    """
    corroborate = not candidate.facts and not candidate.extracted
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
        if verdict.passed or (
            corroborate
            and verdict.failed == (_NUMBER_CHECK,)
            and _corroborated(headline, evidence, registry, rules, known)
        ):
            return (headline, entry.item.id), []
        failed.update(verdict.failed)
    return None, sorted(failed)


def _bullets(
    evidence: Sequence[_Evidence],
    candidate: VerifiedCandidate,
    headline: str,
    judge: _Judge,
) -> list[_Pool]:
    """Up to `bullets.count` bullets, best first, from at least two outlets where possible.

    Every bullet is a sentence of the evidence text as the source wrote it. A fact's own text
    is never a bullet: it is AI-written, and the rules check only its names and numbers, so it
    could say something the sources do not (a confirmed "Acme cancelled the expansion" over two
    reports that say "delayed"). Facts only decide which source sentences are allowed.
    """
    limits = judge.rules.limits
    one = _one(limits)
    event = _tokens(f"{candidate.event_hint} {headline}")
    titles = [source.item.headline for source in evidence]
    pool: list[_Pool] = []
    for source in evidence:
        for index, sentence in _eligible(source, limits):
            if check_bullets([sentence], one) or judge.problem(sentence) is not None:
                continue
            pool.append(
                _Pool(
                    sentence,
                    source.source.owner_group,
                    _overlap(sentence, event),
                    index,
                    (*source.order, index),
                )
            )
    pool.sort(key=_rank)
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
        # Prefer a second outlet over a third sentence from the same one.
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
            chosen = sorted([*keep, other], key=_rank)
    return chosen


def _rank(entry: _Pool) -> tuple[int, float, tuple[int, str, str, int]]:
    """Earlier in the article first (the opening carries the news), then the better match."""
    return (entry.position, -entry.overlap, entry.order)


def _eligible(entry: _Evidence, limits: LimitsConfig) -> list[tuple[int, str]]:
    """The first `bullets.eligible_sentences` sentences of an article, with their positions.

    Every line of the text is a paragraph: a heading or byline gives no sentence, and no
    sentence joins the next paragraph.
    """
    sentences = split_paragraph_sentences(entry.body)
    return list(enumerate(sentences[: limits.bullets.eligible_sentences]))


def _one(limits: LimitsConfig) -> LimitsConfig:
    """`limits` with one bullet expected, so a single sentence can be checked on its own."""
    return limits.model_copy(update={"bullets": limits.bullets.model_copy(update={"count": 1})})


def _brief_what(evidence: Sequence[_Evidence], judge: _Judge, limits: LimitsConfig) -> str | None:
    """The lead sentences of the best source that give a short brief's *what*, or `None`."""
    words = limits.short_brief.what
    for entry in evidence:
        taken: list[str] = []
        total = 0
        for _, sentence in _eligible(entry, limits):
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
    items = list(items)
    evidence = _evidence(candidate, items, registry)
    if not evidence:
        return FallbackResult(None, ("no_evidence: the story has no usable evidence item",))
    found, failed = _headline(
        evidence, candidate, registry, rules, {item.id: item for item in items}
    )
    if found is None:
        return FallbackResult(None, (f"headline: every candidate failed checks {failed}",))
    return _finish(candidate, evidence, found, registry, rules, card_only)


def _finish(
    candidate: VerifiedCandidate,
    evidence: Sequence[_Evidence],
    found: tuple[str, str],
    registry: Registry,
    rules: FallbackRules,
    card_only: bool,
) -> FallbackResult:
    headline, headline_item = found
    judge = _Judge(
        rules,
        candidate.facts,
        _topic(candidate, evidence, registry, rules),
        _phrases(source.name for source in registry.sources),
    )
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
