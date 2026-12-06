"""A4 Verifier: applies the bar and labels facts, by rules only (docs/blocks/a4-verifier.md).

`run(ctx, candidates, items, registry)` is the agent (TRD §5.2). For every candidate it:

1. **Decides the bar** with `rules/bar.py` over `rules/independence.py`'s owner-group counts:
   Print needs `places_found >= 2` and `independent_count >= 1`, else Forming (FR-BAR-01/02).
   This uses nothing but the candidate's items: no article text, no fact, no AI output, so it is
   the same with the AI on, off or failing, and at every quality level (FR-BAR-03, FR-BAR-08).
2. **Fetches article text** for the Print stories (FR-SRC-09, FR-LEG-06): one evidence item per
   counted owner group, tier 1 first, then the earliest. `SafeFetcher` applies robots.txt, the
   HTTPS-only and private-host rules and the size and time caps; `trafilatura` takes the main
   text. A paywalled source (registry `paywalled`), a page robots.txt forbids and a page that
   fails or holds no text all fall back to the item's headline + excerpt, which is the only text
   such a source can confirm a fact from.
3. **Matches facts** the extractor proposes (FR-BAR-07): the list is cut to
   `max_facts_per_story`; each quote must be whole in the text of the source it names
   (`rules/matchback.py`), else it is removed; a fact with no quote left is discarded, and so is
   a fact whose text names someone no stating quote mentions. Figures in the text must be in a
   stating quote too (`label_fact` discards the fact otherwise). The
   surviving quotes go to `rules/facts.py` (`label_fact`), which labels the fact Confirmed,
   Figures differ or Claim and discards a fact no evidence item states.

**The AI seam (T-M2-07).** `extract_facts` is not wired in yet. `FactExtractor` is the typed hook:
T-M2-07 passes an implementation that builds the `extract_facts` job's input from an
`ExtractionRequest` and returns its output as `ProposedFact`s. With no extractor, or when
`ctx.no_ai` is set, or when the AI is unavailable (`ProviderError`, `QuotaExhausted`), a story
gets no facts and is still printable (the plain fallback writes it). Whatever the extractor
returns is untrusted: it only ever goes through the match-back and the label rules.

**Article text** is bulky third-party content: it is held in memory in `SourceText` (hidden from
`repr`), never logged and never put in a checkpoint: a checkpoint stores `SourceText.sha256`
only, never `VerifiedCandidate.texts`.

**Deadline.** The bar is decided for every candidate first (cheap, rules only, never gated by
the deadline), so no Forming or Print story is lost to it. Then Print stories are enriched one at
a time, with `ctx.check_deadline()` before each story, before each page fetch and before carrying
the result. A story whose enrichment runs past the deadline carries no facts or texts
(`extracted=False`).
A `verify.deadline` warning counts them.

**Not yet here** (T-M2-15, with A6): choosing which stories are worth an `extract_facts` call
(score bounds, Forming cap), reusing the facts of an unchanged repeat, and paragraph ranking and
de-duplication. For now every Print story is enriched and Forming stories are not.
"""

import hashlib
import logging
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from email.message import Message
from typing import Literal, Protocol

import pydantic
import trafilatura
from trafilatura.utils import decode_file

from pipeline.agents.a3_grouper import Candidate
from pipeline.context import RunContext
from pipeline.errors import DeadlineReached, ProviderError, QuotaExhausted, SourceFetchError
from pipeline.fetch import RobotsDisallowedError, SafeFetcher
from pipeline.rules.bar import BarDecision, assess_bar
from pipeline.rules.copies import AgencyRules, find_copies
from pipeline.rules.entities import EntityMatcher
from pipeline.rules.facts import FactCandidate, LabelRules, Statement, label_fact
from pipeline.rules.independence import (
    CopyEvidence,
    WireCredit,
    compile_wire_credits,
    evidence_groups,
    resolve_original,
)
from pipeline.rules.matchback import normalise_for_match, quote_in_text
from pipeline.schemas import Item, Registry, Source
from pipeline.schemas.story import MIN_PLACES_TO_PRINT, Bar, Fact

