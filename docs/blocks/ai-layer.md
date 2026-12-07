# Block: AI layer

| | |
|---|---|
| **Kind** | Shared service |
| **Implements** | FR-AI-01, FR-AI-02, FR-AI-05, FR-AI-06, SEC-09 |
| **Refs** | PF §11 · AR §6, §7 · TRD §6 (§6.7 savings, §6.8 switches) · `PROMPTS.md` |
| **Code** | `pipeline/ai/` |
| **Tasks** | T-M0-08, T-M2-01 … T-M2-05, T-M2-13, T-M2-14, T-M2-18, T-M2-19, T-M2-21 |

## Purpose
One way for every block to call AI: a job name, a prompt, a schema → validated output, with provider chains, rate pacing, quota tracking and fallbacks. It routes each job to the right free pool and keeps the edition inside its share of every pool.

## Interface
```python
result = ctx.ai.run(
    job="write_story",
    vars={...},
    deadline=ctx.step_deadline,
    exclude_providers={"gemini"} | None,
    exclude_makers={"google"} | None,
)
# returns a RunOutcome (validated output model + who served it), or raises QuotaExhausted (NoIndependentReviewer) / ProviderError / DeadlineReached after the whole chain fails
```

## Providers
| Provider | Client | Auth | Notes |
|---|---|---|---|
| Gemini | `providers/gemini.py` | `GEMINI_API_KEY` | Google AI Studio free tier: Flash, two Flash-Lite pools and Gemma 4 31B (`gemma-4-31b-it`, confirmed in Google's Gemini API docs), each its own request-limited pool; resets at midnight `America/Los_Angeles`, after the daily build |
| Groq | `providers/groq.py` | `GROQ_API_KEY` | OpenAI-compatible; each model (gpt-oss-120b, gpt-oss-20b, a Qwen model) is its own token-limited pool; resets 00:00 UTC |
| Workers AI | `providers/workers_ai.py` | `CF_AI_TOKEN` (Workers AI only) + `CF_ACCOUNT_ID` | Backup for the small calls; about 10,000 neurons/day; resets 00:00 UTC |
| OpenRouter | `providers/openrouter.py` | `OPENROUTER_API_KEY` | OpenAI-compatible, `https://openrouter.ai/api/v1`. **`:free` models only** (config rejects any other model id). About 20 requests/minute and 50/day (1,000/day only if the account has bought $10+ of credits). Backup writer or reviewer from a different company |
| Fake | `providers/fake.py` | — | Tests only; simulates 429, 5xx, timeout, invalid JSON |

### Client notes (T-M2-01)
- **One attempt per `complete()`** (`pipeline/ai/base.py`): no retries, backoff or pacing (router, T-M2-03). Clients take an injected `httpx.Client` and their secrets at construction; `pipeline/ai/providers/__init__.py` `build_providers(config, env, http)` builds them and returns a `ProviderSet` (`providers`, `unavailable` with the missing variable NAME, `get(name)` raising `ProviderNotConfigured`).
- **Results:** `ProviderResult(output, raw_text, usage, provider, model)`; `Usage(input_tokens, output_tokens, latency_ms, rate_limit_headers)` keeps only lower-cased `retry-after` and `x-ratelimit-*` headers.
- **Errors** (all `ProviderError`): `RateLimited(retry_after)` for 429, `ProviderUnavailable` for 5xx or a connection failure, `ProviderTimeout`, `ProviderRequestError` for other 4xx (not retryable), `InvalidOutput(message, raw_text, usage)` for a bad envelope, bad JSON or a schema failure (message holds field paths only, never reply values), and `OutputTruncated(message, usage)` (a `ProviderUnavailable` subclass, see below). Every error has `status`: the HTTP status of the reply that caused it (for an OpenRouter error inside a 200 reply, that error's code), `null` for a timeout or connection failure. Messages never carry keys, auth headers, URLs or prompts.
- **OutputTruncated:** any reply whose generation stopped at the output-token limit, empty or not (`finish_reason == "length"` in OpenAI-compatible replies, `finishReason == "MAX_TOKENS"` in Gemini). A repair call uses the same cap, so it would be cut the same way: the router moves to the next slot at once, with no repair call and no retry. The call's usage is still counted. This is a rule change from PR #21, which kept a non-empty cut-off reply repairable; that reply is now `OutputTruncated`, and only a reply that finished and did not parse or validate is `InvalidOutput` and repaired (FR-AI-01). Smoke run 2: `gemini-3.8-flash` used 1,392 of 1,400 output tokens on thinking, and the repair call then hit the 60 s cap.
- **Total wall-time cap:** `timeout_s` (default 60) is the total time of one call, connect, send and the whole streamed reply. httpx's own timeouts are per phase, so `post_json` also checks the clock when the reply headers arrive and after every body chunk, and raises `ProviderTimeout` once the budget is spent. The clock is injectable for tests. A connect or send that stalls is bounded by httpx's per-phase timeout of the same length, so the total can pass the budget by at most one such phase before the check fires.
- **Request options** (`request` on a model in `providers.yaml`, validated at load, sent only when set): `reasoning_effort: low|medium|high` for Groq's gpt-oss models (top-level field; Groq docs, "Reasoning") and `reasoning: {effort: low|medium|high, exclude: bool}` for OpenRouter (top-level object; OpenRouter docs, "Reasoning tokens"; `exclude` is honoured on chat completions). The shipped values are `reasoning_effort: low` for `groq/gpt-oss-120b` and `groq/gpt-oss-20b`, and `reasoning: {effort: low, exclude: true}` for `openrouter/main`. `thinking_level: minimal|low|medium|high` for Gemini 3 and later models (below). Config refuses any other key, and a field on the wrong provider. `parse_model_reply` strips an optional json fence, parses and validates; the repair attempt is T-M2-02.
- **Gemini thinking level:** sent as `generationConfig.thinkingConfig.thinkingLevel` (the REST enum is `MINIMAL`, `LOW`, `MEDIUM`, `HIGH`; the client upper-cases the config value), where the Gemini API reference puts it (`GenerationConfig.thinkingConfig`, [GenerateContent reference](https://aistudio.google.com/api-reference/generate-content); the `ai.google.dev` URLs redirect there). The field is for Gemini 3 and later; the API refuses it on earlier models. The shipped values are the lowest level each model documents ([Thinking guide](https://aistudio.google.com/docs/thinking), per-model level table): `gemini/flash` (3.8 Flash) `low`, since 3.8 Flash documents `low|medium|high` only; `gemini/flash-lite` (3.5 Flash-Lite) and `gemini/flash-lite-2` (3.1 Flash-Lite) `minimal`. The thinking-budget field (`thinkingBudget`) is for older models and is not used. **Gemma: not sent.** No Gemma thinking control was found in the Google docs we could read, and the API errors on `thinkingConfig` for models that do not support it, so `gemini/gemma` has no `request` block. The per-model levels came from the thinking guide's table; recheck them at setup. Smoke run 2: `gemini/flash` spent 1,392 of its 1,400 output tokens on thinking, and `gemini/flash-lite-2` spent about 150 tokens thinking on `extract_facts`.
- **Config:** each provider has `timeout_s` (default 60, TRD §6.4) and `max_response_bytes` (default 1,000,000; replies are untrusted, TRD §12).
- **Gemini** uses the native `models/{model}:generateContent` (config `base_url` is the native `.../v1beta`; Workers AI likewise uses its native `.../accounts/{CF_ACCOUNT_ID}/ai`, the account id filled from the secret); the key is in `x-goog-api-key`, never the URL. Model ids starting with `gemma` get the system text folded into the user turn and no JSON mime type, because Gemma on the Gemini API has not always accepted `systemInstruction` or JSON mode; this was not verified for Gemma 4 against Google's docs, so recheck at setup and drop the fold if Gemma 4 accepts both.
- **Groq** uses `providers/_openai_compat.py` (`OpenAICompatClient`; OpenRouter, T-M2-14, is a thin subclass: it refuses any model id not ending in `:free` before any request, maps a 200 reply carrying `{"error": {"code"}}` (top level or in the first choice) like the same HTTP status, and sends no optional attribution headers).
- **Workers AI** posts to `/accounts/{CF_ACCOUNT_ID}/ai/run/{model}` with `response_format: {"type": "json_schema", "json_schema": <the reply schema>}` (Cloudflare's JSON mode with a schema) and reads `result.response` as a string or an already-parsed object.
- **FakeProvider** (`providers/fake.py`): `FakeProvider(name, maker, job=..., fixtures_dir=...)`; `script(ok(..), rate_limited(4), unavailable(), timeout(), invalid_json(), schema_invalid())` queues one outcome per call, then `fixtures/ai/<job>/<fixture_key(system, user)>.json` (`{"text": ...}`) answers; `calls` records model, system and user.

### Prompt loader and output handling (T-M2-02)
- **Prompt files** (`pipeline/ai/prompt_loader.py`): `pipeline/ai/prompts/<job>.md` = YAML front matter (`job` = file stem, `version` int >= 1, `output_schema`, `temperature` 0..2, `max_output_tokens` > 0; extra keys rejected; read with `yaml.safe_load`) + `<system>...</system>` + `<user>...</user>`. `output_schema` is looked up by name in the explicit `SCHEMAS` registry (never imported). `load_prompts()` loads and caches every prompt and fails fast on a bad file.
- **Includes:** `{{> name}}` inserts `pipeline/ai/prompts/_shared/<name>.md` (one level, no markers inside). Blocks: `preamble` (PROMPTS.md §0.1), `house_style` (§0.3), `compact_output` (the §0.4 trailing line). Keep these word for word with PROMPTS.md.
- **Variables:** `{{name}}` (`[a-z][a-z0-9_]*`). `Prompt.render(values)` raises `PromptError` for a missing or extra name. Values go in literally, in one pass: `{{x}}` inside a value is not expanded. `wrap_source(item_id, outlet, published_at, text)` builds the §0.2 `<source>` block, HTML-escapes the attributes and rewrites a literal `<source` or `</source` in the text to `&lt;source` / `&lt;/source`, so source text cannot close its tag.
- **Output handling** (`pipeline/ai/output.py`, TRD §6.3): `run_prompt(provider, model, prompt, values, wire_schema=..., full_schema=..., decode=...)` calls once; on `InvalidOutput` (or a reply that fails `decode` or the full schema) it makes exactly ONE repair call to the same provider and model: the same system and user text plus a fixed instruction (`REPAIR_INSTRUCTION`) holding the field-path error and the previous reply (first 4,000 characters). Still invalid raises `InvalidOutput` with the usage of both calls added up. Every other `ProviderError` propagates with no repair. `PromptRun.usages` has one `Usage` per call: record all of them in the ledger (repair calls count against quota). When a call raises a non-invalid `ProviderError` after an earlier call was spent (for example the repair call is rate limited), `usages_of(exc)` returns the usage already spent (the failed call itself is not included); the router adds it to the ledger. The repair prompt carries field paths and pydantic error types only, never validator messages.
- **Decoder:** `make_decoder(keymap)` maps short keys to full ones: `{"y": "has_new_facts", "n": K("new_fact_ids", fill=[]), "x": K("problems", sub={...}, fill=[])}`. A dotted full name nests (`brief.what`), `sub` decodes an object or each object of a list, an omitted key gets `fill` (null by default), an unknown short key raises `DecodeError`. Per-job maps come with the prompts (T-M2-05).

### Router (T-M2-03)
- **API** (`pipeline/ai/router.py`): `Router(config.providers, provider_set, jobs, *, gate, clock, monotonic, sleep, log)`; `router.run(job, vars, *, deadline=None, exclude_providers=None, exclude_makers=None) -> RunOutcome(output, job, provider, slot, model, maker, usages, calls)` (`.usage` sums `usages`). `output` is the decoded, validated full form. A7 keeps `slot` and `maker` for A8's exclusions. `jobs` is a plain mapping job -> `JobSpec(prompt, wire_schema, full_schema, decode=None, values=None)` (one frozen dataclass, defined in `router.py`; `prompt` is the loaded `Prompt`). Tests fill it with test specs; the eight real specs come from `pipeline.ai.jobs.build_jobs()`. `AiRouter` in `pipeline/context.py` has `run(...)`. Blocks pass `deadline=ctx.step_deadline`; the router keeps no deadline between calls. With `deadline=None` no single wait passes 30 s and one `run()` waits 60 s in total at most (`MAX_WAIT_S`, `MAX_TOTAL_WAIT_S`), so nothing waits unbounded.
- **Selection:** walk the chain from config. A slot is skipped, with no call, when its model is not chosen, its provider has no client (missing key), its provider or its maker is excluded (FR-AI-02; names are stripped and case-folded; both, so a model by the writer's maker on another host is skipped), or the quota gate says no. Each skip is logged (`ai.skip`).
- **QuotaGate** (`pipeline/ai/gate.py`; the Quota Ledger, T-M2-04, implements it): `allows(slot, est_input_tokens, est_output_tokens) -> bool` before a slot is tried (estimates: prompt characters / 4, and the prompt's `max_output_tokens`), and `record(slot, usage, *, kind)` after EVERY provider call, `kind` one of `call` (first call), `retry` (repeat after 429/5xx/timeout) or `repair` (the one repair call). A failed call is recorded too, with zero tokens (a 429 carries its rate-limit headers in `usage`). `UnlimitedGate` and `InMemoryGate` are for tests and dry runs.
- **Pacing** (`pipeline/ai/pacing.py`): a sliding 60-second window per slot. A call is allowed only if the requests in the last 60 s are below `rpm` and the tokens in the last 60 s plus the call's estimate are within `tpm`; otherwise it waits until the oldest entries are 60 s old. A null limit means no limit of that kind. Every provider call, retries and repairs included, waits for room first; when the real usage is known it replaces the estimate (an overshoot is charged). The clock and sleeper are injected.
- **Retries:**

| Failure | Router action |
|---|---|
| 429 | wait `retry-after` once if it is at most 20 s, then retry; a second 429, a longer or missing `retry-after`: next slot |
| 5xx, connection failure, timeout | retry after 1 s, then after 4 s; then next slot |
| request error (4xx), not configured, reply too large | next slot, no retry |
| invalid output | one repair call (T-M2-02); still invalid: next slot |
| `OutputTruncated` (any reply cut off by the length limit) | no repair, no retry: next slot at once |
| any wait that would reach the step deadline (or, with no deadline, pass the 30 s / 60 s caps) | no wait: next slot |

- **Exhaustion:** nothing left raises `DeadlineReached` if the step deadline cut anything short, else `ProviderError` if a call failed, else `NoIndependentReviewer` (a `QuotaExhausted` subclass in `pipeline/errors.py`) if at least one slot was skipped for a provider or maker exclusion and every skip was an exclusion (A8 logs "no independent reviewer" separately from a quota shortage), else `QuotaExhausted` (every slot was skipped: model not chosen, no key, quota, or a mix with exclusions). The message lists `slot: reason` for each slot, never keys, replies or prompt text. A step deadline already passed raises `DeadlineReached` before any call.
- **Logs:** one `ai.attempt` line per attempt (job, slot, attempt, outcome, latency_ms, input and output tokens, provider calls, `repaired`, `error` and `status`) plus `ai.skip` and `ai.exhausted`; no prompt or reply text. `error` is the exception's class name (`RateLimited`, `ProviderUnavailable`, `OutputTruncated`, `InvalidOutput`, ...; null on success or when the attempt was cut by the deadline). `status` is the HTTP status (null when none). `outcome` gains `truncated` for `OutputTruncated`.

- **Circuit breaker:** two consecutive unavailable or timeout calls cool a slot down for five minutes across jobs. A slot gets one trial after cool-down. The router logs `cooling_down` and waits for the earliest eligible slot when all are cooling and its existing wait limits allow it. Set both values in `providers.yaml`.

### Jobs (T-M2-05)
- **Prompts:** `pipeline/ai/prompts/<job>.md` for the 8 jobs of `PROMPTS.md`, mirrored in `PROMPTS.md`. The system prompt is `{{> preamble}}` (+ `{{> house_style}}` for `write_story` and `review_story`) + the task + `{{> compact_output}}`.
- **Models and decoders:** `pipeline/ai/jobs.py`. Per job a wire model (`<Job>Wire`, short keys, registered in `SCHEMAS`; sent to the provider as the reply schema) and a full model (`<Job>`, PROMPTS.md §1-§8, `extra=forbid`, strict). `build_jobs() -> dict[str, JobSpec]` builds the eight real router `JobSpec`s (the same type as above, with `values` set; built on call, not at import, because `load_prompts()` imports `jobs`); `encode_wire(job, full)` is the inverse of the decoder (null and empty values left out). `values(**inputs)` renders the lists and optional blocks of PROMPTS.md (`{{#items}}` and the like) into the plain `{{name}}` variables the loader fills. Pipeline types are not used here: AI output models stay in `pipeline/ai/`.
- **Safety:** source text goes through `wrap_source` / `wrap_source_attrs`; text that is not source-wrapped by PROMPTS.md (facts, the draft, the event, the section) has literal `<source` / `</source` neutralised by `escape_source_tags`.
- **Fixtures:** `fixtures/ai/<job>/` holds `input.json`, `good.json` and three `bad_*.json` replies (wire form); `write_story/auditor_cases.json` has the PROMPTS.md §6.1 headlines for the Auditor tests (T-M2-10).

### Live smoke test (T-M2-20)
`python -m pipeline smoke --stage {providers,chains,collect,all} --out <dir> [--only <slot>]` (`pipeline/smoke/`, workflow `.github/workflows/smoke.yml`, manual only) checks the layer against the real providers. `providers` runs one real job on every named slot through `run_prompt` (repair included); `chains` runs the 8 real jobs through the real `Router` and an `InMemoryGate` normally, with the first usable slot forced to fail and with the first two forced to fail (a `ForcedFailureProvider` wrapper raises `ProviderUnavailable` before any call), and checks writer independence by provider and maker; `collect` runs the Steward setup and A1 to A3 live without AI. A case that needs more usable slots than are named and keyed is reported BLOCKED, never PASS. Reports (IDs, URLs, titles, counts, AI text from synthetic fixtures; no secrets, prompts, headers or article text) go to a 1-day Actions artifact and are never committed. See RUNBOOK §6.5.

Exact models, makers and limits are set in `config/providers.yaml` at setup (the strongest available on each free tier).

## Job-to-pool routing (default chains, `providers.yaml`)
| Kind of job | Jobs | Pool | Chain |
|---|---|---|---|
| Few, large calls | `extract_facts` | request-limited (Gemini) | flash-lite-2 → flash-lite → groq/gpt-oss-120b → openrouter |
| | `write_story` | request-limited (Gemini) | flash → flash-lite → flash-lite-2 → groq/gpt-oss-120b → openrouter |
| Many small calls | `new_facts` | token-limited (Groq) | gpt-oss-120b → qwen → gemma → Workers AI |
| | `review_story` | token-limited (Groq) | gpt-oss-120b → qwen → gemini/flash-lite-2 → openrouter |
| | `group_confirm`, `gate_unsure`, `section_tiebreak` | token-limited (Groq) | gpt-oss-20b → qwen → gemma → Workers AI |
| Weekly | `judge_source` | Gemini pools the editions barely touch | flash-lite-2 → flash-lite → gemma |

The reviewer must be a **different company** from the writer (FR-AI-02): `review_story` is called with the writer's provider and the writer's maker excluded. Config validation checks that every model in the `write_story` chain has at least one independent model in the `review_story` chain; the current chain passes for all five writers: a Google writer can be reviewed by gpt-oss-120b, qwen or openrouter; `groq/gpt-oss-120b` by flash-lite-2 or openrouter; `openrouter/main` by gpt-oss-120b, qwen or flash-lite-2. Every chain falls back down the quality ladder when its pools are exhausted.

**Why Workers AI is not a reviewer.** Smoke run 2: Workers AI `review_story` returned `pass: true, problems: []` (6 tokens) on a fixture with two planted defects. It was also the only independent reviewer for an OpenAI-maker writer on Groq (the Groq provider, and so qwen, is excluded), so that writer got a rubber stamp. Workers AI stays in the small-job chains (`gate_unsure`, `group_confirm`, `section_tiebreak`, `new_facts`), where it returned `{"items": []}` for two inputs in that run; that is a weaker signal than a review and is not used to pass a draft. Gemma is slot 3 of the small-job chains and is not used as `judge_source` slot 1, because it was unreliable there in the same run.

## Routing at measured limits
Limits measured by the owner on 2026-12-05 (RUNBOOK §3). Request-limited pools (Gemini) take few, large calls; token-limited pools (Groq) take many small ones.

| Pool | Limits (rpm / rpd / tpm / tpd) | Previous two-build baseline (0.5 share × 0.85 safety) |
|---|---|---|
| gemini/flash (3.8 Flash) | 5 / 20 / 250k / none | 8 calls |
| gemini/flash-lite (3.5) | 15 / 500 / 250k / none | 212 calls |
| gemini/flash-lite-2 (3.1) | 15 / 500 / 250k / none | 212 calls |
| gemini/gemma (Gemma 4 31B) | 30 / 14,400 / 16k / none | 6,120 calls |
| groq gpt-oss-120b, gpt-oss-20b, qwen (each) | 30 / 1,000 / 8k / 200k | 212 calls, 85,000 tokens |
| workers_ai (llama 3.3 70B) | 300 / none / none / 10,000 neurons | not counted (neurons cannot be turned into calls) |
| openrouter (nemotron, `:free`) | 20 / 50 / none / none | 21 calls |

These tables record the previous 0.5-share capacity baseline. The capacity test checks the full job mix at the configured 0.9 share and the Steward against what Sunday's build leaves. The `gate_unsure` and `group_confirm` jobs are deferred after launch. Rewrites count with `write_story`.

| Job | Needs (calls / tokens) | Placed on | Minutes at chain rpm / tpm vs step budget |
|---|---|---|---|
| `write_story` (+ rewrites) | 46 / 170k | flash 8, flash-lite 38 | 0.5 / 0.2 vs 18 (A7) |
| `review_story` | 34 / 68k | gpt-oss-120b 34 (qwen takes over at the 8k-per-minute limit) | 0.4 / 4.3 vs 10 (A8) |
| `extract_facts` | 32 / 96k | flash-lite-2 32 | 0.4 / 0.2 vs 18 (A4) |
| `new_facts` | 6 / 9k | gpt-oss-120b 6 | 0.0 / 0.3 vs 4 (A5) |
| `group_confirm` | 24 / 18k | gpt-oss-20b 24 | 0.1 / 0.6 vs 4 (A3) |
| `gate_unsure` | 4 / 16k | gpt-oss-20b 4 | 0.0 / 0.5 vs 3 (A2) |
| `section_tiebreak` | 2 / 3k | gpt-oss-20b 2 | 0.0 / 0.1 vs 1 (A6) |
| `judge_source` (weekly) | 40 / 60k (`steward_weekly`) | flash-lite-2 40 | no step budget |

Principles:
- **Rank order writing (requirement).** A7 writes in importance order (Trending, then each section by rank, then Forming) and the first stories get Flash.
- **Extraction starts on the pool writing does not use** (flash-lite-2); 3.8 Flash is never spent on extraction.
- **Reviews spread over two 8k-per-minute pools** (gpt-oss-120b, then qwen) so they fit A8's time budget. The router skips the writer's provider and maker; the capacity check assumes the worst case, a Google writer, so no Gemini model counts for reviews.
- **Gemma (16k tokens a minute) only takes small calls** (1,500 to 4,000 tokens each) and the weekly Steward.
- **The Steward runs Sunday at 9:00 AM IST, after Sunday's build.** It uses flash-lite-2 first, which the build barely touches. The capacity check places it on what Sunday's build leaves in each pool.
- The check places jobs in priority order against one shared remaining pool per model, so a pool several jobs use is counted once. Per-minute pacing sums rpm and tpm over the chain; a missing limit adds nothing.

## Call path
1. Load the prompt file for `job` (front matter + template); render with `vars` (sources wrapped per `PROMPTS.md` §0.2).
2. Router picks the first model in the job's chain that isn't excluded and has enough remaining quota in its own pool (ledger), enough of the edition's share of that pool (`edition_share`) and RPM/TPM headroom (sliding 60 s window).
3. Call with timeout 60 s.
4. Parse JSON → validate schema. Invalid → one repair call to the same model with the validation error.
5. Errors: 429 → wait `retry-after` if ≤ 20 s then retry once, else next model; 5xx/timeout → retry ×2 (1 s, 4 s) then next model; invalid after repair → next model.
6. Update the ledger (prefer rate-limit headers; else token counts from the response).
7. Decode compact response keys to the full fields (`PROMPTS.md` §0.4), then return the output plus `provider` and model slot (recorded by A7, used by A8 to exclude the writer's provider and maker).

## Ledger
`QuotaLedgerGate` opens `quota/ledger.json` through `LedgerStore` and exposes `save()` for step boundaries and run exit. Version 2 stores a pool per model slot, including the provider's local `resets_at`, day usage, minute history, edition usage and last 429 (TRD §4.7). Daily usage resets at the provider boundary. The same edition keeps its allowance across a reset or resume. Calls, retries and repairs all pass through the gate. Groq's reported headroom can further restrict requests and tokens for a slot. Workers AI's neuron cap applies across its account. A missing, version-1 or corrupt ledger with no valid recovery copy starts empty and uses half the configured limits for the run. The configured edition share is 0.9 with one scheduled build and validation sets a ceiling of 0.5 with two.

## Rules
- Never send reader data; only source text and story data (FR-AI-05).
- Never log full prompts or outputs; log job, provider, model, tokens, latency, outcome.
- `review_story` must receive `exclude_providers={writer_provider}` and `exclude_makers={writer_maker}` (FR-AI-02): a different company, not just a different host.
- Never call an OpenRouter model whose id does not end in `:free`. `providers.yaml` refuses to load otherwise (config validation, with a test).

## Config
`providers.yaml`: providers (`resets_at`, `edition_share`), models (`maker`, `limit_kind`, `rpm`/`rpd`/`tpm`/`tpd`/`npd`), chains per job. `budget.yaml`: per-job estimates, edition caps (150 calls / 380k tokens; 90 / 250k with all batching switches on; the per-job estimates total 148 calls, checked against the caps at load), `max_facts_per_story`, `near_duplicate_paragraphs`, `batching` switches.

Config validation checks `request.thinking_level` against the documented levels for the named Gemini model. Gemini 3.8 Flash accepts `low`, `medium` and `high`. Gemini 3.5 Flash-Lite and 3.1 Flash-Lite also accept `minimal`.

## Tests
- Each failure type → correct fallback order
- Writer exclusion enforced
- Config rejects `edition_share` above 0.9 with one build a day or above 0.5 with two
- `tests/test_capacity.py`: every job's planned use fits its chain at the measured limits, and each step's calls and tokens fit its time budget
- Ledger reset at Pacific midnight (DST and standard time) and UTC midnight; `edition_share` caps the daily build's use of each pool
- Writer independence by provider **and** maker (a model by the writer's maker on another host is skipped)
- An OpenRouter model id without `:free` is rejected at config load
- Pacing keeps calls under RPM in a burst test
- Prompt-injection fixture leaves output unchanged

## Efficiency (exact or evaluated)
- **Exact savings** (TRD §6.7 items 1, 2, 5, 6), always on: skip unchanged repeats (A4/A5), rule match before `new_facts` (A5), select-then-enrich (A4/A6), compact outputs (prompts).
- **Evaluated savings** (TRD §6.7 items 3, 4): paragraph dedupe before `extract_facts` (A4, switch `paragraph_dedupe.enabled`, default on) and rules before `review_story` (A8). Bar and layout identical; text quality must be validated by the eval harness. They live in the agent blocks; this block supplies the compact-output decoding.
- **Batching switches** (TRD §6.8), off by default: batched `review_story` (3–4 drafts per call, reviewer company differs from every writer in the batch), batched `section_tiebreak` and leftover `new_facts`, shorter writer context (~900 tokens). Each needs router support for multi-item calls.
- **Eval harness** (T-M2-18): about 30 fixed fixture stories run with `FakeProvider` and recorded responses. Metrics: Auditor pass rate, zero unsupported names or numbers, reviewer approval rate, headline checks. A switch may be turned on only when it scores at or above the baseline.

## Done when
Disabling each primary in turn still completes every job; all tests above pass. With every provider disabled the bar decisions are the same as with AI on.

## Don't
- Call providers directly from agents
- Add a provider or model that needs a card
- Create extra accounts to raise limits
