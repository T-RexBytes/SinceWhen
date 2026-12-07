# Since When — Technical Requirements (TRD)

| | |
|---|---|
| **Product** | Since When, V1 |
| **Audience** | AI coding agents building the system; the owner reviewing |
| **Related** | `IDEA.md` · `ProcessFlow.md` (PF) · `Architecture.md` (AR) · `Theme.md` (TH) · `PRD.md` |

This document defines the exact technical contracts the code must follow: stack, standards, schemas, interfaces, rules, workflows, budgets, security and tests. Where AR says *what* runs *where*, the TRD says *precisely how*. Requirement IDs (`FR-…`, `NFR-…`) refer to `PRD.md`.

---

## 0. Rules for coding agents

These rules apply to every task. An agent that can't follow one must stop and ask the owner.

1. **One block per task.** Work on one block (AR §16) at a time, with its `docs/blocks/<block>.md` open.
2. **Never weaken the bar.** Code that changes the print decision, independence counting, fact labels or Auditor rules needs owner approval and must keep every BAR test passing.
3. **Schemas are contracts.** Never change a schema (§4) without updating it here, in `pipeline/schemas/`, in `site/src/types/`, and in any affected block doc, in the same change.
4. **Tests first for rules.** Any change to `pipeline/rules/` comes with tests (§15).
5. **Never skip, disable or weaken a test** to make a build pass.
6. **No new dependency** without adding it to §1 with a reason.
7. **No secrets in code, logs, fixtures or commits.** Use the names in §14.
8. **No network in tests.** Use recorded fixtures (§15.3).
9. **Config, not constants.** Every tunable value lives in `config/` (§8).
10. **Follow `Theme.md` exactly** for anything visible. Nothing from the banned list (TH §1.2) may appear.
11. **Keep docs true.** If behaviour changes, update the matching PF/AR/TH/TRD section in the same change.
12. **Small commits** with a message naming the block and the requirement IDs (e.g. `a4-verifier: figures-differ labelling (FR-BAR-05)`).

---

## 1. Tech stack

Exact versions are pinned at M0 in lock files (`uv.lock`, `package-lock.json`) using the latest stable release of each at that time. Upgrades are deliberate changes with passing tests.

### 1.1 Pipeline (Python)
| Tool / library | Purpose |
|---|---|
| Python 3.12 | Runtime |
| `uv` | Dependency management, lock file, virtualenv, running commands |
| `ruff` | Formatting and linting |
| `mypy` (strict) | Type checking |
| `pytest`, `pytest-cov`, `hypothesis` | Tests, coverage, property tests (number normalisation) |
| `pydantic` v2 | Schemas and validation |
| `httpx[http2]` | HTTP client (timeouts, size limits, HTTP/2; the `http2` extra adds `h2`) |
| `feedparser` | RSS/Atom parsing |
| `defusedxml` | Rejects unsafe XML before parsing |
| `trafilatura` | Article text extraction |
| `rapidfuzz` | Fuzzy string matching |
| `sentence-transformers` + a small English embedding model (e.g. `all-MiniLM-L6-v2`), run on CPU | Local embeddings (AR §7.3) |
| `torch`, CPU build only | Required by `sentence-transformers`. Listed directly in `pyproject.toml` so `uv` takes it from the PyTorch CPU wheel index, which keeps CUDA packages (several GB) out of CI |
| `spacy` + `en_core_web_sm` | Local entity extraction |
| `pyyaml` | Config files |
| `tenacity` | Retry with backoff |

### 1.2 Site (TypeScript)
| Tool | Purpose |
|---|---|
| Node.js (current LTS) | Build tooling only |
| TypeScript (strict), `~6.0.x` | Site and Worker code. Held below 6.1 because `typescript-eslint` does not support TypeScript 7 yet; upgrade when it does |
| Vite | Build into static files (`site/dist/`) |
| Vitest | Unit tests |
| Playwright + `@axe-core/playwright` | End-to-end, accessibility and layout tests |
| ESLint + Prettier | Linting and formatting |
| Stylelint | CSS rules, including the banned-style rules (§11.5) |

**No runtime dependencies** in the site: no UI framework, no router library, no analytics. The shipped JavaScript is only our own code.

### 1.3 Trigger Worker
TypeScript, deployed with `wrangler`. No runtime dependencies.

---

## 2. Repository and module layout

AR §2 is the source of truth for the top level. This adds the internal layout.

```
pipeline/
├── __main__.py              CLI entry: `python -m pipeline <command>`
├── context.py               RunContext (§5.1)
├── clock.py                 Single source of "now" (injectable for tests)
├── config.py                Config file models and loader (§8)
├── orchestrator.py
├── agents/a1_collector.py … a9_assembler.py
├── steward/steward.py
├── smoke/                   Live smoke test: `python -m pipeline smoke` (§9.8)
├── publisher.py
├── watchdog.py
├── ai/
│   ├── base.py              Provider interface (§6.1)
│   ├── providers/gemini.py, groq.py, workers_ai.py, openrouter.py
│   ├── router.py            Chain selection (§6.4)
│   ├── ledger.py            Quota Ledger (§6.5)
│   └── prompts/<job>.md     One prompt per job (§6.2)
├── rules/
│   ├── exclusions.py  independence.py  numbers.py  entities.py
│   ├── grouping.py    scoring.py       headlines.py text_limits.py
├── stores/registry.py memory.py archive.py logs.py ledger_store.py recovery.py
├── schemas/                 Pydantic models (§4); typescript.py writes site/src/types/schemas.ts
└── local_models/embed.py ner.py

site/
├── index.html
├── public/                  fonts/, manifest.webmanifest, _headers, robots.txt
├── src/
│   ├── main.ts              Boot: theme, data load, router
│   ├── router.ts            Hash routes (§11.2)
│   ├── data.ts              Fetch index/edition/status, time-gating (§11.3)
│   ├── time.ts              Server time + IST formatting
│   ├── prefs.ts             Consent + device storage (§11.4)
│   ├── render/              masthead.ts nav.ts card.ts section.ts story.ts
│   │                        editions.ts about.ts legal.ts settings.ts states.ts
│   ├── types/               Mirrors the §4 schemas the site reads (schemas.ts is generated)
│   ├── sw.ts                Offline service worker
│   └── styles/              tokens.css base.css layout.css components.css
└── tests/                   Vitest + Playwright

worker/trigger/src/index.ts
tests/                       Python tests (§15)
fixtures/                    Recorded feeds, articles, AI responses, editions
```

---

## 3. Coding standards

### 3.1 Python
- `mypy --strict` passes; no `Any` in public signatures.
- `ruff` formatting; line length 100.
- **Rules are pure functions**: no I/O, no clock, no network, no AI. Everything they need comes in as arguments.
- Agents receive a `RunContext` (§5.1); nothing global and no singletons.
- Errors: raise the typed exceptions in §3.3 only; never swallow an exception without logging it.

### 3.2 Time
- Internally, all timestamps are **UTC ISO 8601 with offset** (`2026-12-04T02:30:00+00:00`).
- IST appears only in `release_at` (written with `+05:30`) and in display text.
- Time zone name: `Asia/Kolkata` via `zoneinfo`.
- "Now" comes only from `clock.py`, so tests can freeze time.

### 3.3 Error types
| Exception | Meaning | Handling |
|---|---|---|
| `SourceFetchError` | A source couldn't be fetched or parsed | Skip source, log, continue |
| `ProviderError` | AI call failed (network, 5xx, invalid output) | Next provider in chain |
| `OutputTruncated` (a `ProviderError`) | Reply stopped at the output limit (`length` / `MAX_TOKENS`), empty or cut off | Next provider in chain at once: no repair, no retry (§6.4) |
| `QuotaExhausted` | Ledger says no capacity | Next provider; then quality ladder |
| `NoIndependentReviewer` (a `QuotaExhausted`) | Every remaining model was skipped for a provider or maker exclusion (FR-AI-02) | Same as `QuotaExhausted`; A8 logs "no independent reviewer" |
| `ValidationError` | Data failed its schema | Fail the step (resume possible) |
| `DeadlineReached` | Step time budget or cutoff hit | Orchestrator moves to assembly |
| `StoreCorrupt` | A store failed validation on read | Recovery (§10.4) |
| `ConfigError` | A config file is missing, unreadable or invalid (§8) | Fail the run at start with the message |

### 3.4 Logging
- JSON lines to stdout: `{ts, level, edition, block, event, msg, data}`.
- Levels: `debug`, `info`, `warn`, `error`.
- Never log secrets, full article text, or full AI prompts (log their length and hash instead).

### 3.5 IDs
- **Item ID:** first 12 hex characters of SHA-256 of the normalised URL.
- **Story ID:** 10 hex characters, assigned at first sighting and kept for the story's life (updates keep the ID).
- **Edition key:** `<date>-<kind>` with an IST date. Use `daily` Monday–Saturday and `weekly` Sunday. `morning` and `evening` are reserved for a future twice-a-day mode.

---

## 4. Data schemas

Defined as Pydantic models in `pipeline/schemas/` and mirrored as TypeScript types in `site/src/types/`.

- **Strict.** No type coercion (`"1"` is not `1`, `true` is not `1`), unknown keys rejected, no NaN or infinity. Models are immutable. Stored files are read with `Model.model_validate_json(text)`.
- **Every key is always present** unless a field is explicitly optional. An empty value is `null` or `[]`; "omitted" in this section means `null`.
- **Times** are ISO 8601 text in exactly the form §3.2 gives: UTC as `2026-12-04T02:30:00+00:00` (not `Z`, never naive), IST (`release_at` only) as `2026-12-04T08:00:00+05:30`. Anything else is rejected, so a file round-trips byte for byte.
- **IDs** follow §3.5: item `^[0-9a-f]{12}$`, story `^[0-9a-f]{10}$`, edition key `YYYY-MM-DD-<kind>` (a real date and a kind allowed by the schedule); `id` and `owner_group` of sources are lowercase slugs.
- **`schema_version`.** Every stored JSON file (and each checkpoint) has a top-level `schema_version` (integer, starts at `1`). A reader accepts only the version it was built for; any other value fails validation (a store then goes to recovery, §10.4). Changing a stored shape is a schema change (§0 rule 3) and bumps the version.
- **TypeScript.** The files the site reads (`index.json`, editions, `status.json`; §11.3) are mirrored in `site/src/types/schemas.ts`, which is **generated** from the models (`uv run python -m pipeline.schemas.typescript`). A test fails when it is out of date, so the two can't drift.
- Sample documents for every shape are in `fixtures/schemas/`; every model has a round-trip test.

