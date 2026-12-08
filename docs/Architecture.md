# Since When — Architecture

This document describes the code on this branch and the parts that run live. Since When has published since 2026-12-07.

Ground rules:
- **₹0, permanently.** Every service here is used on a free plan that needs no card.
- **Nothing depends on the author's computer or internet.** Everything runs on GitHub and Cloudflare.
- **Rules decide, AI assists.** Free AI capacity is spent only where rules can't do the job.
- **Free-tier limits change.** Provider limits start with the values in `config/providers.yaml`. The Quota Ledger tracks usage and reported headroom in AI previews (§6.4).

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
    WK["Deployed Cloudflare Worker"] -->|dispatch| B["GitHub Actions build"]
    GH["GitHub schedules"] --> B
    GH --> W["Watchdog workflow"]
    GH --> S["Backup workflow"]
    D[("data branch")] --> B
    B -->|main deploy| P["Cloudflare Pages"]
    P -->|deploy succeeds| C["Commit stores"]
    C --> D
    P -->|deploy succeeds| M["GitHub Pages mirror"]
    W -->|check| D
    W -->|check| P
    W -->|check| M
    W -->|repair dispatch| B
    S --> D
    A["Manual AI preview"] --> F["Free AI providers"]
    A --> R["One-day deploy artifact"]
