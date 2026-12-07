"""Job -> provider chain selection, retries and pacing (TRD §6.4, docs/blocks/ai-layer.md).

    outcome = router.run("write_story", {...}, exclude_providers={"gemini"})

`run` walks the job's chain from `providers.yaml` and serves the first slot that is not skipped
and does not fail:

- skipped (no call made): model not chosen, provider has no client, provider or maker excluded
  (FR-AI-02), quota gate says no, or a pacing wait would cross the step deadline;
- failed (call made): 429, 5xx, timeout, request error, too-large reply, invalid output after
  the repair, or a reply cut off at the output limit, empty or not (no repair, no retry).
  Retries are described in `docs/blocks/ai-layer.md` (Router).

Every provider call, including retries, repair calls and failed calls, is told to the quota gate
and logged without keys or prompt text. When nothing is left: `DeadlineReached` if the step
deadline cut anything short, else `ProviderError` if any call failed, else `QuotaExhausted`.
"""

import time
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from pydantic import BaseModel

from pipeline.ai.base import (
    InvalidOutput,
    OutputTruncated,
    Provider,
    ProviderNotConfigured,
    ProviderRequestError,
    ProviderResult,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    ResponseTooLarge,
    Usage,
)
from pipeline.ai.gate import CallKind, PacingGate, QuotaGate, UnlimitedGate
from pipeline.ai.output import run_prompt, sum_usage
from pipeline.ai.pacing import Entry, Pacer
from pipeline.ai.prompt_loader import Prompt
from pipeline.ai.providers import ProviderSet
from pipeline.clock import Clock, SystemClock
from pipeline.config import AiModel, ProvidersConfig
from pipeline.errors import (
    DeadlineReached,
    NoIndependentReviewer,
    ProviderError,
    QuotaExhausted,
)
from pipeline.log import Logger

__all__ = [
    "BACKOFF_S",
    "MAX_RETRY_AFTER_S",
    "MAX_TOTAL_WAIT_S",
    "MAX_WAIT_S",
    "JobSpec",
    "Router",
    "RunOutcome",
]

# TRD §6.4: honour a 429's retry-after once if it is at most this many seconds.
MAX_RETRY_AFTER_S = 20.0
# TRD §6.4: 5xx and timeouts get two retries, after 1 s and then 4 s.
BACKOFF_S: tuple[float, ...] = (1.0, 4.0)
# Without a deadline no single wait passes MAX_WAIT_S and one `run()` waits MAX_TOTAL_WAIT_S
# at most, so nothing waits unbounded.
MAX_WAIT_S = 30.0
MAX_TOTAL_WAIT_S = 60.0


@dataclass(frozen=True)
class JobSpec:
    """What the router needs to run one job: its prompt, the wire and full output schemas and
    the decoder from the compact wire form to the full form (None = no decoding). `values` turns
    a job's plain inputs into the prompt variables (the eight real jobs set it; see
    `pipeline.ai.jobs.build_jobs`); `Router.run` itself takes the finished variables."""

    prompt: Prompt
    wire_schema: type[BaseModel]
    full_schema: type[BaseModel]
    decode: Callable[[object], object] | None = None
    values: Callable[..., dict[str, str]] | None = None


@dataclass(frozen=True)
class RunOutcome:
    """The validated full-form output and who served it. A7 keeps `slot` and `maker` so A8 can
    exclude the writer's provider and maker (FR-AI-02)."""

    output: BaseModel
    job: str
    provider: str
    slot: str
    model: str
    maker: str
    usages: tuple[Usage, ...] = field(default_factory=tuple)
    # Provider calls made on the serving slot (retries and the repair call count).
    calls: int = 1

    @property
    def usage(self) -> Usage:
        return sum_usage(self.usages)


class _Cut(Exception):  # noqa: N818
    """A wait is not allowed (internal): it would cross the step deadline (`deadline`) or pass
    the default caps used when there is no deadline."""

    def __init__(self, *, deadline: bool) -> None:
        super().__init__()
        self.deadline = deadline


@dataclass
class _Run:
    """State of one `run()` call: its deadline and how long it has waited."""

    deadline: datetime | None
    waited: float = 0.0


