"""TRD §4 data contracts: every model round-trips, and invalid data is rejected (T-M1-01).

Fixtures in `fixtures/schemas/` hold one valid document per stored shape. Each test builds
its input as JSON text and validates it in JSON mode, exactly as the stores read files.
"""

import copy
import inspect
import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, get_args

import pytest
from pydantic import BaseModel, TypeAdapter, ValidationError

import pipeline.schemas as schemas
from pipeline.config import StepBudgets
from pipeline.schemas import (
    SCHEMA_VERSION,
    AiUse,
    ArchiveEntry,
    ArchiveIndex,
    Brief,
    Checkpoint,
    Contract,
    Edition,
    EditionSections,
    EditionStats,
    Fact,
    FactValue,
    Item,
    LedgerCall,
    LedgerHeadroom,
    LedgerModel,
    LedgerUsage,
    MemoryStory,
    QuotaLedger,
    Registry,
    RunError,
    RunLog,
    RunStep,
    Source,
    SourceHealth,
    SourceRef,
    Status,
    StepAi,
    Story,
    StoryMemory,
    TimelineEntry,
)
from pipeline.schemas.stores import StepName

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "schemas"

Path_ = tuple[str | int, ...]

# Every model, with a fixture document and the path to a valid instance inside it.
CASES: list[tuple[type[Contract], str, Path_]] = [
    (Registry, "registry.json", ()),
    (Source, "registry.json", ("sources", 0)),
    (Source, "registry.json", ("sources", 1)),
    (SourceHealth, "registry.json", ("sources", 0, "health")),
    (SourceHealth, "registry.json", ("sources", 1, "health")),
    (Item, "items.json", (0,)),
    (Item, "items.json", (1,)),
    (Edition, "edition.json", ()),
    (EditionSections, "edition.json", ("sections",)),
    (EditionStats, "edition.json", ("stats",)),
    (Story, "edition.json", ("trending", 0)),
    (Story, "edition.json", ("sections", "tech", 0)),
    (Story, "edition.json", ("forming", 0)),
    (Fact, "edition.json", ("trending", 0, "facts", 0)),
    (Fact, "edition.json", ("trending", 0, "facts", 1)),
    (Fact, "edition.json", ("trending", 0, "facts", 2)),
    (Fact, "edition.json", ("trending", 0, "facts", 3)),
    (FactValue, "edition.json", ("trending", 0, "facts", 1, "values", 0)),
    (TimelineEntry, "edition.json", ("trending", 0, "timeline", 0)),
    (Brief, "edition.json", ("trending", 0, "brief")),
    (Brief, "edition.json", ("sections", "tech", 0, "brief")),
    (SourceRef, "edition.json", ("trending", 0, "sources", 0)),
    (StoryMemory, "memory.json", ()),
    (MemoryStory, "memory.json", ("stories", 0)),
    (MemoryStory, "memory.json", ("stories", 2)),
    (ArchiveIndex, "archive-index.json", ()),
    (ArchiveEntry, "archive-index.json", ("editions", 0)),
    (Status, "status.json", ()),
    (QuotaLedger, "ledger.json", ()),
    (LedgerModel, "ledger.json", ("models", "gemini/model-a")),
    (LedgerModel, "ledger.json", ("models", "groq/model-c")),
    (LedgerUsage, "ledger.json", ("models", "gemini/model-a", "editions", "2026-12-04-daily")),
    (LedgerCall, "ledger.json", ("models", "gemini/model-a", "recent", 0)),
    (LedgerHeadroom, "ledger.json", ("models", "groq/model-c", "headroom")),
    (RunLog, "run-log.json", ()),
    (RunStep, "run-log.json", ("steps", 1)),
    (StepAi, "run-log.json", ("steps", 1, "ai")),
    (AiUse, "run-log.json", ("steps", 1, "ai", "by_provider", "gemini")),
    (RunError, "run-log.json", ("errors", 0)),
    (Checkpoint, "checkpoint.json", ()),
]

# Top-level stored files: each carries schema_version.
STORED: list[tuple[type[Contract], str]] = [
    (model, fixture) for model, fixture, path in CASES if path == () and model is not Item
]

CASE_IDS = [
    f"{model.__name__}:{fixture}:{'/'.join(map(str, path))}" for model, fixture, path in CASES
]


# ---- Helpers --------------------------------------------------------------------------------


def load(fixture: str) -> Any:
    return json.loads((FIXTURES / fixture).read_text(encoding="utf-8"))


def get(doc: Any, path: Path_) -> Any:
    for part in path:
        doc = doc[part]
    return doc


def put(doc: Any, path: Path_, value: Any) -> Any:
    """Return a deep copy of `doc` with the value at `path` replaced."""
    doc = copy.deepcopy(doc)
    get(doc, path[:-1])[path[-1]] = value
    return doc


