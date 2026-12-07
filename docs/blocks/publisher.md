# Block: Publisher

| | |
|---|---|
| **Kind** | Automation |
| **Implements** | FR-SCH-01, FR-PUB-01, FR-PUB-04, FR-CON-04, FR-WK-05 |
| **Refs** | PF §5.3, §13.6 · AR §11 · TRD §9.1, §9.6, §11.1–11.3, §11.7 |
| **Code** | `pipeline/publisher.py`, `.github/workflows/build.yml` (deploy steps), `.github/workflows/site.yml` |
| **Tasks** | T-M1-19, T-M3-11, T-M4-06 |

## Purpose
Stage each edition with its exact release time and deploy the site + data to the main host and the mirror, so the edition appears at 8:00:00 IST (weekly on Sunday) with nothing deploying at that moment.

## CLI
```
python -m pipeline publish --edition <key> [--dry-run]
```

## Steps
1. Save Story Memory and pending Forming evidence even if release is withheld.
2. Write a releasable paper to `archive/editions/<key>.json`. For a withheld paper, write `archive/withheld/<key>.json` and keep it outside the published index and deploy folder. Use validate-then-swap either way.
3. For a releasable edition, update `archive/index.json`: add `{key, kind, release_at, path, printed}` at the top; remove entries older than 7 days (and their files).
4. Set `status.json` to `live` (clears an earlier delayed note for this slot).
5. Assemble the deploy folder: built site (`site/dist/`, from cache or built in the job) + `data/` (index, status, editions).
6. **Deploy main:** `wrangler pages deploy <folder> --project-name <project>` with `CF_API_TOKEN`, `CF_ACCOUNT_ID`.
7. **Deploy mirror:** upload the same folder as a GitHub Pages artifact and deploy (Actions Pages deployment).
8. Verify: fetch `data/index.json` from both hosts; the new key must be present and both edition files must have the same hash. Missing on one host → retry that deploy once; still missing → log `error` (the Watchdog's post-release check reports it).
9. `--dry-run`: deploy to a separate test Pages project/branch, never the live hosts.

## First live version (2026-12-06)
These decisions override the Steps above until the Watchdog and `site.yml` exist.
- `pipeline/publisher.py` writes `archive/editions/<key>.json`, then `archive/index.json` (newest first, entries older than 7 days pruned with their files), then `status.json`, all through the store layer, and builds the deploy folder: `site/dist` plus `data/` (`index.json`, `status.json` and only the editions the index lists). The Orchestrator then writes the Run Log with `staged_at`. There is no separate `publish` command yet.
- Deploying is done by `build.yml`, never by Python. Main host: Cloudflare Pages project `since-when`. The deploy job installs `wrangler@4.171.0` from the manifests under `.github/deploy/` with `npm ci --ignore-scripts` before the step with Cloudflare credentials, which calls the installed binary. A dry run deploys only to the Cloudflare branch `preview` (`https://preview.since-when.pages.dev`), writes nothing to `data` and never touches GitHub Pages. A real run deploys to the production branch `main`, then commits `data`, and in a separate job deploys the same folder to GitHub Pages; a mirror failure does not undo the main deploy.
- Not done yet: the post-deploy check that both hosts hold the same hash (the workflow only warns if the production index does not list the new key), the Watchdog, `site.yml`.
- A withheld edition does not exist in this version: with nothing printed, nothing is written or deployed.

## Release (time gating, AR §11.2)
The site shows the newest edition whose `release_at ≤ server time`. The staging cutoff is 7:45 AM IST. `release_at` always uses `+05:30`.

## `site.yml`
On pushes to `main` touching `site/**`: build the site, combine with the current `archive/` from the `data` branch, deploy to both hosts (steps 5–8). Never touches `data`.

## Logging
`publish.end {key, release_at, main_ok, mirror_ok, ms}`.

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
