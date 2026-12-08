# Since When — Task Backlog (V1)

The V1 task list. For backlog work, take **the first unfinished task whose dependencies are done** ([AGENTS.md](../AGENTS.md#1-before-every-task)).

- **ID:** `T-M<milestone>-<nn>`
- **Block:** the spec to open in `blocks/`
- **Reqs:** the `PRD.md` requirements the task must satisfy
- **Done when:** the check that closes the task (plus the general definition of done, `AGENTS.md` §6)
- **[Owner]** marks tasks for the owner, including accounts, secrets and approvals.

## Status on 2026-12-08

The paper has been live since 2026-12-07. The V1 launch gates are still open. Status here is based on the code through `e2d267f` and the recorded live runs. See [HANDOVER.md](HANDOVER.md) for branch status.

| Open task | What exists and what is missing |
|---|---|
| T-M1-14a | Live previews report published counts per section and a single Forming total. A report with both counts per section and a list of persistently thin sections is unverified. |
| T-M1-18 | Builds run in order with deadlines. Checkpoints, resume and saving a withheld Run Log after failure are not built yet. |
| T-M1-20 | Manual plain previews work. The workflow uses `--no-ai` when `ai` is off. A persistent test store is not built yet. |
| T-M1-21 | The offline build test covers staging and several rules. It does not assert every FR-BAR and FR-CNT rule. |
| T-M2-06, T-M2-08 | Prompt and output plumbing exists. Live A2 and A3 AI decisions and the A6 AI tiebreak are not built yet. |
| T-M2-12 | A live AI preview ran. The owner approval check remains open. |
| T-M2-15 | The writer deduplicates its input paragraphs. The A4 and A6 savings and their equivalence checks are not built yet. |
| T-M2-16 | The standalone Historian can skip `new_facts` when facts match. Skipping A4 extraction using stored article hashes is not built yet. |
| T-M2-17, T-M2-18 | Rule-first review and compact outputs are built. The evaluation harness and its required quality confirmation are not built yet. The acceptance check for T-M2-17 refers to T-M2-18, which lists T-M2-17 as a dependency. |
| T-M2-19 | The shorter writer context switch exists. The full set of savings and its evaluation are not built yet. |
| T-M2-20 | The manual smoke workflow covers providers, chains and collection. The later stages are not built yet in that workflow. |
| T-M3-10 | Headers, CSP and browser accessibility checks are present. The Settings keyboard focus regression is fixed in `42cdbf8`. CI performance gates are not built yet. |
| T-M3-11 | The build deploys both hosts. A separate `site.yml` is not built yet. The two-host withheld-edition check is unverified. |
| T-M3-12 | The masthead can label Sunday as weekly. The full Sunday layout is not built yet. |
| T-M4-01 to T-M4-03 | Store and Historian code exist. Standalone fixtures cover three editions and re-emergence after seven days. The build integration is not built yet on this branch. |
| T-M4-04 | Story pages can render update timelines. Read marking and “Since your last visit” are not built yet. |
| T-M4-06 | Staged editions are archived. The week view and archiving withheld days are not built yet. |
| T-M5-02 | GitHub backup timers, the already-staged exit and workflow concurrency are built. The combined-trigger and backup-only checks are unverified. |
| T-M5-03 | The watchdog checks before and after release and requests a fresh build or a redeploy. The automatic delayed notice and checkpoint resume are not built yet. |
| T-M5-04 | The Steward checks the registry in setup mode. Weekly mode is not built yet. |
| T-M5-06 | Store recovery can accept a rebuild function. The archive rebuild is not built yet on this branch. |
| T-M5-07, T-M5-08 | Individual failure and security checks exist. The full failure suite and security sign-off are open. |
| T-M6-01 | Scheduled editions have started. Seven-day burn-in and Gate 5 are unverified. |

Offline installation (T-M3-09), pending Forming evidence carry-over (T-M4-05) and a second daily build (T-M5-09) are not built yet.

The merged T-M5-05 test creates and restores a snapshot in a disposable Git repository. It checks that the restored tree matches the original and that only four snapshots remain.

Mark a task done when its acceptance checks pass. Change `[ ]` to `[x]` and add the commit reference. Tasks marked `(deferred after launch)` stay in the backlog.

---

## M0 — Setup

Exit check: CI passes on the skeleton; the `data` branch exists; secrets are set (PRD §4).

| | ID | Task | Block | Depends | Reqs | Done when |
|---|---|---|---|---|---|---|
| [x] `owner` | T-M0-01 | **[Owner]** Create free accounts: Cloudflare, Google AI Studio, Groq, OpenRouter (free models only, no credits); confirm admin access to `t-rexbytes/SinceWhen` | — | — | NFR-03 | Accounts exist, no card on any |
| [x] `1d7568b` | T-M0-02 | Repository skeleton per AR §2 and TRD §2: folders, `pyproject.toml`, `uv` lock, `site/` Vite + TS project, `worker/trigger/`, `.env.example`, `LICENSE` (MIT), `AGENTS.md` at root | — | — | FR-LEG-05 | Tree matches TRD §2; `uv sync` and `npm ci` succeed |
| [x] `cd4fc96` | T-M0-03 | Tooling: ruff, mypy strict, pytest + coverage, ESLint, Prettier, Stylelint with banned-style rules (TRD §11.5), Vitest, Playwright | — | T-M0-02 | FR-SITE-07 | All tools run locally on the skeleton |
| [x] `08a83bc` | T-M0-04 | `ci.yml` (TRD §9.5) with coverage gates | — | T-M0-03 | NFR-10 | CI green on push |
| [x] `56dd7cd` | T-M0-05 | Config files with schemas and validation (TRD §8); `seed_sources.yaml` from `SOURCES.md` | — | T-M0-02 | NFR-09 | Invalid config fails with a clear message (test) |
| [x] `8a7338b` | T-M0-06 | Create the `data` branch with empty, valid stores (TRD §4.7) | stores | T-M0-02 | — | Every store file validates |
| [x] `owner` | T-M0-07 | **[Owner]** Create the `production` environment (only `main` may use it) and add the secrets to it (TRD §14, §9.1; includes `OPENROUTER_API_KEY`); create Cloudflare Pages project; enable GitHub Pages (Actions source); check subdomain (OPEN-02) | — | T-M0-01 | SEC-01..03 | `RUNBOOK.md` §2 checklist complete |
| [x] `owner` | T-M0-08 | **[Owner]** Measure free limits per provider and per model pool (rpm, rpd, tpm, tpd, neurons/day, `limit_kind`, `resets_at`, `maker`; OpenRouter `:free` models only) and fill `providers.yaml` (`RUNBOOK.md` §3) | ai-layer | T-M0-07 | FR-AI-06 | `providers.yaml` validates with real numbers (limits measured by the owner 2026-12-05; capacity check in `tests/test_capacity.py`) |

## M1 — Pipeline without AI

Exit check: a dry-run edition built from live sources passes schema validation, and every printed story meets the bar (PRD §4).

| | ID | Task | Block | Depends | Reqs | Done when |
|---|---|---|---|---|---|---|
| [x] `8eb3ad1` | T-M1-01 | Schemas (TRD §4) as Pydantic models + matching TS types | stores | T-M0-05 | — | Round-trip tests for every model |
| [x] `d854215` | T-M1-02 | `clock.py`, `context.py`, logging, error types (TRD §3) | orchestrator | T-M1-01 | — | Unit tests; frozen-clock test |
| [x] `71c26a9` | T-M1-03 | Store access layer: validate-then-swap, `.lkg`, retention, recovery (TRD §10) | stores | T-M1-01 | FR-BAK-01, FR-BAK-04, FR-CON-04 | Corrupt-write and recovery tests pass |
| [x] `20eb2e7` | T-M1-04 | Fetch layer: safe HTTP, robots.txt, defusedxml, URL normalisation (TRD §12) | a1-collector | T-M1-02 | FR-LEG-06, SEC-08 | Tests with hostile fixtures (DTD, oversize, http redirect) |
| [x] `64a011d` | T-M1-05 | `record` CLI + first fixture set (feeds, articles) from the seed sources | a1-collector | T-M1-04 | NFR-10 | Fixtures committed; no secrets inside |
| [x] `172dffc` | T-M1-06 | **Steward setup mode**: build the first registry from `seed_sources.yaml`, discover and test feeds | source-steward | T-M1-04, T-M0-06 | FR-STW-01, FR-SRC-01/03/06 | Registry validates; each section has evidence sources |
| [x] `d061dca` | T-M1-07 | A1 Collector | a1-collector | T-M1-06 | FR-SRC-02 | Agent tests on fixtures |
| [x] `053530a` | T-M1-08 | Rules: exclusions, independence (TRD §7.1–7.2) | a2-gatekeeper | T-M1-01 | FR-SRC-04/05 | ≥ 95% coverage; every exclusion fixture dropped |
| [x] `7e04ca5` | T-M1-09 | A2 Gatekeeper (rules only; AI job stubbed to "keep") | a2-gatekeeper | T-M1-07, T-M1-08 | FR-SRC-04/05 | Agent tests |
| [x] `5229bbd` | T-M1-10 | Local models: embeddings + NER, with caching (TRD §1.1) | a3-grouper | T-M1-02 | — | Deterministic outputs on fixtures |
| [x] `d915707` | T-M1-11 | Rules: grouping, entities, numbers (TRD §7.3–7.5) incl. property tests | a3-grouper, a4-verifier | T-M1-10 | FR-CNT-09 | ≥ 95% coverage; hypothesis tests pass |
| [x] `676102a` | T-M1-12 | A3 Grouper (rules only; uncertain band → separate stories) | a3-grouper | T-M1-11 | FR-CNT-09 | Duplicate-event fixtures → one story |
| [x] `98f81cf` | T-M1-13 | Rules: facts and labels (TRD §7.6) | a4-verifier | T-M1-11 | FR-BAR-04/05/06 | Every bar fixture labelled correctly |
| [x] `6ef996e` | T-M1-14 | A4 Verifier: the bar + article text + rule-based fact matching (AI extraction stubbed) | a4-verifier | T-M1-12, T-M1-13 | FR-BAR-01/02/03/07, FR-SRC-09 | All FR-BAR fixtures route correctly with AI off |
| [ ] | T-M1-14a | Dry run against live sources: per section, how many stories pass the bar (Print) versus stay Forming, to check early that every edition will be full enough | a4-verifier | T-M1-14 | FR-BAR-01/02/03, FR-SEC-01 | A report per section of Print and Forming counts from a live dry run; sections that stay thin are listed |
| [x] `51187de` | T-M1-15 | Rules: scoring; A6 Editor (sections, Trending, caps, no padding) | a6-editor | T-M1-14 | FR-SEC-01..05 | Layout tests incl. "no story twice" |
| [x] `c820895` | T-M1-16 | Plain fallback writer: headline + bullets from evidence text; headline + text-limit rules (TRD §7.8–7.9) | a8-auditor | T-M1-15 | FR-CNT-01/02/03/04 | Every fallback headline passes all 7 checks |
| [x] `da315eb` | T-M1-17 | A9 Assembler + edition validation | a9-assembler | T-M1-16, T-M1-23 | FR-SEC-01/02, FR-PUB-05 | Fixture edition validates |
| [ ] | T-M1-18 | Orchestrator: step order, checkpoints (small state, hashes and excerpts only; article text re-fetched on resume, TRD §9.1), resume, deadlines (TRD §5, §3) | orchestrator | T-M1-17 | FR-PUB-03 | Kill-and-resume test passes; a failure after A1 commits stores and the withheld Run Log and publishes nothing |
| [x] `075722b` | T-M1-19 | Publisher: archive, index, `release_at`, deploy to a **test** location (dry run) | publisher | T-M1-18 | FR-PUB-01 | Dry-run deploy works |
| [ ] | T-M1-20 | `build.yml` (manual dispatch only for now): `environment: production`, inputs passed through `env:` and regex-validated, `contents: write` only where needed and listed in `ALLOWED_WRITE` (TRD §9.1); a `no_ai` input (regex-validated, through `env:`) and a separate persistent test-store branch or path | scheduler | T-M1-19 | — | A manual run builds a dry-run edition from live sources |
| [ ] | T-M1-21 | Pipeline test: full offline build from fixtures, asserting every FR-BAR and FR-CNT rule | orchestrator | T-M1-20 | NFR-10 | Test passes in CI |
| [x] `fa5ca24` | T-M1-22 | Steward: 429 retry once politely (honouring `Retry-After`); a discovered feed on a different registrable domain from the homepage goes to review, not auto-accept. (`feed_hint`, RDF feeds and `enabled: false` seeds are already done: `config/seed_sources.yaml`, `parse_feed`) | source-steward | T-M1-06 | FR-STW-01, FR-SRC-06 | Fixture tests: 429 then 200 is read after one wait; 429 twice fails the source; a cross-domain feed is held for review |
| [x] `694e8ff` | T-M1-23 | Schedule config and edition keys: one build at 6:30 AM, staged by 7:45 AM, released at 8:00 AM IST; daily or Sunday weekly; A1's previous-edition lookup finds the latest staged Run Log of any kind | scheduler | T-M1-02 | FR-SCH-01/02/04, FR-WK-01 | Config and key fixtures cover the IST day boundary and Sunday; Monday after Sunday's weekly keeps the 2-hour overlap; schema, types and fixtures agree |

## M2 — AI writing

Exit check: full edition with AI text; zero unsupported names/numbers; provider failover proven (PRD §4).

The AI foundation (T-M2-01 onward, `pipeline/ai/` only, tested with `FakeProvider`) may start while M1 is still open: it touches no M1 files. The owner approved this on 2026-12-05. Tasks that change agents still wait for their M1 dependencies.

| | ID | Task | Block | Depends | Reqs | Done when |
|---|---|---|---|---|---|---|
| [x] `0978184` | T-M2-01 | Provider interface + Gemini, Groq and Workers AI clients + `FakeProvider` (TRD §6.1, §15.4); OpenRouter is T-M2-14 | ai-layer | T-M1-02 | FR-AI-01 | Fake 429/5xx/invalid-JSON tests |
| [x] `d5eefc1` | T-M2-02 | Prompt loader + output validation + repair attempt (TRD §6.2–6.3) | ai-layer | T-M2-01 | — | Tests with invalid outputs |
| [x] `bbf0f77` | T-M2-03 | Router with chains, pacing, writer-independence by provider and maker (TRD §6.4) | ai-layer | T-M2-02 | FR-AI-01/02 | Disable-each-primary tests |
| [x] `da7b1e3` | T-M2-04 | Quota Ledger + store (TRD §6.5), on the current ledger schema (TRD §4.7; the schema change is T-M2-13's) | ai-layer | T-M2-03 | FR-AI-06 | Reset-time tests (incl. Pacific midnight) |
| [x] `4855ffb` | T-M2-05 | Prompts for all 8 jobs from `PROMPTS.md`, with compact wire outputs and their decoders (`PROMPTS.md` §0.4) | ai-layer | T-M2-02 | FR-CNT-02/07, SEC-09 | Prompt files load; fixture responses validate |
| [ ] | T-M2-06 | A2 `gate_unsure`, A3 `group_confirm` AI jobs (deferred after launch) | a2-gatekeeper, a3-grouper | T-M2-05 | — | Agent tests with FakeProvider |
| [x] `7c92d55` | T-M2-07 | A4 `extract_facts` + match-back to text | a4-verifier | T-M2-05 | FR-BAR-07 | Hallucinated-fact fixture discarded |
| [ ] | T-M2-08 | A6 `section_tiebreak` | a6-editor | T-M2-05 | FR-SEC-05 | Tests |
| [x] `7f0b47f` | T-M2-09 | A7 Writer | a7-writer | T-M2-07 | FR-CNT-01..05/07/08 | Drafts validate on fixtures |
| [x] `7106743` | T-M2-10 | A8 Auditor: rule checks + AI review + rewrite + fallback + drop | a8-auditor | T-M2-09 | FR-CNT-02/06, FR-BAR-06 | 0 unsupported names/numbers on fixture editions |
| [x] `76911a6` | T-M2-11 | Quality ladder selection (TRD §6.6) | orchestrator | T-M2-10 | FR-AI-03/04, FR-BAR-08 | Each level reached in tests; bar decisions identical |
| [ ] | T-M2-12 | Live dry-run edition with real providers; review output with the owner | orchestrator | T-M2-11, T-M0-08, T-M2-13, T-M2-14, T-M2-15, T-M2-17, T-M2-21 | — | **[Owner]** approves a sample edition |
| [x] `da7b1e3` | T-M2-13 | Job-to-pool router and quota ledger: each model is its own pool; `limit_kind`; `resets_at` (time + IANA zone: Gemini midnight Pacific, Groq and Workers AI 00:00 UTC); `edition_share` per edition; neurons/day; writer independence by provider and maker; **the one owner of the ledger store schema change** (`npd`, `resets_at`, per-edition usage; version bump, `pipeline/schemas/stores.py`, `tests/test_schemas.py`, types, fixtures; they keep `reset_tz` until then) (TRD §6.4–6.5, §4.7) | ai-layer | T-M2-04 | FR-AI-01/02/03/06 | Tests: exhausted pool falls down the chain; shared UTC pool capped at `edition_share`; Pacific and UTC resets incl. DST; maker exclusion |
| [x] `3256958` | T-M2-14 | OpenRouter provider client: OpenAI-compatible, free models only (config rejects ids without `:free`, already tested), about 20 RPM and 50/day pacing (TRD §6.1) | ai-layer | T-M2-01 | FR-AI-01, FR-AI-06, NFR-03 | Fake 429/5xx tests; a non-`:free` model never reaches the client |
| [ ] | T-M2-15 | Savings in A4 and A6: paragraph dedupe with provenance and match-back to every source (evaluated, `paragraph_dedupe.enabled`, default on); select-then-enrich (exact) with score bounds for Print and Forming, `max_facts_per_story` truncation, stored facts counted for updates, and bounds across every candidate section for unresolved ties (TRD §6.7 items 3, 5) | a4-verifier, a6-editor | T-M2-07, T-M1-15 | FR-BAR-01..08 | Layout identical with the savings on and off on every fixture; select-then-enrich output identical; Forming outside the top 5 never extracted; dedupe text quality confirmed by T-M2-18 |
| [ ] | T-M2-16 | Exact savings in A4 and A5 (deferred after launch): skip unchanged repeats (source set and article-text hashes; adds the hash to Story Memory with schema, types, fixtures) and skip `new_facts` when every candidate fact matches a stored fact (TRD §6.7 items 1, 2) | a4-verifier, a5-historian | T-M2-15, T-M4-02 | FR-CON-01..03 | 3-edition sequence gives the same result with no AI call for unchanged and fully matched stories (not needed for the M2 exit check) |
| [ ] | T-M2-17 | Savings in A8 and prompts: rule checks before `review_story` (evaluated: a failing draft goes straight to rewrite with no review call, without reviewer notes); compact outputs and IDs for every job (exact) (TRD §6.7 items 4, 6) | a8-auditor, ai-layer | T-M2-10 | FR-CNT-06, FR-AI-02 | FakeProvider records no review call for a rule-failing draft; compact responses decode to the same output; text quality of rule-first review confirmed by T-M2-18 |
| [ ] | T-M2-18 | Eval harness: about 30 fixed fixture stories, `FakeProvider` with recorded responses; metrics: Auditor pass rate, zero unsupported names or numbers, reviewer approval rate, headline checks (TRD §6.8) | ai-layer | T-M2-10, T-M2-15, T-M2-17 | FR-CNT-02/06 | Harness runs offline in CI and reports the baseline and validates `paragraph_dedupe` and rules-before-review (switch dedupe off if it scores below baseline) |
| [ ] | T-M2-19 | Optional savings switches, default off (deferred after launch): `near_duplicate_paragraphs`, batched `review_story` (3–4 drafts per call, reviewer company differs from every writer), batched `section_tiebreak` and leftover `new_facts`, shorter writer context (TRD §6.8); each is turned on only when the eval harness scores it at or above the baseline | a8-auditor, a7-writer, a5-historian, a6-editor | T-M2-18 | FR-AI-03, FR-BAR-08 | Each switch tested on and off; bar decisions identical; caps 90 calls / 250k tokens apply only with all three batching switches on |
| [ ] | T-M2-20 | Live smoke test, staged: (1) providers, fallback chains and live A1–A3; (2) live edition without AI; (3) live AI edition; (4) every backup path. Manual workflow, `production` secrets, outputs as 1-day Actions artifacts only (never committed) | ai-layer, orchestrator | T-M2-03 | FR-AI-01/02, FR-SCH-03, FR-BAK-01..04, FR-PUB-04 | Each stage green live; tester report reviewed |
| [x] `da7b1e3` | T-M2-21 | Validate `edition_share` against the scheduled build count and update the capacity test | ai-layer | T-M1-23, T-M2-13 | FR-SCH-01, FR-AI-06 | One build allows up to 0.9; a future two-build config allows up to 0.5. Full load fits at 0.9 and Sunday's remaining pools cover the Steward |

## M3 — Reader site

Exit check: every Theme.md layout in both themes; accessibility checks pass; budgets met (PRD §4).

| | ID | Task | Block | Depends | Reqs | Done when |
|---|---|---|---|---|---|---|
| [x] `37065e7` | T-M3-01 | Fonts subset + self-hosted; tokens.css; base styles (TH §2–5) | reader-site | T-M0-03 | FR-SITE-04/07 | Stylelint passes; fonts ≤ 200 KB |
| [x] `486f76f` | T-M3-02 | Router, data loading, server-time gating, relative paths (TRD §11.1–11.3) | reader-site | T-M3-01 | FR-SCH-01, FR-PUB-01 | Vitest gating tests; sub-path e2e test |
| [x] `ad74fd6` | T-M3-03 | Masthead, nav (sticky), footer | reader-site | T-M3-02 | FR-SITE-02, FR-PUB-05 | Layout tests at 375/768/1280 |
| [x] `ad74fd6` | T-M3-04 | Story card + Trending + sections (full-row lead, two columns) + Forming | reader-site | T-M3-03 | FR-SITE-02/03, FR-SEC-04/06 | Layout tests both themes |
| [x] `0f40d82` | T-M3-05 | Story page incl. numbers table, timeline, sources, disclosure, Copy link | reader-site | T-M3-04 | FR-SITE-03/08, FR-CNT-08 | Layout + interaction tests |
| [x] `74e6c51` | T-M3-06 | Past editions, About, Legal pages with `CONTENT.md` text | reader-site | T-M3-03 | FR-SITE-01/05, FR-LEG-01..03 | Content matches `CONTENT.md` |
| [x] `5120243` | T-M3-07 | Theme switch, no-flash script, settings sheet, storage consent line | reader-site | T-M3-03 | FR-SITE-04, FR-PREF-01/02/03 | Interaction tests |
| [x] `74e6c51` | T-M3-08 | States: loading, delayed, empty, not found, error (TH §11) | reader-site | T-M3-04 | FR-PUB-02 | One test per state |
| [ ] | T-M3-09 | Service worker + manifest (installable, offline) (deferred after launch) | reader-site | T-M3-08 | FR-SITE-06 | Offline e2e test |
| [ ] | T-M3-10 | `_headers`, CSP meta, accessibility + performance gates in CI | reader-site | T-M3-08 | NFR-04/05/06, SEC-07 | axe: 0 violations; budgets met |
| [ ] | T-M3-11 | Publisher deploys to Cloudflare Pages + GitHub Pages; `site.yml` | publisher | T-M3-10, T-M0-07 | FR-PUB-04 | Both hosts serve the fixture edition; a withheld edition's URL returns 404 on both hosts |
| [ ] | T-M3-12 | Weekly paper layout and masthead | reader-site | T-M3-05, T-M4-06 | FR-WK-01..04 | Sunday renders Today, The week with timelines, then Still forming with unconfirmed labels |

## M4 — Continuity

Exit check: an important story with new facts appears as an Update with its timeline across 3 test editions (PRD §4).

| | ID | Task | Block | Depends | Reqs | Done when |
|---|---|---|---|---|---|---|
| [ ] | T-M4-01 | Story Memory read/write; `important` flag | stores | T-M1-19 | FR-CON-01, FR-WK-05 | Memory saved on a build with AI off and when publication is withheld |
| [ ] | T-M4-02 | A5 Historian: matching, importance, `new_facts` job, timelines | a5-historian | T-M4-01, T-M2-05 | FR-CON-01/02/03 | 3-edition sequence test |
| [ ] | T-M4-03 | Re-emergence after 7 days → New | a5-historian | T-M4-02 | FR-CON-04 | Test |
| [ ] | T-M4-04 | Site: Update label, timeline, read marking, "since your last visit" | reader-site | T-M4-02, T-M3-07 | FR-PREF-04 | Interaction tests |
| [ ] | T-M4-05 | Bounded pending Forming evidence store and A4 re-check with A5 matching (bar-critical) | a4-verifier | T-M1-14, T-M4-01, T-M4-02 | FR-CON-05, FR-WK-05, FR-BAR-01..08 | Carry-over fixtures include day-3 first print, registry changes, same-owner and wire copies, a copy whose origin cannot be resolved (never counts), match-back, size limits and expiry |
| [ ] | T-M4-06 | A9 week-view assembly from editions and daily archive persistence, including withheld days | a9-assembler | T-M1-17, T-M1-19, T-M4-05 | FR-WK-01..05 | Latest approved versions and timelines, no duplicate stories or unconfirmed stories in Today or The week, zero AI calls for The week, a Monday story that never updates appears on Sunday with a one-entry timeline, and withheld data saved without deployment |

## M5 — Resilience

Exit check: every backup path in PF §13 exercised by a test or forced-failure run (PRD §4).

| | ID | Task | Block | Depends | Reqs | Done when |
|---|---|---|---|---|---|---|
| [x] `1f0a565` | T-M5-01 | Trigger Worker with 3 crons for the daily schedule; deploy | scheduler | T-M3-11, T-M1-23 | FR-SCH-01/02/05 | Worker tests; a real dispatch observed |
| [ ] | T-M5-02 | Backup schedules in workflows + "already staged" exit + concurrency | scheduler | T-M5-01 | FR-SCH-03 | Both-triggers-fire test → one build |
| [ ] | T-M5-03 | Watchdog: checks, resume dispatch, delayed status, post-release check | watchdog | T-M5-02 | FR-PUB-02 | Forced-failure runs |
| [ ] | T-M5-04 | Steward weekly mode: candidates, vetting, health, safe replace | source-steward | T-M1-06 | FR-STW-02/03, FR-SRC-07 | Bad-registry test rejected |
| [x] `db8b64d` | T-M5-05 | `backup.yml`: snapshot release, keep 4, squash data branch | backups | T-M1-03 | FR-BAK-02 | Snapshot created and restored in a test repo |
| [ ] | T-M5-06 | Story Memory rebuild from archive | backups | T-M4-01 | FR-BAK-03 | Delete-and-rebuild test |
| [ ] | T-M5-07 | Failure suite: one test per PF §12 row | orchestrator | T-M5-03 | NFR-08, FR-AI-04, FR-SEC-06 | All pass |
| [ ] | T-M5-08 | Security checklist pass (TRD §14) | — | T-M5-07 | NFR-07, SEC-01..10 | Every SEC item checked and recorded |
| [ ] | T-M5-09 | Second daily build through schedule configuration (deferred after launch) | scheduler | T-M5-03, T-M2-21 | FR-SCH-01/02/03 | Both configured slots work with the reserved `morning` and `evening` keys and the 0.5 pool cap |

## M6 — Burn-in and launch

Exit check: launch criteria met (PRD §12).

| | ID | Task | Block | Depends | Reqs | Done when |
|---|---|---|---|---|---|---|
| [ ] | T-M6-01 | Switch on schedules; run 7 days unannounced on live hosts | scheduler | T-M5-08, T-M3-12 | NFR-01/02 | Seven scheduled papers; Gate 5 recorded |
| [ ] | T-M6-02 | Daily review of Run Logs; record timing, cost and whether the burn-in needs a fresh run | orchestrator | T-M6-01 | NFR-01 | Changes recorded |
| [ ] | T-M6-03 | **[Owner]** Read every burn-in edition; log any accuracy issue | — | T-M6-01 | G-2 | Review notes |
| [x] `74e6c51` | T-M6-04 | **[Owner]** Close OPEN-01 (removal contact) and update `CONTENT.md` | — | — | FR-LEG-04 | Contact live on Legal page |
| [ ] | T-M6-05 | Launch check: PRD §12 and Gates 0–5 | — | T-M6-02..04 | All | **[Owner]** declares V1 launched |

### Launch gates

| Gate | Done when |
|---|---|
| 0 — Bar and prompts | All bar fixtures pass and prompt fixtures load and validate (T-M1-14, T-M2-05). |
| 1 — Live dry runs without AI | Seven consecutive runs using the same test stores, 7 of 7 staged by 7:45 AM IST. At least 15 printed stories, including carry-over, on at least 5 of 7 days. Count Sunday's Today only. Uses T-M1-20 (`no_ai` and the persistent test store), T-M4-05 and T-M4-06. List thin sections. Merge a section into another only with owner approval. |
| 2 — AI edition | A full-load replay fits the quota at a 0.9 share. With each provider disabled in turn, then with all disabled, the paper is on time with 0 accuracy violations. On 3 live days, at least 4 of 5 Trending stories are written by AI and reviewed by a different maker. |
| 3 — Carry-over and week view | 100% of the carry-over and week-view fixtures pass (T-M4-05, T-M4-06). |
| 4 — Delivery and backups | Both triggers fire and give one build. With the primary off, the paper still publishes. Forced failures are recovered. Both hosts serve the same edition hash. |
| 5 — Burn-in and launch | Seven live days, 7 of 7 on time, 0 accuracy violations, $0 spent, no manual fixes. The owner signs off. |

Measure NFR-01 (≥ 98% on time) over the first 30 days after launch.
