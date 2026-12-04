# Since When — Runbook

Setup and day-to-day operations for the owner (Sourish Panda) and anyone helping run the paper. Repository: `github.com/t-rexbytes/SinceWhen`.

**Golden rule:** nothing here ever costs money. If any step asks for a card, stop: something is set up wrong.

---

## 1. Accounts (once)

| Service | Purpose | Note |
|---|---|---|
| GitHub | Code, workflows, stores, mirror site, GitHub Models | You need admin on `t-rexbytes/SinceWhen` |
| Cloudflare | Trigger Worker, main site host (Pages) | Free plan |
| Google AI Studio | Gemini API key | Free tier |
| Groq | Groq API key | Free plan |

Done 2026-12-04: all four accounts exist (T-M0-01).

Use **one account per service**. Never create extra accounts to get more free quota; that breaks the providers' terms.

---

## 2. One-time setup

Work through in order. Each line is a box to tick.

### 2.1 Repository
- [ ] Repository is **public** (Actions is only free on standard runners in public repos)
- [ ] Settings → Actions → General: allow GitHub Actions; workflow permissions *Read and write*
- [x] Settings → Pages: Source = *GitHub Actions* (mirror host): `https://t-rexbytes.github.io/SinceWhen/`
- [ ] Create the `data` branch (an agent does this in T-M0-06): an orphan branch holding exactly the files in `fixtures/stores/empty/`. The registry is not there yet; the Steward's setup run (§2.5) writes it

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
| [x] `OPENROUTER_API_KEY` | same | OpenRouter |
| [x] `CF_API_TOKEN` | same | §2.2 |
| [x] `CF_AI_TOKEN` | same | §2.2 |
| [x] `CF_ACCOUNT_ID` | same | §2.2 |
| `GH_DISPATCH_TOKEN` | Cloudflare Worker → Settings → Variables → Secret | §2.3 |

GitHub Models needs no secret: the workflow's built-in token is used.

### 2.5 First runs
- [ ] Run **steward** manually with `mode: setup` → builds the first registry (check the Run Log: every section has evidence sources)
- [ ] Run **build** manually with `dry_run: true` → check the test edition
- [ ] Deploy the Trigger Worker (an agent does this in T-M5-01)

---

## 3. Measuring free limits (once, then whenever a provider changes)

Free limits change, so they're measured rather than assumed.

For each provider and each model listed in `config/providers.yaml`:
1. Open the provider's console limits page (AI Studio → rate limits; Groq console → Settings → Limits; GitHub Marketplace → Models; Cloudflare → Workers AI).
2. Record **requests per minute, requests per day, tokens per minute, tokens per day** for your account.
3. Record the **reset time** (Gemini resets at midnight Pacific; check the others).
4. Enter them in `providers.yaml` and commit.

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
2. Re-measure its limits (§3) and update `providers.yaml`.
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
