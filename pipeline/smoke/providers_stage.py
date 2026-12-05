"""Stage `providers`: every named model slot answers one real job (T-M2-20, FR-AI-01).

For each slot in `providers.yaml` whose model has a name and whose provider's secrets are set,
one job whose chain holds the slot is run through the real output path (`run_prompt`, with its
one repair call): the job's real prompt, filled from `fixtures/ai/<job>/input.json` by the job's
`values` helper, one provider call, then decoding and the full-schema check. The slot is tested
on its own here even when a later stage's chain test also reaches it.

A report row has: slot, provider, model, job, status, error class, whether a repair was needed,
tokens, latency and the decoded output (AI text from synthetic input).
"""

from collections.abc import Mapping
from datetime import datetime

from pydantic import BaseModel

from pipeline.ai.base import InvalidOutput, Provider
from pipeline.ai.output import run_prompt, sum_usage, usages_of
from pipeline.ai.providers import ProviderSet
from pipeline.errors import SinceWhenError
from pipeline.smoke.common import SmokeEnv, availability, chain_of, job_names, load_inputs
from pipeline.smoke.report import Check, StageReport

__all__ = ["pick_job", "run_providers_stage"]


def pick_job(env: SmokeEnv, slot: str) -> str | None:
    """The job to test `slot` with: one it comes first in, else the first job it serves."""
    serving = [job for job in job_names() if slot in chain_of(env.config, job)]
    first = [job for job in serving if chain_of(env.config, job)[0] == slot]
    candidates = first or serving
    return candidates[0] if candidates else None


def _error(exc: BaseException, env: SmokeEnv) -> str:
    return f"{type(exc).__name__}: {env.sanitizer.text(str(exc))[:300]}"


def run_providers_stage(
    env: SmokeEnv,
    providers: ProviderSet,
    *,
    only: str | None = None,
    deadline: datetime | None = None,
) -> StageReport:
    started = env.monotonic()
    report = StageReport("providers", 0.0)
    rows: list[dict[str, object]] = []
    for slot, model in env.config.providers.models.items():
        if only is not None and slot != only:
            continue
        row: dict[str, object] = {"slot": slot, "provider": slot.split("/", 1)[0]}
        rows.append(row)
        name = f"slot {slot}"
        row["model"] = model.name
        reason = availability(env.config, env.environ, slot)
        provider_name = slot.split("/", 1)[0]
        if reason is not None or provider_name not in providers.providers:
            detail = reason or providers.unavailable.get(provider_name, "provider unavailable")
            row.update(status="SKIPPED", error=detail)
            report.checks.append(Check(name, "SKIPPED", detail, dict(row)))
            continue
        job = pick_job(env, slot)
        if job is None:
            detail = "the slot is in no chain, so no job can test it"
            row.update(status="SKIPPED", error=detail)
            report.checks.append(Check(name, "SKIPPED", detail, dict(row)))
            continue
        row["job"] = job
        if deadline is not None and env.clock.now() >= deadline:
            detail = "stage time budget used up before this slot was tried"
            row.update(status="BLOCKED", error=detail)
            report.checks.append(Check(name, "BLOCKED", detail, dict(row)))
            continue
        report.checks.append(_test_slot(env, providers.providers[provider_name], slot, job, row))
    report.seconds = env.monotonic() - started
    report.data["slots"] = rows
    return report


def _test_slot(
    env: SmokeEnv, provider: Provider, slot: str, job: str, row: dict[str, object]
) -> Check:
    spec = env.jobs[job]
    model = env.config.providers.models[slot]
    assert model.name is not None
    name = f"slot {slot}"
    if spec.values is None:
        row.update(status="FAIL", error="ConfigError: job has no values helper")
        return Check(name, "FAIL", "job has no values helper", dict(row))
    started = env.monotonic()
    calls = 0
    tokens_in = tokens_out = 0
    try:
        values: Mapping[str, str] = spec.values(**load_inputs(env.fixtures_dir, job))
        run = run_prompt(
            provider,
            model.name,
            spec.prompt,
            values,
            wire_schema=spec.wire_schema,
            full_schema=spec.full_schema,
            decode=spec.decode,
        )
    except Exception as exc:
        latency = int((env.monotonic() - started) * 1000)
        repaired = isinstance(exc, InvalidOutput) and "after one repair" in exc.message
        if isinstance(exc, InvalidOutput):
            calls = 2
            used = exc.usage
            tokens_in, tokens_out = used.input_tokens, used.output_tokens
        elif isinstance(exc, SinceWhenError):
            spent = sum_usage(usages_of(exc))
            calls = len(usages_of(exc)) + 1
            tokens_in, tokens_out = spent.input_tokens, spent.output_tokens
        else:
            calls = 1
        env.tally.add(slot, calls=calls, input_tokens=tokens_in, output_tokens=tokens_out)
        error = _error(exc, env)
        row.update(
            status="FAIL",
            error_class=type(exc).__name__,
            error=error,
            repaired=repaired,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            latency_ms=latency,
            calls=calls,
        )
        return Check(name, "FAIL", f"job {job}: {error}", dict(row))
    latency = int((env.monotonic() - started) * 1000)
    used = run.usage
    env.tally.add(
        slot,
        calls=len(run.usages),
        input_tokens=used.input_tokens,
        output_tokens=used.output_tokens,
    )
    output: BaseModel = run.output
    row.update(
        status="PASS",
        error_class=None,
        repaired=run.repaired,
        input_tokens=used.input_tokens,
        output_tokens=used.output_tokens,
        latency_ms=latency,
        calls=len(run.usages),
        output=output.model_dump(mode="json", by_alias=True),
    )
    detail = f"job {job}, {latency} ms, {used.input_tokens}+{used.output_tokens} tokens"
    if run.repaired:
        detail += ", needed the repair call"
    return Check(name, "PASS", detail, {k: v for k, v in row.items() if k != "output"})
