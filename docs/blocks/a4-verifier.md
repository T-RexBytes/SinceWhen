# Block: A4 Verifier

| | |
|---|---|
| **Kind** | Agent (rules decide; AI only extracts facts) |
| **Implements** | FR-BAR-01 … FR-BAR-08, FR-SRC-02, FR-SRC-05, FR-SRC-09, FR-LEG-06, FR-CON-05 |
| **Refs** | PF §6.4 · AR §8.4, §7.4 · TRD §6.7, §7.2, §7.4–7.6, §12 · `PROMPTS.md` §3 |
| **Code** | `pipeline/agents/a4_verifier.py`, `pipeline/rules/{independence,numbers,entities}.py`, `pipeline/rules/facts.py` |
| **Tasks** | T-M1-13, T-M1-14, T-M1-14a, T-M2-07, T-M2-15, T-M2-16, T-M4-05 |

**This is the heart of the paper. Changes here need the owner's approval (AGENTS.md §3 rule 2).**

## Purpose
Decide which candidates are printed and which go to Forming, and label every fact.

## Input → output
- In: candidates from A3 (+ their items), current registry and pending Forming evidence
- Out: `list[Story]` with `bar`, `independent_count`, `places_found`, `verified`, `facts[]`

## Carry-over
Use the A5 event match to join unexpired pending entries to fresh candidates. Re-check the combined items on every build, including pending entries with no new match. Deduplicate by Item ID. Use current registry owners and roles, exclude sources missing from the registry, and resolve wire credit and republished copies across both sets. A known copy cannot gain independence just because its original expired or was removed.

Keep bounded items with source-linked short quotes on `data` (TRD §4.7). Use normal match-back against eligible source text, re-fetching under FR-LEG-06 and using the normal excerpt fallback. Keep the original `first_seen` on re-check. Keep pending evidence until first approved print or expiry, including entries outside the display cap. Expire it at 7 days.

## Part 1: the bar (rules only, no AI)
For each candidate:
1. Collapse items by `owner_group`; a republished copy counts for its original's owner group.
2. `places_found` = distinct owner groups across discovery + evidence items.
3. `independent_count` = distinct owner groups across **evidence** items.
4. `verified` = `independent_count ≥ 1`.
5. **Print** if `places_found ≥ 2` **and** `verified`; else **Forming**.

## Part 2: facts (only for stories that will be shown)
The bar (Part 1) is decided for every candidate. AI work is done only for stories that will actually be shown. This is exact (TRD §6.7 item 5): a story that cannot place in any section is never shown, so skipping its extraction changes nothing. This answers whether **Forming** stories are extracted: yes, but only the ones that make the Forming cap.

0. **Select** (before any fetch or AI call):
   - **Unchanged repeat:** a returning story whose source-article set and article-text hashes equal the stored edition's reuses the stored facts: no `extract_facts` call (and A5 makes no `new_facts` call). The hashes come from the stored edition; missing or different hashes take the normal path.
   - **Score bounds:** `confirmed_facts` is the only AI-dependent score input (TRD §7.7), and A4 truncates the `extract_facts` output to `max_facts_per_story` (`budget.yaml`, most important first), which is what makes the bound sound. For each story compute the score with `confirmed_facts = 0` (lower bound) and with `confirmed_facts = max_facts_per_story` (upper bound). **Update stories:** facts already stored or reused count toward the bound, so the upper bound is the stored count plus `max_facts_per_story`, and a reused repeat has exactly its stored count. Extract only for a story whose upper bound can still reach a shown slot under the Trending cap, the section caps and the Forming cap, taking ties and Trending removal into account (when unsure, extract). A story with no stored facts and fewer than 2 independent owner groups cannot have Confirmed facts, so its bounds are equal.
   - **Unresolved section ties:** the section is AI-dependent when the rules leave a tie that only `section_tiebreak` resolves. For such a story compute the bounds across **every candidate section** and extract if the story could place in **any** of them; skip only if its upper bound cannot reach a shown slot in all of them.
   - **Forming:** a Forming story always has fewer than 2 independent owner groups, so its score is fixed. Rank Forming stories first, then extract for the top `forming_cap` only.
