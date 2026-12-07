"""Stage `chains`: the AI fallback chains work through the real router (T-M2-20, FR-AI-01/02).

Each of the eight jobs runs through the real `Router` (real `build_jobs()`, real providers, an
`InMemoryGate`) in three cases:

1. normal: the chain's first usable slot serves;
2. that slot is forced to fail: the second usable slot serves;
3. the first two are forced to fail: the third usable slot serves.

A slot is forced to fail by `ForcedFailureProvider`, which raises `ProviderUnavailable` for that
model before any network call, so no real failure is needed and no call is spent on it. The
router's own retry waits are switched off (`backoff_s=()`): a forced slot fails at once.

A "usable" slot has a model name and its provider's secrets. If a case needs more usable slots
than there are, it is reported BLOCKED with the reason, never PASS.

Writer independence (FR-AI-02): a `write_story` result is reviewed by `review_story` with the
writer's provider and maker excluded; the reviewer's provider and maker must differ from the
writer's. Three writers are tried: whichever serves the normal case, a Google model (provider
`gemini`, maker `google`) and an OpenAI-maker model on Groq. For the last two the slots before
the writer are forced to fail so that exactly that model writes. A maker counts across hosts: an
OpenAI model on OpenRouter is the same maker as one on Groq.

Each case records every attempt the router made (slot, kind, outcome, error class, HTTP status,
latency, tokens: from the router's `ai.attempt` log lines and the gate's records) and, when a
case succeeded, the decoded output (AI text written from the synthetic fixture inputs).
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel

from pipeline.ai.base import Provider, ProviderResult, ProviderUnavailable
from pipeline.ai.gate import InMemoryGate
from pipeline.ai.providers import ProviderSet
from pipeline.ai.router import Router, RunOutcome
from pipeline.clock import Clock
from pipeline.log import Level, Logger
from pipeline.smoke.common import SmokeEnv, availability, chain_of, job_names, load_inputs
from pipeline.smoke.report import Check, StageReport

__all__ = [
    "GENERIC_INDEPENDENCE",
    "GOOGLE_INDEPENDENCE",
    "OPENAI_INDEPENDENCE",
    "AttemptTap",
    "ForcedFailureProvider",
    "run_chains_stage",
]

GENERIC_INDEPENDENCE = "writer independence: review_story excludes the writer's provider and maker"
GOOGLE_INDEPENDENCE = "writer independence: a Google writer gets a non-Google reviewer"
OPENAI_INDEPENDENCE = (
    "writer independence: an OpenAI-maker writer on Groq gets a non-OpenAI reviewer"
)

CASES: tuple[tuple[str, int], ...] = (
    ("normal", 0),
    ("first slot forced to fail", 1),
    ("first two slots forced to fail", 2),
)


# One entry per provider call, in call order: (error class name or None, HTTP status or None).
# It is shared by every wrapper and read by `_Run.trace`, which pairs it with the gate's records:
# the router settles exactly one gate record per provider call, so the two lists line up.
CallOutcomes = list[tuple[str | None, int | None]]


class ForcedFailureProvider:
    """Wraps a provider; the models in `failing` raise `ProviderUnavailable` without any call.

    Every call's outcome (the error class and HTTP status, or none on success) is appended to
    `outcomes`, so the trace can say how each call ended."""

    def __init__(self, inner: Provider, outcomes: CallOutcomes | None = None) -> None:
        self.name = inner.name
        self._inner = inner
        self.failing: set[str] = set()
        self.forced_calls = 0
        self._outcomes: CallOutcomes = outcomes if outcomes is not None else []

    def complete[T: BaseModel](
        self,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        try:
            if model in self.failing:
                self.forced_calls += 1
                raise ProviderUnavailable(f"{self.name}: forced failure (smoke test)")
            result = self._inner.complete(
                model, system, user, schema, temperature, max_output_tokens
            )
        except Exception as exc:
            status = getattr(exc, "status", None)
            self._outcomes.append((type(exc).__name__, status if isinstance(status, int) else None))
            raise
        self._outcomes.append((None, None))
        return result


class AttemptTap(Logger):
    """A logger that keeps the router's `ai.attempt` lines (slot, outcome, error class, HTTP
    status, latency, tokens) for the report and passes every line on to the real logger."""

    def __init__(self, inner: Logger, clock: Clock, clean: Callable[[str], str]) -> None:
        super().__init__(clock, edition=inner.edition, block=inner.block)
        self._inner = inner
        self._clean = clean
        self.attempts: list[dict[str, object]] = []

    def log(self, level: Level, event: str, msg: str = "", **data: object) -> None:
        if event == "ai.attempt":
            # `error` and `status` are read defensively: older routers do not log them.
            error = data.get("error")
            status = data.get("status")
            self.attempts.append(
                {
                    "slot": str(data.get("slot", "")),
                    "attempt": data.get("attempt"),
                    "kind": "retry" if _positive(data.get("attempt")) else "call",
                    "outcome": str(data.get("outcome", "")),
                    "error": self._clean(str(error)) if error else None,
                    "status": status if isinstance(status, int) else None,
                    "latency_ms": data.get("latency_ms"),
                    "input_tokens": data.get("input_tokens"),
                    "output_tokens": data.get("output_tokens"),
                    "provider_calls": data.get("provider_calls"),
                    "repaired": bool(data.get("repaired")),
                }
            )
        self._inner.log(level, event, msg, **data)


def _positive(value: object) -> bool:
    return isinstance(value, int) and value > 0


@dataclass
class _Run:
    """The stage's shared state."""

    env: SmokeEnv
    router: Router
    gate: InMemoryGate
    wrappers: dict[str, ForcedFailureProvider]
    providers: ProviderSet
    deadline: datetime | None
    tap: AttemptTap
    outcomes: dict[tuple[str, str], RunOutcome] = field(default_factory=dict)
    reviews: dict[str, Check] = field(default_factory=dict)
    writer_data: dict[str, dict[str, object]] = field(default_factory=dict)
    # The error and status of every provider call, shared with the wrappers (see CallOutcomes).
    calls: CallOutcomes = field(default_factory=list)

    def usable(self, job: str) -> tuple[list[str], dict[str, str]]:
        """The chain's usable slots in order, and why each of the others is not."""
        ok: list[str] = []
        why: dict[str, str] = {}
        for slot in chain_of(self.env.config, job):
            reason = availability(self.env.config, self.env.environ, slot)
            provider = slot.split("/", 1)[0]
            if reason is None and provider not in self.providers.providers:
                reason = self.providers.unavailable.get(provider, "provider unavailable")
            if reason is None:
                ok.append(slot)
            else:
                why[slot] = reason
        return ok, why

    def force(self, slots: list[str]) -> None:
        for wrapper in self.wrappers.values():
            wrapper.failing = set()
            wrapper.forced_calls = 0
        for slot in slots:
            model = self.env.config.providers.models[slot]
            assert model.name is not None
            self.wrappers[slot.split("/", 1)[0]].failing.add(model.name)

    def forced_calls(self) -> int:
        return sum(w.forced_calls for w in self.wrappers.values())

    def count_real(self, mark: int, forced: list[str]) -> None:
        """Add the real provider calls made since `mark` to the run's tally."""
        per: dict[str, list[int]] = {}
        for rec in self.gate.recorded[mark:]:
            if rec.slot in forced:
                continue  # a forced failure: no call reached the provider
            use = per.setdefault(rec.slot, [0, 0, 0])
            use[0] += 1
            use[1] += rec.usage.input_tokens
            use[2] += rec.usage.output_tokens
        for slot, (calls, tokens_in, tokens_out) in per.items():
            self.env.tally.add(slot, calls=calls, input_tokens=tokens_in, output_tokens=tokens_out)

    def trace(self, mark: int, forced: list[str]) -> list[dict[str, object]]:
        """Every provider call since `mark`, from the gate's records: the slot, the call kind
        (call, retry or repair), how it ended, and the error class and HTTP status the provider
        raised (both null on success), as the `attempts` rows carry them. The recorded error
        determines the outcome. A forced failure is marked as such."""
        rows: list[dict[str, object]] = []
        for index, rec in enumerate(self.gate.recorded[mark:], start=mark):
            error, status = self.calls[index] if index < len(self.calls) else (None, None)
            if rec.slot in forced:
                outcome = "forced_failure"
            elif error is None:
                outcome = "ok"
            elif error == "OutputTruncated":
                outcome = "truncated"
            elif error == "RateLimited" or status == 429:
                outcome = "rate_limited"
            else:
                outcome = "failed"
            rows.append(
                {
                    "slot": rec.slot,
                    "kind": rec.kind,
                    "outcome": outcome,
                    "error": error,
                    "status": status,
                    "input_tokens": rec.usage.input_tokens,
                    "output_tokens": rec.usage.output_tokens,
                    "latency_ms": rec.usage.latency_ms,
                }
            )
        return rows

    def attempts(self, mark: int, forced: list[str]) -> list[dict[str, object]]:
        """The router's attempts since `mark` (an index into the tap's lines)."""
        rows = [dict(a) for a in self.tap.attempts[mark:]]
        for row in rows:
            row["forced"] = row["slot"] in forced
        return rows

    def record(
        self, row: dict[str, object], gate_mark: int, tap_mark: int, forced: list[str]
    ) -> None:
        """Add the trace and attempts since the marks to `row`."""
        row["trace"] = self.trace(gate_mark, forced)
        row["attempts"] = self.attempts(tap_mark, forced)


