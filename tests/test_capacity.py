"""Capacity check: the real config carries a full edition at the measured limits (FR-AI-06)."""

from typing import Any

import pytest

from pipeline.ai.capacity import (
    JobNeed,
    Pool,
    edition_needs,
    edition_pools,
    pacing,
    place,
    pool_for,
    steward_result,
)
from pipeline.config import ProvidersConfig, load_config


def _fake_providers() -> ProvidersConfig:
    def model(maker: str, limits: dict[str, Any], kind: str = "requests") -> dict[str, Any]:
        return {"name": "m", "maker": maker, "limit_kind": kind, "limits": limits}

    def provider(name: str) -> dict[str, Any]:
        return {
            "base_url": f"https://{name}.example/v1",
            "secrets": ["GEMINI_API_KEY"],
            "resets_at": {"time": "00:00", "tz": "UTC"},
            "edition_share": 0.5,
        }

    data: dict[str, Any] = {
        "providers": {"gemini": provider("g"), "groq": provider("q")},
        "models": {
            "gemini/a": model("google", {"rpm": 10, "rpd": 20, "tpm": None, "tpd": None}),
            "gemini/b": model("google", {"rpm": 10, "rpd": 100, "tpm": 1000, "tpd": None}),
            "groq/c": model(
                "openai", {"rpm": 5, "rpd": 1000, "tpm": 500, "tpd": 1000}, kind="tokens"
            ),
        },
        "chains": {
            job: ["gemini/a", "gemini/b", "groq/c"]
            for job in (
                "gate_unsure",
                "group_confirm",
                "extract_facts",
                "new_facts",
                "section_tiebreak",
                "write_story",
                "review_story",
                "judge_source",
            )
        },
    }
    return ProvidersConfig.model_validate(data)


def test_pool_is_limit_times_share_times_safety() -> None:
    providers = _fake_providers()
    pools = edition_pools(providers, 0.8)
    assert pools["gemini/a"] == Pool(calls=8.0, tokens=float("inf"))  # 20 x 0.5 x 0.8
    assert pools["groq/c"] == Pool(calls=400.0, tokens=400.0)


def test_neuron_only_models_count_as_zero() -> None:
    providers = load_config().providers
    assert pool_for(providers, "workers_ai/main", 0.5, 0.85) == Pool(0.0, 0.0)


def test_jobs_share_one_pool_and_spill_down_the_chain() -> None:
    providers = _fake_providers()
    chain = ("gemini/a", "gemini/b")
    needs = [JobNeed("one", chain, 6, 600, 1), JobNeed("two", chain, 6, 600, 1)]
    results, left = place(providers, needs, edition_pools(providers, 1.0))
    # a holds 10 calls: job one takes 6, job two takes the last 4 and spills 2 to b.
    assert results[0].per_model == {"gemini/a": 6}
    assert results[1].per_model == {"gemini/a": 4, "gemini/b": 2}
    assert all(r.fits for r in results)
    assert left["gemini/a"].calls == 0


def test_a_token_limited_pool_places_only_whole_calls() -> None:
    providers = _fake_providers()
    need = JobNeed("small", ("groq/c",), 10, 10_000, 1)  # 1,000 tokens a call; pool 500 tokens
    (result,), _ = place(providers, [need], edition_pools(providers, 1.0))
    assert result.placed_calls == 0
    assert not result.fits
    assert result.short_calls == 10


def test_shortfall_is_reported_not_hidden() -> None:
    providers = _fake_providers()
    need = JobNeed("big", ("gemini/a",), 50, 0, 1)
    (result,), _ = place(providers, [need], edition_pools(providers, 1.0))
    assert (result.placed_calls, result.short_calls, result.fits) == (10, 40, False)


def test_excluded_makers_are_skipped() -> None:
    providers = _fake_providers()
    need = JobNeed("review", ("gemini/a", "groq/c"), 3, 30, 1, frozenset({"google"}))
    (result,), _ = place(providers, [need], edition_pools(providers, 1.0))
    assert result.per_model == {"groq/c": 3}


def test_pacing_sums_chain_limits_and_ignores_missing_ones() -> None:
    providers = _fake_providers()
    need = JobNeed("job", ("gemini/a", "gemini/b", "groq/c"), 50, 15_000, 10)
    got = pacing(providers, need)
    assert got.minutes_for_calls == pytest.approx(50 / 25)
    assert got.minutes_for_tokens == pytest.approx(15_000 / 1500)  # a has no tpm: adds nothing
    unlimited = pacing(providers, JobNeed("job", ("gemini/a",), 0, 10, 1, frozenset({"google"})))
    assert (unlimited.minutes_for_calls, unlimited.minutes_for_tokens) == (0.0, 0.0)


# ---- the real config --------------------------------------------------------------------------


def test_every_edition_job_fits_the_measured_limits() -> None:
    config = load_config()
    safety = config.budget.ladder.safety_factor
    providers = config.providers
    assert all(provider.edition_share == 0.9 for provider in providers.providers.values())
    needs = edition_needs(providers, config.budget)
    results, _ = place(providers, needs, edition_pools(providers, safety))
    for result in results:
        assert result.fits, f"{result.job} is short by {result.short_calls} calls"
        assert result.placed_tokens >= result.need_tokens - 1


def test_every_job_is_paced_inside_its_step_budget() -> None:
    config = load_config()
    providers = config.providers
    for need in edition_needs(providers, config.budget):
        assert need.minutes is not None
        got = pacing(providers, need)
        assert got.minutes_for_calls <= need.minutes, need.job
        assert got.minutes_for_tokens <= need.minutes, need.job


def test_the_weekly_steward_fits_what_sundays_build_leaves() -> None:
    config = load_config()
    safety = config.budget.ladder.safety_factor
    providers = config.providers
    results, _ = place(
        providers, edition_needs(providers, config.budget), edition_pools(providers, safety)
    )
    steward = steward_result(providers, config.budget, results, safety)
    assert steward.fits, f"judge_source is short by {steward.short_calls} calls"


def test_steward_uses_the_single_build_remainder() -> None:
    providers = _fake_providers()
    config = load_config()
    chain = ("gemini/a",)
    need = JobNeed("write_story", chain, 10, 0, 1)  # one edition at its 0.5 share of 20
    results, _ = place(providers, [need], edition_pools(providers, 1.0))
    assert results[0].fits
    budget = config.budget.model_copy(
        update={"steward_weekly": config.budget.job_estimates.gate_unsure}
    )
    steward = steward_result(
        providers.model_copy(
            update={"chains": providers.chains.model_copy(update={"judge_source": ["gemini/a"]})}
        ),
        budget,
        results,
        1.0,
    )
    assert steward.fits
    assert steward.per_model == {"gemini/a": budget.steward_weekly.calls}


def test_steward_is_short_when_sundays_build_uses_the_whole_pool() -> None:
    providers = _fake_providers()
    providers.chains.judge_source[:] = ["gemini/a"]
    config = load_config()
    need = JobNeed("write_story", ("gemini/a",), 20, 0, 1)
    results, _ = place(providers, [need], {"gemini/a": Pool(20, float("inf"))})

    assert results[0].fits
    steward = steward_result(providers, config.budget, results, 1.0)
    assert not steward.fits
    assert steward.placed_calls == 0
