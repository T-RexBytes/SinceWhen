"""Edition: one finished, self-contained edition file `archive/editions/<key>.json` (TRD §4.6)."""

import datetime as dt
from typing import Annotated, Self

from pydantic import Field, model_validator

from pipeline.config import SECTION_ORDER
from pipeline.schemas.common import (
    Contract,
    EditionKey,
    EditionKind,
    IstDatetime,
    NonNegativeInt,
    QualityLevel,
    SchemaVersion,
    SectionId,
    UtcDatetime,
    require_unique,
)
from pipeline.schemas.story import Story

# FR-SEC-02/03/04: Trending top 5, at most 8 per section, at most 5 Forming.
TRENDING_MAX = 5
SECTION_MAX = 8
FORMING_MAX = 5

SectionStories = Annotated[list[Story], Field(max_length=SECTION_MAX)]


class EditionSections(Contract):
    """Every section, in the fixed order (FR-SEC-01); an empty section is an empty list."""

    world: SectionStories
    tools_agents: SectionStories
    research: SectionStories
    tech: SectionStories
    industry_policy: SectionStories

    @model_validator(mode="before")
    @classmethod
    def _fixed_order(cls, data: object) -> object:
        # Missing or unknown sections are reported field by field; this catches the order.
        if (
            isinstance(data, dict)
            and set(data) == set(SECTION_ORDER)
            and tuple(data) != SECTION_ORDER
        ):
            raise ValueError(
                f"sections must be exactly {', '.join(SECTION_ORDER)} in that order (FR-SEC-01), "
                f"got {', '.join(map(str, data)) or 'none'}"
            )
        return data

    def get(self, section: SectionId) -> list[Story]:
        stories: list[Story] = getattr(self, section)
        return stories


class EditionStats(Contract):
    """Run numbers shown in the footer and on the About page (FR-PUB-05)."""

    items_collected: NonNegativeInt
    items_kept: NonNegativeInt
    stories_found: NonNegativeInt
    printed: NonNegativeInt
    forming: NonNegativeInt
    sources_ok: NonNegativeInt
    sources_unreachable: NonNegativeInt
    ai_calls: NonNegativeInt
    ai_tokens: NonNegativeInt


class Edition(Contract):
    """One edition as published to readers (TRD §4.6)."""

    schema_version: SchemaVersion
    key: EditionKey
    kind: EditionKind
    date: dt.date  # IST date
    release_at: IstDatetime
    built_at: UtcDatetime
    quality_level: QualityLevel
    trending: Annotated[list[Story], Field(max_length=TRENDING_MAX)]
    sections: EditionSections
    forming: Annotated[list[Story], Field(max_length=FORMING_MAX)]
    week: list[Story] | None = None
    # Sections whose evidence sources were all unreachable (FR-SEC-06).
    sections_unreachable: list[SectionId]
    stats: EditionStats

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.key != f"{self.date.isoformat()}-{self.kind}":
            raise ValueError(f"key {self.key!r} does not match date {self.date} and kind")
        if self.release_at.date() != self.date:
            raise ValueError("release_at must fall on the edition's IST date")
        printed = list(self.trending)
        for section in SECTION_ORDER:
            for story in self.sections.get(section):
                if story.section != section:
                    raise ValueError(
                        f"story {story.id!r} is in sections.{section} but its section is "
                        f"{story.section!r}"
                    )
                printed.append(story)
        if self.week is not None:
            if self.kind != "weekly":
                raise ValueError("week may contain a story list only in a weekly edition")
            printed.extend(self.week)
        for story in printed:
            if story.bar != "print":
                raise ValueError(f"story {story.id!r} is in a printed section but bar = forming")
        for story in self.forming:
            if story.bar != "forming":
                raise ValueError(f"story {story.id!r} is in forming but bar = print")
        require_unique([story.id for story in [*printed, *self.forming]], "story id (FR-SEC-02)")
        require_unique(list(self.sections_unreachable), "sections_unreachable")
        for section in self.sections_unreachable:
            if self.sections.get(section):
                raise ValueError(f"sections_unreachable lists {section!r} but it has stories")
        return self
