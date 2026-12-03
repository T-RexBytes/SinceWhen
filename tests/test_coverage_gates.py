"""The pipeline coverage gates (TRD §15.5) pass and fail at the right floors."""

import json
from pathlib import Path
from typing import Any

import pytest
from coverage_gates import GATES, Gate, evaluate, main

RULES = Gate("rules", ("pipeline/rules/",), 95)
AGENTS = Gate("agents", ("pipeline/agents/", "pipeline/orchestrator.py", "pipeline/ai/"), 80)


def _report(files: dict[str, tuple[int, int]]) -> dict[str, Any]:
    """A minimal coverage.py JSON report: path -> (statements, covered lines)."""
    return {
        "files": {
            path: {"summary": {"num_statements": stmts, "covered_lines": covered}}
            for path, (stmts, covered) in files.items()
        }
    }


def test_gates_match_trd_15_5() -> None:
    assert [(g.prefixes, g.floor) for g in GATES] == [
        (("pipeline/rules/",), 95),
        (("pipeline/agents/", "pipeline/orchestrator.py", "pipeline/ai/"), 80),
    ]


@pytest.mark.parametrize(
    ("covered", "passed"),
    [(95, True), (94, False), (100, True)],
)
def test_rules_floor_is_95_percent(covered: int, passed: bool) -> None:
    [result] = evaluate(_report({"pipeline/rules/numbers.py": (100, covered)}), (RULES,))
    assert result.passed is passed


def test_area_coverage_is_combined_across_its_paths() -> None:
    report = _report(
        {
            "pipeline/agents/a1_collector.py": (50, 50),
            "pipeline/orchestrator.py": (30, 20),
            "pipeline/ai/router.py": (20, 9),
            "pipeline/clock.py": (100, 0),  # outside the area: ignored
        }
    )
    [result] = evaluate(report, (AGENTS,))
    assert (result.files, result.statements, result.covered) == (3, 100, 79)
    assert not result.passed


def test_rules_files_do_not_count_towards_other_areas() -> None:
    [result] = evaluate(_report({"pipeline/rules/scoring.py": (10, 0)}), (AGENTS,))
    assert result.files == 0
    assert not result.passed


def test_area_without_statements_yet_passes() -> None:
    [result] = evaluate(_report({"pipeline/rules/__init__.py": (0, 0)}), (RULES,))
    assert result.passed
    assert result.percent == 100.0


def test_area_matching_no_files_fails() -> None:
    [result] = evaluate(_report({"pipeline/clock.py": (4, 4)}), (RULES,))
    assert not result.passed


def test_windows_paths_are_normalised() -> None:
    [result] = evaluate(_report({"pipeline\\rules\\numbers.py": (10, 5)}), (RULES,))
    assert result.files == 1
    assert not result.passed


def _write(tmp_path: Path, files: dict[str, tuple[int, int]]) -> str:
    path = tmp_path / "coverage.json"
    path.write_text(json.dumps(_report(files)), encoding="utf-8")
    return str(path)


def test_main_passes_when_every_gate_is_met(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _write(tmp_path, {"pipeline/rules/a.py": (20, 19), "pipeline/ai/b.py": (10, 8)})
    assert main([report]) == 0
    assert "FAIL" not in capsys.readouterr().out


def test_main_fails_when_a_gate_is_missed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    report = _write(tmp_path, {"pipeline/rules/a.py": (20, 18), "pipeline/ai/b.py": (10, 8)})
    assert main([report]) == 1
    assert "FAIL pipeline/rules/" in capsys.readouterr().out
