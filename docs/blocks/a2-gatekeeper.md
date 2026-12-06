# Block: A2 Gatekeeper

| | |
|---|---|
| **Kind** | Agent (rules + AI for unsure items) |
| **Implements** | FR-SRC-04, FR-SRC-05 |
| **Refs** | PF §6.2 · AR §8.2 · TRD §7.1, §7.2 · `PROMPTS.md` §1 |
| **Code** | `pipeline/agents/a2_gatekeeper.py`, `pipeline/rules/exclusions.py`, `pipeline/rules/independence.py` |
| **Tasks** | T-M1-08, T-M1-09, T-M2-06 |

## Purpose
Keep only legitimate, news-type items, and tag them for independence counting.

## Input → output
- In: `list[Item]` from A1
- Out: the same items with `kept`, `drop_reason`, `republished_of` set

## Steps
1. **Registry check (decided first):** source still in the registry → else drop `not_in_registry`. This reason always wins over `duplicate_url`: a copy from such a source that is removed in step 2 is counted as `not_in_registry`. The registry also enforces the outlet types of FR-SRC-04 (tabloids, state-directed media, content farms): the Source Steward admits only vetted outlets (`judge_source` `publication_type`), so an item from any other outlet is dropped here as `not_in_registry`; A2 has no outlet-type rules of its own.
2. **Duplicates:** same normalised URL (so the same Item ID, TRD §3.5; A1 keeps the same URL from different sources) → keep the **earliest** copy (ties: lowest `source_id`; a copy whose source is not in the registry never wins; the evidence copy is not preferred) and **remove** the others from the output. They are counted as `duplicate_url` in the Run Log drops and are not carried as `kept = false` items, because A3 and `independence.py` need unique IDs (TRD §7.1).
3. **Exclusion rules** (`config/exclusions.yaml`):
   - URL path patterns (`/opinion/`, `/analysis/`, `/sponsored/`, `/video/`, `/videos/`, …) → drop with the matched reason
   - Feed category / section labels, read from `Item.labels` (set by A1) (opinion, analysis, comment, entertainment, lifestyle, sponsored, advertorial) → drop
   - Headline patterns: ends with `?`; listicle opener; clickbait phrase → drop
   - **Strong signal** (URL pattern or label) → drop immediately
   - **Weak signal** (headline pattern only) → unsure. Every configured label is a strong signal (TRD §7.1); there are no ambiguous labels.
4. **Unsure items at launch:** use the rule-only path from T-M1-09. The rest of this step describes the AI job (deferred after launch).
   **AI path** → `gate_unsure` AI job, batched 25 per call (`exclusions.yaml` `unsure_batch_size`, at most 25); keep only `type = news`. At most `max_unsure_per_run` (`exclusions.yaml`) unsure items are sent per run, in input order; the rest are **dropped** as `unsure_over_cap`. Time is checked before the registry is loaded, before embedding, before copy detection and before each batch: when it is up, `DeadlineReached` is raised and the Orchestrator moves on (TRD §5). A gate call is counted in `ai_calls` when it is made, even if it fails. If AI is unavailable (`QuotaExhausted`, a failed call, `--no-ai`, or no answer for an item), **drop** unsure items (strict by default). In M1 (T-M1-09) the job is the injectable stub `keep_unsure`, which answers `news` for every item; T-M2-06 passes the real job as `unsure_gate`.
5. **Independence tags** (`rules/independence.py`):
   - `owner_group` already on the item
   - `republished_of`: wire credit in headline/excerpt (`(Reuters)`, `— AP`, `AFP`), or headline + excerpt similarity ≥ 0.92 with an earlier item from a different owner → link to the earliest

Discovery items go through steps 1–2 and the headline rules only; the opinion/analysis checks apply to evidence items. Discovery items never become evidence regardless.

