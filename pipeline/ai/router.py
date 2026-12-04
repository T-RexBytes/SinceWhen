"""Job -> provider chain selection, retries and pacing (TRD §6.4, docs/blocks/ai-layer.md).

    outcome = router.run("write_story", {...}, exclude_providers={"gemini"})

`run` walks the job's chain from `providers.yaml` and serves the first slot that is not skipped
and does not fail:

- skipped (no call made): model not chosen, provider has no client, provider or maker excluded
  (FR-AI-02), quota gate says no, or a pacing wait would cross the step deadline;
- failed (call made): 429, 5xx, timeout, request error, too-large reply, invalid output after
  the repair. Retries are described in `docs/blocks/ai-layer.md` (Router).

Every provider call, including retries, repair calls and failed calls, is told to the quota gate
and logged without keys or prompt text. When nothing is left: `DeadlineReached` if the step
deadline cut anything short, else `ProviderError` if any call failed, else `QuotaExhausted`.
"""

import time
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel

from pipeline.ai.base import (
    InvalidOutput,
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
from pipeline.ai.gate import CallKind, QuotaGate, UnlimitedGate
from pipeline.ai.output import run_prompt, sum_usage
from pipeline.ai.pacing import Pacer
from pipeline.ai.prompt_loader import Prompt
from pipeline.ai.providers import ProviderSet
from pipeline.clock import Clock, SystemClock
from pipeline.config import AiModel, ProvidersConfig
from pipeline.errors import DeadlineReached, ProviderError, QuotaExhausted
from pipeline.log import Logger

__all__ = [
    "BACKOFF_S",
    "MAX_RETRY_AFTER_S",
    "JobSpec",
    "Router",
    "RunOutcome",
]

# TRD §6.4: honour a 429's retry-after once if it is at most this many seconds.
MAX_RETRY_AFTER_S = 20.0
# TRD §6.4: 5xx and timeouts get two retries, after 1 s and then 4 s.
BACKOFF_S: tuple[float, ...] = (1.0, 4.0)


@dataclass(frozen=True)
class JobSpec:
    """What the router needs to run one job: its prompt, the wire and full output schemas and
    the decoder from the compact wire form to the full form (None = no decoding)."""

    prompt: Prompt
    wire_schema: type[BaseModel]
    full_schema: type[BaseModel]
    decode: Callable[[object], object] | None = None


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
    """A wait would cross the step deadline (internal)."""


class _SlotFailed(Exception):  # noqa: N818
    """The slot cannot serve this call (internal): `reason` is a short code."""

    def __init__(self, reason: str, *, cut: bool = False) -> None:
        super().__init__(reason)
        self.reason = reason
        self.cut = cut


class _Metered:
    """The provider as the prompt layer sees it: paces each call, then tells the gate."""

    def __init__(self, router: "Router", slot: str, inner: Provider, attempt: int) -> None:
        self.name = inner.name
        self._router = router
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
        estimate = (len(system) + len(user)) // 4 + 1 + max_output_tokens
        self._router._pace(self._slot, estimate)
        used = Usage()
        try:
            result = self._inner.complete(
                model, system, user, schema, temperature, max_output_tokens
            )
        except InvalidOutput as exc:
            used = exc.usage
            raise
        except RateLimited as exc:
            used = Usage(rate_limit_headers=exc.headers)
            raise
        else:
            used = result.usage
            return result
        finally:
            self.spent.append(used)
            self._router._settle(self._slot, estimate, used, kind)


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
        self._deadline: datetime | None = None
        self._pacers: dict[str, Pacer] = {}

    def set_step_deadline(self, deadline: datetime | None) -> None:
        """The orchestrator sets `ctx.step_deadline` here at the start of each step. No wait
        ever crosses it; None means no deadline."""
        self._deadline = deadline

    # ---- public API ---------------------------------------------------------------------

    def run(
        self,
        job: str,
        vars: Mapping[str, str],
        *,
        exclude_providers: Collection[str] | None = None,
        exclude_makers: Collection[str] | None = None,
    ) -> RunOutcome:
        spec = self._jobs.get(job)
        if spec is None or job not in type(self._config.chains).model_fields:
            raise ProviderError(f"no AI job named {job!r}")
        chain: list[str] = getattr(self._config.chains, job)
        no_providers = frozenset(exclude_providers or ())
        no_makers = frozenset(exclude_makers or ())
        rendered = spec.prompt.render(vars)
        est_in = (len(rendered.system) + len(rendered.user)) // 4 + 1
        est_out = spec.prompt.max_output_tokens
        skips: list[str] = []
        failed = cut = False
        for slot in chain:
            self._check_deadline()
            model = self._config.models[slot]
            reason = self._skip_reason(slot, model, no_providers, no_makers, est_in, est_out)
            if reason is not None:
                skips.append(f"{slot}: {reason}")
                self._log_line("ai.skip", job, slot, reason)
                continue
            assert model.name is not None
            assert model.maker is not None
            provider = self._providers.providers[slot.split("/", 1)[0]]
            try:
                return self._serve(job, slot, model, provider, spec, vars)
            except _SlotFailed as exc:
                failed = failed or not exc.cut
                cut = cut or exc.cut
                skips.append(f"{slot}: {exc.reason}")
        summary = f"job {job}: no model could serve it ({'; '.join(skips) or 'empty chain'})"
        self._log_line("ai.exhausted", job, "", "; ".join(skips))
        if cut:
            raise DeadlineReached(summary)
        if failed:
            raise ProviderError(summary)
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
        if provider in no_providers:
            return "provider excluded"
        if model.maker in no_makers:
            return "maker excluded"
        if not self._gate.allows(slot, est_in, est_out):
            return "quota"
        return None

    # ---- one slot: retries ----------------------------------------------------------------

    def _serve(
        self,
        job: str,
        slot: str,
        model: AiModel,
        provider: Provider,
        spec: JobSpec,
        values: Mapping[str, str],
    ) -> RunOutcome:
        assert model.name is not None
        assert model.maker is not None
        rate_retried = False
        backoffs = 0
        attempt = 0
        calls = 0
        while True:
            metered = _Metered(self, slot, provider, attempt)
            started = self._mono()
            outcome = "ok"
            delay = 0.0
            try:
                run = run_prompt(
                    metered,
                    model.name,
                    spec.prompt,
                    values,
                    wire_schema=spec.wire_schema,
                    full_schema=spec.full_schema,
                    decode=spec.decode,
                )
            except _Cut:
                self._log_attempt(job, slot, attempt, "deadline", started, metered)
                raise _SlotFailed("step deadline", cut=True) from None
            except InvalidOutput:
                self._log_attempt(job, slot, attempt, "invalid_output", started, metered)
                raise _SlotFailed("invalid output after repair") from None
            except RateLimited as exc:
                outcome = "rate_limited"
                wait = exc.retry_after
                if rate_retried or wait is None or wait > self._max_retry_after:
                    self._log_attempt(job, slot, attempt, outcome, started, metered)
                    raise _SlotFailed("rate limited") from None
                rate_retried = True
                delay = wait
            except ResponseTooLarge:
                self._log_attempt(job, slot, attempt, "too_large", started, metered)
                raise _SlotFailed("reply too large") from None
            except (ProviderUnavailable, ProviderTimeout) as exc:
                outcome = "timeout" if isinstance(exc, ProviderTimeout) else "unavailable"
                if backoffs >= len(self._backoff):
                    self._log_attempt(job, slot, attempt, outcome, started, metered)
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
                self._log_attempt(job, slot, attempt, outcome, started, metered)
                raise _SlotFailed(outcome.replace("_", " ")) from None
            else:
                calls += len(metered.spent)
                self._log_attempt(job, slot, attempt, "ok", started, metered)
                return RunOutcome(
                    run.output, job, provider.name, slot, model.name, model.maker, run.usages, calls
                )
            calls += len(metered.spent)
            self._log_attempt(job, slot, attempt, outcome, started, metered)
            try:
                self._wait(delay)
            except _Cut:
                raise _SlotFailed(f"{outcome}, step deadline", cut=True) from None
            attempt += 1

    # ---- time -----------------------------------------------------------------------------

    def _check_deadline(self) -> None:
        if self._deadline is not None and self._clock.now() >= self._deadline:
            raise DeadlineReached(f"step deadline {self._deadline.isoformat()} reached")

    def _wait(self, seconds: float) -> None:
        """Sleep, unless the sleep would reach the step deadline."""
        if seconds <= 0:
            return
        if self._deadline is not None:
            left = (self._deadline - self._clock.now()).total_seconds()
            if seconds >= left:
                raise _Cut
        self._sleep(seconds)

    def _pacer(self, slot: str) -> Pacer:
        pacer = self._pacers.get(slot)
        if pacer is None:
            limits = self._config.models[slot].limits
            pacer = self._pacers[slot] = Pacer(limits.rpm, limits.tpm, self._mono)
        return pacer

    def _pace(self, slot: str, tokens: int) -> None:
        pacer = self._pacer(slot)
        self._wait(pacer.wait_for(tokens))
        pacer.take(tokens)

    def _settle(self, slot: str, estimated: int, used: Usage, kind: CallKind) -> None:
        self._pacer(slot).settle(estimated, used.input_tokens + used.output_tokens)
        self._gate.record(slot, used, kind=kind)

    # ---- logging (no keys, no prompt or reply text) ---------------------------------------

    def _log_line(self, event: str, job: str, slot: str, reason: str) -> None:
        if self._log is not None:
            self._log.info(event, job=job, slot=slot, reason=reason)

    def _log_attempt(
        self, job: str, slot: str, attempt: int, outcome: str, started: float, metered: _Metered
    ) -> None:
        if self._log is None:
            return
        used = sum_usage(tuple(metered.spent))
        self._log.info(
            "ai.attempt",
            job=job,
            slot=slot,
            attempt=attempt,
            outcome=outcome,
            latency_ms=int((self._mono() - started) * 1000),
            input_tokens=used.input_tokens,
            output_tokens=used.output_tokens,
            provider_calls=len(metered.spent),
        )
