# Block: A3 Grouper

| | |
|---|---|
| **Kind** | Agent (rules and local models) |
| **Implements** | FR-CNT-09 |
| **Refs** | PF §6.3 · AR §8.3 · TRD §7.3, §7.5 · `PROMPTS.md` §2 |
| **Code** | `pipeline/agents/a3_grouper.py`, `pipeline/rules/grouping.py`, `pipeline/local_models/` |
| **Tasks** | T-M1-10, T-M1-11, T-M1-12, T-M2-06 |

## Purpose
One event = one story. Turn kept items into candidate stories.

## Input → output
- In: kept items from A2
- Out: `group()` returns a `GroupResult` with candidates and grouping details. A candidate holds `{candidate_id, item_ids[], event_hint}`
- `candidate_id` is derived from the member item ids, so it changes when a late item joins a story; later steps must not treat it as stable across runs.

## Steps
1. **Embed** `headline + " " + excerpt` for each item with the local embedding model (cached on the runner).
2. **Entities** for each item with spaCy + alias map (`rules/entities.py`).
3. **Pairwise similarity** within a 48-hour window (cosine).
4. **Link rules:**
   - similarity ≥ 0.80 **and** ≥ 1 shared key entity → same event
   - 0.65 ≤ similarity < 0.80, or ≥ 0.80 with no shared key entity → uncertain
   - < 0.65 → different by the baseline rule
   - items more than 48 hours apart are never linked
5. **Baseline clusters:** connected components of "same event" links. Split clusters spanning more than 72 hours at their largest time gap until every cluster fits.
6. **Corroborate doubtful pairs.** With at least 20 kept items, consider pairs with embedding similarity in [0.65, 0.80). Each headline is a set of normalised words. Remove common function words and use the saved-day normalisation for possessives and plural endings. Give each word weight `ln(N / df)`, with `N` the number of kept items and `df` the number containing the word in their headline or excerpt. Require headline cosine ≥ 0.50 before rounding. This cutoff was measured on one saved day. Require a shared alias-resolved entity with a non-place model label in both items and publish times at most 24 hours apart. Condemnations, rejections, denials, blame, reactions and explainers stay apart from direct event reports. Distinct names or figures in the same recognisable role and explicitly opposing outcomes block the join. The role check uses neighbouring headline words and recognises possessive names.
7. **Guard added joins:** consider corroborated pairs in descending similarity. Join their clusters only if every pair across them has a direct baseline match or corroboration and the combined span fits. Remaining uncertain pairs stay separate. The `group_confirm` call in the build is not built yet.
8. `event_hint`: the headline of the cluster's earliest evidence item (or earliest item).

## Config
`grouping.yaml`: thresholds, windows, max span, and optional `doubtful_match` settings.
`models.yaml`: the embedding model and its pinned revision, the spaCy model and version, entity labels (T-M1-10). The models sit behind the `Embedder` and `EntityExtractor` interfaces in `pipeline/local_models/` (with caching per text and deterministic fakes for tests); they load offline, and only `python -m pipeline.local_models download` uses the network.

## Logging
`run()` logs `group.end {items, candidates, uncertain_groups, ai_calls}`. The build calls `group()` and records candidate count in the Run Log. A3 makes no provider calls.

## Tests
- Duplicate-event fixtures (same event from 5 outlets) → 1 candidate
- Related-but-different fixtures (release vs lawsuit about the same product) → 2 candidates
- Weak overlap, reactions paired with direct reporting, conflicting claims and small runs → uncertain pairs stay separate
- Determinism: same input → same output
- Corroborated reports join across a variety of topics. Lookalikes and chains with an incompatible endpoint stay apart.

## Done when
Grouping fixtures pass; outputs are deterministic.

## Don't
- Decide anything about truth or importance
- Send items to AI that rules can already decide
