# Block: Source Steward

| | |
|---|---|
| **Kind** | Agent (rule-based setup) |
| **Implements** | FR-STW-01, FR-STW-02, FR-STW-03, FR-SRC-01, FR-SRC-03, FR-SRC-06, FR-SRC-07 |
| **Refs** | PF §7, §13.5 · AR §9 · TRD §4.1, §9.3 · `SOURCES.md` · `PROMPTS.md` §8 |
| **Code** | `pipeline/steward/steward.py` |
| **Tasks** | T-M1-06, T-M1-22, T-M5-04 |

## Purpose
Build a checked registry from curated seeds. The build calls setup when it needs a registry refresh.

## CLI
```
python -m pipeline steward --mode setup [--data-dir data]   # first registry from seed_sources.yaml
```
`--data-dir` is the folder holding the stores (the `data` branch checkout), default `./data`. Setup prints a summary (sources written, failed sources with reasons, evidence owner groups per section) and exits 0 only if the registry was written. Tunable values (feed addresses to try, what counts as recent, the shrink limit) are in `config/steward.yaml`.

## Setup mode
1. Load `config/seed_sources.yaml` (from `SOURCES.md`). Skip every seed with `enabled: false` (logged as `steward.source_disabled` with its `disabled_reason`; it is not written to the registry).
2. For each `rss` source: fetch the homepage (and `extra_homepages`; robots.txt is respected for pages); find the feed: the seed's `feed_hint` first, if it has one (a feed address checked by hand; RSS, Atom and RDF all parse; a hint that fails is noted and discovery continues), then (`<link rel="alternate" type="application/rss+xml|atom+xml|rdf+xml">`, then `/feed`, `/rss`, `/feeds/all` under the homepage's own path and at the site root); fetch and parse each candidate through `pipeline/fetch.py` (a DTD or entity is rejected). A feed **works** if at least `min_recent_items` of its items are dated within `recent_days`. Record the first working one as `feed_url`, with `health.items_7d` and `last_ok`; otherwise mark the source **failed**: `feed_url` null, `health.fail_streak` 1, the reasons in `reason_accepted` and the Run Log. A failed source stays in the registry (the weekly Steward retries or removes it) but never counts as evidence. Failures are recorded, never fatal. `api` and `page` sources have no feed: only their homepage is checked.
2. Try the configured feed hint, advertised links and common feed paths, including `extra_homepages`. An RSS feed needs one dated item from the last seven days. Try up to eight feed addresses per seed. Probe configured API and page listings.
3. Setup preserves each seed's configured `owner_group`. It runs without AI and logs pending ownership reviews as `steward.owner_unconfirmed`. Feeds from one publisher share an owner group during that review.
4. Validate (below) and write the registry (validate-then-swap). Setup is the first writer of `registry/sources.json`: it works when the file does not exist yet (a fresh `data` branch) and keeps failed seeds with their IDs. The shrink rule applies when there is a prior registry.

- On HTTP 429, wait once using `Retry-After` (seconds or HTTP-date), or 5 seconds if missing or invalid.
- A wait over 30 seconds fails the source immediately. A second 429 fails it as `rate_limited`. Delay-seconds must be ASCII digits; anything else that is not an HTTP-date uses the 5-second default. If a host's robots.txt ends 429, that host fails as `rate_limited` for the rest of the run with no further request. Reasons name the host only, never the path or query.
- A discovered feed or feed redirect is accepted only if its host is the homepage host with one leading `www.` removed, or a subdomain of it. Any other host is held for review in the Run Log.

## Weekly mode

Weekly maintenance, health-based removal, candidate vetting and `steward.yml` are not built yet. `--mode weekly` exits 2.

## Registry validation (FR-STW-03)
Reject the new registry (keep the current one) if:
- schema fails (one role per source, evidence tier, English only, company blogs never evidence: FR-SRC-01/03/06)
- any section has working evidence from fewer than 3 owner groups (a *working* source has `fail_streak` 0 and, for `rss`, a `feed_url`)
- the working evidence count shrinks by more than 20% (`max_evidence_shrink`) in one run
- a `company_blog` source has role evidence

## Logging

The setup log records source results and pending owner reviews. The CLI summary lists failed sources and working evidence owner counts by section.

## Tests
- Feed discovery on fixture homepages (`fixtures/steward/`): alternate links, common paths, dead, quiet and DTD feeds
- Setup on a data folder with no registry; a rejected registry leaves the current one
- Each rejection rule

## Done when

Setup builds a valid registry from seeds and keeps the prior registry if a replacement fails.

## Don't

Use the seed configuration to change the registry. Keep the section evidence checks in place.
