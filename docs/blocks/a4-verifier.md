# Block: A4 Verifier

| | |
|---|---|
| **Kind** | Agent (rules decide; AI only extracts facts) |
| **Implements** | FR-BAR-01 … FR-BAR-08, FR-SRC-02, FR-SRC-05, FR-SRC-09, FR-LEG-06 |
| **Refs** | PF §6.4 · AR §8.4 · TRD §7.2, §7.4–7.6, §12 · `PROMPTS.md` §3 |
| **Code** | `pipeline/agents/a4_verifier.py`, `pipeline/rules/{independence,numbers,entities}.py`, `pipeline/rules/facts.py` |
| **Tasks** | T-M1-13, T-M1-14, T-M2-07 |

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

## Part 2: facts (print and Forming candidates)
1. **Article text:** for each evidence item (one per owner group, preferring tier 1, then earliest), fetch the page if robots.txt allows; extract main text with trafilatura. Paywalled or blocked → use headline + excerpt only (FR-SRC-09).
2. **Relevant paragraphs:** split into paragraphs; rank by embedding similarity to the event hint; keep the top paragraphs up to ~2,500 tokens total across sources.
3. **Extract:** `extract_facts` AI job. AI unavailable → no extracted facts (story still printable; A8 uses plain fallback).
4. **Match back (FR-BAR-07):** each `stated_by.quote` must appear in that source's text (whitespace- and quote-normalised). Unmatched quotes are removed; a fact with no matched quote is discarded. Entities and numbers in the fact text must appear in at least one matched quote.
5. **Normalise numbers** with `rules/numbers.py`.
6. **Label (TRD §7.6):**
   - **confirmed:** matched quotes from ≥ 2 distinct evidence owner groups, numbers equal
   - **figures_differ:** ≥ 2 evidence owner groups, same entities and unit, unequal numbers → keep every value with its source
   - **claim:** otherwise; `claimed_by` = `attributed_to` if given, else the outlet
   - Rules: `rules/facts.py` (`label_fact`), with the strict readings listed in TRD §7.6; fixtures: `fixtures/rules/facts.json`.
   - **For A7/A8:** a `claim`'s `source_item_ids` list only the items that state it; items whose figures conflict with it are left out, so a Claim must never be written as uncontested or as confirmed. Non-numeric contradictions ("Wednesday" against "Friday") are not detected by rules.
7. Discovery items are never used as fact sources.

## Config
`fetch.yaml` (article fetching), paragraph token budget in `budget.yaml`.

## Logging
`verify.story {candidate_id, places_found, independent_count, bar}`, `verify.facts {extracted, matched, discarded, labels}`, `verify.fetch {allowed, blocked_robots, paywalled, failed}`.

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

## Done when
Every fixture above passes with AI **on and off**, and the Print/Forming decisions are identical at every quality level.

## Don't
- Let AI output influence Print/Forming
- Count discovery items as evidence
- Use outside knowledge to "fix" facts