__all__ = [
    "ExtractionRequest",
    "ExtractionSource",
    "FactExtractor",
    "ProposedFact",
    "ProposedQuote",
    "SourceText",
    "VerifiedCandidate",
    "article_text_from_page",
    "run",
]

SourceOrigin = Literal["article", "excerpt"]

_FACT_TEXT_MAX = 300  # TRD §4.3
_NO_TIER = 99  # sorts after tier 1 and 2
_HTML_TYPES = ("text/html", "application/xhtml+xml")

# Parser diagnostics can include page text, even when a handler is attached directly.
_parser_log = logging.getLogger("trafilatura")
for _logger in (_parser_log, *_parser_log.getChildren()):
    _logger.disabled = True


# ---- The AI seam (T-M2-07) ------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ExtractionSource:
    """One evidence source as the extractor sees it (PROMPTS.md §3 `<source>`)."""

    item_id: str
    outlet: str
    published_at: datetime
    headline: str
    excerpt: str
    origin: SourceOrigin
    text: str = field(repr=False)  # the article text, or headline + excerpt when `excerpt`


@dataclass(frozen=True, slots=True)
class ExtractionRequest:
    """What `extract_facts` is asked about: one story's evidence sources.

    `event` is the candidate's event hint; `max_facts` is `budget.yaml` `max_facts_per_story`
    (the prompt asks for no more, and A4 truncates to it anyway).
    """

    candidate_id: str
    event: str
    max_facts: int
    sources: tuple[ExtractionSource, ...]


@dataclass(frozen=True, slots=True)
class ProposedQuote:
    """Words the extractor says one source states. `item_id` is the item named in the prompt."""

    item_id: str
    quote: str


@dataclass(frozen=True, slots=True)
class ProposedFact:
    """A fact as `extract_facts` proposes it (PROMPTS.md §3), before any check.

    `number` is the figure as written in a source (`number.raw`), None without one.
    """

    text: str
    entities: tuple[str, ...]
    number: str | None
    attributed_to: str | None
    stated_by: tuple[ProposedQuote, ...]
    unit_hint: str = ""


class FactExtractor(Protocol):
    """The `extract_facts` hook. TODO(T-M2-07): an implementation backed by `ctx.ai`.

    It returns the facts most important first. It may raise `ProviderError` or `QuotaExhausted`
    (the story then gets no facts) and `DeadlineReached` (the story is left unenriched).
    Nothing it returns is trusted: A4 truncates, matches every quote back to its source text
    and labels with rules, and the Print decision never sees it.
    """

    def extract(self, request: ExtractionRequest) -> Sequence[ProposedFact]: ...


# ---- Output ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SourceText:
    """The text one evidence item's facts are matched against. Memory only, never stored.

    `origin` is `article` (fetched page text) or `excerpt` (headline + excerpt: paywalled,
    robots.txt, failed fetch). `sha256` is the digest of the whitespace-normalised text, the
    only part that may go into a checkpoint (TRD §9.1).
    """

    item_id: str
    origin: SourceOrigin
    sha256: str
    text: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class VerifiedCandidate:
    """A candidate with the bar decided and, for a Print story, its facts labelled.

    A Story (TRD §4.4) also needs a section, headline and bullets that later blocks write, so
    A4's output is this smaller record; `facts` are final `Fact`s. `texts` holds one source text
    per counted evidence owner group (empty unless enriched); `extracted` is true only when an
    extractor ran for the story and its output went through match-back and labelling.
    """

    candidate_id: str
    event_hint: str
    item_ids: tuple[str, ...]
    places_found: int
    independent_count: int
    verified: bool
    bar: Bar
    facts: tuple[Fact, ...] = ()
    texts: Mapping[str, SourceText] = field(default_factory=dict, repr=False)
    extracted: bool = False
    copies: CopyEvidence = field(default_factory=CopyEvidence)

    def __post_init__(self) -> None:
        # The same invariant the Story schema checks (FR-BAR-01): a Print story is verified and
        # found in 2+ places. The bar rules enforce it; this stops a hand-built record lying.
        if self.verified != (self.independent_count >= 1):
            raise ValueError("verified must be true exactly when independent_count >= 1")
        if self.bar == "print" and not (self.verified and self.places_found >= MIN_PLACES_TO_PRINT):
            raise ValueError("bar = print needs verified and places_found >= 2 (FR-BAR-01)")


