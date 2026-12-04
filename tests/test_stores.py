"""Store access layer: validate-then-swap, `.lkg`, recovery, retention (T-M1-03, TRD §10).

FR-BAK-01 (corrupt-write keeps the old copy), FR-BAK-04 (recovery at build start, one test
per step), FR-CON-04 (7-day rule, exact boundaries). Everything runs on `tmp_path`: no git,
no network. "Now" is passed in, as the Orchestrator passes `clock.now()`.
"""

import logging
import os
import shutil
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast

import pytest

from pipeline.config import Config, load_config
from pipeline.schemas import (
    ArchiveEntry,
    ArchiveIndex,
    Contract,
    Edition,
    QuotaLedger,
    Registry,
    RunLog,
    Status,
    StoryMemory,
)
from pipeline.stores import (
    ArchiveStore,
    LogStore,
    MemoryStore,
    RegistryStore,
    StoreCorrupt,
    StoreFile,
    Stores,
    ValidationError,
    recover_all,
    retention_cutoff,
)

ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = ROOT / "fixtures" / "schemas"
EMPTY_STORES = ROOT / "fixtures" / "stores" / "empty"

IST = timezone(timedelta(hours=5, minutes=30))
# 8:00 AM IST on 11 December: exactly 7 days after the fixture's 2026-12-04 morning release.
NOW = datetime(2026, 12, 11, 2, 30, tzinfo=UTC)
GARBAGE = b'{"schema_version": 1, "sources": [ truncated'


@pytest.fixture(scope="module")
def config() -> Config:
    return load_config()


def _fixture[M: Contract](model: type[M], name: str) -> M:
    return model.model_validate_json((SCHEMAS / name).read_bytes())


def _registry(count: int) -> Registry:
    base = _fixture(Registry, "registry.json").sources[0]
    sources = [base.model_copy(update={"id": f"source-{i}"}) for i in range(count)]
    return Registry(schema_version=1, sources=sources)


def _status(message: str) -> Status:
    return Status(
        schema_version=1,
        state="live",
        edition_expected=None,
        message=message,
        updated_at=datetime(2026, 12, 4, 2, 30, tzinfo=UTC),
    )


def _bytes(doc: Contract) -> bytes:
    return doc.model_dump_json(indent=2).encode() + b"\n"


@pytest.fixture
def stores(tmp_path: Path, config: Config) -> Stores:
    return Stores.open(tmp_path / "data", config)


# ---- Round trip: every store writes and reads back through its model ------------------------


def _round_trips(store: StoreFile[Any], doc: Contract) -> None:
    store.write(doc)
    assert store.read() == doc
    assert store.path.read_bytes() == _bytes(doc)
    assert not store.new_path.exists()


def test_registry_round_trips(stores: Stores) -> None:
    _round_trips(stores.registry, _registry(10))
    assert stores.registry.path.as_posix().endswith("data/registry/sources.json")


def test_memory_round_trips(stores: Stores) -> None:
    _round_trips(stores.memory, _fixture(StoryMemory, "memory.json"))


def test_archive_round_trips(stores: Stores) -> None:
    _round_trips(stores.archive.index, _fixture(ArchiveIndex, "archive-index.json"))
    edition = _fixture(Edition, "edition.json")
    stores.archive.write_edition(edition)
    assert stores.archive.read_edition(edition.key) == edition
    assert stores.archive.read_index() == _fixture(ArchiveIndex, "archive-index.json")
    path = stores.archive.edition(edition.key).path
    assert path.as_posix().endswith("data/archive/editions/2026-12-04-morning.json")


def test_log_round_trips(stores: Stores) -> None:
    run_log = _fixture(RunLog, "run-log.json")
    assert not stores.logs.exists(run_log.edition)
    stores.logs.write(run_log)
    assert stores.logs.exists(run_log.edition)
    assert stores.logs.read(run_log.edition) == run_log
    assert (
        stores.logs.file(run_log.edition)
        .path.as_posix()
        .endswith("data/logs/2026-12-04-morning.json")
    )


