"""A8 Auditor: rule checks, AI review, rewrite or fallback (docs/blocks/a8-auditor.md).

`run` audits A7's drafts before they can print. The existing plain fallback is usable on its own.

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
- **Bullets.** Zero to three passing sentences taken verbatim from the evidence text (whitespace
  collapsed, nothing else touched). Each line is a paragraph (a heading with no closing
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

If there is no usable evidence item or no candidate headline passes, the result says why
(`FallbackResult.text is None`) and the caller drops the story. With a passing headline the
writer returns the evidence links and every selected bullet, even if none pass. A Forming story
at quality level 1 and above is a card (`card_only`), with its headline and bullets and no brief
(TRD §6.6).

## Facts

With no extracted facts, headline numbers require the corroboration described above. Bullet
and brief numbers require a confirmed fact, and no claim labels are available.
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Literal

from pipeline.agents.a4_verifier import VerifiedCandidate
from pipeline.agents.a7_writer import (
    Draft,
    WriterInput,
    WriterResult,
    fact_row,
    selected_stories,
)
from pipeline.agents.a7_writer import run as write_drafts
from pipeline.ai.jobs import ReviewStory, review_story_values
from pipeline.config import Config, LimitsConfig
from pipeline.context import RunContext
from pipeline.errors import DeadlineReached, NoIndependentReviewer, ProviderError, QuotaExhausted
from pipeline.local_models.ner import EntityExtractor, SpacyEntityExtractor
from pipeline.rules.entities import capitalised_names, normalise_name
from pipeline.rules.facts import denies
from pipeline.rules.headlines import (
    HeadlineRules,
    attributed,
    check_headline,
    clean_headline,
    figures,
    key_stems,
    number_support,
    states_claim,
    states_fact,
    unconfirmed_numbers,
    unsupported_numbers,
    unsupported_terms,
)
from pipeline.rules.independence import (
    CopyEvidence,
    WireCredit,
    compile_wire_credits,
    independent_count,
    resolve_original,
)
from pipeline.rules.matchback import normalise_for_match, quote_in_text
from pipeline.rules.text_limits import (
    check_brief,
    check_bullets,
    check_source_reason,
    count_words,
    split_paragraph_sentences,
    split_sentences,
)
from pipeline.schemas import Item, Registry, Source
from pipeline.schemas.story import Brief, Fact, SourceRef

__all__ = [
    "AuditInput",
    "AuditResult",
    "FallbackResult",
    "FallbackRules",
    "PlainText",
    "run",
    "write_plain",
]

_NO_TIER = 99  # sorts after tier 1 and 2
_WORDS = re.compile(r"[^\W\d_]{3,}")
_CLOSERS = "\"')]" + chr(0x201D) + chr(0x2019)
_OPENERS = "\"'([" + chr(0x201C) + chr(0x2018)
_TERMINATED = re.compile(rf"[.!?][{re.escape(_CLOSERS)}]*$")
_CUT = ("..", chr(0x2026))  # a sentence that ends like this was cut short
# A sentence that starts with one of these leans on the sentence before it.
_OPENER = re.compile(r"[^\w]*([\w']+)")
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


def _leaning_opener(sentence: str) -> bool:
    opener = _OPENER.match(sentence)
    return opener is not None and opener.group(1).casefold() in _LEANS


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
        first = sentence.lstrip(_OPENERS)[:1]
        if not _TERMINATED.search(sentence) or any(cut in sentence for cut in _CUT):
            return "incomplete"
        if "?" in sentence or "!" in sentence:
            return "mark"
        if not (first.isupper() or first.isdigit()):
            return "fragment"
        if _leaning_opener(sentence):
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
    copies: CopyEvidence,
) -> bool:
    """Whether every number of `headline` is stated, for the same thing, by evidence items of at
    least two independent owner groups, and no item gives another figure for it.

    Owner decision 2026-12-06 for check 5 when the AI is off. The independence is A4's
    (`independent_count`, the count that backs a fact): a copy counts for its original, a wire
    credit for the wire, outlets under one identical headline are one place, and so are outlets
    whose pages A4 found to be copies of one agency report (`copies`).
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
            stating,
            wire_credits=rules.wire_credits,
            evidence_owners=owners,
            lookup=known,
            copies=copies,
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
            and _corroborated(headline, evidence, registry, rules, known, candidate.copies)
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