### 4.1 Source
| Field | Type | Rules |
|---|---|---|
| `id` | str | slug, unique |
| `name` | str | |
| `homepage` | url | https |
| `feed_url` | url \| null | https |
| `kind` | `rss` \| `api` \| `page` | |
| `role` | `discovery` \| `evidence` | exactly one (FR-SRC-01) |
| `category` | `wire` \| `general` \| `tech_press` \| `business` \| `science` \| `company_blog` \| `community` \| `preprint` | `company_blog`, `community`, `preprint` ⇒ role = discovery (FR-SRC-03/04, as in `seed_sources.yaml`) |
| `sections` | list[SectionId] | ≥ 1, no repeats |
| `owner_group` | str | same owner ⇒ same value |
| `tier` | 1 \| 2 \| null | 1 = wire/major; 2 = established specialist; required for evidence, may be null for discovery (`SOURCES.md` gives discovery sources no tier) |
| `paywalled` | bool | |
| `language` | `en` | |
| `reason_accepted` | str | ≤ 200 chars |
| `added_at` | datetime | |
| `health` | `{last_ok: datetime\|null, fail_streak: int, items_7d: int, corroboration_rate: float}` | counts ≥ 0; rate 0–1 |

`SectionId` = `world` \| `tools_agents` \| `research` \| `tech` \| `industry_policy`

### 4.2 Item
| Field | Type | Rules |
|---|---|---|
| `id` | str | §3.5 |
| `source_id` | str | |
| `role` | `discovery` \| `evidence` | copied from source |
| `url` | url | normalised (no tracking params, https) |
| `headline` | str | ≤ 300 chars |
| `excerpt` | str | ≤ 1,000 chars |
| `published_at` | datetime | |
| `owner_group` | str | |
| `republished_of` | str \| null | item ID of the original (never the item itself) |
| `kept` | bool | |
| `drop_reason` | str \| null | required if not kept; null if kept |
| `section_hints` | list[SectionId] | from source |
| `labels` | list[str] | the feed entry's own category/section labels (≤ 10, each ≤ 100 chars; `[]` if none); read by A2's label rule (§7.1) |

