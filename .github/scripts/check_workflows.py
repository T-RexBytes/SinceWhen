"""Workflow rules for every file in .github/workflows (TRD §9.5, §14; SEC-04, SEC-05).

Standard library only, so it runs before any project setup. Fails (exit 1) when a workflow:
  - has no top-level `permissions:` block;
  - is triggered by `pull_request_target` or an unapproved `workflow_run`;
  - uses an action that is not pinned to a full 40-character commit SHA;
  - writes `${{ secrets.* }}`, `${{ github.event.* }}`, `${{ inputs.* }}` or
    `${{ github.head_ref }}` straight into a `run:` script (pass them through `env:`);
  - grants a `write` permission without an exception below.
"""

import re
import sys
from pathlib import Path

# Write permissions a workflow may hold, by file name. Adding one is a reviewed change.
ALLOWED_WRITE: dict[str, set[str]] = {
    # contents: the job that commits the stores to `data`; pages and id-token: the job that deploys
    # the GitHub Pages mirror. Every other job in build.yml is read-only (checked by its tests).
    "build.yml": {"contents", "pages", "id-token"},
    "watchdog.yml": {"actions"},  # Request one build or redeploy per edition.
    "backup.yml": {"contents"},  # Publish snapshots and update data in the snapshot job.
}

WORKFLOWS = Path(".github/workflows")
FORBIDDEN_TRIGGERS = re.compile(r"\b(pull_request_target|workflow_run)\b")
COMMENT = re.compile(r"(^|\s)#.*$")
USES = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)")
PINNED = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
UNSAFE_EXPR = re.compile(r"\$\{\{\s*(secrets\.|github\.event\.|inputs\.|github\.head_ref)")
RUN_KEY = re.compile(r"^(\s*)-?\s*run:\s*(.*)$")
PERMISSION = re.compile(r"^\s*([a-z-]+):\s*write\s*$")
FRONT_PAGE_TRIGGER = re.compile(
    r"^on:\n  workflow_dispatch:\n  workflow_run:\n"
    r"    workflows: \[build\]\n    types: \[completed\]\n    branches: \[main\]$",
    re.MULTILINE,
)
FRONT_PAGE_RUN_FIELDS = re.compile(
    r"^      github\.event\.workflow_run\.(?=conclusion\b|head_branch\b|head_repository\.full_name\b)",
    re.MULTILINE,
)


def indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def check(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    problems: list[str] = []
    if not re.search(r"^permissions:", text, re.MULTILINE):
        problems.append("no top-level `permissions:` block")
    code = "\n".join(COMMENT.sub("", line) for line in lines)  # comments dropped
    front_page = path.name == "front-page.yml"
    if front_page:
        # The screenshot reads the public Pages site after the build on main.
        code = FRONT_PAGE_TRIGGER.sub("", code, count=1)
        code = FRONT_PAGE_RUN_FIELDS.sub("", code)
    if FORBIDDEN_TRIGGERS.search(code):
        problems.append("uses a forbidden trigger (pull_request_target / workflow_run)")
    allowed = ALLOWED_WRITE.get(path.name, set())
    for number, line in enumerate(lines, 1):
        uses = USES.match(line)
        if uses and not uses.group(1).startswith("./") and not PINNED.match(uses.group(1)):
            problems.append(f"line {number}: action not pinned to a commit SHA: {uses.group(1)}")
        perm = PERMISSION.match(line)
        if perm and perm.group(1) not in allowed:
            store_contents = (
                front_page
                and number >= 3
                and lines[number - 3 : number]
                == ["  store:", "    permissions:", "      contents: write"]
            )
            if not store_contents:
                problems.append(f"line {number}: `{perm.group(1)}: write` is not in ALLOWED_WRITE")
        if line.strip() in {"permissions: write-all", "permissions: write-all # noqa"}:
            problems.append(f"line {number}: `permissions: write-all` is never allowed")
    # Scan every `run:` script, inline or block, for expressions that inject untrusted data.
    i = 0
    while i < len(lines):
        match = RUN_KEY.match(lines[i])
        if not match:
            i += 1
            continue
        base = indent(lines[i])
        script = [(i + 1, match.group(2))]
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or indent(lines[j]) > base):
            script.append((j + 1, lines[j]))
            j += 1
        for number, body in script:
            if UNSAFE_EXPR.search(body):
                problems.append(f"line {number}: secret or event data written into a run: script")
        i = j
    return [f"{path}: {p}" for p in problems]


def main() -> int:
    files = sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])
    if not files:
        print("no workflows found", file=sys.stderr)
        return 1
    problems = [p for f in files for p in check(f)]
    for problem in problems:
        print(f"::error::{problem}")
    print(f"checked {len(files)} workflow(s): {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
