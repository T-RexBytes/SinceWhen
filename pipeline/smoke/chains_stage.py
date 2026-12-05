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

Writer independence (FR-AI-02): the `write_story` result of the normal case is reviewed by
`review_story` with the writer's provider and maker excluded; the reviewer's provider and maker
must differ from the writer's.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel

from pipeline.ai.base import Provider, ProviderResult, ProviderUnavailable
from pipeline.ai.gate import InMemoryGate
from pipeline.ai.providers import ProviderSet
from pipeline.ai.router import Router, RunOutcome
from pipeline.smoke.common import SmokeEnv, availability, chain_of, job_names, load_inputs
from pipeline.smoke.report import Check, StageReport

__all__ = ["ForcedFailureProvider", "run_chains_stage"]

CASES: tuple[tuple[str, int], ...] = (
    ("normal", 0),
    ("first slot forced to fail", 1),
    ("first two slots forced to fail", 2),
)


class ForcedFailureProvider:
    """Wraps a provider; the models in `failing` raise `ProviderUnavailable` without any call."""

    def __init__(self, inner: Provider) -> None:
        self.name = inner.name
        self._inner = inner
        self.failing: set[str] = set()
        self.forced_calls = 0

    def complete[T: BaseModel](
        self,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        if model in self.failing:
            self.forced_calls += 1
            raise ProviderUnavailable(f"{self.name}: forced failure (smoke test)")
        return self._inner.complete(model, system, user, schema, temperature, max_output_tokens)


@dataclass
class _Run:
    """The stage's shared state."""

    env: SmokeEnv
    router: Router
    gate: InMemoryGate
    wrappers: dict[str, ForcedFailureProvider]
    providers: ProviderSet
    deadline: datetime | None
    outcomes: dict[tuple[str, str], RunOutcome] = field(default_factory=dict)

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
        (call, retry or repair) and how it ended. A forced failure is marked as such; a real
        call that spent no tokens failed (a 429 shows as `rate_limited`)."""
        rows: list[dict[str, object]] = []
        for rec in self.gate.recorded[mark:]:
            tokens = rec.usage.input_tokens + rec.usage.output_tokens
            if rec.slot in forced:
                outcome = "forced_failure"
            elif tokens > 0:
                outcome = "ok"
            elif rec.usage.rate_limit_headers:
                outcome = "rate_limited"
            else:
                outcome = "failed"
            rows.append(
                {
                    "slot": rec.slot,
                    "kind": rec.kind,
                    "outcome": outcome,
                    "input_tokens": rec.usage.input_tokens,
                    "output_tokens": rec.usage.output_tokens,
                }
            )
        return rows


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
    try:
        outcome = run.router.run(job, values, deadline=run.deadline)
    except Exception as exc:
        run.count_real(mark, forced)
        row.update(served_slot=None, error_class=type(exc).__name__, trace=run.trace(mark, forced))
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
        trace=trace,
        input_tokens=used.input_tokens,
        output_tokens=used.output_tokens,
        latency_ms=used.latency_ms,
    )
    if outcome.slot != expected:
        return Check(name, "FAIL", f"served by {outcome.slot}, expected {expected}", row)
    return Check(
        name,
        "PASS",
        f"served by {outcome.slot} after {chain.index(outcome.slot)} fallback(s), "
        f"{outcome.calls} call(s)",
        row,
    )


def _independence(run: _Run) -> Check:
    name = "writer independence: review_story excludes the writer's provider and maker"
    env = run.env
    config = env.config
    if run.outcomes.get(("write_story", "normal")) is None:
        # The normal write_story case did not run or raised: write once more.
        if not run.usable("write_story")[0]:
            return Check(name, "BLOCKED", "no usable write_story slot to write the draft")
        spec = env.jobs["write_story"]
        assert spec.values is not None
        try:
            values = spec.values(**load_inputs(env.fixtures_dir, "write_story"))
            mark = len(run.gate.recorded)
            written = run.router.run("write_story", values, deadline=run.deadline)
            run.count_real(mark, [])
        except Exception as exc:
            return Check(name, "FAIL", f"write_story failed first: {type(exc).__name__}")
    else:
        written = run.outcomes[("write_story", "normal")]
    draft: BaseModel = written.output
    dumped = draft.model_dump(mode="json")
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
    mark = len(run.gate.recorded)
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
        row["trace"] = run.trace(mark, [])
        detail = f"{type(exc).__name__}: {env.sanitizer.text(str(exc))[:300]}"
        return Check(name, "FAIL", detail, row)
    run.count_real(mark, [])
    row.update(
        trace=run.trace(mark, []),
        reviewer_slot=reviewed.slot,
        reviewer_provider=reviewed.provider,
        reviewer_maker=reviewed.maker,
    )
    same_provider = reviewed.provider.casefold() == written.provider.casefold()
    same_maker = reviewed.maker.casefold() == written.maker.casefold()
    detail = f"writer {written.slot} ({written.maker}), reviewer {reviewed.slot} ({reviewed.maker})"
    if same_provider or same_maker:
        return Check(name, "FAIL", f"not independent: {detail}", row)
    return Check(name, "PASS", detail, row)


def run_chains_stage(
    env: SmokeEnv,
    providers: ProviderSet,
    *,
    only: str | None = None,
    deadline: datetime | None = None,
) -> StageReport:
    started = env.monotonic()
    report = StageReport("chains", 0.0)
    wrappers = {name: ForcedFailureProvider(p) for name, p in providers.providers.items()}
    gate = InMemoryGate()
    router = Router(
        env.config.providers,
        ProviderSet(dict(wrappers), providers.unavailable),
        env.jobs,
        gate=gate,
        clock=env.clock,
        monotonic=env.monotonic,
        sleep=env.sleep,
        log=env.log,
        backoff_s=(),
    )
    run = _Run(env, router, gate, wrappers, providers, deadline)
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
        check = _independence(run)
        report.checks.append(check)
        rows.append(check.data)
    report.seconds = env.monotonic() - started
    report.data["cases"] = rows
    return report
