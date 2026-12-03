"""Coverage gates for the pipeline (TRD §15.5). CI fails when an area is below its floor.

Reads the JSON report written by ``pytest --cov --cov-report=json`` and checks the
combined **line** coverage (covered statements / statements, branches not counted)
of every file in each area. An area whose files have no statements yet passes: there
is nothing to cover. An area that matches no file at all fails, because that means
the paths here no longer match the repository.

Usage: ``uv run python tests/coverage_gates.py [coverage.json]``

The site's gate (``site/src/`` ≥ 80%) is set in ``site/vitest.config.ts``.
"""

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Gate:
    """One row of TRD §15.5: files under any of ``prefixes`` need ``floor``% line coverage."""

    name: str
    prefixes: tuple[str, ...]
    floor: int


@dataclass(frozen=True)
class Result:
    gate: Gate
    files: int
    statements: int
    covered: int

    @property
    def passed(self) -> bool:
        # Integer arithmetic: no rounding at the boundary.
        return self.files > 0 and self.covered * 100 >= self.gate.floor * self.statements

    @property
    def percent(self) -> float:
        return 100.0 if self.statements == 0 else 100.0 * self.covered / self.statements


GATES: tuple[Gate, ...] = (
    Gate("pipeline/rules/", ("pipeline/rules/",), 95),
    Gate(
        "pipeline/agents/, orchestrator.py, ai/",
        ("pipeline/agents/", "pipeline/orchestrator.py", "pipeline/ai/"),
        80,
    ),
)


def _normalise(path: str) -> str:
    # coverage.py writes OS-native separators; Windows reports use backslashes.
    return path.replace("\\", "/")


def evaluate(report: dict[str, Any], gates: tuple[Gate, ...] = GATES) -> list[Result]:
    """Sum statements and covered lines per gate from a coverage.py JSON report."""
    summaries = {_normalise(name): data["summary"] for name, data in report["files"].items()}
    results = []
    for gate in gates:
        matched = [s for name, s in summaries.items() if name.startswith(gate.prefixes)]
        results.append(
            Result(
                gate=gate,
                files=len(matched),
                statements=sum(int(s["num_statements"]) for s in matched),
                covered=sum(int(s["covered_lines"]) for s in matched),
            )
        )
    return results


def main(argv: list[str]) -> int:
    path = Path(argv[0] if argv else "coverage.json")
    report = json.loads(path.read_text(encoding="utf-8"))
    results = evaluate(report)
    for r in results:
        if r.files == 0:
            detail = "no files found (check the paths in tests/coverage_gates.py)"
        else:
            detail = f"{r.percent:.1f}% of {r.statements} lines in {r.files} files"
        status = "ok  " if r.passed else "FAIL"
        print(f"{status} {r.gate.name} (>= {r.gate.floor}%): {detail}")
    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
