"""Source (TRD §4.1) and the Source Registry store `registry/sources.json` (TRD §4.7)."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from pipeline.config import DISCOVERY_ONLY_CATEGORIES
from pipeline.schemas.common import (
    Contract,
    HttpsUrl,
    NonNegativeInt,
    NotBool,
    SchemaVersion,
    SectionId,
    Slug,
    SourceRole,
    Text,
    UtcDatetime,
    require_unique,
)

SourceKind = Literal["rss", "api", "page"]
SourceCategory = Literal[
    "wire",
    "general",
    "tech_press",
    "business",
    "science",
    "company_blog",
    "community",
    "preprint",
]


class SourceHealth(Contract):
    """Kept up to date by the Steward from the Run Logs (AR §9)."""

    last_ok: UtcDatetime | None
    fail_streak: NonNegativeInt
    items_7d: NonNegativeInt
    corroboration_rate: Annotated[float, Field(ge=0, le=1)]


class Source(Contract):
    """One outlet or feed in the Source Registry (TRD §4.1)."""

    id: Slug
    name: Text
    homepage: HttpsUrl
    feed_url: HttpsUrl | None
    kind: SourceKind
    role: SourceRole
    category: SourceCategory
    sections: Annotated[list[SectionId], Field(min_length=1)]
    owner_group: Slug
    # 1 = wire/major, 2 = established specialist; null only for discovery sources.
    tier: Annotated[Literal[1, 2], NotBool] | None
    paywalled: bool
    language: Literal["en"]
    reason_accepted: Annotated[str, Field(min_length=1, max_length=200)]
    added_at: UtcDatetime
    health: SourceHealth

    @model_validator(mode="after")
    def _role_rules(self) -> Self:
        # FR-SRC-03/04: company blogs, community sites and preprint listings are never evidence.
        if self.category in DISCOVERY_ONLY_CATEGORIES and self.role != "discovery":
            raise ValueError(
                f"category {self.category!r} must have role discovery (FR-SRC-03, FR-SRC-04)"
            )
        if self.role == "evidence" and self.tier is None:
            raise ValueError("evidence sources need a tier (1 or 2)")
        require_unique(list(self.sections), "sections")
        return self


class Registry(Contract):
    """`registry/sources.json`: every source the Collector reads (TRD §4.7)."""

    schema_version: SchemaVersion
    sources: list[Source]

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        require_unique([source.id for source in self.sources], "sources id")
        return self
