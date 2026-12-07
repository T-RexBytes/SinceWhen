"""Live smoke harness (T-M2-20), run offline: fake providers, a mock network, fixture feeds.

Nothing here reaches the network (tests/conftest.py blocks sockets). The report writer's hard
rules (no secrets, prompts, headers, account-id URLs or long text in files) are tested on the
writer itself.
"""

import io
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from pydantic import BaseModel, ValidationError

from pipeline import config as config_module
from pipeline.__main__ import build_parser, main
from pipeline.ai.base import (
    OutputTruncated,
    ProviderRequestError,
    ProviderResult,
    ProviderUnavailable,
    RateLimited,
    Usage,
    parse_model_reply,
)
from pipeline.ai.jobs import build_jobs
from pipeline.ai.providers import ProviderSet, build_providers
from pipeline.ai.router import Router, RunOutcome
from pipeline.clock import FrozenClock
from pipeline.config import AiModel, Config, load_config
from pipeline.errors import ConfigError, ProviderError
from pipeline.fetch import SafeFetcher
from pipeline.local_models.fakes import FakeEmbedder, FakeEntityExtractor
from pipeline.log import Logger
from pipeline.schemas import Registry
from pipeline.smoke import collect_stage, runner
from pipeline.smoke.chains_stage import (
    GENERIC_INDEPENDENCE,
    GOOGLE_INDEPENDENCE,
    OPENAI_INDEPENDENCE,
    AttemptTap,
    ForcedFailureProvider,
    run_chains_stage,
)
from pipeline.smoke.collect_stage import (
    CollectDeps,
    LogTap,
    RaisingRouter,
    classify_reason,
    run_collect_stage,
)
from pipeline.smoke.common import SmokeEnv, availability, load_inputs
from pipeline.smoke.overrides import (
    ONLY_PATTERN,
    OPENROUTER_MODEL_PATTERN,
    apply_openrouter_model,
    check_only,
    check_openrouter_model,
)
from pipeline.smoke.providers_stage import pick_job, run_providers_stage
from pipeline.smoke.report import (
    MAX_FILE_BYTES,
    MAX_STRING,
    Check,
    Sanitizer,
    StageReport,
    UsageTally,
    audit_dir,
    is_figure,
    render_summary,
    title,
    write_stage,
    write_summary,
)
from pipeline.steward.steward import SetupResult, SourceOutcome

pytestmark = pytest.mark.usefixtures("public_dns")

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
CONFIG = load_config()
NOW = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
ENVIRON = {
    "GEMINI_API_KEY": "gem-secret-value-1111",
    "GROQ_API_KEY": "groq-secret-value-2222",
    "OPENROUTER_API_KEY": "openrouter-secret-3333",
    "CF_AI_TOKEN": "cf-token-secret-4444",
    "CF_ACCOUNT_ID": "0123456789abcdef0123456789abcdef",
}
ALL_SECRETS = list(ENVIRON.values())
JOBS = build_jobs()
GOOD = {
    spec.wire_schema.__name__: (FIXTURES / "ai" / name / "good.json").read_text(encoding="utf-8")
    for name, spec in JOBS.items()
}


class Time:
    """A fake monotonic clock; `sleep` moves it (and the wall clock)."""

    def __init__(self, clock: FrozenClock, step: float = 0.0) -> None:
        self.clock = clock
        self.t = 0.0
        self.step = step

    def monotonic(self) -> float:
        self.t += self.step
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds
        self.clock.advance(timedelta(seconds=seconds))


