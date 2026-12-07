"""Router: chains, retries, pacing, deadline and writer independence (T-M2-03; TRD §6.4).

FakeProvider only, a fake clock (no real sleeping), no network.
"""

import io
import json
from collections.abc import Callable, Collection, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from pipeline.ai.base import (
    OutputTruncated,
    ProviderNotConfigured,
    ProviderRequestError,
    ProviderResult,
    ProviderUnavailable,
    ResponseTooLarge,
    Usage,
)
from pipeline.ai.base import RateLimited as RateLimitedError
from pipeline.ai.gate import InMemoryGate, QuotaGate, UnlimitedGate
from pipeline.ai.ledger import QuotaLedgerGate
from pipeline.ai.output import K, make_decoder
from pipeline.ai.pacing import Pacer
from pipeline.ai.prompt_loader import Prompt
from pipeline.ai.providers import ProviderSet
from pipeline.ai.providers.fake import (
    FakeProvider,
    Outcome,
    invalid_json,
    ok,
    rate_limited,
    timeout,
    unavailable,
)
from pipeline.ai.router import JobSpec, Router, RunOutcome
from pipeline.config import ProvidersConfig, load_config
from pipeline.errors import DeadlineReached, NoIndependentReviewer, ProviderError, QuotaExhausted
from pipeline.log import Logger
from pipeline.schemas import QuotaLedger
from pipeline.stores import LedgerStore

CONFIG = load_config().providers
JOBS = sorted(type(CONFIG.chains).model_fields)
REPLY = '{"y": true, "n": ["f1"]}'
SECRET_TEXT = "SECRET-PROMPT-TEXT"


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid")
    y: bool
    n: list[str] = []


