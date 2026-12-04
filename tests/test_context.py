"""RunContext construction, frozen time, step scoping and deadlines (T-M1-02, TRD §5.1)."""

import io
import json
from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from pipeline.clock import FrozenClock, SystemClock
from pipeline.config import Config, load_config
from pipeline.context import RunContext
from pipeline.errors import DeadlineReached

KEY = "2026-12-04-morning"
START = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)  # 06:30 IST: the morning build starts
CUTOFF = datetime(2026, 12, 4, 2, 15, tzinfo=UTC)  # 07:45 IST
FAKE_KEY = "fake-groq-key-0123456789"  # a stand-in value, not a real secret


@pytest.fixture(scope="module")
def config() -> Config:
    return load_config()


def make_ctx(
    config: Config,
    key: str = KEY,
    at: datetime = START,
    **kwargs: object,
) -> tuple[RunContext, FrozenClock, io.StringIO]:
    clock = FrozenClock(at)
    stream = io.StringIO()
    kwargs.setdefault("environ", {})
    ctx = RunContext.create(
        key,
        config=config,
        stores=object(),
        ai=object(),  # type: ignore[arg-type]
        clock=clock,
        log_stream=stream,
        **kwargs,  # type: ignore[arg-type]
    )
    return ctx, clock, stream


# ---- Construction -----------------------------------------------------------------------------


def test_create_fills_every_trd_field(config: Config) -> None:
    stores, ai = object(), object()
    ctx = RunContext.create(
        KEY,
        config=config,
        stores=stores,
        ai=ai,  # type: ignore[arg-type]
        clock=FrozenClock(START),
        dry_run=True,
        no_ai=True,
        environ={},
    )
    assert ctx.edition_key == KEY
    assert ctx.kind == "morning"
    assert ctx.now() == START
    assert ctx.deadline == CUTOFF
    assert ctx.step_deadline == CUTOFF
    assert ctx.config is config
    assert ctx.stores is stores
    assert ctx.ai is ai
    assert ctx.log.edition == KEY
    assert ctx.log.block is None
    assert ctx.block is None
    assert (ctx.dry_run, ctx.no_ai) == (True, True)


def test_defaults(config: Config) -> None:
    ctx = RunContext.create(KEY, config=config, stores=object(), ai=object(), environ={})  # type: ignore[arg-type]
    assert isinstance(ctx.clock, SystemClock)
    assert (ctx.dry_run, ctx.no_ai) == (False, False)


def test_evening_deadline_is_the_evening_cutoff(config: Config) -> None:
    ctx, _, _ = make_ctx(config, key="2026-12-04-evening")
    assert ctx.kind == "evening"
    assert ctx.deadline == datetime(2026, 12, 4, 13, 15, tzinfo=UTC)  # 18:45 IST


def test_deadline_can_be_overridden_and_is_kept_in_utc(config: Config) -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    ctx, _, _ = make_ctx(config, deadline=datetime(2026, 12, 4, 9, 0, tzinfo=ist))
    assert ctx.deadline == datetime(2026, 12, 4, 3, 30, tzinfo=UTC)
    assert ctx.deadline.isoformat() == "2026-12-04T03:30:00+00:00"
    assert ctx.step_deadline == ctx.deadline


def test_bad_edition_key_is_rejected(config: Config) -> None:
    with pytest.raises(ValueError, match="edition key"):
        make_ctx(config, key="2026-12-04-noon")


def test_kind_must_match_the_key(config: Config) -> None:
    ctx, _, _ = make_ctx(config)
    with pytest.raises(ValueError, match="does not match edition key"):
        replace(ctx, kind="evening")


def test_naive_deadline_is_rejected(config: Config) -> None:
    ctx, _, _ = make_ctx(config)
    with pytest.raises(ValueError, match="naive"):
        replace(ctx, deadline=datetime(2026, 12, 4, 2, 15))  # noqa: DTZ001 (the case under test)


def test_step_deadline_cannot_be_after_deadline(config: Config) -> None:
    ctx, _, _ = make_ctx(config)
    with pytest.raises(ValueError, match="step_deadline"):
        replace(ctx, step_deadline=CUTOFF + timedelta(seconds=1))


def test_context_is_immutable(config: Config) -> None:
    ctx, _, _ = make_ctx(config)
    with pytest.raises(FrozenInstanceError):
        ctx.dry_run = True  # type: ignore[misc]


def test_repr_leaves_out_config_and_services(config: Config) -> None:
    ctx, _, _ = make_ctx(config)
    text = repr(ctx)
    assert KEY in text
    assert "config=" not in text
    assert "log=" not in text


# ---- Frozen clock -----------------------------------------------------------------------------


def test_now_comes_from_the_frozen_clock(config: Config) -> None:
    ctx, clock, _ = make_ctx(config)
    assert ctx.now() == ctx.now() == START
    clock.advance(timedelta(minutes=10))
    assert ctx.now() == START + timedelta(minutes=10)
    assert ctx.now().isoformat() == "2026-12-04T01:10:00+00:00"


