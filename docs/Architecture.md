# Since When — Architecture

This document says **how every block in `ProcessFlow.md` is built and where it runs**. It follows ProcessFlow one to one: every block, store, rule and backup there has a matching implementation here. Each section names the ProcessFlow section it implements, as **(PF §x)**.

Ground rules:
- **₹0, permanently.** Every service here is used on a free plan that needs no card.
- **Nothing depends on the author's computer or internet.** Everything runs on GitHub and Cloudflare.
- **Rules decide, AI assists.** Free AI capacity is spent only where rules can't do the job.
- **Free-tier limits change.** Every limit is a config value, measured at setup (§17) and tracked live by the Quota Ledger (§6.4), not hard-coded.

Related: `IDEA.md`, `ProcessFlow.md`. Visual design is decided separately.

---

## 0. ProcessFlow → Architecture map

| ProcessFlow | Block | Architecture |
|---|---|---|
| §2, §5.1 | Scheduler | §4 |
| §5.2 | Orchestrator, AI budget, quality ladder | §5, §6, §7 |
| §5.3 | Publisher | §11 |
| §5.4 | Watchdog | §12 |
| §6.1 | A1 Collector | §8.1 |
| §6.2 | A2 Gatekeeper | §8.2 |
| §6.3 | A3 Grouper | §8.3 |
| §6.4 | A4 Verifier | §8.4 |
| §6.5 | A5 Historian | §8.5 |
| §6.6 | A6 Editor | §8.6 |
| §6.7 | A7 Writer | §8.7 |
| §6.8 | A8 Auditor | §8.8 |
| §6.9 | A9 Assembler | §8.9 |
| §7 | Source Steward | §9 |
| §3, §4 | Sources, stores, 7-day rule | §10 |
| §10 | Reader site | §13 |
| §11 | Where AI is used | §6.2 |
| §12, §13 | Failure handling, backups | §14 |
| §14 | Starting Source Registry | §10.3, §17 |

---

## 1. Platform overview

### 1.1 Where everything runs

```mermaid
flowchart TD
    subgraph CF["Cloudflare (free)"]
        WK["Trigger Worker<br/>cron timers"]
        PG["Pages: main site host"]
    end

    subgraph GH["GitHub (free, public repo)"]
        WF1["build workflow<br/>Orchestrator + A1 to A9"]
        WF2["watchdog workflow"]
        WF3["steward workflow"]
        WF4["backup workflow"]
        DB[("data branch<br/>stores")]
        ART[("run artifacts<br/>checkpoints")]
        REL[("releases<br/>weekly snapshots")]
        GP["GitHub Pages: mirror host"]
    end

    subgraph AI["Free AI providers"]
        G1["Gemini API"]
        G2["Groq"]
        G3["GitHub Models"]
        G4["Workers AI"]
    end

    WK -->|"dispatch"| WF1
    WK -->|"dispatch"| WF2
    WK -->|"dispatch"| WF3
    WF1 --> AI
    WF1 <--> DB
    WF1 <--> ART
    WF1 -->|"deploy"| PG
    WF1 -->|"deploy"| GP
    WF4 --> REL
    READER["Reader"] --> PG
    READER -.->|"if main is down"| GP
```

### 1.2 Services and free plans

| Service | Used for | Free-plan facts that matter |
|---|---|---|
| **GitHub** (public repo) | Code, workflows, stores, snapshots, mirror site | Actions is free on standard runners in public repos. In public repos, scheduled workflows switch off after 60 days with no activity, so GitHub's own scheduler is only the backup trigger here. |
| **Cloudflare Workers** | Primary trigger | Free plan: 100,000 requests a day, 10 ms CPU per run, and 5 cron triggers per account. This design uses 3 (one cron string can hold several times). |
| **Cloudflare Pages** | Main site host | Static files only, free subdomain `*.pages.dev` |
| **Google Gemini API** | Highest-quality writing and extraction | Has a free tier. Daily request quotas reset at midnight Pacific time, which matters for scheduling (§7.2). |
| **Groq** | Fast, small classification jobs | Free plan needs no card; going over a limit returns a 429 error, not a charge. Sample text-model limits are about 1,000 requests and 200,000 tokens a day per model. |
| **GitHub Models** | Independent second reviewer, backup writer | Called from Actions using the built-in token with `models: read`, so no extra key is needed. |
| **Cloudflare Workers AI** | Last-resort backup | Small free daily allocation |