# ---- Article text ---------------------------------------------------------------------------


_PLAIN_DOCTYPE = re.compile(r"<!doctype\s+html\s*>")
_DOCTYPE_SUBSET = re.compile(r"<!doctype[^>\[]*\[")


def _declares_dtd(lowered: str, content_type: str | None) -> bool:
    """Whether the page has a DTD (TRD §12). In XHTML, anything but the plain `<!DOCTYPE html>`
    is one; in any page, so is a doctype with an internal subset."""
    if _DOCTYPE_SUBSET.search(lowered):
        return True
    media = ""
    if content_type is not None:
        message = Message()
        message["content-type"] = content_type
        media = message.get_content_type()
    if media == "text/html":
        return False
    return "<!doctype" in _PLAIN_DOCTYPE.sub("", lowered)


def article_text_from_page(content: bytes, content_type: str | None) -> str | None:
    """The main text of a fetched page, or None if it has none or is not a safe HTML page.

    Only HTML is read (a missing content type is accepted). A page that declares an entity
    (`<!ENTITY`) is refused, as feeds with a DTD are (TRD §12): trafilatura would not expand it,
    but nothing is gained by reading such a page. Whatever the parser does on hostile markup,
    the answer is "no text" (the excerpt is used instead), never an error.
    """
    if content_type is not None:
        message = Message()
        message["content-type"] = content_type
        if message.get_content_type() not in _HTML_TYPES:
            return None
    try:
        html = decode_file(content)
        # ASCII-only UTF-16 without a BOM can be mistaken for UTF-8 with embedded NULs.
        if "\0" in html and content_type is not None:
            charset = message.get_content_charset()
            if charset is not None and charset.startswith(("utf-16", "utf-32")):
                html = content.decode(charset)
        lowered = html.lower()
        if "\0" in html or "<!entity" in lowered or _declares_dtd(lowered, content_type):
            return None
        text = trafilatura.extract(
            html,
            include_comments=False,
            include_tables=False,
            include_images=False,
            include_links=False,
            fast=True,
        )
    except Exception:  # lxml and trafilatura can fail in many ways on hostile markup
        return None
    return text if text and text.strip() else None


def _digest(text: str) -> str:
    return hashlib.sha256(normalise_for_match(text).encode("utf-8")).hexdigest()


def _excerpt_text(item: Item) -> SourceText:
    text = f"{item.headline}\n{item.excerpt}".strip()
    return SourceText(item.id, "excerpt", _digest(text), text)


# ---- Setup ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class _Env:
    """Everything the rules need, built once per run from the config and the registry."""

    credits: tuple[WireCredit, ...]
    agency: AgencyRules
    evidence_owners: frozenset[str]
    sources: Mapping[str, Source]
    known: Mapping[str, Item]
    labels: LabelRules
    max_facts: int
    stop_words: tuple[str, ...]