def drop(doc: Any, path: Path_) -> Any:
    doc = copy.deepcopy(doc)
    del get(doc, path[:-1])[path[-1]]
    return doc


def ordered(text: str) -> Any:
    """Parse JSON keeping key order, so comparisons notice reordered keys."""
    return json.loads(text, object_pairs_hook=list)


def instance(fixture: str, path: Path_) -> Any:
    return copy.deepcopy(get(load(fixture), path))


def rejects(model: type[BaseModel], data: Any) -> ValidationError:
    with pytest.raises(ValidationError) as info:
        model.model_validate_json(json.dumps(data))
    return info.value


def contract_models() -> Iterator[type[Contract]]:
    for module in (
        schemas.common,
        schemas.source,
        schemas.item,
        schemas.story,
        schemas.edition,
        schemas.stores,
    ):
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(obj, Contract)
                and obj is not Contract
                and obj.__module__ == module.__name__
            ):
                yield obj


# ---- Round trips ----------------------------------------------------------------------------


def test_every_model_has_a_round_trip_case() -> None:
    assert set(contract_models()) == {model for model, _, _ in CASES}


def test_every_model_is_exported() -> None:
    assert set(contract_models()) <= {getattr(schemas, name) for name in schemas.__all__}


@pytest.mark.parametrize(("model", "fixture", "path"), CASES, ids=CASE_IDS)
def test_json_round_trip_is_identical(model: type[Contract], fixture: str, path: Path_) -> None:
    text = json.dumps(get(load(fixture), path), ensure_ascii=False)
    parsed = model.model_validate_json(text)
    out = parsed.model_dump_json()
    assert ordered(out) == ordered(text)
    assert model.model_validate_json(out) == parsed


@pytest.mark.parametrize(("model", "fixture", "path"), CASES, ids=CASE_IDS)
def test_python_round_trip_is_identical(model: type[Contract], fixture: str, path: Path_) -> None:
    parsed = model.model_validate_json(json.dumps(get(load(fixture), path)))
    assert model.model_validate(parsed.model_dump()) == parsed
    assert model.model_validate_json(parsed.model_dump_json(indent=2)) == parsed


def test_items_fixture_round_trips_as_a_list() -> None:
    adapter = TypeAdapter(list[Item])
    text = (FIXTURES / "items.json").read_text(encoding="utf-8")
    assert ordered(adapter.dump_json(adapter.validate_json(text)).decode()) == ordered(text)


@pytest.mark.parametrize("fixture", sorted(p.name for p in FIXTURES.glob("*.json")))
def test_fixture_files_are_used(fixture: str) -> None:
    assert fixture in {f for _, f, _ in CASES}


def test_times_are_written_with_an_explicit_offset() -> None:
    edition = Edition.model_validate_json((FIXTURES / "edition.json").read_text(encoding="utf-8"))
    out = json.loads(edition.model_dump_json())
    assert out["release_at"] == "2026-12-04T08:00:00+05:30"
    assert out["built_at"] == "2026-12-04T02:11:58+00:00"  # never "Z" (TRD §3.2)
    built = datetime(2026, 12, 4, 2, 11, 58, 500000, tzinfo=UTC)
    later = edition.model_copy(update={"built_at": built})
    assert json.loads(later.model_dump_json())["built_at"] == "2026-12-04T02:11:58.500000+00:00"


@pytest.mark.parametrize(
    "when",
    [
        datetime(2026, 12, 4, 2, 30),  # noqa: DTZ001 (naive on purpose)
        datetime(2026, 12, 4, 8, 0, tzinfo=timezone(timedelta(hours=5, minutes=30))),
    ],
)
def test_python_datetimes_must_be_utc(when: datetime) -> None:
    status = load("status.json") | {"updated_at": when}
    with pytest.raises(ValidationError, match="UTC"):
        Status.model_validate(status | {"schema_version": 1})


def test_python_release_time_must_be_ist() -> None:
    entry = load("archive-index.json")["editions"][0]
    entry["release_at"] = datetime(2026, 12, 4, 2, 30, tzinfo=UTC)
    with pytest.raises(ValidationError, match="IST"):
        ArchiveEntry.model_validate(entry)


def test_models_are_immutable() -> None:
    status = Status.model_validate_json((FIXTURES / "status.json").read_text(encoding="utf-8"))
    with pytest.raises(ValidationError):
        status.state = "live"  # type: ignore[misc]


def test_every_field_but_week_is_required() -> None:
    optional = {
        (model, name)
        for model in contract_models()
        for name, field in model.model_fields.items()
        if not field.is_required()
    }
    assert optional == {(Edition, "week")}


# ---- Generic rejections: every field of every model ----------------------------------------


def _fields(model: type[Contract]) -> list[str]:
    return list(model.model_fields)


FIELD_CASES = [
    (model, fixture, path, field) for model, fixture, path in CASES for field in _fields(model)
]
FIELD_IDS = [f"{m.__name__}:{'/'.join(map(str, p))}:{f}" for m, _, p, f in FIELD_CASES]


