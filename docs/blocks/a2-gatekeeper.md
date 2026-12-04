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
1. **Registry check:** source still in the registry → else drop `not_in_registry`.
2. **Duplicates:** same normalised URL → keep the earliest, drop others `duplicate_url`.
3. **Exclusion rules** (`config/exclusions.yaml`):
   - URL path patterns (`/opinion/`, `/analysis/`, `/sponsored/`, …) → drop with the matched reason
   - Feed category / section labels, read from `Item.labels` (set by A1) (opinion, analysis, comment, entertainment, lifestyle, sponsored, advertorial) → drop
   - Headline patterns: ends with `?`; listicle opener; clickbait phrase → drop
   - **Strong signal** (URL pattern or label) → drop immediately
   - **Weak signal** (headline pattern only, or an ambiguous label) → unsure
4. **Unsure items** → `gate_unsure` AI job, batched 25 per call; keep only `type = news`. If AI is unavailable (`QuotaExhausted`), **drop** unsure items (strict by default).
5. **Independence tags** (`rules/independence.py`):
   - `owner_group` already on the item
   - `republished_of`: wire credit in headline/excerpt (`(Reuters)`, `— AP`, `AFP`), or headline + excerpt similarity ≥ 0.92 with an earlier item from a different owner → link to the earliest

Discovery items go through steps 1–2 and the headline rules only; the opinion/analysis checks apply to evidence items. Discovery items never become evidence regardless.

**Rule details** (`rules/exclusions.py`, `rules/independence.py`, T-M1-08):
- URL patterns match a whole path segment, ignoring case (`/opinion-polls/` and `opinion.example.com` do not match). Labels match as whole words in any feed category or section label (`Comment is free` matches `comment`), so plurals are listed separately in `exclusions.yaml`. All configured labels are strong signals.
- One weak signal → unsure; two or more → drop (TRD §7.1). A trailing `?!` or a `?` inside closing quotes counts as ending with `?`.
- Drop reasons: `url_pattern:/opinion/`, `label:opinion`, `headline_question`, `headline_listicle`, `headline_clickbait:<phrase>` (several weak signals joined with `+`); unsure items become `unsure_no_ai:<signal>` (AI unavailable) or `gate_unsure:<type>` (AI said not news).
- Wire credits are in `grouping.yaml` (`wire_credits`, an extendable list: `(Reuters)`, `(AP)`, `— AP`, `– AP`, `- AP`, `AFP`, each with its owner group), matched literally and case-sensitively, never inside a longer word. A credit to the item's own owner group is not a copy; with several credits, the first in the text wins. A credited copy links to the earliest kept item of the wire's owner group (else falls back to the similarity check). Links always point at the root original; ties in time are broken by item ID, so the result does not depend on input order.
- Counting (A4 uses the same functions, TRD §7.2): a republished copy counts for its original's owner group instead of its publisher's; an unlinked wire copy counts for the credited wire. The publisher's own (non-copy) items still count for the publisher. Each owner group counts once: `places_found` over discovery + evidence items, `independent_count` over evidence items. An evidence item's copy of a **discovery** item (e.g. a republished company blog post) counts for the discovery owner group as a place only: it adds nothing to `independent_count` and does not count for its publisher (TRD §7.2), so a discovery owner group never counts as evidence. A wire credit may name only an owner group with evidence sources: checked against the seed list when the config loads, and at runtime `independent_count` takes the current registry's evidence owner groups and ignores a credit to any other group. Dropped items never count, and a copy whose original was dropped is an error.

## Config
`exclusions.yaml`; republished similarity threshold and wire credit lines in `grouping.yaml`.

## Logging
`gate.end {kept, dropped: {reason: n}, unsure, ai_calls}`.

## Tests
- One fixture per exclusion reason → dropped with that reason
- Unsure batch with FakeProvider; AI unavailable → unsure dropped
- Wire copy detection (credit line; near-identical text)
- Same-owner tagging

## Done when
Every exclusion fixture is dropped with the right reason (FR-SRC-04); the independence fixture yields the right counts downstream (FR-SRC-05); rules coverage ≥ 95%.

## Don't
- Keep an unsure item when AI is unavailable
- Change any item's role
