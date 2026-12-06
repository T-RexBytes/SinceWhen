# Block: A7 Writer

| | |
|---|---|
| **Kind** | Agent (AI) |
| **Implements** | FR-CNT-01 … FR-CNT-05, FR-CNT-07, FR-CNT-08, FR-SRC-08 |
| **Refs** | PF §6.7 · AR §8.7 · TRD §4.4–4.5, §6.6, §6.8 · `PROMPTS.md` §0.3, §0.4, §6 |
| **Code** | `pipeline/agents/a7_writer.py` |
| **Tasks** | T-M2-09, T-M2-19 |

## Purpose
Write each story's headline, 3 bullets, brief and source lines. Labelled facts supply the statements, and evidence provides wording and context.

## Input → output
- In: layout + stories (facts, evidence items, timelines), quality level
- Out: drafts keyed by story ID (`headline`, `bullets`, `brief`, `sources[].why`, `ai_provider`, `writer_slot`, `writer_maker`, `written_by = ai`) and the IDs marked for plain fallback. A8 decides what can be published.

## Order
Trending → each section in order by rank → Forming. The best quota goes to the most important stories. **This order is a requirement:** the top Gemini model (3.8 Flash) has only about 8 calls per edition (`docs/blocks/ai-layer.md`, "Routing at measured limits"), so A7 must write in importance order and never in arrival or ID order, so those calls reach the first stories.

## Per story
1. **What to write** (by quality level, PF §5.2). Only stories that will be shown are written, so Forming means the top 5 Forming stories. The Forming column is the same as the ladder in PF §5.2: **full write at level 0** (FR-CNT-01 and FR-CNT-05 give every story a full brief), **card only from level 1** (a degradation sanctioned by FR-AI-03):

| Level | Trending + sections ranks 1–5 | Section ranks 6–8 | Forming |
|---|---|---|---|
| 0 | full | full | full |
| 1 | full | full | card only (headline + bullets) |
| 2 | full | short brief | card only |
| 3 | full | short brief | card only |
| 4 | plain fallback for anything not yet written | | |

2. Build vars for `write_story`: section, facts with labels (`CONFIRMED` / `CLAIM by X` / `FIGURES DIFFER`), timeline (updates), evidence sources with relevant paragraphs (from A4), `short_brief`, `is_update`, `summary_of_change`, `reviewer_notes` (rewrites only).
   - A story with no labelled facts, or whose fact citations cannot be resolved to eligible evidence, goes straight to plain fallback.
3. Call `ctx.ai.run("write_story", vars)`; record `ai_provider` and the writer's model slot (A8 excludes the writer's provider and maker).
   - Default context: the full paragraph budget. With `batching.short_writer_context` on (default off), send the verified facts plus the best `writer_context_tokens` (~900) of the de-duplicated paragraphs. Turn it on only if the eval harness scores it at or above the baseline.
4. Map output to the story: `headline`, `bullets`, `brief.what/why`, `sources[].why` by `item_id`. `brief.numbers/confirmed/claimed` are filled from the facts by label (not by the AI).
5. Check the deadline before each story; at cutoff − 5 min stop and leave the rest for plain fallback.
6. `QuotaExhausted` / `ProviderError` after the whole chain → mark for plain fallback (A8 builds it).

## Rewrites
A8 may send a story back once with `reviewer_notes` (a rule failure sends it back without a review call). The rewrite uses the same job; the router may choose any provider in the chain, and the new writer's provider and maker are recorded again.

## Logging
`write.story {id, quality_level, provider, tokens, ms}`, `write.end {written, fallback_marked}`.

## Tests
- FakeProvider responses → correct mapping into the story
- Each quality level writes the right parts
- Deadline stops writing and marks the rest
- Discovery items never appear in vars
- Forming stories outside the top 5 are not written
- Short writer context (switch on) sends facts plus ≤ 900 tokens of paragraphs

## Done when
Drafts validate on fixture editions, and (with A8) the fixture editions have zero unsupported names or numbers.

## Prompt v2 (T-M2-20)
`write_story` v2 grounds every statement, name and number in FACTS. Claims stay attributed, headlines use supported wording, and bullet 1 adds information beyond the headline. `brief.what` stays within the documented word range using only FACTS; a story whose FACTS cannot support the minimum fails A8's limits and goes to the plain fallback card, as before. `brief.why` is null unless a fact states the reason or significance. Publication still goes through A8's checks. `fixtures/ai/write_story/auditor_cases_v2.json` records three regressions for the Auditor tests (T-M2-10).

## Don't
- Fill `brief.confirmed` or `brief.claimed` from AI output (they come from labels)
- Pass discovery sources to the prompt
- Retry beyond the AI layer's own fallbacks