**One account per service.** Free limits are never stretched with extra accounts; that breaks providers' terms.

### 1.3 Accounts needed (all free, no card)
GitHub · Cloudflare · Google AI Studio (Gemini key) · Groq

---

## 2. Repository layout

One public repository: **`github.com/t-rexbytes/SinceWhen`** (owner: Sourish Panda).

```
SinceWhen/                        (main branch: code)
├── .github/workflows/
│   ├── build.yml                 Orchestrator + A1–A9           (PF §5.2, §6)
│   ├── watchdog.yml              Watchdog                        (PF §5.4)
│   ├── steward.yml               Source Steward                  (PF §7)
│   ├── backup.yml                Weekly snapshot                 (PF §13.4)
│   └── site.yml                  Redeploys site when site code changes
├── worker/trigger/               Cloudflare Worker: cron → dispatch (PF §5.1)
├── pipeline/
│   ├── orchestrator.py           Runs steps, checkpoints, budget  (PF §5.2)
│   ├── agents/
│   │   ├── a1_collector.py
│   │   ├── a2_gatekeeper.py
│   │   ├── a3_grouper.py
│   │   ├── a4_verifier.py
│   │   ├── a5_historian.py
│   │   ├── a6_editor.py
│   │   ├── a7_writer.py
│   │   ├── a8_auditor.py
│   │   └── a9_assembler.py
│   ├── steward/steward.py        Source Steward                  (PF §7)
│   ├── publisher.py              Staging + deploy                (PF §5.3)
│   ├── watchdog.py               Health checks                   (PF §5.4)
│   ├── ai/
│   │   ├── providers/            One client per provider
│   │   ├── router.py             Job → provider chain
│   │   ├── ledger.py             Quota Ledger
│   │   └── prompts/              One prompt file per AI job
│   ├── rules/
│   │   ├── exclusions.py         Opinion / clickbait / etc. patterns
│   │   ├── independence.py       Owner groups, republished copies
│   │   ├── numbers.py            Number normalisation and matching
│   │   └── headlines.py          Headline rules (sharp, never false)
│   ├── stores/                   Read/validate/swap for each store
│   ├── schemas/                  Data contracts (§10.2)
│   └── local_models/             Embeddings + entity extraction (§7.3)
├── config/
│   ├── schedule.yaml             Times (PF §2)
│   ├── sections.yaml             Sections, caps, ranking weights (PF §6.6)
│   ├── providers.yaml            Provider chains per job, limits (§6)
│   ├── budget.yaml               AI budget, quality ladder thresholds (§7)
│   ├── seed_sources.yaml         Starting registry (PF §14)
│   └── …                         Rule settings and fetch limits (full list: TRD §8)
├── site/                         Static reader site (PF §10)
└── docs/
    ├── IDEA.md
    ├── ProcessFlow.md
    ├── Architecture.md
    └── blocks/                   One .md per block
```

```
data branch (stores, PF §4)
├── registry/
│   ├── sources.json              current
│   └── sources.json.lkg          last-known-good
├── memory/
│   ├── stories.json              7-day Story Memory
│   └── stories.json.lkg
├── archive/
│   ├── index.json                list of editions + release times
│   └── editions/<edition-key>.json   (7 days)
├── logs/<edition-key>.json       Run Log (7 days)
├── quota/ledger.json             Quota Ledger
└── status.json                   live / delayed note
```

**Language:** Python 3.12. **Dependencies (short list):** `httpx` (HTTP), `feedparser` (RSS/Atom), `pydantic` (schemas), `trafilatura` (article text), `rapidfuzz` (fuzzy matching), `sentence-transformers` (local embeddings), `spacy` + `en_core_web_sm` (names, organisations, numbers), `pyyaml`.

---

## 3. Configuration

| File | Holds | Implements |
|---|---|---|
| `schedule.yaml` | Build start, cutoff, release times; Steward slot | PF §2 |
| `sections.yaml` | Section list and order, cap 8 per section, Trending 5, Forming 5, ranking weights, Tech-vs-Industry rule keywords | PF §6.6 |
| `providers.yaml` | Per AI job: ordered provider/model chain; per model: RPM, RPD, TPM, TPD (filled at setup) | §6 |
| `budget.yaml` | Max AI calls and tokens per edition, quality-ladder thresholds | PF §5.2, §7 |
| `seed_sources.yaml` | Starting sources with role, sections, owner, paywall flag | PF §14 |

