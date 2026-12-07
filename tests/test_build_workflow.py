"""`.github/workflows/build.yml` (T-M1-20): triggers, switch, least privilege, secrets and the dry
run never reaching the live hosts. The file is read as data; nothing is run."""

import json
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


def test_watchdog_repairs_are_named_by_kind_and_edition() -> None:
    assert WORKFLOW["run-name"] == (
        "${{ inputs.watchdog && format('Watchdog {0} {1}', "
        "inputs.redeploy && 'redeploy' || 'build', inputs.edition) || github.workflow }}"
    )
    assert TRIGGERS["workflow_dispatch"]["inputs"]["watchdog"]["default"] is False
    check = step_named("build", "Check the inputs")
    assert check["env"]["WATCHDOG"] == "${{ inputs.watchdog }}"
    assert 'EDITION=""  # used in the run name only' in check["run"]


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


PROVIDER_KEYS = {
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "CF_AI_TOKEN",
    "CF_ACCOUNT_ID",
}


def test_only_the_deploy_step_and_the_ai_step_read_secrets() -> None:
    secrets = re.findall(r"secrets\.(\w+)", TEXT)
    assert sorted(secrets) == sorted(["CF_API_TOKEN", "CF_ACCOUNT_ID", *PROVIDER_KEYS])
    deploy = step_named("deploy-main", "Deploy")
    assert set(deploy["env"]) >= {"CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"}
    assert "secrets." not in str(deploy["env"]["BRANCH"])
    ai_step = step_named("build", "Build the AI test paper")
    allowed = {id(deploy), id(ai_step)}
    for name, job in JOBS.items():
        for step in job["steps"]:
            if id(step) not in allowed:
                assert "secrets." not in str(step), (name, step.get("name"))


def test_the_provider_keys_are_in_the_ai_step_only_and_are_the_names_the_providers_need() -> None:
    step = step_named("build", "Build the AI test paper")
    keys = {k for k, v in step["env"].items() if "secrets." in str(v)}
    assert keys == PROVIDER_KEYS
    for key in keys:
        assert step["env"][key] == "${{ secrets." + key + " }}"
    smoke = (ROOT / ".github" / "workflows" / "smoke.yml").read_text(encoding="utf-8")
    assert set(re.findall(r"secrets\.(\w+)", smoke)) == PROVIDER_KEYS  # the names smoke.yml uses
    assert not {k for k in step["env"] if k.startswith("CLOUDFLARE_")}  # no deploy token here
    default = step_named("build", "Build and stage the edition")
    assert "secrets" not in str(default)


def test_the_ai_input_is_a_boolean_that_defaults_to_off() -> None:
    ai = TRIGGERS["workflow_dispatch"]["inputs"]["ai"]
    assert ai["type"] == "boolean"
    assert ai["default"] is False
    assert ai["required"] is False


def test_the_ai_input_is_checked_and_reaches_the_shell_through_env() -> None:
    check = step_named("build", "Check the inputs")
    assert check["env"]["AI"] == "${{ inputs.ai }}"
    run = check["run"]
    assert 'AI" != "true" && "$AI" != "false"' in run
    assert "ai must be true or false" in run
    # AI works only with dry_run true and redeploy false, otherwise the check fails.
    assert '"$AI" == "true" && ( "$DRY_RUN" != "true" || "$REDEPLOY" != "false" )' in run
    assert "needs dry_run ticked and redeploy unticked" in run
    # A schedule can never use AI.
    assert '"$EVENT" != "workflow_dispatch" || -z "$AI"' in run
    assert run.index("AI=false") < run.index('echo "ai=$AI"')
    assert 'echo "ai=$AI" >> "$GITHUB_OUTPUT"' in run


def test_exactly_one_of_the_two_build_steps_runs_and_sets_the_outputs() -> None:
    plain = step_named("build", "Build and stage the edition")
    ai_step = step_named("build", "Build the AI test paper")
    assert plain["id"] == "build"
    assert ai_step["id"] == "build_ai"
    assert plain["if"] == "steps.check.outputs.ai != 'true'"
    assert ai_step["if"].startswith("steps.check.outputs.ai == 'true'")
    assert "github.event_name == 'workflow_dispatch'" in ai_step["if"]
    outputs = JOBS["build"]["outputs"]
    for name in ("staged", "edition"):
        assert outputs[name] == (
            "${{ steps.build.outputs." + name + " || steps.build_ai.outputs." + name + " }}"
        )
    assert outputs["ai"] == "${{ steps.check.outputs.ai }}"
    # Only the input check writes step outputs by hand; the pipeline writes `staged` and `edition`.
    by_hand = [s["name"] for s in steps("build") if "GITHUB_OUTPUT" in str(s.get("run", ""))]
    assert by_hand == ["Check the inputs"]


def test_the_ai_step_is_a_dry_run_with_ai_and_never_no_ai() -> None:
    run = step_named("build", "Build the AI test paper")["run"]
    assert "--ai --dry-run" in run
    assert "--no-ai" not in run
    assert "--redeploy" not in run
    default = step_named("build", "Build and stage the edition")["run"]
    assert "--ai " not in default.replace("--no-ai", "")
    assert "--no-ai" in default


def test_an_ai_test_paper_deploys_nowhere_and_only_keeps_the_artifact() -> None:
    for later in ("deploy-main", "commit-data", "deploy-mirror"):
        assert "needs.build.outputs.ai != 'true'" in JOBS[later]["if"], later
        assert "staged == 'true'" in JOBS[later]["if"], later
    keep = step_named("build", "Keep the folder to deploy")
    assert "steps.build_ai.outputs.staged == 'true'" in keep["if"]
    assert keep["with"]["name"] == "deploy"
    assert keep["with"]["retention-days"] == 1
    stores = step_named("build", "Keep the stores to commit")
    assert "steps.build_ai" not in stores["if"]  # an AI paper never reaches the stores artifact
    assert "dry_run == 'false'" in stores["if"]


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
    package = ROOT / ".github" / "deploy" / "package.json"
    assert json.loads(package.read_text("utf-8"))["dependencies"] == {"wrangler": "4.171.0"}
    for job in JOBS.values():
        for step in job["steps"]:
            assert "${{" not in str(step.get("run", ""))


def test_wrangler_is_installed_without_secrets_before_deploy() -> None:
    upload = step_named("build", "Keep the deploy dependencies")
    assert upload["with"]["path"].splitlines() == [
        ".github/deploy/package.json",
        ".github/deploy/package-lock.json",
    ]
    assert upload["with"]["if-no-files-found"] == "error"
    download = step_named("deploy-main", "Get the deploy dependencies")
    assert download["with"]["name"] == upload["with"]["name"]
    install = step_named("deploy-main", "Install Wrangler")
    deploy = step_named("deploy-main", "Deploy")
    assert download["with"]["path"] == install["working-directory"] == ".github/deploy"
    assert install["run"] == "npm ci --ignore-scripts"
    assert "env" not in install
    job_steps = steps("deploy-main")
    assert job_steps.index(download) < job_steps.index(install) < job_steps.index(deploy)
    assert "./.github/deploy/node_modules/.bin/wrangler pages deploy deploy" in deploy["run"]
    assert "npx" not in deploy["run"]
    assert "--commit-dirty=true | tee wrangler.log" in deploy["run"]


def test_site_dependencies_are_installed_without_scripts() -> None:
    assert step_named("build", "Build the site")["run"].splitlines() == [
        "npm ci --ignore-scripts",
        "npm run build",
    ]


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
    assert run.index("set -euo pipefail") < run.index("/.bin/wrangler")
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
