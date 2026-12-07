"""A7 Writer: drafts from labelled facts for A8 to audit (docs/blocks/a7-writer.md)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

from pydantic import ValidationError

from pipeline.agents.a4_verifier import VerifiedCandidate
from pipeline.agents.a6_editor import Layout
from pipeline.ai.jobs import WriteStory, write_story_values
from pipeline.ai.prompt_loader import escape_source_tags
from pipeline.config import BudgetConfig
from pipeline.context import RunContext
from pipeline.errors import DeadlineReached, ProviderError, QuotaExhausted
from pipeline.rules.independence import resolve_original
from pipeline.rules.matchback import normalise_for_match
from pipeline.schemas import Brief, Fact, Item, Registry, SourceRef
from pipeline.schemas.common import QualityLevel
from pipeline.schemas.story import TimelineEntry


@dataclass(frozen=True, slots=True)
class StoryUpdate:
    """Historian context for an update, keyed by candidate ID in WriterInput."""

    summary_of_change: str
    timeline: Sequence[TimelineEntry]


@dataclass(frozen=True, slots=True, kw_only=True)
class WriterInput:
    layout: Layout
    candidates: Mapping[str, VerifiedCandidate]
    items: Sequence[Item]
    quality_level: QualityLevel
    registry: Registry | None = None
    updates: Mapping[str, StoryUpdate] = field(default_factory=dict)
    # On a rewrite, include only the requested IDs. Empty notes mean a rule failure.
    reviewer_notes: Mapping[str, Sequence[str]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Draft:
    """Unaudited copy and the actual writer's provenance for A8's reviewer exclusions."""

    headline: str
    bullets: tuple[str, ...]
    brief: Brief | None
    sources: tuple[SourceRef, ...]
    ai_provider: str
    writer_slot: str
    writer_maker: str
    written_by: Literal["ai"] = "ai"


@dataclass(frozen=True, slots=True)
class WriterResult:
    drafts: dict[str, Draft]
    fallback_marked: tuple[str, ...]


def fact_row(fact: Fact, outlets: Mapping[str, str]) -> dict[str, str]:
    """The labelled fact row shared by the writer and the reviewer."""
    row = {"label": fact.label.replace("_", " ").upper(), "text": fact.text}
    if fact.claimed_by is not None:
        row["claimed_by"] = fact.claimed_by
    if fact.values:
        figures = []
        for figure in fact.values:
            value = str(figure.value).removesuffix(".0")
            unit = figure.unit or ""
            if unit and unit != "%":
                unit = " " + unit
            figures.append(f"{value}{unit} ({outlets[figure.source_item_id]})")
        row["values"] = "; ".join(figures)
    return row


def evidence_rows(
    candidate: VerifiedCandidate,
    items: Sequence[Item],
    outlets: Mapping[str, str],
    budget: BudgetConfig,
) -> list[dict[str, str]]:
    # Use the same four-character token estimate as the router. The budget applies across
    # all sources and counts escaped paragraph text and separators.
    short = budget.batching.short_writer_context
    tokens = budget.batching.writer_context_tokens if short else budget.paragraph_token_budget
    remaining = tokens * 4
    dedupe = short or budget.paragraph_dedupe.enabled
    ranked: list[tuple[int, str, str, str]] = []
    paragraphs: dict[str, list[str]] = {item.id: [] for item in items}
    for item in items:
        source_text = candidate.texts.get(item.id)
        body = (
            source_text.text
            if source_text is not None and source_text.origin == "article"
            else item.excerpt
        )
        linked = [
            normalise_for_match(fact.text).casefold()
            for fact in candidate.facts
            if item.id in fact.source_item_ids
        ]
        for line in body.splitlines():
            paragraph = line.strip()
            if paragraph:
                normalised = normalise_for_match(paragraph).casefold()
                score = sum(text in normalised for text in linked)
                ranked.append((score, item.id, paragraph, normalised))

    seen: set[str] = set()
    for _, item_id, paragraph, normalised in sorted(ranked, key=lambda row: row[0], reverse=True):
        cost = len(escape_source_tags(paragraph)) + 1
        if cost > remaining or (dedupe and normalised in seen):
            continue
        paragraphs[item_id].append(paragraph)
        seen.add(normalised)
        remaining -= cost

    return [
        {
            "item_id": item.id,
            "outlet": outlets[item.id],
            "published_at": item.published_at.isoformat(),
            "headline": item.headline,
            "relevant_paragraphs": "\n".join(paragraphs[item.id]),
        }
        for item in items
    ]


def _write_story(
    ctx: RunContext,
    inp: WriterInput,
    candidate: VerifiedCandidate,
    items: Mapping[str, Item],
    names: Mapping[str, str],
    deadline: datetime,
    *,
    short_brief: bool,
    card_only: bool,
) -> Draft | None:
    if not candidate.facts:
        return None
    evidence = [
        item
        for item_id in candidate.item_ids
        if (item := items.get(item_id)) is not None
        and item.kept
        and item.role == "evidence"
        and item.source_id in names
        and resolve_original(item, items)[1]
    ]
    outlets = {item.id: names[item.source_id] for item in evidence}
    if any(set(fact.source_item_ids) - outlets.keys() for fact in candidate.facts):
        return None

    key = candidate.candidate_id
    update = inp.updates.get(key)
    limits = ctx.config.limits
    few_facts = len(candidate.facts) <= limits.ai_draft.few_facts_threshold
    what = limits.short_brief.what if short_brief or few_facts else limits.brief.what
    values = write_story_values(
        section=inp.layout.stories[key].section,
        facts=[fact_row(fact, outlets) for fact in candidate.facts],
        evidence=evidence_rows(candidate, evidence, outlets, ctx.config.budget),
        short_brief=short_brief or card_only,
        few_facts=few_facts,
        bullet_max=min(len(candidate.facts), limits.bullets.count, 3),
        what_words=(limits.ai_draft.few_facts_what_min_words if few_facts else what.min, what.max),
        summary_of_change=update.summary_of_change if update is not None else None,
        timeline=[{"at": entry.at.isoformat(), "text": entry.text} for entry in update.timeline]
        if update is not None
        else (),
        reviewer_notes=inp.reviewer_notes.get(key, ()),
    )
    if card_only:
        # The compact wire schema requires w even when the story has no brief.
        values["short_brief_what"] = '(Card only: use "Card only" for w instead of a paragraph.)'

    started = ctx.now()
    if started >= deadline:
        raise DeadlineReached("writer deadline reached")
    outcome = ctx.ai.run("write_story", values, deadline=deadline)
    output = outcome.output
    assert isinstance(output, WriteStory)
    brief = None
    if not card_only:
        brief = Brief(
            what=output.brief.what,
            why=None if short_brief else output.brief.why,
            numbers=[f.id for f in candidate.facts if f.value is not None or f.values],
            confirmed=[f.id for f in candidate.facts if f.label == "confirmed"],
            claimed=[f.id for f in candidate.facts if f.label == "claim"],
        )
    sources = tuple(
        SourceRef(
            item_id=item.id,
            outlet=outlets[item.id],
            title=item.headline,
            url=item.url,
            published_at=item.published_at,
            why="Evidence report",
        )
        for item in evidence
    )
    usage = outcome.usage
    ctx.log.info(
        "write.story",
        id=key,
        quality_level=inp.quality_level,
        provider=outcome.provider,
        tokens=usage.input_tokens + usage.output_tokens,
        ms=int((ctx.now() - started).total_seconds() * 1000),
    )
    return Draft(
        output.headline,
        tuple(output.bullets),
        brief,
        sources,
        outcome.provider,
        outcome.slot,
        outcome.maker,
    )


def selected_stories(ctx: RunContext, inp: WriterInput) -> list[tuple[str, bool, bool]]:
    """Return (story ID, short brief, card only) in display order."""
    caps = ctx.config.sections
    rank_limit = ctx.config.budget.ladder.short_brief_from_rank
    return [
        *((key, False, False) for key in inp.layout.trending),
        *(
            (key, inp.quality_level >= 2 and rank >= rank_limit, False)
            for section in caps.sections
            for rank, key in enumerate(inp.layout.sections.get(section.id, ()), 1)
        ),
        *((key, False, inp.quality_level >= 1) for key in inp.layout.forming[: caps.forming_cap]),
    ]


def run(ctx: RunContext, inp: WriterInput) -> WriterResult:
    """Draft the selected stories in display order, preserving the layout and bar decisions.

    For a rewrite, keep the original layout and pass reviewer_notes for the requested IDs.
    This keeps each story's original rank for brief selection.
    """
    if ctx.block != "a7_writer":
        ctx = ctx.for_step("a7_writer")
    deadline = min(
        ctx.step_deadline,
        ctx.deadline - timedelta(minutes=ctx.config.budget.fallback_before_cutoff_min),
    )
    selected = selected_stories(ctx, inp)
    if inp.reviewer_notes:
        selected = [entry for entry in selected if entry[0] in inp.reviewer_notes]
    registry = inp.registry if inp.registry is not None else ctx.config.seed_sources
    names = {source.id: source.name for source in registry.sources if source.role == "evidence"}
    items = {item.id: item for item in inp.items}
    drafts: dict[str, Draft] = {}
    fallback: list[str] = []
    for i, (key, short, card) in enumerate(selected):
        if inp.quality_level == 4 or ctx.no_ai or ctx.now() >= deadline:
            fallback.extend(entry[0] for entry in selected[i:])
            break
        try:
            draft = _write_story(
                ctx,
                inp,
                inp.candidates[key],
                items,
                names,
                deadline,
                short_brief=short,
                card_only=card,
            )
        except DeadlineReached:
            ctx.log.warn("write.deadline", id=key)
            fallback.extend(entry[0] for entry in selected[i:])
            break
        except (ProviderError, QuotaExhausted, ValidationError) as error:
            ctx.log.warn("write.fallback", id=key, error_type=type(error).__name__)
            draft = None
        if draft is None:
            fallback.append(key)
        else:
            drafts[key] = draft

    ctx.log.info("write.end", written=len(drafts), fallback_marked=len(fallback))
    return WriterResult(drafts, tuple(fallback))
