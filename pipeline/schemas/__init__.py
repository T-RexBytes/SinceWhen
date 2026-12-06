"""Pydantic data contracts (TRD §4), mirrored for the site in `site/src/types/`.

Stored JSON is validated with `Model.model_validate_json(text)`; models are strict (no
coercion, unknown keys rejected) and immutable. `site/src/types/schemas.ts` is generated from
these models by `python -m pipeline.schemas.typescript`.
"""

from pipeline.schemas.common import SCHEMA_VERSION, Contract
from pipeline.schemas.edition import Edition, EditionSections, EditionStats
from pipeline.schemas.item import Item
from pipeline.schemas.source import Registry, Source, SourceHealth
from pipeline.schemas.stores import (
    AiUse,
    ArchiveEntry,
    ArchiveIndex,
    Checkpoint,
    LedgerCall,
    LedgerHeadroom,
    LedgerModel,
    LedgerUsage,
    QuotaLedger,
    RunError,
    RunLog,
    RunStep,
    Status,
    StepAi,
    StoryMemory,
)
from pipeline.schemas.story import (
    Brief,
    Fact,
    FactValue,
    MemoryStory,
    SourceRef,
    Story,
    TimelineEntry,
)

__all__ = [
    "SCHEMA_VERSION",
    "AiUse",
    "ArchiveEntry",
    "ArchiveIndex",
    "Brief",
    "Checkpoint",
    "Contract",
    "Edition",
    "EditionSections",
    "EditionStats",
    "Fact",
    "FactValue",
    "Item",
    "LedgerCall",
    "LedgerHeadroom",
    "LedgerModel",
    "LedgerUsage",
    "MemoryStory",
    "QuotaLedger",
    "Registry",
    "RunError",
    "RunLog",
    "RunStep",
    "Source",
    "SourceHealth",
    "SourceRef",
    "Status",
    "StepAi",
    "Story",
    "StoryMemory",
    "TimelineEntry",
]