1. **Article text:** for each evidence item (one per owner group, preferring tier 1, then earliest), fetch the page if robots.txt allows; extract main text with trafilatura. Paywalled or blocked → use headline + excerpt only (FR-SRC-09).
2. **Relevant paragraphs:** split into paragraphs; rank by embedding similarity to the event hint; **if `paragraph_dedupe.enabled` (default on), remove identical or normalised-identical paragraphs across the sources** (wire copies, press releases), keeping a provenance list of every source that had each; keep the top paragraphs up to ~2,500 tokens total (`paragraph_token_budget`). Near-duplicates by local embeddings are removed too only if `near_duplicate_paragraphs.enabled` (default off; turned on only after the eval harness shows no loss of text quality).
3. **Extract:** `extract_facts` AI job; **truncate the result to `max_facts_per_story`** facts (the prompt asks for no more; extra facts are dropped, least important last). AI unavailable → no extracted facts (story still printable; A8 uses plain fallback).
4. **Match back (FR-BAR-07):** each `stated_by.quote` must appear in that source's text (whitespace- and quote-normalised). A quote from a de-duplicated paragraph is matched against **every** source in its provenance list. The labelling rules are unchanged, but this can credit more sources to a fact than the un-deduplicated run did, because the freed paragraph budget changes what the model sees (so deduplication is evaluated, not exact: TRD §6.7 item 3). Unmatched quotes are removed; a fact with no matched quote is discarded. Entities and numbers in the fact text must appear in at least one matched quote.
5. **Normalise numbers** with `rules/numbers.py`.
6. **Label (TRD §7.6):**
   - **confirmed:** matched quotes from ≥ 2 distinct evidence owner groups, numbers equal
   - **figures_differ:** ≥ 2 evidence owner groups, same entities and unit, unequal numbers → keep every value with its source
   - **claim:** otherwise; `claimed_by` = `attributed_to` if given, else the outlet
   - Rules: `rules/facts.py` (`label_fact`), with the strict readings listed in TRD §7.6; fixtures: `fixtures/rules/facts.json`.
   - **For A7/A8:** a `claim`'s `source_item_ids` list only the items that state it; items whose figures conflict with it are left out, so a Claim must never be written as uncontested or as confirmed. Non-numeric contradictions ("Wednesday" against "Friday") are not detected by rules.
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
| Day 1 Forming, day 3 independent corroboration | Passes the same bar on day 3; first print is New |
| Carry-over copy, same current owner or missing source | No extra independent place |
| A saved quote fails match-back | Discard the unmatched quote |
| Pending evidence reaches 7 days | Exclude it from re-check and prune it |
| Fact in 2 independent evidence sources | Confirmed |
| Fact in 1 evidence source | Claim |
| Different numbers in 2 sources | Figures differ, both values |
| AI-invented fact with no matching quote | Discarded |
| Paywalled source: fact only behind paywall | Not confirmed from it |
| robots.txt disallows | Page not fetched |
| Same paragraph in 3 sources | Sent once (dedupe on); the fact is matched to all 3; Print/Forming decisions and independence rules unchanged |
| Fact list longer than `max_facts_per_story` | Truncated to the cap before match-back |
| Update story with stored facts; section tie that could go either way | Upper bound includes the stored facts; bounds are computed in every candidate section |
| Story whose best possible score cannot reach a shown slot | No `extract_facts` call; layout identical to extracting for every story |
| Forming story outside the top 5 | No `extract_facts` call |
| Unchanged repeat (same articles and hashes) | Stored facts reused; no call |

## Done when
Every fixture above passes with AI **on and off**, and the Print/Forming decisions are identical at every quality level. The layout is identical with the savings on and off, and the published text is identical with the exact savings (TRD §6.7 items 1, 2, 5, 6) on and off. Paragraph dedupe (item 3) keeps the bar and layout identical, and the eval harness (T-M2-18) checks its effect on text quality.

## Prompt v2 (T-M2-20)
`extract_facts` v2 asks for one candidate fact with one `stated_by` entry per source, including when sources give different figures. Each quote keeps the entities and its figure together, and `number.raw` is the exact figure span from the quote, including its scale and unit words ("40 billion parameters"), so the rules can parse it. Match-back and the labelling rules decide whether the quotes support the candidate and whether it is labelled Figures differ.

## Don't
- Let AI output influence Print/Forming
- Count discovery items as evidence
- Use outside knowledge to "fix" facts
