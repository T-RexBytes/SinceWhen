"""A9 Assembler: builds and validates the Edition (docs/blocks/a9-assembler.md)."""

import gzip
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import ValidationError as PydanticValidationError

from pipeline.clock import edition_window
from pipeline.context import RunContext
from pipeline.errors import ValidationError
from pipeline.schemas.common import ItemId, QualityLevel, SectionId, StoryId
from pipeline.schemas.edition import Edition, EditionStats
from pipeline.schemas.story import Story

EDITION_GZIP_MAX_BYTES = 120_000  # TRD §11.6 performance budget


@dataclass(frozen=True)
class Layout:
    """A6's ordered story IDs. Sections include every key in FR-SEC-01 order."""

    trending: Sequence[StoryId]
    sections: Mapping[SectionId, Sequence[StoryId]]
    forming: Sequence[StoryId]


@dataclass(frozen=True, kw_only=True)
class AssemblyInput:
    """Final stories, Run Log counters and source reachability for one edition.

    The caller supplies the evidence URLs from upstream and reuses the same build time
    on retries and replay. Printed and Forming counts are taken from the final layout
    because auditing can drop stories.
    """

    layout: Layout
    stories: Sequence[Story]
    stats: EditionStats
    quality_level: QualityLevel
    sections_unreachable: Sequence[SectionId]
    evidence_urls: Mapping[ItemId, str]
    built_at: datetime


def validate_edition(
    document: Mapping[str, object], *, edition_max_bytes: int
) -> tuple[Edition, int]:
    """Validate a Python edition document and return it with its gzip size in bytes."""
    try:
        edition = Edition.model_validate(document)
    except PydanticValidationError as exc:
        first = exc.errors(include_input=False, include_url=False)[0]
        where = ".".join(map(str, first["loc"])) or "edition"
        raise ValidationError(f"{where}: {first['msg']}") from None

    # Match the archive writer's JSON encoding (pipeline/stores/files.py).
    raw = edition.model_dump_json(indent=2).encode("utf-8") + b"\n"
    if len(raw) > edition_max_bytes:
        raise ValidationError(
            f"edition raw size {len(raw)} exceeds {edition_max_bytes} bytes "
            "(stores.yaml edition_max_bytes)"
        )
    size = len(gzip.compress(raw, mtime=0))
    if size > EDITION_GZIP_MAX_BYTES:
        raise ValidationError(f"edition gzip size {size} exceeds {EDITION_GZIP_MAX_BYTES} bytes")
    return edition, size


def run(ctx: RunContext, inp: AssemblyInput) -> Edition:
    """Apply the A6 layout to the stories approved by A8 and validate the result."""
    by_id = {story.id: story for story in inp.stories}
    if len(by_id) != len(inp.stories):
        raise ValidationError("an approved story id appears more than once")

    def place(ids: Sequence[StoryId], name: str, cap: int) -> list[dict[str, object]]:
        # Dump to Python data so Edition revalidates all nested Story fields.
        placed = [by_id[id_].model_dump(warnings=False) for id_ in ids if id_ in by_id]
        if len(placed) > cap:
            raise ValidationError(f"{name} exceeds its configured cap of {cap} stories")
        return placed

    caps = ctx.config.sections
    trending = place(inp.layout.trending, "trending", caps.trending_size)
    sections = {
        section: place(ids, f"sections.{section}", caps.section_cap)
        for section, ids in inp.layout.sections.items()
    }
    forming = place(inp.layout.forming, "forming", caps.forming_cap)
    printed = len(trending) + sum(len(stories) for stories in sections.values())
    window = edition_window(ctx.edition_key, ctx.config.schedule)
    edition, size = validate_edition(
        {
            "schema_version": 1,
            "key": ctx.edition_key,
            "kind": ctx.kind,
            "date": window.date,
            "release_at": window.release_at,
            "built_at": inp.built_at,
            "quality_level": inp.quality_level,
            "trending": trending,
            "sections": sections,
            "forming": forming,
            "sections_unreachable": list(inp.sections_unreachable),
            "stats": inp.stats.model_dump() | {"printed": printed, "forming": len(forming)},
        },
        edition_max_bytes=ctx.config.stores.edition_max_bytes,
    )

    placed_stories = [
        *edition.trending,
        *(story for section in sections for story in edition.sections.get(section)),
        *edition.forming,
    ]
    for story in placed_stories:
        for ref in story.sources:
            if inp.evidence_urls.get(ref.item_id) != ref.url:
                raise ValidationError(
                    f"story {story.id!r} source does not match its evidence item (FR-SRC-02)"
                )
        cited = {item_id for fact in story.facts for item_id in fact.source_item_ids}
        if not cited <= inp.evidence_urls.keys():
            raise ValidationError(f"story {story.id!r} cites an item without evidence provenance")

    ctx.log.info("assemble.end", printed=printed, forming=len(forming), size_bytes=size)
    return edition