@dataclass(frozen=True, slots=True)
class AuditInput:
    writer: WriterInput
    result: WriterResult
    entities: EntityExtractor | None = None


@dataclass(frozen=True, slots=True)
class AuditResult:
    approved: dict[str, Draft | PlainText]
    dropped: tuple[str, ...]


_QUOTED = re.compile(r""""([^"]*)"|(?<!\w)'(.+?)'(?!\w)""")


@dataclass(frozen=True, slots=True)
class _Issue:
    check: str
    samples: tuple[str, ...] = ()
    sentence: int | None = None


def _check_samples(issues: Sequence[_Issue]) -> dict[str, list[str]]:
    samples: dict[str, list[str]] = {}
    for issue in issues:
        found = samples.setdefault(issue.check, [])
        for term in issue.samples:
            if (
                len(found) < 3
                and len(term) <= 36
                and len(term.split()) <= 4
                and "@" not in term
                and "\n" not in term
                and term not in found
            ):
                found.append(term)
    return samples


def _issue_codes(issues: Sequence[_Issue]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(issue.check for issue in issues))


def _draft_fields(draft: Draft) -> dict[str, str]:
    fields = {"headline": draft.headline}
    fields.update((f"bullets[{index}]", bullet) for index, bullet in enumerate(draft.bullets))
    if draft.brief is not None:
        fields["what"] = draft.brief.what
        if draft.brief.why is not None:
            fields["why"] = draft.brief.why
    return fields


def _check_fact_sources(
    candidate: VerifiedCandidate,
    evidence: Mapping[str, _Evidence],
    known: Mapping[str, Item],
    registry: Registry,
    rules: FallbackRules,
) -> tuple[str, ...]:
    """Recheck A4's citations with the text and independence evidence still in memory."""
    if not candidate.facts:
        return ("facts.missing",)
    owners = frozenset(
        source.owner_group for source in registry.sources if source.role == "evidence"
    )
    statements = {
        key: [sentence for line in entry.full.splitlines() for sentence in split_sentences(line)]
        for key, entry in evidence.items()
    }
    failed = []
    for fact in candidate.facts:
        if any(key not in evidence for key in fact.source_item_ids):
            failed.append(f"facts[{fact.id}].evidence")
            continue
        if fact.label != "confirmed":
            continue
        # When the main figure is in the text, unsupported_terms already compares it
        # with the source's figure at their stated precision.
        number_in_text = any(
            (qty.value, qty.unit) == (fact.value, fact.unit)
            for qty in figures(fact.text).quantities
        )
        matching = [
            known[key]
            for key in fact.source_item_ids
            if any(
                not unsupported_terms(fact.text, (sentence,), rules.headlines, fact.entities)
                and (
                    fact.value is None
                    or number_in_text
                    or any(
                        (qty.value, qty.unit) == (fact.value, fact.unit)
                        for qty in figures(sentence).quantities
                    )
                )
                for sentence in statements[key]
            )
        ]
        if (
            independent_count(
                matching,
                wire_credits=rules.wire_credits,
                evidence_owners=owners,
                lookup=known,
                copies=candidate.copies,
            )
            < _MIN_OUTLETS
        ):
            failed.append(f"facts[{fact.id}].confirmation")
    return tuple(failed)


