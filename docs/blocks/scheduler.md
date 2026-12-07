# Block: Scheduler

| | |
|---|---|
| **Kind** | Automation |
| **Implements** | FR-SCH-01, FR-SCH-02, FR-SCH-03, FR-SCH-04, FR-SCH-05 |
| **Refs** | PF §2, §5.1, §13.2 · AR §4 · TRD §9 |
| **Code** | `worker/trigger/` (primary) · `schedule:` blocks in `.github/workflows/*.yml` (backup) |
| **Tasks** | T-M1-20, T-M1-23, T-M5-01, T-M5-02, T-M5-09, T-M6-01 |

## Purpose
Start the build, watchdog checks and snapshot using the Worker as the primary timer. The build exits early once the day's edition is staged.

## Times
| Event | IST | UTC | Primary (Worker cron) | Backup (GitHub schedule) |
|---|---|---|---|---|
| Daily build | 6:30, 7:00, 7:30 AM | 01:00, 01:30, 02:00 | `0,30 1 * * *`, `0 2 * * *` | `47 0`, `17 1` and `17 2 * * *` |
| Watchdog before release | 7:45 AM | 02:15 | `15,45 2 * * *` | — |
| Watchdog after release | 8:15 AM | 02:45 | `15,45 2 * * *` | `0 3 * * *` |
| Snapshot | Sun 9:45 AM | Sun 04:15 | `15 4 * * SUN` | `45 4 * * 0` |

Stage by 7:45 AM and release at 8:00 AM IST, including Sunday. IST has no daylight saving. A second build is deferred and can return through configuration.

## Worker behaviour
1. `scheduled(event)` receives the cron string and time.
2. The four expressions in the table map to `build.yml`, `watchdog.yml` or `backup.yml`. An unknown expression fails without sending a request. The Steward timer is separate work.
3. **Edition key:** convert event time to IST; `kind` = `weekly` on Sunday and `daily` on other days. `morning` and `evening` are reserved; key = `YYYY-MM-DD-<kind>` (IST date).
4. Dispatch from `main`. Build gets `edition`, `dry_run: false`, and `timer: true`. Watchdog gets `edition` and `post_release` (true for the 8:15 AM check). Backup gets `dry_run: false`.
5. Retry twice on failure (2 s, 8 s). Log the outcome (status code only; never the token).

## Backup trigger behaviour
- On 2026-12-07 GitHub's build schedule started nine hours late. GitHub schedules are a fallback and can start hours later than the listed times.
- GitHub can disable scheduled workflows after 60 days without repository activity. The Worker also needs the workflows enabled. See RUNBOOK §5.7.
- For schedule events, the workflow computes the edition key itself (same rule as step 3).
- The build and backup share `data-branch`, so they run in sequence. When a build starts, it exits successfully at once if the key is already staged. The watchdog uses a separate group.

## Config
`config/schedule.yaml` defines one `editions.daily` slot for every IST date. Sunday's weekly uses the same times. The cron strings in the Worker and workflows must match the slot.

## Failure handling
| Failure | Result |
|---|---|
| Worker cron doesn't fire | GitHub's backup schedule may start the workflow later |
| Dispatch API fails 3 times | Backup schedule; Watchdog |
| Both fire | Concurrency + "already staged" check → one build |
| `GH_DISPATCH_TOKEN` expired | Dispatches fail (401); backups keep editions running; RUNBOOK §5.7 |

## Tests
- Worker: cron → workflow + inputs mapping; edition key at IST day boundaries, including the change to and from Sunday
- CI: Wrangler's cron strings match the Worker map and stay within the five-expression limit
- Pipeline: "already staged" exits 0 without work

## Done when
- A real Worker dispatch starts `build.yml` with the right key
- GitHub's backup schedules provide a chance to recover if a Worker dispatch fails
- Firing both produces exactly one build

## Don't
- Use local time anywhere except the IST key computation
- Put any logic other than dispatching in the Worker
