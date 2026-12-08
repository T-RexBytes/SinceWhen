# Block: Orchestrator

> **Where things stand (2026-12-08):** this document is the full design, including parts that are not built yet. The live paper runs without AI. Not live yet: AI text, story memory and updates, re-checking of unconfirmed stories, the Sunday week view, checkpoints and resume. `TASKS.md` says what is built.

| | |
|---|---|
| **Kind** | Automation |
| **Implements** | FR-PUB-03, FR-AI-03, FR-AI-04, FR-BAR-08, NFR-10 |
| **Refs** | PF §5.2, §9, §12 · AR §5, §7 · TRD §3, §5, §6.6–6.8, §9.1, §15.2 |
| **Code** | `pipeline/orchestrator.py`, `pipeline/__main__.py`, `pipeline/context.py`, `pipeline/clock.py`, `pipeline/ai/ladder.py` |
| **Tasks** | T-M1-02, T-M1-18, T-M1-21, T-M2-11, T-M2-12, T-M5-07, T-M6-02 |

## Purpose
Run agents A1 → A9 in order for one edition, save a checkpoint after each step, resume from checkpoints, respect the cutoff, choose the quality ladder level, and hand the edition to the Publisher.

## CLI
```
python -m pipeline build --edition <key> [--resume] [--dry-run] (--no-ai | --ai) [--fixtures <dir>]
python -m pipeline replay --edition <key>
```

## First live version (2026-12-06)
These decisions describe the current build. `pipeline/orchestrator.py` builds one edition, `pipeline/publisher.py` stages it, and `.github/workflows/build.yml` runs it and deploys.
1. **No checkpoints and no resume.** A failed build is simply run again. On failure it publishes nothing, writes nothing to `data` (the workflow commits only after a good build), leaves the live site as it was and exits non-zero. This replaces "commit the stores and the withheld Run Log" in Behaviour step 4.
2. **Command** `python -m pipeline build [--edition <key>] [--dry-run] (--no-ai | --ai) [--data-dir data] [--site-dir site/dist] [--deploy-dir deploy]`. The build runs A1, A2, A3, A4, the plain writer (A8), A6, A9 and the Publisher in that order. Every story is `new` and the edition records quality level 4 (plain fallback text, TRD §6.6). The default key follows the time the build starts (`clock.edition_key_at`) and the schedule in `schedule.yaml`. The separate `--redeploy` mode lays out the editions already in the data folder after a hand edit.
3. **Order of the writer and the layout.** The plain writer runs before A6, so a story with no usable text never holds a slot that another confirmed story could have had: every Print candidate is written, Forming candidates in rank order until `forming_cap` of them succeed, then A6 lays out only the candidates that have text. The bar, A6's rules and A9's no-backfill rule are unchanged.
4. **Registry.** The Steward runs setup if the registry is missing, lacks an enabled seed ID, or its newest entry is older than `steward.yaml` `registry_max_age_days` (7). Failed feeds retain their IDs, so their failure alone does not trigger setup again. If setup is rejected, the build uses the existing registry.
5. **Already staged:** a real run whose key is in the index with a valid edition logs it and exits 0, building nothing. A dry run still builds. If no story printed, nothing is published and the exit code is 1.
6. **Late is better than missing:** the run deadline is the later of the cutoff and the start plus the step budgets, so a build that finishes after 8:00 still publishes.
7. **Dry run** works on a scratch copy of the data folder and produces a deploy folder for preview. The quota ledger is saved in scratch after any step with provider calls and again on exit. The next build starts from the persisted ledger it copied, so dry-run attempts still consume provider quota for the current window even though the next build's local ledger has no record of them.
8. **Not built yet:** Story Memory and pending Forming evidence are not saved (no A5), the weekly paper, `replay`, a separate `publish` command, and the `--fixtures` option.
9. **Job summary** lists section counts, dropped stories with reasons, failed sources and timings. AI dry runs also report calls and tokens by step and provider, how many A4 stories had matched facts, and how many facts received each label. The AI report contains counts only. The redactor scrubs credentials from summaries and returned errors in every mode, including redeploy.
10. **AI preview** requires `--ai --dry-run` until the owner approves a sample (T-M2-12). A4 extracts and labels facts under its step deadline. The plain writer, layout and edition use the rules-only candidates while the AI writing and audit path is under development. The router uses configured providers with keys, warns about unavailable providers, and switches off extraction if no configured provider can serve it. Provider failures and quota exhaustion leave the affected story without facts. `--no-ai` opens no provider clients and leaves the quota ledger untouched.

`build.yml` (first live version): `workflow_dispatch` (inputs `edition`, `dry_run` default true, `redeploy`) and `schedule` at 00:47, 01:17 and 02:17 UTC (06:17, 06:47, 07:47 IST); the later runs exit early once the edition is staged. The schedule runs only when the repository variable `PUBLISH_ENABLED` is `true`. Jobs: build (read-only) → deploy to Cloudflare Pages → commit `data` (`contents: write`) and the GitHub Pages mirror (`pages: write`, `id-token: write`). Only the Cloudflare deploy step reads secrets (`CF_API_TOKEN`, `CF_ACCOUNT_ID`).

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

### Ladder selector (T-M2-11)

The AI preview calls `pipeline.ai.ladder.select_level` after the final A6 layout and logs the selected level, remaining pool quota and remaining edition caps. The preview uses configured writing and review estimates. Below level 4, A7 drafts the selected stories and A8 audits them. Only approved drafts replace the plain text prepared before the layout, with the facts they were checked against. The layout and every Print or Forming decision are the same as without AI. With no approved draft the edition records level 4. When re-checking during writing, pass A6's layout, the latest Run Logs and the previous level. The estimate covers the remaining writer slots and pending audits, using the original section ranks to price short briefs. Estimated savings per card and short brief come from `budget.yaml`.

The selector reads A7's AI totals from the seven most recent Run Logs. It reads review and rewrite costs from the A8 step's `counts` entries `review_story_calls`, `review_story_tokens`, `rewrites_calls`, and `rewrites_tokens`. Jobs without measured use keep their configured defaults. Level 3 drops second review and keeps an allowance for rule-triggered rewrites. All estimates fit against an edition-scoped ledger snapshot with the safety factor, and against the active edition caps after subtracting prior attempts.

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
`build.start`, `build.resume {from_step}`, `step.start/end {block, counts, ms}`, `ladder.level {selected_level, remaining, edition_calls_left, edition_tokens_left}`, `deadline.reached`, `build.end {printed, forming, quality_level}`.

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