@pytest.mark.parametrize(
    ("model", "fixture", "path", "field"),
    [
        pytest.param(*case, id=case_id)
        for case, case_id in zip(FIELD_CASES, FIELD_IDS, strict=True)
        if case[0].model_fields[case[3]].is_required()
    ],
)
def test_missing_field_is_rejected(
    model: type[Contract], fixture: str, path: Path_, field: str
) -> None:
    data = instance(fixture, path)
    del data[field]
    error = rejects(model, data)
    assert any(e["type"] == "missing" and e["loc"][:1] == (field,) for e in error.errors())


def _wrong_type(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, bool):
        return "true"
    if isinstance(value, int | float):
        return str(value)
    if isinstance(value, str):
        return 12345
    if isinstance(value, list):
        return "x"
    return []


# Checkpoint.payload is any JSON value by design: the Orchestrator checks it against the
# step's own output model when it loads the checkpoint.
TYPED_CASES = [case for case in FIELD_CASES if case[0] is not Checkpoint or case[3] != "payload"]


@pytest.mark.parametrize(
    ("model", "fixture", "path", "field"),
    TYPED_CASES,
    ids=[f"{m.__name__}:{'/'.join(map(str, p))}:{f}" for m, _, p, f in TYPED_CASES],
)
def test_wrong_type_is_rejected(
    model: type[Contract], fixture: str, path: Path_, field: str
) -> None:
    data = instance(fixture, path)
    data[field] = _wrong_type(data[field])
    rejects(model, data)


@pytest.mark.parametrize(("model", "fixture", "path"), CASES, ids=CASE_IDS)
def test_extra_key_is_rejected(model: type[Contract], fixture: str, path: Path_) -> None:
    data = instance(fixture, path)
    data["unexpected"] = 1
    error = rejects(model, data)
    assert any(e["type"] == "extra_forbidden" for e in error.errors())


@pytest.mark.parametrize(("model", "fixture", "path", "field"), FIELD_CASES, ids=FIELD_IDS)
def test_bool_is_not_a_number(model: type[Contract], fixture: str, path: Path_, field: str) -> None:
    data = instance(fixture, path)
    value = data[field]
    if isinstance(value, bool) or not isinstance(value, int | float):
        return
    data[field] = True
    rejects(model, data)


_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?\+00:00$")
_IST_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?\+05:30$")


def _time_fields(data: Any, path: Path_ = ()) -> Iterator[tuple[Path_, str]]:
    if isinstance(data, dict):
        for key, value in data.items():
            yield from _time_fields(value, (*path, key))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            yield from _time_fields(value, (*path, index))
    elif isinstance(data, str) and (_UTC_RE.match(data) or _IST_RE.match(data)):
        yield path, data


TIME_CASES = [
    (model, fixture, where)
    for model, fixture in STORED
    if model is not Checkpoint
    for where, _ in _time_fields(load(fixture))
] + [(Checkpoint, "checkpoint.json", ("created_at",))]
TIME_IDS = [f"{m.__name__}:{'/'.join(map(str, p))}" for m, _, p in TIME_CASES]


def _wrong_times(value: str) -> list[str]:
    stamp = value[:-6]
    if value.endswith("+05:30"):
        return [stamp + "+00:00", stamp + "Z", stamp, stamp + "+05:00"]
    return [stamp + "+05:30", stamp + "Z", stamp, stamp + "-00:00", stamp + "+01:00"]


def test_time_cases_cover_both_kinds_of_time() -> None:
    values = [get(load(fixture), where) for _, fixture, where in TIME_CASES]
    assert any(v.endswith("+05:30") for v in values)
    assert sum(v.endswith("+00:00") for v in values) > 20


@pytest.mark.parametrize(("model", "fixture", "where"), TIME_CASES, ids=TIME_IDS)
def test_time_in_the_wrong_zone_or_form_is_rejected(
    model: type[Contract], fixture: str, where: Path_
) -> None:
    doc = load(fixture)
    for wrong in _wrong_times(get(doc, where)):
        rejects(model, put(doc, where, wrong))
    rejects(model, put(doc, where, "yesterday"))
    rejects(model, put(doc, where, 1764815400))


@pytest.mark.parametrize(("model", "fixture"), STORED, ids=[m.__name__ for m, _ in STORED])
@pytest.mark.parametrize("version", [0, 2, True, "1", 1.0, None])
def test_wrong_schema_version_is_rejected(
    model: type[Contract], fixture: str, version: Any
) -> None:
    wrong = 1 if model is QuotaLedger and type(version) is int and version == 2 else version
    rejects(model, put(load(fixture), ("schema_version",), wrong))


