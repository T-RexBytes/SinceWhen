# Block: Scheduler

| | |
|---|---|
| **Kind** | Automation |
| **Implements** | FR-SCH-01, FR-SCH-02, FR-SCH-03, FR-SCH-04, FR-SCH-05 |
| **Refs** | PF §2, §5.1, §13.2 · AR §4 · TRD §9 |
| **Code** | `worker/trigger/` (primary) · `schedule:` blocks in `.github/workflows/*.yml` (backup) |
| **Tasks** | T-M1-20, T-M1-23, T-M5-01, T-M5-02, T-M5-09, T-M6-01 |

## Purpose
Start every build, watchdog check, Steward run and snapshot at the right time, from two independent triggers, without ever starting the same edition twice.

## Times
| Event | IST | UTC | Primary (Worker cron) | Backup (GitHub schedule) |
|---|---|---|---|---|
| Daily build | 6:30, 7:00, 7:30 AM | 01:00, 01:30, 02:00 | `0,30 1 * * *`, `0 2 * * *` | `47 0`, `17 1` and `17 2 * * *` |
| Watchdog | 7:50 AM | 02:20 | `20 2 * * *` | `25 2 * * *` |
| Post-release check | 8:10 AM | 02:40 | — | `40 2 * * *` |
| Steward | Sun 9:00 AM | Sun 03:30 | `30 3 * * 0` | `45 3 * * 0` |
| Snapshot | Sun 9:45 AM | Sun 04:15 | — | `15 4 * * 0` |

Stage by 7:45 AM and release at 8:00 AM IST, including Sunday. IST has no daylight saving. A second build is deferred and can return through configuration.

## Worker behaviour
1. `scheduled(event)` receives the cron string and time.
2. Map: `0,30 1 * * *` and `0 2 * * *` → `build.yml` (three tries, one paper, since 2026-12-07). Later: `20 2 * * *` → `watchdog.yml`; `30 3 * * 0` → `steward.yml` with `mode: weekly`.
3. **Edition key:** convert event time to IST; `kind` = `weekly` on Sunday and `daily` on other days. `morning` and `evening` are reserved; key = `YYYY-MM-DD-<kind>` (IST date).
4. `POST https://api.github.com/repos/t-rexbytes/SinceWhen/actions/workflows/<file>/dispatches` with `{"ref":"main","inputs":{"edition":"<key>","dry_run":"false","timer":"true"}}` and headers `Authorization: Bearer <GH_DISPATCH_TOKEN>`, `Accept: application/vnd.github+json`, `User-Agent: SinceWhen-Trigger`.
5. Retry twice on failure (2 s, 8 s). Log the outcome (status code only; never the token).

## Backup trigger behaviour
- On 2026-12-07 GitHub's schedule did not fire at all, so it is a backup only. The Steward backup runs 15 minutes after the primary. The Watchdog backup time is in the table above.
- For schedule events, the workflow computes the edition key itself (same rule as step 3).
- The build exits successfully at once if the key is already **staged** (`archive/index.json`) or a build for it is running (`concurrency` group `build-<key>`).

## Config
`config/schedule.yaml` defines one `editions.daily` slot for every IST date. Sunday's weekly uses the same times. The cron strings in the Worker and workflows must match the slot.

## Failure handling
| Failure | Result |
|---|---|
| Worker cron doesn't fire | Backup schedule starts the build 15 minutes later |
| Dispatch API fails 3 times | Backup schedule; Watchdog |
| Both fire | Concurrency + "already staged" check → one build |
| `GH_DISPATCH_TOKEN` expired | Dispatches fail (401); backups keep editions running; RUNBOOK §5.7 |

## Tests
- Worker: cron → workflow + inputs mapping; edition key at IST day boundaries, including the change to and from Sunday
- CI: cron strings in Worker and workflows match `schedule.yaml`
- Pipeline: "already staged" exits 0 without work

## Done when
- A real Worker dispatch starts `build.yml` with the right key
- With the Worker disabled, the backup schedule produces an on-time edition
- Firing both produces exactly one build

## Don't
- Use local time anywhere except the IST key computation
- Put any logic other than dispatching in the Worker