def _blocked(name: str, need: int, ok: list[str], why: dict[str, str]) -> Check:
    unusable = "; ".join(f"{slot}: {reason}" for slot, reason in why.items()) or "none"
    detail = f"needs {need} usable slots, has {len(ok)} (unusable: {unusable})"
    return Check(name, "BLOCKED", detail, {"usable": ok, "unusable": why})


def _run_case(
    run: _Run,
    job: str,
    case: str,
    forced_n: int,
    values: Mapping[str, str],
    ok: list[str],
    why: dict[str, str],
) -> Check:
    name = f"{job}: {case}"
    if len(ok) <= forced_n:
        return _blocked(name, forced_n + 1, ok, why)
    forced, expected = ok[:forced_n], ok[forced_n]
    chain = chain_of(run.env.config, job)
    row: dict[str, object] = {
        "job": job,
        "case": case,
        "forced": forced,
        "expected_slot": expected,
    }
    run.force(forced)
    mark = len(run.gate.recorded)
    tap_mark = len(run.tap.attempts)
    try:
        outcome = run.router.run(job, values, deadline=run.deadline)
    except Exception as exc:
        run.count_real(mark, forced)
        row.update(served_slot=None, error_class=type(exc).__name__)
        run.record(row, mark, tap_mark, forced)
        detail = f"{type(exc).__name__}: {run.env.sanitizer.text(str(exc))[:300]}"
        return Check(name, "FAIL", detail, row)
    finally:
        forced_calls = run.forced_calls()
        run.force([])
    run.count_real(mark, forced)
    trace = run.trace(mark, forced)
    run.outcomes[(job, case)] = outcome
    used = outcome.usage
    row.update(
        served_slot=outcome.slot,
        provider=outcome.provider,
        maker=outcome.maker,
        model=outcome.model,
        attempts=outcome.calls,
        forced_attempts=forced_calls,
        fallbacks=chain.index(outcome.slot),
        repaired=any(t["kind"] == "repair" for t in trace),
        input_tokens=used.input_tokens,
        output_tokens=used.output_tokens,
        latency_ms=used.latency_ms,
        output=outcome.output.model_dump(mode="json"),
    )
    run.record(row, mark, tap_mark, forced)
    if outcome.slot != expected:
        return Check(name, "FAIL", f"served by {outcome.slot}, expected {expected}", row)
    return Check(
        name,
        "PASS",
        f"served by {outcome.slot} after {chain.index(outcome.slot)} fallback(s), "
        f"{outcome.calls} call(s)",
        row,
    )


