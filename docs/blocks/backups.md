# Block: Backups

| | |
|---|---|
| **Kind** | Automation + shared rules |
| **Implements** | FR-BAK-01 … FR-BAK-04, FR-PUB-04, FR-SCH-03, FR-AI-04, NFR-08 |
| **Refs** | PF §12, §13 · AR §14 · TRD §9.4, §10 |
| **Code** | `.github/workflows/backup.yml`, `pipeline/backup.py`, `pipeline/restore_snapshot.py`, `pipeline/stores/recovery.py` |
| **Tasks** | T-M5-05, T-M5-06, T-M5-07 |

## Purpose
Every layer has a primary path and at least one backup, and **no backup ever relaxes the bar**. This spec covers the weekly snapshot and lists where every other backup lives, so the failure suite can test them all.

## Backup map (where each is implemented)
| Layer | Primary | Backups | Spec |
|---|---|---|---|
| Trigger | Worker cron | Late GitHub schedules and watchdog repair | scheduler.md, watchdog.md |
| Build | Step runs | Retry once → checkpoint resume | orchestrator.md |
| AI | Job's primary | Chain → quality ladder → plain fallback | ai-layer.md, a8-auditor.md |
| Sources | Many per section | Skip unreachable; `.lkg` registry; Steward rejects bad registries | a1-collector.md, source-steward.md |
| Edition | New edition | Previous paper stays live while the watchdog checks and requests repair | watchdog.md |
| Stores | Validate-then-swap | `.lkg` → snapshot → rebuild memory | stores.md |
| Site | Cloudflare Pages | GitHub Pages mirror | publisher.md |

## Weekly snapshot (`backup.yml`)
- **When:** the Worker starts it Sunday at 9:45 AM IST (`15 4 * * SUN`). GitHub has a later Sunday backup timer at 10:15 AM IST. A manual run defaults to a dry run and verifies a local archive without publishing, deleting or pushing anything.
- **Steps:**
  1. Check out `data`; create `data.tar.gz` of the whole tree.
  2. Create the pre-release `snapshot-YYYY-MM-DD` (IST date) with the archive and the tree ID in its notes. A retry can reuse the same day's release if its archive verifies against the current tree.
  3. Download the release asset and rebuild its Git tree. Continue only if the tree ID matches the snapshotted commit, including file names, contents and modes.
  4. Delete older snapshot releases and their tags, keeping the newest four.
  5. Replace `data` history with a single commit of the same tree. Git's lease lets the push proceed only if `data` still points to the snapshotted commit.
- **Concurrency:** uses `data-branch`, the same group as the build and other store writers.
- **Restore:** follow RUNBOOK §5.6. The restore command verifies the tree ID and adds a new commit on top of the current `data` branch.

## Failure suite (T-M5-07)
One test or forced-failure run per PF §12 row:
source unreachable · AI provider fails · all AI down · budget low · step crash · build doesn't start · cutoff reached · health check fails · too few stories · all evidence sources for a section down · store corrupted · bad registry · main host down.

Each records: what was forced, what happened, whether the bar decisions were unchanged.

## Tests
- Snapshot created, older ones pruned (against a test repo or mocked API)
- Restore from a snapshot asset reproduces the `data` tree
- Squash leaves the tree identical

## Done when
Every row of the failure suite passes and a full restore from a snapshot works.

## Don't
- Force-push any branch except `data`
- Squash before the snapshot is confirmed