def test_schema_version_message_names_both_versions() -> None:
    error = rejects(Status, put(load("status.json"), ("schema_version",), 2))
    assert "unsupported schema_version 2" in str(error)
    assert f"reads version {SCHEMA_VERSION}" in str(error)


def test_every_stored_file_has_schema_version() -> None:
    for model, _ in STORED:
        assert next(iter(model.model_fields)) == "schema_version", model.__name__


# ---- Enums -------------------------------------------------------------------------------

ENUM_CASES: list[tuple[type[Contract], str, Path_]] = [
    (Registry, "registry.json", ("sources", 0, "kind")),
    (Registry, "registry.json", ("sources", 0, "role")),
    (Registry, "registry.json", ("sources", 0, "category")),
    (Registry, "registry.json", ("sources", 0, "sections", 0)),
    (Registry, "registry.json", ("sources", 0, "tier")),
    (Registry, "registry.json", ("sources", 0, "language")),
    (Item, "items.json", (0, "role")),
    (Item, "items.json", (0, "section_hints", 0)),
    (Edition, "edition.json", ("kind",)),
    (Edition, "edition.json", ("sections_unreachable", 0)),
    (Edition, "edition.json", ("trending", 0, "section")),
    (Edition, "edition.json", ("trending", 0, "status")),
    (Edition, "edition.json", ("trending", 0, "bar")),
    (Edition, "edition.json", ("trending", 0, "written_by")),
    (Edition, "edition.json", ("trending", 0, "facts", 0, "label")),
    (ArchiveIndex, "archive-index.json", ("editions", 0, "kind")),
    (Status, "status.json", ("state",)),
    (RunLog, "run-log.json", ("steps", 0, "block")),
    (RunLog, "run-log.json", ("errors", 0, "block")),
    (Checkpoint, "checkpoint.json", ("step",)),
]


@pytest.mark.parametrize(
    ("model", "fixture", "where"),
    ENUM_CASES,
    ids=[f"{m.__name__}:{'/'.join(map(str, p))}" for m, _, p in ENUM_CASES],
)
@pytest.mark.parametrize("bad", ["bogus", "", 3])
def test_bad_enum_value_is_rejected(
    model: type[Contract], fixture: str, where: Path_, bad: Any
) -> None:
    rejects(model, put(load(fixture), where, bad))


def test_step_names_match_budget_steps() -> None:
    assert set(get_args(StepName)) == set(StepBudgets.model_fields)


# ---- Rules inside the models --------------------------------------------------------------

S0 = ("sources", 0)
S1 = ("sources", 1)
T0 = ("trending", 0)
TECH0 = ("sections", "tech", 0)
F0 = ("forming", 0)
M0 = ("stories", 0)

DROP = object()

