# Block: Watchdog

| | |
|---|---|
| **Kind** | Automation |
| **Implements** | FR-PUB-02, FR-SCH-03, NFR-01, NFR-08 |
| **Refs** | PF §5.4, §13.2, §13.6 · AR §12 · TRD §9.2 |
| **Code** | `pipeline/watchdog.py`, `.github/workflows/watchdog.yml` |
| **Tasks** | T-M5-03 |

## Purpose

Check the saved edition and both public hosts. The GitHub workflow can run manually or at 8:30 AM IST. The branch's Worker adds 7:45 and 8:15 AM IST checks, but Cloudflare still runs the older build-only Worker.

## CLI

```sh
python -m pipeline watchdog [--edition KEY] [--post-release]
```

The CLI uses `GITHUB_TOKEN`. The workflow runs on `main` when `PUBLISH_ENABLED=true`. It uses `contents: read`, `actions: write` and the `watchdog` concurrency group.

## Checks and repair

- Read the index and edition at the saved `data` commit and on each host. Check the key, release time and a nonzero printed count. Compare the saved and served edition hashes.
- Before release, recheck at most once a minute while a build is queued or running. When idle, dispatch a build for an invalid or missing saved edition or a redeploy for a missing or different host copy.
- Send at most one repair of each kind per edition. The build run name records the attempt, including failed or cancelled repairs.
- In post-release mode, an unhealthy result fails the workflow even when it requests a repair. A check explicitly requested before release in that mode fails. Failure email depends on GitHub notification settings.
- A delayed status write and a saved on-time result are not built yet. The Watchdog reports to the workflow log.

## Tests

Offline tests cover matching and missing copies, queued builds, repair dispatch and deduplication, and the post-release failure result.
