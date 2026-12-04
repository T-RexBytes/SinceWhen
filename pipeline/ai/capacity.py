"""Capacity check: does the measured config carry the planned AI use? (FR-AI-06, TRD §6.4-6.6)

Pure arithmetic over `ProvidersConfig` and `BudgetConfig`; no clock, no network. Jobs are placed
in priority order along their chains against ONE shared remaining pool per model, so a pool used
by several jobs is counted once. Models with only a neuron limit (Workers AI) are counted as
zero: neurons cannot be turned into calls or tokens, so that backup is never relied on.
"""

import math
from dataclasses import dataclass, field

from pipeline.config import BudgetConfig, ProvidersConfig, StepBudgets

INF = math.inf


@dataclass(frozen=True)
class Pool:
    """What is left of one model's daily pool, in calls and tokens (inf = no such limit)."""

    calls: float
    tokens: float


@dataclass(frozen=True)
class JobNeed:
    """One job's planned use in one edition, and the minutes its step may take."""

    job: str
    chain: tuple[str, ...]
    calls: int
    tokens: int
    minutes: int | None
    # Makers a reviewer may not use (the writer's maker, FR-AI-02): their models are skipped.
    exclude_makers: frozenset[str] = frozenset()


@dataclass(frozen=True)
class JobResult:
    job: str
    need_calls: int
    need_tokens: int
    placed_calls: int
    placed_tokens: float
    per_model: dict[str, int] = field(default_factory=dict)

    @property
    def fits(self) -> bool:
        return self.placed_calls >= self.need_calls

    @property
    def short_calls(self) -> int:
        return self.need_calls - self.placed_calls


@dataclass(frozen=True)
class Pacing:
    """Minutes needed at the chain's summed per-minute limits (0 when it has none)."""

    minutes_for_calls: float
    minutes_for_tokens: float


def _whole(value: float) -> float:
    """Round down to whole units; infinity stays infinite."""
    return value if math.isinf(value) else float(math.floor(value))


def pool_for(providers: ProvidersConfig, key: str, share: float, safety: float) -> Pool:
    """A model's pool for `share` of its daily limits, times the safety factor."""
    limits = providers.models[key].limits
    if limits.rpd is None and limits.tpd is None:
        return Pool(0.0, 0.0)  # neurons only: not counted
    calls = INF if limits.rpd is None else limits.rpd * share * safety
    tokens = INF if limits.tpd is None else limits.tpd * share * safety
    return Pool(calls, tokens)


def edition_pools(providers: ProvidersConfig, safety: float) -> dict[str, Pool]:
    """Each model's pool for one edition: daily limit x its provider's edition_share x safety."""
    shares: dict[str, float] = {
        name: provider.edition_share for name, provider in providers.providers.items()
    }
    return {
        key: pool_for(providers, key, shares[key.split("/", 1)[0]], safety)
        for key in providers.models
    }


def place(
    providers: ProvidersConfig, needs: list[JobNeed], pools: dict[str, Pool]
) -> tuple[list[JobResult], dict[str, Pool]]:
    """Place each job along its chain, in the given order, against the shared remaining pools."""
    remaining = dict(pools)
    results: list[JobResult] = []
    for need in needs:
        per_call = need.tokens / need.calls if need.calls else 0.0
        left = need.calls
        tokens_used = 0.0
        per_model: dict[str, int] = {}
        for key in need.chain:
            if left == 0:
                break
            if providers.models[key].maker in need.exclude_makers:
                continue
            pool = remaining[key]
            by_tokens = INF if per_call == 0 else _whole(pool.tokens / per_call)
            take = int(min(left, _whole(pool.calls), by_tokens))
            if take <= 0:
                continue
            used = take * per_call
            remaining[key] = Pool(pool.calls - take, pool.tokens - used)
            per_model[key] = take
            tokens_used += used
            left -= take
        results.append(
            JobResult(need.job, need.calls, need.tokens, need.calls - left, tokens_used, per_model)
        )
    return results, remaining