def _build_env(ctx: RunContext, items: Iterable[Item], registry: Registry) -> _Env:
    registered = {s.id: s for s in registry.sources}
    known: dict[str, Item] = {}
    demoted: list[str] = []
    for item in items:
        if item.id in known:
            raise ValueError(f"item {item.id} appears more than once")
        source = registered.get(item.source_id)
        if source is not None and item.owner_group != source.owner_group:
            item = item.model_copy(update={"owner_group": source.owner_group})
        if item.role == "evidence" and (source is None or source.role != "evidence"):
            # Fail closed: only a source the registry in use now lists as evidence counts as
            # evidence. The item stays a place, as a discovery item, and never states a fact.
            item = item.model_copy(update={"role": "discovery"})
            demoted.append(item.id)
        known[item.id] = item
    if demoted:
        ctx.log.warn(
            "verify.unregistered_evidence",
            "evidence items of sources that are not evidence in the registry count as discovery",
            items=len(demoted),
            item_ids=demoted[:20],
        )
    # Wire credit rules use the seed registry's owner IDs. Follow a registered wire to its
    # current group so its own credit or an unlinked copy cannot add a stale place.
    current_groups: dict[str, set[str]] = {}
    for seed in ctx.config.seed_sources.sources:
        if seed.id in registered and seed.role == "evidence":
            current_groups.setdefault(seed.owner_group, set()).add(registered[seed.id].owner_group)
    merged_groups = {
        old: next(iter(groups)) for old, groups in current_groups.items() if len(groups) == 1
    }
    credits = tuple(
        replace(credit, owner_group=merged_groups[credit.owner_group])
        if credit.owner_group in merged_groups
        else credit
        for credit in compile_wire_credits(ctx.config.grouping.wire_credits)
    )
    evidence_owners = frozenset(s.owner_group for s in registry.sources if s.role == "evidence")
    # An item whose source left the registry is named by its source ID.
    outlets = {i.source_id: i.source_id for i in known.values()}
    outlets.update({s.id: s.name for s in registry.sources})
    labels = LabelRules(
        wire_credits=credits,
        evidence_owners=evidence_owners,
        matcher=EntityMatcher.from_config(ctx.config.aliases),
        outlets=outlets,
        lookup=known,
    )
    return _Env(
        credits=credits,
        agency=AgencyRules.from_config(ctx.config.grouping.agency_copies, merged_groups),
        evidence_owners=evidence_owners,
        sources=registered,
        known=known,
        labels=labels,
        max_facts=ctx.config.budget.max_facts_per_story,
        stop_words=tuple(ctx.config.aliases.stop_words),
    )


@dataclass(frozen=True)
class _Decided:
    candidate: Candidate
    items: tuple[Item, ...]
    decision: BarDecision
    copies: CopyEvidence = field(default_factory=CopyEvidence)


def _decide(candidate: Candidate, env: _Env) -> _Decided:
    """The bar for one candidate: a function of its items and the registry, nothing else."""
    try:
        items = tuple(env.known[item_id] for item_id in candidate.item_ids)
    except KeyError as missing:
        raise ValueError(
            f"candidate {candidate.candidate_id} names unknown item {missing.args[0]}"
        ) from None
    decision = assess_bar(
        items, wire_credits=env.credits, evidence_owners=env.evidence_owners, lookup=env.known
    )
    return _Decided(candidate, items, decision)


def _carry(
    decided: _Decided,
    *,
    facts: tuple[Fact, ...] = (),
    texts: Mapping[str, SourceText] | None = None,
    extracted: bool = False,
) -> VerifiedCandidate:
    d = decided.decision
    return VerifiedCandidate(
        candidate_id=decided.candidate.candidate_id,
        event_hint=decided.candidate.event_hint,
        item_ids=tuple(decided.candidate.item_ids),
        places_found=d.places_found,
        independent_count=d.independent_count,
        verified=d.verified,
        bar=d.bar,
        facts=facts,
        texts=texts or {},
        extracted=extracted,
        copies=decided.copies,
    )


# ---- Enrichment: article text, extraction, match-back, labels -------------------------------


@dataclass
class _Tally:
    """Counts for the run's `verify.fetch` and `verify.facts` log lines."""

    allowed: int = 0
    blocked_robots: int = 0
    paywalled: int = 0
    failed: int = 0
    extracted: int = 0
    matched: int = 0
    labels: Counter[str] = field(default_factory=Counter)
    # verify.copies: stories whose pages were read for copies.
    checked: int = 0
    with_evidence: int = 0
    lowered: int = 0
    now_forming: int = 0


