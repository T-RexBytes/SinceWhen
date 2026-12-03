# Block: A7 Writer

| | |
|---|---|
| **Kind** | Agent (AI) |
| **Implements** | FR-CNT-01 … FR-CNT-05, FR-CNT-07, FR-CNT-08, FR-SRC-08 |
| **Refs** | PF §6.7 · AR §8.7 · TRD §4.4–4.5, §6.6 · `PROMPTS.md` §0.3, §6 |
| **Code** | `pipeline/agents/a7_writer.py` |
| **Tasks** | T-M2-09 |

## Purpose
Write each story's headline, 3 bullets, brief and source lines, using only its evidence and labelled facts.

## Input → output
- In: layout + stories (facts, evidence items, timelines), quality level
- Out: stories with a **draft** (`headline`, `bullets`, `brief`, `sources[].why`), `ai_provider`, `written_by = ai`

## Order
Trending → each section in order by rank → Forming. The best quota goes to the most important stories.

## Per story
1. **What to write** (by quality level, PF §5.2):

| Level | Trending + sections ranks 1–5 | Section ranks 6–8 | Forming |
|---|---|---|---|
| 0 | full | full | full |
| 1 | full | full | card only (headline + bullets) |
| 2 | full | short brief | card only |
| 3 | full | short brief | card only |
| 4 | plain fallback for anything not yet written | | |

2. Build vars for `write_story`: section, facts with labels (`CONFIRMED` / `CLAIM by X` / `FIGURES DIFFER`), timeline (updates), evidence sources with relevant paragraphs (from A4), `short_brief`, `is_update`, `summary_of_change`, `reviewer_notes` (rewrites only).
3. Call `ctx.ai.run("write_story", vars)`; record `ai_provider`.
4. Map output to the story: `headline`, `bullets`, `brief.what/why`, `sources[].why` by `item_id`. `brief.numbers/confirmed/claimed` are filled from the facts by label (not by the AI).
5. Check the deadline before each story; at cutoff − 5 min stop and leave the rest for plain fallback.
6. `QuotaExhausted` / `ProviderError` after the whole chain → mark for plain fallback (A8 builds it).

## Rewrites
A8 may send a story back once with `reviewer_notes`. The rewrite uses the same job; the router may choose any provider in the chain.

## Logging
`write.story {id, level, provider, tokens, ms}`, `write.end {written, fallback_marked}`.

## Tests
- FakeProvider responses → correct mapping into the story
- Each quality level writes the right parts
- Deadline stops writing and marks the rest
- Discovery items never appear in vars

## Done when
Drafts validate on fixture editions, and (with A8) the fixture editions have zero unsupported names or numbers.

## Don't
- Fill `brief.confirmed` or `brief.claimed` from AI output (they come from labels)
- Pass discovery sources to the prompt
- Retry beyond the AI layer's own fallbacks
