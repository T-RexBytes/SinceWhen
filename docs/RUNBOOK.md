# Since When — Runbook

Setup and daily operation for the paper. Repository: `github.com/t-rexbytes/SinceWhen`.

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
- [x] Create the `data` branch (done in T-M0-06): an orphan branch holding exactly the files in `fixtures/stores/empty/`. Steward setup writes the registry when needed (§2.5)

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

The live Worker already starts the paper. For a registry setup from a local checkout of the stores, use `uv run python -m pipeline steward --mode setup --data-dir data`. A build also runs setup when needed. A scheduled Steward workflow is not built yet. Use the plain preview in §4.1 to check a build.

### 2.6 OpenRouter

Use an OpenRouter key with the free models. `providers.yaml` accepts only named OpenRouter models whose IDs end in `:free`. The checked-in limits are 20 requests a minute and 50 a day.

---

## 3. Measuring free limits (once, then whenever a provider changes)

Free limits change, so they're measured rather than assumed.

For each provider and each model listed in `config/providers.yaml`:
1. Open the provider's console limits page (AI Studio → rate limits; Groq console → Settings → Limits; OpenRouter → docs and credits page; Cloudflare → Workers AI).
2. Each model has its **own pool**. Record its **requests per minute and per day** (`rpm`, `rpd`) and its **tokens per minute and per day** (`tpm`, `tpd`). Workers AI counts **neurons per day** (`npd`, about 10,000 on the free plan). Use `null` for a limit the provider does not set, but every model needs at least one daily limit.
3. Set `limit_kind`: `requests` if the requests-per-day limit runs out first (Gemini), `tokens` if the token or neuron limit does (Groq, Workers AI).
4. Record the **reset**: `resets_at` is a clock time and an IANA zone. Gemini resets at midnight `America/Los_Angeles`, which is 13:30 IST (12:30 IST in US summer time), after the build. Groq and Workers AI reset at 00:00 UTC (05:30 IST), before the build. Each pool serves one build. Config allows `edition_share` up to 0.9, or up to 0.5 if twice-a-day mode returns.
5. Record each model's `name` and its `maker` (the company that made it, not the host). The reviewer is always a different company from the writer.
6. For OpenRouter, pick `:free` models only (the file will not load otherwise) and confirm the account's real daily allowance.
7. Enter them in `providers.yaml` and commit. `tests/test_capacity.py` then checks that every job still fits; if it fails, fix the chains or the limits, do not loosen the test.
8. Reasoning models (gpt-oss on Groq, the OpenRouter model) carry a `request` block in `providers.yaml` that caps their reasoning (`reasoning_effort: low`, or OpenRouter's `reasoning` object). Gemini 3 models carry `thinking_level` (the lowest level each documents; not Gemma), sent as `thinkingConfig`. Check these against the provider's current parameter names when you change the model; config refuses fields a provider does not take.

Last measured by the owner on 2026-12-05. When limits change, recheck these console pages: AI Studio "Rate limit" page (Gemini) and Groq console Settings → Limits.

The Quota Ledger uses configured limits and can further restrict Groq slots from reported request and token headroom.

---

## 4. Daily operation

The paper is live and publishes without AI.

| Time (IST) | What happens |
|---|---|
| 6:17, 6:47 and 7:47 AM | GitHub backup build times. GitHub can start these runs late. |
| 6:30, 7:00 and 7:30 AM | The deployed Cloudflare Worker starts build. A real run exits early if a valid edition is already staged. |
| 8:00 AM | Reader release time. Sunday uses `weekly`, with the normal layout. |
| 8:30 AM | GitHub schedules a post-release Watchdog check. |
| Sunday 10:15 AM | GitHub's snapshot schedule. A successful backup run has yet to be observed. |

The branch's newer Worker adds Watchdog checks at 7:45 and 8:15 AM and a Sunday backup at 9:45 AM. Cloudflare still runs the older build-only Worker. Weekly source checks and The week recap are not built yet.

GitHub can email you on workflow failure if you enable Actions notifications.

### 4.1 Running the live paper
Live since 2026-12-07. the paper is built without AI by the workflow **build** (an AI test paper can be made by hand, below) (`.github/workflows/build.yml`). It reads the sources, prints only stories that independent outlets confirm, and puts them on `https://since-when.pages.dev` (main) and `https://t-rexbytes.github.io/SinceWhen/` (mirror). Every command below can be done in the browser; the `gh` lines do the same from a terminal.

**Switch publishing on and off.** The automatic build and watchdog run when the repository variable `PUBLISH_ENABLED` is `true`. Cloudflare provides the main timer. GitHub provides backup timers that can start hours late. Weekly backups run independently of the publishing switch.
- On: GitHub → the repository → Settings → Secrets and variables → Actions → *Variables* → *New repository variable* → name `PUBLISH_ENABLED`, value `true`. Terminal: `gh variable set PUBLISH_ENABLED --body true --repo T-RexBytes/SinceWhen`
- Off: delete the variable, or set its value to `false`. Terminal: `gh variable delete PUBLISH_ENABLED --repo T-RexBytes/SinceWhen`
- Off stops new papers only. The paper already on the site stays until you take it down (below).

**Run a build by hand.** GitHub → Actions → **build** → *Run workflow*. Leave *edition* empty.
- *dry_run* ticked (the default): a **preview**. Nothing is written to `data` and only the Cloudflare `preview` branch is deployed. Terminal: `gh workflow run build.yml --repo T-RexBytes/SinceWhen -f dry_run=true`
- *dry_run* unticked: a **real publish now** (it also works when `PUBLISH_ENABLED` is off). Terminal: `gh workflow run build.yml --repo T-RexBytes/SinceWhen -f dry_run=false`
- *ai* ticked (an **AI test paper**): builds the edition with the AI writers, to read the real AI text before it is ever published. It works only with *dry_run* ticked and *redeploy* unticked: any other mix fails at the first step. It deploys **nowhere**, not even to the preview site, because its text is not approved. The result is only the `deploy` artifact of the run (kept 1 day) and a note in the run Summary. A scheduled run never uses AI. Only this run reads the provider keys (`GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `CF_AI_TOKEN`, `CF_ACCOUNT_ID` in the `production` environment), and only in one step. Terminal: `gh workflow run build.yml --repo T-RexBytes/SinceWhen -f dry_run=true -f ai=true`. Signed-in GitHub users can download artifacts and read run logs in this public repository.
- A live build usually takes about six minutes. The first one can take longer while it builds the source registry.

**Preview it.** Open the finished run. The *Summary* shows how many stories each section has, which stories were dropped and why, which sources failed and how long each step took. The preview is at `https://preview.since-when.pages.dev`. Check the front page, one story page and the sources of a story before a real publish. The site hides an edition until its release time (8:00 AM IST on its date), so a preview built before 8:00 shows nothing new. To preview earlier, give *edition* yesterday's key (for example `2026-12-06-weekly` for a Sunday, otherwise `-daily`) with *dry_run* ticked: collection uses the current run time, and the edition key gives it an earlier release time. Terminal: `gh workflow run build.yml --repo T-RexBytes/SinceWhen -f dry_run=true -f edition=2026-12-06-weekly`.

**When a morning fails.** A failed build can leave a site showing the previous paper. A failed **watchdog** run after release means the saved edition or at least one site failed its checks at that time. The run says what was missing and whether it asked for a repair. Check both site links again before taking action, since a repair may have finished in the meantime.
1. Actions → **build** → open the failed run → read the red step and the Summary.
2. A single failed source is normal and does not fail the build. A result of "nothing printed" means the build had no Print story with usable plain copy in the final layout. A failure in "Deploy to Cloudflare Pages" is usually the `CF_API_TOKEN` (Settings → Environments → production).
3. If the edition is still missing and no repair is running, go to Actions → **build** → *Run workflow* with *dry_run* unticked. The later Cloudflare build times can start another build. The GitHub Watchdog schedule can also request a repair. The watchdog can ask once for a rebuild and once for a redeploy per edition.
4. If the Cloudflare deploy worked but a later job failed:
   - the `data` commit failed: run it again the plain way (step 3). It rebuilds and commits.
   - the GitHub Pages mirror failed: once the `data` commit has succeeded, a plain rerun only says "already staged" and does not repair the mirror. Run **build** with **redeploy** ticked and *dry_run* unticked instead. Terminal: `gh workflow run build.yml --repo T-RexBytes/SinceWhen -f dry_run=false -f redeploy=true`

**Take a story or the site down.** Readers ask for removal on the GitHub Issues page: `https://github.com/T-RexBytes/SinceWhen/issues`. To act:
- *One story:* On `data`, open `archive/editions/<edition-key>.json`. Remove the story from Trending, its section or Forming and adjust `stats.printed` or `stats.forming`. For a printed story, update the archive index entry's `printed` count too. If this removes the last printed story, remove the edition from the index. After saving the changes, run **build** with *redeploy* ticked and *dry_run* unticked. Invalid indexed editions stop the deploy.
- *A whole edition:* on the `data` branch edit `archive/index.json` and delete that edition's entry; then run **redeploy** as above. The site falls back to the newest edition left.
- *The whole site:* switch publishing off (above), set `archive/index.json` on `data` to `{"schema_version": 1, "editions": []}`, then run **redeploy**. The site then shows that no edition is out yet. To put back a saved edition, restore its valid index entry and redeploy. Switching publishing on allows automatic builds to make new editions.
- *Fastest, whole site:* Cloudflare → Workers & Pages → `since-when` → Deployments → open an older deployment → *Rollback*. This hides the newest paper for a moment but the next build puts it back, so also switch publishing off.

### 4.2 README front-page picture

After a successful build on `main`, **front-page** waits until 8:02 AM IST if needed, then checks the GitHub Pages mirror for today's edition for up to 15 minutes. A fresh picture replaces the contents of `readme-assets`. If today's edition is still missing, the previous picture stays up. [Picture](https://raw.githubusercontent.com/T-RexBytes/SinceWhen/readme-assets/front-page.png)

To refresh by hand, open GitHub → Actions → **front-page** → *Run workflow* on `main` after the paper is live. To remove the picture, disable **front-page**, cancel any active run, delete `readme-assets`, and remove the picture link from the README if present.

---

## 5. When something goes wrong

### 5.1 The previous paper is still showing
1. On GitHub, open Actions → **watchdog**. Read the failed check and see whether it started a repair.
2. Open Actions → **build** to see the latest build or redeploy. Follow §4.1 if the edition is still missing after that run finishes. A retry rebuilds the edition when there is no staged copy.
3. Automatic publication of a delayed notice is not built yet. Use the GitHub run to check the paper's status.

### 5.2 An edition looks wrong (a story shouldn't be there, a fact is off)

Find the story ID in the `#/story/<id>` address. The edition JSON on `data` holds the story, source links, counts and any fact labels. The Actions build log and Summary show rule events, counts and drops. The Run Log stores step totals and source errors. Per-story Auditor notes and a replay command are not built yet.

Report the story ID and the problem in an issue. Follow §4.1 if a story needs to come down.

### 5.3 A provider stopped working or changed its free tier

Check the AI preview's Summary or `steps[].ai.by_provider` in a locally staged Run Log. The live build uses no provider keys and leaves its ledger alone. In a manual preview the router can try later slots. Re-measure the configured limits as in §3 if they have changed.

### 5.4 Quality level is often above 0

Live runs use level 4 for plain text. AI previews can pick levels 0–3 according to the ledger and the configured estimates. They also use level 4 if every draft falls back. The build Summary shows how many drafts passed the Auditor.

### 5.5 A source keeps failing

Check the source in the build Summary and the configured seed in `config/seed_sources.yaml`. A build can refresh the registry by running setup. Weekly health tracking and automatic demotion are not built yet.

### 5.6 A store is corrupted
The GitHub snapshot schedule is Sunday at 10:15 AM IST. A successful backup run has yet to be observed. A manual `backup` run defaults to `dry_run`. It verifies a local archive without publishing a release or changing the branch.

The build tries its last good copies first. If it still fails and a whole-branch restore is needed, a backup brings the `data` files back to the date shown on the release. Stories and store changes added later may be absent until rebuilt.

1. Switch publishing off (§4.1) and wait for running **build** and **backup** jobs to finish. A failed **backup** means GitHub could not complete the release, verification or branch update. Open its failed step before choosing a backup.
2. On GitHub, open **Releases** and choose the newest usable `snapshot-YYYY-MM-DD`. Download the attached `data.tar.gz` from **Assets** and copy the 40-character value after **Data tree** in the release notes. Keep the archive intact.
3. Open a terminal in a clone of the repository with `main` checked out, Git configured with your usual author identity, and permission to push to `data`. Run the command below with your download path and tree value. The command checks the backup and adds it as a new `data` commit. If `data` changes during restore, the push stops and you can review the new change before retrying.

   ```sh
   python -m pipeline.restore_snapshot "path/to/data.tar.gz" TREE_VALUE
   ```

4. Check the `data` branch on GitHub. To show the restored archive on both sites, run **build** with *redeploy* ticked and *dry_run* unticked. Check both sites, then switch publishing on again.

### 5.7 Scheduled runs stopped
- Cloudflare → Workers → the trigger Worker → logs: are dispatches failing? Usually an expired `GH_DISPATCH_TOKEN` (§6.4).
- GitHub can disable workflows that have a schedule after 60 days with no repository activity. A disabled workflow cannot be started by the Worker either.
- On GitHub, open **Actions** and select **build**, **watchdog** and **backup** in turn. If the page shows a disabled-workflow banner, click **Enable workflow**. You can also use the workflow's menu to enable it. The next Worker time can then start it again.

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
| Builds finish close to release | Check step timings, workflow start time and the timer source. `schedule.yaml` does not move workflow or Worker cron times. |
| Rankings feel wrong | `sections.yaml` scoring weights |

Change one setting at a time and check the following editions.

### 6.4 Key rotation
| Key | When |
|---|---|
| `GH_DISPATCH_TOKEN` | Before it expires (calendar reminder); create a new one with the same scope, update the Worker secret, delete the old one |
| AI keys, `CF_API_TOKEN` | Yearly, or immediately if exposed |

If any secret is exposed: revoke it at the provider first, then create a new one and update the secret.

### 6.5 Live smoke test
A manual check that the real providers, the AI fallback chains and live collection work (T-M2-20). It uses the real keys of the `production` environment, so it is never run by a pull request or a schedule.

**Run it** from the Actions tab (workflow `smoke`, choose a stage) or:

```
gh workflow run smoke.yml -f stage=all     # providers, chains, collect or all
gh run watch                               # wait for it
gh run download <run-id> -n smoke-reports  # fetch the reports
```

**One slot or a candidate OpenRouter model.** Set `stage=providers` and `only=<slot>` to test a single slot. The `only` and `openrouter_model` inputs work only with the `providers` stage; any other stage exits with code 2 before anything runs. `openrouter_model` also needs `only` to be empty or `openrouter/main`. It replaces the configured name of `openrouter/main` in memory for the smoke run. For example, to try a candidate model:

```
gh workflow run smoke.yml -f stage=providers -f only=openrouter/main -f openrouter_model=<id>:free
```

Use a free model ID in the form `vendor/model:free`. Both inputs reach the shell through `env:` and are validated again by the CLI. A malformed value exits with code 2 before any smoke stage runs. Each stage's `report.md` and `report.json` record the slot, configured ID and candidate ID. Locally, use `--stage providers --only openrouter/main --openrouter-model vendor/model:free` with `--out`.

Locally: `python -m pipeline smoke --stage all --out smoke-out` with the provider keys in the environment. To test one model slot, use `python -m pipeline smoke --stage providers --out smoke-out --only groq/qwen` (`--only` and `--openrouter-model` work only with `--stage providers`). `--out` must be a new or empty folder, never the repository or one of its parents (exit 2). Time limits are in `config/budget.yaml` under `smoke:`; the Steward's setup run stops between seeds when its limit passes, and seeds not reached are reported as not tried. Every case in the `chains` report lists each provider call and each router attempt (see `chains` below).

**Stages:**
- `providers`: every named model slot answers one real job (the job's real prompt, filled from `fixtures/ai/<job>/input.json`), with the one repair call, decoded and checked against the full schema.
- `chains`: each of the 8 jobs runs three times through the real router: normally, with its first usable slot forced to fail, and with its first two forced to fail. The next slot must serve each time. Then three writer-independence checks: a `write_story` result (whichever slot serves) is reviewed by `review_story` with the writer's provider and maker excluded; the same with a Google writer (the slots before it are forced to fail) whose reviewer must be neither provider `gemini` nor maker `google`; and with an OpenAI-maker writer on Groq whose reviewer must not be maker `openai` (the same maker on OpenRouter or any other host counts as the same maker). A check that has no usable writer slot is BLOCKED with the reason. A slot is forced to fail by a wrapper that raises before any network call.

  What each `chains` case records in `chains/report.json` (`checks[].data`): `trace`, one row per provider call (`slot`, `kind` call/retry/repair, `outcome` ok/failed/rate_limited/forced_failure, tokens, `latency_ms`); `attempts`, one row per router attempt from its `ai.attempt` log line (`slot`, `attempt`, `kind`, `outcome`, `error` = exception class name, `status` = HTTP status, `latency_ms`, tokens, `repaired`, `forced`; `error` and `status` are null when the router did not log them); and, for a case that succeeded, `output`, the decoded result (AI text written from the synthetic fixtures). Independence checks add `writer_trace` / `writer_attempts` and the reviewer's `output`. Strings are cut at 1000 characters and a report file at 256 000 bytes. The one value kept under a `raw` key is a short figure string such as "40 billion" (at most 40 characters, digits, currency marks and scale words only); anything else under `raw` is dropped.

  To re-run one slot cheaply: `python -m pipeline smoke --stage providers --out <new folder> --only <slot>` tests just that slot once (`--only` works only with the providers stage; the chains stage always runs every job).
- `collect`: in a throw-away copy of the empty stores, the Steward's setup run builds the registry from the seed list, then A1, A2 and A3 run on the real feeds with no AI. It reports sources tried and working, items per source and section, A2 drops, A3 candidates and doubtful groups (up to 5 titles per section), each step's time against its `budget.yaml` budget, and what would call AI.

**Read `summary.md` first** (one table: stage, check, status, detail; then calls and tokens per slot against each pool). Per-stage detail is in `<stage>/report.md` and `report.json`. Exit code 0 means every check passed; 1 means at least one did not; 2 means a usage or configuration error (nothing ran).

| Status | Meaning | What to do |
|---|---|---|
| PASS | The check held | Nothing |
| FAIL | It ran and did not hold: the detail has the error class (a bad model id gives `ProviderRequestError`, a reply that never validates gives `InvalidOutput`, a different slot serving gives "served by X, expected Y") | Fix the model name or limits in `providers.yaml`, or the prompt or provider client, then re-run that stage |
| BLOCKED | It could not be made: a slot has no model name, or no key, so there is nothing to fall back to | Set the name in `providers.yaml` or add the secret to the `production` environment |
| SKIPPED | A slot was not tested because its provider secret is not set; the detail names the variable | Add the secret |

**Quota cost.** The full smoke test makes about 36 provider calls across the providers and chains stages before retries or repairs. Availability and failures affect the number. `summary.md` reports actual calls and tokens against configured pool limits. Run it away from the build window.

**What is kept.** The reports are one workflow artifact (`smoke-reports`) deleted after 1 day, and nothing is ever committed. The repository is public and any signed-in GitHub user can download artifacts, so a report holds only item IDs, URLs, titles cut at 280 characters, counts, timings, error class names and AI text written from the synthetic fixtures. Secret values, request headers, prompts, raw provider replies, article text and URLs that contain the account ID are removed before writing, and every written file is read back and removed if it still holds a secret.

---

## 7. Where to look

| Question | Look at |
|---|---|
| Did the edition build on time? | Actions → build run; `logs/<key>.json` (`started_at`, `staged_at`) |
| Why was a story in Forming? | Edition record if shown, and the build's A4 log |
| How much AI was used? | AI preview Summary. A local staged log records `steps[].ai`. |
| What sources are in use? | `registry/sources.json` |
| What's live right now? | Published `data/index.json` and edition files on each site |