def _check_draft(
    draft: Draft,
    facts: Sequence[Fact],
    evidence: Mapping[str, _Evidence],
    rules: FallbackRules,
    entities: EntityExtractor,
    *,
    short: bool,
    card: bool,
    trimmed: bool = False,
) -> list[_Issue]:
    limits = rules.limits
    ai = limits.ai_draft
    few = len(facts) <= ai.few_facts_threshold
    bullet_count = len(draft.bullets)
    bullet_max = min(len(facts), limits.bullets.count, 3)
    bullet_min = min(ai.trimmed_min_bullets, bullet_max) if trimmed else (1 if few else bullet_max)
    bullet_lengths = {f"bullets[{i}].chars": len(bullet) for i, bullet in enumerate(draft.bullets)}
    failed = [
        _Issue(problem, (f"{bullet_lengths[problem]} characters",))
        if problem in bullet_lengths
        else _Issue(problem)
        for problem in check_bullets(draft.bullets, limits)
        if problem != "bullets.count"
    ]
    if not bullet_min <= bullet_count <= bullet_max:
        failed.append(_Issue("bullets.count", (f"{bullet_count} bullets",)))
    if card != (draft.brief is None):
        failed.append(_Issue("brief.shape"))
    if draft.brief is not None:
        failed.extend(
            _Issue(problem, (f"{count_words(draft.brief.why or '')} words",))
            for problem in check_brief(draft.brief.what, draft.brief.why, limits, short=short)
            if problem not in {"why.present", "what.words"}
        )
        what = limits.short_brief.what if short or few else limits.brief.what
        what_min = ai.few_facts_what_min_words if few else what.min
        if trimmed:
            what_min = min(what_min, ai.trimmed_what_min_words)
        what_count = count_words(draft.brief.what)
        if not what_min <= what_count <= what.max:
            failed.append(_Issue("what.words", (f"{what_count} words",)))
        for field, ids in (
            ("numbers", [fact.id for fact in facts if fact.value is not None or fact.values]),
            ("confirmed", [fact.id for fact in facts if fact.label == "confirmed"]),
            ("claimed", [fact.id for fact in facts if fact.label == "claim"]),
        ):
            if getattr(draft.brief, field) != ids:
                failed.append(_Issue(f"brief.{field}"))
    if not draft.sources or len({source.item_id for source in draft.sources}) != len(draft.sources):
        failed.append(_Issue("sources.items"))
    for source in draft.sources:
        entry = evidence.get(source.item_id)
        if entry is None or (source.outlet, source.title, source.url, source.published_at) != (
            entry.source.name,
            entry.item.headline,
            entry.item.url,
            entry.item.published_at,
        ):
            failed.append(_Issue("sources.evidence", (source.item_id,)))
        failed.extend(
            _Issue(problem, (f"{len(source.why)} characters",))
            for problem in check_source_reason(source.why, limits)
        )
    if {key for fact in facts for key in fact.source_item_ids} - {s.item_id for s in draft.sources}:
        failed.append(_Issue("sources.citations"))
    if draft.bullets and (headline_words := key_stems(draft.headline)):
        bullet_words = key_stems(draft.bullets[0])
        if headline_words <= bullet_words and not (bullet_words - headline_words - _WEEKDAYS):
            failed.append(_Issue("bullets[0].repeats_headline", tuple(sorted(headline_words)[:3])))
    statements = [
        (field, index, sentence)
        for field, text in _draft_fields(draft).items()
        for index, sentence in enumerate([text] if field == "headline" else split_sentences(text))
    ]
    source_texts = [entry.full for entry in evidence.values()]
    reason_evidence: dict[str, _Evidence] = {}
    for source in draft.sources:
        if source.why != "Evidence report" and (entry := evidence.get(source.item_id)) is not None:
            field = f"sources[{source.item_id}].why"
            reason_evidence[field] = entry
            statements.extend((field, 0, sentence) for sentence in split_sentences(source.why))
    named = entities.extract([sentence for _, _, sentence in statements])
    for (field, index, sentence), found in zip(statements, named, strict=True):
        entry = reason_evidence.get(field)
        failed.extend(
            replace(issue, sentence=index)
            for issue in _check_sentence(
                field,
                sentence,
                facts
                if entry is None
                else [f for f in facts if entry.item.id in f.source_item_ids],
                [entry.full] if entry is not None else source_texts,
                rules.headlines,
                [entity.text for entity in found],
            )
        )
    return failed


_WEEKDAYS = key_stems("Monday Tuesday Wednesday Thursday Friday Saturday Sunday")