Everything that might need tuning lives in config, not code.

---

## 4. Scheduler and triggers (PF §2, §5.1, §13.2)

### 4.1 Times

| Event | IST | UTC | Primary | Backup |
|---|---|---|---|---|
| Morning build | 6:30 AM | 01:00 | Worker → dispatch `build.yml` | GitHub schedule 01:15 |
| Morning watchdog | 7:50 AM | 02:20 | Worker → dispatch `watchdog.yml` | GitHub schedule 02:25 |
| **Morning release** | **8:00 AM** | **02:30** | Time-gated (§11.2) | — |
| Evening build | 5:30 PM | 12:00 | Worker → dispatch `build.yml` | GitHub schedule 12:15 |
| Evening watchdog | 6:50 PM | 13:20 | Worker → dispatch `watchdog.yml` | GitHub schedule 13:25 |
| **Evening release** | **7:00 PM** | **13:30** | Time-gated (§11.2) | — |
| Source Steward | Sun 9:00 AM | Sun 03:30 | Worker → dispatch `steward.yml` | GitHub schedule Sun 03:45 |
| Weekly snapshot | Sun 9:45 AM | Sun 04:15 | GitHub schedule | Next run |

The Steward runs Sunday 9:00 AM. That's after the morning release and before the Gemini quota reset (§7.2), so it uses leftover quota and never takes from an edition.

### 4.2 Trigger Worker
- **3 cron strings:** `0 1,12 * * *` (builds), `20 2,13 * * *` (watchdog), `30 3 * * 0` (Steward).
- On fire: works out the **edition key** (`2026-12-04-morning`) from UTC time and calls GitHub's `workflow_dispatch` API with it.
- Holds one secret: a fine-grained GitHub token limited to *Actions: write* on this one repo.
- Logs every dispatch. Its CPU use is tiny, since waiting on the network doesn't count toward the 10 ms limit.

### 4.3 Only one build per edition
- `build.yml` uses `concurrency: group: build-<edition-key>`, so a second trigger queues behind the first and never runs alongside it.
- First step: if `<edition-key>` is already **staged** in `archive/index.json`, exit immediately. This makes the backup trigger safe.
- **Keepalive:** the build commits to the `data` branch twice a day, so the repo never reaches 60 days without activity and GitHub's own schedules stay enabled.

---

## 5. Orchestrator (PF §5.2)

### 5.1 The build workflow
- **Runner:** `ubuntu-latest` (standard, free in public repos).
- **Timeout:** 75 minutes (6:30 → 7:45, or 5:30 → 6:45).
- **Steps:**
  1. Checkout `main` (code) and `data` (stores)
  2. Restore caches: pip packages, embedding model, spaCy model
  3. Run `orchestrator.py --edition <key>`
  4. Publisher stages and deploys (§11)
  5. Commit store changes to `data`
- **Permissions:** `contents: write` (data branch), `models: read` (GitHub Models), `actions: read` (checkpoints).

### 5.2 Checkpoints
- After each agent step, its output is saved as a **workflow artifact** named `ckpt-<edition-key>-<step>`, kept for 1 day.
- On a resume, the Orchestrator downloads existing checkpoints for the key through GitHub's API and starts from the first missing step.
- Bulky working data (article texts) lives only in checkpoints, never in the `data` branch, which keeps the repo small.

### 5.3 Deadline control
- Each step has a **time budget** (from `budget.yaml`). The Orchestrator checks the clock before each step and each story.
- At cutoff minus 5 minutes, remaining stories go to plain fallback (PF §6.8) and assembly starts.

### 5.4 AI budget and quality ladder
- The budget per edition comes from the Quota Ledger (§6.4): calls and tokens actually left today across all providers.
- **Before writing**, the Orchestrator estimates the cost of the planned edition. If it won't fit, it picks the lowest quality-ladder level that does (PF §5.2), and logs the level.
- Ladder levels only cut AI writing and review. **Rule checks always run.**

---

## 6. AI layer (PF §5.2, §11)

