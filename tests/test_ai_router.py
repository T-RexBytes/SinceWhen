"""Router: chains, retries, pacing, deadline and writer independence (T-M2-03; TRD §6.4).

FakeProvider only, a fake clock (no real sleeping), no network.
"""

import io
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import BaseModel, ConfigDict

from pipeline.ai.base import (
    ProviderNotConfigured,
    ProviderRequestError,
    ProviderResult,
    ResponseTooLarge,
    Usage,
)
from pipeline.ai.base import RateLimited as RateLimitedError
from pipeline.ai.gate import InMemoryGate, UnlimitedGate
from pipeline.ai.output import K, make_decoder
from pipeline.ai.prompt_loader import Prompt
from pipeline.ai.providers import ProviderSet
from pipeline.ai.providers.fake import (
    FakeProvider,
    invalid_json,
    ok,
    rate_limited,
    timeout,
    unavailable,
)
from pipeline.ai.router import JobSpec, Router, RunOutcome
from pipeline.config import ProvidersConfig, load_config
from pipeline.errors import DeadlineReached, ProviderError, QuotaExhausted
from pipeline.log import Logger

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
        queue = self.fail.get(model)
        if queue:
            raise queue.pop(0)
        if not self._queue:
            self.script(ok(REPLY))
        return super().complete(model, system, user, schema, temperature, max_output_tokens)


def fakes(config: ProvidersConfig = CONFIG) -> dict[str, ModelFake]:
    return {name: ModelFake(name) for name in config.providers}


def build(
    *,
    config: ProvidersConfig = CONFIG,
    providers: dict[str, ModelFake] | None = None,
    gate: InMemoryGate | UnlimitedGate | None = None,
    time: Time | None = None,
    deadline_s: float | None = None,
    log: Logger | None = None,
    unavailable_names: tuple[str, ...] = (),
) -> tuple[Router, dict[str, ModelFake], Time]:
    clock = time or Time()
    fake = providers if providers is not None else fakes(config)
    present = {n: p for n, p in fake.items() if n not in unavailable_names}
    router = Router(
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
        router.set_step_deadline(clock.now() + timedelta(seconds=deadline_s))
    return router, fake, clock


class _WallClock:
    def __init__(self, time: Time) -> None:
        self._time = time

    def now(self) -> datetime:
        return self._time.now()


def provider_of(slot: str) -> str:
    return slot.split("/", 1)[0]


def with_models(config: ProvidersConfig, **changes: dict[str, object]) -> ProvidersConfig:
    """A copy of the config with fields of some models replaced: slot -> field changes."""
    copy = config.model_copy(deep=True)
    for slot, update in changes.items():
        key = slot.replace("__", "/")
        model = copy.models[key]
        limits = update.pop("limits", None)
        if limits is not None:
            update["limits"] = model.limits.model_copy(update=limits)  # type: ignore[arg-type]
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
    assert out.slot == "workers_ai/main"
    assert not fake["groq"].models


def test_excluded_maker_is_skipped_on_another_host() -> None:
    router, _, _ = build()
    # gpt-oss-120b (openai) is skipped by maker; qwen (alibaba) is next.
    assert router.run("review_story", VARS, exclude_makers={"openai"}).slot == "groq/qwen"
    # Same host, other maker: excluding only alibaba keeps gpt-oss.
    assert router.run("review_story", VARS, exclude_makers={"alibaba"}).slot == "groq/gpt-oss-120b"


def test_maker_is_excluded_even_on_a_provider_that_is_not() -> None:
    config = with_models(CONFIG, workers_ai__main={"maker": "openai"})
    router, _, _ = build(config=config)
    out = router.run("review_story", VARS, exclude_providers={"groq"}, exclude_makers={"openai"})
    assert out.slot == "openrouter/main"  # workers_ai/main is now an openai model: skipped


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
    fake = fakes()
    router, _, _ = build(providers=fake, unavailable_names=("workers_ai", "openrouter", "gemini"))
    with pytest.raises(QuotaExhausted) as info:
        router.run("review_story", VARS, exclude_makers={"openai", "alibaba"})
    assert "maker excluded" in str(info.value)
    assert not fake["groq"].models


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
    failure: Callable[[], object],
) -> None:
    router, fake, time = build()
    gate = InMemoryGate()
    router._gate = gate
    fake["gemini"].script(failure(), failure(), failure())  # type: ignore[arg-type]
    out = router.run("write_story", VARS)
    assert out.slot == "gemini/flash-lite"
    assert time.sleeps == [1.0, 4.0]
    assert gate.requests("gemini/flash") == 3
    assert gate.kinds("gemini/flash") == {"call": 1, "retry": 2}


