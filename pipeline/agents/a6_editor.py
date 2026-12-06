"""A6 Editor: sections, Trending, caps and ranking (docs/blocks/a6-editor.md)."""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from datetime import datetime

from pipeline.agents.a4_verifier import VerifiedCandidate
from pipeline.config import SectionId, SectionsConfig
from pipeline.context import RunContext
from pipeline.rules.matchback import normalise_for_match
from pipeline.rules.scoring import score
from pipeline.schemas import Item, Registry
from pipeline.schemas.common import require_unique


@dataclass(frozen=True, slots=True)
class EditedStory:
    section: SectionId
    first_seen: datetime
    rank_score: float
    important: bool = False


@dataclass(frozen=True, slots=True)
class Layout:
    """IDs in display order, with editorial metadata for each input candidate."""

    trending: list[str]
    sections: dict[SectionId, list[str]]
    forming: list[str]
    stories: dict[str, EditedStory]


def _hint_counts(items: Iterable[Item]) -> Counter[SectionId]:
    # Count each source once per hint, even if it published several items about the story.
    return Counter(
        section
        for _, section in {(item.source_id, hint) for item in items for hint in item.section_hints}
    )


def _resolve_section_tie(tied: Sequence[SectionId], evidence: Sequence[Item]) -> SectionId:
    # TODO(T-M2-08): try section_tiebreak here, then use the rule-only fallback below.
    evidence_hints = _hint_counts(evidence)
    return max(tied, key=evidence_hints.__getitem__)


def _matches_term(text: str, term: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text) is not None


def _section(
    candidate: VerifiedCandidate,
    items: Sequence[Item],
    config: SectionsConfig,
    world_news_sources: AbstractSet[str],
) -> SectionId:
    evidence = [item for item in items if item.role == "evidence"]
    headlines = [candidate.event_hint, *(item.headline for item in evidence)]
    text = "\n".join(normalise_for_match(headline) for headline in headlines)
    folded_text = text.casefold()
    matches = {
        section.id
        for section in config.sections
        if any(
            _matches_term(folded_text, normalise_for_match(keyword).casefold())
            for keyword in section.keywords
        )
    }
    if "tech" in matches:
        matches.discard("tools_agents")
        if "industry_policy" in matches:
            matches.discard("tech")

    tech_topic = False
    if not matches:
        tech_topic = any(
            _matches_term(text, topic)
            if topic == "AI"
            else _matches_term(folded_text, normalise_for_match(topic).casefold())
            for topic in config.tech_topics
        )
        if not tech_topic and any(
            item.source_id in world_news_sources and "world" in item.section_hints
            for item in evidence
        ):
            return "world"

    eligible = [
        section.id
        for section in config.sections
        if (not matches or section.id in matches) and (not tech_topic or section.id != "world")
    ]
    hints = _hint_counts(items)
    most_hints = max(hints[section] for section in eligible)
    tied = [section for section in eligible if hints[section] == most_hints]
    if len(tied) == 1:
        return tied[0]
    if tech_topic:
        return "tech"
    if not matches and "world" in tied:
        if any(item.source_id in world_news_sources for item in evidence):
            return "world"
        tied.remove("world")
    return _resolve_section_tie(tied, evidence)


def run(
    ctx: RunContext,
    inp: Iterable[VerifiedCandidate],
    items: Iterable[Item],
    *,
    registry: Registry | None = None,
    updates_of_important: AbstractSet[str] = frozenset(),
) -> Layout:
    """Rank A4's candidates using the edition's items and A4's Print/Forming decisions.

    Until A5 supplies continuity, candidates start at their earliest item's publication time
    and have no update bonus unless their ID is supplied in `updates_of_important`.
    Use the edition's registry for outlet categories when supplied, otherwise use the seed list.
    """
    if ctx.block != "a6_editor":
        ctx = ctx.for_step("a6_editor")
    candidates = list(inp)
    require_unique([candidate.candidate_id for candidate in candidates], "candidate ID")
    by_id = {candidate.candidate_id: candidate for candidate in candidates}
    items_by_id = {item.id: item for item in items}
    config = ctx.config.sections
    sources = registry.sources if registry is not None else ctx.config.seed_sources.sources
    world_news_sources = {
        source.id
        for source in sources
        if source.role == "evidence" and source.category in {"wire", "general"}
    }
    now = ctx.now()

    stories: dict[str, EditedStory] = {}
    for candidate in candidates:
        members = [items_by_id[item_id] for item_id in candidate.item_ids]
        first_seen = min(item.published_at for item in members)
        stories[candidate.candidate_id] = EditedStory(
            section=_section(candidate, members, config, world_news_sources),
            first_seen=first_seen,
            rank_score=score(
                config.scoring,
                independent_count=candidate.independent_count,
                places_found=candidate.places_found,
                first_seen=first_seen,
                now=now,
                update_of_important=candidate.candidate_id in updates_of_important,
                confirmed_facts=sum(fact.label == "confirmed" for fact in candidate.facts),
            ),
        )

    ranked = sorted(
        stories, key=lambda key: (-stories[key].rank_score, stories[key].first_seen, key)
    )
    printed = [key for key in ranked if by_id[key].bar == "print"]
    trending = printed[: config.trending_size]
    sections: dict[SectionId, list[str]] = {section.id: [] for section in config.sections}
    for key in printed[config.trending_size :]:
        section = sections[stories[key].section]
        if len(section) < config.section_cap:
            section.append(key)
    forming = [key for key in ranked if by_id[key].bar == "forming"][: config.forming_cap]

    important = [
        *trending,
        *(key for ids in sections.values() for key in ids[: config.important_top_n]),
    ]
    for key in important:
        stories[key] = replace(stories[key], important=True)

    per_section_counts = {section: len(ids) for section, ids in sections.items()}
    ctx.log.info(
        "edit.end",
        per_section_counts=per_section_counts,
        trending=len(trending),
        forming=len(forming),
        over_cap=len(stories) - len(trending) - sum(per_section_counts.values()) - len(forming),
        ai_tiebreaks=0,
    )
    return Layout(trending, sections, forming, stories)
