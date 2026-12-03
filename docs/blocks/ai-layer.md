# Block: AI layer

| | |
|---|---|
| **Kind** | Shared service |
| **Implements** | FR-AI-01, FR-AI-02, FR-AI-05, FR-AI-06, SEC-09 |
| **Refs** | PF §11 · AR §6, §7 · TRD §6 · `PROMPTS.md` |
| **Code** | `pipeline/ai/` |
| **Tasks** | T-M0-08, T-M2-01 … T-M2-05 |

## Purpose
One way for every block to call AI: a job name, a prompt, a schema → validated output, with provider chains, rate pacing, quota tracking and fallbacks.

## Interface
```python
result = ctx.ai.run(job="write_story", vars={...}, exclude_providers={"gemini"} | None)
# returns validated output model, or raises QuotaExhausted / ProviderError after the whole chain fails
```

## Providers
| Provider | Client | Auth | Notes |
|---|---|---|---|
| Gemini | `providers/gemini.py` | `GEMINI_API_KEY` | Two models used (A and B) with separate limits; daily reset at midnight `America/Los_Angeles` |
| Groq | `providers/groq.py` | `GROQ_API_KEY` | OpenAI-compatible; per-model limits |
| GitHub Models | `providers/github_models.py` | built-in `GITHUB_TOKEN` (`models: read`) | OpenAI-compatible endpoint |
| Workers AI | `providers/workers_ai.py` | `CF_AI_TOKEN` (Workers AI only) + `CF_ACCOUNT_ID` | Last-resort backup |
| Fake | `providers/fake.py` | — | Tests only; simulates 429, 5xx, timeout, invalid JSON |

Exact models are set in `config/providers.yaml` at setup (the strongest available on each free tier).

## Call path
1. Load the prompt file for `job` (front matter + template); render with `vars` (sources wrapped per `PROMPTS.md` §0.2).
2. Router picks the first model in the job's chain that isn't excluded and has enough remaining quota (ledger) and RPM/TPM headroom (token bucket).
3. Call with timeout 60 s.
4. Parse JSON → validate schema. Invalid → one repair call to the same model with the validation error.
5. Errors: 429 → wait `retry-after` if ≤ 20 s then retry once, else next model; 5xx/timeout → retry ×2 (1 s, 4 s) then next model; invalid after repair → next model.
6. Update the ledger (prefer rate-limit headers; else token counts from the response).
7. Return the output plus `provider` (recorded on stories by A7, used by A8 to exclude).

## Ledger
`quota/ledger.json` (TRD §4.7). Day windows per provider's reset zone. Written at step end and on exit. If the ledger is missing or corrupt → rebuild with zero usage and conservative limits (half of configured) for the run.

## Rules
- Never send reader data; only source text and story data (FR-AI-05).
- Never log full prompts or outputs; log job, provider, model, tokens, latency, outcome.
- `review_story` must receive `exclude_providers={writer_provider}` (FR-AI-02).

## Config
`providers.yaml`: providers, models (rpm, rpd, tpm, tpd, reset tz), chains per job. `budget.yaml`: per-job token estimates.

## Tests
- Each failure type → correct fallback order
- Writer exclusion enforced
- Ledger reset at Pacific midnight (DST and standard time) and UTC midnight
- Pacing keeps calls under RPM in a burst test
- Prompt-injection fixture leaves output unchanged

## Done when
Disabling each primary in turn still completes every job; all tests above pass.

## Don't
- Call providers directly from agents
- Add a provider or model that needs a card
- Create extra accounts to raise limits