# (name, model, fixture, path to change, new value / DROP / fn(doc), words in the error)
RULE_CASES: list[tuple[str, type[Contract], str, Path_, Any, str]] = [
    # Source (TRD §4.1)
    ("http homepage", Registry, "registry.json", (*S0, "homepage"), "http://x.com", "https"),
    ("http feed", Registry, "registry.json", (*S0, "feed_url"), "http://x.com/rss", "https"),
    ("blog as evidence", Registry, "registry.json", (*S0, "category"), "company_blog", "FR-SRC-03"),
    (
        "community as evidence",
        Registry,
        "registry.json",
        (*S0, "category"),
        "community",
        "FR-SRC-04",
    ),
    ("preprint as evidence", Registry, "registry.json", (*S0, "category"), "preprint", "discovery"),
    ("evidence without tier", Registry, "registry.json", (*S0, "tier"), None, "tier"),
    ("tier 3", Registry, "registry.json", (*S0, "tier"), 3, "tier"),
    ("no sections", Registry, "registry.json", (*S0, "sections"), [], "sections"),
    ("section twice", Registry, "registry.json", (*S0, "sections"), ["world", "world"], "world"),
    ("long reason", Registry, "registry.json", (*S0, "reason_accepted"), "x" * 201, "200"),
    ("empty reason", Registry, "registry.json", (*S0, "reason_accepted"), "", "reason"),
    ("bad id slug", Registry, "registry.json", (*S0, "id"), "Reuters News", "id"),
    ("bad owner slug", Registry, "registry.json", (*S0, "owner_group"), "Thomson Reuters", "owner"),
    ("rate above 1", Registry, "registry.json", (*S0, "health", "corroboration_rate"), 1.5, "rate"),
    ("negative streak", Registry, "registry.json", (*S0, "health", "fail_streak"), -1, "streak"),
    ("duplicate id", Registry, "registry.json", (*S1, "id"), "reuters", "appears more than once"),
    ("blank name", Registry, "registry.json", (*S0, "name"), "  ", "name"),
    # Item (TRD §4.2)
    ("short item id", Item, "items.json", (0, "id"), "a1b2c3", "id"),
    ("upper item id", Item, "items.json", (0, "id"), "A1B2C3D4E5F6", "id"),
    ("http url", Item, "items.json", (0, "url"), "http://www.reuters.com/x", "https"),
    ("long headline", Item, "items.json", (0, "headline"), "x" * 301, "300"),
    ("empty headline", Item, "items.json", (0, "headline"), "", "headline"),
    ("long excerpt", Item, "items.json", (0, "excerpt"), "x" * 1001, "1000"),
    ("kept with reason", Item, "items.json", (0, "drop_reason"), "opinion", "kept"),
    ("dropped no reason", Item, "items.json", (1, "drop_reason"), None, "required"),
    ("copy of itself", Item, "items.json", (1, "republished_of"), "0f1e2d3c4b5a", "itself"),
    ("blank label", Item, "items.json", (0, "labels", 0), "  ", "labels"),
    ("long label", Item, "items.json", (0, "labels", 0), "x" * 101, "100"),
    ("too many labels", Item, "items.json", (0, "labels"), ["a"] * 11, "10"),
    # Fact (TRD §4.3)
    ("long fact", Edition, "edition.json", (*T0, "facts", 0, "text"), "x" * 301, "300"),
    (
        "claim, no claimant",
        Edition,
        "edition.json",
        (*T0, "facts", 2, "claimed_by"),
        None,
        "claimed_by",
    ),
    (
        "claimant on fact",
        Edition,
        "edition.json",
        (*T0, "facts", 0, "claimed_by"),
        "Acme",
        "claimed_by",
    ),
    ("differ, 1 value", Edition, "edition.json", (*T0, "facts", 1, "values", 1), DROP, "2 values"),
    (
        "claim relabelled",
        Edition,
        "edition.json",
        (*T0, "facts", 2, "label"),
        "confirmed",
        "claimed_by",
    ),
    (
        "values on confirmed",
        Edition,
        "edition.json",
        (*T0, "facts", 1, "label"),
        "confirmed",
        "values must be empty",
    ),
    ("confirmed by 1", Edition, "edition.json", (*T0, "facts", 0, "source_item_ids", 1), DROP, "2"),
    (
        "fact, no source",
        Edition,
        "edition.json",
        (*T0, "facts", 2, "source_item_ids"),
        [],
        "source",
    ),
    (
        "same source twice",
        Edition,
        "edition.json",
        (*T0, "facts", 0, "source_item_ids", 1),
        "a1b2c3d4e5f6",
        "more than once",
    ),
    (
        "value from outside",
        Edition,
        "edition.json",
        (*T0, "facts", 1, "values", 1, "source_item_id"),
        "c3d4e5f6a1b2",
        "source_item_ids",
    ),
    ("NaN-like value", Edition, "edition.json", (*T0, "facts", 3, "value"), "NaN", "value"),
    ("bad fact id", Edition, "edition.json", (*T0, "facts", 0, "id"), "f 1", "id"),
    # Story (TRD §4.4)
    ("short story id", Edition, "edition.json", (*T0, "id"), "3fa9c1e0", "id"),
    ("AI with 2 bullets", Edition, "edition.json", (*T0, "bullets", 2), DROP, "bullets"),
    ("plain without sources", Edition, "edition.json", (*TECH0, "sources"), [], "sources"),
    (
        "plain with 4 bullets",
        Edition,
        "edition.json",
        (*TECH0, "bullets"),
        ["a.", "b.", "c.", "d."],
        "bullets",
    ),
    ("4 bullets", Edition, "edition.json", (*T0, "bullets"), ["a.", "b.", "c.", "d."], "bullets"),
    ("empty bullet", Edition, "edition.json", (*T0, "bullets", 0), "", "bullets"),
    (
        "seen after updated",
        Edition,
        "edition.json",
        (*T0, "first_seen"),
        "2026-12-05T00:00:00+00:00",
        "first_seen",
    ),
    ("no items", Edition, "edition.json", (*T0, "item_ids"), [], "item_ids"),
    ("item twice", Edition, "edition.json", (*T0, "item_ids", 1), "a1b2c3d4e5f6", "more than once"),
    ("more evidence than places", Edition, "edition.json", (*T0, "independent_count"), 5, "exceed"),
    ("verified, no evidence", Edition, "edition.json", (*F0, "verified"), True, "verified"),
    ("unverified evidence", Edition, "edition.json", (*T0, "verified"), False, "verified"),
    (
        "printed from 1 place",
        Edition,
        "edition.json",
        F0,
        lambda d: get(d, F0) | {"independent_count": 1, "verified": True, "bar": "print"},
        "FR-BAR-01",
    ),
    ("zero places", Edition, "edition.json", (*F0, "places_found"), 0, "places_found"),
    ("printed, unverified", Edition, "edition.json", (*F0, "bar"), "print", "FR-BAR-01"),
    ("duplicate fact", Edition, "edition.json", (*T0, "facts", 1, "id"), "f1", "more than once"),
    (
        "fact from other story",
        Edition,
        "edition.json",
        (*T0, "facts", 0, "source_item_ids", 1),
        "ffffffffffff",
        "not in item_ids",
    ),
    (
        "source not an item",
        Edition,
        "edition.json",
        (*T0, "sources", 0, "item_id"),
        "ffffffffffff",
        "item_ids",
    ),
    (
        "source twice",
        Edition,
        "edition.json",
        (*T0, "sources", 1, "item_id"),
        "a1b2c3d4e5f6",
        "more than once",
    ),
    (
        "timeline oldest first",
        Edition,
        "edition.json",
        (*T0, "timeline", 0, "at"),
        "2026-12-03T00:00:00+00:00",
        "newest first",
    ),
    (
        "update, no previous",
        Edition,
        "edition.json",
        (*T0, "previous_edition"),
        None,
        "previous_edition",
    ),
    (
        "new with previous",
        Edition,
        "edition.json",
        (*TECH0, "previous_edition"),
        "2026-12-03-daily",
        "previous",
    ),
    (
        "bad previous key",
        Edition,
        "edition.json",
        (*T0, "previous_edition"),
        "2026-12-03-noon",
        "previous",
    ),
    ("ai, no provider", Edition, "edition.json", (*T0, "ai_provider"), None, "ai_provider"),
    ("bad provider", Edition, "edition.json", (*T0, "ai_provider"), "Gemini Pro", "ai_provider"),
    ("negative score", Edition, "edition.json", (*T0, "rank_score"), -0.5, "rank_score"),
    ("empty headline", Edition, "edition.json", (*T0, "headline"), "", "headline"),
    # Brief and SourceRef (TRD §4.5)
    ("empty what", Edition, "edition.json", (*T0, "brief", "what"), "", "what"),
    ("empty why", Edition, "edition.json", (*T0, "brief", "why"), "", "why"),
    ("unknown fact", Edition, "edition.json", (*T0, "brief", "numbers", 0), "f9", "not one of"),
    (
        "number without value",
        Edition,
        "edition.json",
        (*T0, "brief", "numbers", 0),
        "f1",
        "no value",
    ),
    (
        "claim as confirmed",
        Edition,
        "edition.json",
        (*T0, "brief", "confirmed", 0),
        "f3",
        "confirmed",
    ),
    ("confirmed as claim", Edition, "edition.json", (*T0, "brief", "claimed", 0), "f1", "claim"),
    (
        "listed twice",
        Edition,
        "edition.json",
        (*T0, "brief", "confirmed", 1),
        "f1",
        "more than once",
    ),
    ("long source why", Edition, "edition.json", (*T0, "sources", 0, "why"), "x" * 101, "100"),
    ("empty source why", Edition, "edition.json", (*T0, "sources", 0, "why"), "", "why"),
    (
        "http source",
        Edition,
        "edition.json",
        (*T0, "sources", 0, "url"),
        "http://reuters.com/a",
        "https",
    ),
    # Edition (TRD §4.6)
    ("key/date mismatch", Edition, "edition.json", ("key",), "2026-12-05-daily", "key"),
    ("key/kind mismatch", Edition, "edition.json", ("kind",), "weekly", "key"),
    ("bad key", Edition, "edition.json", ("key",), "2026-12-04", "key"),
    ("impossible date key", Edition, "edition.json", ("key",), "2026-02-30-daily", "real date"),
    (
        "release other day",
        Edition,
        "edition.json",
        ("release_at",),
        "2026-12-05T08:00:00+05:30",
        "release_at",
    ),
    ("level 5", Edition, "edition.json", ("quality_level",), 5, "quality_level"),
    ("level -1", Edition, "edition.json", ("quality_level",), -1, "quality_level"),
    ("bad date", Edition, "edition.json", ("date",), "2026-12-04T00:00:00", "date"),
    ("negative stat", Edition, "edition.json", ("stats", "printed"), -1, "printed"),
    (
        "wrong section",
        Edition,
        "edition.json",
        ("sections", "tech", 0, "section"),
        "research",
        "section",
    ),
    (
        "forming in section",
        Edition,
        "edition.json",
        ("sections", "research"),
        lambda d: [get(d, F0)],
        "bar",
    ),
    ("printed in forming", Edition, "edition.json", ("forming",), lambda d: [get(d, TECH0)], "bar"),
    (
        "trending repeated",
        Edition,
        "edition.json",
        ("sections", "tech"),
        lambda d: [get(d, T0), get(d, TECH0)],
        "FR-SEC-02",
    ),
    ("trending forming", Edition, "edition.json", ("trending",), lambda d: [get(d, F0)], "bar"),
    (
        "unreachable twice",
        Edition,
        "edition.json",
        ("sections_unreachable",),
        ["world", "world"],
        "more than once",
    ),
    (
        "unreachable, stories",
        Edition,
        "edition.json",
        ("sections_unreachable",),
        ["tech"],
        "has stories",
    ),
    (
        "6 trending",
        Edition,
        "edition.json",
        ("trending",),
        lambda d: copies(get(d, T0), 6),
        "trending",
    ),
    (
        "9 in a section",
        Edition,
        "edition.json",
        ("sections", "tech"),
        lambda d: copies(get(d, TECH0), 9),
        "tech",
    ),
    (
        "6 forming",
        Edition,
        "edition.json",
        ("forming",),
        lambda d: copies(get(d, F0), 6),
        "forming",
    ),
    ("section missing", Edition, "edition.json", ("sections", "world"), DROP, "Field required"),
    (
        "sections reordered",
        Edition,
        "edition.json",
        ("sections",),
        lambda d: dict(reversed(d["sections"].items())),
        "FR-SEC-01",
    ),
    # Other stores (TRD §4.7)
    (
        "absolute path",
        ArchiveIndex,
        "archive-index.json",
        ("editions", 0, "path"),
        "archive/editions/2026-12-04-daily.json",
        "path",
    ),
    (
        "path of other key",
        ArchiveIndex,
        "archive-index.json",
        ("editions", 0, "path"),
        "editions/2026-12-03-daily.json",
        "path",
    ),
    (
        "key/kind mismatch",
        ArchiveIndex,
        "archive-index.json",
        ("editions", 0, "kind"),
        "weekly",
        "key",
    ),
    (
        "release/key mismatch",
        ArchiveIndex,
        "archive-index.json",
        ("editions", 0, "release_at"),
        "2026-12-05T08:00:00+05:30",
        "key",
    ),
    (
        "negative printed",
        ArchiveIndex,
        "archive-index.json",
        ("editions", 0, "printed"),
        -1,
        "printed",
    ),
    (
        "oldest first",
        ArchiveIndex,
        "archive-index.json",
        ("editions",),
        lambda d: d["editions"][::-1],
        "newest first",
    ),
    (
        "same key twice",
        ArchiveIndex,
        "archive-index.json",
        ("editions",),
        lambda d: d["editions"][:1] * 2,
        "more than once",
    ),
    ("delayed, no edition", Status, "status.json", ("edition_expected",), None, "edition_expected"),
    (
        "bad expected key",
        Status,
        "status.json",
        ("edition_expected",),
        "tomorrow",
        "edition_expected",
    ),
    ("empty message", Status, "status.json", ("message",), "", "message"),
    (
        "duplicate memory",
        StoryMemory,
        "memory.json",
        ("stories", 1, "id"),
        "3fa9c1e07b",
        "more than once",
    ),
    ("memory with brief", StoryMemory, "memory.json", (*M0, "brief"), None, "brief"),
    (
        "bad model key",
        QuotaLedger,
        "ledger.json",
        ("models",),
        lambda d: {"gemini": d["models"]["groq/model-c"]},
        "models",
    ),
    (
        "unknown zone",
        QuotaLedger,
        "ledger.json",
        ("models", "groq/model-c", "resets_at", "tz"),
        "Mars/Base",
        "time zone",
    ),
    (
        "bad reset time",
        QuotaLedger,
        "ledger.json",
        ("models", "groq/model-c", "resets_at", "time"),
        "24:00",
        "HH:MM",
    ),
    (
        "negative edition neurons",
        QuotaLedger,
        "ledger.json",
        ("models", "gemini/model-a", "editions", "2026-12-04-daily", "neurons"),
        -1,
        "neurons",
    ),
    (
        "negative requests",
        QuotaLedger,
        "ledger.json",
        ("models", "groq/model-c", "requests"),
        -1,
        "requests",
    ),
    (
        "step ends early",
        RunLog,
        "run-log.json",
        ("steps", 0, "ended_at"),
        "2026-12-04T01:00:00+00:00",
        "ended_at",
    ),
    (
        "staged early",
        RunLog,
        "run-log.json",
        ("staged_at",),
        "2026-12-04T00:59:00+00:00",
        "staged_at",
    ),
    ("level 7", RunLog, "run-log.json", ("quality_level",), 7, "quality_level"),
    ("negative count", RunLog, "run-log.json", ("steps", 0, "counts", "items"), -3, "items"),
    ("negative drops", RunLog, "run-log.json", ("steps", 1, "drops", "opinion"), -1, "opinion"),
    (
        "bad provider key",
        RunLog,
        "run-log.json",
        ("steps", 1, "ai", "by_provider"),
        {"Gemini AI": {"calls": 1, "tokens": 1}},
        "by_provider",
    ),
    ("bad error type", RunLog, "run-log.json", ("errors", 0, "type"), "not a name", "type"),
    ("bad edition", RunLog, "run-log.json", ("edition",), "2026-12-04-noon", "edition"),
    ("bad checkpoint key", Checkpoint, "checkpoint.json", ("edition",), "today", "edition"),
]


