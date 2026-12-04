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
- In: `Registry` (sources with `health.fail_streak < demote threshold`)
- Out: `list[Item]` (TRD §4.2), all with `kept = true` (A2 decides)

## Window
- From: previous edition's build start − 2 hours (overlap)
- First run ever: now − 24 hours
- To: now
- Items outside the window are ignored.

## Fetch by kind
| `kind` | How | Fields |
|---|---|---|
| `rss` | GET feed → `defusedxml` check → `feedparser` | title, link, published/updated, summary |
| `api` (HN) | Top stories + Show HN IDs → item details (score and comments ignored) | title, url (or HN link for text posts), time |
| `api` (arXiv) | Listing for each category | title, abstract link, published, abstract (excerpt) |
| `page` (GitHub trending) | Read the page, extract repo name, description, link | headline = "owner/repo: description" |

Subreddit feeds are RSS. Posts linking elsewhere use the linked URL; text posts use the Reddit URL.

## Item construction
- `url`: normalised (https, strip tracking params `utm_*`, `fbclid`, `gclid`, `ref`, fragments; lowercase host)
- `id`: first 12 hex of SHA-256 of normalised URL
- `headline` ≤ 300 chars, `excerpt` ≤ 1,000 chars, HTML stripped, whitespace collapsed
- `role`, `owner_group`, `section_hints` copied from the source
- `published_at` in UTC; items with no date use the feed's fetch time and are flagged `undated` in the log

## Safety (TRD §12)
HTTPS only; ≤ 5 redirects, never to http; 5 MB cap; 300 items per feed; timeouts from `fetch.yaml`; per-domain rate limit; user agent `SinceWhenBot/1.0 (+<site>/#/about)`. Feeds don't need a robots check; article pages do (that's A4). Refused as well: private or local hosts, URLs with credentials, a body over the cap (read is aborted mid-stream), and XML with a DTD, entity or external reference (`UnsafeXmlError`, logged as `unsafe_feed`). All in `pipeline/fetch.py`.

## Parallelism
Up to 8 sources fetched at once, with the per-domain limit still applied. Total budget 8 minutes; sources not finished by then are counted as unreachable.

## Failure handling
| Failure | Result |
|---|---|
| Timeout, HTTP error, parse error | `SourceFetchError` → skip source, `sources_unreachable += 1`, increment its fail streak in the Run Log (the Steward reads it) |
| Unsafe XML | Rejected, logged as `unsafe_feed` |
| Duplicate URL across sources | Kept; A2 removes duplicates |

## Logging
`collect.source {id, items, ms, status}`, `collect.end {sources_ok, sources_unreachable, items}`.

## Tests
- Fixture feeds for each kind
- Hostile fixtures: DTD/entity XML, oversize body, http redirect, malformed dates
- URL normalisation table
- Window boundaries

## Done when
On the fixture set, the expected items are produced with correct roles and IDs, and every hostile fixture is rejected safely.

## Don't
- Fetch full article pages (A4 does that, after the bar's "found" check)
- Judge content (A2's job)