class ReplyProvider:
    """A provider that answers every job with its fixture reply (chosen by wire schema)."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls: list[str] = []
        self.schemas: list[str] = []
        self.fail: dict[str, Exception] = {}
        self.fail_once: dict[str, Exception] = {}
        self.bad_first: set[str] = set()
        self.always_bad: set[str] = set()
        self._seen: set[str] = set()

    def complete[T: BaseModel](
        self,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        self.calls.append(model)
        self.schemas.append(schema.__name__)
        if model in self.fail_once:
            raise self.fail_once.pop(model)
        if model in self.fail:
            raise self.fail[model]
        text = GOOD[schema.__name__]
        if model in self.always_bad or (model in self.bad_first and model not in self._seen):
            text = "not json at all"
        self._seen.add(model)
        usage = Usage(100, 20, 5)
        return ProviderResult(parse_model_reply(text, schema, usage), text, usage, self.name, model)


def provider_set(
    environ: dict[str, str] = ENVIRON, *, config: Config = CONFIG
) -> tuple[ProviderSet, dict[str, ReplyProvider]]:
    real = build_providers(config.providers, environ, httpx.Client())
    fakes = {name: ReplyProvider(name) for name in real.providers}
    return ProviderSet(dict(fakes), real.unavailable), fakes


def make_env(
    *,
    config: Config = CONFIG,
    environ: dict[str, str] = ENVIRON,
    step: float = 0.0,
) -> SmokeEnv:
    clock = FrozenClock(NOW)
    time_ = Time(clock, step)
    sanitizer = runner.make_sanitizer(config, environ)
    return SmokeEnv(
        config=config,
        environ=environ,
        clock=clock,
        sanitizer=sanitizer,
        log=Logger(clock, block="smoke", stream=io.StringIO(), redactor=sanitizer.redactor),
        jobs=JOBS,
        fixtures_dir=FIXTURES,
        monotonic=time_.monotonic,
        sleep=time_.sleep,
    )


def check_named(report: StageReport, name: str) -> Check:
    return next(c for c in report.checks if c.name == name)


def independence(report: StageReport) -> Check:
    return check_named(report, GENERIC_INDEPENDENCE)


def with_models_unnamed(config: Config, *slots: str) -> Config:
    models = dict(config.providers.models)
    for slot in slots:
        models[slot] = models[slot].model_copy(update={"name": None, "maker": None})
    return config.model_copy(
        update={"providers": config.providers.model_copy(update={"models": models})}
    )


def with_chains(config: Config, **chains: list[str]) -> Config:
    new = config.providers.chains.model_copy(update=chains)
    return config.model_copy(
        update={"providers": config.providers.model_copy(update={"chains": new})}
    )


# ---- the report writer: hard rules ----------------------------------------------------------


def test_sanitizer_removes_secret_values_and_credential_shapes() -> None:
    s = Sanitizer(ALL_SECRETS)
    out = s.text(f"failed with {ENVIRON['GROQ_API_KEY']} and Bearer abcdefghijklmnopqrstuvwxyz")
    assert ENVIRON["GROQ_API_KEY"] not in out
    assert "abcdefghijklmnop" not in out


def test_sanitizer_drops_urls_with_the_account_id() -> None:
    s = Sanitizer(["unrelated-secret-value"])
    url = "https://api.cloudflare.com/client/v4/accounts/0123456789abcdef0123456789abcdef/ai/run/x"
    out = s.text(f"error at {url} then")
    assert "accounts" not in out
    assert "[url dropped]" in out
    assert s.text("https://example.com/news/article") == "https://example.com/news/article"


@pytest.mark.parametrize(
    "key",
    ["headers", "Authorization", "prompt", "system_prompt", "raw_text", "body", "html", "content"],
)
def test_sanitizer_drops_forbidden_keys(key: str) -> None:
    out = Sanitizer().clean({key: "anything at all", "title": "kept"})
    assert out == {key: "[dropped]", "title": "kept"}


@pytest.mark.parametrize(
    "figure",
    [
        "40 billion",
        "$1.2 trillion",
        "Rs 5,000 crore",
        "12%",
        "3-5 lakh",
        "1.5bn",
        "300",
        "40 billion parameters",
    ],
)
def test_sanitizer_keeps_a_short_figure_under_raw(figure: str) -> None:
    assert Sanitizer().clean({"number": {"raw": figure, "value": 4}}) == {
        "number": {"raw": figure, "value": 4}
    }
    assert is_figure(figure)


@pytest.mark.parametrize(
    "value",
    [
        "gsk_abcdefghijklmnop1234567890",
        "Bearer abcdefghijklmnopqrstuvwxyz",
        "0123456789abcdef0123456789abcdef",
        "40 billion dollars were raised by the company in a round",
        "1234567890" * 5,
        "12345678901234567890",
        "",
        "https://user:pw@example.com/1",
    ],
)
def test_sanitizer_still_drops_anything_but_a_figure_under_raw(value: str) -> None:
    assert Sanitizer().clean({"raw": value}) == {"raw": "[dropped]"}


def test_sanitizer_raw_figure_exception_is_only_for_the_key_raw_and_strings() -> None:
    s = Sanitizer()
    assert s.clean({"raw_text": "40 billion"}) == {"raw_text": "[dropped]"}
    assert s.clean({"body": "40 billion"}) == {"body": "[dropped]"}
    assert s.clean({"raw": 40}) == {"raw": "[dropped]"}
    assert s.clean({"raw": ["40 billion"]}) == {"raw": "[dropped]"}
    # A figure that is also a registered secret value is still scrubbed.
    assert Sanitizer(["987654321"]).clean({"raw": "987654321"}) == {"raw": "[redacted]"}


def test_sanitizer_keeps_token_counts_and_edition_keys() -> None:
    data = {"input_tokens": 5, "output_tokens": 7, "key": "2026-12-04-daily", "text": "fact"}
    assert Sanitizer().clean(data) == data


def test_sanitizer_cuts_long_strings_and_lists() -> None:
    s = Sanitizer(max_items=5)
    long = "article words " * 500
    out = s.clean({"title": long, "ids": list(range(20)), "nested": {str(i): i for i in range(9)}})
    assert isinstance(out, dict)
    assert isinstance(out["title"], str)
    assert len(out["title"]) < MAX_STRING + 40
    assert out["title"].endswith("chars]")
    assert isinstance(out["ids"], list)
    assert len(out["ids"]) == 6
    assert isinstance(out["nested"], dict)
    assert len(out["nested"]) == 6


def test_sanitizer_handles_odd_values() -> None:
    s = Sanitizer()
    assert s.clean(float("nan")) == "nan"
    assert s.clean({1, 2}) == [1, 2]
    assert isinstance(s.clean(object()), str)
    deep: dict[str, Any] = {}
    cursor = deep
    for _ in range(20):
        cursor["a"] = {}
        cursor = cursor["a"]
    assert "[...]" in json.dumps(s.clean(deep))


def test_title_is_one_line_and_at_most_280_characters() -> None:
    assert title("a\n  b") == "a b"
    assert len(title("word " * 200)) == 280


def test_write_stage_cleans_everything_it_writes(tmp_path: Path) -> None:
    s = Sanitizer(ALL_SECRETS)
    leak = ENVIRON["GEMINI_API_KEY"]
    report = StageReport("providers", 1.5)
    report.checks.append(Check(f"slot {leak}", "FAIL", f"boom {leak}", {"headers": {"x": leak}}))
    report.data["body"] = "full article text " * 100
    report.data["story"] = "long " * 1000
    report.notes = [f"note {leak}"]
    paths = write_stage(tmp_path, report, s)
    assert [p.name for p in paths] == ["report.json", "report.md"]
    for path in paths:
        assert leak not in path.read_text(encoding="utf-8")
    data = json.loads(paths[0].read_text(encoding="utf-8"))
    assert data["data"]["body"] == "[dropped]"
    assert len(data["data"]["story"]) < MAX_STRING + 40
    assert data["checks"][0]["data"]["headers"] == "[dropped]"


def test_write_stage_caps_the_file_size(tmp_path: Path) -> None:
    s = Sanitizer(max_string=MAX_STRING, max_items=10_000)
    report = StageReport("collect", 1.0)
    report.data["rows"] = [{"id": f"id{i}", "title": "t" * 900} for i in range(2000)]
    report.notes = ["line " + "x" * 200 for _ in range(5000)]
    paths = write_stage(tmp_path, report, s)
    for path in paths:
        assert path.stat().st_size <= MAX_FILE_BYTES
    json.loads(paths[0].read_text(encoding="utf-8"))
    assert "cut" in paths[1].read_text(encoding="utf-8")


def test_write_stage_json_still_fits_when_the_checks_alone_are_large(tmp_path: Path) -> None:
    s = Sanitizer(max_string=MAX_STRING, max_items=10_000)
    report = StageReport("collect", 1.0)
    report.checks = [Check(f"c{i}", "PASS", "d" * 900, {"x": "y" * 900}) for i in range(600)]
    paths = write_stage(tmp_path, report, s)
    assert paths[0].stat().st_size <= MAX_FILE_BYTES
    json.loads(paths[0].read_text(encoding="utf-8"))


def test_audit_removes_a_file_that_holds_a_secret(tmp_path: Path) -> None:
    (tmp_path / "ok.md").write_text("fine", encoding="utf-8")
    (tmp_path / "bad.md").write_text(f"oops {ENVIRON['GROQ_API_KEY']}", encoding="utf-8")
    (tmp_path / "url.md").write_text(
        "https://api.cloudflare.com/client/v4/accounts/0123456789abcdef0123456789abcdef/ai",
        encoding="utf-8",
    )
    env_file = tmp_path / ".env"
    env_file.write_text(f"KEY={ENVIRON['GROQ_API_KEY']}", encoding="utf-8")
    mine = [tmp_path / n for n in ("ok.md", "bad.md", "url.md")]
    bad = audit_dir(mine, ALL_SECRETS)
    assert sorted(p.name for p in bad) == ["bad.md", "url.md"]
    # Only the files this run wrote are audited: a neighbouring file is never touched.
    assert ENVIRON["GROQ_API_KEY"] in env_file.read_text(encoding="utf-8")
    assert ENVIRON["GROQ_API_KEY"] not in (tmp_path / "bad.md").read_text(encoding="utf-8")
    assert (tmp_path / "ok.md").read_text(encoding="utf-8") == "fine"


def test_summary_shows_statuses_usage_and_share() -> None:
    tally = UsageTally()
    tally.add("groq/gpt-oss-20b", calls=10, input_tokens=1500, output_tokens=500)
    tally.add("workers_ai/main", calls=1, input_tokens=100, output_tokens=10)
    tally.add("custom/unknown", calls=1, input_tokens=1, output_tokens=1)
    r = StageReport("providers", 1.0)
    r.checks = [
        Check("a", "PASS"),
        Check("b", "BLOCKED", "no key | here"),
        Check("c", "SKIPPED", "x"),
    ]
    text = render_summary([r], tally, CONFIG.providers)
    assert "Overall: **FAIL**" in text
    assert "| providers | b | BLOCKED | no key \\| here |" in text
    assert "AI calls in this run: **12**, tokens: **2112**" in text
    assert "groq/gpt-oss-20b | 10 |" in text
    assert "1.0%" in text  # 10 of 1000 requests a day
    assert "neurons (not measured)" in text


def test_stage_report_passes_only_when_every_check_passed() -> None:
    assert not StageReport("x", 0).passed
    r = StageReport("x", 0, [Check("a", "PASS")])
    assert r.passed
    r.checks.append(Check("b", "SKIPPED"))
    assert not r.passed


# ---- stage: providers -----------------------------------------------------------------------


def test_providers_stage_tests_every_slot_once_and_passes() -> None:
    env = make_env()
    providers, fakes = provider_set()
    report = run_providers_stage(env, providers, deadline=env.stage_deadline("providers"))
    assert report.passed
    assert len(report.checks) == len(CONFIG.providers.models)
    calls = [m for f in fakes.values() for m in f.calls]
    assert sorted(calls) == sorted(m.name for m in CONFIG.providers.models.values() if m.name)
    rows = report.data["slots"]
    assert isinstance(rows, list)
    row = next(r for r in rows if r["slot"] == "groq/gpt-oss-120b")
    assert row["status"] == "PASS"
    assert row["job"] == "new_facts"
    assert row["repaired"] is False
    assert row["input_tokens"] == 100
    assert row["output"]
    assert env.tally.total_calls == len(calls)
    assert env.tally.by_slot["groq/gpt-oss-120b"].output_tokens == 20


def test_providers_stage_picks_the_job_a_slot_leads() -> None:
    env = make_env()
    assert pick_job(env, "gemini/flash") == "write_story"
    # Gemma now leads no chain (judge_source starts on flash-lite-2): the first job it serves.
    assert pick_job(env, "gemini/gemma") == "gate_unsure"
    assert pick_job(env, "groq/qwen") == "gate_unsure"
    assert pick_job(env, "openrouter/main") == "extract_facts"
    other = with_chains(CONFIG, judge_source=["gemini/gemma", "gemini/flash-lite"])
    assert pick_job(make_env(config=other), "gemini/gemma") == "judge_source"


def test_providers_stage_reports_a_failing_slot_with_its_error_class() -> None:
    env = make_env()
    providers, fakes = provider_set()
    fakes["groq"].fail["openai/gpt-oss-20b"] = ProviderUnavailable("server error")
    report = run_providers_stage(env, providers)
    check = check_named(report, "slot groq/gpt-oss-20b")
    assert check.status == "FAIL"
    assert check.data["error_class"] == "ProviderUnavailable"
    assert not report.passed
    assert env.tally.by_slot["groq/gpt-oss-20b"].calls == 1


def test_providers_stage_counts_the_repair_call() -> None:
    env = make_env()
    providers, fakes = provider_set()
    fakes["groq"].bad_first.add("openai/gpt-oss-20b")
    report = run_providers_stage(env, providers, only="groq/gpt-oss-20b")
    check = report.checks[0]
    assert check.status == "PASS"
    assert check.data["repaired"] is True
    assert "repair" in check.detail
    assert env.tally.by_slot["groq/gpt-oss-20b"].calls == 2


def test_providers_stage_fails_when_the_output_stays_invalid() -> None:
    env = make_env()
    providers, fakes = provider_set()
    fakes["groq"].always_bad.add("openai/gpt-oss-20b")
    report = run_providers_stage(env, providers, only="groq/gpt-oss-20b")
    check = report.checks[0]
    assert check.status == "FAIL"
    assert check.data["error_class"] == "InvalidOutput"
    assert check.data["repaired"] is True
    assert env.tally.by_slot["groq/gpt-oss-20b"].calls == 2


def test_providers_stage_reports_a_slot_that_raises_something_unexpected() -> None:
    env = make_env()
    providers, fakes = provider_set()
    fakes["groq"].fail["openai/gpt-oss-20b"] = RuntimeError("bug " + ENVIRON["GROQ_API_KEY"])
    report = run_providers_stage(env, providers, only="groq/gpt-oss-20b")
    check = report.checks[0]
    assert check.status == "FAIL"
    assert check.data["error_class"] == "RuntimeError"
    assert ENVIRON["GROQ_API_KEY"] not in json.dumps(check.data)
    assert ENVIRON["GROQ_API_KEY"] not in check.detail


def test_providers_stage_skips_a_slot_whose_secret_is_missing() -> None:
    environ = {k: v for k, v in ENVIRON.items() if k != "GROQ_API_KEY"}
    env = make_env(environ=environ)
    providers, fakes = provider_set(environ)
    report = run_providers_stage(env, providers)
    groq = [c for c in report.checks if c.name.startswith("slot groq/")]
    assert len(groq) == 3
    assert all(c.status == "SKIPPED" and "GROQ_API_KEY" in c.detail for c in groq)
    assert "groq" not in fakes
    assert not report.passed


def test_providers_stage_skips_a_slot_without_a_model_name() -> None:
    cfg = with_models_unnamed(CONFIG, "gemini/gemma")
    env = make_env(config=cfg)
    providers, _ = provider_set(config=cfg)
    report = run_providers_stage(env, providers, only="gemini/gemma")
    assert report.checks[0].status == "SKIPPED"
    assert "model not chosen" in report.checks[0].detail
    assert availability(cfg, ENVIRON, "gemini/gemma") is not None


def test_providers_stage_skips_a_slot_that_is_in_no_chain() -> None:
    only_groq = ["groq/gpt-oss-20b"]
    cfg = with_chains(
        CONFIG,
        gate_unsure=only_groq,
        group_confirm=only_groq,
        section_tiebreak=only_groq,
        extract_facts=only_groq,
        new_facts=only_groq,
        judge_source=only_groq,
        write_story=only_groq,
        review_story=only_groq,
    )
    env = make_env(config=cfg)
    providers, _ = provider_set(config=cfg)
    report = run_providers_stage(env, providers, only="workers_ai/main")
    assert report.checks[0].status == "SKIPPED"
    assert "no chain" in report.checks[0].detail


def test_providers_stage_blocks_slots_after_the_time_budget() -> None:
    env = make_env()
    providers, fakes = provider_set()
    report = run_providers_stage(env, providers, deadline=NOW - timedelta(seconds=1))
    assert all(c.status == "BLOCKED" for c in report.checks)
    assert all(not f.calls for f in fakes.values())


# ---- stage: chains --------------------------------------------------------------------------


def test_forced_failure_makes_no_http_call() -> None:
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    real = build_providers(CONFIG.providers, ENVIRON, client)
    wrapper = ForcedFailureProvider(real.providers["groq"])
    wrapper.failing.add("openai/gpt-oss-20b")
    spec = JOBS["gate_unsure"]
    with pytest.raises(ProviderUnavailable, match="forced failure"):
        wrapper.complete("openai/gpt-oss-20b", "s", "u", spec.wire_schema, 0.0, 100)
    assert hits == []
    assert wrapper.forced_calls == 1
    # A model that is not forced does reach the (mock) network.
    with pytest.raises(ProviderUnavailable):
        wrapper.complete("openai/gpt-oss-120b", "s", "u", spec.wire_schema, 0.0, 100)
    assert len(hits) == 1


def test_chains_stage_every_job_survives_one_and_two_failures() -> None:
    env = make_env()
    providers, fakes = provider_set()
    report = run_chains_stage(env, providers, deadline=env.stage_deadline("chains"))
    assert report.passed, [(c.name, c.detail) for c in report.checks if c.status != "PASS"]
    assert len(report.checks) == 8 * 3 + 3
    for job in ("write_story", "extract_facts", "review_story", "gate_unsure"):
        chain = getattr(CONFIG.providers.chains, job)
        cases = {c.data["case"]: c.data for c in report.checks if c.data.get("job") == job}
        assert cases["normal"]["served_slot"] == chain[0]
        assert cases["first slot forced to fail"]["served_slot"] == chain[1]
        assert cases["first two slots forced to fail"]["served_slot"] == chain[2]
        assert cases["first two slots forced to fail"]["fallbacks"] == 2
        assert cases["first slot forced to fail"]["forced_attempts"] == 1
    # Only real calls are tallied; a forced failure reached no provider.
    assert env.tally.total_calls == sum(len(f.calls) for f in fakes.values())
    # The writer of the normal case is reused; the OpenAI-maker writer and each review are extra.
    assert env.tally.total_calls == 8 * 3 + 3


def test_chains_stage_independence_uses_a_different_provider_and_maker() -> None:
    env = make_env()
    providers, _ = provider_set()
    check = independence(run_chains_stage(env, providers))
    assert check.status == "PASS"
    assert check.data["writer_provider"] != check.data["reviewer_provider"]
    assert check.data["writer_maker"] != check.data["reviewer_maker"]


def test_chains_stage_google_writer_gets_a_reviewer_that_is_neither_gemini_nor_google() -> None:
    env = make_env()
    providers, _ = provider_set()
    report = run_chains_stage(env, providers)
    check = check_named(report, GOOGLE_INDEPENDENCE)
    assert check.status == "PASS", check.detail
    assert check.data["writer_provider"] == "gemini"
    assert check.data["writer_maker"] == "google"
    assert check.data["reviewer_provider"] != "gemini"
    assert check.data["reviewer_maker"] != "google"


def test_chains_stage_openai_writer_on_groq_gets_a_reviewer_of_another_maker() -> None:
    env = make_env(step=1.0)  # calls take time, so one minute's tokens do not cover them all
    providers, fakes = provider_set()
    report = run_chains_stage(env, providers)
    check = check_named(report, OPENAI_INDEPENDENCE)
    assert check.status == "PASS", check.detail
    assert check.data["writer_slot"] == "groq/gpt-oss-120b"
    assert check.data["writer_maker"] == "openai"
    assert check.data["reviewer_maker"] != "openai"
    assert check.data["reviewer_provider"] != "groq"
    # The slots before the writer were forced to fail, so that model wrote.
    writer_attempts = check.data["writer_attempts"]
    assert isinstance(writer_attempts, list)
    assert [a["slot"] for a in writer_attempts][-1] == "groq/gpt-oss-120b"
    assert all(a["forced"] for a in writer_attempts[:-1])
    assert fakes["groq"].calls


def test_chains_stage_writer_cases_are_blocked_when_the_writer_cannot_be_used() -> None:
    environ = {"GEMINI_API_KEY": ENVIRON["GEMINI_API_KEY"]}
    env = make_env(environ=environ)
    providers, _ = provider_set(environ)
    report = run_chains_stage(env, providers)
    openai = check_named(report, OPENAI_INDEPENDENCE)
    assert openai.status == "BLOCKED"
    assert "GROQ_API_KEY" in openai.detail
    assert check_named(report, GOOGLE_INDEPENDENCE).status in ("BLOCKED", "PASS")


def test_chains_stage_openai_writer_on_openrouter_counts_as_the_same_maker() -> None:
    # An OpenAI model hosted on another provider is excluded as a reviewer too.
    cfg = CONFIG
    models = dict(cfg.providers.models)
    models["openrouter/main"] = models["openrouter/main"].model_copy(update={"maker": "openai"})
    cfg = cfg.model_copy(update={"providers": cfg.providers.model_copy(update={"models": models})})
    env = make_env(step=1.0, config=cfg)
    providers, _ = provider_set(config=cfg)
    report = run_chains_stage(env, providers)
    check = check_named(report, OPENAI_INDEPENDENCE)
    assert check.status == "PASS", check.detail
    assert check.data["reviewer_slot"] != "openrouter/main"
    assert check.data["reviewer_maker"] != "openai"


def test_chains_stage_blocks_a_case_that_has_no_slot_to_fall_back_to() -> None:
    environ = {"GROQ_API_KEY": ENVIRON["GROQ_API_KEY"]}
    env = make_env(environ=environ)
    providers, _ = provider_set(environ)
    report = run_chains_stage(env, providers)
    blocked = check_named(report, "extract_facts: first slot forced to fail")
    assert blocked.status == "BLOCKED"
    assert "GEMINI_API_KEY" in blocked.detail
    assert "needs 2 usable slots, has 1" in blocked.detail
    assert check_named(report, "extract_facts: normal").status == "PASS"
    assert independence(report).status == "BLOCKED"
    assert not report.passed


def test_chains_stage_skips_slots_without_a_model_name() -> None:
    cfg = with_models_unnamed(CONFIG, "groq/gpt-oss-120b")
    env = make_env(config=cfg)
    providers, _ = provider_set(config=cfg)
    report = run_chains_stage(env, providers)
    assert check_named(report, "new_facts: normal").data["expected_slot"] == "groq/qwen"
    third = check_named(report, "new_facts: first two slots forced to fail")
    assert third.data["expected_slot"] == "workers_ai/main"
    assert third.status == "PASS"


def test_chains_stage_fails_when_a_different_slot_serves() -> None:
    env = make_env()
    providers, fakes = provider_set()
    fakes["groq"].fail["openai/gpt-oss-20b"] = ProviderRequestError("bad request")
    report = run_chains_stage(env, providers, only="groq/gpt-oss-20b")
    check = check_named(report, "gate_unsure: normal")
    assert check.status == "FAIL"
    # The second slot of the real gate_unsure chain serves once the first one fails.
    second = CONFIG.providers.chains.gate_unsure[1]
    assert f"served by {second}, expected groq/gpt-oss-20b" in check.detail


def test_chains_stage_fails_when_the_whole_chain_fails() -> None:
    env = make_env()
    providers, fakes = provider_set()
    for fake in fakes.values():
        for model in CONFIG.providers.models.values():
            if model.name:
                fake.fail[model.name] = ProviderRequestError("down")
    report = run_chains_stage(env, providers, only="gemini/gemma")
    check = check_named(report, "gate_unsure: normal")
    assert check.status == "FAIL"
    assert check.data["error_class"] == "ProviderError"
    assert check.data["served_slot"] is None


def test_chains_stage_independence_fails_if_the_reviewer_is_not_independent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = make_env()
    providers, _ = provider_set()
    original = Router.run

    def run(self: Router, job: str, vars: Any, **kwargs: Any) -> RunOutcome:
        outcome = original(self, job, vars, **kwargs)
        if job == "review_story" and kwargs.get("exclude_providers"):
            writer = next(iter(kwargs["exclude_providers"]))
            return RunOutcome(
                outcome.output,
                job,
                writer,
                outcome.slot,
                outcome.model,
                outcome.maker,
                outcome.usages,
            )
        return outcome

    monkeypatch.setattr(Router, "run", run)
    check = independence(run_chains_stage(env, providers))
    assert check.status == "FAIL"
    assert "not independent" in check.detail


def test_chains_stage_independence_reports_a_reviewer_error() -> None:
    env = make_env()
    providers, fakes = provider_set()
    for slot in ("groq/gpt-oss-120b", "groq/qwen", "workers_ai/main", "openrouter/main"):
        model = CONFIG.providers.models[slot].name
        assert model is not None
        fakes[slot.split("/")[0]].fail[model] = ProviderRequestError("down")
    check = independence(run_chains_stage(env, providers))
    assert check.status == "FAIL"
    assert check.data["error_class"] == "ProviderError"


def test_chains_stage_independence_reuses_a_writer_that_was_served_by_a_fallback() -> None:
    env = make_env()
    providers, fakes = provider_set()
    fakes["gemini"].fail["gemini-3.8-flash"] = ProviderRequestError("down")
    report = run_chains_stage(env, providers)
    assert check_named(report, "write_story: normal").status == "FAIL"
    assert independence(report).status == "PASS"
    assert independence(report).data["writer_slot"] == "gemini/flash-lite"


def test_chains_stage_independence_writes_again_when_the_normal_case_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = make_env()
    providers, _ = provider_set()
    original = Router.run
    raised: list[str] = []

    def run(self: Router, job: str, vars: Any, **kwargs: Any) -> RunOutcome:
        if job == "write_story" and not raised:
            raised.append(job)
            raise ProviderError("the whole chain failed once")
        return original(self, job, vars, **kwargs)

    monkeypatch.setattr(Router, "run", run)
    report = run_chains_stage(env, providers)
    assert check_named(report, "write_story: normal").status == "FAIL"
    assert independence(report).status == "PASS"
    assert independence(report).data["writer_slot"] == "gemini/flash"


def test_chains_stage_independence_is_blocked_when_nothing_can_write() -> None:
    environ: dict[str, str] = {}
    env = make_env(environ=environ)
    providers, _ = provider_set(environ)
    check = independence(run_chains_stage(env, providers))
    assert check.status == "BLOCKED"
    assert "no usable write_story slot" in check.detail


def test_chains_stage_independence_fails_when_it_cannot_write() -> None:
    env = make_env()
    providers, fakes = provider_set()
    for slot in CONFIG.providers.chains.write_story:
        model = CONFIG.providers.models[slot].name
        assert model is not None
        fakes[slot.split("/")[0]].fail[model] = ProviderRequestError("down")
    check = independence(run_chains_stage(env, providers))
    assert check.status == "FAIL"
    assert "write_story failed first" in check.detail


def test_chains_stage_with_only_skips_the_independence_check() -> None:
    env = make_env()
    providers, fakes = provider_set()
    report = run_chains_stage(env, providers, only="gemini/flash")
    assert all("independence" not in c.name for c in report.checks)
    assert {c.data["job"] for c in report.checks} == {"write_story"}
    assert fakes["gemini"].calls


def test_chains_stage_reports_an_unreadable_input(tmp_path: Path) -> None:
    env = make_env()
    env.fixtures_dir = tmp_path
    providers, _ = provider_set()
    report = run_chains_stage(env, providers, only="groq/qwen")
    assert any(c.name.endswith(": inputs") and c.status == "FAIL" for c in report.checks)


def test_load_inputs_rejects_bad_files(tmp_path: Path) -> None:
    (tmp_path / "ai" / "gate_unsure").mkdir(parents=True)
    path = tmp_path / "ai" / "gate_unsure" / "input.json"
    path.write_text("[1]", encoding="utf-8")
    with pytest.raises(ConfigError, match="JSON object"):
        load_inputs(tmp_path, "gate_unsure")
    with pytest.raises(ConfigError, match="missing or invalid"):
        load_inputs(tmp_path, "nope")
    assert load_inputs(FIXTURES, "gate_unsure")["items"]


# ---- stage: collect -------------------------------------------------------------------------

COLLECTOR = FIXTURES / "collector"
REGISTRY = Registry.model_validate_json((COLLECTOR / "registry.json").read_text(encoding="utf-8"))
ROUTES = {
    "https://wire.example.com/rss.xml": "wire.xml",
    "https://specialist.example.org/atom.xml": "atom.xml",
    "https://poisoned.example.net/rss": "hostile_dtd.xml",
    "https://www.reddit.com/r/example/.rss": "reddit.xml",
}


def serve(request: httpx.Request) -> httpx.Response:
    name = ROUTES.get(str(request.url))
    if name:
        return httpx.Response(200, content=(COLLECTOR / name).read_bytes())
    return httpx.Response(404)


def fake_setup(
    outcomes: tuple[SourceOutcome, ...] = (), problems: tuple[str, ...] = ()
) -> Callable[..., SetupResult]:
    def setup(*_a: object, **_k: object) -> SetupResult:
        return SetupResult(REGISTRY, outcomes, problems)

    return setup


def collect_deps(
    *,
    setup: Callable[..., SetupResult] | None = None,
    embedder_error: Exception | None = None,
) -> CollectDeps:
    def fetcher(config: Config, e: SmokeEnv, log: Logger) -> SafeFetcher:
        return SafeFetcher(
            config.fetch,
            clock=e.clock,
            log=log,
            client=httpx.Client(transport=httpx.MockTransport(serve)),
            sleep=lambda _s: None,
        )

    def embedder(_config: Config) -> FakeEmbedder:
        if embedder_error is not None:
            raise embedder_error
        return FakeEmbedder()

    return CollectDeps(
        fetcher,
        embedder,
        lambda _c: FakeEntityExtractor({"Northwind": "ORG"}),
        FIXTURES / "stores" / "empty",
        setup or fake_setup(),
    )


def test_default_deps_build_a_polite_fetcher_without_touching_the_network(tmp_path: Path) -> None:
    from pipeline.smoke.collect_stage import default_deps

    env = make_env()
    deps = default_deps(tmp_path)
    assert deps.empty_stores == tmp_path
    assert deps.setup.__name__ == "run_setup"
    with deps.fetcher(CONFIG, env, env.log) as fetcher:
        assert isinstance(fetcher, SafeFetcher)


def test_collect_stage_runs_setup_then_a1_a2_a3(tmp_path: Path) -> None:
    env = make_env()
    seed = CONFIG.seed_sources.sources[0]
    failed = SourceOutcome(seed, "failed", problems=("HTTP 403 from https://x.example/feed",))
    deps = collect_deps(setup=fake_setup((failed,)))
    deps.workdir = tmp_path
    report = run_collect_stage(env, deps, deadline=env.stage_deadline("collect"))
    assert report.passed, [(c.name, c.status, c.detail) for c in report.checks]
    assert [c.name.split(":")[0] for c in report.checks] == [
        "steward setup",
        "a1_collector",
        "a2_gatekeeper",
        "a3_grouper",
        "no AI call made",
    ]
    data = report.data
    assert data["edition_key"] == "2026-12-04-daily"
    steward = data["steward"]
    assert isinstance(steward, dict)
    assert steward["failures_by_reason"] == {"http_403": 1}
    a1 = data["a1"]
    assert isinstance(a1, dict)
    assert a1["counts"]["items"] > 0
    assert "world" in a1["items_per_section"]
    assert a1["failures_by_reason"]
    assert a1["robots_refusals"] == 0
    assert data["robots_refusals"] == {
        "steward_sources": 0,
        "a1_sources": 0,
        "fetches_refused": 0,
        "hosts_with_unreadable_robots": 0,
    }
    assert any(s["status"] == "ok" for s in a1["items_per_source"])
    a2 = data["a2"]
    assert isinstance(a2, dict)
    assert a2["would_call_ai"]["job"] == "gate_unsure"
    a3 = data["a3"]
    assert isinstance(a3, dict)
    assert a3["candidates"] > 0
    assert a3["would_call_ai"]["job"] == "group_confirm"
    for rows in a3["candidate_titles_per_section"].values():
        assert len(rows) <= 5
        assert all(len(r["title"]) <= 280 for r in rows)
    timings = data["timings"]
    assert isinstance(timings, list)
    assert [t["step"] for t in timings] == [
        "steward_setup",
        "a1_collector",
        "a2_gatekeeper",
        "a3_grouper",
    ]
    assert timings[1]["budget_s"] == CONFIG.budget.steps_min.a1_collector * 60
    assert not list(tmp_path.iterdir())  # the temporary data folder is gone
    assert "## A3" in "\n".join(report.notes)


def test_collect_stage_never_writes_article_text(tmp_path: Path) -> None:
    env = make_env()
    report = run_collect_stage(env, collect_deps(), deadline=env.stage_deadline("collect"))
    paths = write_stage(tmp_path, report, env.sanitizer)
    text = "\n".join(p.read_text(encoding="utf-8") for p in paths)
    summaries = [
        e.split("</description>")[0].strip()[:60]
        for f in ("wire.xml", "atom.xml")
        for e in (COLLECTOR / f).read_text(encoding="utf-8").split("<description>")[1:]
    ]
    assert summaries
    assert all(s not in text for s in summaries)


def test_collect_stage_fails_when_setup_is_rejected() -> None:
    env = make_env()
    deps = collect_deps(setup=fake_setup(problems=("evidence shrank by 40%",)))
    report = run_collect_stage(env, deps, deadline=env.stage_deadline("collect"))
    assert report.checks[0].status == "FAIL"
    assert "registry rejected" in report.checks[0].detail
    assert report.checks[1].status == "PASS"  # the run goes on with the registry built in memory


def test_collect_stage_reports_a_steward_crash_and_goes_on() -> None:
    env = make_env()

    def boom(*_a: object, **_k: object) -> SetupResult:
        raise RuntimeError("steward bug")

    report = run_collect_stage(
        env, collect_deps(setup=boom), deadline=env.stage_deadline("collect")
    )
    assert report.checks[0].status == "FAIL"
    assert "RuntimeError" in report.checks[0].detail
    assert report.checks[1].status == "FAIL"  # an empty registry reads nothing


def test_collect_stage_blocks_a3_when_the_models_cannot_load() -> None:
    env = make_env()
    deps = collect_deps(embedder_error=ConfigError("embedding model not downloaded"))
    report = run_collect_stage(env, deps, deadline=env.stage_deadline("collect"))
    names = {c.name.split(":")[0]: c for c in report.checks}
    assert names["a2_gatekeeper"].status == "FAIL"
    assert "ConfigError" in names["a2_gatekeeper"].detail
    assert names["a3_grouper"].status == "BLOCKED"


def test_collect_stage_blocks_a2_when_a1_crashes(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: object, **_k: object) -> object:
        raise RuntimeError("a1 bug")

    monkeypatch.setattr(collect_stage, "collect", boom)
    env = make_env()
    report = run_collect_stage(env, collect_deps(), deadline=env.stage_deadline("collect"))
    names = {c.name.split(":")[0]: c for c in report.checks}
    assert names["a1_collector"].status == "FAIL"
    assert names["a2_gatekeeper"].status == "BLOCKED"
    assert names["a3_grouper"].status == "BLOCKED"


def test_collect_stage_reports_an_a3_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: object, **_k: object) -> object:
        raise RuntimeError("a3 bug")

    monkeypatch.setattr(collect_stage, "group", boom)
    env = make_env()
    report = run_collect_stage(env, collect_deps(), deadline=env.stage_deadline("collect"))
    names = {c.name.split(":")[0]: c for c in report.checks}
    assert names["a3_grouper"].status == "FAIL"


def test_collect_stage_flags_a_step_over_its_budget() -> None:
    env = make_env(step=10_000.0)  # every look at the clock jumps 10,000 s
    report = run_collect_stage(env, collect_deps(), deadline=env.stage_deadline("collect"))
    timings = report.data["timings"]
    assert isinstance(timings, list)
    assert all(t["over"] for t in timings)
    assert all(c.status == "FAIL" for c in report.checks[:4])
    assert "True" in "\n".join(report.notes)


def test_a_stray_ai_call_in_the_dry_run_is_refused_and_counted() -> None:
    router = RaisingRouter()
    with pytest.raises(Exception, match="not available"):
        router.run("gate_unsure", {})
    assert router.calls == ["gate_unsure"]


def test_log_tap_counts_events_and_ignores_noise() -> None:
    tap = LogTap()
    tap.write('{"event":"fetch.robots_unavailable"}\n{"event":"fetch.robots_unavailable"}\nno\n')
    tap.write('{"event":5}\n')
    assert tap.events["fetch.robots_unavailable"] == 2
    assert sum(tap.events.values()) == 2


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("HTTP 403 from https://a.example", "http_403"),
        ("robots.txt disallows https://a", "robots"),
        ("the read timed out", "timeout"),
        ("unsafe XML: DTD", "unsafe_xml"),
        ("no recent items in the feed", "no_recent_items"),
        ("https://a.example/feed: 10 items, 0 in the last 7 days", "no_recent_items"),
        (
            "https://a.example/rss: HTTP 404 from https://a.example/rss; "
            "https://a.example/feed: 10 items, 0 in the last 7 days",
            "no_recent_items",
        ),
        ("https://a.example/feed: HTTP 404 from https://a.example/feed", "http_404"),
        ("something else", "other"),
    ],
)
def test_classify_reason(text: str, label: str) -> None:
    assert classify_reason(text) == label


# ---- runner and CLI -------------------------------------------------------------------------


def run_all(tmp_path: Path, stage: str = "all") -> runner.SmokeResult:
    providers, _ = provider_set()
    return runner.run_smoke(
        stage,
        tmp_path,
        config=CONFIG,
        environ=ENVIRON,
        clock=FrozenClock(NOW),
        providers=providers,
        collect_deps=collect_deps(),
        fixtures_dir=FIXTURES,
    )


def test_run_smoke_all_stages_writes_every_report(tmp_path: Path) -> None:
    result = run_all(tmp_path)
    assert result.exit_code == 0
    assert result.leaked == []
    for stage in ("providers", "chains", "collect"):
        assert (tmp_path / stage / "report.json").is_file()
        assert (tmp_path / stage / "report.md").is_file()
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "Overall: **PASS**" in summary
    assert "AI calls in this run" in summary


def test_run_smoke_exit_code_is_one_when_a_check_fails_but_reports_are_written(
    tmp_path: Path,
) -> None:
    providers, fakes = provider_set()
    fakes["groq"].fail["openai/gpt-oss-20b"] = ProviderUnavailable("down")
    result = runner.run_smoke(
        "providers",
        tmp_path,
        config=CONFIG,
        environ=ENVIRON,
        clock=FrozenClock(NOW),
        providers=providers,
        fixtures_dir=FIXTURES,
    )
    assert result.exit_code == 1
    assert (tmp_path / "providers" / "report.json").is_file()
    assert "Overall: **FAIL**" in (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_run_smoke_builds_its_own_providers_and_http_client(tmp_path: Path) -> None:
    result = runner.run_smoke(
        "providers",
        tmp_path,
        config=CONFIG,
        environ={},
        clock=FrozenClock(NOW),
        fixtures_dir=FIXTURES,
    )
    assert result.exit_code == 1
    assert all(c.status == "SKIPPED" for c in result.reports[0].checks)


def test_run_smoke_removes_a_file_that_leaks_a_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = write_summary

    def leaky(*args: Any, **kwargs: Any) -> Path:
        path = real(*args, **kwargs)
        path.write_text(f"leak {ENVIRON['CF_AI_TOKEN']}", encoding="utf-8")
        return path

    monkeypatch.setattr("pipeline.smoke.runner.write_summary", leaky)
    result = run_all(tmp_path, "providers")
    assert [p.name for p in result.leaked] == ["summary.md"]
    assert result.exit_code == 1
    assert ENVIRON["CF_AI_TOKEN"] not in (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_a_secret_in_an_error_never_reaches_a_report_file(tmp_path: Path) -> None:
    providers, fakes = provider_set()
    account = ENVIRON["CF_ACCOUNT_ID"]
    fakes["groq"].fail["openai/gpt-oss-20b"] = ProviderUnavailable(
        f"HTTP 500 from https://api.cloudflare.com/client/v4/accounts/{account}/ai "
        f"key {ENVIRON['GROQ_API_KEY']}"
    )
    runner.run_smoke(
        "providers",
        tmp_path,
        config=CONFIG,
        environ=ENVIRON,
        clock=FrozenClock(NOW),
        providers=providers,
        fixtures_dir=FIXTURES,
    )
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    everything = "\n".join(p.read_text(encoding="utf-8") for p in files)
    for secret in ALL_SECRETS:
        assert secret not in everything
    assert "/accounts/" not in everything


def test_summary_writer_handles_zero_usage(tmp_path: Path) -> None:
    path = write_summary(tmp_path / "x", [], UsageTally(), CONFIG.providers, Sanitizer())
    assert "AI calls in this run: **0**" in path.read_text(encoding="utf-8")


def test_smoke_exit_code_needs_reports() -> None:
    assert runner.SmokeResult([], []).exit_code == 1


def test_cli_parser_knows_the_stages() -> None:
    args = build_parser().parse_args(["smoke", "--stage", "all", "--out", "x", "--only", "a/b"])
    assert (args.command, args.stage, args.only) == ("smoke", "all", "a/b")
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["smoke", "--stage", "bogus", "--out", "x"])
    assert exc.value.code == 2
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["smoke", "--stage", "all"])
    assert exc.value.code == 2


def test_cli_rejects_an_unknown_slot_with_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["smoke", "--stage", "providers", "--out", "unused", "--only", "nope/slot"])
    assert code == 2
    assert "unknown model slot" in capsys.readouterr().err


def test_cli_rejects_an_unusable_out_folder_with_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    code = main(["smoke", "--stage", "providers", "--out", str(blocker / "sub")])
    assert code == 2
    assert "cannot create" in capsys.readouterr().err


def test_cli_reports_a_config_error_with_exit_2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken() -> Config:
        raise ConfigError("bad yaml")

    monkeypatch.setattr(runner, "load_config", broken)
    assert main(["smoke", "--stage", "providers", "--out", "unused"]) == 2
    assert "configuration error" in capsys.readouterr().err


def test_cli_exit_code_is_one_when_nothing_could_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in runner.secret_names(CONFIG):
        monkeypatch.delenv(name, raising=False)
    # With no secrets every slot is SKIPPED: nothing passed, so the exit code is 1.
    assert main(["smoke", "--stage", "providers", "--out", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "SKIPPED" in out
    assert "GEMINI_API_KEY" in out
    assert (tmp_path / "providers" / "report.md").is_file()


def test_cli_exit_zero_when_everything_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    providers, _ = provider_set()
    monkeypatch.setattr(runner, "build_providers", lambda *_a: providers)
    for name, value in ENVIRON.items():
        monkeypatch.setenv(name, value)
    assert main(["smoke", "--stage", "providers", "--out", str(tmp_path)]) == 0
    assert "Overall: **PASS**" in capsys.readouterr().out


def test_cli_says_which_file_was_removed_for_a_leak(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    report = StageReport("providers", 0, [Check("a", "PASS")])
    leaked = runner.SmokeResult([report], [tmp_path / "x.md"])
    out = tmp_path / "o"

    def fake_run(*_a: object, **_k: object) -> runner.SmokeResult:
        (out / "summary.md").write_text("summary", encoding="utf-8")
        return leaked

    monkeypatch.setattr(runner, "run_smoke", fake_run)
    assert main(["smoke", "--stage", "providers", "--out", str(out)]) == 1
    assert "x.md" in capsys.readouterr().err


# ---- the workflow ---------------------------------------------------------------------------

WORKFLOW = ROOT / ".github" / "workflows" / "smoke.yml"
SECRETS = {"GEMINI_API_KEY", "GROQ_API_KEY", "OPENROUTER_API_KEY", "CF_AI_TOKEN", "CF_ACCOUNT_ID"}


def workflow() -> dict[Any, Any]:
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def test_workflow_is_manual_read_only_and_uses_the_production_environment() -> None:
    wf = workflow()
    triggers = wf["on"] if "on" in wf else wf[True]  # YAML reads a bare `on` as True
    assert set(triggers) == {"workflow_dispatch"}
    stage = triggers["workflow_dispatch"]["inputs"]["stage"]
    assert stage["type"] == "choice"
    assert stage["options"] == ["providers", "chains", "collect", "all"]
    assert stage["default"] == "all"
    for name in ("only", "openrouter_model"):
        optional = triggers["workflow_dispatch"]["inputs"][name]
        assert optional["type"] == "string"
        assert optional["required"] is False
    assert wf["permissions"] == {"contents": "read"}
    assert wf["concurrency"] == {"group": "smoke", "cancel-in-progress": False}
    job = wf["jobs"]["smoke"]
    assert job["environment"] == "production"
    assert job["timeout-minutes"] == 30
    assert "permissions" not in job


def test_workflow_passes_the_stage_through_env_and_secrets_only_to_the_smoke_step() -> None:
    steps = workflow()["jobs"]["smoke"]["steps"]
    runs = "\n".join(str(s.get("run", "")) for s in steps)
    assert "${{" not in runs
    smoke = next(s for s in steps if "pipeline smoke" in str(s.get("run", "")))
    assert smoke["env"]["SMOKE_STAGE"] == "${{ inputs.stage }}"
    assert "^(providers|chains|collect|all)$" in smoke["run"]
    assert set(smoke["env"]) >= SECRETS
    for name in SECRETS:
        assert smoke["env"][name] == "${{ secrets." + name + " }}"
    for step in steps:
        if step is not smoke:
            assert "secrets." not in yaml.safe_dump(step)
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "CF_API_TOKEN" not in text
    assert "GH_DISPATCH_TOKEN" not in text


def test_workflow_uploads_a_one_day_artifact_even_after_a_failure() -> None:
    steps = workflow()["jobs"]["smoke"]["steps"]
    upload = next(s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact@"))
    assert upload["if"] == "always()"
    assert upload["with"]["retention-days"] == 1
    assert upload["with"]["path"] == "smoke-out"
    assert len(upload["uses"].split("@")[1]) == 40
    last_run = max(i for i, s in enumerate(steps) if "pipeline smoke" in str(s.get("run", "")))
    assert steps.index(upload) > last_run


def test_workflow_pins_the_same_actions_as_ci() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for step in workflow()["jobs"]["smoke"]["steps"]:
        uses = str(step.get("uses", ""))
        if uses and not uses.startswith("actions/upload-artifact"):
            assert uses in ci


# ---- review fixes: out folder, allowlisting, budgets, preflight, trace --------------------------


def test_check_out_dir_accepts_new_and_empty_folders(tmp_path: Path) -> None:
    assert runner.check_out_dir(tmp_path / "new") is None
    assert runner.check_out_dir(tmp_path) is None


def test_check_out_dir_refuses_a_used_folder_the_repo_and_its_parents(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("SECRET=1", encoding="utf-8")
    assert "new or empty" in str(runner.check_out_dir(tmp_path))
    assert "repository" in str(runner.check_out_dir(runner.REPO_ROOT))
    assert "repository" in str(runner.check_out_dir(runner.REPO_ROOT.parent))
    assert "repository" in str(runner.check_out_dir(Path(".")))
    a_file = tmp_path / "f"
    a_file.write_text("x", encoding="utf-8")
    assert "new or empty" in str(runner.check_out_dir(a_file))


def test_cli_exits_2_for_a_used_out_folder_and_leaves_it_alone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("KEY=1", encoding="utf-8")
    assert main(["smoke", "--stage", "providers", "--out", str(tmp_path)]) == 2
    assert env_file.read_text(encoding="utf-8") == "KEY=1"
    assert "new or empty" in capsys.readouterr().err


def test_cli_exits_2_when_the_preflight_finds_a_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(runner, "preflight", lambda *_a: ["job x: missing"])
    assert main(["smoke", "--stage", "providers", "--out", str(tmp_path / "o")]) == 2
    assert "job x: missing" in capsys.readouterr().err


def test_preflight_names_missing_inputs(tmp_path: Path) -> None:
    from pipeline.smoke.common import preflight

    assert preflight(FIXTURES, JOBS) == []
    problems = preflight(tmp_path, JOBS)
    assert len(problems) == 8
    assert all("missing or invalid" in p for p in problems)
    assert any("no spec" in p for p in preflight(FIXTURES, {}))


SECRET_URL = "https://user:hunter2pw@feeds.example.org/rss?token=abc123xyz&page=2"


def test_clean_urls_removes_userinfo_and_credential_values() -> None:
    from pipeline.smoke.report import clean_urls

    out = clean_urls(f"HTTP 403 from {SECRET_URL}, then https://ok.example/a?id=7#top")
    assert "hunter2pw" not in out
    assert "abc123xyz" not in out
    assert "https://feeds.example.org/rss?token=&page=2" in out
    assert "https://ok.example/a?id=7#top" in out


def test_collect_report_never_holds_url_credentials_in_either_format(tmp_path: Path) -> None:
    env = make_env()
    seed = CONFIG.seed_sources.sources[0]
    failed = SourceOutcome(seed, "failed", problems=(f"HTTP 403 from {SECRET_URL}",))
    deps = collect_deps(setup=fake_setup((failed,), (f"discovery failed at {SECRET_URL}",)))
    report = run_collect_stage(env, deps, deadline=env.stage_deadline("collect"))
    report.notes.append(f"note {SECRET_URL}")
    paths = write_stage(tmp_path, report, env.sanitizer)
    for path in paths:
        text = path.read_text(encoding="utf-8")
        assert "hunter2pw" not in text
        assert "abc123xyz" not in text
    row = json.loads(paths[0].read_text(encoding="utf-8"))["data"]["steward"]["failed"][0]
    assert row["reason_class"] == "http_403"
    assert "page=2" in row["detail"]
    assert "reason" not in row


def test_collect_report_separates_rss_feeds_from_api_and_page_sources() -> None:
    env = make_env()
    report = run_collect_stage(env, collect_deps(), deadline=env.stage_deadline("collect"))
    steward = report.data["steward"]
    assert isinstance(steward, dict)
    enabled = [s for s in CONFIG.seed_sources.sources if s.enabled]
    assert steward["rss_feeds"]["tried"] == sum(s.kind == "rss" for s in enabled)
    assert steward["rss_feeds"]["working"] == steward["rss_feeds"]["tried"]
    assert set(steward["other_sources"]) <= {"api", "page"}
    assert "not_tried" not in steward["failures_by_reason"]


def test_robots_refusals_are_counted_at_fetch_time() -> None:
    tap = LogTap()
    tap.write('{"event":"fetch.robots_disallowed"}\n{"event":"fetch.robots_disallowed"}\n')
    out = collect_stage._robots({}, tap)
    assert out["fetches_refused"] == 2


def test_the_fetcher_logs_a_robots_refusal() -> None:
    from pipeline.errors import SourceFetchError

    stream = io.StringIO()
    clock = FrozenClock(NOW)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, content=b"User-agent: *\nDisallow: /")
        return httpx.Response(200, content=b"x")

    fetcher = SafeFetcher(
        CONFIG.fetch,
        clock=clock,
        log=Logger(clock, stream=stream),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _s: None,
    )
    with pytest.raises(SourceFetchError):
        fetcher.fetch("https://blocked.example/page")
    assert "fetch.robots_disallowed" in stream.getvalue()


def test_smoke_budget_comes_from_config() -> None:
    budget = CONFIG.budget.smoke
    assert (budget.providers_min, budget.total_min) == (5, 27)
    env = make_env()
    assert env.stage_deadline("chains") == NOW + timedelta(minutes=budget.chains_min)
    bad = budget.model_dump() | {"providers_min": 40, "total_min": 20}
    from pipeline.config import SmokeBudget

    with pytest.raises(ValueError, match="total_min"):
        SmokeBudget(**bad)
    with pytest.raises(ValueError, match="steward_setup_min"):
        SmokeBudget(**(budget.model_dump() | {"steward_setup_min": 16}))
    with pytest.raises(ValueError, match="less than or equal to 29"):
        SmokeBudget(**(budget.model_dump() | {"total_min": 30}))


def test_the_steward_stops_between_seeds_when_its_deadline_passes(tmp_path: Path) -> None:
    import shutil

    from pipeline.steward.steward import run_setup
    from pipeline.stores import Stores

    shutil.copytree(FIXTURES / "stores" / "empty", tmp_path / "d")
    stores = Stores.open(tmp_path / "d", CONFIG)
    clock = FrozenClock(NOW)
    hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hits.append(str(request.url))
        return httpx.Response(404)

    fetcher = SafeFetcher(
        CONFIG.fetch,
        clock=clock,
        log=Logger(clock, stream=io.StringIO()),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=lambda _s: None,
    )
    result = run_setup(
        CONFIG,
        stores.registry,
        fetcher,
        clock=clock,
        log=Logger(clock, stream=io.StringIO()),
        deadline=NOW,
    )
    enabled = [s for s in CONFIG.seed_sources.sources if s.enabled]
    assert hits == []
    assert len(result.failed) == len(enabled)
    assert all("not tried" in o.reason for o in result.failed)
    assert not result.accepted


def test_collect_reports_seeds_not_tried_when_the_steward_budget_runs_out() -> None:
    env = make_env()
    seed = CONFIG.seed_sources.sources[0]
    skipped = SourceOutcome(seed, "failed", problems=("not tried: setup time budget used up",))
    deps = collect_deps(setup=fake_setup((skipped,)))
    report = run_collect_stage(env, deps, deadline=env.stage_deadline("collect"))
    steward = report.data["steward"]
    assert isinstance(steward, dict)
    assert steward["seeds_not_tried"] == 1
    assert "seeds not tried" in report.checks[0].detail


def test_a_stage_that_cannot_start_is_a_fail_check_and_the_summary_is_written(
    tmp_path: Path,
) -> None:
    deps = collect_deps()
    deps.workdir = tmp_path / "no" / "such" / "folder"
    out = tmp_path / "out"
    result = runner.run_smoke(
        "collect",
        out,
        config=CONFIG,
        environ=ENVIRON,
        clock=FrozenClock(NOW),
        providers=provider_set()[0],
        collect_deps=deps,
        fixtures_dir=FIXTURES,
    )
    assert result.exit_code == 1
    assert result.reports[0].checks[0].name == "collect: stage initialisation"
    assert result.reports[0].checks[0].status == "FAIL"
    assert (out / "summary.md").is_file()
    assert (out / "collect" / "report.json").is_file()


def test_chains_trace_lists_every_call_with_its_kind_and_outcome() -> None:
    env = make_env()
    providers, fakes = provider_set()
    fakes["groq"].bad_first.add("openai/gpt-oss-20b")
    report = run_chains_stage(env, providers, only="groq/gpt-oss-20b")
    normal = check_named(report, "gate_unsure: normal").data
    assert [(t["slot"], t["kind"], t["outcome"]) for t in normal["trace"]] == [  # type: ignore[attr-defined]
        ("groq/gpt-oss-20b", "call", "failed"),
        ("groq/gpt-oss-20b", "repair", "ok"),
    ]
    assert normal["repaired"] is True
    forced = check_named(report, "gate_unsure: first slot forced to fail").data
    trace = forced["trace"]
    assert isinstance(trace, list)
    # Trace rows carry the error class and HTTP status, as the attempts do (null on success).
    assert trace[0] == {
        "slot": "groq/gpt-oss-20b",
        "kind": "call",
        "outcome": "forced_failure",
        "error": "ProviderUnavailable",
        "status": None,
        "input_tokens": 0,
        "output_tokens": 0,
        "latency_ms": 0,
    }
    assert trace[-1]["slot"] == CONFIG.providers.chains.gate_unsure[1]
    assert trace[-1]["outcome"] == "ok"
    assert trace[-1]["error"] is None
    assert trace[-1]["status"] is None
    assert forced["repaired"] is False


def test_chains_cases_keep_attempts_with_error_and_status_fields() -> None:
    env = make_env()
    providers, _ = provider_set()
    report = run_chains_stage(env, providers, only="groq/gpt-oss-20b")
    forced = check_named(report, "gate_unsure: first slot forced to fail").data
    attempts = forced["attempts"]
    assert isinstance(attempts, list)
    first = attempts[0]
    assert first["slot"] == "groq/gpt-oss-20b"
    assert first["forced"] is True
    assert first["outcome"] == "unavailable"
    assert first["kind"] == "call"
    # A router that does not log `error` and `status` yet leaves them empty; it does not fail.
    assert {"error", "status", "latency_ms", "input_tokens", "output_tokens"} <= set(first)
    served = attempts[-1]
    assert served["slot"] == CONFIG.providers.chains.gate_unsure[1]
    assert served["outcome"] == "ok"
    assert served["forced"] is False


def test_attempt_tap_reads_error_and_status_when_the_router_logs_them() -> None:
    env = make_env()
    tap = AttemptTap(env.log, env.clock, env.sanitizer.text)
    tap.info(
        "ai.attempt",
        job="j",
        slot="gemini/gemma",
        attempt=1,
        outcome="unavailable",
        error=f"HTTPStatusError {ENVIRON['GEMINI_API_KEY']}",
        status=503,
        latency_ms=1200,
        input_tokens=0,
        output_tokens=0,
        provider_calls=1,
        repaired=False,
    )
    tap.info("ai.attempt", slot="x", attempt=0, outcome="ok", status="oops")
    tap.info("ai.skip", slot="y")
    assert len(tap.attempts) == 2
    first, second = tap.attempts
    assert first["status"] == 503
    assert first["kind"] == "retry"
    assert isinstance(first["error"], str)
    assert ENVIRON["GEMINI_API_KEY"] not in first["error"]
    assert first["error"].startswith("HTTPStatusError")
    assert second["error"] is None
    assert second["status"] is None


def test_chains_cases_keep_the_decoded_output_of_a_success(tmp_path: Path) -> None:
    env = make_env()
    providers, _ = provider_set()
    report = run_chains_stage(env, providers, deadline=env.stage_deadline("chains"))
    story = check_named(report, "write_story: normal").data["output"]
    assert isinstance(story, dict)
    assert story["headline"]
    facts = check_named(report, "extract_facts: normal").data["output"]
    assert isinstance(facts, dict)
    review = independence(report).data
    assert isinstance(review["output"], dict)
    written = write_stage(tmp_path, report, env.sanitizer)
    text = written[0].read_text(encoding="utf-8")
    assert len(text.encode("utf-8")) <= MAX_FILE_BYTES
    assert story["headline"] in text
    # extract_facts: a figure string under `raw` survives, nothing else under it does.
    assert '"raw": "[dropped]"' not in text
    assert '"raw"' in text


def test_a_rate_limit_retry_is_not_labelled_a_repair() -> None:
    env = make_env()
    providers, fakes = provider_set()
    fakes["groq"].fail_once["openai/gpt-oss-20b"] = RateLimited("slow down", 0.0, status=429)
    report = run_chains_stage(env, providers, only="groq/gpt-oss-20b")
    data = check_named(report, "gate_unsure: normal").data
    trace = data["trace"]
    assert isinstance(trace, list)
    assert [(t["kind"], t["outcome"], t["status"]) for t in trace] == [
        ("call", "rate_limited", 429),
        ("retry", "ok", None),
    ]
    assert data["repaired"] is False


def test_the_trace_is_kept_when_a_chain_is_exhausted() -> None:
    env = make_env()
    providers, fakes = provider_set()
    for fake in fakes.values():
        for model in CONFIG.providers.models.values():
            if model.name:
                fake.fail[model.name] = ProviderRequestError("down")
    report = run_chains_stage(env, providers, only="gemini/gemma")
    trace = check_named(report, "gate_unsure: normal").data["trace"]
    assert isinstance(trace, list)
    assert len(trace) == 4
    assert all(t["outcome"] == "failed" for t in trace)


def test_chains_trace_records_truncation_with_usage_and_status() -> None:
    env = make_env()
    providers, fakes = provider_set()
    fakes["groq"].fail_once["openai/gpt-oss-20b"] = OutputTruncated(
        "groq: output limit reached", Usage(100, 300, 5), status=200
    )
    report = run_chains_stage(env, providers, only="groq/gpt-oss-20b")
    trace = check_named(report, "gate_unsure: normal").data["trace"]
    assert isinstance(trace, list)
    first = trace[0]
    assert (first["slot"], first["kind"]) == ("groq/gpt-oss-20b", "call")
    assert first["outcome"] == "truncated"
    assert first["error"] == "OutputTruncated"
    assert first["status"] == 200
    assert first["output_tokens"] == 300
    # No repair or retry for a truncated reply: the router moves to the next slot at once.
    assert [t["kind"] for t in trace] == ["call", "call"]
    assert trace[1]["slot"] == "groq/qwen"
    assert trace[1]["outcome"] == "ok"
    assert trace[1]["error"] is None
    assert trace[1]["status"] is None


def test_independence_skips_a_model_of_the_writers_maker_on_another_provider() -> None:
    # Make workers_ai/main a model by the writer's maker (google) and put it first in the review
    # chain: the router must skip it by maker, so it receives no review call.
    models = dict(CONFIG.providers.models)
    models["workers_ai/main"] = models["workers_ai/main"].model_copy(update={"maker": "google"})
    chain = ["workers_ai/main", "groq/gpt-oss-120b", "groq/qwen", "openrouter/main"]
    cfg = with_chains(CONFIG, review_story=chain)
    cfg = cfg.model_copy(update={"providers": cfg.providers.model_copy(update={"models": models})})
    env = make_env(config=cfg)
    providers, _fakes = provider_set(config=cfg)
    report = run_chains_stage(env, providers)
    check = independence(report)
    assert check.status == "PASS"
    assert check.data["writer_maker"] == "google"
    assert check.data["reviewer_maker"] != "google"
    assert "workers_ai/main" not in [t["slot"] for t in check.data["trace"]]  # type: ignore[attr-defined]


# ---- inputs for one slot and a candidate OpenRouter model (SEC-04, SEC-05) -----------------------

INJECTIONS = [
    "x:free; rm -rf /",
    "$(id)",
    "`id`",
    "vendor/model:free\nextra",
    "vendor/model:free\n",
    "vendor/model:free && id",
    "vendor/model:free --out /etc",
    "../vendor/model:free",
    "-vendor/model:free",
    "",
    " ",
]


@pytest.mark.parametrize(
    "value", ["openrouter/main", "groq/qwen", "gemini/flash-lite-2", "a_b/c-d"]
)
def test_only_accepts_slot_names(value: str) -> None:
    assert check_only(value) is None


@pytest.mark.parametrize(
    "value",
    [*INJECTIONS, "Openrouter/main", "openrouter", "openrouter/main/x", "a/b.c", "a/b;id", "a b/c"],
)
def test_only_rejects_anything_else(value: str) -> None:
    assert check_only(value) is not None


@pytest.mark.parametrize(
    "value",
    ["vendor/model:free", "meta-llama/llama-3.3-70b-instruct:free", "a1/b.2_c-3:free"],
)
def test_openrouter_model_accepts_free_ids(value: str) -> None:
    assert check_openrouter_model(value) is None


@pytest.mark.parametrize(
    "value",
    [
        *INJECTIONS,
        "vendor/model",
        "vendor/model:paid",
        "vendor/model:free:free",
        "vendor/model:free ",
        "vendor/:free",
        "/model:free",
        "model:free",
        "Vendor/Model:free",
        ":free",
    ],
)
def test_openrouter_model_rejects_anything_else(value: str) -> None:
    assert check_openrouter_model(value) is not None
    with pytest.raises(ValueError, match="--openrouter-model"):
        apply_openrouter_model(CONFIG, value)


def test_override_is_in_memory_only_and_recorded() -> None:
    before = CONFIG.providers.models["openrouter/main"].name
    new, record = apply_openrouter_model(CONFIG, "vendor/candidate:free")
    assert new.providers.models["openrouter/main"].name == "vendor/candidate:free"
    assert CONFIG.providers.models["openrouter/main"].name == before
    assert load_config().providers.models["openrouter/main"].name == before
    assert record == {
        "slot": "openrouter/main",
        "configured": before,
        "override": "vendor/candidate:free",
    }
    other = {k: v for k, v in new.providers.models.items() if k != "openrouter/main"}
    assert other == {k: v for k, v in CONFIG.providers.models.items() if k != "openrouter/main"}


def test_override_needs_the_openrouter_slot() -> None:
    models = {k: v for k, v in CONFIG.providers.models.items() if k != "openrouter/main"}
    config = CONFIG.model_copy(
        update={"providers": CONFIG.providers.model_copy(update={"models": models})}
    )
    with pytest.raises(ValueError, match=r"not in providers\.yaml"):
        apply_openrouter_model(config, "vendor/candidate:free")


def test_override_reuses_providers_config_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    # The input pattern and the config's free-model rule are two separate checks. Make the
    # config rule stricter than the pattern: the id passes the pattern, the model stays a valid
    # AiModel (maker set), and only ProvidersConfig can refuse it.
    candidate = "vendor/candidate:free"
    assert check_openrouter_model(candidate) is None
    slot = CONFIG.providers.models["openrouter/main"]
    assert slot.maker is not None
    AiModel.model_validate({**slot.model_dump(), "name": candidate})  # a valid model on its own
    monkeypatch.setattr(config_module, "FREE_MODEL_SUFFIX", {"openrouter": ":paid-only"})
    with pytest.raises(ValueError, match=r"--openrouter-model.*openrouter/main") as caught:
        apply_openrouter_model(CONFIG, candidate)
    cause = caught.value.__cause__
    assert isinstance(cause, ValidationError)
    assert "free models only" in str(cause)


def test_run_smoke_with_an_override_calls_the_candidate_and_says_so(tmp_path: Path) -> None:
    config, record = apply_openrouter_model(CONFIG, "vendor/candidate:free")
    providers, fakes = provider_set(config=config)
    result = runner.run_smoke(
        "providers",
        tmp_path,
        config=config,
        environ=ENVIRON,
        only="openrouter/main",
        clock=FrozenClock(NOW),
        providers=providers,
        fixtures_dir=FIXTURES,
        override=record,
    )
    assert result.exit_code == 0
    assert fakes["openrouter"].calls == ["vendor/candidate:free"]
    assert [c.name for c in result.reports[0].checks] == ["slot openrouter/main"]
    assert result.reports[0].data["override"] == record
    report_dir = tmp_path / "providers"
    markdown = (report_dir / "report.md").read_text(encoding="utf-8")
    assert "Model override for this run" in markdown
    assert "slot openrouter/main" in markdown
    assert "vendor/candidate:free" in markdown
    assert str(record["configured"]) in markdown
    payload = json.loads((report_dir / "report.json").read_text(encoding="utf-8"))
    assert payload["data"]["override"] == record


def test_a_run_without_an_override_has_no_note(tmp_path: Path) -> None:
    providers, _ = provider_set()
    runner.run_smoke(
        "providers",
        tmp_path,
        config=CONFIG,
        environ=ENVIRON,
        only="groq/qwen",
        clock=FrozenClock(NOW),
        providers=providers,
        fixtures_dir=FIXTURES,
    )
    assert "override" not in (tmp_path / "providers" / "report.md").read_text(encoding="utf-8")
    assert "override" not in (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_cli_parser_takes_the_openrouter_model() -> None:
    args = build_parser().parse_args(
        ["smoke", "--stage", "providers", "--out", "x", "--openrouter-model", "a/b:free"]
    )
    assert args.openrouter_model == "a/b:free"
    plain = build_parser().parse_args(["smoke", "--stage", "providers", "--out", "x"])
    assert plain.openrouter_model is None


@pytest.mark.parametrize(
    "value", ["x:free; rm -rf /", "$(id)", "vendor/model", "a/b:free\nc", "a/b:free\n"]
)
def test_cli_exits_2_for_a_bad_model_id_and_runs_nothing(
    value: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "o"
    code = main(["smoke", "--stage", "providers", "--out", str(out), "--openrouter-model", value])
    assert code == 2
    assert capsys.readouterr().err == (
        "smoke: --openrouter-model must be a free OpenRouter id like 'vendor/model:free'\n"
    )
    assert not out.exists()


@pytest.mark.parametrize("value", ["a/b;id", "$(id)", "x\ny/z", "openrouter/main\n"])
def test_cli_exits_2_for_a_malformed_slot(
    value: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "o"
    assert main(["smoke", "--stage", "providers", "--out", str(out), "--only", value]) == 2
    error = capsys.readouterr().err
    assert "--only" in error
    assert value not in error
    assert not out.exists()


def test_cli_passes_the_override_to_the_run_and_never_to_config_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, Any] = {}

    def fake_run(*_a: object, config: Config, override: Any = None, **_k: object) -> Any:
        seen["name"] = config.providers.models["openrouter/main"].name
        seen["override"] = override
        (tmp_path / "o" / "summary.md").write_text("summary", encoding="utf-8")
        return runner.SmokeResult([StageReport("providers", 0, [Check("a", "PASS")])], [])

    monkeypatch.setattr(runner, "run_smoke", fake_run)
    argv = ["smoke", "--stage", "providers", "--out", str(tmp_path / "o")]
    assert main([*argv, "--openrouter-model", "vendor/candidate:free"]) == 0
    assert seen["name"] == "vendor/candidate:free"
    assert seen["override"]["override"] == "vendor/candidate:free"
    assert "candidate" not in (ROOT / "config" / "providers.yaml").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "argv",
    [
        ["--stage", "chains", "--only", "x/y"],
        ["--stage", "all", "--only", "groq/qwen"],
        ["--stage", "collect", "--only", "groq/qwen"],
        ["--stage", "all", "--openrouter-model", "a/b:free"],
        ["--stage", "chains", "--openrouter-model", "a/b:free"],
        ["--stage", "providers", "--only", "groq/qwen", "--openrouter-model", "a/b:free"],
        ["--stage", "providers", "--only", "gemini/flash", "--openrouter-model", "a/b:free"],
    ],
)
def test_cli_refuses_the_options_outside_the_providers_stage_and_makes_no_call(
    argv: list[str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[object] = []
    monkeypatch.setattr(runner, "run_smoke", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(runner, "build_providers", lambda *a, **k: calls.append("providers"))
    out = tmp_path / "o"
    assert main(["smoke", *argv, "--out", str(out)]) == 2
    error = capsys.readouterr().err
    assert error.startswith("smoke: --")
    assert "a/b" not in error
    assert "x/y" not in error
    assert calls == []
    assert not out.exists()


def smoke_step() -> dict[str, Any]:
    steps = workflow()["jobs"]["smoke"]["steps"]
    return next(s for s in steps if "pipeline smoke" in str(s.get("run", "")))


def test_workflow_passes_the_new_inputs_only_through_env_and_checks_them_first() -> None:
    step = smoke_step()
    assert step["env"]["SMOKE_ONLY"] == "${{ inputs.only }}"
    assert step["env"]["SMOKE_OPENROUTER_MODEL"] == "${{ inputs.openrouter_model }}"
    text = WORKFLOW.read_text(encoding="utf-8")
    assert text.count("inputs.") == 3  # stage, only, openrouter_model: each once, all in env:
    for step_ in workflow()["jobs"]["smoke"]["steps"]:
        assert "inputs." not in str(step_.get("run", ""))
    run = step["run"]
    assert "^[a-z0-9_]+/[a-z0-9_-]+$" in run
    assert "^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*:free$" in run
    assert run.count("exit 2") == 6
    # Every guard, each with its own `exit 2`, comes before the one command that uses the values.
    smoke = run.index("uv run python -m pipeline smoke")
    guards = [
        'echo "::error::stage must be',
        'echo "::error::only must be a model slot',
        'echo "::error::only works with the providers stage only"',
        'echo "::error::openrouter_model works with the providers stage only"',
        'echo "::error::openrouter_model needs only to be empty or openrouter/main"',
        'echo "::error::openrouter_model must be a free OpenRouter id',
    ]
    for guard in guards:
        assert run.count(guard) == 1, guard
        assert run.index(guard) < run.index("exit 2", run.index(guard)) < smoke, guard
    assert run.count('[[ "$SMOKE_STAGE" != "providers" ]]') == 2
    assert '[[ -n "$SMOKE_ONLY" && "$SMOKE_ONLY" != "openrouter/main" ]]' in run
    assert smoke > run.rindex("exit 2")
    assert '--only "$SMOKE_ONLY"' in run
    assert '--openrouter-model "$SMOKE_OPENROUTER_MODEL"' in run
    assert "$SMOKE_ONLY " not in run.replace('"$SMOKE_ONLY"', "")


def test_workflow_input_descriptions_say_providers_stage_only() -> None:
    wf = workflow()
    inputs = (wf["on"] if "on" in wf else wf[True])["workflow_dispatch"]["inputs"]
    for name in ("only", "openrouter_model"):
        assert "providers stage only" in inputs[name]["description"].lower()


def test_workflow_regexes_match_the_python_ones() -> None:
    run = smoke_step()["run"]
    assert f"^{ONLY_BODY}$" in run
    assert f"^{MODEL_BODY}$" in run
    assert ONLY_PATTERN.pattern[1:-1] == ONLY_BODY
    assert OPENROUTER_MODEL_PATTERN.pattern[1:-1] == MODEL_BODY


ONLY_BODY = "[a-z0-9_]+/[a-z0-9_-]+"
MODEL_BODY = "[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*:free"


def test_workflow_file_passes_the_workflow_checker() -> None:
    import subprocess
    import sys

    done = subprocess.run(
        [sys.executable, str(ROOT / ".github" / "scripts" / "check_workflows.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stdout