def test_ledger_and_status_round_trip(stores: Stores) -> None:
    _round_trips(stores.ledger, _fixture(QuotaLedger, "ledger.json"))
    _round_trips(stores.status, _fixture(Status, "status.json"))


def test_empty_data_branch_reads(tmp_path: Path, config: Config) -> None:
    shutil.copytree(EMPTY_STORES, tmp_path / "data")
    stores = Stores.open(tmp_path / "data", config)
    assert stores.memory.read().stories == []
    assert stores.archive.read_index().editions == []
    assert stores.ledger.read().models == {}
    assert stores.status.read().state == "live"
    # Read as the stores write: same bytes back.
    for store in (stores.memory, stores.archive.index, stores.ledger, stores.status):
        assert _bytes(store.read()) == store.path.read_bytes()


# ---- Write protocol (TRD §10.2, FR-BAK-01) --------------------------------------------------


def test_first_write_has_no_lkg_and_second_keeps_the_previous_copy(stores: Stores) -> None:
    first, second = _status("first"), _status("second")
    stores.status.write(first)
    assert not stores.status.lkg_path.exists()
    stores.status.write(second)
    assert stores.status.read() == second
    assert stores.status.lkg_path.read_bytes() == _bytes(first)
    assert stores.status.lkg_path.name == "status.json.lkg"


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(lambda: _registry(9), id="registry below min_sources"),
        pytest.param(
            lambda: Registry.model_construct(
                schema_version=cast(Any, 2), sources=_registry(10).sources
            ),
            id="wrong schema_version",
        ),
        pytest.param(
            lambda: Registry.model_construct(
                schema_version=1, sources=[*_registry(10).sources, _registry(1).sources[0]]
            ),
            id="duplicate source id",
        ),
        pytest.param(
            lambda: Registry.model_construct(schema_version=1, **cast(Any, {})), id="missing key"
        ),
        pytest.param(
            lambda: Registry.model_construct(schema_version=1, sources=cast(Any, [object()])),
            id="unserialisable",
        ),
    ],
)
def test_corrupt_write_is_rejected_and_the_old_copy_is_untouched(
    stores: Stores, bad: Callable[[], Registry]
) -> None:
    store = stores.registry
    store.write(_registry(11))
    store.write(_registry(12))
    current, lkg = store.path.read_bytes(), store.lkg_path.read_bytes()

    with pytest.raises(ValidationError, match=r"registry/sources\.json"):
        store.write(bad())

    assert store.path.read_bytes() == current
    assert store.lkg_path.read_bytes() == lkg
    assert not store.new_path.exists()
    assert len(store.read().sources) == 12


def test_rejected_write_names_the_bound(stores: Stores) -> None:
    with pytest.raises(ValidationError, match="at least 10 are required"):
        stores.registry.write(_registry(3))
    assert not stores.registry.exists()


def test_edition_over_the_size_bound_is_rejected(tmp_path: Path) -> None:
    edition = _fixture(Edition, "edition.json")
    size = len(_bytes(edition))
    exact = ArchiveStore(tmp_path, retention_days=7, edition_max_bytes=size)
    exact.write_edition(edition)  # exactly at the bound: accepted
    small = ArchiveStore(tmp_path / "small", retention_days=7, edition_max_bytes=size - 1)
    with pytest.raises(ValidationError, match=f"edition is {size} bytes; at most {size - 1}"):
        small.write_edition(edition)
    assert not small.edition(edition.key).exists()


def test_edition_and_log_must_match_their_file(stores: Stores) -> None:
    edition = _fixture(Edition, "edition.json")
    with pytest.raises(ValidationError, match="does not match its file"):
        stores.archive.edition("2026-12-05-morning").write(edition)
    run_log = _fixture(RunLog, "run-log.json")
    with pytest.raises(ValidationError, match="does not match its file"):
        stores.logs.file("2026-12-05-morning").write(run_log)