### 6.1 Provider clients
- All four providers are called through one internal interface: `complete(job, prompt, schema) → validated result`.
- Gemini, Groq and GitHub Models expose OpenAI-compatible or simple REST endpoints. Each client handles its own auth, retries with backoff on 429/5xx, and reads rate-limit headers into the Ledger.

### 6.2 Job → provider chain (implements PF §11)

| AI job | Block | Primary | Backup 1 | Backup 2 | Why |
|---|---|---|---|---|---|
| Unsure-item check | A2 | Groq | Workers AI | Gemini | Cheap yes/no; batched |
| Group confirm/split | A3 | Groq | Gemini | GitHub Models | Short, batched |
| Fact extraction | A4 | Gemini (model A) | GitHub Models | Groq | Needs accuracy and long context |
| "Real new facts?" | A5 | Gemini (model B) | GitHub Models | Groq | Judgement |
| Section tie-break | A6 | Groq | Gemini | — | Tiny |
| Writing | A7 | Gemini (model B) | GitHub Models | Groq | Best free writing quality |
| Second review | A8 | **GitHub Models** | Groq | — | **Never the same provider that wrote the story** |
| Source judging | Steward | Gemini (leftover quota) | GitHub Models | — | Weekly, off the critical path |

"Model A" and "model B" are two different Gemini models. Their daily limits are counted separately, so splitting the load across them adds capacity within the terms. Exact models are set in `providers.yaml` at setup: the strongest models available on each free tier at that time.

### 6.3 Output discipline
- Every AI job has a **schema**. Output is parsed and validated; invalid output counts as a failure and moves to the next provider.
- Prompts live in `ai/prompts/`, one file per job, versioned with the code.
- Temperature is low for extraction and checking, moderate for writing.

### 6.4 Quota Ledger
- `quota/ledger.json` tracks, per provider and model: requests and tokens used today, the reset time, and the last 429 seen.
- **Before each call**, the router picks the first provider in the chain with enough remaining quota. **After each call**, it records usage, preferring the provider's own rate-limit headers.
- **Pacing:** calls are spaced to stay under each model's per-minute limit, which is easy with about 190 calls spread over the build window.
- Limits start from values measured at setup (§17) and correct themselves when a provider reports different numbers.

---

## 7. Getting the most quality from free tiers

### 7.1 Estimated AI use per edition (worst case: 40 printed + 5 Forming)

| Job | Calls | Tokens (approx.) | How it's kept small |
|---|---|---|---|
| A2 unsure items | ~6 | ~40k | Only unsure items; 25 per call |
| A3 confirm/split | ~10 | ~60k | Only doubtful groups; batched |
| A4 fact extraction | ~50 | ~150k | Only the relevant paragraphs are sent (§7.3) |
| A5 new facts | ~15 | ~30k | Only stories already in memory; sends stored facts, not old text |
| A6 tie-breaks | ~3 | ~10k | Rare |
| A7 writing | ~45 | ~220k | One call per story returns headline, bullets, brief, source lines together |
| A8 second review | ~45 | ~135k | Sends the draft + only the facts it cites |
| Rewrites | ~7 | ~30k | About 15% of stories |
| **Total** | **~180–190** | **~650–700k** | |

That's about 380 calls and 1.3–1.4 million tokens a day, spread over four providers and several models. The heaviest jobs (A4, A5, A7) go to the provider with the most generous free capacity, and the small jobs go to Groq. Real numbers are measured during the first week and the budget is tuned in `budget.yaml`.

### 7.2 Scheduling around quota resets
- Gemini's daily quotas reset at **midnight Pacific**, which is **1:30 PM IST** (12:30 PM during US daylight saving).
- That reset falls **between the morning and evening builds**, so **each edition gets a fresh daily Gemini quota.** This is the single biggest free quality boost in the design.
- The Steward runs Sunday 9:00 AM, before the reset, so it only uses morning leftovers.

### 7.3 Free quality that uses no AI quota
These run **on the GitHub runner itself**, so they cost nothing and have no limits:
- **Local embeddings** (a small sentence-embedding model, cached between runs): power A3 grouping, A5 story matching, and choosing which paragraphs A4 sends to the AI.
- **Local entity extraction** (spaCy small English model): names, organisations, products, numbers. Powers grouping and the Auditor's name/number checks.
- **Number normalisation:** `1.2 billion` = `1,200,000,000` = `$1.2bn`, so the Verifier and Auditor compare real values, not text.
- **Full article text** (extracted from each evidence page): facts are checked against what the article actually says, not just its excerpt.

