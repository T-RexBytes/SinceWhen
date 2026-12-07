"""A6 Editor: sections, Trending, caps and ranking (docs/blocks/a6-editor.md)."""

import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from datetime import datetime
from urllib.parse import unquote, urlsplit

from pipeline.agents.a4_verifier import VerifiedCandidate
from pipeline.config import SectionId, SectionsConfig
from pipeline.context import RunContext
from pipeline.rules.grouping import DoubtfulGroup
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


def _evidence_coverage(items: Iterable[Item], owner_by_source: Mapping[str, str]) -> int:
    return len(
        {
            owner_by_source.get(item.source_id, item.owner_group)
            for item in items
            if item.role == "evidence"
        }
    )


def _is_soft_item(
    item: Item, path_segments: AbstractSet[str], headline_patterns: Sequence[re.Pattern[str]]
) -> bool:
    segments = unquote(urlsplit(item.url).path).casefold().split("/")
    return not path_segments.isdisjoint(segments) or any(
        pattern.search(normalise_for_match(item.headline)) for pattern in headline_patterns
    )


def _section(
    candidate: VerifiedCandidate,
    items: Sequence[Item],
    evidence: Sequence[Item],
    config: SectionsConfig,
    world_news_sources: AbstractSet[str],
    general_or_business_sources: AbstractSet[str],
) -> SectionId:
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
    names_tech_topic = any(
        _matches_term(text, topic)
        if topic == "AI"
        else _matches_term(folded_text, normalise_for_match(topic).casefold())
        for topic in config.tech_topics
    )
    no_tech_signal = (
        not names_tech_topic
        and bool(evidence)
        and all(item.source_id in general_or_business_sources for item in evidence)
    )
    if no_tech_signal:
        # "Arrest update", "windows unveiled", "FBI agent": everyday words in general news.
        matches -= {"tech", "tools_agents"}
    if "tech" in matches:
        matches.discard("tools_agents")
        if "industry_policy" in matches:
            matches.discard("tech")

    tech_topic = names_tech_topic and not matches
    if (
        not matches
        and not tech_topic
        and any(
            item.source_id in world_news_sources and "world" in item.section_hints
            for item in evidence
        )
    ):
        return "world"

    general_or_business_only = no_tech_signal and not matches
    eligible = [
        section.id
        for section in config.sections
        if (not matches or section.id in matches)
        and (not tech_topic or section.id != "world")
        and (not general_or_business_only or section.id in {"world", "industry_policy"})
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
    doubtful_groups: Iterable[DoubtfulGroup] = (),
    accept_forming: Callable[[str], bool] | None = None,
) -> Layout:
    """Rank A4's candidates using the edition's items and A4's Print/Forming decisions.

    Until A5 supplies continuity, candidates start at their earliest item's publication time
    and have no update bonus unless their ID is supplied in `updates_of_important`.
    Use the edition's registry for outlet categories when supplied, otherwise use the seed list.
    Use doubtful groups for coverage and topic caps. When supplied, `accept_forming` checks
    whether a card can be written before it occupies a Forming slot.
    """
    if ctx.block != "a6_editor":
        ctx = ctx.for_step("a6_editor")
    candidates = list(inp)
    require_unique([candidate.candidate_id for candidate in candidates], "candidate ID")
    by_id = {candidate.candidate_id: candidate for candidate in candidates}
    items_by_id = {item.id: item for item in items}
    config = ctx.config.sections
    sources = registry.sources if registry is not None else ctx.config.seed_sources.sources
    owner_by_source = {source.id: source.owner_group for source in sources}
    world_news_sources = {
        source.id
        for source in sources
        if source.role == "evidence" and source.category in {"wire", "general"}
    }
    general_or_business_sources = world_news_sources | {
        source.id
        for source in sources
        if source.role == "evidence" and source.category == "business"
    }
    topic_by_item: dict[str, int] = {}
    topic_coverage: dict[int, int] = {}
    for group_index, group in enumerate(doubtful_groups):
        group_items = group.item_ids
        topic_by_item.update((item_id, group_index) for item_id in group_items)
        topic_coverage[group_index] = _evidence_coverage(
            (items_by_id[item_id] for item_id in group_items), owner_by_source
        )
    path_segments = {pattern.strip("/") for pattern in config.soft_news.url_path_patterns}
    headline_patterns = [
        re.compile(pattern, re.IGNORECASE) for pattern in config.soft_news.headline_patterns
    ]
    now = ctx.now()

    stories: dict[str, EditedStory] = {}
    topics: dict[str, int] = {}
    soft: set[str] = set()
    for candidate in candidates:
        members = [items_by_id[item_id] for item_id in candidate.item_ids]
        evidence = [item for item in members if item.role == "evidence"]
        topic = next((topic_by_item[i] for i in candidate.item_ids if i in topic_by_item), None)
        key = candidate.candidate_id
        if topic is None:
            coverage = _evidence_coverage(evidence, owner_by_source)
        else:
            topics[key] = topic
            coverage = topic_coverage[topic]
        if 2 * sum(
            _is_soft_item(item, path_segments, headline_patterns) for item in evidence
        ) > len(evidence):
            soft.add(key)
        first_seen = min(item.published_at for item in members)
        stories[key] = EditedStory(
            section=_section(
                candidate,
                members,
                evidence,
                config,
                world_news_sources,
                general_or_business_sources,
            ),
            first_seen=first_seen,
            rank_score=score(
                config.scoring,
                independent_count=candidate.independent_count,
                places_found=candidate.places_found,
                first_seen=first_seen,
                now=now,
                update_of_important=key in updates_of_important,
                confirmed_facts=sum(fact.label == "confirmed" for fact in candidate.facts),
                coverage=coverage,
                soft_news=key in soft,
            ),
        )

    ranked = sorted(
        stories, key=lambda key: (-stories[key].rank_score, stories[key].first_seen, key)
    )
    print_topics: Counter[int] = Counter()
    printed: list[str] = []
    over_topic = 0
    for key in ranked:
        if by_id[key].bar != "print":
            continue
        topic = topics.get(key)
        if topic is not None:
            if print_topics[topic] >= config.max_per_topic:
                over_topic += 1
                continue
            print_topics[topic] += 1
        printed.append(key)

    trending = sorted(printed, key=soft.__contains__)[: config.trending_size]
    trending_ids = set(trending)
    sections: dict[SectionId, list[str]] = {section.id: [] for section in config.sections}
    for key in printed:
        if key in trending_ids:
            continue
        section = sections[stories[key].section]
        if len(section) < config.section_cap:
            section.append(key)

    shown_print = [*trending, *(key for ids in sections.values() for key in ids)]
    shown_print_topics = {topics[key] for key in shown_print if key in topics}
    forming_topics: Counter[int] = Counter()
    forming: list[str] = []
    unwritten = 0
    for key in sorted(
        (key for key in ranked if by_id[key].bar == "forming"), key=soft.__contains__
    ):
        topic = topics.get(key)
        if topic is not None and (
            topic in shown_print_topics or forming_topics[topic] >= config.max_per_topic
        ):
            over_topic += 1
            continue
        if len(forming) >= config.forming_cap:
            continue
        if accept_forming is not None and not accept_forming(key):
            unwritten += 1
            continue
        forming.append(key)
        if topic is not None:
            forming_topics[topic] += 1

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
        over_cap=len(stories) - len(shown_print) - len(forming) - over_topic - unwritten,
        over_topic=over_topic,
        ai_tiebreaks=0,
    )
    return Layout(trending, sections, forming, stories)