def test_same_frozen_time_gives_identical_logs(config: Config) -> None:
    # Two runs at the same frozen time write byte-identical log lines (repeatable builds).
    outputs = []
    for _ in range(2):
        ctx, _, stream = make_ctx(config)
        ctx.for_step("a1_collector").log.info("step.start", counts={"sources": 3})
        outputs.append(stream.getvalue())
    assert outputs[0] == outputs[1]
    assert json.loads(outputs[0])["ts"] == "2026-12-04T01:00:00+00:00"


# ---- Steps and deadlines ----------------------------------------------------------------------


def test_for_step_uses_the_budget_from_config(config: Config) -> None:
    ctx, _, stream = make_ctx(config)
    step = ctx.for_step("a1_collector")
    minutes = config.budget.steps_min.a1_collector
    assert step.block == "a1_collector"
    assert step.step_deadline == START + timedelta(minutes=minutes)
    assert step.deadline == ctx.deadline
    assert step.time_left() == timedelta(minutes=minutes)
    step.log.info("step.start")
    assert json.loads(stream.getvalue())["block"] == "a1_collector"
    # The run-wide context is unchanged.
    assert ctx.block is None
    assert ctx.step_deadline == CUTOFF


def test_for_step_with_an_explicit_budget(config: Config) -> None:
    ctx, _, _ = make_ctx(config)
    step = ctx.for_step("a7_writer", timedelta(minutes=3))
    assert step.step_deadline == START + timedelta(minutes=3)


def test_step_deadline_is_capped_at_the_cutoff(config: Config) -> None:
    ctx, _, _ = make_ctx(config, at=CUTOFF - timedelta(minutes=2))
    step = ctx.for_step("a4_verifier")
    assert step.step_deadline == CUTOFF


def test_for_step_rejects_a_non_positive_budget(config: Config) -> None:
    ctx, _, _ = make_ctx(config)
    with pytest.raises(ValueError, match="positive"):
        ctx.for_step("a2_gatekeeper", timedelta(0))


def test_check_deadline_passes_while_time_is_left(config: Config) -> None:
    ctx, clock, _ = make_ctx(config)
    step = ctx.for_step("a2_gatekeeper", timedelta(minutes=3))
    clock.advance(timedelta(minutes=2, seconds=59))
    step.check_deadline()
    assert not step.deadline_reached()
    assert step.time_left() == timedelta(seconds=1)


def test_step_budget_end_raises_deadline_reached(config: Config) -> None:
    ctx, clock, _ = make_ctx(config)
    step = ctx.for_step("a2_gatekeeper", timedelta(minutes=3))
    clock.advance(timedelta(minutes=3))
    assert step.deadline_reached()
    assert step.time_left() == timedelta(0)
    with pytest.raises(DeadlineReached, match="time budget of a2_gatekeeper"):
        step.check_deadline()
    # The run as a whole still has time.
    ctx.check_deadline()


def test_cutoff_raises_deadline_reached(config: Config) -> None:
    ctx, clock, _ = make_ctx(config)
    clock.set(CUTOFF)
    assert ctx.deadline_reached()
    with pytest.raises(DeadlineReached, match="edition cutoff 2026-12-04T02:15:00"):
        ctx.check_deadline()
    clock.advance(timedelta(minutes=1))
    assert ctx.time_left() == -timedelta(minutes=1)


def test_run_wide_budget_message_without_a_block(config: Config) -> None:
    ctx, clock, _ = make_ctx(config)
    early = replace(ctx, step_deadline=START + timedelta(minutes=1))
    clock.advance(timedelta(minutes=1))
    with pytest.raises(DeadlineReached, match="time budget of the run"):
        early.check_deadline()


# ---- Logging through the context --------------------------------------------------------------


def test_context_logger_redacts_secret_values_from_the_environment(config: Config) -> None:
    ctx, _, stream = make_ctx(config, environ={"GROQ_API_KEY": FAKE_KEY})
    ctx.log.error("ai.fail", f"401 for key {FAKE_KEY}", url=f"https://x.invalid/?k={FAKE_KEY}")
    assert FAKE_KEY not in stream.getvalue()


def test_context_logger_redacts_provider_secrets_from_config(config: Config) -> None:
    # Every provider's secret names in providers.yaml are guarded, not only TRD §14's list.
    names = {name for p in config.providers.providers.values() for name in p.secrets}
    assert names
    environ = {name: f"value-of-{name.lower()}-123456" for name in names}
    ctx, _, stream = make_ctx(config, environ=environ)
    ctx.log.info("x", "all: " + " ".join(environ.values()))
    text = stream.getvalue()
    for value in environ.values():
        assert value not in text


def test_log_level_is_passed_through(config: Config) -> None:
    ctx, _, stream = make_ctx(config, log_level="warn")
    ctx.log.info("hidden")
    ctx.log.warn("shown")
    assert [json.loads(line)["event"] for line in stream.getvalue().splitlines()] == ["shown"]