### 7.4 What never degrades, whatever the quota
The bar (A4), independence counting, fact labels, the Auditor's rule checks, headline rules, the 7-day rule, the schedule.

---

## 8. Agent blocks (PF §6)

Every agent: reads its input checkpoint → does its job → writes its output checkpoint → logs counts and drops to the Run Log.

### 8.1 A1 Collector (PF §6.1)
- **Module:** `a1_collector.py`. **AI:** none.
- **Reads:** `registry/sources.json`.
- **Fetches by source kind:**

| Kind | Method |
|---|---|
| News outlets, official blogs, arXiv | RSS/Atom via `feedparser` |
| Hacker News | Official HN API (top and Show HN stories) |
| Subreddits | Public subreddit feeds (may be blocked from cloud IPs; discovery only) |
| GitHub trending | Page read (fragile; discovery only) |

- **Window:** since the previous edition's build start + 2-hour overlap; 24 hours on the first run.
- **Politeness:** an identifying user agent, per-domain rate limit, HTTPS only, response size cap, timeouts.
- **Output:** `items[]` → checkpoint `a1`.

### 8.2 A2 Gatekeeper (PF §6.2)
- **Module:** `a2_gatekeeper.py`. **AI:** Groq for unsure items only, batched.
- **Rules:** registry membership, duplicate links (normalised URLs), exclusion patterns from `rules/exclusions.py` (`/opinion/`, `/analysis/`, `/sponsored/`, section labels, outlet type).
- **Tags:** owner group and republished-copy flag from `rules/independence.py`; role (discovery/evidence) from the registry.
- **Output:** `kept_items[]` + drop reasons → checkpoint `a2`.

### 8.3 A3 Grouper (PF §6.3)
- **Module:** `a3_grouper.py`. **AI:** Groq for doubtful groups only.
- **Method:** local embeddings of headline + excerpt → similarity clustering within a time window → boosted by shared entities (spaCy). Clusters in the uncertain similarity band go to AI for confirm/split.
- **Output:** `candidates[]` (each with its items) → checkpoint `a3`.

### 8.4 A4 Verifier (PF §6.4)
- **Module:** `a4_verifier.py`. **AI:** fact extraction only.
- **Rules:**
  1. Merge items by owner group and republished copies.
  2. Found = independent places ≥ 2.
  3. Verified = at least 1 evidence outlet.
  4. Fail either → Forming candidate.
- **For print candidates:** download full article text for the evidence items (trafilatura, robots.txt respected; paywalled → visible text only) → pick the most relevant paragraphs with local embeddings → AI extracts facts and figures into a schema → **every extracted fact is checked against the article text** (entity and normalised-number match) → anything unmatched is discarded.
- **Labels (rules):** confirmed = 2 independent evidence sources agree; figures differ = they disagree (all values kept with source); claim = one side.
- **Output:** `print[]` and `forming[]` with labelled facts → checkpoint `a4`.

### 8.5 A5 Historian (PF §6.5)
- **Module:** `a5_historian.py`. **AI:** "real new facts?" for matched stories only.
- **Matching:** local embeddings + entities against `memory/stories.json` (7 days).
- **Important** = stored flag (was in Trending or top 3 of its section).
- **New facts:** the AI compares new labelled facts with stored facts; the result is confirmed by rules (a new fact must not normalise-match a stored one).
- **Output:** each story marked new / update / drop, with timeline → checkpoint `a5`.

### 8.6 A6 Editor (PF §6.6)
- **Module:** `a6_editor.py`. **AI:** Groq tie-break only.
- **Section rules:** keyword and entity rules from `sections.yaml` (shipped/launched/outage → Tech News; funding/acquisition/lawsuit/regulation → Industry & Policy, etc.).
- **Score:** weighted sum of independent evidence count, places found, recency, update-of-important, confirmed-fact count. Weights live in `sections.yaml`.
- **Selection:** top 5 overall → Trending (removed from their sections, labelled with their section); each section keeps its top 8 (no padding); Forming keeps its top 5.
- **Output:** ordered layout → checkpoint `a6`.