def _reverses_fact(sentence: str, facts: Sequence[Fact]) -> bool:
    """Whether the sentence drops or adds a "not" against the facts closest to it in words.

    One of the facts sharing the most key words must deny, or not deny, as the sentence does.
    A paraphrase may fail here, never pass because of it.
    """
    words = key_stems(sentence)
    shared = [(len(words & key_stems(fact.text)), denies(fact.text)) for fact in facts]
    most = max((count for count, _ in shared), default=0)
    if most == 0:
        return denies(sentence)
    return all(denial != denies(sentence) for count, denial in shared if count == most)


def _check_sentence(
    field: str,
    sentence: str,
    facts: Sequence[Fact],
    source_texts: Sequence[str],
    rules: HeadlineRules,
    names: Sequence[str],
) -> list[_Issue]:
    failed: list[_Issue] = []
    allow_samples = not re.search(
        r"(?i)@|\b(?:bearer|authorization|cookie|password|api[-_ ]?key)\b", sentence
    )
    if field == "headline":
        verdict = check_headline(sentence, source_texts, facts, rules, names)
        for check, detail in zip(verdict.failed, verdict.details, strict=True):
            sample = detail.partition(": ")[2]
            if check == 6:
                sample = "missing attribution"
            failed.append(_Issue(f"headline.check_{check}", tuple(sample.split(", "))))
    elif missing := unsupported_terms(sentence, source_texts, rules, names):
        failed.append(_Issue(f"{field}.unsupported_evidence", missing))
    fact_texts = [fact.text for fact in facts]
    fact_texts.extend(fact.claimed_by for fact in facts if fact.claimed_by is not None)
    if missing := unsupported_terms(sentence, fact_texts, rules, names):
        failed.append(_Issue(f"{field}.unsupported_fact_terms", missing))
    if not field.startswith("sources[") and _reverses_fact(sentence, facts):
        failed.append(
            _Issue(
                f"{field}.negation", ("added negation" if denies(sentence) else "missing negation",)
            )
        )
    eligible = [fact for fact in facts if fact.label == "confirmed"]
    for fact in facts:
        if fact.label == "figures_differ" and states_fact(
            sentence, fact.model_copy(update={"entities": []}), rules
        ):
            failed.append(_Issue(f"{field}.disputed_figure", unconfirmed_numbers(sentence, ())))
        if fact.label == "claim" and states_claim(sentence, fact, rules):
            if fact.claimed_by is None or not attributed(sentence, fact.claimed_by, rules):
                failed.append(
                    _Issue(f"{field}.unattributed_claim", (fact.claimed_by or "missing claimant",))
                )
            else:
                eligible.append(fact)
    if field != "headline" and (missing := unsupported_numbers(sentence, eligible)):
        failed.append(_Issue(f"{field}.unsupported_quantity", missing))
    normalised = normalise_for_match(sentence)
    if _unbalanced(sentence) or any(
        not quote_in_text(
            quote.group(1) if quote.group(1) is not None else quote.group(2), source_texts
        )
        for quote in _QUOTED.finditer(normalised)
    ):
        failed.append(_Issue(f"{field}.quote", ("unbalanced or unmatched quote",)))
    return failed if allow_samples else [replace(issue, samples=()) for issue in failed]


_THE_COMPANY = re.compile(r"[^\w]*the\s+company\b", re.IGNORECASE)


def _trim_draft(draft: Draft, issues: Sequence[_Issue]) -> Draft | None:
    """Delete failing body copy, retaining the original headline and evidence."""
    brief = draft.brief
    if brief is None:
        return None
    bullets_to_cut: set[str] = set()
    what_to_cut: set[int] = set()
    cut_why = False
    for issue in issues:
        field = issue.check.partition(".")[0]
        if field.startswith("bullets["):
            bullets_to_cut.add(field)
        elif field == "what" and issue.sentence is not None:
            what_to_cut.add(issue.sentence)
        elif field == "why":
            cut_why = True
        elif issue.check not in {"bullets.count", "what.words"}:
            return None

    removed = False

    def keep(sentence: str, cut: bool) -> bool:
        nonlocal removed
        removed = cut or (
            removed and (_leaning_opener(sentence) or _THE_COMPANY.match(sentence) is not None)
        )
        return not removed

    bullets = tuple(
        bullet
        for index, bullet in enumerate(draft.bullets)
        if keep(bullet, f"bullets[{index}]" in bullets_to_cut)
    )
    sentences = split_sentences(brief.what)
    remaining = [
        sentence for index, sentence in enumerate(sentences) if keep(sentence, index in what_to_cut)
    ]
    if not bullets or not remaining:
        return None
    what = brief.what if remaining == sentences else " ".join(remaining)
    why_sentences = split_sentences(brief.why or "")
    if why_sentences and not keep(why_sentences[0], cut_why):
        cut_why = True
    why = None if cut_why else brief.why
    if (bullets, what, why) == (draft.bullets, brief.what, brief.why):
        return None
    return replace(
        draft, bullets=bullets, brief=brief.model_copy(update={"what": what, "why": why})
    )


