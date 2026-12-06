# Block: A6 Editor

| | |
|---|---|
| **Kind** | Agent (rules + AI for section tie-breaks) |
| **Implements** | FR-SEC-01 … FR-SEC-05, FR-CON-01 (sets `important`) |
| **Refs** | PF §6.6 · AR §8.6, §7.4 · TRD §6.7, §7.7 · `PROMPTS.md` §5 |
| **Code** | `pipeline/agents/a6_editor.py`, `pipeline/rules/scoring.py` |
| **Tasks** | T-M1-15, T-M2-08, T-M2-15 |

## Purpose
Put every story in one section, rank, pick Trending, apply caps, and mark which stories are important.

## Input → output
- In: stories from A5
- Out: `Layout` = `{trending: [id×≤5], sections: {SectionId: [id×≤8]}, forming: [id×≤5]}` + each story's `section`, `rank_score`, `important`

## Steps
1. **Section** for each story:
   - Rules first: `config/sections.yaml` keyword/entity lists. Industry & Policy signals (funding, raises, acquires, acquisition, earnings, revenue, lawsuit, sues, court, ruling, regulation, regulator, fine, antitrust, ban, policy) beat Tech signals (launches, releases, ships, unveils, outage, update, rolls out) when both appear. Tools & Agents: agents, coding assistants, plugins, skills, SDKs, developer tools. Research: paper, study, researchers, preprint, journal. World: everything not tech-related with world-news sources.
   - Match keywords as whole words or phrases in the event hint and evidence headlines. A company action such as launching or shipping an agent follows the Tech rule (FR-SEC-05, `PROMPTS.md` §5).
   - Source section hints break ties. They can also choose a section when no keyword matches. Each source counts once per hint.
   - If no keyword matches and World is still tied, choose World when a wire service or general outlet supplied evidence (PF §14.1). Use the edition registry, or the seed list when no registry is supplied. Otherwise remove World from the tie.
   - Still tied → `section_tiebreak` AI job; AI unavailable → the section with most evidence-source hints. The rule-only fallback breaks any remaining tie by taking the first eligible section in configured order.
2. **Score** (TRD §7.7): `w1·independent_count + w2·places_found + w3·recency + w4·update_of_important + w5·confirmed_facts`. Ties → earlier `first_seen`. `confirmed_facts` is the only AI-dependent input, so A6 exposes `score_bounds(story)` (lower bound with `confirmed_facts = 0`, upper bound with `confirmed_facts = max_facts_per_story`) and a placement check that A4 uses to decide which stories can still reach a shown slot (TRD §6.7 item 5). Stories with fewer than 2 independent owner groups, including every Forming story, have equal bounds.
3. **Trending:** top 5 printed stories across all sections by score. Removed from their sections; they keep `section` for their label.
4. **Sections:** remaining printed stories per section, by score, top 8. **No padding.**
5. **Forming:** Forming stories by score, top 5.
6. **Important** = in Trending, or rank 1–3 in its section (stored for the Historian).
7. Stories that didn't make a cap are dropped from this edition (logged with `over_cap`).

## Config
`sections.yaml`: order, caps (`trending_size: 5`, `section_cap: 8`, `forming_cap: 5`, `important_top_n: 3`), weights, keyword lists.

The Forming cap is for display only. A4 retains bounded pending evidence before layout selection. First prints from carry-over go through the existing ranking and Auditor checks. Sunday uses the same layout for Today and Still forming.

## Logging
`edit.end {per_section_counts, trending, forming, over_cap, ai_tiebreaks}`.

## Tests
- Score bounds: lower ≤ final ≤ upper for every fixture; a story is skipped for extraction only if its upper bound cannot place, and the final layout equals the layout from extracting for every story
- Classification fixtures: "X raises $50M" → industry_policy; "X releases model" → tech; "X sued over model" → industry_policy; "Researchers find…" → research; a standalone agent/tool story → tools_agents; "X launched a coding agent" → tech
- No story ID appears twice in the layout
- 3 passing stories in a section → 3 printed
- Section cap 8, Forming cap 5, Trending 5
- `important` flags set correctly

## Done when
Layout tests pass and the edition validator (A9) accepts every fixture layout.

## Don't
- Pad sections
- Move a Forming story into a section
