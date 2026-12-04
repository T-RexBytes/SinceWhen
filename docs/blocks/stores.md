# Block: Stores

| | |
|---|---|
| **Kind** | Shared service |
| **Implements** | FR-BAK-01, FR-BAK-04, FR-CON-04 |
| **Refs** | PF §4, §13.4 · AR §10 · TRD §4, §10 |
| **Code** | `pipeline/stores/`, `pipeline/schemas/` |
| **Tasks** | T-M0-06, T-M1-01, T-M1-03, T-M4-01 |

## Purpose
The only way any block reads or writes persistent data. Guarantees every write is valid, keeps a last-known-good copy, enforces the 7-day rule, and recovers from corruption.

## Stores (`data` branch, checked out at `./data`)
| Store | File(s) | Written by | Retention |
|---|---|---|---|
| Source Registry | `registry/sources.json` (+ `.lkg`) | Steward | permanent |
| Story Memory | `memory/stories.json` (+ `.lkg`) | after A8 (approved stories) | 7 days |
| Edition Archive | `archive/index.json`, `archive/editions/<key>.json` | Publisher | 7 days |
| Status | `status.json` | Publisher, Watchdog | current only |
| Run Log | `logs/<key>.json` | all blocks via Orchestrator | 7 days |
| Quota Ledger | `quota/ledger.json` | AI layer | rolling windows |

Checkpoints are **not** stores; they're workflow artifacts holding small state only, never article text (orchestrator.md).

## API (per store)
```python
read() -> Model          # validates; on failure runs recover() once
write(model) -> None     # validate-then-swap
recover() -> Model       # current → .lkg → snapshot → rebuild (memory only)
prune(now) -> int        # 7-day rule; returns removed count
```

## Write protocol (TRD §10.2)
1. Serialise → `<file>.new`
2. Re-read, validate schema, check size bounds (e.g. registry ≥ 10 sources; edition ≤ 2 MB raw)
3. current → `<file>.lkg`; `.new` → current
4. Fail → delete `.new`, keep current, raise `ValidationError`

## Recovery (TRD §10.4)
At build start, `read()` each store: valid → use; invalid → `.lkg`; invalid → latest `snapshot-*` release asset (GitHub API, extract that file); Story Memory still missing → rebuild from `archive/editions/*.json` (every printed story with its facts and timeline). Each recovery logs `warn` with the step used.

## Story Memory write
After A8: for each approved **printed** story, upsert by ID: facts, timeline, `important`, `first_seen`, `updated`, `section`, headline. Forming stories are stored with `bar = forming` so a later edition can promote them. A memory story is the `Story` without its `brief` (`MemoryStory`, TRD §4.7).

## Commit
One commit per run at the end: `edition <key>` (or `steward <date>`, `watchdog <key>`), after `prune()` on every store with retention.

## Tests
- Corrupt-write → old copy kept
- Each recovery step in isolation
- Memory rebuild from fixture archive equals the original memory (ignoring brief text)
- Prune boundaries (exactly 7 days)
- Round-trip of every schema

## Done when
All tests pass, and a build started with a deliberately corrupted store recovers and completes.

## Don't
- Read or write `./data` outside this module
- Store article text or checkpoints in the `data` branch
