"""`python -m pipeline smoke`: runs the stages, writes the reports, sets the exit code.

    python -m pipeline smoke --stage {providers,chains,collect,all} --out <dir> [--only <slot>]
                                    [--openrouter-model <id>:free]

Exit 0 only if every check of every stage that ran passed. Any FAIL, BLOCKED or SKIPPED check
gives exit 1, and all reports are written either way. Exit 2 is a usage or configuration error
(nothing is run). `--only` and `--openrouter-model` work only with `--stage providers`; any other
stage exits 2. `--openrouter-model` changes the model name of `openrouter/main` in this run's
memory and needs `openrouter/main` among the slots tested.
Nothing a run writes may hold a secret, prompt, header, account-id URL or
article text (`pipeline.smoke.report`); the written files are read back and checked.
"""

import argparse
import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import httpx

from pipeline.ai.jobs import build_jobs
from pipeline.ai.providers import ProviderSet, build_providers
from pipeline.clock import Clock, SystemClock
from pipeline.config import Config, load_config
from pipeline.errors import SinceWhenError
from pipeline.log import SECRET_NAMES, Logger
from pipeline.smoke.chains_stage import run_chains_stage
from pipeline.smoke.collect_stage import CollectDeps, default_deps, run_collect_stage
from pipeline.smoke.common import SmokeEnv, preflight
from pipeline.smoke.overrides import OPENROUTER_SLOT, apply_openrouter_model, check_only
from pipeline.smoke.providers_stage import run_providers_stage
from pipeline.smoke.report import (
    Check,
    Sanitizer,
    StageReport,
    audit_dir,
    write_stage,
    write_summary,
)

__all__ = ["STAGES", "SmokeResult", "add_parser", "run_cli", "run_smoke"]

STAGES = ("providers", "chains", "collect")
REPO_ROOT = Path(__file__).resolve().parent.parent.parent


@dataclass
class SmokeResult:
    reports: list[StageReport]
    leaked: list[Path]

    @property
    def exit_code(self) -> int:
        return 0 if self.reports and not self.leaked and all(r.passed for r in self.reports) else 1


def secret_names(config: Config) -> list[str]:
    names = {*SECRET_NAMES}
    for provider in config.providers.providers.values():
        names.update(provider.secrets)
    return sorted(names)


def make_sanitizer(config: Config, environ: Mapping[str, str]) -> Sanitizer:
    values = (environ.get(name, "").strip() for name in secret_names(config))
    return Sanitizer(v for v in values if v)


def run_smoke(
    stage: str,
    out: Path,
    *,
    config: Config,
    environ: Mapping[str, str],
    only: str | None = None,
    clock: Clock | None = None,
    http: httpx.Client | None = None,
    providers: ProviderSet | None = None,
    collect_deps: CollectDeps | None = None,
    fixtures_dir: Path | None = None,
    override: Mapping[str, str | None] | None = None,
) -> SmokeResult:
    """Run `stage` (a stage name or `all`), write its reports under `out`, check the files."""
    clock = clock if clock is not None else SystemClock()
    fixtures = fixtures_dir if fixtures_dir is not None else REPO_ROOT / "fixtures"
    sanitizer = make_sanitizer(config, environ)
    log = Logger(clock, block="smoke", stream=sys.stderr, redactor=sanitizer.redactor)
    env = SmokeEnv(
        config=config,
        environ=environ,
        clock=clock,
        sanitizer=sanitizer,
        log=log,
        jobs=build_jobs(),
        fixtures_dir=fixtures,
        run_deadline=clock.now() + timedelta(minutes=config.budget.smoke.total_min),
    )
    wanted = list(STAGES) if stage == "all" else [stage]
    reports: list[StageReport] = []
    written: list[Path] = []
    owns_http = http is None and providers is None
    client = http if http is not None else httpx.Client()
    try:
        provider_set = (
            providers
            if providers is not None
            else build_providers(config.providers, environ, client)
        )
        for name in wanted:
            report = _run_stage(name, env, provider_set, only, collect_deps)
            if override is not None:
                report.data["override"] = dict(override)
                report.notes.append(
                    f"Model override for this run applies to slot {override['slot']}. "
                    f"Configured ID `{override['configured']}`, "
                    f"override ID `{override['override']}`."
                )
            reports.append(report)
            written += write_stage(out, report, sanitizer)
    finally:
        if owns_http:
            client.close()
    written.append(write_summary(out, reports, env.tally, config.providers, sanitizer))
    secrets = [v for n in secret_names(config) if (v := environ.get(n, "").strip())]
    leaked = audit_dir(written, secrets)
    return SmokeResult(reports, leaked)