### 8.7 A7 Writer (PF §6.7)
- **Module:** `a7_writer.py`. **AI:** Gemini model B (chain in §6.2).
- **Input per story:** evidence items' relevant paragraphs, labelled facts, earlier timeline (updates only). Discovery items are never sent.
- **One call → one schema:** headline, 3 bullets, brief (what / why / numbers / confirmed vs claimed / timeline), one source line per evidence source.
- **Order:** Trending first, then each section by rank, then Forming. The best quota goes to the most important stories.
- **Output:** drafts → checkpoint `a7`.

### 8.8 A8 Auditor (PF §6.8)
- **Module:** `a8_auditor.py`. **AI:** GitHub Models second review (never the writing provider).
- **Rule checks:**
  - Every name (spaCy) and number (normalised) in the draft must appear in the story's evidence text → otherwise the line is removed.
  - Every "confirmed" fact must match 2 evidence sources.
  - Claims must use claim wording.
  - Headline rules from `rules/headlines.py`: 6–14 words and at most 90 characters; no `?` or `!`; banned loaded and hype words; every name and number supported by the sources; any number used must be a confirmed fact; a one-sided statement must be attributed ("…, X says").
- **Then:** the AI second review checks tone and claim wording.
- **Failure path:** one rewrite (back to A7, same story) → plain fallback (headline = the strongest evidence headline that passes the headline rules; bullets = top evidence sentences) → drop.
- **On approval:** the story is added to Story Memory (written at commit, §10.4).
- **Output:** approved stories → checkpoint `a8`.

### 8.9 A9 Assembler (PF §6.9)
- **Module:** `a9_assembler.py`. **AI:** none.
- **Builds:** `editions/<edition-key>.json` (schema in §10.2) with edition info, Trending, sections in order, Forming, every story, run numbers, quality-ladder level.
- **Validates** the edition against its schema before handing it to the Publisher.

---

## 9. Source Steward (PF §7, §13.5)
- **Workflow:** `steward.yml`, weekly (§4.1), 60-minute timeout.
- **Discovery of candidates:** counts the domains linked from discovery sources in the last 7 days' Run Logs → frequent domains not yet in the registry.
- **Vetting:** rules (feed exists and parses, posting frequency, not on exclusion lists) + AI judgement (reporting vs opinion, owner identification, content-farm signals) + **track record** (how often its stories were also reported by existing evidence sources).
- **Health of existing sources:** consecutive fetch failures, silence, low track record → demote or remove.
- **Safe replace:** writes `sources.json.new` → validates it (schema, every section keeps evidence from ≥ 3 owner groups, shrink ≤ 20%) → swaps it in and keeps the old one as `sources.json.lkg`. On failure, the old registry stays.
- **First setup run:** loads `seed_sources.yaml`, finds and tests each feed, records owner groups, writes the first registry.

---

## 10. Stores and data contracts (PF §3, §4)

### 10.1 Where stores live
All stores are JSON files on the **`data` branch** (layout in §2). Git gives history for free, and the weekly snapshot (§14.4) keeps the branch small.

### 10.2 Data contracts (schemas in `pipeline/schemas/`)
A summary for orientation. The exact fields, types and rules are in TRD §4, which wins if this list ever differs.

**Source** (Source Registry `registry/sources.json` = `{schema_version, sources[]}`)
`id, name, homepage, feed_url, kind (rss|api|page), role (discovery|evidence), category, sections[], owner_group, tier (1|2, null for discovery), paywalled, language (en), reason_accepted, added_at, health {last_ok, fail_streak, items_7d, corroboration_rate}`

**Item** (A1–A3; checkpoints only)
`id, source_id, role, url, headline, excerpt, published_at, owner_group, republished_of, kept, drop_reason, section_hints[], labels[]`

**Story** (A4–A8, editions; Story Memory keeps every field except `brief`)
`id, section, status (new|update), important, first_seen, updated, item_ids[], independent_count, places_found, verified, bar (print|forming), facts[] {id, text, entities[], value, unit, label (confirmed|figures_differ|claim), claimed_by, values[] {value, unit, source_item_id}, source_item_ids[]}, timeline[] {at, text}, headline, bullets[3], brief {what, why, numbers[], confirmed[], claimed[]} or null, sources[] {outlet, url, title, published_at, why, item_id}, written_by (ai|plain), ai_provider, rank_score, previous_edition`

