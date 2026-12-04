# Block: AI layer

| | |
|---|---|
| **Kind** | Shared service |
| **Implements** | FR-AI-01, FR-AI-02, FR-AI-05, FR-AI-06, SEC-09 |
| **Refs** | PF §11 · AR §6, §7 · TRD §6 (§6.7 savings, §6.8 switches) · `PROMPTS.md` |
| **Code** | `pipeline/ai/` |
| **Tasks** | T-M0-08, T-M2-01 … T-M2-05, T-M2-13, T-M2-14, T-M2-18, T-M2-19 |

## Purpose
One way for every block to call AI: a job name, a prompt, a schema → validated output, with provider chains, rate pacing, quota tracking and fallbacks. It routes each job to the right free pool and keeps the edition inside its share of every pool.

## Interface
```python
result = ctx.ai.run(job="write_story", vars={...}, exclude_providers={"gemini"} | None, exclude_makers={"google"} | None)
# returns validated output model, or raises QuotaExhausted / ProviderError after the whole chain fails
```

## Providers
| Provider | Client | Auth | Notes |
|---|---|---|---|
| Gemini | `providers/gemini.py` | `GEMINI_API_KEY` | Google AI Studio free tier: Flash-Lite and Flash, each its own request-limited pool; resets at midnight `America/Los_Angeles`, between the two editions |
| Groq | `providers/groq.py` | `GROQ_API_KEY` | OpenAI-compatible; each model (gpt-oss-120b, gpt-oss-20b, a Qwen model) is its own token-limited pool; resets 00:00 UTC |
| Workers AI | `providers/workers_ai.py` | `CF_AI_TOKEN` (Workers AI only) + `CF_ACCOUNT_ID` | Backup for the small calls; about 10,000 neurons/day; resets 00:00 UTC |
| OpenRouter | `providers/openrouter.py` | `OPENROUTER_API_KEY` | OpenAI-compatible, `https://openrouter.ai/api/v1`. **`:free` models only** (config rejects any other model id). About 20 requests/minute and 50/day (1,000/day only if the account has bought $10+ of credits). Backup writer or reviewer from a different company |
| Fake | `providers/fake.py` | — | Tests only; simulates 429, 5xx, timeout, invalid JSON |

Exact models, makers and limits are set in `config/providers.yaml` at setup (the strongest available on each free tier).

## Job-to-pool routing (default chains, `providers.yaml`)
| Kind of job | Jobs | Pool | Chain |
|---|---|---|---|
| Few, large calls | `extract_facts` | request-limited (Gemini) | Flash-Lite → Flash → groq/gpt-oss-120b → openrouter |
| | `write_story` | request-limited (Gemini) | Flash → Flash-Lite → groq/gpt-oss-120b → openrouter |
| Many small calls | `new_facts` | token-limited (Groq) | gpt-oss-120b → qwen → Workers AI |
| | `review_story` | token-limited (Groq) | gpt-oss-120b → qwen → Workers AI → openrouter → gemini/flash-lite |
| | `group_confirm`, `gate_unsure`, `section_tiebreak` | token-limited (Groq) | gpt-oss-20b → qwen → Workers AI |
| Weekly | `judge_source` | Gemini leftovers | Flash → Flash-Lite |

The reviewer must be a **different company** from the writer (FR-AI-02): `review_story` is called with the writer's provider and the writer's maker excluded. Config validation checks that every model in the `write_story` chain has at least one independent model in the `review_story` chain. Every chain falls back down the quality ladder when its pools are exhausted.

## Call path
1. Load the prompt file for `job` (front matter + template); render with `vars` (sources wrapped per `PROMPTS.md` §0.2).
2. Router picks the first model in the job's chain that isn't excluded and has enough remaining quota in its own pool (ledger), enough of the edition's share of that pool (`edition_share`) and RPM/TPM headroom (token bucket).
3. Call with timeout 60 s.
4. Parse JSON → validate schema. Invalid → one repair call to the same model with the validation error.
5. Errors: 429 → wait `retry-after` if ≤ 20 s then retry once, else next model; 5xx/timeout → retry ×2 (1 s, 4 s) then next model; invalid after repair → next model.
6. Update the ledger (prefer rate-limit headers; else token counts from the response).
7. Decode compact response keys to the full fields (`PROMPTS.md` §0.4), then return the output plus `provider` and model slot (recorded by A7, used by A8 to exclude the writer's provider and maker).

## Ledger
`quota/ledger.json` (TRD §4.7; T-M2-13 is the one task that changes its schema, and until then the schema, `pipeline/schemas/stores.py` and `tests/test_schemas.py` keep `reset_tz`). One pool per model. Each model has limits `rpm`, `rpd`, `tpm`, `tpd` and (Workers AI) `npd` neurons/day, any of which may be null (no limit), and a `limit_kind` (`requests` or `tokens`). Day windows follow the provider's `resets_at` (a time and an IANA zone). Gemini's falls between the two editions, so each edition starts with a fresh pool; Groq, Workers AI and OpenRouter reset at 00:00 UTC, so both editions of a day share one pool and each may use at most `edition_share` (default 0.5) of it. Written at step end and on exit. If the ledger is missing or corrupt → rebuild with zero usage and conservative limits (half of configured) for the run.

## Rules
- Never send reader data; only source text and story data (FR-AI-05).
- Never log full prompts or outputs; log job, provider, model, tokens, latency, outcome.
- `review_story` must receive `exclude_providers={writer_provider}` and `exclude_makers={writer_maker}` (FR-AI-02): a different company, not just a different host.
- Never call an OpenRouter model whose id does not end in `:free`. `providers.yaml` refuses to load otherwise (config validation, with a test).

## Config
`providers.yaml`: providers (`resets_at`, `edition_share`), models (`maker`, `limit_kind`, `rpm`/`rpd`/`tpm`/`tpd`/`npd`), chains per job. `budget.yaml`: per-job estimates, edition caps (130 calls / 380k tokens; 90 / 250k with all batching switches on), `max_facts_per_story`, `near_duplicate_paragraphs`, `batching` switches.

## Tests
- Each failure type → correct fallback order
- Writer exclusion enforced
- Ledger reset at Pacific midnight (DST and standard time) and UTC midnight; `edition_share` caps one edition's use of a shared pool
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
