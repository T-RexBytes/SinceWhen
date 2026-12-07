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
- In: stories from A5 and optional doubtful groups from A3
- Out: `Layout` = `{trending: [id×≤5], sections: {SectionId: [id×≤8]}, forming: [id×≤5]}` + each story's `section`, `rank_score`, `important`

## Steps
1. **Section** for each story:
   - Match section keywords from `config/sections.yaml` as whole words or phrases in the event hint and evidence headlines. Industry & Policy signals such as funding, court, or regulation beat Tech signals such as launches, ships, or outage when both appear. A matched Tech keyword takes precedence over Tools & Agents keywords, so a company shipping an agent follows the Tech rule (FR-SEC-05, `PROMPTS.md` §5).
   - When every evidence outlet is a wire, general or business outlet and no `tech_topics` term appears, ignore Tech and Tools & Agents keywords: "arrest update" and "windows unveiled" are not tech.
   - When no section keyword matches, look for whole words or phrases from `tech_topics` in the same text. Match `AI` in uppercase and other topics case-insensitively. A topic match excludes World News. Choose the remaining section with the most source hints and use Tech News if the highest counts tie.
   - When neither a section keyword nor a tech topic matches, choose World News if an evidence item from a wire service or general outlet hints World News (PF §14.1). If all evidence is from wire, general, or business outlets, only World News and Industry & Policy are eligible. Use the edition registry for outlet categories, or the seed list when no registry is supplied.
   - In all other cases, count source hints once per source per section to narrow the eligible sections. When no keyword matches and World News is tied, choose it if a wire service or general outlet supplied evidence. If neither supplied evidence, remove World News from the tie. The rule-only fallback uses evidence-source hints, then configured section order. The `section_tiebreak` AI job is tracked in T-M2-08.
2. **Score** (TRD §7.7): apply configured weights to independence, places found, recency, important updates, confirmed facts, and coverage. Coverage is the capped count of distinct evidence owner groups in the A3 doubtful group, or in the candidate's own items if ungrouped. Discovery adds to places found among the score inputs. A candidate gets a soft-news penalty when more than half its evidence items match configured URL path segments or headline patterns. Break ties by earlier `first_seen`, then candidate ID. These ranking signals leave A4's bar and independence counts intact. `confirmed_facts` is the only AI-dependent score input for the bounds tracked in T-M2-15 (TRD §6.7 item 5).
3. **Trending:** keep the highest-scored Print story from each doubtful group as eligible (`max_per_topic: 1`). Fill up to 5 Trending slots across all sections, taking non-soft stories by score first, then soft stories by score. Trending stories keep their section label.
4. **Sections:** remaining printed stories per section, by score, top 8. **No padding.**
5. **Forming:** up to 5, taking non-soft stories by score first, then soft stories by score. Skip candidates whose doubtful group has a displayed Print story or already fills the topic cap. A card must be writable to fill a slot.
6. **Important** = in Trending, or rank 1–3 in its section (stored for the Historian).
7. Log candidates hidden by the topic cap as `over_topic` and candidates beyond the display caps as `over_cap`.

## Config
`sections.yaml` defines the order, caps (`trending_size: 5`, `section_cap: 8`, `forming_cap: 5`, `important_top_n: 3`, `max_per_topic: 1`), scoring weights and coverage cap, section keywords, `tech_topics`, and soft-news patterns.

The Forming cap is for display only. A4 retains bounded pending evidence before layout selection. First prints from carry-over go through the existing ranking and Auditor checks. Sunday uses the same layout for Today and Still forming.

## Logging
`edit.end {per_section_counts, trending, forming, over_cap, over_topic, ai_tiebreaks}`.

## Tests
- Score bounds: lower ≤ final ≤ upper for every fixture; a story is skipped for extraction only if its upper bound cannot place, and the final layout equals the layout from extracting for every story
- Classification fixtures: "X raises $50M" → industry_policy; "X releases model" → tech; "X sued over model" → industry_policy; "Researchers find…" → research; a standalone agent/tool story → tools_agents; "X launched a coding agent" → tech
- Keyword-free AI and encryption stories stay out of World News. General or wire evidence with a World hint puts ordinary world news there, even with stronger business hints. Business-only stock exchange news stays in Industry & Policy. The `AI` match excludes `air strike`, `aid`, and `Ai`.
- With World News at its cap, the technology stories still appear once each in the layout.
- No story ID appears twice in the layout
- 3 passing stories in a section → 3 printed
- Section cap 8, Forming cap 5, Trending 5
- `important` flags set correctly

## Done when
Layout tests pass and the edition validator (A9) accepts every fixture layout.

## Don't
- Pad sections
- Move a Forming story into a section
