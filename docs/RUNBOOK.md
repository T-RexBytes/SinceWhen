# Since When — Runbook

Setup and day-to-day operations for the owner (Sourish Panda) and anyone helping run the paper. Repository: `github.com/t-rexbytes/SinceWhen`.

**Golden rule:** nothing here ever costs money. If any step asks for a card, stop: something is set up wrong.

---

## 1. Accounts (once)

| Service | Purpose | Note |
|---|---|---|
| GitHub | Code, workflows, stores, mirror site | You need admin on `t-rexbytes/SinceWhen` |
| Cloudflare | Trigger Worker, main site host (Pages) | Free plan |
| Google AI Studio | Gemini API key | Free tier |
| Groq | Groq API key | Free plan |
| OpenRouter | OpenRouter API key (backup writer and reviewer) | Free models only; no credits needed (§2.6) |

Done 2026-12-04: all accounts exist (T-M0-01).

Use **one account per service**. Never create extra accounts to get more free quota; that breaks the providers' terms.

---

## 2. One-time setup

Work through in order. Each line is a box to tick.

### 2.1 Repository
- [x] Repository is **public** (Actions is only free on standard runners in public repos)
- [ ] Settings → Actions → General: allow GitHub Actions; workflow permissions *Read and write*
- [x] Settings → Rules: `main` is protected by a ruleset: changes only through pull requests, required checks `ci` and `secret-scan`, branch up to date before merge
- [x] Settings → Pages: Source = *GitHub Actions* (mirror host): `https://t-rexbytes.github.io/SinceWhen/`
- [x] Create the `data` branch (done in T-M0-06): an orphan branch holding exactly the files in `fixtures/stores/empty/`. The registry is not there yet; the Steward's setup run (§2.5) writes it

### 2.2 Cloudflare
- [x] Create a Pages project (direct upload). Done: project `since-when`, `https://since-when.pages.dev`, recorded in `CONTENT.md` §7 (closes OPEN-02)
- [x] Create an API token with **Cloudflare Pages: Edit** only → this is `CF_API_TOKEN`
- [x] Create a second API token with **Workers AI: Read** only → `CF_AI_TOKEN`
- [x] Note your **Account ID** → `CF_ACCOUNT_ID`

### 2.3 GitHub token for the trigger
- [ ] GitHub → Settings → Developer settings → Fine-grained tokens → new token:
  - Repository access: **only** `t-rexbytes/SinceWhen`
  - Permissions: **Actions: Read and write**; nothing else
  - Expiry: the longest allowed; put a reminder in your calendar (§6.4)
- [ ] This is `GH_DISPATCH_TOKEN`. It goes into the Cloudflare Worker, **not** GitHub

### 2.4 Secrets
Secrets live in the GitHub **environment** `production` (Settings → Environments → `production` → Environment secrets), restricted to the `main` branch, **not** at repository level. All six secrets are in place (done 2026-12-04) and the repository-level secret list is empty.

| Secret | Where | Value from |
|---|---|---|
| [x] `GEMINI_API_KEY` | GitHub environment `production` (main only) | Google AI Studio |
| [x] `GROQ_API_KEY` | same | Groq console |
| [x] `OPENROUTER_API_KEY` | same | OpenRouter → Keys (§2.6) |
| [x] `CF_API_TOKEN` | same | §2.2 |
| [x] `CF_AI_TOKEN` | same | §2.2 |
| [x] `CF_ACCOUNT_ID` | same | §2.2 |
| `GH_DISPATCH_TOKEN` | Cloudflare Worker → Settings → Variables → Secret | §2.3 |

The built-in `GITHUB_TOKEN` is supplied by GitHub for each run and needs no setup. It is not used for any AI provider.

### 2.5 First runs
- [ ] Run **steward** manually with `mode: setup` → builds the first registry (check the Run Log: every section has evidence sources)
- [ ] Run **build** manually with `dry_run: true` → check the test edition
- [ ] Deploy the Trigger Worker (an agent does this in T-M5-01)

### 2.6 OpenRouter
- [ ] Create an OpenRouter account and an API key → `OPENROUTER_API_KEY`
- [ ] Do not add credits. The free models allow about 20 requests a minute and 50 a day. Buying $10 or more of credits raises the free-model allowance to 1,000 a day, but it costs money, so it is your decision and the design does not rely on it
- [ ] Use only models whose id ends in `:free`: `providers.yaml` refuses to load otherwise

---

## 3. Measuring free limits (once, then whenever a provider changes)

Free limits change, so they're measured rather than assumed.

For each provider and each model listed in `config/providers.yaml`:
1. Open the provider's console limits page (AI Studio → rate limits; Groq console → Settings → Limits; OpenRouter → docs and credits page; Cloudflare → Workers AI).
2. Each model has its **own pool**. Record its **requests per minute and per day** (`rpm`, `rpd`) and its **tokens per minute and per day** (`tpm`, `tpd`). Workers AI counts **neurons per day** (`npd`, about 10,000 on the free plan). Use `null` for a limit the provider does not set, but every model needs at least one daily limit.
3. Set `limit_kind`: `requests` if the requests-per-day limit runs out first (Gemini), `tokens` if the token or neuron limit does (Groq, Workers AI).
4. Record the **reset**: `resets_at` is a clock time and an IANA zone. Gemini resets at midnight `America/Los_Angeles`, which is 13:30 IST (12:30 IST in US summer time), between the two editions: the evening edition starts on a fresh pool, but the next morning's edition draws on the same one. Groq and Workers AI reset at 00:00 UTC (05:30 IST), before the morning build. Every pool therefore serves two editions, so `edition_share` is 0.5 for every provider (config rejects more).
5. Record each model's `name` and its `maker` (the company that made it, not the host). The reviewer is always a different company from the writer.
6. For OpenRouter, pick `:free` models only (the file will not load otherwise) and confirm the account's real daily allowance.
7. Enter them in `providers.yaml` and commit. `tests/test_capacity.py` then checks that every job still fits; if it fails, fix the chains or the limits, do not loosen the test.

