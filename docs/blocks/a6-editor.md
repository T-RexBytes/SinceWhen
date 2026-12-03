# Block: A6 Editor

| | |
|---|---|
| **Kind** | Agent (rules + AI for section tie-breaks) |
| **Implements** | FR-SEC-01 … FR-SEC-05, FR-CON-01 (sets `important`) |
| **Refs** | PF §6.6 · AR §8.6 · TRD §7.7 · `PROMPTS.md` §5 |
| **Code** | `pipeline/agents/a6_editor.py`, `pipeline/rules/scoring.py` |
| **Tasks** | T-M1-15, T-M2-08 |

## Purpose
Put every story in one section, rank, pick Trending, apply caps, and mark which stories are important.

## Input → output
- In: stories from A5
- Out: `Layout` = `{trending: [id×≤5], sections: {SectionId: [id×≤8]}, forming: [id×≤5]}` + each story's `section`, `rank_score`, `important`

## Steps
1. **Section** for each story:
   - Rules first: `config/sections.yaml` keyword/entity lists. Industry & Policy signals (funding, raises, acquires, acquisition, earnings, revenue, lawsuit, sues, court, ruling, regulation, regulator, fine, antitrust, ban, policy) beat Tech signals (launches, releases, ships, unveils, outage, update, rolls out) when both appear. Tools & Agents: agents, coding assistants, plugins, skills, SDKs, developer tools. Research: paper, study, researchers, preprint, journal. World: everything not tech-related with world-news sources.
   - Source section hints break ties.
   - Still tied → `section_tiebreak` AI job; AI unavailable → the section with most evidence-source hints.
2. **Score** (TRD §7.7): `w1·independent_count + w2·places_found + w3·recency + w4·update_of_important + w5·confirmed_facts`. Ties → earlier `first_seen`.
3. **Trending:** top 5 printed stories across all sections by score. Removed from their sections; they keep `section` for their label.
4. **Sections:** remaining printed stories per section, by score, top 8. **No padding.**
5. **Forming:** Forming stories by score, top 5.
6. **Important** = in Trending, or rank 1–3 in its section (stored for the Historian).
7. Stories that didn't make a cap are dropped from this edition (logged with `over_cap`).

## Config
`sections.yaml`: order, caps (`trending_size: 5`, `section_cap: 8`, `forming_cap: 5`, `important_top_n: 3`), weights, keyword lists.

## Logging
`edit.end {per_section_counts, trending, forming, over_cap, ai_tiebreaks}`.

## Tests
- Classification fixtures: "X raises $50M" → industry_policy; "X releases model" → tech; "X sued over model" → industry_policy; "Researchers find…" → research; agent/tool release → tools_agents
- No story ID appears twice in the layout
- 3 passing stories in a section → 3 printed
- Section cap 8, Forming cap 5, Trending 5
- `important` flags set correctly

## Done when
Layout tests pass and the edition validator (A9) accepts every fixture layout.

## Don't
- Pad sections
- Move a Forming story into a section
