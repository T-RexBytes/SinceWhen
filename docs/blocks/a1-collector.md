# Block: A1 Collector

| | |
|---|---|
| **Kind** | Agent (rules only, no AI) |
| **Implements** | FR-SRC-02 (role carried), FR-LEG-06, SEC-08 |
| **Refs** | PF §6.1 · AR §8.1 · TRD §4.2, §12 |
| **Code** | `pipeline/agents/a1_collector.py`, `pipeline/fetch.py` |
| **Tasks** | T-M1-04, T-M1-05, T-M1-07 |

## Purpose
Gather every recent item from every working source in the registry.

## Input → output
- In: `Registry`. A1 reads every source except an `rss` source with no `feed_url` (it failed at setup) and a source whose `health.fail_streak` has reached `fetch.yaml` `collect.max_fail_streak` (6, the number at which the weekly Steward removes it). Skipped sources are reported as `skipped`, not as unreachable.
- Out: `list[Item]` (TRD §4.2), all with `kept = true` (A2 decides)
- `run(ctx, registry)` returns the items. `collect(ctx, registry)` returns a `CollectResult`: the items plus a `SourceReport` per source (status `ok`, `unreachable`, `unsafe_feed`, `budget` or `skipped`, item count, ms, undated count, dropped entries by reason, the error), and builds the Run Log step entries (`counts()`, `drops()`, `run_errors(at)`) for the Orchestrator.

## Window
- From: previous edition's build start − `window.overlap_hours` (2) in `fetch.yaml`. A1 checks earlier IST dates newest first within the retention period and uses the first Run Log (`logs/<key>.json`) with `staged_at` set. A staged Sunday weekly supplies the same two-hour overlap for Monday as a staged daily supplies for the next build. The window never starts earlier than `retention_days` before now, and always covers at least the last `window.first_run_hours` (24), so the paper after a late or manual publish is still a full one.
- First run ever (no such log): now − `window.first_run_hours` (24)
- To: now (inclusive at both ends)
- Items outside the window are ignored (counted in `drops` as `outside_window`). A4 reads pending Forming evidence from `memory/forming.json` and pairs it with new items after grouping. The feed window applies only to new collection (FR-CON-05).

## Fetch by kind
| `kind` | How | Fields |
|---|---|---|
| `rss` | GET feed → `defusedxml` check → `feedparser` | title, link, published/updated, summary |
| `api` (HN) | `topstories` + `showstories` IDs (`collect.hn_items_per_list` each) → `item/<id>` details (score and comments ignored; dead, deleted and non-story items skipped; one unreadable story is skipped, all unreadable = source unreachable) | title, url (or HN link for text posts), time |
| `api` (arXiv) | The Atom API (`export.arxiv.org/api/query`, newest first, `collect.arxiv_max_results`) for the category in the source's listing URL (`/list/<category>/recent`) | title, abstract link, published, abstract (excerpt) |
| `page` (GitHub trending) | Read the page (robots.txt checked), extract repo name, description, link of up to `collect.trending_max_repos` repositories | headline = "owner/repo: description"; the page has no dates (undated) |

Subreddit feeds are RSS. Posts linking elsewhere use the linked URL; text posts use the Reddit URL.

## Item construction
- `url`: normalised (https, strip tracking params `utm_*`, `fbclid`, `gclid`, `ref`, fragments; lowercase host)
- `id`: first 12 hex of SHA-256 of normalised URL
- `headline` ≤ 300 chars, `excerpt` ≤ 1,000 chars, HTML stripped, whitespace collapsed; text over the limit is cut and ends in "…"
- `role`, `owner_group`, `section_hints` copied from the source. A discovery source's items stay discovery whatever they link to; they never confirm a fact
- `labels`: the entry's own category and section labels (RSS `<category>`, `dc:subject`, Atom `category` term and label), HTML stripped, ≤ 10, each ≤ 100 chars, no repeats ignoring case. A2's exclusion rule reads them (TRD §7.1)
- `published_at` in UTC; items with no usable date (missing or malformed) use the fetch time and are counted as `undated` in the log
- An entry with no usable link or no title is skipped (`no_link_or_title`)
- The same URL twice in one source is kept once (`duplicate_url`, the first)

## Safety (TRD §12)
HTTPS only; ≤ 5 redirects, never to http; 5 MB cap; 300 items per feed; timeouts from `fetch.yaml`; per-domain rate limit; user agent `SinceWhenBot/1.0 (+<site>/#/about)`. Feeds don't need a robots check; article pages do (that's A4). Refused as well: private or local hosts, URLs with credentials, a body over the cap (read is aborted mid-stream), and XML with a DTD, entity or external reference (`UnsafeXmlError`, logged as `unsafe_feed`). All in `pipeline/fetch.py`.

Before connecting, including on redirects, the fetcher resolves the host and requires every returned address to be public (TRD §12). DNS failure counts as a source fetch error. DNS rebinding between the check and HTTPX's connection remains possible.

## Parallelism
A1 fetches up to 12 sources at once and still applies the per-domain limit. Its 8-minute budget comes from `budget.yaml` `steps_min.a1_collector` via the step-scoped context. A1 stops starting sources when the budget runs out, and the multi-request Hacker News reader checks the budget between requests. A1 counts those sources as unreachable (`budget`) and keeps items from its successful reads. The 45-second `timeouts.total_s` in `fetch.yaml` caps the time for a single fetch across all redirect hops and the body, excluding rate-limit waits. This guards against a server that drips bytes below the per-chunk `read_s` timeout (`FetchDeadlineError`).

## Failure handling
| Failure | Result |
|---|---|
| Timeout, HTTP error, parse error | `SourceFetchError` → skip source, `sources_unreachable += 1`, and one entry in the Run Log's `errors` (`CollectResult.run_errors`: `block` a1_collector, `type` the exception class, `msg` `source <id>: <reason>`), which the Steward reads for its fail streak |
| Unsafe XML | Rejected, status `unsafe_feed` (error type `UnsafeXmlError`) |
| Step budget used up | Source not read, status `budget` (error type `DeadlineReached`) |
| Duplicate URL across sources | Kept (Item IDs are equal: the ID is derived from the URL alone); A2 keeps the earliest copy and removes the others (a2-gatekeeper.md step 2, TRD §7.1) |

## Logging
`collect.start {sources, window_start, window_end}`, `collect.source {id, items, ms, status, undated, dropped}` (a failed source also carries the reason in `msg`; level `warn`), `collect.end {sources_ok, sources_unreachable, sources_skipped, items}`.

## Config
`fetch.yaml`: `timeouts` (incl. `total_s`), `window`, `collect` (limits for the api and page kinds, `max_fail_streak`), `max_parallel_sources`, `tracking_params`. `budget.yaml`: `steps_min.a1_collector`.

## Tests
- Fixture feeds for each kind (`fixtures/collector/`; `tests/test_a1_collector.py`)
- Hostile fixtures: DTD/entity XML, oversize body, http redirect, malformed dates (`tests/test_fetch.py`, `fixtures/feeds/hostile/`)
- URL normalisation table
- Window boundaries
- Per-fetch deadline (a dripping server, redirect chain)

## Done when
On the fixture set, the expected items are produced with correct roles and IDs, and every hostile fixture is rejected safely.

## Don't
- Fetch full article pages (A4 does that, after the bar's "found" check)
- Judge content (A2's job)
