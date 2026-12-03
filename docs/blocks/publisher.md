# Block: Publisher

| | |
|---|---|
| **Kind** | Automation |
| **Implements** | FR-SCH-01, FR-PUB-01, FR-PUB-04, FR-CON-04 |
| **Refs** | PF §5.3, §13.6 · AR §11 · TRD §9.1, §9.6, §11.1–11.3, §11.7 |
| **Code** | `pipeline/publisher.py`, `.github/workflows/build.yml` (deploy steps), `.github/workflows/site.yml` |
| **Tasks** | T-M1-19, T-M3-11 |

## Purpose
Stage each edition with its exact release time and deploy the site + data to the main host and the mirror, so the edition appears at 8:00:00 / 7:00:00 IST with nothing deploying at that moment.

## CLI
```
python -m pipeline publish --edition <key> [--dry-run]
```

## Steps
1. Write `archive/editions/<key>.json` (validate-then-swap).
2. Update `archive/index.json`: add `{key, kind, release_at, path, printed}` at the top; remove entries older than 7 days (and their files).
3. Set `status.json` to `live` (clears an earlier delayed note for this slot).
4. Assemble the deploy folder: built site (`site/dist/`, from cache or built in the job) + `data/` (index, status, editions).
5. **Deploy main:** `wrangler pages deploy <folder> --project-name <project>` with `CF_API_TOKEN`, `CF_ACCOUNT_ID`.
6. **Deploy mirror:** upload the same folder as a GitHub Pages artifact and deploy (Actions Pages deployment).
7. Verify: fetch `data/index.json` from both hosts; the new key must be present. Missing on one host → retry that deploy once; still missing → log `error` (the Watchdog's post-release check reports it).
8. `--dry-run`: deploy to a separate test Pages project/branch, never the live hosts.

## Release (time gating, AR §11.2)
The site shows the newest edition whose `release_at ≤ server time`. The Publisher only has to stage before the release time. `release_at` always uses `+05:30`.

## `site.yml`
On pushes to `main` touching `site/**`: build the site, combine with the current `archive/` from the `data` branch, deploy to both hosts (steps 4–7). Never touches `data`.

## Logging
`publish.end {key, release_at, main_ok, mirror_ok, ms}`.

## Tests
- Index ordering and 7-day pruning
- `release_at` computed correctly for both kinds and around midnight UTC
- Dry run never targets live hosts (config test)
- Deploy-folder layout matches what the site expects (relative `data/` paths)

## Done when
After a build, both hosts list the new edition; the site switches at the release second in an end-to-end test with a mocked clock.

## Don't
- Deploy partial data (index pointing at a missing edition file)
- Deploy at release time (stage early; time gating does the release)