def copies(story: Any, n: int) -> list[Any]:
    """n copies of a story, each with its own ID."""
    return [copy.deepcopy(story) | {"id": f"{i:010x}"} for i in range(n)]


def changed(doc: Any, where: Path_, value: Any) -> Any:
    """`doc` with `where` removed (DROP), computed from the document (callable), or replaced."""
    if value is DROP:
        return drop(doc, where)
    if callable(value):
        return put(doc, where, value(doc))
    return put(doc, where, value)


@pytest.mark.parametrize(
    ("name", "model", "fixture", "where", "value", "words"),
    RULE_CASES,
    ids=[f"{case[1].__name__}:{case[0]}" for case in RULE_CASES],
)
def test_rule_violation_is_rejected(
    name: str, model: type[Contract], fixture: str, where: Path_, value: Any, words: str
) -> None:
    data = changed(load(fixture), where, value)
    if model is Item:  # items.json is a list of items
        with pytest.raises(ValidationError) as info:
            TypeAdapter(list[Item]).validate_json(json.dumps(data))
        error = info.value
    else:
        error = rejects(model, data)
    # Exactly one problem: the one this case introduced, reported in its own words.
    assert error.error_count() == 1, f"{name}: {error}"
    assert words in str(error), f"{name}: {error}"


# ---- Valid variations that must stay accepted -----------------------------------------------