def _write_draft(run: _Run, slot: str | None) -> RunOutcome | Check:
    """A `write_story` result to review: served by `slot` (the slots before it are forced to
    fail), or by whichever slot serves a plain run when `slot` is None. A finished case's result
    is reused. Returns a failed Check when the writing itself fails."""
    env = run.env
    for (job, case), outcome in run.outcomes.items():
        if job != "write_story":
            continue
        if (slot is None and case == "normal") or (slot is not None and outcome.slot == slot):
            return outcome
    spec = env.jobs["write_story"]
    assert spec.values is not None
    chain = chain_of(env.config, "write_story")
    forced = [s for s in run.usable("write_story")[0] if slot and s in chain[: chain.index(slot)]]
    mark, tap_mark = len(run.gate.recorded), len(run.tap.attempts)
    try:
        values = spec.values(**load_inputs(env.fixtures_dir, "write_story"))
        run.force(forced)
        try:
            written = run.router.run("write_story", values, deadline=run.deadline)
        finally:
            run.force([])
    except Exception as exc:
        run.count_real(mark, forced)
        return Check("", "FAIL", f"write_story failed first: {type(exc).__name__}")
    run.count_real(mark, forced)
    run.writer_data[written.slot] = {
        "writer_trace": run.trace(mark, forced),
        "writer_attempts": run.attempts(tap_mark, forced),
    }
    if slot is not None and written.slot != slot:
        return Check("", "FAIL", f"write_story served by {written.slot}, expected {slot}")
    return written


