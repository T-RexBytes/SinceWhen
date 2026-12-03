# Block: Backups

| | |
|---|---|
| **Kind** | Automation + shared rules |
| **Implements** | FR-BAK-01 … FR-BAK-04, FR-PUB-04, FR-SCH-03, FR-AI-04, NFR-08 |
| **Refs** | PF §12, §13 · AR §14 · TRD §9.4, §10 |
| **Code** | `.github/workflows/backup.yml`, `pipeline/stores/recovery.py` |
| **Tasks** | T-M5-05, T-M5-06, T-M5-07 |

## Purpose
Every layer has a primary path and at least one backup, and **no backup ever relaxes the bar**. This spec covers the weekly snapshot and lists where every other backup lives, so the failure suite can test them all.

## Backup map (where each is implemented)
| Layer | Primary | Backups | Spec |
|---|---|---|---|
| Trigger | Worker cron | GitHub schedule +15 min → Watchdog resume | scheduler.md, watchdog.md |
| Build | Step runs | Retry once → checkpoint resume | orchestrator.md |
| AI | Job's primary | Chain → quality ladder → plain fallback | ai-layer.md, a8-auditor.md |
| Sources | Many per section | Skip unreachable; `.lkg` registry; Steward rejects bad registries | a1-collector.md, source-steward.md |
| Edition | New edition | Previous stays live + delayed note | watchdog.md |
| Stores | Validate-then-swap | `.lkg` → snapshot → rebuild memory | stores.md |
| Site | Cloudflare Pages | GitHub Pages mirror | publisher.md |

## Weekly snapshot (`backup.yml`)
- **When:** Sunday 9:45 AM IST (`15 4 * * 0`), and on manual dispatch.
- **Steps:**
  1. Check out `data`; create `data.tar.gz` of the whole tree.
  2. Create release `snapshot-YYYY-MM-DD` (IST date) with the archive as an asset; mark it as a pre-release so it doesn't look like a product release.
  3. Delete `snapshot-*` releases beyond the newest 4.
  4. **Squash history:** create an orphan commit of the current `data` tree and force-push it to `data` (this branch only), so the repo never grows with old editions.
- Steps 3–4 run only if step 2 succeeded.
- **Concurrency:** shares a group with `build.yml` and `steward.yml` for the `data` branch, so it never runs alongside a commit to `data`.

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