def _evidence_picks(items: Sequence[Item], env: _Env) -> list[Item]:
    """One evidence item per counted owner group: tier 1 first, then the earliest (a4 step 1).

    Discovery items, dropped items and copies of discovery items are never picked: they cannot
    state a fact (FR-SRC-02). Items come back in publish order.
    """
    inside = {item.id for item in items}
    by_group: dict[str, dict[str, Item]] = {}
    for item in items:
        for group in evidence_groups(
            [item],
            wire_credits=env.credits,
            evidence_owners=env.evidence_owners,
            lookup=env.known,
        ):
            original, _ = resolve_original(item, env.known)
            # An original outside the candidate only gives the group (for counting): its text
            # and quotes are about some other story, so the copy in the candidate is read.
            pick = original if original.id in inside else item
            by_group.setdefault(group, {})[pick.id] = pick

    def rank(item: Item) -> tuple[int, str, str]:
        source = env.sources.get(item.source_id)
        tier = source.tier if source is not None and source.tier is not None else _NO_TIER
        return (tier, item.published_at.isoformat(), item.id)

    picked = [min(group_items.values(), key=rank) for group_items in by_group.values()]
    return sorted(picked, key=lambda i: (i.published_at.isoformat(), i.id))


def _source_text(
    ctx: RunContext, item: Item, env: _Env, fetcher: SafeFetcher, tally: _Tally
) -> SourceText:
    """The text to match `item`'s facts against (FR-SRC-09)."""
    source = env.sources.get(item.source_id)
    if source is not None and source.paywalled:
        # Only what a reader sees without paying: the feed's own headline and excerpt.
        tally.paywalled += 1
        return _excerpt_text(item)
    ctx.check_deadline()
    try:
        response = fetcher.fetch(item.url)
    except RobotsDisallowedError:
        tally.blocked_robots += 1
        return _excerpt_text(item)
    except SourceFetchError as error:
        tally.failed += 1
        ctx.log.debug("verify.fetch_failed", item_id=item.id, error_type=type(error).__name__)
        return _excerpt_text(item)
    text = article_text_from_page(response.content, response.content_type)
    if text is None:
        tally.failed += 1
        ctx.log.debug("verify.fetch_failed", item_id=item.id, error_type="NoArticleText")
        return _excerpt_text(item)
    tally.allowed += 1
    return SourceText(item.id, "article", _digest(text), text)


def _clean(proposal: ProposedFact) -> tuple[str, tuple[str, ...], str | None, str | None]:
    text = proposal.text.strip()
    entities = tuple(e.strip() for e in proposal.entities if e.strip())
    number = (proposal.number or "").strip() or None
    attributed_to = (proposal.attributed_to or "").strip() or None
    return text, entities, number, attributed_to


def _match_and_label(
    proposals: Sequence[ProposedFact],
    texts: Mapping[str, SourceText],
    env: _Env,
    copies: CopyEvidence,
) -> list[Fact]:
    """FR-BAR-07 and the labels for the proposals already cut to `max_facts_per_story`.

    A fact is counted with the same copy evidence as the bar (TRD §7.2), so two copies of one
    agency report never confirm a fact."""
    labels = replace(env.labels, copies=copies)
    facts: list[Fact] = []
    for index, proposal in enumerate(proposals, start=1):
        text, entities, number, attributed_to = _clean(proposal)
        if not text or len(text) > _FACT_TEXT_MAX:
            continue
        statements: list[Statement] = []
        for quoted in proposal.stated_by:
            source = texts.get(quoted.item_id)
            if source is None:  # an item that was not sent as a source
                continue
            item = env.known[quoted.item_id]
            if quote_in_text(quoted.quote, (source.text, item.headline, item.excerpt)):
                statements.append(Statement(item, quoted.quote))
        if not statements:
            continue  # nothing in any source's text: the AI invented it
        candidate = FactCandidate(
            f"f{index}", text, entities, number, attributed_to, tuple(statements)
        )
        try:
            fact = label_fact(candidate, labels, name_stop_words=env.stop_words)
        except pydantic.ValidationError:
            continue  # a proposal the Fact schema cannot hold is not a fact
        if fact is not None:
            facts.append(fact)
    return facts