**Edition**
`schema_version, key, kind (morning|evening), date, release_at (ISO, IST), built_at, quality_level, trending[], sections {world, tools_agents, research, tech, industry_policy: [story]}, forming[], sections_unreachable[], stats {items_collected, items_kept, stories_found, printed, forming, sources_ok, sources_unreachable, ai_calls, ai_tokens}`

**Archive index**
`editions[] {key, kind, release_at, path, printed}`, newest first, 7 days only (exact shape: TRD §4.7).

### 10.3 Starting registry
`config/seed_sources.yaml` holds the PF §14 list. The Steward's first run (§9) turns it into `registry/sources.json`.

### 10.4 Writes and the 7-day rule
- Every store write is **validate-then-swap** with a `.lkg` copy (PF §13.4).
- At commit time the build also removes stories, editions and logs older than 7 days.
- One commit per run, with the message `edition <key>`.

---

## 11. Publisher (PF §5.3, §13.6)

### 11.1 Deploy
- After A9, `publisher.py`:
  1. Writes the edition to `archive/editions/`, adds it to `archive/index.json` with `release_at` = 8:00:00 or 7:00:00 IST
  2. Removes editions older than 7 days from the index
  3. Deploys the built site (`site/dist/`) + `archive/` to **Cloudflare Pages** (direct upload with `wrangler`)
  4. Deploys the same files to **GitHub Pages** (mirror)
- Deploys finish well before release time (staged by 7:45 / 6:45).

### 11.2 Exact release: time gating
- The site loads `archive/index.json` and shows **the newest edition whose `release_at` has passed**.
- **"Now" comes from the server, not the visitor's device:** the site reads the `Date` header from a small request to its own host, so a wrong phone clock can't show an edition early or late.
- At 8:00:00 the newest edition becomes visible to everyone at once. Nothing has to deploy at that moment.
- `index.json` is served with a very short cache time, so no visitor is stuck on an old list.
- Trade-off (accepted): the staged file is fetchable about 15 minutes early if someone knows its address.

---

## 12. Watchdog (PF §5.4, §13.2, §13.6)
- **Workflow:** `watchdog.yml` at 7:50 AM / 6:50 PM (§4.1).
- **Checks:**
  1. Is `<edition-key>` staged in `index.json`?
  2. Does the edition validate, with at least 1 printed story?
  3. Is the build still running?
- **Decisions:**

| Situation | Action |
|---|---|
| Staged and valid | Log OK |
| Build still running | Wait until 7:58 / 6:58, re-check |
| Build failed, time remains | Dispatch one resume of `build.yml` (checkpoints) |
| Nothing valid by 7:58 / 6:58 | Write `status.json` = delayed; deploy status only; previous edition stays live with "The morning edition is delayed." |

- **After release** (a GitHub schedule at 8:10 / 7:10): fetches both hosts, confirms they serve the new edition, logs the result.
- **Alerts:** GitHub emails the repo owner when a workflow fails. Free, with no extra setup.

---

