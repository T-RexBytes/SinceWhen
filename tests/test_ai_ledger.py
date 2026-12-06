"""Offline checks for the persisted quota gate (FR-AI-06)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from pipeline.ai.base import Usage
from pipeline.ai.ledger import QuotaLedgerGate
from pipeline.clock import FrozenClock
from pipeline.config import load_config
from pipeline.schemas import QuotaLedger
from pipeline.stores import LedgerStore

EDITION = "2026-12-04-daily"
START = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
FLASH = "gemini/flash"
GROQ = "groq/gpt-oss-20b"
WORKERS = "workers_ai/main"
CONFIG = load_config().providers


def test_edition_share_survives_resume_and_keeps_slots_independent(tmp_path: Path) -> None:
    store = LedgerStore(tmp_path)
    store.write(QuotaLedger(schema_version=2, models={}))
    clock = FrozenClock(START)
    gate = QuotaLedgerGate(CONFIG, store, EDITION, clock=clock)
    for _ in range(18):
        assert gate.allows(FLASH, 0, 0)
        gate.record(FLASH, Usage(), kind="call")
    gate.save()

    resumed = QuotaLedgerGate(CONFIG, LedgerStore(tmp_path), EDITION, clock=clock)
    assert not resumed.allows(FLASH, 0, 0)
    assert resumed.allows("gemini/flash-lite", 0, 0)
    another = QuotaLedgerGate(CONFIG, LedgerStore(tmp_path), "2026-12-05-daily", clock=clock)
    for _ in range(2):
        assert another.allows(FLASH, 0, 0)
        another.record(FLASH, Usage(), kind="call")
    assert not another.allows(FLASH, 0, 0)


@pytest.mark.parametrize("raw", [None, b'{"schema_version": 1, "models": {}}', b"{"])
def test_recovered_ledger_keeps_one_conservative_edition_allowance(
    tmp_path: Path, raw: bytes | None
) -> None:
    store = LedgerStore(tmp_path)
    if raw is not None:
        store.path.parent.mkdir()
        store.path.write_bytes(raw)
    # The build's initial store recovery may open the ledger before the quota gate does.
    assert store.read().models == {}
    assert store.read().schema_version == 2
    clock = FrozenClock(START)
    gate = QuotaLedgerGate(CONFIG, store, EDITION, clock=clock)
    for _ in range(9):  # floor((20 / 2) * 0.9)
        assert gate.allows(FLASH, 0, 0)
        gate.record(FLASH, Usage(), kind="call")
    assert not gate.allows(FLASH, 0, 0)
    clock.advance(timedelta(days=1))
    assert not gate.allows(FLASH, 0, 0)


@pytest.mark.parametrize(
    ("slot", "reset"),
    [
        (FLASH, datetime(2026, 12, 4, 8, 0, tzinfo=UTC)),
        (FLASH, datetime(2026, 7, 4, 7, 0, tzinfo=UTC)),
        (GROQ, datetime(2026, 12, 4, 0, 0, tzinfo=UTC)),
    ],
)
def test_reset_rolls_the_daily_window_but_not_edition_usage(
    tmp_path: Path, slot: str, reset: datetime
) -> None:
    clock = FrozenClock(reset - timedelta(seconds=1))
    store = LedgerStore(tmp_path)
    gate = QuotaLedgerGate(CONFIG, store, EDITION, clock=clock)
    gate.record(slot, Usage(input_tokens=5), kind="retry")
    clock.set(reset)
    gate.record(slot, Usage(output_tokens=7), kind="repair")
    gate.save()
    model = store.read().models[slot]
    assert (model.window_start, model.requests, model.tokens) == (reset, 1, 7)
    assert (model.editions[EDITION].requests, model.editions[EDITION].tokens) == (2, 12)


def test_daily_tokens_neurons_and_last_429_are_persisted(tmp_path: Path) -> None:
    clock = FrozenClock(START)
    store = LedgerStore(tmp_path)
    store.write(QuotaLedger(schema_version=2, models={}))
    gate = QuotaLedgerGate(CONFIG, store, EDITION, clock=clock)
    gate.record(GROQ, Usage(input_tokens=170_000), kind="call")
    assert gate.allows(GROQ, 9_000, 1_000)
    assert not gate.allows(GROQ, 9_001, 1_000)
    gate.record(WORKERS, Usage(neurons=9_000), kind="repair")
    gate.record(GROQ, Usage(rate_limited=True), kind="retry")
    gate.save()

    resumed = QuotaLedgerGate(CONFIG, LedgerStore(tmp_path), EDITION, clock=clock)
    assert not resumed.allows(WORKERS, 0, 0)
    models = store.read().models
    assert models[WORKERS].neurons == 9_000
    assert (models[GROQ].last_429, models[GROQ].requests) == (START, 2)


def test_minute_history_survives_resume(tmp_path: Path) -> None:
    store = LedgerStore(tmp_path)
    store.write(QuotaLedger(schema_version=2, models={}))
    clock = FrozenClock(START)
    gate = QuotaLedgerGate(CONFIG, store, EDITION, clock=clock)
    gate.record(GROQ, Usage(input_tokens=7_999), kind="call")
    gate.save()
    resumed = QuotaLedgerGate(CONFIG, LedgerStore(tmp_path), EDITION, clock=clock)
    assert resumed.wait_for(GROQ, 1) == 0
    assert resumed.wait_for(GROQ, 2) == 60
    clock.advance(timedelta(seconds=60))
    assert resumed.wait_for(GROQ, 2) == 0


def test_groq_reported_headroom_stays_on_its_slot_and_expires(tmp_path: Path) -> None:
    clock = FrozenClock(START)
    gate = QuotaLedgerGate(CONFIG, LedgerStore(tmp_path), EDITION, clock=clock)
    remaining = {
        f"x-ratelimit-remaining-{unit}": str(value)
        for unit, value in (("requests", 0), ("tokens", 100))
    }
    gate.record(GROQ, Usage(rate_limit_headers=remaining), kind="call")
    other = "groq/qwen"
    assert gate.wait_for(GROQ, 101) == 60
    assert gate.wait_for(GROQ, 100) == 0
    assert gate.wait_for(other, 101) == 0
    assert gate.allows(other, 0, 0)
    assert not gate.allows(GROQ, 0, 0)
    clock.advance(timedelta(days=1))
    assert gate.wait_for(GROQ, 101) == 0
    assert gate.allows(GROQ, 0, 0)


def test_unreported_neurons_spend_the_remaining_edition_allowance(tmp_path: Path) -> None:
    gate = QuotaLedgerGate(CONFIG, LedgerStore(tmp_path), EDITION, clock=FrozenClock(START))
    assert gate.allows(WORKERS, 0, 0)
    gate.record(WORKERS, Usage(rate_limited=True), kind="call")
    assert gate.allows(WORKERS, 0, 0)
    gate.record(WORKERS, Usage(), kind="retry")
    assert not gate.allows(WORKERS, 0, 0)


def test_only_recent_editions_are_kept(tmp_path: Path) -> None:
    store = LedgerStore(tmp_path)
    for day in range(7, 13):
        key = f"2026-12-{day:02}-daily"
        gate = QuotaLedgerGate(CONFIG, store, key, clock=FrozenClock(START))
        gate.record(GROQ, Usage(), kind="call")
        gate.save()
    for day in range(14, 18):
        gate = QuotaLedgerGate(CONFIG, store, f"2026-12-{day}-daily", clock=FrozenClock(START))
        gate.record(GROQ, Usage(), kind="call")
        gate.save()
    kept = store.read().models[GROQ].editions
    assert len(kept) == 8
    assert min(kept) == "2026-12-09-daily"
    assert max(kept) == "2026-12-17-daily"