def test_5xx_that_recovers_on_the_last_retry_is_served() -> None:
    router, fake, time = build()
    fake["gemini"].script(unavailable(), unavailable(), ok(REPLY))
    out = router.run("write_story", VARS)
    assert (out.slot, out.calls) == ("gemini/flash", 3)
    assert time.sleeps == [1.0, 4.0]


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


# --- pacing ---


def test_rpm_pacing_waits_for_the_next_free_request() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": 2, "tpm": None}})
    router, _, time = build(config=config)
    for _ in range(3):
        assert router.run("write_story", VARS).slot == "gemini/flash"
    assert time.sleeps == [pytest.approx(30.0)]  # two in the burst, the third after 60/2 s
    assert router.run("write_story", VARS).slot == "gemini/flash"
    assert time.sleeps[1] == pytest.approx(30.0)


def test_pacing_is_per_slot() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": 1, "tpm": None}})
    router, _, time = build(config=config)
    router.run("write_story", VARS)
    router.run("extract_facts", VARS)  # a different slot: no wait
    assert time.sleeps == []


def test_tpm_pacing_waits_for_tokens() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": None, "tpm": 2000}})
    router, _, time = build(config=config)
    big = {"known": "x" * 4000}  # about 1,000 input tokens plus 100 reserved for output
    for _ in range(3):
        router.run("write_story", big)
    assert len(time.sleeps) >= 1
    # three calls of about 1,000 tokens against 2,000 a minute: at least ~30 s of waiting
    assert sum(time.sleeps) >= 25


def test_no_pacing_without_limits() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": None, "tpm": None}})
    router, _, time = build(config=config)
    for _ in range(50):
        router.run("write_story", VARS)
    assert time.sleeps == []


def test_retry_calls_are_paced_too() -> None:
    config = with_models(CONFIG, gemini__flash={"limits": {"rpm": 1, "tpm": None}})
    router, fake, time = build(config=config)
    fake["gemini"].script(unavailable(), ok(REPLY))
    router.run("write_story", VARS)
    # backoff 1 s, then the second request must wait for the 1-per-minute bucket: 59 s more.
    assert time.sleeps == [1.0, pytest.approx(59.0)]


# --- the step deadline ---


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
    router, fake, time = build(deadline_s=3)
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


def test_deadline_already_reached_raises_before_any_call() -> None:
    router, fake, time = build(deadline_s=5)
    time.elapsed = 5.0
    with pytest.raises(DeadlineReached):
        router.run("write_story", VARS)
    assert not fake["gemini"].models


def test_no_deadline_means_waits_are_not_cut() -> None:
    router, fake, time = build()
    router.set_step_deadline(None)
    fake["gemini"].script(rate_limited(20.0), ok(REPLY))
    assert router.run("write_story", VARS).slot == "gemini/flash"
    assert time.sleeps == [20.0]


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
    log = Logger(_WallClock(time), edition="2026-12-05-morning", stream=stream)  # type: ignore[arg-type]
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
        assert a["job"] == "write_story"
        assert a["slot"] == "gemini/flash-lite"
    assert SECRET_TEXT not in text
    assert "Be brief." not in text
    assert "f1" not in text


def test_exhaustion_is_logged() -> None:
    stream = io.StringIO()
    time = Time()
    log = Logger(_WallClock(time), stream=stream)  # type: ignore[arg-type]
    router, _, _ = build(time=time, log=log, gate=InMemoryGate(denied=set(CONFIG.models)))
    with pytest.raises(QuotaExhausted):
        router.run("judge_source", VARS)
    assert any(json.loads(x)["event"] == "ai.exhausted" for x in stream.getvalue().splitlines())
