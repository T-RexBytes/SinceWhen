# Block: Source Steward

| | |
|---|---|
| **Kind** | Agent (rules + AI judgement), weekly, off the edition path |
| **Implements** | FR-STW-01, FR-STW-02, FR-STW-03, FR-SRC-01, FR-SRC-03, FR-SRC-06, FR-SRC-07 |
| **Refs** | PF §7, §13.5 · AR §9 · TRD §4.1, §9.3 · `SOURCES.md` · `PROMPTS.md` §8 |
| **Code** | `pipeline/steward/steward.py` |
| **Tasks** | T-M1-06, T-M5-04 |

## Purpose
Keep the Source Registry healthy without anyone curating it by hand.

## CLI
```
python -m pipeline steward --mode setup    # first registry from seed_sources.yaml
python -m pipeline steward --mode weekly   # Sundays 9:00 AM IST
```

## Setup mode
1. Load `config/seed_sources.yaml` (from `SOURCES.md`).
2. For each source: fetch the homepage; find the feed (`<link rel="alternate" type="application/rss+xml|atom+xml">`, then `/feed`, `/rss`, `/feeds/all`); fetch and parse it; record `feed_url` or mark `failed`.
3. Confirm owner groups marked *confirm* (about/legal pages + `judge_source`); unresolved → keep the outlet name as its own owner group and log a warning.
4. Validate (below) and write the registry (validate-then-swap).

## Weekly mode
1. **Health:** from the last 7 days of Run Logs, per source: fetch failures, items collected, **corroboration rate** (share of its stories also reported by another evidence owner group).
   - fail streak ≥ 6 editions → remove
   - 0 items in 7 days → demote to tier 2, then remove after another quiet week
   - corroboration rate < 0.2 over ≥ 10 stories → remove
2. **Candidates:** domains linked from discovery items in the last 7 days, not in the registry, linked ≥ 3 times.
3. **Vet each candidate:**
   - feed exists and parses; English; posting at least weekly
   - not on exclusion lists; not a known aggregator or press-release site
   - `judge_source`: `publication_type ∈ {news_outlet, specialist_press}`, `mostly_reporting = true`, owner named, no serious concerns
   - **track record:** of its items in the last 7 days that match stories, ≥ 50% were also reported by an existing evidence owner group
   - pass all → add as evidence, tier 2, with `reason_accepted`
4. Write `sources.new.json` → validate → swap.

## Registry validation (FR-STW-03)
Reject the new registry (keep the current one) if:
- schema fails
- any section has evidence from fewer than 3 owner groups
- the evidence count shrinks by more than 20% in one run
- a `company_blog` source has role evidence

## Logging
`steward.end {added, removed, demoted, rejected_candidates, registry_accepted}`.

## Tests
- Feed discovery on fixture homepages
- Health thresholds
- Candidate vetting pass/fail fixtures
- Each rejection rule

## Done when
Setup builds a valid registry from the seed list; weekly mode adds/removes correctly on fixtures; a bad registry is rejected.

## Don't
- Run inside a build window
- Use more than leftover AI quota (it runs before the Gemini reset)
- Hand-edit the registry
