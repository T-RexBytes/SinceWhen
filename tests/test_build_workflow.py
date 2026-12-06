"""`.github/workflows/build.yml` (T-M1-20): triggers, switch, least privilege, secrets and the dry
run never reaching the live hosts. The file is read as data; nothing is run."""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
WORKFLOW: dict[Any, Any] = yaml.safe_load(TEXT)
JOBS: dict[str, dict[str, Any]] = WORKFLOW["jobs"]
TRIGGERS: dict[str, Any] = WORKFLOW.get("on") or WORKFLOW[True]  # YAML reads `on` as True


def steps(job: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = JOBS[job]["steps"]
    return found


def step_named(job: str, name: str) -> dict[str, Any]:
    return next(s for s in steps(job) if s.get("name") == name)


def test_it_runs_only_by_hand_or_on_the_schedule() -> None:
    assert set(TRIGGERS) == {"workflow_dispatch", "schedule"}
    assert [c["cron"] for c in TRIGGERS["schedule"]] == ["47 0 * * *", "17 1 * * *", "17 2 * * *"]


def test_a_manual_run_is_a_preview_unless_told_otherwise() -> None:
    inputs = TRIGGERS["workflow_dispatch"]["inputs"]
    assert inputs["dry_run"]["default"] is True
    assert inputs["dry_run"]["type"] == "boolean"
    assert inputs["edition"]["required"] is False


def test_the_schedule_does_nothing_until_publishing_is_switched_on() -> None:
    condition = JOBS["build"]["if"]
    assert "vars.PUBLISH_ENABLED == 'true'" in condition
    assert "github.event_name == 'workflow_dispatch'" in condition  # a manual run needs no switch
    assert "refs/heads/main" in condition
    for later in ("deploy-main", "commit-data", "deploy-mirror"):
        assert "build" in JOBS[later]["needs"]
        assert "staged == 'true'" in JOBS[later]["if"]


def test_the_code_comes_from_main_and_data_is_never_run() -> None:
    checkouts = [s for s in steps("build") if str(s.get("uses", "")).startswith("actions/checkout")]
    assert [c["with"]["ref"] for c in checkouts] == ["main", "data"]
    assert checkouts[1]["with"]["path"] == "data"
    runs = "\n".join(str(s.get("run", "")) for s in steps("build"))
    assert not re.search(r"\bdata/[\w./-]*\.(py|sh)\b", runs)


def test_every_job_is_least_privilege() -> None:
    assert WORKFLOW["permissions"] == {"contents": "read"}
    assert JOBS["build"]["permissions"] == {"contents": "read"}
    assert JOBS["deploy-main"]["permissions"] == {}
    assert JOBS["commit-data"]["permissions"] == {"contents": "write"}
    assert JOBS["deploy-mirror"]["permissions"] == {"pages": "write", "id-token": "write"}
    writers = [n for n, j in JOBS.items() if "write" in j["permissions"].values()]
    assert writers == ["commit-data", "deploy-mirror"]
    for name, job in JOBS.items():
        assert "timeout-minutes" in job, name


def test_the_environment_is_production_where_secrets_or_data_writes_are() -> None:
    for name in ("build", "deploy-main", "commit-data"):
        assert JOBS[name]["environment"] == "production"
    assert JOBS["deploy-mirror"]["environment"]["name"] == "github-pages"


def test_only_the_cloudflare_deploy_step_reads_secrets() -> None:
    secrets = re.findall(r"secrets\.(\w+)", TEXT)
    assert sorted(secrets) == ["CF_ACCOUNT_ID", "CF_API_TOKEN"]
    deploy = step_named("deploy-main", "Deploy")
    assert set(deploy["env"]) >= {"CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"}
    for name, job in JOBS.items():
        for step in job["steps"]:
            if step is not deploy:
                assert "secrets." not in str(step), (name, step.get("name"))


def test_a_dry_run_deploys_only_to_the_preview_branch_and_nowhere_else() -> None:
    deploy = step_named("deploy-main", "Deploy")
    assert "'preview' || 'main'" in deploy["env"]["BRANCH"]
    assert "needs.build.outputs.dry_run == 'true'" in deploy["env"]["BRANCH"]
    assert '--branch "$BRANCH"' in deploy["run"]
    assert "--project-name since-when" in deploy["run"]
    for later in ("commit-data", "deploy-mirror"):  # data and the mirror are for real runs only
        assert "dry_run == 'false'" in JOBS[later]["if"]
    stores = step_named("build", "Keep the stores to commit")
    assert "dry_run == 'false'" in stores["if"]


def test_wrangler_is_pinned_and_the_edition_reaches_the_shell_through_env() -> None:
    deploy = step_named("deploy-main", "Deploy")
    assert re.search(r"wrangler@\d+\.\d+\.\d+ pages deploy", deploy["run"])
    for job in JOBS.values():
        for step in job["steps"]:
            assert "${{" not in str(step.get("run", ""))


def test_data_is_committed_after_the_main_deploy_with_the_noreply_address() -> None:
    assert JOBS["commit-data"]["needs"] == ["build", "deploy-main"]
    run = step_named("commit-data", "Commit")["run"]
    assert "230675281+T-RexBytes@users.noreply.github.com" in run
    assert "co-authored" not in TEXT.lower()  # no attribution lines (repository rule)
    assert "generated" + " with" not in TEXT.lower()
    assert JOBS["deploy-mirror"]["needs"] == [
        "build",
        "deploy-main",
    ]  # a mirror failure undoes nothing


def test_a_failed_wrangler_fails_the_deploy_step_even_through_tee() -> None:
    run = step_named("deploy-main", "Deploy")["run"]
    assert "set -euo pipefail" in run
    assert run.index("set -euo pipefail") < run.index("wrangler@")
    # The later lookup of the deployment address can come back empty without failing a good deploy.
    assert "tail -1 || true" in run


def test_edition_keys_are_daily_or_weekly_in_the_inputs_and_messages() -> None:
    assert "morning" not in TEXT
    assert "evening" not in TEXT


def test_the_local_models_are_cached_like_ci() -> None:
    cache = step_named("build", "Restore the local model cache")
    assert cache["with"]["path"] == ".cache/models"
    assert "hashFiles('config/models.yaml')" in cache["with"]["key"]


@pytest.mark.parametrize("name", ["Build and stage the edition"])
def test_the_build_step_has_no_secrets_and_runs_without_ai(name: str) -> None:
    step = step_named("build", name)
    assert "--no-ai" in step["run"]
    assert "--dry-run" in step["run"]
    assert "secrets" not in str(step)