def _verbatim_copy(draft: Draft, facts: Sequence[Fact], evidence: Mapping[str, _Evidence]) -> bool:
    """On a review skip, only whole confirmed sentences found verbatim in evidence can pass."""

    def whole(text: str) -> str:
        return normalise_for_match(text).removesuffix(".")

    sourced = {
        whole(sentence)
        for entry in evidence.values()
        for line in entry.full.splitlines()
        for sentence in split_sentences(line)
    }
    supported = {whole(fact.text) for fact in facts if fact.label == "confirmed"} & sourced
    return all(source.why == "Evidence report" for source in draft.sources) and all(
        whole(sentence) in supported
        for text in _draft_fields(draft).values()
        for sentence in split_sentences(text)
    )


def _review_draft(
    ctx: RunContext,
    draft: Draft,
    candidate: VerifiedCandidate,
    evidence: Mapping[str, _Evidence],
    *,
    rules_only: bool,
) -> tuple[str, ...] | None:
    """Empty reasons mean approval. None means review was skipped or unavailable."""
    if rules_only or not all(
        part.strip() for part in (draft.ai_provider, draft.writer_slot, draft.writer_maker)
    ):
        reason = "quality_level" if rules_only else "missing_writer_provenance"
        ctx.log.info("audit.review_skipped", id=candidate.candidate_id, reason=reason)
        return None
    outlets = {key: entry.source.name for key, entry in evidence.items()}
    try:
        outcome = ctx.ai.run(
            "review_story",
            review_story_values(
                facts=[fact_row(fact, outlets) for fact in candidate.facts],
                headline=draft.headline,
                bullets=draft.bullets,
                what=draft.brief.what if draft.brief is not None else "",
                why=draft.brief.why if draft.brief is not None else None,
                source_reasons=[
                    {"item_id": source.item_id, "why": source.why} for source in draft.sources
                ],
            ),
            deadline=ctx.step_deadline,
            exclude_providers={draft.ai_provider},
            exclude_makers={draft.writer_maker},
        )
    except QuotaExhausted as error:
        reason = (
            "no_independent_reviewer"
            if isinstance(error, NoIndependentReviewer)
            else type(error).__name__
        )
        ctx.log.info("audit.review_skipped", id=candidate.candidate_id, reason=reason)
        return None
    except (DeadlineReached, ProviderError):
        return ("review.invalid_or_failed",)
    if (
        outcome.provider.strip().casefold() == draft.ai_provider.strip().casefold()
        or outcome.maker.strip().casefold() == draft.writer_maker.strip().casefold()
    ):
        return ("review.not_independent",)
    output = outcome.output
    if not isinstance(output, ReviewStory):
        return ("review.invalid_or_failed",)
    if output.pass_ and not output.problems:
        return ()
    return tuple(f"{p.field}: {p.type}: {p.detail}" for p in output.problems) or (
        "review.rejected",
    )


