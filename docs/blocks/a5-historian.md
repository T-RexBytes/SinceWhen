# Block: A5 Historian

| | |
|---|---|
| **Kind** | Agent (rules + AI for "real new facts") |
| **Implements** | FR-CON-01, FR-CON-02, FR-CON-03, FR-CON-04 |
| **Refs** | PF §6.5 · AR §8.5 · TRD §4.4 · `PROMPTS.md` §4 |
| **Code** | `pipeline/agents/a5_historian.py`, `pipeline/stores/memory.py` |
| **Tasks** | T-M4-01, T-M4-02, T-M4-03 |

## Purpose
Connect today's stories to stories printed in the last 7 days: mark updates, drop repeats, extend timelines.

## Input → output
- In: stories from A4; Story Memory (7 days)
- Out: stories with `status` (`new`/`update`), `id` (kept from memory for updates), `timeline`, `previous_edition`; repeats removed

## Steps
1. **Match** each story against memory: embedding similarity of event text ≥ 0.80 **and** ≥ 2 shared key entities → same story. Best match wins.
2. **No match** → `status = new`, new ID.
3. **Match, earlier story not important** → ask "real new facts?"; yes → `new` with a new ID (not linked); no → drop as `repeat`.
4. **Match, earlier story important** (`important = true`: was in Trending or top 3 of its section) → `new_facts` AI job:
   - yes → `status = update`, keep the stored ID, `previous_edition` = last edition key, prepend `{at: now, text: summary_of_change}` to the stored timeline (newest first; first entry = original first report)
   - no → drop as `repeat`
5. **Rule check on AI:** a "new" fact must not normalise-match a stored fact (same entities and equal numbers); if every new fact fails the check → treat as no new facts.
6. **AI unavailable** → rules only: new if any confirmed fact has a number or entity not in memory, else repeat.

Forming stories are matched too, but never marked as updates; they stay Forming until they pass the bar.

## Memory write
Done after A8 approves (stores.md), not here. `important` is set by A6.

## Logging
`history.end {matched, updates, repeats_dropped, new}`.

## Tests
- **3-edition sequence** (fixtures): E1 prints an important story; E2 has new confirmed numbers → Update with a 2-entry timeline; E3 has the same facts reworded → dropped
- Minor earlier story + new facts → New, unlinked
- Story last seen 8 days ago → New (FR-CON-04)
- AI unavailable → rule-only behaviour

## Done when
The sequence tests pass and timelines render correctly on the site (T-M4-04).

## Don't
- Mark an update without real new facts
- Change a story's ID except as above
