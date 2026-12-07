# AGENTS.md — How coding agents work on Since When

> **Location:** this file lives at the **repository root**. A copy of the same content is kept in `docs/AGENTS.md`. Tools that look for a different file name (for example `CLAUDE.md` or `.cursorrules`) should get a one-line file pointing here: `Read AGENTS.md before doing anything.`

You are building **Since When**: a free, fully automated newspaper that publishes one daily paper at 8:00 AM IST and a weekly paper on Sunday, and prints only stories that independent sources confirm. The owner configures and reviews; you write the code.

---

## 1. Before every task

0. New here? Read `docs/HANDOVER.md`: what runs live, the owner's decisions, what was learned and the order of work.
1. Read `docs/TASKS.md` and take **the first task whose dependencies are done** and that isn't marked done. Work on **one task at a time**.
2. Open the block spec named in the task (`docs/blocks/<block>.md`) and every section it references.
3. Note the requirement IDs on the task. Your work is done only when their acceptance checks pass.

## 2. Where to find things

| Need | File |
|---|---|
| What the product must do | `docs/PRD.md` |
| Exact schemas, interfaces, rules, workflows, budgets | `docs/TRD.md` |
| Order of work inside an edition | `docs/ProcessFlow.md` |
| Where things run | `docs/Architecture.md` |
| How anything visible looks | `docs/Theme.md` |
| Fixed site text | `docs/CONTENT.md` |
| AI prompts | `docs/PROMPTS.md` |
| Setup and operations | `docs/RUNBOOK.md` |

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

```bash
# Pipeline
uv sync
uv run ruff format . && uv run ruff check .
uv run mypy pipeline
uv run pytest
uv run python -m pipeline build --edition 2026-12-04-daily --fixtures fixtures/ --dry-run --no-ai
uv run python -m pipeline replay --edition <key>

# Site
cd site && npm ci
npm run dev           # serves a fixture edition
npm run lint && npm run typecheck
npm run test          # Vitest
npm run e2e           # Playwright: layout, accessibility, performance

# Trigger Worker
cd worker/trigger && npm ci && npm test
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
