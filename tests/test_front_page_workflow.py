import runpy
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
PATH = WORKFLOWS / "front-page.yml"
CHECK = cast(
    Callable[[Path], list[str]],
    runpy.run_path(str(WORKFLOWS.parent / "scripts" / "check_workflows.py"))["check"],
)


def test_front_page_uses_only_its_approved_trigger_and_permissions() -> None:
    workflow: dict[Any, Any] = yaml.safe_load(PATH.read_text(encoding="utf-8"))
    assert (workflow.get("on") or workflow[True]) == {
        "workflow_dispatch": None,
        "workflow_run": {"workflows": ["build"], "types": ["completed"], "branches": ["main"]},
    }
    assert workflow["permissions"] == {}
    assert workflow["concurrency"] == {"group": "front-page", "cancel-in-progress": True}
    shoot, store = (workflow["jobs"][name] for name in ("shoot", "store"))
    assert shoot["permissions"] == {"contents": "read"}
    assert shoot["timeout-minutes"] == 130
    assert "environment" not in shoot
    assert "github.event.workflow_run.conclusion == 'success'" in shoot["if"]
    assert "github.event.workflow_run.head_branch == 'main'" in shoot["if"]
    assert "github.event.workflow_run.head_repository.full_name == github.repository" in shoot["if"]
    assert store["permissions"] == {"contents": "write"}
    assert store["needs"] == "shoot"
    assert store["if"] == "needs.shoot.outputs.made == 'true'"
    assert CHECK(PATH) == []


def test_front_page_exceptions_do_not_apply_to_other_workflows(tmp_path: Path) -> None:
    other = tmp_path / "other.yml"
    other.write_bytes(PATH.read_bytes())
    problems = CHECK(other)
    assert any("forbidden trigger" in problem for problem in problems)
    assert any("`contents: write`" in problem for problem in problems)


@pytest.mark.parametrize(
    ("original", "replacement", "problem"),
    [
        ("branches: [main]", "branches: [main]\n  pull_request_target:", "forbidden trigger"),
        ("workflows: [build]", "workflows: [ci]", "forbidden trigger"),
        ("contents: read", "contents: write", "`contents: write`"),
        ("permissions: {}", "permissions:\n  contents: write", "`contents: write`"),
        ("  store:", "  other:", "`contents: write`"),
        ("      contents: write", "      actions: write", "`actions: write`"),
    ],
)
def test_front_page_exceptions_are_limited_to_the_build_trigger_and_store_job(
    tmp_path: Path, original: str, replacement: str, problem: str
) -> None:
    changed = tmp_path / PATH.name
    workflow = PATH.read_text(encoding="utf-8")
    assert original in workflow
    changed.write_text(workflow.replace(original, replacement, 1), encoding="utf-8")
    assert any(problem in message for message in CHECK(changed))