Last measured by the owner on 2026-12-05. When limits change, recheck these console pages: AI Studio "Rate limit" page (Gemini) and Groq console Settings → Limits.

The Quota Ledger corrects itself from the providers' rate-limit headers, but starting values matter for the first editions.

---

## 4. Daily operation

Nothing is needed day to day. The paper runs itself.

| Time (IST) | What happens |
|---|---|
| 6:30 AM | Morning build starts |
| 7:50 AM | Watchdog check |
| **8:00 AM** | **Morning edition goes live** |
| 5:30 PM | Evening build starts |
| 6:50 PM | Watchdog check |
| **7:00 PM** | **Evening edition goes live** |
| Sunday 9:00 AM | Source Steward |
| Sunday 9:45 AM | Weekly backup snapshot |

GitHub emails you when a workflow fails. That's the only alert.

---

## 5. When something goes wrong

### 5.1 "The edition is delayed" is showing
1. GitHub → Actions → **build** → open the run for that edition.
2. Find the failed step in its log.
3. If time remains before the next edition: Actions → build → *Run workflow* → `edition: <key>`, `resume: true`. It continues from the last checkpoint.
4. If the cause was a one-off (a provider outage), do nothing. The next edition replaces the delayed note.

### 5.2 An edition looks wrong (a story shouldn't be there, a fact is off)
1. Note the story ID (from the address: `#/story/<id>`).
2. Open `logs/<edition-key>.json` on the `data` branch: check its sources, bar result, labels and the Auditor's checks.
3. Reproduce locally: `uv run python -m pipeline replay --edition <key>`.
4. File an issue with the story ID and what's wrong. Fixes go through tests (a new fixture for the case) before code changes.
5. **Never edit a published edition by hand**; fix the cause.

### 5.3 A provider stopped working or changed its free tier
1. Check the Run Log: `ai.by_provider` and errors.
2. Re-measure its limits (§3) and update `providers.yaml`. If the provider is OpenRouter, also check that its models are still free.
3. If the provider ended its free tier: remove it from the chains in `providers.yaml`. The other providers take over.

### 5.4 Quality level is often above 0
Open `logs/*.json` → `quality_level`. If it's often ≥ 2:
- Re-measure limits (§3)
- Check whether a provider is failing (it wastes retries)
- Lower `section_cap` in `sections.yaml` from 8 to 7 (fewer stories, full quality)

### 5.5 A source keeps failing
The Steward demotes it automatically. To act sooner, look at the source's `health` in `registry/sources.json`. Don't hand-edit the registry; the Steward replaces it weekly.

### 5.6 A store is corrupted
Builds recover automatically at start (AR §14.2). To restore by hand: Releases → latest `snapshot-YYYY-MM-DD` → download `data.tar.gz` → replace the `data` branch contents → commit.

### 5.7 Scheduled runs stopped
- Cloudflare → Workers → the trigger Worker → logs: are dispatches failing? Usually an expired `GH_DISPATCH_TOKEN` (§6.4).
- GitHub → Actions: has a workflow been disabled? Re-enable it.

---

## 6. Maintenance

### 6.1 Weekly (5 minutes, optional)
- Skim the last few Run Logs: on time? quality level? sources unreachable?

### 6.2 Monthly
- Check Dependabot alerts; merge safe updates (CI must pass)
- Re-measure free limits (§3) if quality levels have changed

### 6.3 Tuning (only from evidence in Run Logs)
| Symptom | Setting |
|---|---|
| Same event split into two stories | `grouping.yaml`: lower the "same story" threshold slightly |
| Different events merged | Raise it slightly |
| Builds finish too close to the cutoff | `budget.yaml` step budgets, or move build start earlier in `schedule.yaml` |
| Rankings feel wrong | `sections.yaml` scoring weights |

Change one setting at a time and watch two editions.

### 6.4 Key rotation
| Key | When |
|---|---|
| `GH_DISPATCH_TOKEN` | Before it expires (calendar reminder); create a new one with the same scope, update the Worker secret, delete the old one |
| AI keys, `CF_API_TOKEN` | Yearly, or immediately if exposed |

If any secret is exposed: revoke it at the provider first, then create a new one and update the secret.

---

## 7. Where to look

| Question | Look at |
|---|---|
| Did the edition build on time? | Actions → build run; `logs/<key>.json` (`started_at`, `staged_at`) |
| Why was a story in Forming? | Run Log → that story's bar result |
| How much AI was used? | Run Log → `ai`; `quota/ledger.json` |
| What sources are in use? | `registry/sources.json` |
| What's live right now? | `archive/index.json`, `status.json` |
