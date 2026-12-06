"""The empty stores a fresh `data` branch starts with are valid (T-M0-06, T-M1-01, TRD §4.7).

`fixtures/stores/empty/` holds the current empty store shapes. Each is validated against
its `pipeline/schemas/` model, the way the stores read it.
"""

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from pipeline.schemas import ArchiveIndex, Contract, QuotaLedger, Status, StoryMemory

EMPTY_STORES = Path(__file__).resolve().parent.parent / "fixtures" / "stores" / "empty"

# Every file a fresh `data` branch holds, by its path on that branch (AR §2 layout).
# Not here on purpose: registry/sources.json (the Steward's setup run writes the first
# registry, and an empty one would fail the size bound of TRD §10.2), archive/editions/
# and logs/ (no edition has run yet), and .lkg copies (made by the first write).
MODELS: dict[str, type[Contract]] = {
    "archive/index.json": ArchiveIndex,
    "status.json": Status,
    "memory/stories.json": StoryMemory,
    "quota/ledger.json": QuotaLedger,
}


def _text(rel: str) -> str:
    return (EMPTY_STORES / rel).read_text(encoding="utf-8")


def _load(rel: str) -> Any:
    return json.loads(_text(rel))


def _validate(rel: str, doc: Any) -> Contract:
    return MODELS[rel].model_validate_json(json.dumps(doc))


def test_empty_stores_hold_exactly_the_expected_files() -> None:
    files = {p.relative_to(EMPTY_STORES).as_posix() for p in EMPTY_STORES.rglob("*") if p.is_file()}
    assert files == set(MODELS)


@pytest.mark.parametrize("rel", sorted(MODELS))
def test_empty_store_validates_and_round_trips(rel: str) -> None:
    model = MODELS[rel].model_validate_json(_text(rel))
    assert json.loads(model.model_dump_json()) == _load(rel)


@pytest.mark.parametrize("rel", sorted(MODELS))
def test_empty_store_is_empty(rel: str) -> None:
    doc = _load(rel)
    collections = [v for v in doc.values() if isinstance(v, list | dict)]
    assert all(len(c) == 0 for c in collections)


def test_empty_status_is_live() -> None:
    status = Status.model_validate_json(_text("status.json"))
    assert status.state == "live"
    assert status.edition_expected is None


@pytest.mark.parametrize("rel", sorted(MODELS))
def test_empty_store_is_lf_terminated_utf8(rel: str) -> None:
    raw = (EMPTY_STORES / rel).read_bytes()
    assert b"\r" not in raw
    assert raw.endswith(b"\n")
    raw.decode("utf-8")


# The models must also reject bad files, or a passing run proves nothing.
@pytest.mark.parametrize(
    ("rel", "change"),
    [
        ("archive/index.json", {"schema_version": 2}),
        ("archive/index.json", {"schema_version": True}),
        ("archive/index.json", {"schema_version": "1"}),
        ("archive/index.json", {"extra": 1}),
        ("archive/index.json", {"editions": {}}),
        ("archive/index.json", {"editions": [{"key": "2026-12-04-daily"}]}),
        ("status.json", {"state": "down"}),
        ("status.json", {"message": 3}),
        ("status.json", {"updated_at": "2026-12-04T02:30:00"}),
        ("status.json", {"updated_at": "2026-12-04T08:00:00+05:30"}),
        ("status.json", {"updated_at": "yesterday"}),
        ("status.json", {"state": "delayed"}),
        ("memory/stories.json", {"stories": ["abc"]}),
        ("memory/stories.json", {"stories": [{}]}),
        ("quota/ledger.json", {"models": []}),
        ("quota/ledger.json", {"models": {"gemini": {}}}),
        ("quota/ledger.json", {"models": {"groq/llama": {"requests": 0}}}),
    ],
)
def test_models_reject_bad_stores(rel: str, change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        _validate(rel, _load(rel) | change)


@pytest.mark.parametrize("rel", sorted(MODELS))
def test_models_reject_missing_keys(rel: str) -> None:
    doc = _load(rel)
    del doc["schema_version"]
    with pytest.raises(ValidationError):
        _validate(rel, doc)
    with pytest.raises(ValidationError):
        _validate(rel, [])


def test_models_accept_well_formed_entries() -> None:
    entry = {
        "key": "2026-12-04-daily",
        "kind": "daily",
        "release_at": "2026-12-04T08:00:00+05:30",
        "path": "editions/2026-12-04-daily.json",
        "printed": 12,
    }
    _validate("archive/index.json", _load("archive/index.json") | {"editions": [entry]})
    usage = {
        "window_start": "2026-12-04T00:00:00+00:00",
        "requests": 3,
        "tokens": 4200,
        "neurons": 0,
        "rpd": 1000,
        "tpd": 500000,
        "rpm": 30,
        "tpm": 6000,
        "npd": None,
        "resets_at": {"time": "00:00", "tz": "UTC"},
        "editions": {},
        "recent": [],
        "headroom": None,
        "last_429": None,
    }
    _validate("quota/ledger.json", _load("quota/ledger.json") | {"models": {"groq/llama": usage}})
    status = {"state": "delayed", "edition_expected": "2026-12-04-daily", "message": "Late."}
    _validate("status.json", _load("status.json") | status)
