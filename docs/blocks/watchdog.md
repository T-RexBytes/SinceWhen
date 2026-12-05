# Block: Watchdog

| | |
|---|---|
| **Kind** | Automation |
| **Implements** | FR-PUB-02, FR-SCH-03, NFR-01, NFR-08 |
| **Refs** | PF §5.4, §13.2, §13.6 · AR §12 · TRD §9.2 |
| **Code** | `pipeline/watchdog.py`, `.github/workflows/watchdog.yml` |
| **Tasks** | T-M5-03 |

## Purpose
Make sure every edition is staged before release; resume a failed build if there's time; otherwise keep the previous edition live with a delayed note.

## CLI
```
python -m pipeline watchdog --edition <key>                 # 7:50 AM IST
python -m pipeline watchdog --edition <key> --post-release  # 8:10 AM IST
```

## Pre-release check
```
staged and valid?                         → log ok, exit
build running (Actions API)?              → wait, re-check every 60 s until 7:58 AM
build failed or never ran, time remains?  → dispatch build.yml {edition, resume: true}; wait, re-check
nothing valid at 7:58 AM?             → write status.json = delayed; deploy data/status.json to both hosts
```
- "Valid" = edition file exists, passes schema, ≥ 1 printed story from this build (Today on Sunday), `release_at` correct.
- At most **one** resume dispatch per edition.
- Delayed message comes from `CONTENT.md` (`state.delayed`), filled with the expected and the shown editions.

## Post-release check
- Fetch `data/index.json` from both hosts. Confirm the new key and the same edition hash on both, or confirm the delayed status.
- Record `on_time: true|false` in the Run Log (feeds NFR-01 reporting).
- If the edition was delayed but later staged by the resume, keep its data on `data`; the next scheduled paper takes the next public slot.

## Permissions
`contents: write` (status.json, Run Log), `actions: write` (dispatch resume).

## Logging
`watchdog.check {key, state, action}`, `watchdog.post {key, main_ok, mirror_ok, on_time}`.

## Tests
- Each branch of the decision table with a mocked Actions API and clock
- Only one resume dispatch
- Delayed status deploys only `status.json`, leaving the previous edition untouched

## Done when
Forced-failure runs show: resume works when there's time; delayed note appears when there isn't; the previous edition stays live.

## Don't
- Build editions itself
- Dispatch more than one resume
