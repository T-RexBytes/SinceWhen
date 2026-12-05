# Block: Source Steward

| | |
|---|---|
| **Kind** | Agent (rules + AI judgement), weekly, off the edition path |
| **Implements** | FR-STW-01, FR-STW-02, FR-STW-03, FR-SRC-01, FR-SRC-03, FR-SRC-06, FR-SRC-07 |
| **Refs** | PF §7, §13.5 · AR §9 · TRD §4.1, §9.3 · `SOURCES.md` · `PROMPTS.md` §8 |
| **Code** | `pipeline/steward/steward.py` |
| **Tasks** | T-M1-06, T-M1-22, T-M5-04 |

## Purpose
Keep the Source Registry healthy without anyone curating it by hand.

## CLI
```
python -m pipeline steward --mode setup [--data-dir data]   # first registry from seed_sources.yaml
python -m pipeline steward --mode weekly                    # Sundays 9:00 AM IST (T-M5-04)
```
`--data-dir` is the folder holding the stores (the `data` branch checkout), default `./data`. Setup prints a summary (sources written, failed sources with reasons, evidence owner groups per section) and exits 0 only if the registry was written. Tunable values (feed addresses to try, what counts as recent, the shrink limit) are in `config/steward.yaml`.

## Setup mode
1. Load `config/seed_sources.yaml` (from `SOURCES.md`). Skip every seed with `enabled: false` (logged as `steward.source_disabled` with its `disabled_reason`; it is not written to the registry).
2. For each `rss` source: fetch the homepage (and `extra_homepages`; robots.txt is respected for pages); find the feed: the seed's `feed_hint` first, if it has one (a feed address checked by hand; RSS, Atom and RDF all parse; a hint that fails is noted and discovery continues), then (`<link rel="alternate" type="application/rss+xml|atom+xml|rdf+xml">`, then `/feed`, `/rss`, `/feeds/all` under the homepage's own path and at the site root); fetch and parse each candidate through `pipeline/fetch.py` (a DTD or entity is rejected). A feed **works** if at least `min_recent_items` of its items are dated within `recent_days`. Record the first working one as `feed_url`, with `health.items_7d` and `last_ok`; otherwise mark the source **failed**: `feed_url` null, `health.fail_streak` 1, the reasons in `reason_accepted` and the Run Log. A failed source stays in the registry (the weekly Steward retries or removes it) but never counts as evidence. Failures are recorded, never fatal. `api` and `page` sources have no feed: only their homepage is checked.
3. Confirm owner groups marked *confirm* (about/legal pages + `judge_source`); unresolved → keep the outlet name as its own owner group and log a warning. **Setup runs without AI** (`judge_source` is M2, T-M2-*): every *confirm* group stays unresolved and is logged as `steward.owner_unconfirmed`.
4. Validate (below) and write the registry (validate-then-swap). Setup is the first writer of `registry/sources.json`: it works when the file does not exist yet (a fresh `data` branch) because it only writes; a normal build still treats a missing registry as corrupt (`recover_all`, TRD §10.4). If a registry already exists, the shrink rule below applies to it.

- On HTTP 429, wait once using `Retry-After` (seconds or HTTP-date), or 5 seconds if missing or invalid.
- A wait over 30 seconds fails the source immediately. A second 429 fails it as `rate_limited`. Delay-seconds must be ASCII digits; anything else that is not an HTTP-date uses the 5-second default. If a host's robots.txt ends 429, that host fails as `rate_limited` for the rest of the run with no further request. Reasons name the host only, never the path or query.
- A discovered feed or feed redirect is accepted only if its host is the homepage host with one leading `www.` removed, or a subdomain of it. Any other host is held for review in the Run Log.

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
- schema fails (one role per source, evidence tier, English only, company blogs never evidence: FR-SRC-01/03/06)
- any section has working evidence from fewer than 3 owner groups (a *working* source has `fail_streak` 0 and, for `rss`, a `feed_url`)
- the working evidence count shrinks by more than 20% (`max_evidence_shrink`) in one run
- a `company_blog` source has role evidence

## Logging
`steward.end {added, removed, demoted, rejected_candidates, registry_accepted}`.

## Tests
- Feed discovery on fixture homepages (`fixtures/steward/`): alternate links, common paths, dead, quiet and DTD feeds
- Setup on a data folder with no registry; a rejected registry leaves the current one
- Health thresholds
- Candidate vetting pass/fail fixtures
- Each rejection rule

## Done when
Setup builds a valid registry from the seed list; weekly mode adds/removes correctly on fixtures; a bad registry is rejected.

## Don't
- Run inside a build window
- Use more than leftover AI quota (it runs before the Gemini reset)
- Hand-edit the registry
