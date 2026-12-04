# Block: A4 Verifier

| | |
|---|---|
| **Kind** | Agent (rules decide; AI only extracts facts) |
| **Implements** | FR-BAR-01 … FR-BAR-08, FR-SRC-02, FR-SRC-05, FR-SRC-09, FR-LEG-06 |
| **Refs** | PF §6.4 · AR §8.4, §7.4 · TRD §6.7, §7.2, §7.4–7.6, §12 · `PROMPTS.md` §3 |
| **Code** | `pipeline/agents/a4_verifier.py`, `pipeline/rules/{independence,numbers,entities}.py`, `pipeline/rules/facts.py` |
| **Tasks** | T-M1-13, T-M1-14, T-M2-07, T-M2-15, T-M2-16 |

**This is the heart of the paper. Changes here need the owner's approval (AGENTS.md §3 rule 2).**

## Purpose
Decide which candidates are printed and which go to Forming, and label every fact.

## Input → output
- In: candidates from A3 (+ their items)
- Out: `list[Story]` with `bar`, `independent_count`, `places_found`, `verified`, `facts[]`

## Part 1: the bar (rules only, no AI)
For each candidate:
1. Collapse items by `owner_group`; a republished copy counts for its original's owner group.
2. `places_found` = distinct owner groups across discovery + evidence items.
3. `independent_count` = distinct owner groups across **evidence** items.
4. `verified` = `independent_count ≥ 1`.
5. **Print** if `places_found ≥ 2` **and** `verified`; else **Forming**.

## Part 2: facts (only for stories that will be shown)
The bar (Part 1) is decided for every candidate. AI work is done only for stories that will actually be shown, which is exact: a story that cannot place is never shown, so skipping its extraction changes nothing (TRD §6.7). This answers whether **Forming** stories are extracted: yes, but only the ones that make the Forming cap.

0. **Select** (before any fetch or AI call):
   - **Unchanged repeat:** a returning story whose source-article set and article-text hashes equal the stored edition's reuses the stored facts: no `extract_facts` call (and A5 makes no `new_facts` call). The hashes come from the stored edition; missing or different hashes take the normal path.
   - **Score bounds:** `confirmed_facts` is the only AI-dependent score input (TRD §7.7). For each story compute the score with `confirmed_facts = 0` (lower bound) and with `confirmed_facts = max_facts_per_story` (upper bound, `budget.yaml`). Extract only for a story whose upper bound can still reach a shown slot under the Trending cap, the section caps and the Forming cap, taking ties and Trending removal into account (when unsure, extract). A story with fewer than 2 independent owner groups cannot have Confirmed facts, so its bounds are equal.
   - **Forming:** a Forming story always has fewer than 2 independent owner groups, so its score is fixed. Rank Forming stories first, then extract for the top `forming_cap` only.
1. **Article text:** for each evidence item (one per owner group, preferring tier 1, then earliest), fetch the page if robots.txt allows; extract main text with trafilatura. Paywalled or blocked → use headline + excerpt only (FR-SRC-09).
2. **Relevant paragraphs:** split into paragraphs; rank by embedding similarity to the event hint; **remove identical or normalised-identical paragraphs across the sources** (wire copies, press releases), keeping a provenance list of every source that had each; keep the top paragraphs up to ~2,500 tokens total (`paragraph_token_budget`). Near-duplicates by local embeddings are removed too only if `near_duplicate_paragraphs.enabled` (default off; turned on only after the eval harness shows no change).
3. **Extract:** `extract_facts` AI job. AI unavailable → no extracted facts (story still printable; A8 uses plain fallback).
4. **Match back (FR-BAR-07):** each `stated_by.quote` must appear in that source's text (whitespace- and quote-normalised). A quote from a de-duplicated paragraph is matched against **every** source in its provenance list, so labels and independence are the same as without de-duplication. Unmatched quotes are removed; a fact with no matched quote is discarded. Entities and numbers in the fact text must appear in at least one matched quote.
5. **Normalise numbers** with `rules/numbers.py`.
6. **Label (TRD §7.6):**
   - **confirmed:** matched quotes from ≥ 2 distinct evidence owner groups, numbers equal
   - **figures_differ:** ≥ 2 evidence owner groups, same entities and unit, unequal numbers → keep every value with its source
   - **claim:** otherwise; `claimed_by` = `attributed_to` if given, else the outlet
7. Discovery items are never used as fact sources.

## Config
`fetch.yaml` (article fetching); in `budget.yaml`: `paragraph_token_budget`, `max_facts_per_story`, `near_duplicate_paragraphs`.

## Logging
`verify.story {candidate_id, places_found, independent_count, bar}`, `verify.select {extracted, skipped_repeat, skipped_cannot_place}`, `verify.facts {extracted, matched, discarded, labels, paragraphs_deduped}`, `verify.fetch {allowed, blocked_robots, paywalled, failed}`.

## Required fixtures (one test each)
| Fixture | Expected |
|---|---|
| Found in 1 place | Forming |
| 2 discovery places, no evidence | Forming |
| 2 outlets, same owner, no other place | Forming |
| Wire story + 3 republished copies, nothing else | Counts as 1 place → Forming |
| 1 discovery + 1 evidence (different owners) | Print |
| Fact in 2 independent evidence sources | Confirmed |
| Fact in 1 evidence source | Claim |
| Different numbers in 2 sources | Figures differ, both values |
| AI-invented fact with no matching quote | Discarded |
| Paywalled source: fact only behind paywall | Not confirmed from it |
| robots.txt disallows | Page not fetched |
| Same paragraph in 3 sources | Sent once; the fact is matched to all 3; labels equal the un-deduplicated result |
| Story whose best possible score cannot reach a shown slot | No `extract_facts` call; layout identical to extracting for every story |
| Forming story outside the top 5 | No `extract_facts` call |
| Unchanged repeat (same articles and hashes) | Stored facts reused; no call |

## Done when
Every fixture above passes with AI **on and off**, and the Print/Forming decisions are identical at every quality level. The layout and published text are identical with the exact savings on and off (TRD §6.7).

## Don't
- Let AI output influence Print/Forming
- Count discovery items as evidence
- Use outside knowledge to "fix" facts
