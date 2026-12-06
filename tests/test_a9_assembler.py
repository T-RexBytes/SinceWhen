"""Offline assembly and edition validation for T-M1-17."""

import gzip
import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from random import Random

import pytest
from ai_stubs import NullRouter

from pipeline.agents.a9_assembler import AssemblyInput, Layout, run, validate_edition
from pipeline.clock import FrozenClock
from pipeline.config import SECTION_ORDER, load_config
from pipeline.context import RunContext
from pipeline.errors import ValidationError
from pipeline.schemas.edition import Edition
from pipeline.schemas.story import Story

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/editions/2026-12-04-morning.json"
CONFIG = load_config()


@pytest.fixture
def edition() -> Edition:
    return Edition.model_validate_json(FIXTURE.read_bytes())


@pytest.fixture
def ctx(edition: Edition) -> RunContext:
    return RunContext.create(
        edition.key,
        config=CONFIG,
        stores=object(),
        ai=NullRouter(),
        clock=FrozenClock(edition.built_at),
        environ={},
    ).for_step("a9_assembler")


@pytest.fixture
def inp(edition: Edition) -> AssemblyInput:
    sections = edition.sections
    stories = [
        *edition.trending,
        *(story for section in SECTION_ORDER for story in sections.get(section)),
        *edition.forming,
    ]
    return AssemblyInput(
        layout=Layout(
            trending=[story.id for story in edition.trending],
            sections={
                section.id: [story.id for story in sections.get(section.id)]
                for section in CONFIG.sections.sections
            },
            forming=[story.id for story in edition.forming],
        ),
        stories=stories,
        stats=edition.stats,
        quality_level=edition.quality_level,
        sections_unreachable=edition.sections_unreachable,
        evidence_urls={ref.item_id: ref.url for story in stories for ref in story.sources},
        built_at=edition.built_at,
    )


def test_fixture_edition_assembles(
    ctx: RunContext, inp: AssemblyInput, edition: Edition, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(ctx, inp) == edition
    log = json.loads(capsys.readouterr().out)
    archive_bytes = edition.model_dump_json(indent=2).encode() + b"\n"
    assert log["event"] == "assemble.end"
    assert log["data"] == {
        "printed": 2,
        "forming": 1,
        "size_bytes": len(gzip.compress(archive_bytes, mtime=0)),
    }


@pytest.mark.parametrize("count", range(4))
def test_assembly_preserves_plain_cards(ctx: RunContext, inp: AssemblyInput, count: int) -> None:
    trending, tech, forming = inp.stories
    assert tech.written_by == "plain"
    bullets = tech.bullets[:count]
    card = tech.model_copy(update={"bullets": bullets, "brief": None})
    edition = run(ctx, replace(inp, stories=[trending, card, forming]))
    assert len(bullets) == count
    assert edition.sections.tech == [card]
    assert edition.stats.printed == 2


def test_assembly_is_byte_deterministic(ctx: RunContext, inp: AssemblyInput) -> None:
    trending = inp.stories[0]
    extra = trending.model_copy(update={"id": "fffffffffe"})
    layout = replace(inp.layout, trending=[extra.id, trending.id])
    inp = replace(inp, layout=layout, stories=[*inp.stories, extra])
    edition = run(ctx, inp)
    assert [story.id for story in edition.trending] == [extra.id, trending.id]
    first = edition.model_dump_json().encode()
    assert run(ctx, inp).model_dump_json().encode() == first
    assert run(ctx, replace(inp, stories=inp.stories[::-1])).model_dump_json().encode() == first


def test_assembly_bytes_are_identical_after_clock_advances(
    ctx: RunContext, inp: AssemblyInput
) -> None:
    clock = FrozenClock(ctx.now())
    ctx = replace(ctx, clock=clock)
    first = run(ctx, inp).model_dump_json(indent=2).encode() + b"\n"
    clock.advance(timedelta(minutes=1))
    assert run(ctx, inp).model_dump_json(indent=2).encode() + b"\n" == first


def test_dropped_stories_leave_empty_slots_without_backfill(
    ctx: RunContext, inp: AssemblyInput
) -> None:
    trending, tech, forming = inp.stories
    unplaced = tech.model_copy(update={"id": "aaaaaaaaaa"})
    result = run(ctx, replace(inp, stories=[trending, forming, unplaced]))
    assert result.trending == [trending]
    assert result.sections.tech == []
    assert result.forming == [forming]
    assert result.stats.printed == 1
    assert result.stats.forming == 1


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("duplicate", "FR-SEC-02"),
        ("order", "FR-SEC-01"),
        ("wrong section", r"sections\.world"),
        ("forming in trending", "bar = forming"),
        ("forming in section", "bar = forming"),
        ("printed in forming", "bar = print"),
        ("unreachable stories", "has stories"),
        ("unreachable twice", r"sections_unreachable.*appears more than once"),
        ("missing section", "Field required"),
    ],
)
def test_bad_layout_is_rejected(
    ctx: RunContext, inp: AssemblyInput, case: str, message: str
) -> None:
    trending, tech, forming = inp.stories
    sections = dict(inp.layout.sections)
    layout = replace(inp.layout, sections=sections)
    if case == "duplicate":
        sections["tech"] = [trending.id, tech.id]
    elif case == "order":
        layout = replace(layout, sections=dict(reversed(sections.items())))
    elif case == "wrong section":
        sections["world"], sections["tech"] = [tech.id], []
    elif case == "forming in trending":
        layout = replace(layout, trending=[forming.id], forming=[])
    elif case == "forming in section":
        sections[forming.section] = [forming.id]
        layout = replace(layout, forming=[])
    elif case == "printed in forming":
        sections[tech.section] = []
        layout = replace(layout, forming=[tech.id])
    elif case == "unreachable stories":
        inp = replace(inp, sections_unreachable=[tech.section])
    elif case == "unreachable twice":
        inp = replace(inp, sections_unreachable=["world", "world"])
    else:
        del sections["world"]
    with pytest.raises(ValidationError, match=message):
        run(ctx, replace(inp, layout=layout))


