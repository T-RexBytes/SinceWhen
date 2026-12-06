"""Choose an edition's writing and review quality within its quota (TRD §6.6)."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from math import ceil

from pipeline.agents.a6_editor import Layout
from pipeline.ai.capacity import Pool, edition_needs, place
from pipeline.ai.ledger import QuotaLedgerGate
from pipeline.config import Config, JobEstimate
from pipeline.schemas import RunLog
from pipeline.schemas.common import QualityLevel

_HISTORY_SIZE = 7  # Run Logs, TRD §6.6


@dataclass(frozen=True, slots=True)
class _Average:
    calls: float  # per logged edition
    tokens_per_call: float


def _average(samples: Iterable[tuple[int, int]]) -> _Average | None:
    measured = [(calls, tokens) for calls, tokens in samples if calls > 0 and tokens > 0]
    if not measured:
        return None
    calls = sum(calls for calls, _ in measured)
    return _Average(calls / len(measured), sum(tokens for _, tokens in measured) / calls)


def _default(estimate: JobEstimate) -> _Average:
    return _Average(estimate.calls, estimate.tokens / max(1, estimate.calls))


def _audit_average(logs: list[RunLog], job: str) -> _Average | None:
    # A8 can report both jobs in one step. Only its explicit job counters separate their costs.
    calls_key, tokens_key = f"{job}_calls", f"{job}_tokens"
    return _average(
        (step.counts[calls_key], step.counts[tokens_key])
        for log in logs
        for step in log.steps
        if step.block == "a8_auditor" and calls_key in step.counts and tokens_key in step.counts
    )


def select_level(
    config: Config,
    ledger: QuotaLedgerGate,
    layout: Layout,
    *,
    run_logs: Iterable[RunLog] = (),
    previous_level: QualityLevel = 0,
    processed: int = 0,
    pending_audit: int = 0,
    no_ai: bool = False,
) -> QualityLevel:
    """Estimate work after A6 or after one story using a fresh, read-only ledger snapshot.

    `processed` counts A7's completed slots in display order, including plain fallbacks.
    `pending_audit` counts completed AI drafts that still need A8. Pass the last returned
    level on each re-check to keep degradation one-way.
    """
    if no_ai or previous_level == 4:
        return 4

    budget = config.budget
    ladder = budget.ladder
    planned = [
        *((False, False) for _ in layout.trending),
        *(
            (False, rank >= ladder.short_brief_from_rank)
            for section in config.sections.sections
            for rank, _ in enumerate(layout.sections.get(section.id, ()), 1)
        ),
        *((True, False) for _ in layout.forming[: config.sections.forming_cap]),
    ]
    remaining = planned[processed:]
    audit_count = len(remaining) + pending_audit

    logs = sorted(run_logs, key=lambda log: log.started_at, reverse=True)[:_HISTORY_SIZE]
    estimates = budget.job_estimates
    write = _average(
        (step.ai.calls, step.ai.tokens)
        for log in logs
        for step in log.steps
        if step.block == "a7_writer"
    ) or _default(estimates.write_story)
    observed_review = _audit_average(logs, "review_story")
    observed_rewrite = _audit_average(logs, "rewrites")
    review = observed_review or _default(estimates.review_story)
    rewrite = observed_rewrite or _default(estimates.rewrites)
    review_baseline = write.calls if observed_review else estimates.write_story.calls
    rewrite_baseline = write.calls if observed_rewrite else estimates.write_story.calls
    review_calls = ceil(audit_count * review.calls / max(1, review_baseline))
    review_tokens = ceil(review_calls * review.tokens_per_call)
    if budget.batching.review_story and observed_review is None:
        review_calls = ceil(review_calls / budget.batching.review_drafts_per_call)
    rewrite_calls = ceil(audit_count * rewrite.calls / max(1, rewrite_baseline))
    rewrite_tokens = ceil(rewrite_calls * rewrite.tokens_per_call)

    pools, used = ledger.remaining()
    safety = ladder.safety_factor
    pools = {slot: Pool(pool.calls * safety, pool.tokens * safety) for slot, pool in pools.items()}
    caps = budget.active_caps
    write_job, review_job, *_ = edition_needs(config.providers, budget)

    for level in range(previous_level, 4):
        tokens = sum(
            max(
                1,
                write.tokens_per_call
                - ladder.card_tokens_saved * (forming and level >= 1)
                - ladder.short_brief_tokens_saved * (short and level >= 2),
            )
            for forming, short in remaining
        )
        needs = [
            replace(
                write_job,
                calls=len(remaining) + rewrite_calls,
                tokens=ceil(tokens) + rewrite_tokens,
            )
        ]
        if level < 3:
            needs.append(replace(review_job, calls=review_calls, tokens=review_tokens))
        if (
            sum(need.calls for need in needs) + used.calls > caps.max_calls
            or sum(need.tokens for need in needs) + used.tokens > caps.max_tokens
        ):
            continue
        results, _ = place(config.providers, needs, pools)
        if all(result.fits for result in results):
            return level
    return 4