## 13. Reader site (PF §10)
- **Static files:** written in TypeScript and built with Vite into plain HTML, CSS and JavaScript. No UI framework, no server code. Visual design: `Theme.md`.
- **Installable** on a phone (web app manifest + offline cache of the site's own files and recently opened editions).
- **Loads:** `archive/index.json` → picks the edition by server time (§11.2) → renders it → `status.json` for a delayed note.
- **Opt-in device storage only** (`localStorage`, never sent to any server): hidden sections, read story IDs, last-visit time, theme. Validated on read. Nothing is sent anywhere.
- **Since your last visit:** compares stories' `updated` times with the stored last-visit time, looking back at most 7 days.
- **Headers:** strict Content-Security-Policy (scripts from self only), no third-party scripts, no analytics.

---

## 14. Backups (PF §12, §13)

### 14.1 Backup implementation map

| PF | Layer | Primary | Backups |
|---|---|---|---|
| §13.2 | Trigger | Cloudflare Worker cron | GitHub schedule +15 min → Watchdog resume |
| §13.2 | Build | Step runs | Checkpoint resume (artifacts) → one retry |
| §13.3 | AI | Primary provider per job | Chain (§6.2) → quality ladder (§5.4) → plain fallback (§8.8) |
| §13.5 | Sources | Many sources per section | Skip unreachable; `sources.json.lkg` |
| §13.6 | Edition | New edition | Previous edition + delayed note (§12) |
| §13.4 | Stores | `data` branch, validate-then-swap | `.lkg` copies → weekly snapshot → rebuild memory from archive |
| §13.6 | Site | Cloudflare Pages | GitHub Pages mirror |

### 14.2 Store recovery
`stores/` has a `recover()` for each store, run automatically at build start:
current invalid → restore `.lkg` → if invalid, restore from the latest snapshot → Story Memory still missing → rebuild from `archive/editions/`.

### 14.3 Checkpoint retention
Artifacts are kept for 1 day. That's enough for any resume within the same edition window.

### 14.4 Weekly snapshot
- `backup.yml` (Sunday 9:45 AM IST): packs the whole `data` branch into a `.tar.gz` and attaches it to a GitHub **Release** tagged `snapshot-<date>`. Keeps the latest 4, deletes older ones.
- After a successful snapshot, it **squashes the `data` branch history** to a single fresh commit, so the repo never grows with old editions.

---

## 15. Security and secrets

| Secret | Stored in | Used by |
|---|---|---|
| `GEMINI_API_KEY` | GitHub Actions secrets | build, steward |
| `GROQ_API_KEY` | GitHub Actions secrets | build, steward |
| `CF_API_TOKEN` (Pages deploy only) | GitHub Actions secrets | publisher |
| `CF_ACCOUNT_ID` | GitHub Actions secrets | publisher, build |
| `CF_AI_TOKEN` (Workers AI only) | GitHub Actions secrets | build |
| `GH_DISPATCH_TOKEN` (fine-grained, Actions: write, this repo only) | Cloudflare Worker secret | trigger Worker |
| GitHub Models | Built-in `GITHUB_TOKEN` with `models: read` | build |

- Secrets are never logged and never reach the site.
- Workflows triggered by pull requests from forks get no secrets.
- All feed and page content is treated as **untrusted input**: HTTPS only, size caps, XML entity declarations rejected, links limited to http(s), all text HTML-escaped when shown.
- Only public news text is sent to AI providers, never reader data.

---

## 16. Build-to-block traceability

Each block's own `.md` (in `docs/blocks/`) will contain its inputs, outputs, rules, prompts (if any), config keys, failure cases and tests:

`scheduler.md · orchestrator.md · ai-layer.md · a1-collector.md · a2-gatekeeper.md · a3-grouper.md · a4-verifier.md · a5-historian.md · a6-editor.md · a7-writer.md · a8-auditor.md · a9-assembler.md · publisher.md · watchdog.md · source-steward.md · stores.md · reader-site.md · backups.md`

---

## 17. One-time setup

1. Create the free accounts (§1.3) and confirm access to the public repo `t-rexbytes/SinceWhen`.
2. Create the `data` branch (empty stores).
3. Add the secrets (§15).
4. **Measure free limits:** for each provider and model, read the current limits from its console or rate-limit headers and fill `providers.yaml`.
5. Run `steward.yml` once in **setup mode** → builds the first registry from `seed_sources.yaml` (PF §14).
6. Deploy the Trigger Worker with its 3 cron strings.
7. Create the Cloudflare Pages project (free `*.pages.dev` subdomain) and enable GitHub Pages (mirror).
8. Do a **manual test build** with a test edition key and check the Run Log, quality level and timings.
9. Run normally for the first week, then tune `budget.yaml` and the build window from real timings.

---

## 18. Known risks

| Risk | Effect | Mitigation |
|---|---|---|
| Free AI limits shrink | Lower quality level more often | Four providers, per-model splitting, Ledger, quality ladder |
| A provider ends its free tier | One chain link lost | Other providers in every chain; config-only change |
| Reddit or GitHub trending block cloud requests | Fewer discovery signals | Discovery only; HN, blogs, arXiv and outlets remain |
| Some outlets block article-text fetching | Fewer facts confirmable from them | Fall back to excerpt; other evidence sources |
| GitHub schedule delays | Backup trigger fires late | Worker is primary; schedule is only the backup |
| Paywalls | Facts not confirmable from those outlets | They still count for found and verified (PF §3.2) |
| Pages deploy failure | Main host stale | Mirror; Watchdog post-release check |