@pytest.mark.parametrize("field", ["section", "headline", "bullets", "written_by"])
def test_required_story_field_is_checked(ctx: RunContext, inp: AssemblyInput, field: str) -> None:
    trending, *others = inp.stories
    data = trending.model_dump()
    del data[field]
    with pytest.raises(ValidationError, match=rf"trending\.0\.{field}"):
        run(ctx, replace(inp, stories=[Story.model_construct(**data), *others]))


@pytest.mark.parametrize("field", ["key", "release_at", "quality_level"])
def test_invalid_edition_metadata_is_rejected(edition: Edition, field: str) -> None:
    data = edition.model_dump()
    if field == "key":
        data[field] = "2026-12-04-evening"
    elif field == "release_at":
        data[field] = edition.release_at.replace(day=5)
    else:
        del data[field]
    with pytest.raises(ValidationError, match=field):
        validate_edition(data, edition_max_bytes=CONFIG.stores.edition_max_bytes)


def test_duplicate_approved_story_is_rejected(ctx: RunContext, inp: AssemblyInput) -> None:
    with pytest.raises(ValidationError, match="approved story id"):
        run(ctx, replace(inp, stories=[*inp.stories, inp.stories[0]]))


def test_configured_caps_are_enforced(ctx: RunContext, inp: AssemblyInput) -> None:
    sections = ctx.config.sections.model_copy(update={"trending_size": 1})
    ctx = replace(ctx, config=ctx.config.model_copy(update={"sections": sections}))
    trending, tech, _ = inp.stories
    layout_sections = dict(inp.layout.sections)
    layout_sections[tech.section] = []
    layout = replace(inp.layout, trending=[trending.id, tech.id], sections=layout_sections)
    with pytest.raises(ValidationError, match=r"trending.*cap"):
        run(ctx, replace(inp, layout=layout))


@pytest.mark.parametrize("cite_in_fact_only", [False, True])
def test_non_evidence_references_are_rejected(
    ctx: RunContext, inp: AssemblyInput, cite_in_fact_only: bool
) -> None:
    trending, *others = inp.stories
    source, *other_sources = trending.sources
    evidence = dict(inp.evidence_urls)
    del evidence[source.item_id]
    if cite_in_fact_only:
        trending = trending.model_copy(update={"sources": other_sources})
    else:
        trending = trending.model_copy(update={"facts": [], "brief": None})
    with pytest.raises(ValidationError, match="evidence"):
        run(ctx, replace(inp, stories=[trending, *others], evidence_urls=evidence))


def test_evidence_source_with_discovery_url_is_rejected(
    ctx: RunContext, inp: AssemblyInput
) -> None:
    trending, *others = inp.stories
    reuters, *other_sources = trending.sources
    assert reuters.outlet == "Reuters"
    swapped = reuters.model_copy(update={"url": "https://news.ycombinator.com/item?id=4242"})
    story = trending.model_copy(update={"sources": [swapped, *other_sources]})
    with pytest.raises(ValidationError, match="FR-SRC-02"):
        run(ctx, replace(inp, stories=[story, *others]))


def test_gzip_size_limit_is_enforced(ctx: RunContext, inp: AssemblyInput) -> None:
    trending, *others = inp.stories
    source, *other_sources = trending.sources
    random_text = Random(42).randbytes(200_000).hex()
    oversized_source = source.model_copy(update={"title": random_text})
    oversized = trending.model_copy(update={"sources": [oversized_source, *other_sources]})
    with pytest.raises(ValidationError, match=r"gzip.*120000"):
        run(ctx, replace(inp, stories=[oversized, *others]))


def test_gzip_limit_allows_compressible_json(ctx: RunContext, inp: AssemblyInput) -> None:
    trending, *others = inp.stories
    source, *other_sources = trending.sources
    large_source = source.model_copy(update={"title": "x" * 120_000})
    large_story = trending.model_copy(update={"sources": [large_source, *other_sources]})
    edition = run(ctx, replace(inp, stories=[large_story, *others]))
    assert len(edition.model_dump_json().encode()) > 120_000


def test_raw_size_limit_rejects_compressible_json(ctx: RunContext, inp: AssemblyInput) -> None:
    trending, *others = inp.stories
    source, *other_sources = trending.sources
    large_source = source.model_copy(update={"title": "x" * ctx.config.stores.edition_max_bytes})
    large_story = trending.model_copy(update={"sources": [large_source, *other_sources]})
    with pytest.raises(ValidationError, match=r"raw size.*edition_max_bytes"):
        run(ctx, replace(inp, stories=[large_story, *others]))