def run(ctx: RunContext, inp: AuditInput) -> AuditResult:
    """Audit A7's selection and rewrite each rejected draft at most once before fallback."""
    if ctx.block != "a8_auditor":
        ctx = ctx.for_step("a8_auditor")
    writer = inp.writer
    registry = writer.registry
    if registry is None:
        raise ValueError("A8 requires the evidence registry used to verify the candidates")
    known = {item.id: item for item in writer.items}
    sources = {source.id: source for source in registry.sources}
    # A4 counts using current registry ownership, even for earlier items.
    audit_items = {
        key: item.model_copy(update={"owner_group": sources[item.source_id].owner_group})
        if item.source_id in sources and item.owner_group != sources[item.source_id].owner_group
        else item
        for key, item in known.items()
    }
    rules = FallbackRules.from_config(ctx.config)
    entities = inp.entities
    approved: dict[str, Draft | PlainText] = {}
    dropped = []
    rewrites = fallbacks = 0
    for key, short, card in selected_stories(ctx, writer):
        candidate = writer.candidates[key]
        issues: list[_Issue] = []
        draft = None if ctx.no_ai or writer.quality_level == 4 else inp.result.drafts.get(key)
        if draft is not None:
            evidence = {
                entry.item.id: entry
                for entry in _evidence(candidate, audit_items.values(), registry)
                if resolve_original(entry.item, audit_items)[1]
            }
            fact_checks = _check_fact_sources(candidate, evidence, audit_items, registry, rules)
            if entities is None:
                entities = SpacyEntityExtractor(ctx.config.models)
            issues = [_Issue(check) for check in fact_checks]
            # A rewrite cannot repair the facts themselves, so those go straight to plain text.
            for attempt in range(0 if fact_checks else 2):
                issues = _check_draft(
                    draft, candidate.facts, evidence, rules, entities, short=short, card=card
                )
                trimmed = False
                while issues and (smaller := _trim_draft(draft, issues)) is not None:
                    ctx.log.info(
                        "audit.story",
                        id=key,
                        result="trimmed",
                        checks_failed=_issue_codes(issues),
                        check_samples=_check_samples(issues),
                    )
                    draft = smaller
                    trimmed = True
                    issues = _check_draft(
                        draft,
                        candidate.facts,
                        evidence,
                        rules,
                        entities,
                        short=short,
                        card=card,
                        trimmed=True,
                    )
                notes = _issue_codes(issues)
                if not issues:
                    review = _review_draft(
                        ctx, draft, candidate, evidence, rules_only=writer.quality_level >= 3
                    )
                    if review == () or (
                        review is None
                        and not trimmed
                        and len(candidate.facts) > rules.limits.ai_draft.few_facts_threshold
                        and _verbatim_copy(draft, candidate.facts, evidence)
                    ):
                        approved[key] = draft
                        ctx.log.info("audit.story", id=key, result="approved", checks_failed=[])
                        break
                    if review is None:
                        issues = [_Issue("review.unavailable")]
                        break
                    issues = [
                        _Issue(
                            "review", tuple(": ".join(note.split(": ", 2)[:2]) for note in review)
                        )
                    ]
                    notes = review
                if attempt or ctx.deadline_reached():
                    break
                ctx.log.info(
                    "audit.story",
                    id=key,
                    result="rewrite",
                    checks_failed=_issue_codes(issues),
                    check_samples=_check_samples(issues),
                )
                rewrites += 1
                rewrite_ctx = ctx.for_step("a7_writer")
                rewrite_ctx = replace(
                    rewrite_ctx, step_deadline=min(rewrite_ctx.step_deadline, ctx.step_deadline)
                )
                replacement = write_drafts(
                    rewrite_ctx, replace(writer, reviewer_notes={key: notes})
                )
                draft = replacement.drafts.get(key)
                if draft is None:
                    break
        if key in approved:
            continue
        plain = write_plain(candidate, writer.items, registry, rules, card_only=card)
        if plain.text is None:
            dropped.append(key)
            ctx.log.info(
                "audit.story",
                id=key,
                result="dropped",
                checks_failed=[*_issue_codes(issues), *plain.reasons],
                check_samples=_check_samples(issues),
            )
        else:
            approved[key] = plain.text
            fallbacks += 1
            ctx.log.info(
                "audit.story",
                id=key,
                result="fallback",
                checks_failed=_issue_codes(issues),
                check_samples=_check_samples(issues),
            )
    ctx.log.info(
        "audit.end",
        approved=len(approved),
        rewrites=rewrites,
        fallbacks=fallbacks,
        dropped=len(dropped),
    )
    return AuditResult(approved, tuple(dropped))