class Full(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    has_new_facts: bool
    new_fact_ids: list[str]


PROMPT = Prompt(
    job="test",
    version=1,
    output_schema=Wire,
    schema_name="Wire",
    temperature=0.0,
    max_output_tokens=100,
    system_template="Be brief.",
    user_template="Facts: {{known}}",
)
SPEC = JobSpec(
    PROMPT,
    Wire,
    Full,
    make_decoder({"y": "has_new_facts", "n": K("new_fact_ids", fill=[])}),
)
VARS = {"known": SECRET_TEXT}


class Time:
    """A fake clock: `sleep` moves both the wall clock and the monotonic clock."""

    def __init__(self) -> None:
        self.start = datetime(2026, 12, 5, 2, 30, tzinfo=UTC)
        self.elapsed = 0.0
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return self.start + timedelta(seconds=self.elapsed)

    def monotonic(self) -> float:
        return self.elapsed

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.elapsed += seconds


class ModelFake(FakeProvider):
    """A FakeProvider that can also fail named models (by model name) with given errors."""

    def __init__(self, name: str) -> None:
        super().__init__(name, maker="x")
        self.fail: dict[str, list[Exception]] = {}
        self.models: list[str] = []
        self.clock: Time | None = None
        self.at: list[float] = []  # fake monotonic time of each call

    def complete[T: BaseModel](
        self,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        self.models.append(model)
        if self.clock is not None:
            self.at.append(self.clock.elapsed)
        queue = self.fail.get(model)
        if queue:
            raise queue.pop(0)
        if not self._queue:
            self.script(ok(REPLY))
        return super().complete(model, system, user, schema, temperature, max_output_tokens)


def fakes(config: ProvidersConfig = CONFIG) -> dict[str, ModelFake]:
    return {name: ModelFake(name) for name in config.providers}


class _TestRouter(Router):
    """A Router whose `run` uses `default_deadline` unless a call passes its own."""

    default_deadline: datetime | None = None

    def run(
        self,
        job: str,
        vars: Mapping[str, str],
        *,
        deadline: datetime | None = None,
        exclude_providers: Collection[str] | None = None,
        exclude_makers: Collection[str] | None = None,
    ) -> RunOutcome:
        return super().run(
            job,
            vars,
            deadline=deadline or self.default_deadline,
            exclude_providers=exclude_providers,
            exclude_makers=exclude_makers,
        )


def build(
    *,
    config: ProvidersConfig = CONFIG,
    providers: dict[str, ModelFake] | None = None,
    gate: QuotaGate | None = None,
    time: Time | None = None,
    deadline_s: float | None = None,
    log: Logger | None = None,
    unavailable_names: tuple[str, ...] = (),
) -> tuple[_TestRouter, dict[str, ModelFake], Time]:
    clock = time or Time()
    fake = providers if providers is not None else fakes(config)
    present = {n: p for n, p in fake.items() if n not in unavailable_names}
    router = _TestRouter(
        config,
        ProviderSet(present, {n: f"{n}: missing" for n in unavailable_names}),
        dict.fromkeys(JOBS, SPEC),
        gate=gate,
        clock=_WallClock(clock),
        monotonic=clock.monotonic,
        sleep=clock.sleep,
        log=log,
    )
    if deadline_s is not None:
        router.default_deadline = clock.now() + timedelta(seconds=deadline_s)
    for provider in fake.values():
        provider.clock = clock
    return router, fake, clock


class _WallClock:
    def __init__(self, time: Time) -> None:
        self._time = time

    def now(self) -> datetime:
        return self._time.now()


def provider_of(slot: str) -> str:
    return slot.split("/", 1)[0]


def with_models(config: ProvidersConfig, **changes: dict[str, Any]) -> ProvidersConfig:
    """A copy of the config with fields of some models replaced: slot -> field changes."""
    copy = config.model_copy(deep=True)
    for slot, update in changes.items():
        key = slot.replace("__", "/")
        model = copy.models[key]
        limits = update.pop("limits", None)
        if limits is not None:
            update["limits"] = model.limits.model_copy(update=limits)
        copy.models[key] = model.model_copy(update=update)
    return copy


# --- the happy path and the chain ---


def test_serves_first_slot_and_reports_who() -> None:
    router, _, _ = build()
    out = router.run("write_story", VARS)
    assert isinstance(out, RunOutcome)
    assert out.output == Full(has_new_facts=True, new_fact_ids=["f1"])
    assert (out.job, out.slot, out.provider) == ("write_story", "gemini/flash", "gemini")
    assert out.model == CONFIG.models["gemini/flash"].name
    assert out.maker == "google"
    assert out.calls == 1
    assert len(out.usages) == 1
    assert out.usage.input_tokens > 0


def _cases() -> list[tuple[str, int]]:
    return [(job, i) for job in JOBS for i in range(len(getattr(CONFIG.chains, job)))]


@pytest.mark.parametrize(("job", "index"), _cases())
def test_every_slot_is_reached_when_those_before_it_fail(job: str, index: int) -> None:
    chain: list[str] = getattr(CONFIG.chains, job)
    router, fake, _ = build()
    for slot in chain[:index]:  # disable every earlier slot, the primary first
        name = CONFIG.models[slot].name
        assert name is not None
        fake[provider_of(slot)].fail[name] = [ProviderRequestError("down")]
    out = router.run(job, VARS)
    assert out.slot == chain[index]


@pytest.mark.parametrize("job", JOBS)
def test_every_slot_failing_is_a_provider_error(job: str) -> None:
    router, fake, _ = build()
    for slot in getattr(CONFIG.chains, job):
        name = CONFIG.models[slot].name
        assert name is not None
        fake[provider_of(slot)].fail[name] = [ProviderRequestError("down")]
    with pytest.raises(ProviderError) as info:
        router.run(job, VARS)
    for slot in getattr(CONFIG.chains, job):
        assert slot in str(info.value)
    assert not isinstance(info.value, QuotaExhausted)


@pytest.mark.parametrize("job", JOBS)
def test_missing_provider_key_skips_its_slots(job: str) -> None:
    chain: list[str] = getattr(CONFIG.chains, job)
    router, _, _ = build(unavailable_names=(provider_of(chain[0]),))
    if {provider_of(slot) for slot in chain} == {provider_of(chain[0])}:
        with pytest.raises(QuotaExhausted, match="provider unavailable"):
            router.run(job, VARS)
        return
    assert provider_of(router.run(job, VARS).slot) != provider_of(chain[0])


def test_unnamed_model_is_never_called() -> None:
    config = with_models(CONFIG, gemini__flash={"name": None})
    router, fake, _ = build(config=config)
    assert router.run("write_story", VARS).slot == "gemini/flash-lite"
    assert CONFIG.models["gemini/flash"].name not in fake["gemini"].models


def test_unknown_job_is_a_provider_error() -> None:
    router, _, _ = build()
    with pytest.raises(ProviderError, match="no AI job"):
        router.run("nope", VARS)


# --- exclusions: provider and maker (FR-AI-02) ---


def test_excluded_provider_is_skipped() -> None:
    router, fake, _ = build()
    out = router.run("review_story", VARS, exclude_providers={"groq"})
    # Both Groq slots are skipped; the next slot in the review chain serves (Workers AI is not a
    # reviewer, smoke run 2).
    assert out.slot == "gemini/flash-lite-2"
    assert not fake["groq"].models


def test_excluded_maker_is_skipped_on_another_host() -> None:
    router, _, _ = build()
    # gpt-oss-120b (openai) is skipped by maker; qwen (alibaba) is next.
    assert router.run("review_story", VARS, exclude_makers={"openai"}).slot == "groq/qwen"
    # Same host, other maker: excluding only alibaba keeps gpt-oss.
    assert router.run("review_story", VARS, exclude_makers={"alibaba"}).slot == "groq/gpt-oss-120b"


def test_maker_is_excluded_even_on_a_provider_that_is_not() -> None:
    config = with_models(CONFIG, **{"gemini/flash-lite-2": {"maker": "openai"}})
    router, _, _ = build(config=config)
    out = router.run("review_story", VARS, exclude_providers={"groq"}, exclude_makers={"openai"})
    # gemini/flash-lite-2 is now an openai model on a non-Groq host: skipped by maker alone.
    assert out.slot == "openrouter/main"


@pytest.mark.parametrize("writer", list(CONFIG.chains.write_story))
def test_review_never_runs_on_the_writers_provider_or_maker(writer: str) -> None:
    router, _, _ = build()
    maker = CONFIG.models[writer].maker
    assert maker is not None
    try:
        out = router.run(
            "review_story",
            VARS,
            exclude_providers={provider_of(writer)},
            exclude_makers={maker},
        )
    except QuotaExhausted:
        return
    assert out.provider != provider_of(writer)
    assert out.maker != maker


def test_only_same_maker_slots_left_is_exhaustion_not_a_violation() -> None:
    router, fake, _ = build()
    everyone = {"openai", "alibaba", "meta", "nvidia", "google"}
    with pytest.raises(NoIndependentReviewer) as info:
        router.run("review_story", VARS, exclude_makers=everyone)
    assert isinstance(info.value, QuotaExhausted)
    assert "maker excluded" in str(info.value)
    assert not any(f.models for f in fake.values())


def test_no_independent_reviewer_needs_every_skip_to_be_an_exclusion() -> None:
    # Providers without a key are skipped for availability: a plain QuotaExhausted.
    router, _, _ = build(unavailable_names=("workers_ai", "openrouter", "gemini"))
    with pytest.raises(QuotaExhausted) as info:
        router.run("review_story", VARS, exclude_makers={"openai", "alibaba"})
    assert not isinstance(info.value, NoIndependentReviewer)
    # A quota denial is not an exclusion either.
    gate = InMemoryGate(denied={"openrouter/main"})
    router, _, _ = build(gate=gate)
    with pytest.raises(QuotaExhausted) as info:
        router.run("review_story", VARS, exclude_providers={"groq", "workers_ai", "gemini"})
    assert not isinstance(info.value, NoIndependentReviewer)
    # A failed call makes it a provider error.
    router, fake, _ = build()
    fake["openrouter"].fail[CONFIG.models["openrouter/main"].name or ""] = [
        ProviderRequestError("x")
    ]
    with pytest.raises(ProviderError) as failure:
        router.run("review_story", VARS, exclude_providers={"groq", "workers_ai", "gemini"})
    assert not isinstance(failure.value, QuotaExhausted)


def test_exclusions_ignore_case_and_spaces() -> None:
    router, fake, _ = build()
    out = router.run("review_story", VARS, exclude_providers={"  GROQ "})
    assert out.slot == "gemini/flash-lite-2"
    assert not fake["groq"].models
    out = router.run("review_story", VARS, exclude_makers={" OpenAI", "Alibaba  "})
    assert out.maker not in {"openai", "alibaba"}
    with pytest.raises(NoIndependentReviewer):
        router.run("judge_source", VARS, exclude_providers={"GeMiNi\t"})


def test_whole_chain_excluded_is_quota_exhausted() -> None:
    router, _, _ = build()
    with pytest.raises(QuotaExhausted):
        router.run("judge_source", VARS, exclude_providers={"gemini"})


# --- retries (TRD §6.4) ---


def test_429_short_retry_after_is_honoured_once() -> None:
    router, fake, time = build()
    gate = InMemoryGate()
    router._gate = gate
    fake["gemini"].script(rate_limited(5.0), ok(REPLY))
    out = router.run("write_story", VARS)
    assert out.slot == "gemini/flash"
    assert time.sleeps == [5.0]
    assert gate.kinds("gemini/flash") == {"call": 1, "retry": 1}


def test_429_twice_moves_on_after_one_wait() -> None:
    router, fake, time = build()
    fake["gemini"].script(rate_limited(5.0), rate_limited(5.0))
    assert router.run("write_story", VARS).slot == "gemini/flash-lite"
    assert time.sleeps == [5.0]


@pytest.mark.parametrize("retry_after", [20.5, 300.0, None])
def test_429_long_or_missing_retry_after_moves_on_without_waiting(
    retry_after: float | None,
) -> None:
    router, fake, time = build()
    fake["gemini"].script(rate_limited(retry_after))
    assert router.run("write_story", VARS).slot == "gemini/flash-lite"
    assert time.sleeps == []


def test_429_at_exactly_twenty_seconds_is_honoured() -> None:
    router, fake, time = build()
    fake["gemini"].script(rate_limited(20.0), ok(REPLY))
    assert router.run("write_story", VARS).slot == "gemini/flash"
    assert time.sleeps == [20.0]


@pytest.mark.parametrize("failure", [unavailable, timeout])
def test_5xx_and_timeout_retry_after_1s_then_4s_then_next_slot(
    failure: Callable[[], Outcome],
) -> None:
    config = CONFIG.model_copy(
        update={"circuit_breaker": CONFIG.circuit_breaker.model_copy(update={"failures": 4})}
    )
    router, fake, time = build(config=config)
    gate = InMemoryGate()
    router._gate = gate
    fake["gemini"].script(failure(), failure(), failure())
    out = router.run("write_story", VARS)
    assert out.slot == "gemini/flash-lite"
    assert time.sleeps == [1.0, 4.0]
    assert gate.requests("gemini/flash") == 3
    assert gate.kinds("gemini/flash") == {"call": 1, "retry": 2}


def test_5xx_that_recovers_on_the_last_retry_is_served() -> None:
    config = CONFIG.model_copy(
        update={"circuit_breaker": CONFIG.circuit_breaker.model_copy(update={"failures": 3})}
    )
    router, fake, time = build(config=config)
    fake["gemini"].script(unavailable(), unavailable(), ok(REPLY))
    out = router.run("write_story", VARS)
    assert (out.slot, out.calls) == ("gemini/flash", 3)
    assert time.sleeps == [1.0, 4.0]


def test_breaker_shares_cooldown_across_jobs_and_uses_one_trial() -> None:
    clock = Time()
    logs = io.StringIO()
    router, fake, _ = build(time=clock, log=Logger(clock, stream=logs))
    first = CONFIG.chains.extract_facts[0]
    second = CONFIG.chains.extract_facts[1]
    fake["gemini"].script(unavailable(), timeout())
    assert router.run("extract_facts", VARS).slot == second
    assert clock.sleeps == [1.0]
    assert router.run("extract_facts", VARS).slot == second
    assert first in CONFIG.chains.review_story
    assert router.run("review_story", VARS, exclude_providers={"groq"}).slot != first
    clock.sleep(300)
    fake["gemini"].script(timeout())
    assert router.run("extract_facts", VARS).slot == second
    assert clock.sleeps == [1.0, 300]
    assert router.run("extract_facts", VARS).slot == second
    clock.sleep(300)
    assert router.run("extract_facts", VARS).slot == first
    assert router.run("extract_facts", VARS).slot == first
    assert any(
        line["event"] == "ai.skip" and line["data"]["reason"] == "cooling_down"
        for line in map(json.loads, logs.getvalue().splitlines())
    )


def test_breaker_waits_for_first_slot_to_reopen_within_wait_limit() -> None:
    config = CONFIG.model_copy(
        update={
            "chains": CONFIG.chains.model_copy(
                update={"extract_facts": CONFIG.chains.extract_facts[:2]}
            )
        }
    )
    router, fake, clock = build(config=config)
    first, second = config.chains.extract_facts
    fake["gemini"].script(unavailable(), timeout(), timeout(), unavailable())
    with pytest.raises(ProviderError):
        router.run("extract_facts", VARS)
    with pytest.raises(DeadlineReached):
        router.run("extract_facts", VARS, deadline=clock.now() + timedelta(seconds=10))
    clock.sleep(280)
    assert router.run("extract_facts", VARS).slot == first
    assert clock.sleeps[-1] == 19.0
    assert router.run("extract_facts", VARS).slot != second


def test_request_error_not_configured_and_too_large_move_on_without_retry() -> None:
    for error in (
        ProviderRequestError("bad key"),
        ProviderNotConfigured("no client"),
        ResponseTooLarge("big"),
    ):
        router, fake, time = build()
        fake["gemini"].fail["gemini-3.8-flash"] = [error]
        assert router.run("write_story", VARS).slot == "gemini/flash-lite"
        assert time.sleeps == []
        assert fake["gemini"].models.count("gemini-3.8-flash") == 1


def test_invalid_output_after_repair_moves_on_and_records_both_calls() -> None:
    router, fake, time = build()
    gate = InMemoryGate()
    router._gate = gate
    fake["gemini"].script(invalid_json(), invalid_json())
    out = router.run("write_story", VARS)
    assert out.slot == "gemini/flash-lite"
    assert time.sleeps == []
    assert gate.kinds("gemini/flash") == {"call": 1, "repair": 1}
    assert gate.kinds("gemini/flash-lite") == {"call": 1}


def test_repair_that_works_is_served_and_recorded() -> None:
    router, fake, _ = build()
    gate = InMemoryGate()
    router._gate = gate
    fake["gemini"].script(invalid_json(), ok(REPLY))
    out = router.run("write_story", VARS)
    assert (out.slot, out.calls, len(out.usages)) == ("gemini/flash", 2, 2)
    assert gate.kinds("gemini/flash") == {"call": 1, "repair": 1}


def test_rate_limit_headers_reach_the_gate() -> None:
    router, fake, _ = build()
    gate = InMemoryGate()
    router._gate = gate
    err = RateLimitedError("slow down", 99.0, {"retry-after": "99", "x-ratelimit-remaining": "0"})
    fake["gemini"].fail["gemini-3.8-flash"] = [err]
    router.run("write_story", VARS)
    first = gate.recorded[0]
    assert first.slot == "gemini/flash"
    assert first.usage.rate_limit_headers["x-ratelimit-remaining"] == "0"
    assert first.usage.input_tokens == 0


def test_a_repair_call_that_is_rate_limited_still_records_the_first_call() -> None:
    router, fake, _ = build()
    gate = InMemoryGate()
    router._gate = gate
    fake["gemini"].script(invalid_json(), rate_limited(60.0))
    assert router.run("write_story", VARS).slot == "gemini/flash-lite"
    assert gate.kinds("gemini/flash") == {"call": 1, "repair": 1}


# --- the quota gate ---


def test_gate_denial_skips_the_slot() -> None:
    gate = InMemoryGate(denied={"gemini/flash"})
    router, fake, _ = build(gate=gate)
    assert router.run("write_story", VARS).slot == "gemini/flash-lite"
    assert "gemini-3.8-flash" not in fake["gemini"].models
    slot, est_in, est_out = gate.asked[0]
    assert (slot, est_out) == ("gemini/flash", 100)
    assert est_in > 0


def test_gate_request_cap_moves_work_to_the_next_slot() -> None:
    gate = InMemoryGate(max_requests={"gemini/flash": 2})
    router, _, _ = build(gate=gate)
    slots = [router.run("write_story", VARS).slot for _ in range(3)]
    assert slots == ["gemini/flash", "gemini/flash", "gemini/flash-lite"]


@pytest.mark.parametrize("first_call", [unavailable(), invalid_json()])
def test_live_ledger_blocks_retries_and_repairs_at_the_edition_cap(
    tmp_path: Path, first_call: Outcome
) -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpd": 2}})
    store = LedgerStore(tmp_path)
    store.write(QuotaLedger(schema_version=2, models={}))
    time = Time()
    gate = QuotaLedgerGate(config, store, "2026-12-04-daily", clock=_WallClock(time))
    router, fake, _ = build(config=config, gate=gate, time=time)
    fake["gemini"].script(first_call)

    assert router.run("write_story", VARS).slot == "gemini/flash-lite"
    assert fake["gemini"].models == [
        config.models[slot].name for slot in ("gemini/flash", "gemini/flash-lite")
    ]


def test_ledger_fallback_preserves_provider_and_maker_exclusions(tmp_path: Path) -> None:
    config = with_models(
        CONFIG,
        openrouter__main={"maker": "openai"},
        **{"gemini__flash-lite-2": {"limits": {"rpd": 0}}},
    )
    config.chains.review_story[:] = [
        "openrouter/main",
        "groq/qwen",
        "gemini/flash-lite-2",
        "gemini/flash-lite",
    ]
    time = Time()
    gate = QuotaLedgerGate(
        config, LedgerStore(tmp_path), "2026-12-04-daily", clock=_WallClock(time)
    )
    router, fake, _ = build(config=config, gate=gate, time=time)

    result = router.run("review_story", VARS, exclude_providers={"groq"}, exclude_makers={"openai"})
    assert result.slot == "gemini/flash-lite"
    assert not fake["openrouter"].models
    assert not fake["groq"].models


def test_all_denied_is_quota_exhausted_with_a_summary() -> None:
    chain = list(CONFIG.chains.judge_source)
    router, fake, _ = build(gate=InMemoryGate(denied=set(chain)))
    with pytest.raises(QuotaExhausted) as info:
        router.run("judge_source", VARS)
    assert all(f"{slot}: quota" in str(info.value) for slot in chain)
    assert not fake["gemini"].models


def test_quota_skips_plus_a_failure_is_a_provider_error() -> None:
    chain = list(CONFIG.chains.judge_source)
    gate = InMemoryGate(denied=set(chain[1:]))
    router, fake, _ = build(gate=gate)
    fake["gemini"].fail[CONFIG.models[chain[0]].name or ""] = [ProviderRequestError("x")]
    with pytest.raises(ProviderError) as info:
        router.run("judge_source", VARS)
    assert not isinstance(info.value, QuotaExhausted)
    assert f"{chain[0]}: request error" in str(info.value)


def test_unlimited_gate_allows_everything() -> None:
    gate = UnlimitedGate()
    assert gate.allows("any/slot", 10**9, 10**9)
    gate.record("any/slot", Usage(1, 1), kind="call")


# --- pacing: a sliding 60-second window per slot ---

FAR = 3600  # a deadline far away, so only pacing decides the waits


def test_rpm_five_never_sends_a_sixth_call_within_60_seconds() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": 5, "tpm": None}})
    router, fake, time = build(config=config, deadline_s=FAR)
    for _ in range(12):
        assert router.run("write_story", VARS).slot == "gemini/flash"
    at = fake["gemini"].at
    assert at[:5] == [0.0] * 5
    assert at[5] == 60.0  # the 6th waits until the 1st is 60 s old
    assert time.sleeps[0] == 60.0
    assert all(at[i + 5] - at[i] >= 60.0 for i in range(len(at) - 5))
    # In every 60 s window there are exactly at most 5 calls.
    for start in at:
        assert sum(1 for t in at if start <= t < start + 60.0) <= 5


def test_rpm_waits_for_the_oldest_call_only() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": 2, "tpm": None}})
    router, _, time = build(config=config, deadline_s=FAR)
    router.run("write_story", VARS)  # t = 0
    time.elapsed = 20.0
    router.run("write_story", VARS)  # t = 20
    router.run("write_story", VARS)  # must wait until the t = 0 call is 60 s old
    assert time.sleeps == [40.0]
    router.run("write_story", VARS)  # t = 60: the t = 20 call leaves at 80
    assert time.sleeps == [40.0, 20.0]


def test_pacing_is_per_slot() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": 1, "tpm": None}})
    router, _, time = build(config=config)
    router.run("write_story", VARS)
    router.run("extract_facts", VARS)  # a different slot: no wait
    assert time.sleeps == []


def _big_call_tokens() -> tuple[int, int]:
    """(estimate, actual) tokens of one call with the `big` vars below."""
    rendered = PROMPT.render(BIG)
    text = len(rendered.system) + len(rendered.user)
    return text // 4 + 1 + PROMPT.max_output_tokens, text // 4 + len(REPLY) // 4


BIG = {"known": "x" * 4000}


def test_tpm_waits_until_enough_tokens_leave_the_window() -> None:
    estimate, actual = _big_call_tokens()
    # Room for two calls' real usage, and the third's estimate only if the first has left.
    tpm = 2 * actual + estimate - 1
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": None, "tpm": tpm}})
    router, _, time = build(config=config, deadline_s=FAR)
    router.run("write_story", BIG)  # t = 0
    time.elapsed = 25.0
    router.run("write_story", BIG)  # t = 25: actual + estimate still fits
    assert time.sleeps == []
    router.run("write_story", BIG)  # needs the t = 0 call out of the window
    assert time.sleeps == [35.0]


def test_tpm_charges_actual_tokens_not_the_estimate() -> None:
    estimate, actual = _big_call_tokens()
    assert actual < estimate
    # Fits two calls only when real usage (not the estimate) is charged for the first.
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": None, "tpm": actual + estimate}})
    router, _, time = build(config=config, deadline_s=FAR)
    router.run("write_story", BIG)
    router.run("write_story", BIG)
    assert time.sleeps == []


def test_no_pacing_without_limits() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": None, "tpm": None}})
    router, _, time = build(config=config)
    for _ in range(50):
        router.run("write_story", VARS)
    assert time.sleeps == []


def test_retry_calls_are_paced_too() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": 1, "tpm": None}})
    router, fake, time = build(config=config, deadline_s=FAR)
    fake["gemini"].script(unavailable(), ok(REPLY))
    router.run("write_story", VARS)
    # backoff 1 s, then the second request waits until the first is 60 s old: 59 s more.
    assert time.sleeps == [1.0, 59.0]


def test_pacer_unit_arithmetic() -> None:
    now = [0.0]
    pacer = Pacer(2, 100, lambda: now[0])
    assert pacer.wait_for(60) == 0.0
    first = pacer.take(60)
    pacer.settle(first, 90)  # an overshoot is charged as it was
    assert pacer.wait_for(10) == 0.0
    assert pacer.wait_for(11) == 60.0
    now[0] = 10.0
    pacer.take(5)
    assert pacer.wait_for(1) == 50.0  # two requests in the window: the first leaves at 60
    now[0] = 60.0
    assert pacer.wait_for(96) == 10.0  # only the t = 10 call (5 tokens) remains until 70
    assert pacer.wait_for(95) == 0.0
    pacer.settle(first, 0)  # 0 = not reported: nothing changes


def test_pacer_estimate_above_tpm_is_served_when_the_window_is_empty() -> None:
    now = [0.0]
    pacer = Pacer(None, 100, lambda: now[0])
    assert pacer.wait_for(500) == 0.0
    pacer.take(500)
    assert pacer.wait_for(500) == 60.0
    assert Pacer(None, None, lambda: 0.0).wait_for(10**9) == 0.0
    assert Pacer(0, 0, lambda: 0.0).wait_for(10**9) == 0.0


# --- the deadline and the default wait caps ---


def test_a_wait_that_would_cross_the_deadline_moves_to_the_next_slot() -> None:
    router, fake, time = build(deadline_s=10)
    fake["gemini"].script(rate_limited(15.0))
    assert router.run("write_story", VARS).slot == "gemini/flash-lite"
    assert time.sleeps == []


def test_a_wait_that_ends_before_the_deadline_is_kept() -> None:
    router, fake, time = build(deadline_s=10)
    fake["gemini"].script(rate_limited(9.0), ok(REPLY))
    assert router.run("write_story", VARS).slot == "gemini/flash"
    assert time.sleeps == [9.0]


def test_backoff_never_sleeps_past_the_deadline() -> None:
    config = CONFIG.model_copy(
        update={"circuit_breaker": CONFIG.circuit_breaker.model_copy(update={"failures": 3})}
    )
    router, fake, time = build(config=config, deadline_s=3)
    fake["gemini"].script(unavailable(), unavailable())
    out = router.run("write_story", VARS)
    assert time.sleeps == [1.0]  # the 4 s backoff would cross the deadline
    assert out.slot == "gemini/flash-lite"


def test_deadline_with_nothing_left_raises_deadline_reached() -> None:
    router, fake, time = build(deadline_s=10)
    for slot in CONFIG.chains.judge_source:
        fake[provider_of(slot)].script(rate_limited(15.0))
    with pytest.raises(DeadlineReached):
        router.run("judge_source", VARS)
    assert time.sleeps == []


def test_pacing_wait_past_the_deadline_skips_the_slot() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": 1, "tpm": None}})
    router, _, time = build(config=config, deadline_s=30)
    assert router.run("write_story", VARS).slot == "gemini/flash"
    assert router.run("write_story", VARS).slot == "gemini/flash-lite"  # needs a 60 s wait
    assert time.sleeps == []


@pytest.mark.parametrize("elapsed", [5.0, 9.0])
def test_a_past_deadline_raises_before_any_call(elapsed: float) -> None:
    router, fake, time = build()
    time.elapsed = elapsed
    with pytest.raises(DeadlineReached):
        router.run("write_story", VARS, deadline=time.start + timedelta(seconds=5))
    assert not fake["gemini"].models


def test_the_deadline_is_per_call_and_leaks_nowhere() -> None:
    router = Router(
        CONFIG, ProviderSet(fakes()), dict.fromkeys(JOBS, SPEC), clock=_WallClock(Time())
    )
    past = datetime(2020, 1, 1, tzinfo=UTC)
    with pytest.raises(DeadlineReached):
        router.run("write_story", VARS, deadline=past)
    assert router.run("write_story", VARS).slot == "gemini/flash"  # no stale deadline


def test_without_a_deadline_one_wait_is_capped_at_30_seconds() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": 1, "tpm": None}})
    router, fake, time = build(config=config)
    assert router.run("write_story", VARS).slot == "gemini/flash"
    # The second call would wait 60 s for the request window: over the cap, so the next slot.
    assert router.run("write_story", VARS).slot == "gemini/flash-lite"
    assert time.sleeps == []
    router, fake, time = build()
    fake["gemini"].script(rate_limited(20.0), ok(REPLY))
    assert router.run("write_story", VARS).slot == "gemini/flash"  # 20 s is under the cap
    assert time.sleeps == [20.0]


def test_without_a_deadline_one_run_waits_60_seconds_in_total() -> None:
    router, fake, time = build()
    fake["gemini"].script(*[rate_limited(20.0)] * 6)
    fake["groq"].script(rate_limited(20.0))
    fake["openrouter"].script(rate_limited(20.0))
    with pytest.raises(ProviderError) as info:
        router.run("write_story", VARS)
    assert not isinstance(info.value, DeadlineReached)
    assert time.sleeps == [20.0, 20.0, 20.0]  # the fourth 20 s would make 80 s
    assert "wait limit" in str(info.value)
    # A new run starts with a fresh allowance.
    fake["gemini"].script(rate_limited(20.0), ok(REPLY))
    assert router.run("write_story", VARS).slot == "gemini/flash"


# --- exhaustion and logs ---


def test_exhaustion_summary_lists_slot_and_reason_only() -> None:
    router, fake, _ = build()
    for slot in CONFIG.chains.judge_source:
        name = CONFIG.models[slot].name
        assert name is not None
        fake[provider_of(slot)].fail[name] = [ProviderRequestError("secret-key-abc")]
    with pytest.raises(ProviderError) as info:
        router.run("judge_source", VARS)
    text = str(info.value)
    assert "gemini/gemma: request error" in text
    assert "secret-key-abc" not in text
    assert SECRET_TEXT not in text


def test_log_lines_have_the_fields_and_no_prompt_or_reply_text() -> None:
    stream = io.StringIO()
    time = Time()
    log = Logger(_WallClock(time), edition="2026-12-05-daily", stream=stream)
    router, fake, _ = build(time=time, log=log, gate=InMemoryGate(denied={"gemini/flash"}))
    fake["gemini"].script(unavailable(), ok(REPLY))
    router.run("write_story", VARS)
    text = stream.getvalue()
    lines = [json.loads(line) for line in text.splitlines()]
    events = [(line["event"], line["data"]) for line in lines]
    assert events[0][0] == "ai.skip"
    assert events[0][1]["slot"] == "gemini/flash"
    attempts = [d for e, d in events if e == "ai.attempt"]
    assert [a["outcome"] for a in attempts] == ["unavailable", "ok"]
    for a in attempts:
        assert {"job", "slot", "attempt", "latency_ms", "input_tokens", "output_tokens"} <= set(a)
        assert a["repaired"] is False
        assert a["job"] == "write_story"
        assert a["slot"] == "gemini/flash-lite"
    assert SECRET_TEXT not in text
    assert "Be brief." not in text
    assert "f1" not in text


def test_exhaustion_is_logged() -> None:
    stream = io.StringIO()
    time = Time()
    log = Logger(_WallClock(time), stream=stream)
    router, _, _ = build(time=time, log=log, gate=InMemoryGate(denied=set(CONFIG.models)))
    with pytest.raises(QuotaExhausted):
        router.run("judge_source", VARS)
    assert any(json.loads(x)["event"] == "ai.exhausted" for x in stream.getvalue().splitlines())


def test_attempt_line_shows_a_repair() -> None:
    stream = io.StringIO()
    time = Time()
    router, fake, _ = build(time=time, log=Logger(_WallClock(time), stream=stream))
    fake["gemini"].script(invalid_json(), ok(REPLY))
    router.run("write_story", VARS)
    (line,) = [json.loads(x) for x in stream.getvalue().splitlines()]
    assert line["data"]["repaired"] is True
    assert line["data"]["provider_calls"] == 2


def test_output_truncated_moves_on_at_once_with_no_repair_and_no_retry() -> None:
    router, fake, time = build()
    gate = InMemoryGate()
    router._gate = gate
    fake["gemini"].fail["gemini-3.8-flash"] = [OutputTruncated("cut off")]
    assert router.run("write_story", VARS).slot == "gemini/flash-lite"
    assert time.sleeps == []  # no backoff: a repeat would be cut the same way
    assert fake["gemini"].models.count("gemini-3.8-flash") == 1
    assert gate.kinds("gemini/flash") == {"call": 1}  # the spent call is still counted


def test_output_truncated_attempt_is_logged_as_truncated_with_its_error() -> None:
    stream = io.StringIO()
    time = Time()
    router, fake, _ = build(time=time, log=Logger(_WallClock(time), stream=stream))
    fake["gemini"].fail["gemini-3.8-flash"] = [OutputTruncated("cut off", status=200)]
    router.run("write_story", VARS)
    first = next(json.loads(x)["data"] for x in stream.getvalue().splitlines())
    assert (first["outcome"], first["error"], first["status"]) == (
        "truncated",
        "OutputTruncated",
        200,
    )


def test_attempt_lines_name_the_error_and_its_http_status() -> None:
    stream = io.StringIO()
    time = Time()
    router, fake, _ = build(time=time, log=Logger(_WallClock(time), stream=stream))
    fake["gemini"].fail["gemini-3.8-flash"] = [ProviderUnavailable("down", status=503)]
    router.run("write_story", VARS)
    attempts = [json.loads(x)["data"] for x in stream.getvalue().splitlines()]
    assert [(a["outcome"], a["error"], a["status"]) for a in attempts] == [
        ("unavailable", "ProviderUnavailable", 503),
        ("ok", None, None),
    ]


def test_a_timeout_or_connection_failure_logs_a_null_status() -> None:
    stream = io.StringIO()
    time = Time()
    router, fake, _ = build(time=time, log=Logger(_WallClock(time), stream=stream))
    fake["gemini"].script(timeout(), ok(REPLY))
    router.run("write_story", VARS)
    first = next(json.loads(x)["data"] for x in stream.getvalue().splitlines())
    assert (first["outcome"], first["error"], first["status"]) == (
        "timeout",
        "ProviderTimeout",
        None,
    )