def pacing(providers: ProvidersConfig, need: JobNeed) -> Pacing:
    """Minutes the job needs at the summed rpm and tpm of its chain; null limits add nothing.

    A chain with no per-minute limit of a kind needs no time for that kind.
    """
    rpm = 0
    tpm = 0
    for key in need.chain:
        model = providers.models[key]
        if model.maker in need.exclude_makers:
            continue
        rpm += model.limits.rpm or 0
        tpm += model.limits.tpm or 0
    return Pacing(
        need.calls / rpm if rpm else 0.0,
        need.tokens / tpm if tpm else 0.0,
    )


def edition_needs(
    providers: ProvidersConfig, budget: BudgetConfig, steps: StepBudgets | None = None
) -> list[JobNeed]:
    """The jobs of one edition, in priority order, with the minutes of the step that runs them.

    Writing and reviewing come first (they are what readers see), then extraction, then the small
    jobs. Rewrites are extra `write_story` calls. Reviews are checked with Google models
    excluded, the worst case because the writing chain starts on Gemini.
    """
    steps = steps or budget.steps_min
    est = budget.job_estimates
    chains = providers.chains
    write = (
        est.write_story.calls + est.rewrites.calls,
        est.write_story.tokens + est.rewrites.tokens,
    )
    google = frozenset({"google"})
    return [
        JobNeed("write_story", tuple(chains.write_story), *write, steps.a7_writer),
        JobNeed(
            "review_story",
            tuple(chains.review_story),
            est.review_story.calls,
            est.review_story.tokens,
            steps.a8_auditor,
            google,
        ),
        JobNeed(
            "extract_facts",
            tuple(chains.extract_facts),
            est.extract_facts.calls,
            est.extract_facts.tokens,
            steps.a4_verifier,
        ),
        JobNeed(
            "new_facts",
            tuple(chains.new_facts),
            est.new_facts.calls,
            est.new_facts.tokens,
            steps.a5_historian,
        ),
        JobNeed(
            "group_confirm",
            tuple(chains.group_confirm),
            est.group_confirm.calls,
            est.group_confirm.tokens,
            steps.a3_grouper,
        ),
        JobNeed(
            "gate_unsure",
            tuple(chains.gate_unsure),
            est.gate_unsure.calls,
            est.gate_unsure.tokens,
            steps.a2_gatekeeper,
        ),
        JobNeed(
            "section_tiebreak",
            tuple(chains.section_tiebreak),
            est.section_tiebreak.calls,
            est.section_tiebreak.tokens,
            steps.a6_editor,
        ),
    ]


def steward_result(
    providers: ProvidersConfig,
    budget: BudgetConfig,
    edition_results: list[JobResult],
    safety: float,
) -> JobResult:
    """Place the weekly `judge_source` use on what two full editions leave of each daily pool.

    The Steward runs after the morning edition, so its pool also served the previous evening
    edition: the day's whole pool, less twice one edition's placed use.
    """
    used_calls: dict[str, int] = {}
    used_tokens: dict[str, float] = {}
    per_call_by_job = {
        r.job: (r.placed_tokens / r.placed_calls if r.placed_calls else 0.0)
        for r in edition_results
    }
    for result in edition_results:
        for key, calls in result.per_model.items():
            used_calls[key] = used_calls.get(key, 0) + calls
            used_tokens[key] = used_tokens.get(key, 0.0) + calls * per_call_by_job[result.job]
    pools: dict[str, Pool] = {}
    for key in providers.models:
        full = pool_for(providers, key, 1.0, safety)
        pools[key] = Pool(
            full.calls - 2 * used_calls.get(key, 0), full.tokens - 2 * used_tokens.get(key, 0.0)
        )
    need = JobNeed(
        "judge_source",
        tuple(providers.chains.judge_source),
        budget.steward_weekly.calls,
        budget.steward_weekly.tokens,
        None,
    )
    results, _ = place(providers, [need], pools)
    return results[0]