def _request(
    decided: _Decided, picks: Sequence[Item], texts: Mapping[str, SourceText], env: _Env
) -> ExtractionRequest:
    return ExtractionRequest(
        candidate_id=decided.candidate.candidate_id,
        event=decided.candidate.event_hint,
        max_facts=env.max_facts,
        sources=tuple(
            ExtractionSource(
                item_id=item.id,
                outlet=env.labels.outlets[item.source_id],
                published_at=item.published_at,
                headline=item.headline,
                excerpt=item.excerpt,
                origin=texts[item.id].origin,
                text=texts[item.id].text,
            )
            for item in picks
        ),
    )


def _read_pages(
    ctx: RunContext, decided: _Decided, env: _Env, fetcher: SafeFetcher, tally: _Tally
) -> tuple[list[Item], dict[str, SourceText], _Decided]:
    """The article text of every evidence pick of a Print story, and the bar counted again with
    what the pages say about agency copies (TRD §7.2, rules/copies.py).

    The pages are the ones the story needs anyway, so nothing is fetched twice. Only article
    pages are read for copies: a source that is paywalled, blocked by robots.txt or could not be
    downloaded gives its excerpt, which says nothing here, and counting stays as it was. The
    evidence only merges owner groups, so the new bar can be lower than the old one and never
    higher. All or nothing: a deadline raised while fetching leaves the story as decided."""
    picks = _evidence_picks(decided.items, env)
    texts = {item.id: _source_text(ctx, item, env, fetcher, tally) for item in picks}
    tally.checked += 1
    copies = find_copies({i: t.text for i, t in texts.items() if t.origin == "article"}, env.agency)
    if copies.empty:
        return picks, texts, decided
    tally.with_evidence += 1
    counted = assess_bar(
        decided.items,
        wire_credits=env.credits,
        evidence_owners=env.evidence_owners,
        lookup=env.known,
        copies=copies,
    )
    before = decided.decision
    if (counted.places_found, counted.independent_count) != (
        before.places_found,
        before.independent_count,
    ):
        tally.lowered += 1
    if counted.bar != before.bar:
        tally.now_forming += 1
    return picks, texts, replace(decided, decision=counted, copies=copies)


def _enrich(
    ctx: RunContext,
    decided: _Decided,
    env: _Env,
    picks: Sequence[Item],
    texts: Mapping[str, SourceText],
    extractor: FactExtractor | None,
    tally: _Tally,
) -> VerifiedCandidate:
    """Facts for one Print story whose pages `_read_pages` fetched. All or nothing: a deadline
    raised anywhere in here leaves the story as the bar decided it, with no texts and no facts."""
    facts: list[Fact] = []
    extracted = False
    if extractor is not None:
        ctx.check_deadline()
        try:
            proposals = list(extractor.extract(_request(decided, picks, texts, env)))
        except (ProviderError, QuotaExhausted) as error:
            # The AI is unavailable: no facts, the story still prints (a4-verifier.md Part 2).
            ctx.log.warn(
                "verify.ai_unavailable",
                "no facts for this story",
                candidate_id=decided.candidate.candidate_id,
                error_type=type(error).__name__,
            )
        else:
            extracted = True
            tally.extracted += len(proposals)
            # Cut before match-back, most important first (a4-verifier.md Part 2 step 3).
            facts = _match_and_label(proposals[: env.max_facts], texts, env, decided.copies)
    ctx.check_deadline()
    tally.matched += len(facts)
    tally.labels.update(fact.label for fact in facts)
    return _carry(decided, facts=tuple(facts), texts=texts, extracted=extracted)


