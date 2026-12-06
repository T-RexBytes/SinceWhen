# Block: A5 Historian

| | |
|---|---|
| **Kind** | Agent (rules + AI for "real new facts") |
| **Implements** | FR-CON-01, FR-CON-02, FR-CON-03, FR-CON-04, FR-CON-05 |
| **Refs** | PF §6.5 · AR §8.5, §7.4 · TRD §4.4, §6.7 · `PROMPTS.md` §4 |
| **Code** | `pipeline/agents/a5_historian.py`, `pipeline/stores/memory.py` |
| **Tasks** | T-M4-01, T-M4-02, T-M4-03, T-M2-16, T-M4-05 |

## Purpose
Connect today's stories to stories printed in the last 7 days: mark updates, drop repeats, extend timelines.

## Input → output
- In: stories from A4; Story Memory (7 days)
- Out: stories with `status` (`new`/`update`), `id` (kept from memory for updates), `timeline`, `previous_edition`; repeats removed

## Steps
1. **Match** each story against memory: embedding similarity of event text ≥ 0.80 **and** ≥ 2 shared key entities → same story. The event text is compared with the printed headline and its source titles. Also the same story: at least half of today's evidence articles were already printed with it (`memory_match.same_articles`). Close texts whose headlines each name something the other side does not (a recall in Texas, a recall in Ohio) are two events, not a match. Best match wins. Only printed stories count, and not those saved by the edition being built.
2. **No match** → `status = new`, new ID.
3. **Unchanged repeat (no AI):** if the matched story's source-article set and article-text hashes equal the stored edition's, it is a repeat: drop as `repeat` and reuse the stored facts. No `extract_facts` or `new_facts` call (TRD §6.7 item 1). A4 calls the same local match function before it extracts, so the repeat is known before any AI call. This needs a per-source article-text hash in Story Memory: a schema addition that T-M2-16 makes together with TRD §4.4, `pipeline/schemas/`, the generated types, fixtures and this block (AGENTS.md §3 rule 3). Missing hashes take the normal path.
4. **Match, earlier story not important** → ask "real new facts?"; yes → `new` with a new ID (not linked); no → drop as `repeat`.
5. **Match, earlier story important** (`important = true`: was in Trending or top 3 of its section) → `new_facts` AI job:
   - yes → `status = update`, keep the stored ID, `previous_edition` = last edition key, prepend `{at: now, text: summary_of_change}` to the stored timeline (newest first; first entry = original first report)
   - no → drop as `repeat`
6. **Rule check before the AI call:** if every candidate fact normalise-matches a stored fact (same entities and equal numbers), the answer is "no new facts" and **no `new_facts` call is made** (TRD §6.7 item 2). The same check still filters any AI answer: a "new" fact must not match a stored fact; if every new fact fails it → no new facts.
7. **AI unavailable** → rules only: new if any confirmed fact has a number or entity not in memory, else repeat.
8. **No facts to compare** (today's story or the stored one has none, as in a paper without AI; or AI is off and no fact today is confirmed): never an Update. If evidence articles that were not printed before share, in their headlines, a figure or name that the printed version lacks → `new` with a new ID (not linked). A Print story needs that from 2 independent evidence owners, a Forming card from 1. A new figure must come from an article newer than the printed version. Otherwise → drop as `repeat`, logged as `history.repeat` with the headline and the number of unseen articles.

One printed story gets at most one Update per edition; another match with new facts is New. The timeline text is the AI's `summary_of_change` only if every new fact is confirmed and contains its names and figures; otherwise it is the first new fact, with the claimant for a claim.

A4 uses the same event match on pending evidence before applying the bar. An entry that passes the bar for its first print is New. Keep its original first-seen time and start the timeline there. Repeat and Update rules apply to stories with a previously approved printed version.

## Memory write
The build saves approved Story Memory after A8 every day, including withheld days (stores.md). A6 sets `important`. A4's pending evidence is saved separately.

## Logging
`history.end {matched, updates, repeats_dropped, new}`.

## Tests
- **3-edition sequence** (fixtures): E1 prints an important story; E2 has new confirmed numbers → Update with a 2-entry timeline; E3 has the same facts reworded → dropped
- Minor earlier story + new facts → New, unlinked
- Story last seen 8 days ago → New (FR-CON-04)
- AI unavailable → rule-only behaviour
- Unchanged repeat → dropped with no AI call; all candidate facts already stored → no `new_facts` call, same result as the AI answering "no new facts"

## Done when
The sequence tests pass and timelines render correctly on the site (T-M4-04).

## Don't
- Mark an update without real new facts
- Change a story's ID except as above
