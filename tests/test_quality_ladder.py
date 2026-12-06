"""Offline ladder selection (T-M2-11, FR-AI-03/04 and FR-BAR-08)."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_a6_editor import _entry, _run
from test_a6_editor import ctx as ctx

from pipeline.agents.a6_editor import Layout
from pipeline.ai.base import Usage
from pipeline.ai.capacity import Pool
from pipeline.ai.ladder import select_level
from pipeline.ai.ledger import QuotaLedgerGate
from pipeline.clock import FrozenClock
from pipeline.config import Config, EditionCaps, load_config
from pipeline.context import RunContext
from pipeline.schemas import QuotaLedger, RunLog, RunStep
from pipeline.schemas.common import edition_kind_on
from pipeline.schemas.stores import StepAi, StepName
from pipeline.stores import LedgerStore

NOW = datetime(2026, 12, 12, 1, tzinfo=UTC)
EDITION = "2026-12-12-daily"
CONFIG = load_config()
FLASH = "gemini/flash"


def _gate(tmp_path: Path, config: Config = CONFIG) -> QuotaLedgerGate:
    store = LedgerStore(tmp_path)
    store.write(QuotaLedger(schema_version=2, models={}))
    return QuotaLedgerGate(config.providers, store, EDITION, clock=FrozenClock(NOW))


def _caps(tokens: int, calls: int = 150) -> Config:
    caps = EditionCaps(max_calls=calls, max_tokens=tokens)
    return CONFIG.model_copy(
        update={"budget": CONFIG.budget.model_copy(update={"edition_caps": caps})}
    )


@pytest.mark.parametrize(
    ("cap", "expected"), [(50_667, 0), (50_517, 1), (50_417, 2), (36_417, 3), (36_416, 4)]
)
def test_each_level_preserves_print_and_forming(
    tmp_path: Path, ctx: RunContext, cap: int, expected: int
) -> None:
    printed = [_entry(i, "Acme releases a model") for i in range(1, 8)]
    forming = _entry(11, "Unconfirmed tech report", places=2, independent=0)
    sections = ctx.config.sections.model_copy(update={"trending_size": 1})
    layout = _run(
        replace(ctx, config=ctx.config.model_copy(update={"sections": sections})), *printed, forming
    )
    print_ids = [candidate.candidate_id for candidate, _ in printed]
    forming_ids = [forming[0].candidate_id]
    assert len(layout.sections["tech"]) == 6
    assert layout.forming == forming_ids

    config = _caps(cap)
    assert select_level(config, _gate(tmp_path), layout) == expected
    assert layout.trending + layout.sections["tech"] == print_ids
    assert layout.forming == forming_ids
    assert all(candidate.bar == "print" for candidate, _ in printed)
    assert forming[0].bar == "forming"


def test_recheck_steps_down_only_and_keeps_pending_audit_work(tmp_path: Path) -> None:
    config = _caps(19_000)
    gate = _gate(tmp_path)
    layout = Layout(["one", "two"], {}, [], {})
    initial = select_level(config, gate, layout)
    assert initial == 0

    gate.record(FLASH, Usage(input_tokens=8_000), kind="call")
    level = select_level(config, gate, layout, previous_level=initial, processed=1, pending_audit=1)
    assert level == 3
    assert select_level(config, gate, layout, previous_level=level, processed=2) == 3
    assert select_level(config, gate, layout, previous_level=level, processed=2, no_ai=True) == 4


def _log(days_ago: int, calls: int, tokens: int) -> RunLog:
    when = NOW - timedelta(days=days_ago)
    return RunLog(
        schema_version=1,
        edition=f"{when.date().isoformat()}-{edition_kind_on(when.date())}",
        started_at=when,
        staged_at=when,
        steps=[_step("a7_writer", calls, tokens)],
        quality_level=0 if calls else 4,
        errors=[],
    )


def _step(block: StepName, calls: int, tokens: int, **counts: int) -> RunStep:
    return RunStep(
        block=block,
        started_at=NOW,
        ended_at=NOW,
        counts=counts,
        drops={},
        ai=StepAi(calls=calls, tokens=tokens, by_provider={}),
    )


def test_run_log_averages_use_last_seven_weighted_by_calls(tmp_path: Path) -> None:
    layout = Layout(["one"], {}, [], {})
    # Defaults predict 3,750 for writing and 3,334 for an estimated rewrite.
    config = _caps(3_934)
    gate = _gate(tmp_path)
    no_ai = _log(1, 0, 0)
    assert select_level(config, gate, layout, run_logs=[no_ai], previous_level=3) == 4

    # Exactly 600 per call across the last seven logs: (3,000 + 3,000) / (1 + 9).
    logs = [_log(8, 1, 100_000), _log(7, 1, 3_000), _log(2, 9, 3_000), no_ai]
    logs.extend(_log(day, 0, 0) for day in range(3, 7))
    assert select_level(config, gate, layout, run_logs=logs, previous_level=3) == 3


def test_run_logs_distinguish_review_from_rewrite_cost(tmp_path: Path) -> None:
    layout = Layout(["one"], {}, [], {})
    run_log = _log(1, 10, 10_000)
    run_log.steps.append(
        _step(
            "a8_auditor",
            2,
            800,
            review_story_calls=1,
            review_story_tokens=500,
            rewrites_calls=1,
            rewrites_tokens=300,
        )
    )
    config = _caps(1_800)
    gate = _gate(tmp_path)
    assert select_level(config, gate, layout, run_logs=[run_log]) == 0
    assert select_level(_caps(1_799), gate, layout, run_logs=[run_log]) == 3
    assert select_level(_caps(1_299), gate, layout, run_logs=[run_log]) == 4


def test_exhausted_pool_and_edition_share_with_safety(tmp_path: Path) -> None:
    providers = CONFIG.providers.model_copy(
        update={"chains": CONFIG.providers.chains.model_copy(update={"write_story": [FLASH]})}
    )
    config = CONFIG.model_copy(update={"providers": providers})
    gate = _gate(tmp_path, config)
    layout = Layout(["one"], {}, [], {})
    for _ in range(15):
        gate.record(FLASH, Usage(input_tokens=100), kind="call")

    pools, used = gate.remaining()
    assert pools[FLASH] == Pool(3, float("inf"))
    assert (used.calls, used.tokens) == (15, 1_500)
    assert select_level(config, gate, layout) == 0
    gate.record(FLASH, Usage(), kind="retry")
    assert select_level(config, gate, layout) == 4  # 2 * 0.85 cannot fit 2 writes
    for _ in range(2):
        gate.record(FLASH, Usage(), kind="retry")
    assert gate.remaining()[0][FLASH].calls == 0
    assert select_level(config, gate, layout) == 4
    assert select_level(CONFIG, gate, layout) == 0  # The normal chain can still use its next slot.


def test_remaining_reads_reset_and_keeps_edition_charges_without_writing(tmp_path: Path) -> None:
    store = LedgerStore(tmp_path)
    store.write(QuotaLedger(schema_version=2, models={}))
    clock = FrozenClock(NOW)
    previous = QuotaLedgerGate(CONFIG.providers, store, "2026-12-11-daily", clock=clock)
    for _ in range(18):
        previous.record(FLASH, Usage(), kind="call")
    previous.save()

    gate = QuotaLedgerGate(CONFIG.providers, store, EDITION, clock=clock)
    gate.record(FLASH, Usage(input_tokens=700), kind="call")
    gate.save()
    original = store.read()
    assert gate.remaining()[0][FLASH].calls == 1  # Shared daily quota is tighter than the share.
    clock.advance(timedelta(hours=8))
    pools, used = gate.remaining()
    assert pools[FLASH].calls == 17  # Daily charges reset but the edition keeps its charge.
    assert (used.calls, used.tokens) == (1, 700)
    gate.save()
    assert store.read() == original


def test_remaining_caps_include_prior_attempts_and_active_batching_caps(tmp_path: Path) -> None:
    budget = CONFIG.budget.model_copy(
        update={
            "batching": CONFIG.budget.batching.model_copy(
                update={
                    "review_story": True,
                    "tiebreak_and_new_facts": True,
                    "short_writer_context": True,
                    "edition_caps": EditionCaps(max_calls=2, max_tokens=250_000),
                }
            )
        }
    )
    config = CONFIG.model_copy(update={"budget": budget})
    gate = _gate(tmp_path)
    layout = Layout(["one"], {}, [], {})
    assert select_level(config, gate, layout) == 3
    gate.record(FLASH, Usage(), kind="repair")
    assert select_level(config, gate, layout) == 4
