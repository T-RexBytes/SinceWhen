"""Fact, Story, Brief and SourceRef (TRD §4.3 to §4.5).

The model checks keep each story internally consistent. They restate the docs; they never
decide anything: labels come from `rules/` (TRD §7.6) and the print decision from A4.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from pipeline.schemas.common import (
    Contract,
    EditionKey,
    FactId,
    HttpsUrl,
    ItemId,
    NonNegativeInt,
    SectionId,
    StoryId,
    Text,
    UtcDatetime,
    require_unique,
)

FactLabel = Literal["confirmed", "figures_differ", "claim"]
StoryStatus = Literal["new", "update"]
Bar = Literal["print", "forming"]
WrittenBy = Literal["ai", "plain"]

# FR-BAR-01: printed only if found in 2+ independent places (and verified).
MIN_PLACES_TO_PRINT = 2


class FactValue(Contract):
    """One source's value for a `figures_differ` fact (FR-BAR-05)."""

    value: float
    unit: Text | None
    source_item_id: ItemId


class Fact(Contract):
    """A labelled statement taken from evidence text (TRD §4.3, §7.6)."""

    id: FactId
    text: Annotated[Text, Field(max_length=300)]
    entities: list[Text]
    value: float | None  # normalised number (TRD §7.4)
    unit: Text | None
    label: FactLabel
    claimed_by: Text | None
    values: list[FactValue]
    # Evidence items only; FR-BAR-07: every fact is found in at least one source's text.
    source_item_ids: Annotated[list[ItemId], Field(min_length=1)]

    @model_validator(mode="after")
    def _label_fields(self) -> Self:
        require_unique(self.source_item_ids, "source_item_ids")
        if (self.label == "claim") != (self.claimed_by is not None):
            raise ValueError("claimed_by is required for a claim and must be null otherwise")
        if self.label == "figures_differ":
            if len(self.values) < 2:
                raise ValueError("a figures_differ fact needs at least 2 values")
        elif self.values:
            raise ValueError("values must be empty unless the label is figures_differ")
        if self.label == "confirmed" and len(self.source_item_ids) < 2:
            raise ValueError("a confirmed fact needs at least 2 evidence items")
        for entry in self.values:
            if entry.source_item_id not in self.source_item_ids:
                raise ValueError(
                    f"values: {entry.source_item_id!r} is not one of the fact's source_item_ids"
                )
        return self


class TimelineEntry(Contract):
    """One step in an updated story's history (FR-CON-02)."""

    at: UtcDatetime
    text: Text


class Brief(Contract):
    """The story page text (TRD §4.5). A short brief (quality level 2) has `why` null."""

    what: Text
    why: Text | None
    numbers: list[FactId]  # facts with a value, for the key numbers table
    confirmed: list[FactId]
    claimed: list[FactId]


class SourceRef(Contract):
    """A published source line (TRD §4.5). Evidence only (FR-SRC-02)."""

    outlet: Text
    url: HttpsUrl
    title: Text
    published_at: UtcDatetime
    why: Annotated[Text, Field(max_length=100)]  # FR-SRC-08
    item_id: ItemId


class MemoryStory(Contract):
    """A story as kept in Story Memory: a `Story` without its `brief` (TRD §4.7)."""

    id: StoryId
    section: SectionId
    status: StoryStatus
    important: bool
    first_seen: UtcDatetime
    updated: UtcDatetime
    item_ids: Annotated[list[ItemId], Field(min_length=1)]
    independent_count: NonNegativeInt  # evidence owner groups, after merging
    places_found: Annotated[int, Field(ge=1)]  # discovery + evidence owner groups
    verified: bool
    bar: Bar
    facts: list[Fact]
    timeline: list[TimelineEntry]  # newest first
    headline: Text
    bullets: Annotated[list[Text], Field(max_length=3)]
    sources: list[SourceRef]
    written_by: WrittenBy
    ai_provider: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")] | None
    rank_score: Annotated[float, Field(ge=0)]
    previous_edition: EditionKey | None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.first_seen > self.updated:
            raise ValueError("first_seen must not be after updated")
        require_unique(self.item_ids, "item_ids")
        if self.independent_count > self.places_found:
            raise ValueError("independent_count cannot exceed places_found")
        if self.verified != (self.independent_count >= 1):
            raise ValueError("verified must be true exactly when independent_count >= 1")
        if self.bar == "print" and not (self.verified and self.places_found >= MIN_PLACES_TO_PRINT):
            raise ValueError(
                "bar = print needs verified and places_found >= 2 (FR-BAR-01); "
                "otherwise the story is forming"
            )
        require_unique([fact.id for fact in self.facts], "facts id")
        known = set(self.item_ids)
        for fact in self.facts:
            for item_id in fact.source_item_ids:
                if item_id not in known:
                    raise ValueError(f"fact {fact.id!r}: item {item_id!r} is not in item_ids")
        for ref in self.sources:
            if ref.item_id not in known:
                raise ValueError(f"sources: item {ref.item_id!r} is not in item_ids")
        require_unique([ref.item_id for ref in self.sources], "sources item_id")
        times = [entry.at for entry in self.timeline]
        if times != sorted(times, reverse=True):
            raise ValueError("timeline must be newest first")
        if (self.status == "update") != (self.previous_edition is not None):
            raise ValueError("previous_edition is required for an update and must be null for new")
        if self.written_by == "ai" and len(self.bullets) != 3:
            raise ValueError("bullets must contain exactly 3 entries when written_by = ai")
        if self.written_by == "plain" and not self.sources:
            raise ValueError("sources must include at least one evidence source for a plain story")
        if self.written_by == "ai" and self.ai_provider is None:
            raise ValueError("ai_provider is required when written_by = ai")
        return self


class Story(MemoryStory):
    """A finished story as printed in an edition (TRD §4.4). `brief` is null for card-only."""

    brief: Brief | None

    @model_validator(mode="after")
    def _brief_matches_facts(self) -> Self:
        if self.brief is None:
            return self
        facts = {fact.id: fact for fact in self.facts}
        lists = {
            "numbers": self.brief.numbers,
            "confirmed": self.brief.confirmed,
            "claimed": self.brief.claimed,
        }
        for name, ids in lists.items():
            require_unique(ids, f"brief.{name}")
            for fact_id in ids:
                if fact_id not in facts:
                    raise ValueError(f"brief.{name}: {fact_id!r} is not one of the story's facts")
        for fact_id in self.brief.numbers:
            fact = facts[fact_id]
            if fact.value is None and not fact.values:
                raise ValueError(f"brief.numbers: fact {fact_id!r} has no value")
        for fact_id in self.brief.confirmed:
            if facts[fact_id].label != "confirmed":
                raise ValueError(f"brief.confirmed: fact {fact_id!r} is not labelled confirmed")
        for fact_id in self.brief.claimed:
            if facts[fact_id].label != "claim":
                raise ValueError(f"brief.claimed: fact {fact_id!r} is not labelled claim")
        return self
