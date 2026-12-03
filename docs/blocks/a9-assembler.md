# Block: A9 Assembler

| | |
|---|---|
| **Kind** | Agent (rules only) |
| **Implements** | FR-SEC-01, FR-SEC-02, FR-SEC-06, FR-PUB-05, FR-CNT-08 |
| **Refs** | PF §6.9 · AR §8.9 · TRD §4.6 |
| **Code** | `pipeline/agents/a9_assembler.py` |
| **Tasks** | T-M1-17 |

## Purpose
Build one finished, self-contained, validated edition.

## Input → output
- In: approved stories, layout (A6), run stats, quality level
- Out: `Edition` (TRD §4.6) → `editions/<key>.json` (staged by the Publisher)

## Steps
1. Re-apply the layout to approved stories only (dropped stories simply disappear; **no back-filling** from over-cap stories, which keeps the run deterministic).
2. Fill `key`, `kind`, `date` (IST), `release_at` (8:00:00 or 19:00:00 `+05:30` on the IST date), `built_at`, `quality_level`.
3. Fill `stats` from the Run Log counters.
4. Sections with zero stories stay in the map as empty lists; the site shows the empty-section line. If the Run Log shows every evidence source for that section unreachable, set `sections_unreachable: [SectionId]` (rendered the same way, FR-SEC-06).
5. Strip internal fields not needed by the site (item lists, scores) to keep the file small (≤ 120 KB gzip, TRD §11.6).
6. **Validate:** schema; no duplicate story IDs; section order; caps; every story has headline + 3 bullets + `written_by`; every source is evidence. Fail → `ValidationError` (the Orchestrator retries once).

## Logging
`assemble.end {printed, forming, size_bytes}`.

## Tests
- Fixture layouts → valid edition
- Duplicate ID → validation error
- Empty section kept as empty list
- Size budget on a full fixture edition

## Done when
Every fixture edition validates and the site renders it (T-M3-04).

## Don't
- Add stories that A8 dropped
- Include discovery sources
