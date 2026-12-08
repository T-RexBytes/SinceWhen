# AGENTS.md — How coding agents work on Since When

This file lives at the repository root. Keep `docs/AGENTS.md` identical. For tools that look for another file name, use the line `Read AGENTS.md before doing anything.`

Since When is a free automated newspaper, live since 2026-12-07. It prints only stories that independent sources confirm. Its scheduled paper is built without AI for an 8:00 AM IST release. Sunday's paper carries the weekly label. The seven-day week view is not built yet. The owner configures and reviews the paper.

---

## 1. Before every task

0. Read `docs/HANDOVER.md` for what runs live, the owner's decisions and lessons from live runs.
1. Read `docs/TASKS.md`. For backlog work, take **the first unfinished task whose dependencies are done**. Work on **one task at a time**.
2. Open the block spec named in the task (`docs/blocks/<block>.md`) and every section it references.
3. Note the requirement IDs on the task. Your work is done only when their acceptance checks pass.

## 2. Where to find things

| Need | File |
|---|---|
| A map of the documents | `docs/README.md` |
| What runs, owner decisions and branch status | `docs/HANDOVER.md` |
| Task status and acceptance checks | `docs/TASKS.md` |
| What the product must do | `docs/PRD.md` |
| Exact schemas, interfaces, rules, workflows, budgets | `docs/TRD.md` |
| Order of work inside an edition | `docs/ProcessFlow.md` |
| Where things run | `docs/Architecture.md` |
| How anything visible looks | `docs/Theme.md` |
| Fixed site text | `docs/CONTENT.md` |
| AI prompts | `docs/PROMPTS.md` |
| Setup and operations | `docs/RUNBOOK.md` |
| Seed outlets and ownership groups | `docs/SOURCES.md` |
| Detailed block specs | `docs/blocks/` |

When documents disagree: `PRD.md` decides *what*, `TRD.md` decides *how*, `Theme.md` decides *look*. Fix the other document in the same change and mention it in the commit.

## 3. Rules you must follow

These repeat `TRD.md` §0 and are not negotiable.

1. **One task, one block.** Don't change other blocks unless the task says so.
2. **Never weaken the bar.** Don't change the print decision, independence counting, fact labels or Auditor rules without the owner's written approval. All `FR-BAR` tests must keep passing.
3. **Schemas are contracts.** A schema change updates `TRD.md` §4, `pipeline/schemas/`, `site/src/types/` and affected block docs in the same change.
4. **Tests come with the code.** Rules: tests first. Coverage gates are in `TRD.md` §15.5.
5. **Never skip, disable or loosen a test** to make CI pass.
6. **No new dependency** unless it's listed in `TRD.md` §1. If you need one, stop and ask.
7. **No secrets** in code, logs, fixtures or commits. Secret names are in `TRD.md` §14.
8. **No network in tests.** Use `fixtures/` and the `FakeProvider`.
9. **Config, not constants.** Tunable values go in `config/`.
10. **Nothing from the banned style list** (`Theme.md` §1.2) may appear on the site. Stylelint enforces most of it; the rest is on you.
11. **Keep docs true.** If behaviour changes, update the matching docs in the same change.
12. **Small commits**: `<block>: <what> (<IDs>)`, e.g. `a4-verifier: figures-differ labelling (FR-BAR-05)`.

## 4. Stop and ask the owner when

- A requirement seems wrong, impossible or contradicts another document
- A free-tier limit or provider behaviour differs from what the docs assume
- A task needs a new dependency, secret, account or paid feature
- You'd have to touch the bar, Auditor rules or schemas outside the task
- Anything would cost money

Ask with: what you found, the options, and your recommendation.

## 5. Commands

Use `.github/workflows/ci.yml` for the CI checks. Run the pipeline commands from the repository root.

```bash
uv sync
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest --cov --cov-report=term --cov-report=json
uv run python tests/coverage_gates.py coverage.json
```

The offline build test uses fixtures in `tests/test_orchestrator.py`. The standalone `build --fixtures` and `replay` commands are not built yet. See `docs/RUNBOOK.md` §4.1 for a live preview.

Run the site commands from `site/`. The browser tests serve the built site locally.

```bash
npm ci
npm run lint
npm run typecheck
npm run test:coverage
npm run build
npm run e2e
```

Run the Worker commands from `worker/trigger/`.

```bash
npm ci
npm run typecheck
npm test
```

## 6. Definition of done (every task)

- [ ] The task's requirement checks pass
- [ ] `ruff`, `mypy`, ESLint, Stylelint and type checks pass
- [ ] All tests pass; coverage gates met
- [ ] No network calls in tests
- [ ] Docs updated if behaviour changed
- [ ] The task is marked done in `docs/TASKS.md` with the commit reference

## 7. Things that are easy to get wrong

- **Time:** store UTC; show IST; "now" only from `pipeline/clock.py`. Edition keys use the **IST** date.
- **Discovery sources** never appear in published `sources[]` and never confirm facts.
- **Trending stories** are not repeated in their sections.
- **No padding:** if 3 stories pass, print 3.
- **Headlines** must pass all 7 checks in `TRD.md` §7.8, including attribution for claims.
- **Site text** is inserted with `textContent`, never `innerHTML`.
- **No rounded corners, shadows or gradients**, ever.