def test_all_sections_may_be_empty() -> None:
    doc = load("edition.json")
    doc["trending"] = []
    doc["forming"] = []
    doc["sections"] = {section: [] for section in doc["sections"]}
    Edition.model_validate_json(json.dumps(doc))


def weekly_edition_doc() -> dict[str, Any]:
    doc: dict[str, Any] = load("edition.json")
    doc.update(
        key="2026-12-06-weekly",
        kind="weekly",
        date="2026-12-06",
        built_at="2026-12-06T02:10:00+00:00",
        release_at="2026-12-06T08:00:00+05:30",
    )
    return doc


def test_weekly_edition_accepts_today_content_without_a_week() -> None:
    doc = weekly_edition_doc()
    doc.pop("week", None)
    edition = Edition.model_validate_json(json.dumps(doc))
    assert edition.week is None
    assert edition.trending
    assert edition.sections.tech
    assert edition.forming


@pytest.mark.parametrize(
    ("fixture", "where", "model"),
    [
        ("run-log.json", ("edition",), RunLog),
        ("checkpoint.json", ("edition",), Checkpoint),
        ("status.json", ("edition_expected",), Status),
    ],
)
def test_stored_keys_reject_the_wrong_kind_for_the_date(
    fixture: str, where: Path_, model: type[Contract]
) -> None:
    error = rejects(model, put(load(fixture), where, "2026-12-06-daily"))
    assert "scheduled kind" in str(error)