def _review(run: _Run, name: str, written: RunOutcome) -> Check:
    """Review `written` with its provider and maker excluded; PASS only if the reviewer's
    provider and maker both differ from the writer's. One review per writer slot is made."""
    env = run.env
    config = env.config
    cached = run.reviews.get(written.slot)
    if cached is not None:
        return Check(name, cached.status, cached.detail, dict(cached.data))
    dumped = written.output.model_dump(mode="json")
    review = env.jobs["review_story"]
    assert review.values is not None
    facts = load_inputs(env.fixtures_dir, "write_story")["facts"]
    values = review.values(
        facts=facts,
        headline=dumped["headline"],
        bullets=dumped["bullets"],
        what=dumped["brief"]["what"],
        why=dumped["brief"]["why"],
    )
    ok, why = run.usable("review_story")
    candidates = [
        s
        for s in ok
        if s.split("/", 1)[0].casefold() != written.provider.casefold()
        and (config.providers.models[s].maker or "").casefold() != written.maker.casefold()
    ]
    row: dict[str, object] = {
        "writer_slot": written.slot,
        "writer_provider": written.provider,
        "writer_maker": written.maker,
        **run.writer_data.get(written.slot, {}),
    }
    if not candidates:
        unusable = "; ".join(f"{s}: {r}" for s, r in why.items()) or "none"
        return Check(
            name,
            "BLOCKED",
            f"no usable review slot left after excluding writer {written.provider}/"
            f"{written.maker} (unusable: {unusable})",
            row,
        )
    run.force([])
    mark, tap_mark = len(run.gate.recorded), len(run.tap.attempts)
    try:
        reviewed = run.router.run(
            "review_story",
            values,
            deadline=run.deadline,
            exclude_providers={written.provider},
            exclude_makers={written.maker},
        )
    except Exception as exc:
        run.count_real(mark, [])
        row["error_class"] = type(exc).__name__
        run.record(row, mark, tap_mark, [])
        detail = f"{type(exc).__name__}: {env.sanitizer.text(str(exc))[:300]}"
        return Check(name, "FAIL", detail, row)
    run.count_real(mark, [])
    row.update(
        reviewer_slot=reviewed.slot,
        reviewer_provider=reviewed.provider,
        reviewer_maker=reviewed.maker,
        output=reviewed.output.model_dump(mode="json"),
    )
    run.record(row, mark, tap_mark, [])
    same_provider = reviewed.provider.casefold() == written.provider.casefold()
    same_maker = reviewed.maker.casefold() == written.maker.casefold()
    detail = f"writer {written.slot} ({written.maker}), reviewer {reviewed.slot} ({reviewed.maker})"
    if same_provider or same_maker:
        result = Check(name, "FAIL", f"not independent: {detail}", row)
    else:
        result = Check(name, "PASS", detail, row)
    run.reviews[written.slot] = result
    return result


