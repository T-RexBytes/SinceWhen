"""Item: one entry from one source (TRD §4.2). Lives in checkpoints only, never in a store."""

from typing import Annotated, Self

from pydantic import Field, model_validator

from pipeline.schemas.common import (
    Contract,
    HttpsUrl,
    ItemId,
    SectionId,
    Slug,
    SourceRole,
    Text,
    UtcDatetime,
)


class Item(Contract):
    """Built by A1; A2 sets `kept`, `drop_reason` and `republished_of`."""

    id: ItemId
    source_id: Slug
    role: SourceRole
    url: HttpsUrl
    headline: Annotated[Text, Field(max_length=300)]
    excerpt: Annotated[str, Field(max_length=1000)]
    published_at: UtcDatetime
    owner_group: Slug
    republished_of: ItemId | None
    kept: bool
    drop_reason: Text | None
    section_hints: list[SectionId]
    # The feed's own category and section labels for this entry ("Opinion", "Analysis", ...), as
    # read by A1 (≤ 10, each ≤ 100 chars). A2's exclusion rules need them (TRD §7.1).
    labels: Annotated[list[Annotated[Text, Field(max_length=100)]], Field(max_length=10)]

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.kept and self.drop_reason is not None:
            raise ValueError("drop_reason must be null for a kept item")
        if not self.kept and self.drop_reason is None:
            raise ValueError("drop_reason is required for a dropped item")
        if self.republished_of == self.id:
            raise ValueError("an item cannot be a republished copy of itself")
        return self