def _select_for_facts(decided: Sequence[_Decided]) -> list[int]:
    """Which decided candidates are enriched: the Print stories, in input order.

    TODO(T-M2-15): select-then-enrich (score bounds, Forming cap, unchanged repeats). Forming
    stories get no texts or facts until then.
    """
    return [n for n, d in enumerate(decided) if d.decision.bar == "print"]


# ---- The agent ------------------------------------------------------------------------------


def run(
    ctx: RunContext,
    inp: Iterable[Candidate],
    items: Iterable[Item],
    registry: Registry,
    *,
    fetcher: SafeFetcher | None = None,
    extractor: FactExtractor | None = None,
    proposer: FactExtractor | None = None,
) -> list[VerifiedCandidate]:
    """The agent entry point (TRD §5.2): every candidate with its bar, and Print stories with
    their article texts and labelled facts.

    `items` are every item of the edition (A2's output), so `republished_of` links resolve;
    `registry` gives each source's owner group, tier, name, role and paywall flag. `fetcher`
    defaults to a `SafeFetcher` for this run. `extractor` is the `extract_facts` hook (module doc)
    and is ignored when `ctx.no_ai` is set. `proposer` supplies fact proposals that are not AI
    output (stubs in tests): it is used whatever `ctx.no_ai` says, and its proposals go through
    the same truncation, match-back and labelling, so the rules run with the AI off too. The
    result keeps the input order.
    """
    if ctx.block != "a4_verifier":
        ctx = ctx.for_step("a4_verifier")
    candidates = list(inp)
    env = _build_env(ctx, items, registry)
    active = proposer if proposer is not None else (None if ctx.no_ai else extractor)

    # Part 1: the bar, for every candidate. Cheap and rules only, so the deadline never gates it.
    decided: list[_Decided] = []
    for candidate in candidates:
        one = _decide(candidate, env)
        decided.append(one)
        ctx.log.info(
            "verify.story",
            candidate_id=candidate.candidate_id,
            places_found=one.decision.places_found,
            independent_count=one.decision.independent_count,
            bar=one.decision.bar,
        )
    result = [_carry(d) for d in decided]

    # Part 2: article text and facts, for the stories that will be shown.
    tally = _Tally()
    selected = _select_for_facts(decided)
    unenriched = 0
    if selected:
        used = SafeFetcher.from_context(ctx) if fetcher is None else fetcher
        try:
            for position, n in enumerate(selected):
                try:
                    ctx.check_deadline()
                    picks, texts, refined = _read_pages(ctx, decided[n], env, used, tally)
                    decided[n] = refined  # page evidence can only lower the bar
                    result[n] = _carry(refined)
                    if refined.decision.bar == "print":
                        result[n] = _enrich(ctx, refined, env, picks, texts, active, tally)
                except DeadlineReached:
                    unenriched = len(selected) - position
                    break
        finally:
            if fetcher is None:
                used.close()

    ctx.log.info(
        "verify.fetch",
        allowed=tally.allowed,
        blocked_robots=tally.blocked_robots,
        paywalled=tally.paywalled,
        failed=tally.failed,
    )
    ctx.log.info(
        "verify.copies",
        checked=tally.checked,
        with_evidence=tally.with_evidence,
        lowered=tally.lowered,
        forming=tally.now_forming,
    )
    ctx.log.info(
        "verify.facts",
        extracted=tally.extracted,
        matched=tally.matched,
        discarded=tally.extracted - tally.matched,
        labels=dict(tally.labels),
        paragraphs_deduped=0,  # T-M2-15
    )
    if unenriched:
        ctx.log.warn(
            "verify.deadline",
            "step time ran out: every story keeps its bar, unfinished ones carry no facts",
            candidates=len(candidates),
            unenriched=unenriched,
        )
    return result