def _independence(run: _Run, name: str = GENERIC_INDEPENDENCE) -> Check:
    """Whichever model serves the plain `write_story` case, then reviewed."""
    if ("write_story", "normal") not in run.outcomes and not run.usable("write_story")[0]:
        return Check(name, "BLOCKED", "no usable write_story slot to write the draft")
    written = _write_draft(run, None)
    if isinstance(written, Check):
        return Check(name, written.status, written.detail, written.data)
    return _review(run, name, written)


def _independence_for(run: _Run, name: str, wanted: Callable[[str, str], bool], who: str) -> Check:
    """A writer picked by (provider, maker): the first usable `write_story` slot that fits."""
    config = run.env.config
    ok, why = run.usable("write_story")
    slot = next(
        (
            s
            for s in ok
            if wanted(
                s.split("/", 1)[0].casefold(), (config.providers.models[s].maker or "").casefold()
            )
        ),
        None,
    )
    if slot is None:
        unusable = "; ".join(f"{s}: {r}" for s, r in why.items()) or "none"
        return Check(
            name,
            "BLOCKED",
            f"no usable write_story slot for {who} (unusable: {unusable})",
            {"usable": ok, "unusable": why},
        )
    written = _write_draft(run, slot)
    if isinstance(written, Check):
        return Check(name, written.status, written.detail, {"writer_slot": slot})
    return _review(run, name, written)


def run_chains_stage(
    env: SmokeEnv,
    providers: ProviderSet,
    *,
    only: str | None = None,
    deadline: datetime | None = None,
) -> StageReport:
    started = env.monotonic()
    report = StageReport("chains", 0.0)
    calls: CallOutcomes = []
    wrappers = {name: ForcedFailureProvider(p, calls) for name, p in providers.providers.items()}
    gate = InMemoryGate()
    tap = AttemptTap(env.log, env.clock, env.sanitizer.text)
    # The forced failures are simulated: they must not cool a slot down for the next case.
    no_breaker = env.config.providers.circuit_breaker.model_copy(update={"failures": 1_000_000})
    router = Router(
        env.config.providers.model_copy(update={"circuit_breaker": no_breaker}),
        ProviderSet(dict(wrappers), providers.unavailable),
        env.jobs,
        gate=gate,
        clock=env.clock,
        monotonic=env.monotonic,
        sleep=env.sleep,
        log=tap,
        backoff_s=(),
    )
    run = _Run(env, router, gate, wrappers, providers, deadline, tap, calls=calls)
    rows: list[object] = []
    for job in job_names():
        if only is not None and only not in chain_of(env.config, job):
            continue
        spec = env.jobs[job]
        try:
            assert spec.values is not None
            values = spec.values(**load_inputs(env.fixtures_dir, job))
        except Exception as exc:
            report.checks.append(
                Check(f"{job}: inputs", "FAIL", f"{type(exc).__name__}: {str(exc)[:200]}")
            )
            continue
        ok, why = run.usable(job)
        for case, forced_n in CASES:
            check = _run_case(run, job, case, forced_n, values, ok, why)
            report.checks.append(check)
            rows.append(check.data)
    if only is None:
        # The plain case first: it reuses the normal write_story run when there is one.
        independence = [
            _independence(run),
            _independence_for(
                run,
                GOOGLE_INDEPENDENCE,
                lambda provider, maker: provider == "gemini" and maker == "google",
                "a Google writer on provider gemini",
            ),
            _independence_for(
                run,
                OPENAI_INDEPENDENCE,
                lambda provider, maker: provider == "groq" and maker == "openai",
                "an OpenAI-maker writer on groq",
            ),
        ]
        for check in independence:
            report.checks.append(check)
            rows.append(check.data)
    report.seconds = env.monotonic() - started
    report.data["cases"] = rows
    return report