class _SlotFailed(Exception):  # noqa: N818
    """The slot cannot serve this call (internal): `reason` is a short code."""

    def __init__(self, reason: str, *, cut: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.cut = cut


class _NoQuota(Exception):  # noqa: N818
    """The next provider call would exceed quota."""


class _Metered:
    """The provider as the prompt layer sees it: paces each call, then tells the gate."""

    def __init__(
        self, router: "Router", run: _Run, slot: str, inner: Provider, attempt: int
    ) -> None:
        self.name = inner.name
        self._router = router
        self._run = run
        self._slot = slot
        self._inner = inner
        self._attempt = attempt
        self.spent: list[Usage] = []

    def complete[T: BaseModel](
        self,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        kind: CallKind = "repair" if self.spent else ("retry" if self._attempt else "call")
        est_input = (len(system) + len(user)) // 4 + 1
        entry = self._router._pace(self._run, self._slot, est_input, max_output_tokens)
        used = Usage()
        outage = False
        try:
            result = self._inner.complete(
                model, system, user, schema, temperature, max_output_tokens
            )
        except InvalidOutput as exc:
            used = exc.usage
            raise
        except OutputTruncated as exc:
            used = exc.usage
            raise
        except RateLimited as exc:
            used = Usage(rate_limit_headers=exc.headers, rate_limited=True)
            raise
        except (ProviderUnavailable, ProviderTimeout) as exc:
            outage = not isinstance(exc, ResponseTooLarge)
            raise
        else:
            used = result.usage
            return result
        finally:
            self._router._record_health(self._slot, outage)
            self.spent.append(used)
            self._router._settle(self._slot, entry, used, kind)


class Router:
    """Implements the `AiRouter` protocol of `pipeline.context`."""

    def __init__(
        self,
        config: ProvidersConfig,
        providers: ProviderSet,
        jobs: Mapping[str, JobSpec],
        *,
        gate: QuotaGate | None = None,
        clock: Clock | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        log: Logger | None = None,
        backoff_s: tuple[float, ...] = BACKOFF_S,
        max_retry_after_s: float = MAX_RETRY_AFTER_S,
    ) -> None:
        self._config = config
        self._providers = providers
        self._jobs = jobs
        self._gate: QuotaGate = gate if gate is not None else UnlimitedGate()
        self._clock: Clock = clock if clock is not None else SystemClock()
        self._mono = monotonic
        self._sleep = sleep
        self._log = log
        self._backoff = backoff_s
        self._max_retry_after = max_retry_after_s
        self._pacers: dict[str, Pacer] = {}
        self._failures: dict[str, int] = {}
        self._cooldowns: dict[str, datetime] = {}

    # ---- public API ---------------------------------------------------------------------

    def run(
        self,
        job: str,
        vars: Mapping[str, str],
        *,
        deadline: datetime | None = None,
        exclude_providers: Collection[str] | None = None,
        exclude_makers: Collection[str] | None = None,
    ) -> RunOutcome:
        spec = self._jobs.get(job)
        if spec is None or job not in type(self._config.chains).model_fields:
            raise ProviderError(f"no AI job named {job!r}")
        chain: list[str] = getattr(self._config.chains, job)
        no_providers = frozenset(_norm(n) for n in exclude_providers or ())
        no_makers = frozenset(_norm(n) for n in exclude_makers or ())
        state = _Run(deadline)
        rendered = spec.prompt.render(vars)
        est_in = (len(rendered.system) + len(rendered.user)) // 4 + 1
        est_out = spec.prompt.max_output_tokens
        skips: list[str] = []
        failed = cut = other = excluded = False
        pending = list(reversed(chain))
        cooling: list[str] = []
        tried = waited_for_cooldown = False
        while pending or (cooling and not tried and not waited_for_cooldown):
            if not pending:
                slot = min(cooling, key=self._cooldowns.__getitem__)
                waited_for_cooldown = True
                try:
                    self._wait(state, (self._cooldowns[slot] - self._clock.now()).total_seconds())
                except _Cut as exc:
                    cut = exc.deadline
                    break
            else:
                slot = pending.pop()
            self._check_deadline(state)
            model = self._config.models[slot]
            reason = self._skip_reason(slot, model, no_providers, no_makers, est_in, est_out)
            until = self._cooldowns.get(slot)
            if reason is None and until is not None and until > self._clock.now():
                reason = "cooling_down"
                cooling.append(slot)
            if reason is not None:
                if reason.endswith("excluded"):
                    excluded = True
                else:
                    other = True
                skips.append(f"{slot}: {reason}")
                self._log_line("ai.skip", job, slot, reason)
                continue
            assert model.name is not None
            assert model.maker is not None
            provider = self._providers.providers[slot.split("/", 1)[0]]
            tried = True
            try:
                return self._serve(
                    state, job, slot, model, provider, spec, vars, trial=until is not None
                )
            except _SlotFailed as exc:
                failed = failed or not exc.cut
                cut = cut or exc.cut
                skips.append(f"{slot}: {exc.reason}")
            except _NoQuota:
                other = True
                skips.append(f"{slot}: quota")
                self._log_line("ai.skip", job, slot, "quota")
        summary = f"job {job}: no model could serve it ({'; '.join(skips) or 'empty chain'})"
        self._log_line("ai.exhausted", job, "", "; ".join(skips))
        if cut:
            raise DeadlineReached(summary)
        if failed:
            raise ProviderError(summary)
        if excluded and not other:
            # Every slot was skipped for a provider or maker exclusion (FR-AI-02): A8 logs
            # "no independent reviewer" separately from a plain quota shortage.
            raise NoIndependentReviewer(summary)
        raise QuotaExhausted(summary)

    # ---- selection ----------------------------------------------------------------------

    def _skip_reason(
        self,
        slot: str,
        model: AiModel,
        no_providers: frozenset[str],
        no_makers: frozenset[str],
        est_in: int,
        est_out: int,
    ) -> str | None:
        provider = slot.split("/", 1)[0]
        if model.name is None or model.maker is None:
            return "model not chosen"
        if provider not in self._providers.providers:
            return "provider unavailable"
        if provider.casefold() in no_providers:
            return "provider excluded"
        if model.maker.casefold() in no_makers:
            return "maker excluded"
        if not self._gate.allows(slot, est_in, est_out):
            return "quota"
        return None

    # ---- one slot: retries ----------------------------------------------------------------

    def _record_health(self, slot: str, outage: bool) -> None:
        if not outage:
            self._failures.pop(slot, None)
            self._cooldowns.pop(slot, None)
            return
        count = self._failures.get(slot, 0) + 1
        breaker = self._config.circuit_breaker
        self._failures[slot] = count
        if slot in self._cooldowns or count >= breaker.failures:
            self._cooldowns[slot] = self._clock.now() + timedelta(seconds=breaker.cooldown_s)

    def _serve(
        self,
        state: _Run,
        job: str,
        slot: str,
        model: AiModel,
        provider: Provider,
        spec: JobSpec,
        values: Mapping[str, str],
        *,
        trial: bool,
    ) -> RunOutcome:
        assert model.name is not None
        assert model.maker is not None
        rate_retried = False
        backoffs = 0
        attempt = 0
        calls = 0
        while True:
            metered = _Metered(self, state, slot, provider, attempt)
            started = self._mono()
            outcome = "ok"
            delay = 0.0
            failure: ProviderError | None = None
            try:
                run = run_prompt(
                    metered,
                    model.name,
                    spec.prompt,
                    values,
                    wire_schema=spec.wire_schema,
                    full_schema=spec.full_schema,
                    decode=spec.decode,
                    repair=not trial,
                )
            except _NoQuota:
                if calls or metered.spent:
                    raise _SlotFailed("quota") from None
                raise
            except _Cut as cut:
                self._log_attempt(job, slot, attempt, "deadline", started, metered)
                raise _SlotFailed(_cut_reason(cut), cut=cut.deadline) from None
            except InvalidOutput as exc:
                self._log_attempt(job, slot, attempt, "invalid_output", started, metered, exc)
                raise _SlotFailed(
                    "invalid trial output" if trial else "invalid output after repair"
                ) from None
            except OutputTruncated as exc:
                # No repair and no retry: the same call would be cut the same way (FR-AI-01).
                self._log_attempt(job, slot, attempt, "truncated", started, metered, exc)
                raise _SlotFailed("output truncated") from None
            except RateLimited as exc:
                outcome = "rate_limited"
                failure = exc
                wait = exc.retry_after
                if trial or rate_retried or wait is None or wait > self._max_retry_after:
                    self._log_attempt(job, slot, attempt, outcome, started, metered, exc)
                    raise _SlotFailed("rate limited") from None
                rate_retried = True
                delay = wait
            except ResponseTooLarge as exc:
                self._log_attempt(job, slot, attempt, "too_large", started, metered, exc)
                raise _SlotFailed("reply too large") from None
            except (ProviderUnavailable, ProviderTimeout) as exc:
                outcome = "timeout" if isinstance(exc, ProviderTimeout) else "unavailable"
                failure = exc
                if slot in self._cooldowns:
                    self._log_attempt(job, slot, attempt, outcome, started, metered, exc)
                    raise _SlotFailed("cooling_down") from None
                if backoffs >= len(self._backoff):
                    self._log_attempt(job, slot, attempt, outcome, started, metered, exc)
                    raise _SlotFailed(f"{outcome}, retries used") from None
                delay = self._backoff[backoffs]
                backoffs += 1
            except ProviderError as exc:
                outcome = (
                    "request_error"
                    if isinstance(exc, ProviderRequestError)
                    else "not_configured"
                    if isinstance(exc, ProviderNotConfigured)
                    else "provider_error"
                )
                self._log_attempt(job, slot, attempt, outcome, started, metered, exc)
                raise _SlotFailed(outcome.replace("_", " ")) from None
            else:
                calls += len(metered.spent)
                self._log_attempt(job, slot, attempt, "ok", started, metered)
                return RunOutcome(
                    run.output, job, provider.name, slot, model.name, model.maker, run.usages, calls
                )
            calls += len(metered.spent)
            self._log_attempt(job, slot, attempt, outcome, started, metered, failure)
            try:
                self._wait(state, delay)
            except _Cut as cut:
                raise _SlotFailed(f"{outcome}, {_cut_reason(cut)}", cut=cut.deadline) from None
            attempt += 1

    # ---- time -----------------------------------------------------------------------------

    def _check_deadline(self, state: _Run) -> None:
        if state.deadline is not None and self._clock.now() >= state.deadline:
            raise DeadlineReached(f"step deadline {state.deadline.isoformat()} reached")

    def _wait(self, state: _Run, seconds: float) -> None:
        """Sleep, unless the sleep would reach the deadline (or, with no deadline, pass the
        default caps)."""
        if seconds <= 0:
            return
        if state.deadline is not None:
            if seconds >= (state.deadline - self._clock.now()).total_seconds():
                raise _Cut(deadline=True)
        elif seconds > MAX_WAIT_S or state.waited + seconds > MAX_TOTAL_WAIT_S:
            raise _Cut(deadline=False)
        state.waited += seconds
        self._sleep(seconds)

    def _pacer(self, slot: str) -> Pacer:
        pacer = self._pacers.get(slot)
        if pacer is None:
            limits = self._config.models[slot].limits
            pacer = self._pacers[slot] = Pacer(limits.rpm, limits.tpm, self._mono)
        return pacer

    def _pace(self, state: _Run, slot: str, est_input: int, est_output: int) -> Entry:
        tokens = est_input + est_output
        if not self._gate.allows(slot, est_input, est_output):
            raise _NoQuota
        pacer = self._pacer(slot)
        seconds = pacer.wait_for(tokens)
        if isinstance(self._gate, PacingGate):
            seconds = max(seconds, self._gate.wait_for(slot, tokens))
        self._wait(state, seconds)
        if seconds > 0 and not self._gate.allows(slot, est_input, est_output):
            raise _NoQuota
        return pacer.take(tokens)

    def _settle(self, slot: str, entry: Entry, used: Usage, kind: CallKind) -> None:
        self._pacer(slot).settle(entry, used.input_tokens + used.output_tokens)
        self._gate.record(slot, used, kind=kind)

    # ---- logging (no keys, no prompt or reply text) ---------------------------------------

    def _log_line(self, event: str, job: str, slot: str, reason: str) -> None:
        if self._log is not None:
            self._log.info(event, job=job, slot=slot, reason=reason)

    def _log_attempt(
        self,
        job: str,
        slot: str,
        attempt: int,
        outcome: str,
        started: float,
        metered: _Metered,
        error: ProviderError | None = None,
    ) -> None:
        """One `ai.attempt` line. `error` is the failure's class name and `status` its HTTP
        status (null when none: a timeout, a connection failure or a success). Never a message."""
        if self._log is None:
            return
        used = sum_usage(tuple(metered.spent))
        self._log.info(
            "ai.attempt",
            job=job,
            slot=slot,
            attempt=attempt,
            outcome=outcome,
            error=type(error).__name__ if error is not None else None,
            status=error.status if error is not None else None,
            latency_ms=int((self._mono() - started) * 1000),
            input_tokens=used.input_tokens,
            output_tokens=used.output_tokens,
            provider_calls=len(metered.spent),
            repaired=len(metered.spent) > 1,
        )


def _norm(name: str) -> str:
    return name.strip().casefold()


def _cut_reason(cut: _Cut) -> str:
    return "step deadline" if cut.deadline else "wait limit"
