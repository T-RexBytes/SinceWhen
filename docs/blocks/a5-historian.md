# Block: A5 Historian

| | |
|---|---|
| **Kind** | Agent (rules + AI for "real new facts") |
| **Implements** | FR-CON-01, FR-CON-02, FR-CON-03, FR-CON-04, FR-CON-05 |
| **Refs** | PF §6.5 · AR §8.5, §7.4 · TRD §4.4, §6.7 · `PROMPTS.md` §4 |
| **Code** | `pipeline/agents/a5_historian.py`, `pipeline/stores/memory.py` |
| **Tasks** | T-M4-01, T-M4-02, T-M4-03, T-M2-16, T-M4-05 |

## Purpose
`a5_historian.run()` can link candidates to seven days of Story Memory. Integration into the edition build is not built yet. Live stories are all New.

## Input → output
- In: stories from A4; Story Memory (7 days)
- Out: `HistoryResult` with kept candidates, `stories` keyed by candidate ID, and repeats. Each `Continuity` record gives the story ID, status, timeline, previous edition and first-seen time where set.

## Steps
1. **Match** each story against memory: embedding similarity of event text ≥ 0.80 **and** ≥ 2 shared key entities → same story. The event text is compared with the printed headline and its source titles. Also the same story: at least half of today's evidence articles were already printed with it (`memory_match.same_articles`). Close texts whose headlines each name something the other side does not (a recall in Texas, a recall in Ohio) are two events, not a match. Best match wins. Only printed stories count, and not those saved by the edition being built.
2. **No match** → `status = new`, new ID.
3. **Repeat.** Drop a matched story if its facts or new evidence headlines show no qualifying change. The A4 shortcut based on article-text hashes is not built yet.
4. **Match, earlier story not important** → ask "real new facts?"; yes → `new` with a new ID (not linked); no → drop as `repeat`.
5. **Match, earlier story important** (`important = true`: was in Trending or top 3 of its section) → `new_facts` AI job:
   - yes → `status = update`, keep the stored ID, `previous_edition` is derived from the most recent stored timeline timestamp, or `updated` if the timeline is empty, prepend `{at: now, text: summary_of_change}` to the stored timeline (newest first; first entry = original first report)
   - no → drop as `repeat`
6. **Rule check before the AI call:** if every candidate fact normalise-matches a stored fact (same entities and equal numbers), the answer is "no new facts" and **no `new_facts` call is made** (TRD §6.7 item 2). The same check still filters any AI answer: a "new" fact must not match a stored fact; if every new fact fails it → no new facts.
7. **AI unavailable** → rules only: new if any confirmed fact has a number or entity not in memory, else repeat.
8. **No facts to compare** (today's story or the stored one has none, as in a paper without AI; or AI is off and no fact today is confirmed): never an Update. If evidence articles that were not printed before share, in their headlines, a figure or name that the printed version lacks → `new` with a new ID (not linked). A Print story needs that from 2 independent evidence owners, a Forming card from 1. A new figure must come from an article newer than the printed version. Otherwise → drop as `repeat`, logged as `history.repeat` with the headline and the number of unseen articles.

One printed story gets at most one Update per edition; another match with new facts is New. The timeline text is the AI's `summary_of_change` only if every new fact is confirmed and contains its names and figures; otherwise it is the first new fact, with the claimant for a claim.

Pending evidence carry-over and first-print timelines based on earlier Forming cards are not built yet.

## Memory write

`MemoryStore.save_edition()` can save approved Print stories. The build does not call it. A6 sets `important` on the current edition stories.

## Logging
`history.end {matched, updates, repeats_dropped, new}`.

## Tests
- **3-edition sequence** (fixtures): E1 prints an important story; E2 has new confirmed numbers → Update with a 2-entry timeline; E3 has the same facts reworded → dropped
- Minor earlier story + new facts → New, unlinked
- Story last seen 8 days ago → New (FR-CON-04)
- AI unavailable → rule-only behaviour
- Unchanged repeat → dropped with no AI call; all candidate facts already stored → no `new_facts` call, same result as the AI answering "no new facts"

## Done when
Standalone tests exercise the Historian. Build integration and reader continuity (T-M4-04) are not built yet.

## Don't
- Mark an update without real new facts
- Change a story's ID except as above