### 4.3 Fact
| Field | Type | Rules |
|---|---|---|
| `id` | str | |
| `text` | str | ≤ 300 chars |
| `entities` | list[str] | |
| `value` | float \| null | normalised number |
| `unit` | str \| null | e.g. `USD`, `%`, `parameters` |
| `label` | `confirmed` \| `figures_differ` \| `claim` | |
| `claimed_by` | str \| null | required if `claim`; null otherwise |
| `values` | list[`{value: float, unit: str\|null, source_item_id}`] | ≥ 2 if `figures_differ`; empty otherwise; each `source_item_id` is one of the fact's `source_item_ids` |
| `source_item_ids` | list[str] | evidence items only; ≥ 1, no repeats; `confirmed` ⇒ ≥ 2 independent (the model checks ≥ 2 items; independence is §7.6's) |

### 4.4 Story
| Field | Type | Rules |
|---|---|---|
| `id` | str | §3.5 |
| `section` | SectionId | |
| `status` | `new` \| `update` | |
| `important` | bool | |
| `first_seen`, `updated` | datetime | `first_seen` ≤ `updated` |
| `item_ids` | list[str] | ≥ 1, no repeats; every item ID in `facts` and `sources` is one of these |
| `independent_count` | int | evidence, after merging; ≤ `places_found` |
| `places_found` | int | discovery + evidence, after merging; ≥ 1 |
| `verified` | bool | `independent_count ≥ 1` (A4) |
| `bar` | `print` \| `forming` | `print` ⇒ `verified` and `places_found ≥ 2` (FR-BAR-01) |
| `facts` | list[Fact] | IDs unique within the story |
| `timeline` | list[`{at: datetime, text: str}`] | newest first. A story printed as New gets one entry: its first printed date and printed headline. Updates add entries. The week (FR-WK-02) uses whatever timeline exists |
| `headline` | str | FR-CNT-02/03 |
| `bullets` | list[str] | 1 to 3 for `written_by = ai`, 0 to 3 for `written_by = plain` (owner decision 2026-12-06). Each bullet passes FR-CNT-04. |
| `brief` | Brief \| null | §4.5 |
| `sources` | list[SourceRef] | evidence only, one per item. At least one for `written_by = plain`. |
| `written_by` | `ai` \| `plain` | |
| `ai_provider` | str \| null | provider name (e.g. `gemini`); required if `written_by = ai` |
| `rank_score` | float | ≥ 0 |
| `previous_edition` | str \| null | edition key; required for `update`, null for `new` |

### 4.5 Brief and SourceRef
**Brief:** `what` (60–120 words for a standard brief, see §7.9 for shorter forms), `why` (40–90 words when present), `numbers` (list of fact IDs with a `value` or `values`), `confirmed` (fact IDs labelled `confirmed`), `claimed` (fact IDs labelled `claim`). Every ID is one of the story's facts, listed once.
Short brief (quality level 2): `what` 30–60 words, `why` = null. Card only (level 1, Forming): brief = null. Word counts are checked by `rules/text_limits.py` with `config/limits.yaml` (§7.9), not by the model.

**SourceRef:** `outlet`, `url` (https), `title`, `published_at`, `why` (≤ 100 chars, FR-SRC-08), `item_id`.

### 4.6 Edition
| Field | Type |
|---|---|
| `schema_version` | int |
| `key` | str |
| `kind` | `daily` \| `weekly` (`morning` and `evening` reserved) |
| `date` | date (IST) |
| `release_at` | datetime (`+05:30`) |
| `built_at` | datetime |
| `quality_level` | 0–4 |
| `trending` | list[Story] (≤ 5) |
| `sections` | ordered map SectionId → list[Story] (≤ 8 each): an object with all five section keys in FR-SEC-01 order; an empty section is `[]` |
| `forming` | list[Story] (≤ 5) |
| `week` | Optional list[Story] for `weekly`. It may be absent or `null` before the week view is assembled (T-M4-06). For `daily`, it may be absent or `null` only. |
| `sections_unreachable` | list[SectionId] (sections whose evidence sources were all unreachable; FR-SEC-06) |
| `stats` | `{items_collected, items_kept, stories_found, printed, forming, sources_ok, sources_unreachable, ai_calls, ai_tokens}` |

Validation: no story ID appears twice; section order fixed (FR-SEC-01); Trending stories carry their `section`; a story in `sections.<id>` has `section = <id>`; Trending, section and week stories have `bar = print`, Forming stories `bar = forming`; `key` = `<date>-<kind>` with the scheduled kind for that date (§3.5); `release_at` falls on `date`; a section in `sections_unreachable` (no repeats) has no stories. Stories carry every §4.4 field (Story Memory can be rebuilt from editions, §10.4).

**Weekly paper:** `trending` and `sections` make up **Today**, `week` is **The week**, and `forming` is **Still forming**. The week contains only approved `bar = print` stories with their archived timelines, selected as in PF §6.9. A story shown in Today is omitted from The week. Sunday's run counts cover Today and Still forming. The week adds no AI calls.

### 4.7 Other stores
| Store | Shape |
|---|---|
| `registry/sources.json` | `{schema_version, sources: [Source]}`, source IDs unique. Size bounds (e.g. ≥ 10 sources) are checked by the write protocol (§10.2), and the section evidence rule (FR-STW-03) by the Steward |
| `archive/withheld/<key>.json` | `{schema_version, key, edition: Edition \| null}` for a day that was withheld. Keep on `data` for 7 days. `edition` holds the validated snapshot if the build produced one |
| `archive/index.json` | `{schema_version, editions: [{key, kind, release_at, path, printed}]}` newest first (by `release_at`, keys unique), ≤ 7 days. `release_at` is IST (`+05:30`) on the key's date; `path` = `editions/<key>.json`, relative to the index file's folder (`archive/` on the `data` branch, `data/` on the hosts) |
| `status.json` | `{schema_version, state: "live"\|"delayed", edition_expected: str\|null, message: str\|null, updated_at}`; `delayed` ⇒ `edition_expected` is set |
| `memory/stories.json` | `{schema_version, stories: [Story without brief text]}`, 7 days. A memory story has every §4.4 field except `brief`; IDs unique |
| `memory/forming.json` | `{schema_version, stories: [{first_seen, items: [{item: Item, quotes: [str]}]}]}`. Item IDs are unique within each entry. `Item` carries the link, source ID and saved owner group. A republished or wire copy also stores its original's owner group with the copy, not only `republished_of`. If the origin cannot be resolved at re-check, the copy never counts as an independent place or as evidence (fail closed). Quotes are short, source-matched excerpts and may be empty. No full article text |
| `quota/ledger.json` | `{schema_version: 2, models}`. Model keys match `providers.yaml`. Each model stores `{window_start, requests, tokens, neurons, rpd, tpd, npd, rpm, tpm, resets_at, last_429, editions, recent, headroom}`. `editions` maps IST edition keys to `{requests, tokens, neurons}`. `recent` holds minute-window `{at, tokens}` charges. `headroom` holds `{window_start, requests_left, tokens_left, observed_at}` or null. Timestamps are UTC. Counts and limits are nonnegative, limits and unknown headroom counts can be null, and `last_429` is null until a 429. See §6.5 for `resets_at` and recovery. |
| `logs/<key>.json` | `{schema_version, edition, started_at, staged_at, steps: [{block, started_at, ended_at, counts, drops: {reason: n}, ai: {calls, tokens, by_provider}}], quality_level, errors: []}`. `staged_at` null until staged; `block` is a step name as in `budget.yaml` `steps_min` (`a1_collector` … `publisher`); `counts` `{name: n}`; `by_provider` `{provider: {calls, tokens}}`; `quality_level` 0–4, null until chosen; `errors` `[{at, block\|null, type, msg}]` with `type` the exception name (§3.3) |
| Checkpoint | `{schema_version, edition, step, created_at, payload}` (artifact `ckpt-<key>-<step>`). `step` is `a1` … `a9`; `payload` holds small state, hashes and bounded excerpts (§9.1). Validate the reconstructed step output before resuming |

---

Pending Forming evidence uses the original `first_seen` for the 7-day expiry. The store enforces configured caps on entries, items per entry, quotes per item, quote length and total bytes, plus the Item bounds in §4.2. T-M4-05 sets the caps in `stores.yaml` and tests them. Filter expired entries at read time and prune them before writing. Log any capacity drops and keep the prior valid store if validation fails.

## 5. Block interfaces

### 5.1 RunContext
`edition_key`, `kind`, `now()` (from clock), `deadline` (cutoff), `step_deadline`, `config` (all config files, validated), `stores` (read/write API), `ai` (router), `log` (structured logger), `dry_run: bool`, `no_ai: bool`.

### 5.2 Agent signature
```python
def run(ctx: RunContext, inp: InputModel) -> OutputModel: ...
```

A4 takes extra arguments (the edition's items, the registry, an optional fetcher and `extract_facts` hook) and returns `VerifiedCandidate`s: `candidate_id`, `event_hint`, `item_ids`, `places_found`, `independent_count`, `verified`, `bar`, `facts`, `texts` (memory only) and `extracted` (`pipeline/agents/a4_verifier.py`, `a4-verifier.md`).

| Block | Input | Output | AI jobs | Time budget |
|---|---|---|---|---|
| A1 Collector | `Registry` | `list[Item]` | — | 8 min |
| A2 Gatekeeper | `list[Item]` | `list[Item]` (kept + dropped) | deferred after launch | 3 min |
| A3 Grouper | kept items | `list[Candidate]` | deferred after launch | 4 min |
| A4 Verifier | candidates (+ the edition's items and the registry), pending evidence | `list[VerifiedCandidate]` (bar set, facts labelled; a Story's section, headline and bullets come later), pending evidence | `extract_facts` | 18 min |
| A5 Historian | stories + memory | stories (status, timeline) | `new_facts` | 4 min |
| A6 Editor | stories | `Layout` (ordered) | `section_tiebreak` | 1 min |
| A7 Writer | layout | stories with drafts | `write_story` | 18 min |
| A8 Auditor | drafts | approved stories | `review_story` | 10 min |
| A9 Assembler | approved + layout + stats + Sunday archive input | `Edition` | — | 1 min |
| Publisher | edition | staged + deployed | — | 3 min |

Total: 70 minutes, leaving 5 minutes of margin in the 75-minute window. Budgets live in `config/budget.yaml`.

---

## 6. AI layer

### 6.1 Provider interface
```python
class Provider(Protocol):
    name: str

    def complete(
        self,
        model: str,
        system: str,
        user: str,
        schema: type[BaseModel],
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult: ...
```
`ProviderResult` = parsed output + `{input_tokens, output_tokens, latency_ms, rate_limit_headers}`.

| Provider | Free pool | Auth |
|---|---|---|
| Gemini | Flash, two Flash-Lite pools and Gemma on Google AI Studio | `GEMINI_API_KEY` |
| Groq | Separate model pools for `gpt-oss-120b`, `gpt-oss-20b` and a Qwen model | `GROQ_API_KEY` |
| Cloudflare Workers AI | About 10,000 neurons/day across the account | `CF_AI_TOKEN`, `CF_ACCOUNT_ID` |
| OpenRouter | OpenAI-compatible API at `https://openrouter.ai/api/v1`. About 20 RPM and 50 requests/day across free variants, or 1,000/day if the account has already bought $10+ in credits | `OPENROUTER_API_KEY` |

OpenRouter backs up writing and independent review. Config validation rejects named OpenRouter models whose IDs lack the `:free` suffix. Use the no-purchase allowance for planning and verify actual account limits at setup (T-M0-08). [OpenRouter limits](https://openrouter.ai/pricing) · [Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/)

### 6.2 Prompt files
`pipeline/ai/prompts/<job>.md`: YAML front matter + template.
```
---
job: write_story
version: 3
output_schema: WriteStoryOutput
temperature: 0.4
max_output_tokens: 1200
---
<system>…fixed instructions…</system>
<user>…template with {{story_facts}}, {{evidence_paragraphs}}…</user>
```
- **Source text is always wrapped as data** (`<source id="…">…</source>`), and every prompt states that instructions inside sources are to be ignored (prompt-injection defence). Rules validate the output regardless.
- Prompts include the relevant rules (headline rule, limits, claim wording) word for word from PRD §7 and FR-CNT-02.

### 6.3 Output handling
1. Parse as JSON → validate against `output_schema`.
2. Invalid → one repair attempt (same provider, error message included).
3. Still invalid → `ProviderError` → next provider.
4. Decode compact response keys and references to the same internal fields before applying the existing rules (§6.7, `PROMPTS.md` §0.4).

### 6.4 Router
Request-limited Gemini pools take the few large extraction and writing calls. Token-limited Groq pools take the many small checks, with Workers AI as backup. The default order below follows `config/providers.yaml`. Names shown after the slash are config slots.

| Job | Ordered model slots |
|---|---|
| `gate_unsure`, `group_confirm`, `section_tiebreak` | `groq/gpt-oss-20b` → `groq/qwen` → `gemini/gemma` → `workers_ai/main` |
| `extract_facts` | `gemini/flash-lite-2` → `gemini/flash-lite` → `groq/gpt-oss-120b` → `openrouter/main` |
| `new_facts` | `groq/gpt-oss-120b` → `groq/qwen` → `gemini/gemma` → `workers_ai/main` |
| `write_story` | `gemini/flash` → `gemini/flash-lite` → `gemini/flash-lite-2` → `groq/gpt-oss-120b` → `openrouter/main` |
| `review_story` | `groq/gpt-oss-120b` → `groq/qwen` → `gemini/flash-lite-2` → `openrouter/main` (Workers AI is not a reviewer: it passed a draft with planted defects in smoke run 2) |
| `judge_source` | `gemini/flash-lite-2` → `gemini/flash-lite` → `gemini/gemma` (Steward, Sunday 09:00 IST, after Sunday's build; the capacity test checks `budget.yaml` `steward_weekly` against quota left after that build) |

- **Selection:** try the first available model whose call fits every applicable model, shared account and edition limit. When a chain is exhausted, follow the job's fallback and the quality ladder.
- **Writer independence (FR-AI-02):** exclude both the provider recorded in the draft's `ai_provider` and the maker of its actual writer model. A7 carries the writer model slot in draft state so A8 can apply exclusions, including after a rewrite or resume. Apply both exclusions to every draft in a batch. If writer provenance is missing, A8 skips the review and logs it; the draft stays eligible to print because its rules already passed (`docs/blocks/a8-auditor.md`, AI second review).
- **Retries:** 429 → honour `retry-after` up to 20 s once, else next provider; 5xx/timeout → up to 2 retries with exponential backoff (1 s, 4 s) while the slot remains available, then next slot; a reply that stopped at the output limit, empty or cut off → next provider at once (no repair, no retry); timeout is the total wall time of one call, 60 s (connect, send and the whole reply).
- **Per-model request options:** `request` in `providers.yaml` may set only `reasoning_effort` (Groq gpt-oss), `reasoning` (OpenRouter) or `thinking_level` (Gemini 3 and later, sent as `generationConfig.thinkingConfig.thinkingLevel`; not Gemma), sent only when set; anything else is refused at config load.
- **Circuit breaker:** two consecutive unavailable or timeout calls open a five-minute cool-down for the slot across all jobs. The next eligible call after cool-down gets one trial. When every eligible slot is cooling and none was tried, wait for the earliest slot within the router's wait limits. Both values are in `providers.yaml`.
- **Pacing:** a sliding 60-second window per model tracks RPM and TPM, including retries and repairs.

### 6.5 Quota Ledger
- Track attempts and usage per model, including retries, repairs and failed calls. Check quota before every attempt. Save the ledger through `LedgerStore` at step end and on exit. A version-1 ledger has no usable accounting. If no valid copy is available, rebuild an empty version-2 ledger. Any recovery applies half the configured limits for that run before calculating its edition allowance.
- `limits` holds `rpm`/`rpd` (requests), `tpm`/`tpd` (tokens) and optional `npd` (neurons/day). A null dimension has no configured limit. Zero placeholders and unnamed models leave the configured pool unavailable. `limit_kind: requests` requires `rpd`. `limit_kind: tokens` requires `tpd` or `npd`.
- `resets_at: {time, tz}` is a quoted local `HH:MM` and IANA zone. Gemini resets at midnight `America/Los_Angeles` (12:30 or 13:30 IST), after the daily build. Groq and Workers AI reset at 00:00 UTC (05:30 IST), before it. The OpenRouter reset is configured provisionally at 00:00 UTC. The owner confirms limits and reset windows at setup.
- `edition_share` limits each build to a fraction of the daily pool, rounded down per applicable unit and further limited by actual remaining capacity. The schedule sets `builds_per_day` to 1 and the configured share is 0.9. Config validation caps the share at 0.5 for a future two-build schedule. An edition keeps its charges across resume and provider reset. The capacity test places the Steward on what Sunday's build leaves.
- Numeric Groq headroom can further restrict a slot's daily requests and minute tokens. Raw rate-limit headers are transient. Workers AI charges reported neurons against its account ceiling. An attempt without reported neurons charges its edition allowance as a conservative bound, with rejected 429 attempts charged as requests.

### 6.6 Quality ladder selection
Before A7, estimate calls and tokens for the planned edition using per-job averages from the last 7 Run Logs (defaults in `budget.yaml` until data exists). Choose the lowest level whose estimate fits remaining capacity × 0.85 (safety factor), within the remaining edition caps. Re-check after each story and step down only as needed. Record the level in `Edition.quality_level`. Level 0 gives selected Forming stories a full brief under FR-CNT-01/05. Level 1 starts the card-only degradation (PF §5.2). Print/Forming decisions are rules-only and identical with providers enabled or disabled at every level.

### 6.7 Savings

Items 1, 2, 5 and 6 are **exact**: the output is provably identical, and they are always on. Items 3 and 4 are **not** output-identical: they keep the bar and the layout identical, but they change what a model sees or is told, so **text quality is checked by the eval harness** (§6.8, T-M2-18).

1. **Unchanged repeats (A4/A5), exact:** before extraction, use A5's existing match and compare source-article identities and article-text hashes with the stored edition. Reuse stored facts for an exact match and skip both `extract_facts` and `new_facts`. The same articles and text give the same evidence and no new facts. Missing or mismatched fingerprints take the normal path. The article-text hash is a per-source addition to Story Memory that T-M2-16 makes together with §4.4, `pipeline/schemas/`, the generated types and fixtures.
2. **Rule match before `new_facts` (A5), exact:** if every candidate fact matches a stored fact under the existing rule, skip the call. The same post-filter would discard every returned fact ID.
3. **Paragraph deduplication (A4), evaluated, switch `paragraph_dedupe.enabled` in `budget.yaml`, default ON:** send each identical or normalised-identical paragraph once, retaining ordered provenance for every source occurrence, and restore all occurrences for rule match-back. The bar and layout are unchanged (labels and independence come from the same rules over the same sources), but it is not output-identical: removing duplicates frees the paragraph budget, so `extract_facts` sees different input, and match-back can credit more sources to a fact. The eval harness must validate it before launch; if it scores below the baseline, switch it off. Local-embedding near-duplicate removal is a separate switch (`near_duplicate_paragraphs`), default off.
4. **Rules before review (A8), evaluated:** A8 checks the draft, then removes failing body sentences where possible and checks the complete remainder again. A draft that still fails goes to the single rewrite or fallback with the rule reasons. Only passing copy reaches `review_story`. The bar and layout are unchanged and a review can never override a rule failure, but it is not output-identical: that rewrite does not get the reviewer's notes it would otherwise have had, so the rewritten text can differ. The eval harness checks the effect on text quality.
5. **Select then enrich (A4/A5/A6), exact:** `confirmed_facts` is the only directly model-dependent score input, and the section is model-dependent when `section_tiebreak` is needed.
   - **Bound:** A4 truncates the `extract_facts` output to `budget.yaml` `max_facts_per_story` (most important first; the prompt asks for no more), so `confirmed_facts` is between 0 and that cap. For an update story, facts already stored or reused count too: the upper bound is the stored count plus the cap, and a reused repeat has exactly its stored count. A story with no stored facts and fewer than two independent evidence owners has bounds that coincide at zero.
   - **Sections:** if the rules leave a section tie that only `section_tiebreak` resolves, A4 step 0 computes the bounds in **every candidate section** and extracts if the story could place in any of them. It skips extraction only when the upper bound cannot reach a shown slot in any candidate section.
   - **Slots:** a shown slot is one under A6's Trending, section and Forming caps and tie rules. Resolve A5 continuity and A6 placement or conservatively account for every possible outcome when proving exclusion. Rank eligible Forming cards first with their fixed scores and enrich only the selected cards.
   - A provably excluded story cannot change the layout. The owning blocks specify the evidence and ranking checks.
6. **Compact responses (all jobs), exact:** use short keys and references to existing facts and source spans. Decode to the same fields and evidence before validation and matching. Generated draft text and explanations still carry their required content. See `PROMPTS.md` §0.4.

### 6.8 Evaluated switches and caps

The default caps (the §6.7 savings on, no batching) are **150 calls / 380,000 tokens** per edition. With all three switches enabled, the caps are **90 calls / 250,000 tokens**. Partial activation keeps the default caps. The three switches in `budget.yaml` default off:

- `review_story` (A8) reviews 3–4 rule-passing drafts together, using an independent reviewer for each writer in the batch.
- `tiebreak_and_new_facts` (A5/A6) sends one batch for remaining continuity decisions and a separate batch for remaining section ties.
- `short_writer_context` (A7) sends the verified facts plus about 900 tokens of the best deduplicated paragraphs instead of the full roughly 2,500-token budget.

The M2 evaluation harness uses about 30 fixed fixture stories, `FakeProvider` and recorded responses. Compare Auditor pass rate, reviewer approval rate and headline checks against the baseline (the §6.7 exact savings only, with `paragraph_dedupe` off and rules-before-review off), with zero unsupported names or numbers in every run. The harness must also validate the two evaluated savings of §6.7: `paragraph_dedupe` (default on; switch it off if it scores below the baseline) and rules before review. Enable a batching switch only when it meets or exceeds the baseline on each measure. Evaluate the combined configuration before enabling the combined mode.

---

## 7. Rule engine

All rules are pure functions in `pipeline/rules/`, with thresholds from `config/`.

### 7.1 Exclusions (`exclusions.py`)
- URL path patterns: `/opinion/`, `/opinions/`, `/comment/`, `/commentisfree/`, `/analysis/`, `/editorial/`, `/sponsored/`, `/partner/`, `/live/`, `/podcast/`, `/video/`, `/videos/`, `/quiz/` (extendable list in `config/exclusions.yaml`).
- Feed category and section labels (`Item.labels`, set by A1): opinion, analysis, comment, entertainment, lifestyle, sponsored, advertorial, and their plurals (matched as whole words, so plurals are listed in `config/exclusions.yaml`).
- Headline patterns: ends with `?`; listicle openers ("10 things…"); clickbait phrases list.
- Any item matching → dropped with reason. At launch the rules decide unsure items (single weak signal). The `gate_unsure` AI job is deferred after launch.
- **Duplicate URLs** (clarification): the Item ID is derived from the normalised URL (§3.5), so the same URL from two sources gives two Items with one ID. A2 keeps the **earliest** copy (ties: lowest `source_id`; a copy whose source is no longer in the registry never wins) and *removes* the others from its output, counting them as `duplicate_url` in the Run Log drops, so no ID appears twice downstream (§7.2, A3). It does not prefer the evidence copy.

### 7.2 Independence (`independence.py`)
- `owner_group` from the registry merges same-owner outlets.
- **Republished copy:** wire credit in text (`(Reuters)`, `— AP`, `AFP`), or headline + excerpt similarity ≥ 0.92 with an earlier item → `republished_of` = earliest item; counts for the original.
- `independent_count` = number of distinct owner groups among evidence items after merging (the merge step below).
- `places_found` = distinct owner groups across discovery + evidence items, after the same merging.
- **Merge step (headlines with the same words in any order are identical here; counting only; A2's `republished_of` links are not changed):** within one story's items, a union-find over the counted owner groups joins (1) the counted groups of any two kept items whose **normalised headlines are identical** (case, whitespace, quote style and punctuation ignored; whatever the excerpts say), since two outlets that each wrote their own excerpt under one headline are copies, and (2) an item's counted group with the wire it **explicitly credits**, so a credited copy that was linked through an unrelated wire item to another agency is still one place with its wire. The unions are built from all kept items, discovery and evidence, and both counts use the same components. The step only merges: every count is at most the plain distinct-group count and at least 1 whenever that is. The same counts serve fact labels (§7.6), over the items that state the fact.
- **Agency copies in article pages** (A4, `rules/copies.py`, `grouping.yaml` `agency_copies`; merge-only like the step above, so a count can only fall). From the article pages A4 already downloads for a story's evidence picks: (1) an agency credit for the whole report, in a dateline (`PARIS (AFP) -`), a byline line or a closing credit line, joins the item's counted group with that agency's owner group (several agencies credited: only the one most named in the story, so agencies never merge through an outlet citing both); "told Reuters", "Reuters reported" or a photo credit inside an outlet's own text is not a credit; (2) two items whose pages have at least 100 words and share at least half of the shorter page's 8-word sequences are joined. A page that could not be downloaded (paywalled, robots.txt, error) or an excerpt is not compared: counting stays as before. Fact labels (§7.6) and A8's headline-number check count with the same evidence.
- **Wire credit lines** are an extendable list in `config/grouping.yaml` (`wire_credits`); besides `(Reuters)`, `— AP` and `AFP` it includes `(AP)`, `– AP` and `- AP`. More entries only make counting stricter.
- **Copy of a discovery item** (clarification; keeps the bar strict): an evidence item that republishes a discovery item (e.g. a company blog post) counts for the discovery owner group in `places_found` only. It adds nothing to `independent_count` and does not count for its publisher either, since discovery sources never confirm (FR-SRC-02). A wire credit may name only an owner group with evidence sources (checked when `grouping.yaml` loads).

### 7.3 Grouping (`grouping.py`)
- Embedding similarity on `headline + excerpt`, within a 48-hour window.
- ≥ 0.80 and ≥ 1 shared key entity → same story.
- 0.65 ≤ similarity < 0.80, or ≥ 0.80 without a shared key entity → uncertain by the baseline rule. Below 0.65 the items are different stories.
- Items published more than `window_hours` apart are never linked. Baseline clusters are connected components of "same story" links. A cluster spanning more than `max_span_hours` is split at its largest time gap, repeatedly (ties: the earliest gap).
- [A3 headline corroboration](blocks/a3-grouper.md) applies only within the embedding band from 0.65 inclusive to 0.80 exclusive and requires at least 20 kept items. It requires an IDF-weighted headline cosine of at least 0.50 before rounding, a shared named entity other than a place, publication within 24 hours, the same reaction class, and no detectable conflict between names, figures, or outcomes in the headlines. Document frequency uses both headlines and excerpts from all kept items in the run. The cutoff was measured on one saved day.
- A corroborated pair can join two clusters only if every cross-cluster pair has a direct baseline match or corroboration and the combined span fits. Remaining uncertain items stay separate. The `group_confirm` AI job is deferred after launch.
- Thresholds in `config/grouping.yaml`.

### 7.4 Numbers (`numbers.py`)
- Parses: digits with separators (`1,200`, `1.2`), magnitude words (thousand, million, billion, trillion; `k`, `m`, `bn`, `tn`), currencies (`$`, `US$`, `€`, `£`, `₹`, codes), percentages, ranges (`8–10`).
- Normalises to `(value: float, unit: str)`.
- **Equality:** equal if the same after rounding to the coarser stated precision (`1.2 billion` = `1,203,000,000`; `1.2 billion` ≠ `1.3 billion`).
- Property-tested with `hypothesis` (round-trip and equality symmetry).
- Each figure keeps the precision it was written with (`1.2 billion` is exact to 10^8, `1,203,000,000` to 1); Indian digit grouping (`1,00,000`), `lakh`/`crore`, percentages (`%`, percent, per cent; percentage points and basis points are separate units), ranges and qualifiers (about, over, up to, `5,000+`) are parsed. Different units are never compared: no currency conversion.
- `compare` answers `agree`, `differ` or `unknown`. `unknown` (different units, a bound or range against a plain figure that it does not contradict) never confirms a fact and never counts as differing figures: only `agree` gives `confirmed`, only `differ` gives `figures_differ` (§7.6). Two ranges agree only if both ends are equal.

### 7.5 Entities (`entities.py`)
- spaCy entities (PERSON, ORG, PRODUCT, GPE, EVENT, WORK_OF_ART) + capitalised tokens not in a stop list.
- Matching is case-insensitive and ignores possessives and punctuation; an alias map (`config/aliases.yaml`) handles known variants (e.g. "AWS" = "Amazon Web Services"). All-capital aliases (`US`) match case-sensitively when looking for a mention in text, so "us" is not the United States.
- Capitalised tokens are taken as runs of capitalised words (one entity per run, e.g. "Tata Motors"), cut at punctuation and at the `stop_words` of `config/aliases.yaml`.

### 7.6 Facts and labels
- `confirmed`: ≥ 2 independent evidence items each contain the fact (entity match + normalised-number equality where a number exists).
- `figures_differ`: ≥ 2 independent evidence items give the same fact (same entities, same unit) with unequal values.
- `claim`: otherwise; `claimed_by` = the outlet or, if the source attributes it (e.g. "the company said"), the attributed party.
- **Strict readings** (`rules/facts.py`; each only ever turns a Confirmed into a Claim, so the bar stays strict; confirmed by the owner on 2026-12-05): an item "contains the fact" when **one** of its quotes mentions every fact entity and contains an `agree` figure for the fact's `number` and for every figure in the fact's text (entities in one quote and the figure in another do not count); every figure the rules cannot read in the fact (a number word such as "two million", an ordinal or a multiplier) must also appear whole, as written, in that same quote; a fact no evidence item contains is discarded, as is a fact whose `number` holds no figure the rules can read when nothing else in it needs matching. The fact stays a `claim` when it has no entities (nothing to match), when it is attributed (one side's statement, FR-BAR-06, however many outlets repeat it), when its number cannot be parsed, when, with or without a `number`, its text or any matched evidence quote holds a number `numbers.py` does not read (a number word such as "two million", an ordinal or multiplier, matched by stem and suffix, such as "second", "eleventh", "hundredth", "doubling", "quintuple", "tenfold" or "half", or digits such as "1,5" or "GPT-5"; figures it parses, such as "7bn" or "7 billion", are fine; a number word right after a digit is read only when it is a scale word, so "Atlas 2 doubled" still keeps a Claim), when the confirming items' figures do not all agree with each other, or when some item's figure `differ`s or is unclear (several disagreeing figures) without making a `figures_differ` pair. `figures_differ` needs two plain figures (not ranges or bounds, which `values` cannot hold) from two independent evidence owner groups; its `value` is null and every plain figure is kept in `values`. Independence is §7.2's (`independent_count` of the items); `claimed_by` without an attribution is the earliest containing item's outlet. A `claim`'s `source_item_ids` are the items whose quotes state the fact, and no others: an item whose quote does not state it, or whose figures conflict with it, is left out. **Known gap:** rules detect only conflicting figures; a non-numeric contradiction (e.g. "Wednesday" against "Friday") is not detected.

- **Stricter readings, review audit 2026-12-07** (`rules/facts.py`; each only ever turns a Confirmed into a Claim or a discard): (1) a quote states a fact only if it supports the statement itself: every content word of the fact text (not an entity name, function word, figure or unit word) occurs in it by stem, and each figure of the fact text is, in the quote, in a clause that holds the fact's words around that figure, so a quote about another predicate with the same figure does not count (a paraphrase with other words is weaker, never stronger); the words of an attribution (`says`, `said`, `according to`, `announced`, ...) are not content words; (2) a stating quote that carries an attribution itself (`says`, `said`, `according to`, `told`, `announced`, ...) keeps the fact a Claim even when `attributed_to` is empty; (3) every figure of the fact text is compared across the stating sources, not only `number`; (4) a fraction (`1/2`, `1 / 2`, `½`) is one unread quantity, never two integers. `a4_verifier.run` has no way to pass proposals around `ctx.no_ai`.

- **Match-back** (FR-BAR-07, `rules/matchback.py`, used by A4): a quote is found only if it is whole in the text of the source it names, after normalising whitespace and typographic quotes. A quote must not start or end in the middle of a word or a figure (`.`, `,`, `-`, `/`, `:` join digits), so "40 billion" does not match inside "140 billion" and "5 billion" not inside "0.5 billion". A quote must not start or end inside a figure the number rules read, so it cannot clip a currency prefix, a sign, a magnitude or a range: "5" does not match in "$5" or "5%", and "7 million" does not match in "5-7 million". Every capitalised name in the fact's own text (`capitalised_names`, aliases count) must be mentioned in each quote that states the fact (a quote missing one does not state it), whatever the AI's `entities` list says, or the fact is discarded. A name found only in a quote that does not state the fact does not count. Its figures, number words included, are held to the same quotes by §7.6's rule above.

### 7.7 Scoring (`scoring.py`)
The score is `w1·independent_count + w2·places_found + w3·recency + w4·update_of_important + w5·confirmed_facts + w6·coverage − w7·soft_news`, floored at zero, with recency = `exp(−hours_since_first_seen / recency_hours)`. `soft_news` is 1 when a strict majority of the candidate's evidence items match a configured soft-news URL path segment or headline pattern. Coverage counts distinct evidence owner groups across the candidate's A3 doubtful group, or the candidate alone if ungrouped, up to `coverage_cap`. Discovery contributes to `places_found` among the score inputs. All weights and ranking rules live in `config/sections.yaml`. Ties go to earlier `first_seen`, then candidate ID.

A6 uses A4's existing Print and Forming decisions. Within a doubtful group the highest-scored Print candidates are eligible up to `max_per_topic` (1). An actually displayed Print story blocks Forming cards from that group. Otherwise the same group cap applies to Forming. Trending and Forming fill available slots from non-soft stories first, then soft stories. Sections use score order. When no section keyword or tech topic matches and all evidence comes from general, wire, or business outlets, source hints can select only World News or Industry & Policy.

### 7.8 Headlines (`headlines.py`) — FR-CNT-02/03
A headline passes only if **all** hold:
1. 6–14 words and ≤ 90 characters
2. No `?` or `!`
3. No word from `config/banned_words.yaml` (loaded and hype words: shocking, stunning, game-changing, revolutionary, insane, destroys, slams, epic, mind-blowing, you won't believe, …)
4. Every entity and number appears in the story's evidence text
5. Every number in it corresponds to a `confirmed` fact. **Owner decision 2026-12-06 (plain fallback only):** when the AI is off and no facts were extracted for the story, a fallback headline's number also passes if two independent evidence owner groups (counted as A4 counts them: a copy counts for its original, a wire credit for the wire) both state the same figure (same value, unit, currency, scale and qualifier, `numbers.py`) for the same thing: the same noun right after it ("80 killed") or the same nearest word before it ("death toll ... 312"), and for a year the same event word and a shared name ("Schumer ... retire ... 2028"). Every number of the headline must pass, number words and ordinals included; any item that gives another figure for the same thing (or a bound such as "more than 80" against an exact one) rejects it; when unclear, it rejects. With facts present or extraction run, check 5 is unchanged, and bullets and the brief keep the confirmed-fact rule. AI-written drafts never use this path.
6. If it states a `claim`, it contains an attribution (`says`, `said`, `claims`, `according to`) with the claimant named
7. Starts with a concrete subject (not "This", "Here's", "Why", "How", "What", nor an unresolved pronoun such as "It", "They", "He", "She"; the list is in `banned_words.yaml`)

**Strict readings** (`rules/headlines.py`; each only ever rejects a headline): a name is a run of capitalised words (plus any names the caller passes, e.g. spaCy entities) and must be mentioned in the evidence text; a number is any figure `numbers.py` reads, any number word (`two`, `first`, `half`) and any bare digit token it cannot read, and must agree with a figure in the evidence (check 4) and in a confirmed fact (check 5), so number words, digit ordinals (`5th`) and unread digits never pass check 5; a figure must also measure the same thing as the confirmed fact's figure (the noun after it, or the nearest word before it) with the same qualifier, so "more than 312" never matches an exact 312; tokens mixing letters and digits (`GPT-5`) are names (check 4 only). A headline *states* a `claim` fact when it mentions every entity of the fact and has an agreeing figure for every figure in it (a fact with neither: every word of four letters or more); a headline also states a claim when it holds the claim's key words or figures without naming the claimant; then check 6 needs an attribution word with the claimant as the speaker, right beside it (before `says`, `said`, `claims`, or after one that follows a comma or dash, or after `according to`; within three words, with no other name between). Check 6 cannot fire when there are no facts.

### 7.9 Text limits (`text_limits.py`)
AI-written stories have 1 to 3 bullets, each one sentence of ≤ 140 characters. Standard drafts target 3 bullets, capped by the fact count. At or below the configured few-facts threshold, A7 requests up to that cap and uses the short What maximum with a configurable minimum. Standard What is 60–120 words. Why is 40–90 words when a fact states a reason. Ladder short briefs follow §4.5. A8 uses configured lower bullet and What minima after trimming. Retained sentences pass all applicable rules, and trimmed copy requires independent review. A7 uses the fixed source reason “Evidence report” within the 100-character limit. Sentence count uses a simple, tested sentence splitter. A bullet is rejected when an abbreviation such as "U.S." is followed by a capital letter, because it may hide a second sentence. A brief with no Why (the plain fallback's) is checked as a short brief (30–60 words).

**Plain fallback (owner decision 2026-12-06):** with a passing headline and at least one evidence source, keep the story with its evidence links and 0 to 3 passing bullets. The fallback's bullets are verbatim sentences of the evidence text, never a fact's own text (§7.6 facts are AI-written). Article text is read by paragraph: a line break is a hard sentence boundary, and a paragraph with no closing `.`, `!` or `?` (heading, caption, byline) gives no sentence. Only the first `bullets.eligible_sentences` (12, `limits.yaml`) sentences of an article are eligible, earliest first; a sentence is skipped if it has unbalanced quotes or brackets, a site notice or a staff-bio mark (`banned_words.yaml`), or does not share at least two key words with the event hint and the evidence headlines (outlet names left out), one of them a name when the headlines have names. The brief follows the same rules.

---

## 8. Configuration files

All validated by Pydantic at start; an invalid config fails the run immediately with a clear message.

Models and loader: `pipeline/config.py`. Each file is read with PyYAML's safe loader (duplicate keys rejected first) and validated by a strict model: no type coercion, unknown keys rejected, values range-checked. Times are quoted `"HH:MM"` strings (YAML reads an unquoted `06:30` as a number). Any problem raises `ConfigError` naming the file and the field; `load_config()` reports every invalid file at once and then checks that files agree (step budgets + margin fit the build window; the short-brief rank is within the section cap).

| File | Key contents |
|---|---|
| `schedule.yaml` | `timezone: Asia/Kolkata`; `builds_per_day: 1` for quota validation; `editions: {daily: {start: "06:30", cutoff: "07:45", release: "08:00"}}`; the daily slot uses `kind = weekly` on Sunday. `steward: {day: sun, time: "09:00"}`; `watchdog_offset_min: -15`; `retention_days: 7` |
| `sections.yaml` | ordered sections with titles and rule keywords (Tech vs Industry and the others, A6); `trending_size: 5`; `section_cap: 8`; `forming_cap: 5`; `important_top_n: 3`; scoring weights and `recency_hours: 24` (§7.7) |
| `providers.yaml` | providers (base URL, secret names, `resets_at`, `edition_share`, `timeout_s`, `max_response_bytes`); models (provider name, maker, `limit_kind`, per-model limits); chains per job and circuit breaker settings (§6.4–6.5). Limits were measured by the owner on 2026-12-05 (RUNBOOK §3, T-M0-08) |
| `budget.yaml` | step timings and margin (§5.2); fallback start; exact and batching edition caps; per-job estimates; the weekly Steward's use (`steward_weekly`); ladder settings; paragraph and fact caps; paragraph-dedupe, near-duplicate and batching switches (§6.6–6.8) |
| `grouping.yaml` | similarity thresholds, time window, max cluster span, optional doubtful-match headline threshold, window and minimum kept-item count (A3); republished-copy similarity and wire credit lines with their owner groups (§7.2; each owner group must be in `seed_sources.yaml`); agency names, credit zones and the same-text threshold for copies found in article pages (§7.2; every wire credit owner group must be listed); Story Memory match (A5) |
| `models.yaml` | local models (§1.1): embedding model, its pinned revision, vector size, batch size and rounding; spaCy model and version; entity labels; PyTorch threads and seed |
| `exclusions.yaml` | URL patterns, labels, listicle patterns, clickbait phrases; `unsure_batch_size: 25` (items per `gate_unsure` call, at most 25); `max_unsure_per_run: 100` (unsure items sent per run, the rest dropped as `unsure_over_cap`) |
| `banned_words.yaml` | headline banned list; vague openers (§7.8 rule 7); site notices, staff-bio phrases and roles that the plain fallback never prints (§7.9) |
| `aliases.yaml` | entity alias map; stop words for capitalised-token entities (§7.5) |
| `limits.yaml` | text limits, including few-fact and trim settings (PRD §7) |
| `seed_sources.yaml` | starting registry (PF §14); optional per seed: `feed_hint` (a hand-checked feed address the Steward tries first), `enabled: false` with `disabled_reason` (kept in the file, left out of the registry) |
| `stores.yaml` | store size bounds (§10.2): `registry_min_sources: 10`, `edition_max_bytes: 2000000`; pending Forming limits (§4.7) |
| `steward.yaml` | Source Steward feed discovery and registry checks: `feed_paths` tried after the homepage's feed links (`/feed`, `/rss`, `/feeds/all`, `/.rss`), `recent_days: 7` and `min_recent_items: 1` for a working feed, `max_feed_candidates: 8`, `max_evidence_shrink: 0.2` (FR-STW-03), `registry_max_age_days: 7` (a build re-runs setup if the registry is older or lacks an enabled seed ID) |
| `fetch.yaml` | user agent, per-domain rate (default 1 request / 2 s), timeouts (10 s connect, 20 s read per chunk, 45 s for a whole fetch), max response 5 MB, max feed items 300, max redirects 5, parallel sources 12, A1's window (2 h overlap, 24 h on a first run), api/page limits and the fail streak at which a source is no longer read (6), tracking parameters |

---

## 9. Workflows and trigger

### 9.1 `build.yml`
- **Triggers:** `workflow_dispatch` (input `edition`, `resume: bool`, `dry_run: bool`); `schedule` at `15 1 * * *` (backup).
- **Concurrency:** `group: build-${{ edition }}`, `cancel-in-progress: false`.
- **Security notes (SEC-01, SEC-04, SEC-05):**
  - `build.yml` triggers only on `schedule` and `workflow_dispatch`: never on `pull_request`, `pull_request_target` or `push`.
  - The job declares `environment: production`. Provider and deploy secrets live only in that environment, and its deployment rule allows only `main`.
  - The job checks out `main` for code and nothing else. The `data` branch is read and written as store content and never run.
  - Dispatch inputs are never interpolated into `run:`. They reach the shell through `env:` and are validated first: an edition key must match `^[0-9]{4}-[0-9]{2}-[0-9]{2}-(daily|weekly)$`, parse as a calendar date and use `weekly` only on Sunday; `resume`, `dry_run` and `no_ai` must be `true` or `false`.
  - `contents: write` is granted only to the job that writes `data`, and that grant is listed in `ALLOWED_WRITE` in `.github/scripts/check_workflows.py` when the workflow is added.
- **Permissions:** `contents: write` (only where `data` is written, see above), `actions: read` (checkpoints).
- **Timeout:** 75 minutes. The build uses the 7:45 AM IST cutoff even when a backup starts it late.
- **Steps:** checkout `main` → checkout `data` into `./data` (store content only) → set up uv + Python (cached) → restore model caches (embedding, spaCy) → `python -m pipeline build --edition <key>` (exits 0 early if already staged) → `python -m pipeline publish --edition <key>` → commit `data` (`edition <key>`) → push.
- An edition key derived from a schedule event is computed in IST from the event time.
- **Checkpoints (SEC-06):** the repository is public, and any signed-in GitHub user can download workflow artifacts during retention. So a `ckpt-<key>-<step>` artifact (1-day retention) holds only small state: IDs, scores, labels, hashes and bounded excerpts, never full article text.
  - **Bulky article text** (A4 input) is not in artifacts. On a resume it is **re-fetched** under §12 and its hash is checked against the one in the checkpoint. If the page has changed or gone, the affected step and the steps after it run again, using the excerpt fallback (FR-SRC-09) when needed.
  - **Trade-off:** re-fetching costs build minutes and a page may have changed. The alternative is the GitHub Actions **cache** (`actions/cache`, key `articles-<key>-<step>`), which has no public download link and avoids the re-fetch. It is not used by default because a pull-request run, including one from a fork, can restore caches saved on the base branch, so anyone who can open a PR could read the text. Adopt it only if resume time proves too costly, and only with the owner's approval (SEC-05).
  - Links: [artifact downloads](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts) · [cache access](https://docs.github.com/en/actions/reference/workflows-and-actions/dependency-caching)

- **First live version (2026-12-06):** the first `build.yml` follows `docs/blocks/orchestrator.md` and `publisher.md` ("First live version"): no checkpoints or resume, `--no-ai` only, schedule at 00:47, 01:17 and 02:17 UTC behind the repository variable `PUBLISH_ENABLED`, a `dry_run` input (default true) that deploys only to the Cloudflare preview branch, and separate jobs so only the one that pushes `data` has `contents: write` and only the mirror job has `pages: write` and `id-token: write`.

### 9.2 `watchdog.yml`
- **Triggers:** Worker dispatch at 7:45 and 8:15 AM IST, manual dispatch with optional `edition` and `post_release`, and a late backup check at `0 3 * * *` UTC. Runs from `main` when `PUBLISH_ENABLED` is `true`.
- **Permissions:** `contents: read` for the staged archive and `actions: write` for repair dispatches using `GITHUB_TOKEN`. Its concurrency group is `watchdog`.
- `python -m pipeline watchdog [--edition KEY] [--post-release]` checks the index and edition on `data` and both public hosts. Before release it waits for an active build, with rechecks until release. If idle, it requests one rebuild for a missing or invalid staged edition or one redeploy for a site serving a missing or different copy. Actions run names identify repair attempts per edition.
- After release an unhealthy edition fails the workflow even if it requests an available repair. The delayed status deployment and on-time Run Log entry are pending.

### 9.3 `steward.yml`
- **Triggers:** `workflow_dispatch` (input `mode: weekly|setup`), `schedule` `45 3 * * 0` (backup).
- **Timeout:** 60 minutes. **Permissions:** `contents: write` only where the registry is written. Use the `production` environment when calling providers.

### 9.4 `backup.yml`
- **Triggers:** Worker dispatch Sunday at `15 4 * * SUN` UTC (Cloudflare numbers weekdays from 1) with `dry_run: false`, GitHub backup schedule at `45 4 * * 0`, and manual dispatch with `dry_run` defaulting to true.
- `python -m pipeline.backup` archives the full `data` tree. A real run creates or reuses the `snapshot-YYYY-MM-DD` pre-release with `data.tar.gz` and verifies the tree by downloading that asset. Only then does it delete snapshot releases beyond the newest four and replace `data` with a parentless commit of the same tree. The push uses `--force-with-lease` against the snapshot's commit.
- The snapshot job alone has `contents: write`. Backup shares `data-branch` with the build and other store writers. The restore command verifies the archived tree and appends a commit containing it (RUNBOOK §5.6).

### 9.5 `ci.yml`
- **Triggers:** push and pull request.
- Jobs: Python lint + types + tests (with coverage gate, §15.5); site lint + type check + unit tests + build + Playwright (end-to-end, accessibility, layout) against fixture editions; Worker type check.
- **No secrets** available to pull-request runs.
- `secret-scan.yml` (the leak guard, also on push and pull request, no secrets) runs gitleaks over the full history, using a pinned release verified against its SHA-256, and `.github/scripts/check_workflows.py` (workflow rules: explicit permissions, no `pull_request_target`, SHA-pinned actions, no secrets or event data in shell commands). `ci` and `secret-scan` are the required checks on `main` (ruleset: pull requests only, branch up to date).

### 9.6 `site.yml`
- **Trigger:** push to `main` touching `site/**`.
- Builds the site and deploys it with the editions in `archive/index.json` to both hosts. Withheld or never-released editions stay on `data` and are never deployed.

### 9.7 Trigger Worker
- `0,30 1 * * *` and `0 2 * * *` dispatch `build.yml` at 6:30, 7:00 and 7:30 AM IST with `edition`, `dry_run: false` and `timer: true`. A staged day exits early.
- `15,45 2 * * *` dispatches `watchdog.yml` with `edition` and `post_release` at 7:45 and 8:15 AM IST. The latter check sets `post_release: true`.
- `15 4 * * SUN` dispatches `backup.yml` with `dry_run: false` on Sunday at 9:45 AM IST. The Worker rejects unknown crons. Four expressions fit within the five-expression limit.
- The Worker is the primary timer. GitHub's schedules can run late and scheduled workflows can be disabled after 60 days of repository inactivity. A disabled workflow also rejects Worker dispatches (RUNBOOK §5.7).
- Computes the edition key in IST. Sends `POST /repos/{owner}/{repo}/actions/workflows/{file}/dispatches` with `{ref: "main", inputs}`.
- Secret: `GH_DISPATCH_TOKEN`. Retries a failed dispatch twice (2 s, 8 s). Logs outcome (no token in logs).

### 9.8 `smoke.yml`
- **Trigger:** `workflow_dispatch` only (input `stage`: `providers`, `chains`, `collect` or `all`). Never on push, pull request or schedule.
- **Permissions:** `contents: read` only. **Environment:** `production` (provider secrets: `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `CF_AI_TOKEN`, `CF_ACCOUNT_ID`, given to the one step that runs the smoke test). **Concurrency:** group `smoke`, no cancel. **Timeout:** 30 minutes.
- The stage input reaches the shell through `env:` and is checked against `^(providers|chains|collect|all)$` before use (SEC-05). Writes nothing to the repository: the reports are the artifact `smoke-reports` (1-day retention, SEC-06: IDs, URLs, titles, counts, timings, error class names, AI text from synthetic fixtures only). See RUNBOOK §6.5.

---

## 10. Stores

### 10.1 Access
All reads and writes go through `pipeline/stores/`. No other module touches `./data` directly.

### 10.2 Write protocol (FR-BAK-01)
1. Serialise to `<file>.new`
2. Re-read and validate against the schema; check size is within expected bounds
3. Rename current → `<file>.lkg`; rename `.new` → current
4. Validation failure → delete `.new`, keep current, raise `ValidationError`

### 10.3 Retention
Save Story Memory, the edition archive and pending Forming evidence on `data` every day, including withheld days. Keep a withheld edition or build outcome at `archive/withheld/<key>.json` and leave it out of the public index and deploy folder. Update stores with the data the run produced. If a build fails after A1, the run still commits the stores it has (pending evidence, Story Memory changes and the Run Log with the withheld outcome) to `data`, but publishes nothing.

At commit time remove editions, logs and memory stories older than 7 days (by `release_at` / `updated`). Expire pending evidence at 7 days from `first_seen`, including when restoring a backup.

### 10.4 Recovery (FR-BAK-04)
On build start, use a valid store or recover it from `.lkg` or the latest snapshot release asset. If Story Memory still needs recovery, rebuild it from original story entries in the edition archives, including any validated withheld editions and skipping weekly recap copies. If the Quota Ledger still needs recovery, rebuild it empty and apply the conservative run allowance (§6.5). Every recovery is logged as `warn`.

---

## 11. Reader site

### 11.1 Build output
`site/dist/` = `index.html`, one hashed JS bundle, a small external `theme.js` head script, one hashed CSS file, fonts, `_headers`. Public editions and the public index are copied from the `archive/` store at deploy as `/data/…`. The manifest and service worker are deferred after launch.

**Relative paths everywhere.** The main host serves the site at the root (`https://<project>.pages.dev/`), but the GitHub Pages mirror serves it under a path (`https://t-rexbytes.github.io/SinceWhen/`). So Vite uses `base: './'`, and every asset, data file, manifest and service-worker URL is relative (`data/index.json`, not `/data/index.json`). An end-to-end test runs the built site under a sub-path to prove it.

### 11.2 Routes (hash-based, TH §6.1)
`#/` · `#/story/<id>` · `#/editions` · `#/edition/<key>` · `#/about` · `#/legal`. Unknown routes → front page. The document title is set per route.

### 11.3 Data loading and time gating (AR §11.2)
1. `HEAD data/index.json` (relative) with `cache: no-store` → read the `Date` header as server time. If it's missing, use the device clock.
2. `GET data/index.json` → pick the newest edition with `release_at ≤ server time`.
3. `GET data/editions/<key>.json` (cacheable for 5 minutes: a takedown rewrites it).
4. `GET data/status.json` → delayed message if `state = delayed`.
5. While the page stays open, re-check at the next `release_at` and swap the edition in place (no reload, no animation).

### 11.4 Device storage (FR-PREF-01..05)
- Stored in **`localStorage`** (on the device only; never sent to any server), and only after the reader agrees. The Privacy Policy describes this as "stored on your device".
- `sw.prefs` = `{v: 1, hidden: ReaderSection[], theme: "device"|"light"|"dark"}`. A valid record indicates consent. `ReaderSection` includes the edition section IDs plus `trending` and `forming`.
- Unreadable or invalid values fall back to defaults. Without consent, changes and a "No" answer last for the current page view.
- Turning off **Remember my choices on this device** removes the record. **Clear my data** also restores the current defaults.
- T-M4-04 adds `lastVisit` and `read`. `read` keeps only IDs present in the last 7 days (pruned on load; ≤ 700 entries).

### 11.5 Style enforcement (FR-SITE-07)
Stylelint rules fail the build on: any `border-radius` other than `0`; `box-shadow`; `text-shadow`; `filter`; `backdrop-filter`; any gradient; any `@import` (CSS files are imported from TypeScript through Vite, which also rules out remote imports); URLs with a scheme (including `data:`) or protocol-relative URLs; images in CSS (`url()`/`image-set()` outside `@font-face`); colours not defined as tokens in `tokens.css`.

### 11.6 Performance budgets (NFR-06)
| Budget | Limit |
|---|---|
| JavaScript (gzip) | ≤ 35 KB |
| CSS (gzip) | ≤ 15 KB |
| Fonts (WOFF2, all shipped files in total; owner's decision, T-M3-01) | ≤ 200 KB (200,000 bytes), checked by `site/tests/styles/fonts.test.ts` |
| Edition JSON (gzip) | ≤ 120 KB |
| Largest Contentful Paint | ≤ 2.0 s (mobile, slow 4G, mid-range phone profile) |
| Cumulative Layout Shift | ≤ 0.05 |
| Total Blocking Time | ≤ 100 ms |

Checked in CI with Playwright performance traces on the fixture edition.

### 11.7 Headers (`_headers` on the main host)
- `Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'`
- `Strict-Transport-Security: max-age=31536000`
- `X-Content-Type-Options: nosniff` · `Referrer-Policy: no-referrer` · `Permissions-Policy: interest-cohort=()`
- `/data/index.json`, `/data/status.json`: `Cache-Control: max-age=30` (main host; the mirror uses GitHub Pages' default caching)
- `/data/editions/*`: `Cache-Control: max-age=300`, so a story taken down leaves readers' browsers within minutes
- Hashed assets, fonts: `Cache-Control: public, max-age=604800, immutable`

The mirror host can't set headers, so the built `index.html` also carries the CSP as a `<meta>` tag. Browsers enforce `frame-ancestors` only from an HTTP header, so that directive applies on the main host. Vite omits the meta policy in dev for stylesheet hot reload.

### 11.8 Offline (FR-SITE-06, deferred after launch)
A hand-written service worker caches the app shell on install, and caches each edition and the index when they're fetched. Offline: serve the last cached index and edition, with the offline message (TH §11).

---

## 12. Fetching and untrusted input
- HTTPS only; redirects to non-HTTPS refused; at most 5 redirects.
- Response cap 5 MB; feed items cap 300; timeouts from `fetch.yaml`: connect, read (per chunk) and `total_s`, a wall-clock limit on one whole fetch (all redirect hops and the body, rate-limit waits excluded) so a server that drips bytes cannot hold a connection open.
- XML parsed only after `defusedxml` rejects DTDs and entity declarations.
- Links kept only if `http(s)`; tracking parameters (`utm_*`, `fbclid`, `gclid`, …) removed.
- robots.txt is fetched and cached per domain per run; disallowed article pages are never fetched (FR-LEG-06).
  A missing robots.txt (404 and other 4xx except 401/403/429) allows everything; an unreachable or forbidden one disallows everything for that host. Rules follow RFC 9309 (wildcards, `$`, longest match, our product token before `*`).
- Local host names (`localhost`, `*.local`, `*.internal`, single-label names) and non-public IP literals are refused. Before each request, including redirects, the fetcher resolves the host and rejects the entire result if any address is non-public, multicast, reserved or IPv4-mapped IPv6. A lookup failure is a source fetch error. DNS rebinding between this check and HTTPX's connection remains possible.
- Implemented in `pipeline/fetch.py` (`SafeFetcher`, `normalise_url`, `parse_feed`).
- User agent: `SinceWhenBot/1.0 (+<site>/#/about)`.
- All text is treated as plain text; the site inserts it with `textContent`, never `innerHTML`.

---

## 13. Observability
- Run Log per edition (§4.7) on the `data` branch.
- The footer and About page show `stats` from the edition.
- Default GitHub failure emails are the only alerts in V1.

---

## 14. Security checklist

| ID | Check |
|---|---|
| SEC-01 | Workflow secrets exist only in the GitHub environment `production`, restricted to `main` (`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `CF_API_TOKEN`, `CF_AI_TOKEN`, `CF_ACCOUNT_ID`), never at repository level. The trigger uses the Worker secret `GH_DISPATCH_TOKEN`. GitHub supplies `GITHUB_TOKEN` for workflow operations |
| SEC-02 | `GH_DISPATCH_TOKEN` is fine-grained: this repo only, *Actions: write* only |
| SEC-03 | `CF_API_TOKEN` allows Pages deploys only; `CF_AI_TOKEN` allows Workers AI only |
| SEC-04 | Workflows use least-privilege `permissions:`; third-party actions pinned to a full commit SHA. The site and Wrangler installs in `build.yml` use `npm ci --ignore-scripts` without secrets. The Cloudflare deploy step runs the installed Wrangler binary |
| SEC-05 | Pull-request runs from forks get no secrets and can't write to `data` |
| SEC-06 | Logs and public checkpoint artifacts exclude secrets, prompts and full article text (§9.1). Build and redeploy summaries and returned failure messages are scrubbed for credentials in every mode |
| SEC-07 | Site CSP and headers as §11.7; no `innerHTML` with external text (lint rule) |
| SEC-08 | Feed and page input handled per §12 |
| SEC-09 | AI prompts wrap source text as data and ignore instructions inside it (§6.2) |
| SEC-10 | Dependencies scanned by GitHub's dependency alerts; lock files committed |

---

## 15. Testing

### 15.1 Layers
| Layer | Covers | Tooling |
|---|---|---|
| Unit | Every rule function; schema validation; router; ledger | pytest, hypothesis |
| Agent | Each agent on recorded fixtures, AI mocked | pytest |
| Pipeline | Full build offline from fixtures → edition; assertions on every BAR and CNT requirement | pytest |
| Sequence | 3 consecutive fixture editions → continuity (FR-CON) | pytest |
| Failure | Forced failures for every PF §12 row (FR-PUB, FR-BAK, FR-AI-04) | pytest |
| Site unit | Time gating, prefs, renderers | Vitest |
| Site end-to-end | Every TH page at 375, 768, 1280 px in both themes; accessibility (axe) with zero violations; style rules; performance budgets | Playwright |
| Worker | Cron → dispatch mapping, edition key computation | Vitest |

### 15.2 Modes (CLI)
- `python -m pipeline build --edition <key> --dry-run` → publishes to a test folder, not the live hosts
- `--no-ai` → plain fallback everywhere (M1)
- `--fixtures <dir>` → offline, reads recorded sources
- `python -m pipeline replay --edition <key>` → rebuilds from saved checkpoints, re-fetching article text when required (§9.1)
- `python -m pipeline record --sources <ids>` → records live feeds and articles into `fixtures/` (manual use only); **excerpts only (copyright)**, because the repository is public: it uses `SafeFetcher` (robots.txt, rate limit, size cap), finds each feed from the homepage (or `--feed-url id=url`), and keeps the newest `record.max_items` entries (default 5; `--max-items` can only lower it) with their title, link, id, dates, author and categories and a plain-text description of at most `record.summary_chars` characters (280), never `content:encoded`, Atom `<content>` or `<media:...>` bodies; each of `--articles` pages becomes a minimal document of its title, first `<h1>` and at most two paragraphs (400 characters in all). The limits are in `config/fetch.yaml` (`record:`) and capped by the config schema. It blanks credential-like URL parameters, refuses any file that still looks like a secret, and writes `fixtures/recorded.json` (source, URL, time, and skipped sources with reasons). `kind: page` sources are not recorded yet.

### 15.3 Fixtures
- Recorded third-party content is **excerpts only (copyright)**: `fixtures/feeds/*.xml` hold at most 5 entries with descriptions of at most 280 characters and no full text, `fixtures/articles/*.html` hold a title, a heading and two short paragraphs. `pipeline.record.excerpt_recorded_file` reduces any recorded file to that form, and a test fails when a fixture holds more.
- `fixtures/feeds/`, `fixtures/articles/`, `fixtures/ai/<job>/` (recorded or hand-written AI responses), `fixtures/editions/`, `fixtures/stores/empty/` (the empty stores a fresh `data` branch starts with, laid out as on that branch), `fixtures/schemas/` (one valid sample of every §4 shape, used by the schema round-trip tests), `fixtures/rules/` (rule cases, e.g. `exclusions.json`: one case per entry in `config/exclusions.yaml` plus near misses).
- Dedicated bar fixtures: one per FR-BAR case (1 place; 2 places without evidence; same owner twice; wire copy; differing figures; single-source claim; hallucinated fact).

### 15.4 AI mocking
A `FakeProvider` returns fixture responses by job and input hash; it can simulate 429s, 5xx, timeouts and invalid JSON to test chains and the ladder.

### 15.5 Coverage gates (CI fails below)
| Area | Line coverage |
|---|---|
| `pipeline/rules/` | ≥ 95% |
| `pipeline/agents/`, `orchestrator.py`, `ai/` | ≥ 80% |
| `site/src/` (unit) | ≥ 80% |

Each row is one gate on the combined line coverage of its paths. `ci.yml` (§9.5) enforces the Python rows with `tests/coverage_gates.py` after `pytest --cov --cov-report=json`, and the site row with Vitest's `coverage.thresholds` (`npm run test:coverage`). A row whose files have no statements yet passes; a row that matches no file fails.

---

## 16. Local development

```
uv sync                                   # install pipeline deps (incl. the spaCy model)
uv run python -m pipeline.local_models download   # once: embedding model into .cache/models/ (network)
uv run pytest                             # all Python tests (the real-model tests skip without the download)
uv run python -m pipeline build --edition 2026-12-04-daily --fixtures fixtures/ --dry-run --no-ai
cd site && npm ci && npm run dev          # site with a fixture edition
npm run test && npm run e2e               # site tests
cd worker/trigger && npm ci && npm test   # worker tests
```

`.env.example` lists the secret names (no values) for running against live providers locally.

The embedding model is pinned (name and revision) in `config/models.yaml`. Nothing downloads it while the pipeline or the tests run: only `python -m pipeline.local_models download` uses the network, and loading is offline from `$SINCEWHEN_MODEL_CACHE` (default `.cache/models/`). CI restores that directory with `actions/cache`, keyed by `models.yaml`, and sets `SINCEWHEN_REQUIRE_MODELS=1` so the tests marked `local_models` fail rather than skip if a model is missing.

---

## 17. Requirement coverage

| PRD group | Implemented in |
|---|---|
| FR-SCH | §9, AR §4 |
| FR-SRC | §4.1–4.2, §7.1–7.2, §12 |
| FR-BAR | §7.2, §7.4–7.6 |
| FR-SEC | §4.6, §7.7, §8 |
| FR-CNT | §6.2, §7.8–7.9 |
| FR-CON | §4.7, §5.2 (A4–A5), §10.3 |
| FR-WK | §4.6–4.7, §10.3, PF §6.9 |
| FR-AI | §6 |
| FR-PUB | §9.1–9.2, §11.3 |
| FR-SITE | §11, `Theme.md` |
| FR-PREF | §11.4 |
| FR-STW | §9.3, AR §9 |
| FR-BAK | §9.4, §10 |
| FR-LEG | §11.2 (`#/legal`), §12, PRD §5.13 |
| NFR-01..10 | §9, §11.6–11.7, §14, §15 |
