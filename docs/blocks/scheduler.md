# Block: Scheduler

| | |
|---|---|
| **Kind** | Automation |
| **Implements** | FR-SCH-01, FR-SCH-02, FR-SCH-03, FR-SCH-04, FR-SCH-05 |
| **Refs** | PF §2, §5.1, §13.2 · AR §4 · TRD §9 |
| **Code** | `worker/trigger/` (primary) · `schedule:` blocks in `.github/workflows/*.yml` (backup) |
| **Tasks** | T-M1-20, T-M1-23, T-M5-01, T-M5-02, T-M5-09, T-M6-01 |

## Purpose

Start edition builds through GitHub Actions. Cloudflare runs the primary timer.

## Times

| Event | IST | Trigger |
|---|---|---|
| Build | 6:30, 7:00, 7:30 AM | Deployed Worker |
| Backup build | 6:17, 6:47, 7:47 AM | GitHub schedule |
| Release | 8:00 AM | Reader site time gate |
| Watchdog | 7:45, 8:15 AM | Worker code on this branch, undeployed |
| Backup watchdog check | 8:30 AM | GitHub schedule |
| Snapshot | Sunday 9:45 AM | Worker code on this branch, undeployed |
| Backup snapshot timer | Sunday 10:15 AM | GitHub schedule |

A successful backup run has yet to be observed. Sunday's build uses the `weekly` key. The scheduled Source Steward is not built yet.

## Worker behaviour

Cloudflare still runs the older build-only Worker. On this branch, `worker/trigger/src/index.ts` maps the four cron expressions in `wrangler.jsonc` to three workflows. It posts to GitHub on `main`, retries after 2 and 8 seconds, and logs the result. Build dispatches carry the IST edition key, `dry_run: false` and `timer: true`. Watchdog dispatches carry the key and set `post_release` for the second check. Backup dispatches set `dry_run: false`.

## Backup trigger behaviour

GitHub's own build schedule can start hours late. Scheduled builds and dispatches with `timer: true` require `PUBLISH_ENABLED=true`. A manual build without the timer flag bypasses this switch. A real build exits successfully when the date already has a valid staged edition. Builds and snapshots share the `data-branch` concurrency group.

## Config

`config/schedule.yaml` defines the edition window. Actual triggers come from the deployed Worker and the cron expressions in GitHub workflows.

## Failure handling

When a morning run fails, a later build can start from the beginning. Checkpoint resume is not built yet. A missing or expired `GH_DISPATCH_TOKEN` stops Worker dispatches. A disabled GitHub workflow also rejects dispatches. See RUNBOOK §5.7.

## Tests

Worker tests cover edition keys, cron routing, request inputs and retry behaviour. The build workflow tests cover the dispatch switches and permissions.

## Done when

The build timers dispatch the right edition from the IST date. The new Watchdog and snapshot timer code is on this branch. Its deployment is unverified because the older Worker is still live.

## Don't
- Use local time anywhere except the IST key computation
- Put any logic other than dispatching in the Worker