```

### 1.2 Services and free plans

| Service | Used for | Free-plan facts that matter |
|---|---|---|
| **GitHub** (public repo) | Code, workflows, stores, snapshots, mirror site | Actions is free on standard runners in public repos. In public repos, scheduled workflows switch off after 60 days with no activity, so GitHub's own scheduler is only the backup trigger here. |
| **Cloudflare Workers** | Primary trigger | The checked-in Worker uses four cron expressions. The deployed build-only Worker uses the build times in §4. |
| **Cloudflare Pages** | Main site host | Static files only, free subdomain `*.pages.dev` |
| **Google Gemini API** (AI Studio free tier: Flash, two Flash-Lite pools and Gemma) | Extraction and writing: few, large calls | Limited by requests a day. Daily quotas reset at midnight Pacific time (§7.2). Each pool serves one build. |
| **Groq** | Many small calls: second review, new-fact checks, grouping, tie-breaks | Free plan needs no card; going over a limit returns a 429 error, not a charge. Each model (gpt-oss-120b, gpt-oss-20b, a Qwen model) has its own pool, limited by tokens a day. Resets at 00:00 UTC. |
| **Cloudflare Workers AI** | Backup for the small calls | Configured at 10,000 neurons a day. Resets at 00:00 UTC in config. |
| **OpenRouter** (`:free` models only) | Backup writer or reviewer | Configured at 20 requests a minute and 50 a day. The config rejects named models without a `:free` suffix. |

**One account per service.** Free limits are never stretched with extra accounts; that breaks providers' terms.

### 1.3 Accounts needed (all free, no card)
GitHub · Cloudflare · Google AI Studio (Gemini key) · Groq · OpenRouter (free key, no credits)

---

## 2. Repository layout

One public repository: **`github.com/t-rexbytes/SinceWhen`**.

```
SinceWhen/                        (main branch: code)
├── .github/workflows/
│   ├── build.yml                 Edition build                      (PF §5.2, §6)
│   ├── watchdog.yml              Watchdog                        (PF §5.4)
│   ├── backup.yml                Weekly snapshot                 (PF §13.4)
│   └── smoke.yml                 Manual live smoke test (TRD §9.8)
├── worker/trigger/               Cloudflare Worker: cron → dispatch (PF §5.1)
├── pipeline/
│   ├── orchestrator.py           Runs edition steps and budgets  (PF §5.2)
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
│   ├── publisher.py              Stages stores and deploy folder                (PF §5.3)
│   ├── watchdog.py               Health checks                   (PF §5.4)
│   ├── backup.py                 Snapshot and verify the stores
│   ├── restore_snapshot.py       Restore a verified snapshot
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
│   ├── stories.json              Story Memory store
│   └── stories.json.lkg
├── archive/
│   ├── index.json                list of editions + release times
│   └── editions/<edition-key>.json   (7 days)
├── logs/<edition-key>.json       Run Log (7 days)
├── quota/ledger.json             Quota Ledger
└── status.json                   live status, schema also supports delayed
```

**Language:** Python 3.12. **Dependencies (short list):** `httpx` (HTTP), `feedparser` (RSS/Atom), `pydantic` (schemas), `trafilatura` (article text), `rapidfuzz` (fuzzy matching), `sentence-transformers` (local embeddings), `spacy` + `en_core_web_sm` (names, organisations, numbers), `pyyaml`.

---

## 3. Configuration

| File | Holds | Implements |
|---|---|---|
| `schedule.yaml` | Build start, cutoff and release time. The Steward slot has no active timer | PF §2 |
| `sections.yaml` | Section list and order, cap 8 per section, Trending 5, Forming 5, ranking weights, Tech-vs-Industry rule keywords | PF §6.6 |
| `providers.yaml` | Per AI job: ordered provider/model chain; per model: RPM, RPD, TPM, TPD (filled at setup) | §6 |
| `budget.yaml` | Max AI calls and tokens per edition, quality-ladder thresholds | PF §5.2, §7 |
| `seed_sources.yaml` | Starting sources with role, sections, owner, paywall flag | PF §14 |

Everything that might need tuning lives in config, not code.

---

## 4. Scheduler and triggers (PF §2, §5.1, §13.2)

### 4.1 Times

| Event | IST | UTC | Trigger |
|---|---|---|---|
| Build | 6:30, 7:00, 7:30 AM | 01:00, 01:30, 02:00 | Deployed Worker |
| Backup build | 6:17, 6:47, 7:47 AM | 00:47, 01:17, 02:17 | GitHub schedule |
| Release | 8:00 AM | 02:30 | Reader time gate |
| Watchdog | 7:45, 8:15 AM | 02:15, 02:45 | Worker code on this branch, undeployed |
| Backup watchdog check | 8:30 AM | 03:00 | GitHub schedule |
| Snapshot | Sun 9:45 AM | Sun 04:15 | Worker code on this branch, undeployed |
| Backup snapshot timer | Sun 10:15 AM | Sun 04:45 | GitHub schedule |

The staging target is 7:45 AM IST. Sunday uses the same slot and a `weekly` key. An automatic Source Steward run is not built yet.

### 4.2 Trigger Worker

Cloudflare still runs the older Worker. It dispatches only `build.yml` at the three primary build times. On this branch, `worker/trigger/wrangler.jsonc` configures four expressions. The Worker derives the edition key from the scheduled IST date and dispatches to `main`. It retries failures after 2 and 8 seconds. The fine-grained `GH_DISPATCH_TOKEN` is a Worker secret. See TRD §9.7 for the inputs and cron expressions.

### 4.3 Only one build per edition

Build and snapshot workflows share the `data-branch` concurrency group. A real build exits successfully when the archive index lists the requested key and the edition validates. A dry run builds again. GitHub can delay schedules or disable them for inactivity. See RUNBOOK §5.7.

---

## 5. Orchestrator (PF §5.2)

### 5.1 The build workflow

The build job uses an Ubuntu runner with a 60-minute timeout, or 90 minutes for an AI preview. It checks out `main` for code and `data` for stores, installs locked dependencies, restores or downloads the embedding cache, builds the site and runs `python -m pipeline build`.

The build's deploy folder goes to Cloudflare Pages first. For a real run, the store commit and GitHub Pages mirror both depend on that deploy. They can run independently of each other. A plain dry run deploys to the Cloudflare preview branch. An AI preview only produces the one-day artifact. TRD §9.1 lists the inputs, permissions and secret scopes.

### 5.2 Checkpoints

Checkpoints, replay and resume are not built yet. A retry starts a fresh build. Built site files and public edition data can go into the one-day deploy artifact. Keep full source text, prompts and secrets out of artifacts.

### 5.3 Deadline control

The run deadline is the later of the 7:45 AM IST cutoff and start time plus the configured budgets and margin. A late build can stage after release. A step context caps its deadline at the run deadline. A7 stops at its step deadline or five minutes before the run deadline, whichever comes first. Plain text is already prepared.

### 5.4 AI budget and quality ladder
- The budget per edition comes from the Quota Ledger (§6.4): calls and tokens actually left today in each model's pool, within the per-edition caps in `budget.yaml`.
- **Before writing**, the Orchestrator estimates the cost of the planned edition. If it won't fit, it picks the lowest quality-ladder level that does (PF §5.2), and logs the level.
- Ladder levels only cut AI writing and review. **Rule checks always run, and Print or Forming is decided by rules alone, so it is identical with AI on or off.**

---

## 6. AI layer (PF §5.2, §11)

### 6.1 Provider clients

Gemini, Groq, Workers AI and OpenRouter implement `Provider.complete()` (TRD §6.1). The client performs one attempt, handles auth and returns validated output and usage. The router handles retries, pacing, repair and model fallback. The live build does not open provider clients. Only manual AI previews and smoke tests call providers through workflows.

### 6.2 Job → pool chain (implements PF §11)

Few, large calls go to **request-limited** pools (Gemini). Many small calls go to **token-limited** pools (Groq), with Workers AI as backup. The default chains below are in `providers.yaml`; each model is its own pool.

| AI job | Block | Primary | Backups, in order | Why |
|---|---|---|---|---|
| Unsure-item check | A2 | Groq gpt-oss-20b | Groq Qwen → Gemma → Workers AI | Many small yes/no calls |
| Group confirm/split | A3 | Groq gpt-oss-20b | Groq Qwen → Gemma → Workers AI | Short, many |
| Fact extraction | A4 | Gemini 3.1 Flash-Lite | Gemini 3.5 Flash-Lite → Groq gpt-oss-120b → OpenRouter | Few, large, long context; leaves Flash to writing |
| "Real new facts?" | A5 | Groq gpt-oss-120b | Groq Qwen → Gemma → Workers AI | Many small judgements |
| Section tie-break | A6 | Groq gpt-oss-20b | Groq Qwen → Gemma → Workers AI | Tiny |
| Writing | A7 | Gemini 3.8 Flash | Gemini 3.5 Flash-Lite → Gemini 3.1 Flash-Lite → Groq gpt-oss-120b → OpenRouter | Few, large; best free writing quality; the first stories in A7 order use the first available slots |
| Second review | A8 | Groq gpt-oss-120b | Groq Qwen → Gemini 3.1 Flash-Lite → OpenRouter | Many small; **never the company that wrote the story**; Workers AI is not a reviewer (it approved a draft with planted defects) |
| Source judging | Steward | Gemini 3.1 Flash-Lite | Gemini 3.5 Flash-Lite → Gemma 4 31B | Covered by smoke tests. Weekly Steward is not built yet. |

**Writer independence.** The reviewer must come from a different company from the writer: the router skips both the writer's provider and any model made by the writer's maker (for example an OpenAI model hosted by Groq or OpenRouter). Each model's `maker` is set in `providers.yaml`, and config validation checks that every possible writer has an independent reviewer in the chain.

When every pool in a chain is out, the quality ladder steps down (§5.4). Exact models, makers and limits are set in `providers.yaml` at setup (§17).

### 6.3 Output discipline
- Every AI job has a **schema**. Output is parsed and validated; invalid output counts as a failure and moves to the next provider.
- Prompts live in `pipeline/ai/prompts/`, one file per job, versioned with the code.
- Temperature is low for extraction and checking, moderate for writing.
- **Outputs are compact:** short JSON keys, fact IDs instead of repeated text, and never an echo of the input. Compact keys are decoded to the full fields before validation (`PROMPTS.md` §0.4).

### 6.4 Quota Ledger
- `quota/ledger.json` tracks, per model pool: requests, tokens and (Workers AI) neurons used in the current window, the window start, and the last 429 seen.
- Each model's limits can be per minute and per day: requests (`rpm`, `rpd`), tokens (`tpm`, `tpd`) and neurons (`npd`). `limit_kind` says which daily limit runs out first: `requests` pools take few large calls, `tokens` pools take many small ones.
- **Reset windows:** each provider has `resets_at` (a clock time and an IANA zone). Gemini resets at midnight `America/Los_Angeles` after the build. Groq and Workers AI reset at 00:00 UTC (05:30 IST) before the build. OpenRouter is provisionally configured for 00:00 UTC.
- **`edition_share`:** the fraction of a daily pool one edition may use. Config validation caps the share at 0.9 with one build per day and 0.5 if twice-a-day mode returns.
- **Before each call**, the router picks the first model in the chain whose pool has enough remaining quota and edition share. **After each call**, it records usage, preferring the provider's own rate-limit headers.
- **Pacing:** calls are spaced to stay under each model's per-minute limit, which is easy with about 150 calls spread over the build window. OpenRouter's free allowance (about 20 a minute, 50 a day) is small, so it is a backup only.
- The ledger uses configured limits and can further restrict available Groq headroom from response headers.

---

## 7. Getting the most quality from free tiers

### 7.1 Estimated AI use per edition (worst case: 40 printed + 5 Forming)

The defaults in `budget.yaml` are estimates. They include jobs that are available for smoke tests or standalone use. The edition's AI preview calls extraction, writing and second review where eligible. Reporting comes from the Run Log and workflow summary. The active calls and token caps are in TRD §6.8.

### 7.2 Scheduling around quota resets

The configured Gemini reset is midnight Pacific, at 12:30 or 1:30 PM IST. The other providers use 00:00 UTC in config. See the AI layer block for configured model limits.

### 7.3 Free quality that uses no AI quota

The GitHub runner uses local embeddings for A2 copy detection and A3 grouping, and spaCy for A3 entities. The standalone Historian also uses local models. A4 checks article pages for agency copies and falls back to excerpts if a page is unavailable. The number rules compare normalised values at their stated precision and keep currencies and units distinct.

### 7.4 Savings

A8 runs the rules before sending a draft for second review. A7 can remove duplicate context and shorten its input. A4 divides its prompt budget across leading source text. Layout-aware extraction, A4 paragraph ranking and deduplication, unchanged-repeat reuse, review batching and the evaluation harness are not built yet. See TRD §6.7–6.8.

### 7.5 Batching switches (off by default)

The shorter writer context switch affects A7. Review batching, combined new-fact and tie-break batching, and the evaluation harness are not built yet. See TRD §6.8.

### 7.6 What never degrades, whatever the quota
The bar (A4), independence counting, fact labels, the Auditor's rule checks, headline rules, the 7-day rule, the schedule. **Print or Forming is decided by rules alone**, so the bar decisions are identical with AI on or off, with the exact savings, and with any batching switch.

---

## 8. Agent blocks (PF §6)

The Orchestrator passes in-memory results between blocks and records step counts and timings. See TRD §5.2 for the current order.

### 8.1 A1 Collector (PF §6.1)
- **Module:** `a1_collector.py`. **AI:** none.
- **Reads:** `registry/sources.json`.
- **Fetches by source kind:**

| Kind | Method |
|---|---|
| News outlets and official blogs | RSS/Atom via `feedparser` |
| arXiv | Atom API |
| Hacker News | Official HN API (top and Show HN stories) |
| Subreddits | Public subreddit feeds (may be blocked from cloud IPs; discovery only) |
| GitHub trending | Page read (fragile; discovery only) |

- **Window:** since the previous staged build's start minus the 2-hour overlap; at least 24 hours and at most the retention window. Pending evidence rechecks are not built yet.
- **Politeness:** an identifying user agent, per-domain rate limit, HTTPS only, response size cap, timeouts.
- **Output:** `CollectResult` with items and source reports.

### 8.2 A2 Gatekeeper (PF §6.2)
- **Module:** `a2_gatekeeper.py`. **AI job in the build:** not built yet.
- **Rules:** registry membership, duplicate links (normalised URLs), exclusion patterns from `rules/exclusions.py` (`/opinion/`, `/analysis/`, `/sponsored/`, section labels, outlet type).
- **Tags:** owner group and republished-copy flag from `rules/independence.py`; role (discovery/evidence) from the registry.
- **Output:** `GateResult` with unique kept and dropped items, counts and drop reasons.

### 8.3 A3 Grouper (PF §6.3)
- **Module:** `a3_grouper.py`. **AI job in the build:** not built yet.
- **Method:** local embeddings of headline + excerpt and shared entities (spaCy) produce baseline clusters within a time window. Run-wide IDF weights headline overlap for doubtful pairs, and checks on entities, timing and headline claims govern added joins under TRD §7.3. The remaining doubtful links can affect rank and topic caps.
- **Output:** `GroupResult` with candidates and grouping details.

### 8.4 A4 Verifier (PF §6.4)

A4 counts independent places and evidence owners using the rule engine. Print requires at least two independent places and at least one evidence outlet (FR-BAR-01). Downloaded pages can reveal agency credits or copies and lower those counts. Discovery can help a story be found. It cannot verify facts or appear as a published source.

The manual AI preview extracts from remaining Print candidates while the step has time. A4 checks quotes against their named source and assigns Confirmed, Figures differ or Claim using the same evidence rules. Pending Forming rechecks and layout-aware extraction are not built yet. See the A4 block spec and TRD §7.2, §7.6.

### 8.5 A5 Historian (PF §6.5)

The standalone Historian compares candidates with seven days of Story Memory and can report New, Update or Repeat. Its edition build integration and routine memory writes are not built yet. The live build marks each story New.

### 8.6 A6 Editor (PF §6.6)

A6 uses section keywords, outlet categories and source hints. Score inputs include independence, places, recency, confirmed facts, update importance, doubtful-group coverage and the soft-news penalty. The build ranks before preparing plain text, then lays out writable Print stories and accepts writable Forming cards. The caps are five Trending, eight in each section and five Forming. Trending is removed from sections. A6 does not fill empty space with other material. An AI section tie-break in the build is not built yet.

### 8.7 A7 Writer (PF §6.7)

A7 drafts from labelled facts and eligible evidence in manual AI previews. The owner must approve a sample before AI text can go live. It visits Trending, sections by rank, then Forming. The chosen level controls full briefs, short briefs and cards. Each draft records its writer provider, model slot and maker for A8. A candidate must already have a plain slot to reach A7.

### 8.8 A8 Auditor (PF §6.8)

The live build uses A8's plain writer. It requires a passing evidence headline and at least one evidence link. A story can have zero to three bullets. Headline figures need confirmation under TRD §7.8.

In AI previews, A8 rechecks facts and draft text before requesting independent review. A failed draft may be rewritten once. When review is skipped or unavailable, the rules and verbatim check still apply. The build uses its prepared plain copy where a draft is not approved. See TRD §7.8–7.9 and the A8 block spec.

### 8.9 A9 Assembler (PF §6.9)

A9 applies the selected layout to the final stories and validates the edition schema, caps, file size and evidence references. Sunday uses the `weekly` key and the same layout. The week recap is not built yet.

---

## 9. Source Steward (PF §7, §13.5)

The setup command finds and tests feeds from `config/seed_sources.yaml`. It preserves configured owner groups and checks that each section has working evidence from at least three groups. It rejects a replacement if the working evidence count shrinks by more than 20%. The edition build can call setup for a missing or stale registry or a missing enabled seed ID. Weekly source maintenance, automated candidate vetting and `steward.yml` are not built yet.

---

## 10. Stores and data contracts (PF §3, §4)

### 10.1 Where stores live
All stores are JSON files on the **`data` branch** (layout in §2). The snapshot workflow (§14.4) can trim history after verification. A successful run has yet to be observed.

### 10.2 Data contracts (schemas in `pipeline/schemas/`)
A summary for orientation. The exact fields, types and rules are in TRD §4, which wins if this list ever differs.

**Source** (Source Registry `registry/sources.json` = `{schema_version, sources[]}`)
`id, name, homepage, feed_url, kind (rss|api|page), role (discovery|evidence), category, sections[], owner_group, tier (1|2, null for discovery), paywalled, language (en), reason_accepted, added_at, health {last_ok, fail_streak, items_7d, corroboration_rate}`

**Item** (A1–A4)
`id, source_id, role, url, headline, excerpt, published_at, owner_group, republished_of, kept, drop_reason, section_hints[], labels[]`

**Story** (A4–A8, editions; Story Memory keeps every field except `brief`)
`id, section, status (new|update), important, first_seen, updated, item_ids[], independent_count, places_found, verified, bar (print|forming), facts[] {id, text, entities[], value, unit, label (confirmed|figures_differ|claim), claimed_by, values[] {value, unit, source_item_id}, source_item_ids[]}, timeline[] {at, text}, headline, bullets[], brief {what, why, numbers[], confirmed[], claimed[]} or null, sources[] {outlet, url, title, published_at, why, item_id}, written_by (ai|plain), ai_provider, rank_score, previous_edition`

**Edition**
`schema_version, key, kind (daily|weekly), date, release_at (ISO, IST), built_at, quality_level, trending[], sections {world, tools_agents, research, tech, industry_policy: [story]}, forming[], week[] (optional, weekly only), sections_unreachable[], stats {items_collected, items_kept, stories_found, printed, forming, sources_ok, sources_unreachable, ai_calls, ai_tokens}`

**Archive index**
`editions[] {key, kind, release_at, path, printed}`, newest first, 7 days only (exact shape: TRD §4.7).

### 10.3 Starting registry
`config/seed_sources.yaml` holds the PF §14 list. The Steward's first run (§9) turns it into `registry/sources.json`.

### 10.4 Writes and the 7-day rule

Store writes validate before replacing current files and keep valid prior versions as `.lkg`. A staged edition saves its archive, index, status and Run Log. Edition files, logs and memory records with retention are pruned at seven days. The workflow commits changed stores after the real Cloudflare deploy. Building withheld snapshots, saving pending Forming evidence and populating Story Memory in the edition build are not built yet.

---

## 11. Publisher (PF §5.3, §13.6)

### 11.1 Deploy

After A9, Python writes the edition, index and live status. It combines the built site with `data/index.json`, `data/status.json` and indexed editions. GitHub Actions deploys that folder to Cloudflare Pages and, for real builds, mirrors it to GitHub Pages after a successful main deploy. See the Publisher block for dry runs and redeploy.

### 11.2 Exact release: time gating

The site reads `data/index.json` and selects the latest edition at or past its release time. It estimates server time from a HEAD request's `Date` header and falls back to the device clock if needed. A known future release schedules a refresh. When the loaded index has no future release, the page has no release timer. A late deployment can become visible on a fresh load after 8:00 AM IST. Staged edition files are fetchable by URL before release.

---

## 12. Watchdog (PF §5.4, §13.2, §13.6)

The Watchdog checks the edition on `data` and both hosts. It validates the edition and compares the served file hashes with the staged file. Before release, it waits for queued or running builds. If idle, it requests a build for an invalid or missing staged copy or a redeploy for missing or different host copies. It can dispatch one of each per edition. An unhealthy check in post-release mode fails and GitHub can email subscribers.

The GitHub schedule runs in post-release mode at 8:30 AM IST. The 7:45 and 8:15 AM IST Worker triggers are on this branch but undeployed. Automatic delayed status publication is not built yet.

---

## 13. Reader site (PF §10)

Vite builds the TypeScript reader into static files. Data comes from relative URLs under `data/`. The reader can render a delay supplied in `status.json`. The Watchdog does not publish it.

Readers can opt in to local settings for hidden sections and theme. The site does not send those preferences to a server. Installability, offline reading, read marking, last-visit features and the weekly recap UI are not built yet. See TRD §11 for routes, headers and limits.

---

## 14. Backups (PF §12, §13)

### 14.1 Backup implementation map

| Layer | Primary | Backup |
|---|---|---|
| Trigger | Deployed Worker | GitHub build schedule and Watchdog workflow |
| Build | Fresh run | Later run starts again. Checkpoint resume is not built yet. |
| AI preview | Configured chain | Later model slots, quality ladder and plain fallback |
| Sources | Seed registry and feeds | Skip unreachable sources. Keep the prior valid registry if setup is rejected. |
| Edition | New edition | Previous paper stays visible if no new one is staged and deployed. |
| Stores | Validate then swap | `.lkg` and manual snapshot restore |
| Site | Cloudflare Pages | GitHub Pages mirror |

### 14.2 Store recovery

Normal store reads can load `.lkg`. The build supplies no snapshot or memory rebuild callback. Manual snapshot restore is in RUNBOOK §5.6.

### 14.3 Checkpoint retention

Checkpoint artifacts are not built yet. Build deploy artifacts are kept for one day.

### 14.4 Weekly snapshot

The GitHub backup schedule is Sunday at 10:15 AM IST. The branch's undeployed Worker adds a 9:45 AM trigger. A real run archives the full `data` tree and verifies it from the release asset. It keeps four snapshots and replaces `data` history with a parentless commit of the same tree if the branch still points to the saved commit. A successful backup run has yet to be observed.

---

## 15. Security and secrets

| Secret | Stored in | Used by |
|---|---|---|
| `GEMINI_API_KEY` | `production` environment secrets | manual AI build and smoke |
| `GROQ_API_KEY` | `production` environment secrets | manual AI build and smoke |
| `OPENROUTER_API_KEY` (free models only) | `production` environment secrets | manual AI build and smoke |
| `CF_API_TOKEN` (Pages deploy only) | `production` environment secrets | publisher |
| `CF_ACCOUNT_ID` | `production` environment secrets | deploy, manual AI build and smoke |
| `CF_AI_TOKEN` (Workers AI only) | `production` environment secrets | manual AI build and smoke |
| `GH_DISPATCH_TOKEN` (fine-grained, Actions: write, this repo only) | Cloudflare Worker secret | trigger Worker |
| `GITHUB_TOKEN` | Supplied by GitHub for each run, least-privilege `permissions:` | workflows |

- The `production` environment allows only `main` to use its secrets (TRD §9.1).
- Secrets are never logged and never reach the site.
- `main` is protected by a ruleset: pull requests only, with `ci` and `secret-scan` required and the branch up to date. `secret-scan.yml` runs gitleaks (pinned, checksum-verified) over the history plus `.github/scripts/check_workflows.py` (TRD §9.5).
- Workflows triggered by pull requests from forks get no secrets. The build workflow never runs on pull requests.
- Workflow artifacts are downloadable by any signed-in GitHub user, so they hold no secrets, prompts or full article text (§5.2).
- All feed and page content is treated as **untrusted input**: HTTPS only, size caps, XML entity declarations rejected, links limited to http(s), all text HTML-escaped when shown.
- Only public news text is sent to AI providers, never reader data.

---

## 16. Build-to-block traceability

Each block's own `.md` (in `docs/blocks/`) lists its inputs, outputs, rules, prompts (if any), config keys, failure cases and tests:

`scheduler.md · orchestrator.md · ai-layer.md · a1-collector.md · a2-gatekeeper.md · a3-grouper.md · a4-verifier.md · a5-historian.md · a6-editor.md · a7-writer.md · a8-auditor.md · a9-assembler.md · publisher.md · watchdog.md · source-steward.md · stores.md · reader-site.md · backups.md`

---

## 17. One-time setup

Setup uses the free accounts in §1.3, a `data` branch, the production environment, both Pages hosts and the trigger Worker. Provider configuration and smoke tests are in RUNBOOK §3 and §6.5. Prepare the registry with the setup CLI in §9 or let the build initialise it.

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
| Pages deploy failure | Main host stale | Previous deployment stays available. The Watchdog can request repair. |