def _run_stage(
    name: str,
    env: SmokeEnv,
    providers: ProviderSet,
    only: str | None,
    collect_deps: CollectDeps | None,
) -> StageReport:
    started = env.monotonic()
    try:
        return _stage(name, env, providers, only, collect_deps)
    except Exception as exc:
        # A stage that cannot even start is a FAIL in the report, so summary.md is still written.
        detail = f"{type(exc).__name__}: {env.sanitizer.text(str(exc))[:300]}"
        report = StageReport(name, env.monotonic() - started)
        report.checks.append(Check(f"{name}: stage initialisation", "FAIL", detail))
        return report


def _stage(
    name: str,
    env: SmokeEnv,
    providers: ProviderSet,
    only: str | None,
    collect_deps: CollectDeps | None,
) -> StageReport:
    deadline = env.stage_deadline(name)
    if name == "providers":
        return run_providers_stage(env, providers, only=only, deadline=deadline)
    if name == "chains":
        return run_chains_stage(env, providers, only=only, deadline=deadline)
    deps = (
        collect_deps
        if collect_deps is not None
        else default_deps(env.fixtures_dir / "stores" / "empty")
    )
    return run_collect_stage(env, deps, deadline=deadline)


# ---- CLI ------------------------------------------------------------------------------------


def add_parser(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    parser = commands.add_parser(
        "smoke",
        help="live smoke test of the AI providers, fallback chains and collection (manual use)",
        description="Runs the live smoke test (T-M2-20). Uses real provider keys from the "
        "environment and the real network; writes reports (no secrets, prompts or article "
        "text) under --out. Exit 0 only if every check passed.",
    )
    parser.add_argument("--stage", choices=[*STAGES, "all"], required=True)
    parser.add_argument("--out", type=Path, required=True, help="folder for the reports")
    parser.add_argument(
        "--only",
        metavar="SLOT",
        default=None,
        help="test one model slot (for example groq/qwen); works only with --stage providers",
    )
    parser.add_argument(
        "--openrouter-model",
        metavar="ID",
        default=None,
        help="use this free OpenRouter model id (vendor/model:free) for the openrouter/main slot "
        "in this run only; works only with --stage providers; nothing is written to config/",
    )


def check_out_dir(out: Path) -> str | None:
    """Why `out` may not be used (None = fine). The run writes into it, so it must be new or
    empty, and never the repository or one of its parents."""
    target = out.resolve()
    if target == REPO_ROOT or target in REPO_ROOT.parents:
        return f"--out must not be the repository or one of its parent folders: {out}"
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        return f"--out must be a new or empty folder: {out}"
    return None


def run_cli(args: argparse.Namespace) -> int:
    only: str | None = args.only
    if (only is not None or args.openrouter_model is not None) and args.stage != "providers":
        print(
            "smoke: --only and --openrouter-model work only with --stage providers", file=sys.stderr
        )
        return 2
    if args.openrouter_model is not None and only not in (None, OPENROUTER_SLOT):
        print(
            f"smoke: --openrouter-model needs the slot {OPENROUTER_SLOT}: "
            "leave --only out or set it to that slot",
            file=sys.stderr,
        )
        return 2
    if only is not None and (problem := check_only(only)) is not None:
        print(f"smoke: {problem}", file=sys.stderr)
        return 2
    try:
        config = load_config()
    except SinceWhenError as exc:
        print(f"smoke: configuration error: {exc}", file=sys.stderr)
        return 2
    override: dict[str, str | None] | None = None
    candidate: str | None = args.openrouter_model
    if candidate is not None:
        try:
            config, override = apply_openrouter_model(config, candidate)
        except ValueError as exc:
            print(f"smoke: {exc}", file=sys.stderr)
            return 2
    if only is not None and only not in config.providers.models:
        known = ", ".join(sorted(config.providers.models))
        print(f"smoke: unknown model slot {only!r} (known: {known})", file=sys.stderr)
        return 2
    out: Path = args.out
    problem = check_out_dir(out)
    if problem is not None:
        print(f"smoke: {problem}", file=sys.stderr)
        return 2
    problems = preflight(REPO_ROOT / "fixtures", build_jobs())
    if problems:
        print("smoke: cannot run:\n  " + "\n  ".join(problems), file=sys.stderr)
        return 2
    try:
        out.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"smoke: cannot create {out}: {exc.strerror}", file=sys.stderr)
        return 2
    result = run_smoke(
        args.stage, out, config=config, environ=os.environ, only=only, override=override
    )
    sanitizer = make_sanitizer(config, os.environ)
    summary = (out / "summary.md").read_text(encoding="utf-8")
    print(sanitizer.text_block(summary))
    for path in result.leaked:
        print(f"smoke: a secret was found in {path.name} and the file was removed", file=sys.stderr)
    return result.exit_code
