# Block: Watchdog

| | |
|---|---|
| **Kind** | Automation |
| **Implements** | FR-PUB-02, FR-SCH-03, NFR-01, NFR-08 |
| **Refs** | PF §5.4, §13.2, §13.6 · AR §12 · TRD §9.2 |
| **Code** | `pipeline/watchdog.py`, `.github/workflows/watchdog.yml` |
| **Tasks** | T-M5-03 |

## Purpose
Check that the paper is staged and that both sites can serve it. Ask the build workflow to repair a missing paper or deployment.

## CLI
```
python -m pipeline watchdog [--edition KEY]                 # 7:45 AM IST
python -m pipeline watchdog [--edition KEY] --post-release  # 8:15 AM IST
```

## Pre-release check
- Read `archive/index.json` and the edition file from one commit on `data`. Validate both, check the scheduled release time and require at least one printed story from this edition (Today on Sunday).
- Check each site's public index and copy of the edition. The edition file must match the copy on `data`.
- If a build is queued or running, recheck every minute until release. Otherwise a missing or invalid edition prompts a fresh build and a missing or different site copy prompts a redeploy. Both requests use the publishing switch.
- The Actions run names record the watchdog's requests. Each edition gets at most one build request and one redeploy request across both checks.

## Post-release check
- Check again at 8:15 AM IST. A missing or different edition fails the run with a one-line explanation for GitHub's failure notification. If there is no build in progress and a repair attempt is still available, request it before failing. A late build can still publish the same day's paper.
- GitHub has an 8:30 AM backup check. Its start time can slip by hours. The Worker provides both primary checks.
- The previous paper stays visible on any site that lacks the new edition. The delayed site notice and Run Log timing are still pending. The existing redeploy only republishes status already on `data`. T-M5-03 stays open for the delayed notice.

## Permissions
`contents: read` for the archive and `actions: write` to ask GitHub to run a repair. The watchdog uses the built-in `GITHUB_TOKEN`. It uses its own concurrency group so it can wait while `data-branch` is busy.

## Logging
The workflow log shows the edition, which checks failed and whether a repair was requested.

## Tests
- Offline tests cover a healthy edition, a queued build, each repair and its deduplication, mismatched copies and the failure alert.

## Done when
The checks identify a missing paper or site copy, request the appropriate repair once and report any edition still missing after release. The delayed site notice remains an outstanding acceptance check.

## Don't
- Build editions itself
- Write an edition or status file
