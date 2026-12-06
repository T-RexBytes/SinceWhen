# Block: A9 Assembler

| | |
|---|---|
| **Kind** | Agent (rules only) |
| **Implements** | FR-SEC-01, FR-SEC-02, FR-SEC-06, FR-PUB-05, FR-CNT-08, FR-SRC-02, FR-WK-01..05 |
| **Refs** | PF §6.9 · AR §8.9 · TRD §4.6 |
| **Code** | `pipeline/agents/a9_assembler.py` |
| **Tasks** | T-M1-17, T-M4-06 |

## Purpose
Build one finished, self-contained, validated edition.

## Input → output
- In: `run(ctx, AssemblyInput)` takes approved stories, the A6 `Layout` (ordered story IDs), Run Log counters and unreachable sections, quality level, `evidence_urls` (`Mapping[ItemId, str]` of authoritative evidence URLs from upstream), `built_at` (a UTC `datetime` captured once by the caller and reused on retry or replay), and edition archives on Sunday.
- Out: `Edition` (TRD §4.6) → `editions/<key>.json` (staged by the Publisher)

## Steps
1. Re-apply the layout to approved stories only (dropped stories simply disappear; **no back-filling** from over-cap stories, which keeps the run deterministic).
2. Fill `key`, `kind`, `date` (IST), `release_at` (8:00:00 `+05:30` on the IST date), `built_at`, `quality_level`.
3. Fill `stats` from the Run Log counters and count the stories that actually appear in Print and Forming.
4. Sections with zero stories stay in the map as empty lists; the site shows the empty-section line. If the Run Log shows every evidence source for that section unreachable, set `sections_unreachable: [SectionId]` (rendered the same way, FR-SEC-06).
5. Measure the JSON with the archive writer's formatting and enforce `stores.yaml`'s `edition_max_bytes` on the raw bytes and the 120,000-byte gzip limit (TRD §11.6). Stories carry the TRD §4.4 fields, including `item_ids` and `rank_score` for rebuilding Story Memory (TRD §10.4).
6. Validate the `Edition` schema (TRD §4.6) and the caps from `sections.yaml`. Every source reference must use a known evidence item ID and its exact URL, and every fact source ID must be a known evidence item ID (FR-SRC-02). On failure, raise `ValidationError` (the Orchestrator retries once).

## Sunday
The schema accepts Sunday's normal content with `week` absent or `null`. T-M4-06 assembles the week view.

Use `weekly` for Sunday's only edition and `daily` on other days. Sunday's layout is **Today**, **The week**, **Still forming** (up to 5 unconfirmed cards). For `week`, read the 7 IST dates ending Sunday. Take the latest approved print version per story ID, rank the important stories by archived score, and copy each with its timeline. Skip any story already in Today and skip prior recap copies. Read only approved stories from validated snapshots, including withheld snapshots. Keep the edition within the existing size budget and each story ID in one part. The week step makes zero AI calls.

## Logging
`assemble.end {printed, forming, size_bytes}` records the gzipped size in bytes.

## Tests
- Fixture layouts → valid edition
- Duplicate ID → validation error
- Empty section kept as empty list
- Size budget on full daily and weekly fixtures
- Sunday parts and order; latest approved versions with timelines; no duplicates or Forming stories in `week`; zero AI calls for `week`

## Done when
Every fixture edition validates and the site renders it (T-M3-04).

## Don't
- Add stories that A8 dropped
- Include discovery sources