def test_writing_over_a_corrupt_current_keeps_the_good_lkg(stores: Stores) -> None:
    store = stores.status
    store.write(_status("good"))
    store.write(_status("newer"))
    store.path.write_bytes(GARBAGE)
    store.write(_status("fresh"))
    assert store.read() == _status("fresh")
    assert store.lkg_path.read_bytes() == _bytes(_status("good"))


# ---- Crash in the middle of a write ----------------------------------------------------------


def test_partial_new_file_from_a_crash_is_ignored(stores: Stores) -> None:
    store = stores.registry
    store.write(_registry(10))
    store.new_path.write_bytes(GARBAGE)  # killed while writing .new

    assert store.read() == _registry(10)
    store.write(_registry(11))
    assert store.read() == _registry(11)
    assert not store.new_path.exists()


def _crash_on_replace(monkeypatch: pytest.MonkeyPatch, call: int) -> None:
    real = os.replace
    calls = {"n": 0}

    def replace(src: Any, dst: Any) -> None:
        calls["n"] += 1
        if calls["n"] == call:
            raise OSError("simulated crash")
        real(src, dst)

    monkeypatch.setattr("os.replace", replace)


def test_crash_before_the_swap_leaves_the_current_copy(
    stores: Stores, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = stores.registry
    store.write(_registry(10))
    store.write(_registry(11))
    _crash_on_replace(monkeypatch, call=1)

    with pytest.raises(OSError, match="simulated crash"):
        store.write(_registry(12))

    monkeypatch.undo()
    assert store.read() == _registry(11)
    assert store.lkg_path.read_bytes() == _bytes(_registry(10))
    assert store.recoveries == []


def test_crash_between_the_renames_recovers_from_lkg(
    stores: Stores, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    store = stores.registry
    store.write(_registry(10))
    _crash_on_replace(monkeypatch, call=2)  # current → .lkg done, .new → current not

    with pytest.raises(OSError, match="simulated crash"):
        store.write(_registry(11))

    monkeypatch.undo()
    assert not store.path.exists()
    with caplog.at_level(logging.WARNING):
        assert store.read() == _registry(10)
    assert store.path.read_bytes() == _bytes(_registry(10))
    assert [r.step for r in store.recoveries] == ["lkg"]
    assert "current: missing" in store.recoveries[0].problems


# ---- Recovery (TRD §10.4, FR-BAK-04) ---------------------------------------------------------


def _two_good_writes(store: StoreFile[Status]) -> None:
    store.write(_status("older"))
    store.write(_status("newer"))


@pytest.mark.parametrize(
    "corrupt",
    [
        pytest.param(GARBAGE, id="truncated JSON"),
        pytest.param(b"", id="empty file"),
        pytest.param(b"\xff\xfe", id="not UTF-8"),
        pytest.param(
            _bytes(_status("x")).replace(b'"schema_version": 1', b'"schema_version": 2'),
            id="wrong schema_version",
        ),
        pytest.param(_bytes(_status("x")).replace(b'"live"', b'"down"'), id="bad value"),
    ],
)
def test_corrupt_current_recovers_from_lkg(
    stores: Stores, caplog: pytest.LogCaptureFixture, corrupt: bytes
) -> None:
    store = stores.status
    _two_good_writes(store)
    store.path.write_bytes(corrupt)

    with caplog.at_level(logging.WARNING, logger="pipeline.stores"):
        assert store.read() == _status("older")

    # Restored as current; the last-known-good copy is kept.
    assert store.path.read_bytes() == _bytes(_status("older"))
    assert store.lkg_path.read_bytes() == _bytes(_status("older"))
    [recovery] = store.recoveries
    assert (recovery.store, recovery.step) == ("status.json", "lkg")
    assert recovery.problems[0].startswith("current: ")
    [record] = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert "status.json recovered from lkg" in record.getMessage()
    assert record.__dict__["event"] == "store_recovered"
    assert record.__dict__["data"]["step"] == "lkg"


def test_current_out_of_bounds_recovers_from_lkg(stores: Stores) -> None:
    store = stores.registry
    store.write(_registry(10))
    store.write(_registry(11))
    store.path.write_bytes(_bytes(_registry(4)))  # valid schema, below the size bound

    assert store.read() == _registry(10)
    assert "4 sources" in store.recoveries[0].problems[0]


def test_recover_returns_a_valid_current_unchanged(stores: Stores) -> None:
    _two_good_writes(stores.status)
    assert stores.status.recover() == _status("newer")
    assert stores.status.recoveries == []


def test_corrupt_current_and_lkg_recover_from_the_snapshot(tmp_path: Path, config: Config) -> None:
    asked: list[str] = []

    def snapshot(rel: str) -> bytes | None:
        asked.append(rel)
        return _bytes(_registry(13))

    stores = Stores.open(tmp_path, config, snapshot=snapshot)
    store = stores.registry
    store.path.parent.mkdir(parents=True)
    store.path.write_bytes(GARBAGE)
    store.lkg_path.write_bytes(GARBAGE)

    assert store.read() == _registry(13)
    assert asked == ["registry/sources.json"]
    assert store.path.read_bytes() == _bytes(_registry(13))
    assert store.lkg_path.read_bytes() == GARBAGE  # never replaced by a corrupt copy
    [recovery] = store.recoveries
    assert recovery.step == "snapshot"
    assert recovery.problems[1].startswith("lkg: invalid")


def _memory_with_only(tmp_path: Path, **steps: Any) -> MemoryStore:
    store = MemoryStore(tmp_path, retention_days=7, **steps)
    store.path.parent.mkdir(parents=True)
    store.path.write_bytes(GARBAGE)
    return store


def test_story_memory_is_rebuilt_last(tmp_path: Path) -> None:
    memory = _fixture(StoryMemory, "memory.json")
    store = _memory_with_only(tmp_path, snapshot=lambda rel: None, rebuild=lambda: memory)

    assert store.read() == memory
    assert store.path.read_bytes() == _bytes(memory)
    [recovery] = store.recoveries
    assert recovery.step == "rebuild"
    assert recovery.problems[1:] == ("lkg: missing", "snapshot: not in the latest snapshot")


def test_a_bad_snapshot_falls_through_to_the_rebuild(tmp_path: Path) -> None:
    memory = _fixture(StoryMemory, "memory.json")
    store = _memory_with_only(tmp_path, snapshot=lambda rel: GARBAGE, rebuild=lambda: memory)
    assert store.read() == memory
    assert store.recoveries[0].problems[2].startswith("snapshot: invalid")


def test_an_invalid_rebuild_is_rejected(tmp_path: Path) -> None:
    bad = StoryMemory.model_construct(schema_version=1, stories=cast(Any, "nope"))
    store = _memory_with_only(tmp_path, rebuild=lambda: bad)
    with pytest.raises(StoreCorrupt, match="write rejected"):
        store.read()
    assert store.path.read_bytes() == GARBAGE


def test_current_and_lkg_corrupt_is_a_clear_error(stores: Stores) -> None:
    store = stores.status
    _two_good_writes(store)
    store.path.write_bytes(GARBAGE)
    store.lkg_path.write_bytes(b"[]")

    with pytest.raises(StoreCorrupt) as caught:
        store.read()

    message = str(caught.value)
    assert message.startswith("status.json: no valid copy found: current: invalid")
    for step in ("; lkg: invalid", "; snapshot: no snapshot source configured", "; rebuild: not"):
        assert step in message
    # Nothing is overwritten: the owner can still inspect both files.
    assert store.path.read_bytes() == GARBAGE
    assert store.lkg_path.read_bytes() == b"[]"
    assert store.recoveries == []


def test_a_missing_store_is_reported(stores: Stores) -> None:
    with pytest.raises(StoreCorrupt, match="current: missing; lkg: missing"):
        stores.registry.read()


def test_an_unreadable_store_is_reported(stores: Stores) -> None:
    stores.status.path.mkdir(parents=True)  # a folder where the file should be
    with pytest.raises(StoreCorrupt, match="current: cannot read"):
        stores.status.read()


# ---- Recovery of every store at build start -------------------------------------------------


def _fresh_data(tmp_path: Path, config: Config, **steps: Any) -> Stores:
    shutil.copytree(EMPTY_STORES, tmp_path / "data")
    stores = Stores.open(tmp_path / "data", config, **steps)
    stores.registry.write(_registry(10))
    return stores


def test_recover_all_on_valid_stores_recovers_nothing(tmp_path: Path, config: Config) -> None:
    assert recover_all(_fresh_data(tmp_path, config)) == []


def test_recover_all_recovers_each_corrupt_store(tmp_path: Path, config: Config) -> None:
    stores = _fresh_data(tmp_path, config)
    edition = _fixture(Edition, "edition.json")
    stores.archive.write_edition(edition)
    stores.archive.write_edition(edition)
    stores.archive.write_index(_fixture(ArchiveIndex, "archive-index.json"))
    stores.archive.write_index(_fixture(ArchiveIndex, "archive-index.json"))
    evening = edition.model_copy(update=_edition_on(date(2026, 12, 3), "evening"))
    stores.archive.write_edition(evening)
    stores.memory.write(_fixture(StoryMemory, "memory.json"))
    stores.registry.write(_registry(11))
    for store in (stores.registry, stores.memory, stores.archive.edition(edition.key)):
        store.path.write_bytes(GARBAGE)

    recoveries = recover_all(stores)

    assert [(r.store, r.step) for r in recoveries] == [
        ("registry/sources.json", "lkg"),
        ("memory/stories.json", "lkg"),
        ("archive/editions/2026-12-04-morning.json", "lkg"),
    ]
    assert stores.registry.read() == _registry(10)
    assert recover_all(stores) == []


def test_recover_all_reports_every_unrecoverable_store(tmp_path: Path, config: Config) -> None:
    stores = _fresh_data(tmp_path, config)
    stores.archive.write_index(_fixture(ArchiveIndex, "archive-index.json"))
    stores.status.path.write_bytes(GARBAGE)

    with pytest.raises(StoreCorrupt) as caught:
        recover_all(stores)

    message = str(caught.value)
    assert message.startswith("stores could not be recovered:\n")
    assert "archive/editions/2026-12-04-morning.json: no valid copy" in message
    assert "archive/editions/2026-12-03-evening.json: no valid copy" in message
    assert "status.json: no valid copy" in message
    assert "registry" not in message


def test_recover_all_skips_editions_when_the_index_is_lost(tmp_path: Path, config: Config) -> None:
    stores = _fresh_data(tmp_path, config)
    stores.archive.index.path.write_bytes(GARBAGE)
    with pytest.raises(StoreCorrupt) as caught:
        recover_all(stores)
    assert "archive/index.json: no valid copy" in str(caught.value)
    assert "editions" not in str(caught.value)


# ---- Retention (TRD §10.3, FR-CON-04) --------------------------------------------------------


def test_retention_comes_from_schedule_yaml(stores: Stores, config: Config) -> None:
    assert stores.memory.retention_days == config.schedule.retention_days == 7
    assert stores.archive.retention_days == stores.logs.retention_days == 7


def test_cutoff_is_exactly_the_window(config: Config) -> None:
    assert retention_cutoff(NOW, 7) == datetime(2026, 12, 4, 2, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    ("now", "days", "match"),
    [
        (datetime(2026, 12, 11, 2, 30), 7, "UTC datetime"),  # noqa: DTZ001
        (datetime(2026, 12, 11, 8, 0, tzinfo=IST), 7, "UTC datetime"),
        (NOW, 0, "must be positive"),
    ],
)
def test_cutoff_rejects_bad_input(now: datetime, days: int, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        retention_cutoff(now, days)


def _memory_updated(*ages: timedelta) -> StoryMemory:
    base = _fixture(StoryMemory, "memory.json").stories[0]
    stories = []
    for i, age in enumerate(ages):
        when = NOW - age
        stories.append(
            base.model_copy(update={"id": f"{i:010x}", "updated": when, "first_seen": when})
        )
    return StoryMemory(schema_version=1, stories=stories)


SECOND = timedelta(seconds=1)
WEEK = timedelta(days=7)


def test_memory_prune_boundaries(stores: Stores) -> None:
    stores.memory.write(_memory_updated(timedelta(0), WEEK - SECOND, WEEK, WEEK + SECOND, 2 * WEEK))

    assert stores.memory.prune(NOW) == 2

    kept = [NOW - story.updated for story in stores.memory.read().stories]
    assert kept == [timedelta(0), WEEK - SECOND, WEEK]
    assert stores.memory.prune(NOW) == 0


def test_prune_without_removals_does_not_rewrite(stores: Stores) -> None:
    stores.memory.write(_memory_updated(timedelta(0)))
    assert stores.memory.prune(NOW) == 0
    assert not stores.memory.lkg_path.exists()


def _edition_on(day: date, kind: str) -> dict[str, Any]:
    hour = 8 if kind == "morning" else 19
    return {
        "key": f"{day.isoformat()}-{kind}",
        "kind": kind,
        "date": day,
        "release_at": datetime(day.year, day.month, day.day, hour, tzinfo=IST),
    }


def _publish(stores: Stores, *editions: tuple[date, str]) -> None:
    base = _fixture(Edition, "edition.json")
    entries = []
    for day, kind in editions:
        edition = base.model_copy(update=_edition_on(day, kind))
        stores.archive.write_edition(edition)
        stores.archive.write_edition(edition)  # second write leaves a .lkg to prune too
        entries.append(
            ArchiveEntry(
                key=edition.key,
                kind=edition.kind,
                release_at=edition.release_at,
                path=f"editions/{edition.key}.json",
                printed=2,
            )
        )
    entries.sort(key=lambda e: e.release_at, reverse=True)
    stores.archive.write_index(ArchiveIndex(schema_version=1, editions=entries))


def _edition_files(stores: Stores) -> list[str]:
    folder = stores.archive.data_dir / "archive" / "editions"
    return sorted(p.name for p in folder.iterdir())


def test_archive_prune_boundaries(stores: Stores) -> None:
    _publish(
        stores,
        (date(2026, 12, 10), "evening"),
        (date(2026, 12, 4), "morning"),  # released exactly 7 days before NOW: kept
        (date(2026, 12, 3), "evening"),  # 7 days and 7.5 hours: removed
        (date(2026, 12, 1), "morning"),
    )

    assert stores.archive.prune(NOW) == 2

    keys = [entry.key for entry in stores.archive.read_index().editions]
    assert keys == ["2026-12-10-evening", "2026-12-04-morning"]
    assert _edition_files(stores) == [
        "2026-12-04-morning.json",
        "2026-12-04-morning.json.lkg",
        "2026-12-10-evening.json",
        "2026-12-10-evening.json.lkg",
    ]
    # One second later the 4 December morning edition is past the window.
    assert stores.archive.prune(NOW + SECOND) == 1
    assert [e.key for e in stores.archive.read_index().editions] == ["2026-12-10-evening"]


def test_archive_prune_removes_old_unlisted_editions(
    stores: Stores, caplog: pytest.LogCaptureFixture
) -> None:
    _publish(stores, (date(2026, 12, 10), "evening"))
    base = _fixture(Edition, "edition.json")
    for day, kind in [(date(2026, 12, 2), "morning"), (date(2026, 12, 9), "morning")]:
        stores.archive.write_edition(base.model_copy(update=_edition_on(day, kind)))
    unreadable = stores.archive.edition("2026-11-30-morning").path
    unreadable.write_bytes(GARBAGE)

    with caplog.at_level(logging.WARNING):
        assert stores.archive.prune(NOW) == 1

    assert _edition_files(stores) == [
        "2026-11-30-morning.json",
        "2026-12-09-morning.json",
        "2026-12-10-evening.json",
        "2026-12-10-evening.json.lkg",
    ]
    messages = [r.getMessage() for r in caplog.records]
    assert any("2026-11-30-morning: unlisted edition left" in m for m in messages)


def test_archive_prune_on_an_empty_archive(tmp_path: Path, config: Config) -> None:
    shutil.copytree(EMPTY_STORES, tmp_path / "data")
    stores = Stores.open(tmp_path / "data", config)
    assert stores.archive.prune(NOW) == 0


def _write_log(stores: Stores, key: str, started: datetime) -> None:
    run_log = _fixture(RunLog, "run-log.json")
    doc = run_log.model_copy(
        update={"edition": key, "started_at": started, "staged_at": None, "steps": [], "errors": []}
    )
    stores.logs.write(doc)


def _log_files(stores: Stores) -> list[str]:
    return sorted(p.name for p in (stores.logs.data_dir / "logs").iterdir())


def test_log_prune_boundaries(stores: Stores, caplog: pytest.LogCaptureFixture) -> None:
    _write_log(stores, "2026-12-10-morning", NOW - timedelta(days=1))
    _write_log(stores, "2026-12-04-morning", NOW - WEEK)
    _write_log(stores, "2026-12-04-morning", NOW - WEEK)  # with a .lkg
    _write_log(stores, "2026-12-03-evening", NOW - WEEK - SECOND)
    _write_log(stores, "2026-12-03-evening", NOW - WEEK - SECOND)
    # Only a .lkg left (crash between the renames): recovered, then judged by its age.
    _write_log(stores, "2026-12-02-morning", NOW - 2 * WEEK)
    _write_log(stores, "2026-12-02-morning", NOW - 2 * WEEK)
    stores.logs.file("2026-12-02-morning").path.unlink()
    # Unreadable: left in place with a warning.
    (stores.logs.data_dir / "logs" / "2026-11-20-morning.json").write_bytes(GARBAGE)
    (stores.logs.data_dir / "logs" / "notes.txt").write_text("not a log")

    with caplog.at_level(logging.WARNING):
        assert stores.logs.prune(NOW) == 2

    assert _log_files(stores) == [
        "2026-11-20-morning.json",
        "2026-12-04-morning.json",
        "2026-12-04-morning.json.lkg",
        "2026-12-10-morning.json",
        "notes.txt",
    ]
    assert any("2026-11-20-morning: log left in place" in r.getMessage() for r in caplog.records)


def test_log_prune_without_logs(stores: Stores) -> None:
    assert stores.logs.prune(NOW) == 0


def test_stores_prune_applies_every_retention(tmp_path: Path, config: Config) -> None:
    stores = _fresh_data(tmp_path, config)
    stores.memory.write(_memory_updated(timedelta(0), WEEK + SECOND))
    _publish(stores, (date(2026, 12, 10), "evening"), (date(2026, 12, 1), "morning"))
    _write_log(stores, "2026-12-01-morning", NOW - 2 * WEEK)

    assert stores.prune(NOW) == {"memory": 1, "archive": 1, "logs": 1}
    # The registry, ledger and status are not subject to retention.
    assert len(stores.registry.read().sources) == 10


def test_constructors_take_config_values(tmp_path: Path) -> None:
    registry = RegistryStore(tmp_path, min_sources=2)
    registry.write(_registry(2))
    assert LogStore(tmp_path, retention_days=3).retention_days == 3