**Rule details** (`rules/exclusions.py`, `rules/independence.py`, T-M1-08):
- URL patterns match a whole path segment, ignoring case (`/opinion-polls/` and `opinion.example.com` do not match). Labels match as whole words in any feed category or section label (`Comment is free` matches `comment`), so plurals are listed separately in `exclusions.yaml`. All configured labels are strong signals.
- One weak signal → unsure; two or more → drop (TRD §7.1). A trailing `?!` or a `?` inside closing quotes counts as ending with `?`.
- Drop reasons: `url_pattern:/opinion/`, `label:opinion`, `headline_question`, `headline_listicle`, `headline_clickbait:<phrase>` (several weak signals joined with `+`); unsure items become `unsure_no_ai:<signal>` (AI unavailable) or `gate_unsure:<type>` (AI said not news).
- Wire credits are in `grouping.yaml` (`wire_credits`, an extendable list: `(Reuters)`, `(AP)`, `— AP`, `– AP`, `- AP`, `AFP`, each with its owner group), matched literally and case-sensitively, never inside a longer word. A credit to the item's own owner group is not a copy; with several credits, the first in the text wins. A credited copy links to the earliest kept item of the wire's owner group (else falls back to the similarity check). Links always point at the root original; ties in time are broken by item ID, so the result does not depend on input order.
- Counting (A4 uses the same functions, TRD §7.2): a republished copy counts for its original's owner group instead of its publisher's; an unlinked wire copy counts for the credited wire. A final merge-only step (the owner groups of two items with identical normalised headlines, and an item's group with the wire it credits, are joined) can only lower `places_found` and `independent_count`; it never changes A2's links. Two outlets that each wrote their own excerpt under one headline, and a wire-credited copy that was linked through an unrelated wire item to another agency, are therefore one place with their original. The publisher's own (non-copy) items still count for the publisher. Each owner group counts once: `places_found` over discovery + evidence items, `independent_count` over evidence items. An evidence item's copy of a **discovery** item (e.g. a republished company blog post) counts for the discovery owner group as a place only: it adds nothing to `independent_count` and does not count for its publisher (TRD §7.2), so a discovery owner group never counts as evidence. A wire credit may name only an owner group with evidence sources: checked against the seed list when the config loads, and at runtime `independent_count` takes the current registry's evidence owner groups and ignores a credit to any other group. Dropped items never count, and a copy whose original was dropped is an error.

## Interface
`gate(ctx, items, registry, *, embedder, unsure_gate=keep_unsure) -> GateResult` (`items`, plus `counts()` and `drops()` for the Run Log step); `run(ctx, items)` is the TRD §5.2 entry point: it reads the registry from the stores and embeds headline + excerpt with the local model. The output holds each Item ID once, kept and dropped items together; A3 receives the kept ones. A2 does not count independent sources (A4 does), so it passes no `evidence_owners`.

## Config
`exclusions.yaml` (also `unsure_batch_size`, `max_unsure_per_run`); republished similarity threshold and wire credit lines in `grouping.yaml`.

## Logging
`gate.end {kept, dropped: {reason: n}, unsure, ai_calls}`; `dropped` keys are the full drop reasons (`url_pattern:/opinion/`, `duplicate_url`, ...). Run Log `counts`: `items_in`, `kept`, `dropped`, `unsure`, `republished`, `ai_calls`; `drops`: reason → n.

## Tests
- One fixture per exclusion reason → dropped with that reason
- Unsure batch with FakeProvider; AI unavailable → unsure dropped
- Wire copy detection (credit line; near-identical text)
- Counting merges: identical headlines (case, spacing, quotes, punctuation) and a credited copy linked through an unrelated wire item are one place; a property test shows merged counts never exceed the plain counts
- Same-owner tagging

## Done when
Every exclusion fixture is dropped with the right reason (FR-SRC-04); the independence fixture yields the right counts downstream (FR-SRC-05); rules coverage ≥ 95%.

## Don't
- Keep an unsure item when AI is unavailable
- Change any item's role