def test_week_content_obeys_edition_rules() -> None:
    daily = load("edition.json")
    assert "week" in str(rejects(Edition, {**daily, "week": []}))
    weekly = weekly_edition_doc()
    assert "bar = forming" in str(rejects(Edition, {**weekly, "week": weekly["forming"]}))
    assert "more than once" in str(rejects(Edition, {**weekly, "week": weekly["trending"]}))


def test_story_may_have_a_short_brief_or_none() -> None:
    doc = load("edition.json")
    assert get(doc, (*TECH0, "brief", "why")) is None
    Story.model_validate_json(json.dumps(put(doc, (*T0, "brief"), None)["trending"][0]))


def test_status_may_be_live_without_an_edition() -> None:
    doc = put(load("status.json"), ("state",), "live")
    Status.model_validate_json(json.dumps(put(doc, ("edition_expected",), None)))


def test_discovery_source_may_have_a_tier() -> None:
    Registry.model_validate_json(json.dumps(put(load("registry.json"), (*S1, "tier"), 2)))


def test_forming_story_may_be_verified() -> None:
    # Verified but found in only one place: still Forming (FR-BAR-01).
    doc = load("edition.json")
    story = get(doc, F0)
    story.update(independent_count=1, verified=True)
    Story.model_validate_json(json.dumps(story))


def test_timeline_may_repeat_a_time() -> None:
    story = get(load("edition.json"), T0)
    story["timeline"][1]["at"] = story["timeline"][0]["at"]
    Story.model_validate_json(json.dumps(story))


def test_memory_story_has_every_story_field_but_brief() -> None:
    assert set(Story.model_fields) - set(MemoryStory.model_fields) == {"brief"}
    assert set(MemoryStory.model_fields) <= set(Story.model_fields)


def test_memory_holds_edition_stories_without_brief() -> None:
    edition = load("edition.json")
    printed = [*edition["trending"], *edition["sections"]["tech"], *edition["forming"]]
    stripped = [{k: v for k, v in story.items() if k != "brief"} for story in printed]
    assert load("memory.json")["stories"] == stripped
