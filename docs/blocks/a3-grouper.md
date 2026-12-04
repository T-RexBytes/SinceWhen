# Block: A3 Grouper

| | |
|---|---|
| **Kind** | Agent (rules + local models + AI for doubtful groups) |
| **Implements** | FR-CNT-09 |
| **Refs** | PF §6.3 · AR §8.3 · TRD §7.3, §7.5 · `PROMPTS.md` §2 |
| **Code** | `pipeline/agents/a3_grouper.py`, `pipeline/rules/grouping.py`, `pipeline/local_models/` |
| **Tasks** | T-M1-10, T-M1-11, T-M1-12, T-M2-06 |

## Purpose
One event = one story. Turn kept items into candidate stories.

## Input → output
- In: kept items from A2
- Out: `list[Candidate]` = `{candidate_id, item_ids[], event_hint}`
- `candidate_id` is derived from the member item ids, so it changes when a late item joins a story; later steps must not treat it as stable across runs.

## Steps
1. **Embed** `headline + " " + excerpt` for each item with the local embedding model (cached on the runner).
2. **Entities** for each item with spaCy + alias map (`rules/entities.py`).
3. **Pairwise similarity** within a 48-hour window (cosine).
4. **Link rules:**
   - similarity ≥ 0.80 **and** ≥ 1 shared key entity → same event
   - 0.65 ≤ similarity < 0.80 → uncertain
   - < 0.65 → different
   - ≥ 0.80 but no shared key entity → uncertain (rules do not decide it)
   - items more than 48 hours apart are never linked
5. **Clusters:** connected components of "same event" links.
6. **Uncertain pairs:** gather the clusters they'd join into a doubtful group → `group_confirm` AI job (batched). Apply its grouping. AI unavailable → keep them **separate** (safer: never merge on doubt).
7. **Guard:** a cluster spanning > 72 hours of publish times is split at the largest time gap (stops slow drift into one mega-story).
8. `event_hint`: the headline of the cluster's earliest evidence item (or earliest item).

## Config
`grouping.yaml`: thresholds, window, max span.
`models.yaml`: the embedding model and its pinned revision, the spaCy model and version, entity labels (T-M1-10). The models sit behind the `Embedder` and `EntityExtractor` interfaces in `pipeline/local_models/` (with caching per text and deterministic fakes for tests); they load offline, and only `python -m pipeline.local_models download` uses the network.

## Logging
`group.end {items, candidates, uncertain_groups, ai_calls}`.

## Tests
- Duplicate-event fixtures (same event from 5 outlets) → 1 candidate
- Related-but-different fixtures (release vs lawsuit about the same product) → 2 candidates
- AI unavailable → uncertain kept separate
- Determinism: same input → same output

## Done when
Grouping fixtures pass; outputs are deterministic.

## Don't
- Decide anything about truth or importance
- Send items to AI that rules can already decide
