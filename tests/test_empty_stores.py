"""The empty stores a fresh `data` branch starts with are valid (T-M0-06, TRD §4.7).

`fixtures/stores/empty/` holds the exact files committed to the `data` branch when it
was created. These checks are deliberately plain: the full Pydantic models arrive in
`pipeline/schemas/` with T-M1-01, which should then validate these files as well.
"""

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

EMPTY_STORES = Path(__file__).resolve().parent.parent / "fixtures" / "stores" / "empty"

SCHEMA_VERSION = 1  # TRD §4: every stored JSON file starts at schema_version 1

# TRD §4.7 entry shapes, used when a list or map is not empty.
ARCHIVE_ENTRY_KEYS = {"key", "kind", "release_at", "path", "printed"}
LEDGER_MODEL_KEYS = {
    "window_start",
    "requests",
    "tokens",
    "rpd",
    "tpd",
    "rpm",
    "tpm",
    "reset_tz",
    "last_429",
}

Problems = list[str]


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_utc_datetime(value: object) -> bool:
    """TRD §3.2: stored timestamps are UTC ISO 8601 with an explicit offset."""
    if not isinstance(value, str):
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return parsed.utcoffset() == timedelta(0)


def _check_top(doc: object, keys: set[str]) -> Problems:
    if not isinstance(doc, dict):
        return ["top level is not an object"]
    problems: Problems = []
    if set(doc) != keys:
        problems.append(f"keys {sorted(doc)} != {sorted(keys)}")
    version = doc.get("schema_version")
    if not _is_int(version) or version != SCHEMA_VERSION:
        problems.append(f"schema_version is {version!r}, expected {SCHEMA_VERSION}")
    return problems


def check_archive_index(doc: Any) -> Problems:
    problems = _check_top(doc, {"schema_version", "editions"})
    if problems:
        return problems
    editions = doc["editions"]
    if not isinstance(editions, list):
        return ["editions is not a list"]
    for entry in editions:
        if not isinstance(entry, dict) or set(entry) != ARCHIVE_ENTRY_KEYS:
            problems.append(f"bad editions entry {entry!r}")
    return problems


def check_status(doc: Any) -> Problems:
    keys = {"schema_version", "state", "edition_expected", "message", "updated_at"}
    problems = _check_top(doc, keys)
    if problems:
        return problems
    if doc["state"] not in ("live", "delayed"):
        problems.append(f"state is {doc['state']!r}")
    for field in ("edition_expected", "message"):
        if doc[field] is not None and not isinstance(doc[field], str):
            problems.append(f"{field} is not str or null")
    if not _is_utc_datetime(doc["updated_at"]):
        problems.append(f"updated_at {doc['updated_at']!r} is not a UTC ISO 8601 datetime")
    return problems


def check_memory(doc: Any) -> Problems:
    problems = _check_top(doc, {"schema_version", "stories"})
    if problems:
        return problems
    stories = doc["stories"]
    if not isinstance(stories, list) or not all(isinstance(s, dict) for s in stories):
        problems.append("stories is not a list of objects")
    return problems


def check_ledger(doc: Any) -> Problems:
    problems = _check_top(doc, {"schema_version", "models"})
    if problems:
        return problems
    models = doc["models"]
    if not isinstance(models, dict):
        return ["models is not an object"]
    for name, entry in models.items():
        provider, _, model = name.partition("/")
        if not (provider and model):
            problems.append(f"model key {name!r} is not 'provider/model'")
        if not isinstance(entry, dict) or set(entry) != LEDGER_MODEL_KEYS:
            problems.append(f"bad models entry for {name!r}")
    return problems


# Every file a fresh `data` branch holds, by its path on that branch (AR §2 layout).
# Not here on purpose: registry/sources.json (the Steward's setup run writes the first
# registry, and an empty one would fail the size bound of TRD §10.2), archive/editions/
# and logs/ (no edition has run yet), and .lkg copies (made by the first write).
CHECKS: dict[str, Callable[[Any], Problems]] = {
    "archive/index.json": check_archive_index,
    "status.json": check_status,
    "memory/stories.json": check_memory,
    "quota/ledger.json": check_ledger,
}


def _load(rel: str) -> Any:
    return json.loads((EMPTY_STORES / rel).read_text(encoding="utf-8"))


def test_empty_stores_hold_exactly_the_expected_files() -> None:
    files = {p.relative_to(EMPTY_STORES).as_posix() for p in EMPTY_STORES.rglob("*") if p.is_file()}
    assert files == set(CHECKS)


@pytest.mark.parametrize("rel", sorted(CHECKS))
def test_empty_store_validates(rel: str) -> None:
    assert CHECKS[rel](_load(rel)) == []


@pytest.mark.parametrize("rel", sorted(CHECKS))
def test_empty_store_is_empty(rel: str) -> None:
    doc = _load(rel)
    collections = [v for k, v in doc.items() if isinstance(v, list | dict)]
    assert all(len(c) == 0 for c in collections)


@pytest.mark.parametrize("rel", sorted(CHECKS))
def test_empty_store_is_lf_terminated_utf8(rel: str) -> None:
    raw = (EMPTY_STORES / rel).read_bytes()
    assert b"\r" not in raw
    assert raw.endswith(b"\n")
    raw.decode("utf-8")


# The checks above must also reject bad files, or a passing run proves nothing.
@pytest.mark.parametrize(
    ("rel", "change"),
    [
        ("archive/index.json", {"schema_version": 2}),
        ("archive/index.json", {"schema_version": True}),
        ("archive/index.json", {"schema_version": "1"}),
        ("archive/index.json", {"extra": 1}),
        ("archive/index.json", {"editions": {}}),
        ("archive/index.json", {"editions": [{"key": "2026-12-04-morning"}]}),
        ("status.json", {"state": "down"}),
        ("status.json", {"message": 3}),
        ("status.json", {"updated_at": "2026-12-04T02:30:00"}),
        ("status.json", {"updated_at": "2026-12-04T08:00:00+05:30"}),
        ("status.json", {"updated_at": "yesterday"}),
        ("memory/stories.json", {"stories": ["abc"]}),
        ("quota/ledger.json", {"models": []}),
        ("quota/ledger.json", {"models": {"gemini": dict.fromkeys(LEDGER_MODEL_KEYS)}}),
        ("quota/ledger.json", {"models": {"groq/llama": {"requests": 0}}}),
    ],
)
def test_checks_reject_bad_stores(rel: str, change: dict[str, Any]) -> None:
    doc = _load(rel) | change
    assert CHECKS[rel](doc) != []


@pytest.mark.parametrize("rel", sorted(CHECKS))
def test_checks_reject_missing_keys(rel: str) -> None:
    doc = _load(rel)
    del doc["schema_version"]
    assert CHECKS[rel](doc) != []
    assert CHECKS[rel]([]) != []


def test_checks_accept_well_formed_entries() -> None:
    entry = {
        "key": "2026-12-04-morning",
        "kind": "morning",
        "release_at": "2026-12-04T08:00:00+05:30",
        "path": "archive/editions/2026-12-04-morning.json",
        "printed": 12,
    }
    assert check_archive_index(_load("archive/index.json") | {"editions": [entry]}) == []
    ledger = {"models": {"groq/llama": dict.fromkeys(LEDGER_MODEL_KEYS)}}
    assert check_ledger(_load("quota/ledger.json") | ledger) == []
    status = {"state": "delayed", "edition_expected": "2026-12-04-morning", "message": "Late."}
    assert check_status(_load("status.json") | status) == []
