# Block: Stores

| | |
|---|---|
| **Kind** | Shared service |
| **Implements** | FR-BAK-01, FR-BAK-04, FR-CON-04/05, FR-WK-05 |
| **Refs** | PF §4, §13.4 · AR §10 · TRD §4, §10 |
| **Code** | `pipeline/stores/`, `pipeline/schemas/` |
| **Tasks** | T-M0-06, T-M1-01, T-M1-03, T-M4-01, T-M4-05, T-M4-06 |

## Purpose
The store layer validates reads and writes, keeps last-known-good copies and prunes retained records.

## Stores (`data` branch, checked out at `./data`)
| Store | File(s) | Written by | Retention |
|---|---|---|---|
| Source Registry | `registry/sources.json` (+ `.lkg`) | Steward | permanent |
| Story Memory | `memory/stories.json` (+ `.lkg`) | `MemoryStore.save_edition()` when called directly | 7 days |
| Edition Archive | `archive/index.json`, `archive/editions/<key>.json` | Publisher | 7 days |
| Status | `status.json` | Publisher | current only |
| Run Log | `logs/<key>.json` | all blocks via Orchestrator | 7 days |
| Quota Ledger | `quota/ledger.json` | AI layer | rolling windows |

Pending Forming evidence, withheld snapshots and checkpoint artifacts are not built yet.

## API (per store)

`StoreFile.read()` validates and may recover. `read_strict()` validates only the current file. `write()` validates before replacing it. `Stores.prune(now)` prunes archive, logs and memory.

## Write protocol (TRD §10.2)
1. Serialise → `<file>.new`
2. Re-read, validate schema, check size bounds (e.g. registry ≥ 10 sources; edition ≤ 2 MB raw)
3. current → `<file>.lkg`; `.new` → current
4. Fail → delete `.new`, keep current, raise `ValidationError`

## Recovery (TRD §10.4)

A normal read tries the current file, `.lkg`, then any snapshot or rebuild callback passed to `Stores.open()`. The build does not supply callbacks or run `recover_all()`. The ledger can start empty under its conservative allowance. Automatic download of a release snapshot is not built yet. Whole-tree recovery uses the manual restore in RUNBOOK §5.6.

## Story Memory write

`remember()` keeps approved Print stories. `MemoryStore.save_edition(stories, now)` applies and saves them. Records are `Story` without `brief`. Updates keep earlier facts and their item IDs within the fact cap. The build does not call `save_edition()`.

## Commit

The build stages its edition and Run Log, then prunes. After a good real Cloudflare deploy, the workflow commits changed stores as `edition <key>`.

## Tests
- Corrupt-write → old copy kept
- Each recovery step in isolation
- Memory recovery with an injected rebuild callback
- Prune boundaries (exactly 7 days)
- Round-trip of every schema

## Done when

Tests cover store validation, failed writes, recovery and retention.

## Don't
- Read or write `./data` outside this module
- Store article text or checkpoints in the `data` branch
