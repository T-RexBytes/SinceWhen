# Block: Publisher

| | |
|---|---|
| **Kind** | Automation |
| **Implements** | FR-SCH-01, FR-PUB-01, FR-PUB-04, FR-CON-04, FR-WK-05 |
| **Refs** | PF §5.3, §13.6 · AR §11 · TRD §9.1, §9.6, §11.1–11.3, §11.7 |
| **Code** | `pipeline/publisher.py`, `.github/workflows/build.yml` (deploy steps) |
| **Tasks** | T-M1-19, T-M3-11, T-M4-06 |

## Purpose
Stage each edition with its exact release time and deploy the site + data to the main host and the mirror, for release at 8:00 AM IST, including Sunday. A late build can deploy after release.

## Entry points

`pipeline/publisher.py` provides `publish(stores, edition, now=...)` and `build_deploy_folder(stores, site_dir, out_dir)`. The CLI calls them through `python -m pipeline build`. A separate publish command is not built yet.

## Steps

1. Write the edition, update the index, prune expired editions, then write `status.json` as `live`. An edition needs at least one printed story. Withheld editions and pending Forming writes are not built yet.
2. Validate the current index and every indexed edition. Copy the built site and only the public index, status and indexed editions into the deploy folder. Redeploy uses those same strict reads.
3. The Orchestrator saves the staged Run Log. `build.yml` uploads the deploy folder for one day.
4. The Cloudflare job installs locked Wrangler dependencies and deploys to `main` for a real run or `preview` for a plain dry run. A production index check can warn and continue. An AI preview only produces the artifact.
5. After a successful main deploy, `commit-data` and `deploy-mirror` can run independently. The mirror uses the same deploy folder. The Watchdog workflow checks both hosts against the saved edition separately.

## Release (time gating, AR §11.2)

The site selects the latest indexed edition at or past its `release_at`. The usual staging target is 7:45 AM IST. Release time is 8:00 AM IST on the edition date, including Sundays. A late build may deploy after release.

## `site.yml`

An independent site deployment workflow is not built yet. The build workflow deploys the site with its edition data.

## Logging

The Orchestrator records the `publisher` step with edition and prune counts. Actions records each host deployment and any main index warning.

## Tests
- Index ordering and 7-day pruning
- `release_at` computed correctly for `daily` and `weekly` and across the Sunday IST boundary
- Dry run never targets live hosts (config test)
- Deploy-folder layout matches what the site expects (relative `data/` paths)

## Done when
After a build, both hosts list the new edition; the site switches at the release second in an end-to-end test with a mocked clock.

## Don't
- Deploy partial data (index pointing at a missing edition file)
- Deploy at release time (stage early; time gating does the release)
