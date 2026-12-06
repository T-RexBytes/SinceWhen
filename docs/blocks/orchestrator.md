# Block: Orchestrator

| | |
|---|---|
| **Kind** | Automation |
| **Implements** | FR-PUB-03, FR-AI-03, FR-AI-04, FR-BAR-08, NFR-10 |
| **Refs** | PF §5.2, §9, §12 · AR §5, §7 · TRD §3, §5, §6.6–6.8, §9.1, §15.2 |
| **Code** | `pipeline/orchestrator.py`, `pipeline/__main__.py`, `pipeline/context.py`, `pipeline/clock.py` |
| **Tasks** | T-M1-02, T-M1-18, T-M1-21, T-M2-11, T-M2-12, T-M5-07, T-M6-02 |

## Purpose
Run agents A1 → A9 in order for one edition, save a checkpoint after each step, resume from checkpoints, respect the cutoff, choose the quality ladder level, and hand the edition to the Publisher.

## CLI
```
python -m pipeline build --edition <key> [--resume] [--dry-run] [--no-ai] [--fixtures <dir>]
python -m pipeline replay --edition <key>
```

## Steps
| # | Step | Checkpoint name |
|---|---|---|
| 0 | Start: validate config, recover stores (stores.md), load ledger, build `RunContext` | — |
| 1 | A1 Collector | `a1` |
| 2 | A2 Gatekeeper | `a2` |
| 3 | A3 Grouper | `a3` |
| 4 | A4 Verifier | `a4` |
| 5 | A5 Historian | `a5` |
| 6 | A6 Editor | `a6` |
| 7 | Choose quality level (TRD §6.6) | (inside `a6`) |
| 8 | A7 Writer | `a7` |
| 9 | A8 Auditor | `a8` |
| 10 | A9 Assembler | `a9` |
| 11 | Hand to Publisher | — |

## Behaviour
1. **Already staged?** If `archive/index.json` contains the key with a valid edition → log and exit 0.
2. **Resume:** list artifacts `ckpt-<key>-*` from this repo's recent runs (GitHub API, `actions: read`); load the latest consecutive checkpoint; start at the next step. Checkpoints hold only small state, hashes and bounded excerpts, so any full article text a later step needs is **re-fetched** (SafeFetcher, robots.txt) and checked against the checkpoint's hash; if the page changed or is gone, the affected step runs again with the excerpt fallback. With `--resume` and no checkpoints → start from step 1.
3. **Run each step:** check `ctx.now()` against the step budget and cutoff first. Call `agent.run(ctx, input)`. Validate the output schema. Upload the checkpoint artifact (1-day retention). **Never put article text, prompts or secrets in it**: the repository is public and any signed-in GitHub user can download workflow artifacts (TRD §9.1, SEC-06). Write the step's counts to the Run Log.
4. **Step failure:** retry the step once. If it fails again, commit the stores the run has (pending evidence, Story Memory changes, Run Log with the withheld outcome) to `data`, publish nothing, and exit non-zero (the Watchdog can resume).
5. **Deadline:** at `cutoff − 5 min`, stop A7/A8 work, mark unwritten stories for plain fallback, and go to A9. `DeadlineReached` is never an error exit.
6. **Quality level:** after A6, estimate the cost of A7 + A8 for the planned layout (TRD §6.6) against the active edition caps (`budget.yaml`: 150 calls / 380k tokens, or 90 / 250k when all three batching switches are on), pick the lowest level that fits, record it; re-check per story during A7.
7. **`--no-ai`:** the router returns `QuotaExhausted` for every job → all AI steps fall back (proves FR-AI-04).
8. **`--dry-run`:** the Publisher deploys to the test location; stores are written to a dry-run path, not the `data` branch.
9. **End:** write the Run Log and the ledger; exit 0.

## Inputs / outputs
- In: edition key, config, stores
- Out: a validated `Edition` (TRD §4.6) for the Publisher; Run Log; updated ledger; checkpoints

## Checkpoints: trade-off
Re-fetching article text on a resume costs build minutes, and a page may have changed. The alternative, the GitHub Actions cache (`actions/cache`, keyed by edition key and step), has no public download link, but pull-request runs can restore caches saved on `main`, so it is not used for article text unless the owner approves it (TRD §9.1).

## Security notes for the build workflow (`build.yml`, T-M1-20)
- Triggers: `schedule` and `workflow_dispatch` only. Never `pull_request`, `pull_request_target` or `push`.
- `environment: production`: the provider and deploy secrets live only there, and only `main` can use it.
- Dispatch inputs are never interpolated into `run:`. They are passed through `env:` and validated with a regex first (edition key `^[0-9]{4}-[0-9]{2}-[0-9]{2}-(daily|weekly)$`, calendar date and the scheduled kind for that date, booleans `true`/`false`).
- `contents: write` only in the job that writes `data`, and that grant is listed in `ALLOWED_WRITE` in `.github/scripts/check_workflows.py` when the workflow is added. `actions: read` for checkpoints.
- The build job checks out `main` only for code (the `data` branch is store content, never executed).

## Config
`budget.yaml` (step budgets, caps including `batching.edition_caps`, safety factor, ladder thresholds), `schedule.yaml` (one 06:30–07:45 IST build window). Both edition kinds use the daily slot. The IST date determines whether the key ends in `-daily` or `-weekly`.

## Logging
`build.start`, `build.resume {from_step}`, `step.start/end {block, counts, ms}`, `ladder.level {level, estimate, capacity}`, `deadline.reached`, `build.end {printed, forming, quality_level}`.

## Tests
- Kill after step 4, resume → identical edition to an uninterrupted run (fixtures, fixed clock), with article text re-fetched from fixtures
- No checkpoint payload contains article text beyond bounded excerpts
- Deadline at A7 → valid edition, unwritten stories in plain fallback
- Each ladder level reachable by limiting the fake ledger; Print/Forming decisions identical at every level (FR-BAR-08)
- `--no-ai` → valid edition
- Already-staged exit

## Done when
The full offline build from fixtures passes every FR-BAR and FR-CNT assertion (T-M1-21), and the resume and ladder tests pass.

## Don't
- Let any step decide the bar except A4
- Retry a step more than once (the Watchdog handles the rest)
- Hold large data in the `data` branch (checkpoints are artifacts)
- Put article text, prompts or secrets in a checkpoint artifact
