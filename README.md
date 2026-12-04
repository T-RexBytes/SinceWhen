# Since When

A free, fully automated newspaper. It publishes at **8:00 AM** and **7:00 PM IST** and prints only stories that independent sources confirm: found in two or more independent places and reported by at least one established outlet. Every story has a sharp headline, three bullets, a short brief and its sources.

Nothing is printed as fact unless two independent outlets state it. Everything else is labelled as a claim or shown as "figures differ", and stories that don't yet meet the bar appear only in **Forming**.

## How it works

| Part | Where it runs |
|---|---|
| Pipeline (collect → check → group → verify → write → audit → assemble) | Python, on GitHub Actions |
| Trigger | Cloudflare Worker cron timers, with GitHub schedules as backup |
| Reader site | Static TypeScript site on Cloudflare Pages, mirrored on GitHub Pages |
| AI writing | Free tiers of several providers with automatic fallback; plain text if all are down |

**Rules decide, AI writes.** Whether a story is printed is decided by rules only. AI drafts the text and the Auditor checks it against the sources: every name and number must appear in them.

It costs nothing to run, uses no analytics or tracking, and stores reader preferences only on the reader's device, only after they agree.

## Site

- Main: <https://since-when.pages.dev> (Cloudflare Pages)
- Mirror: <https://t-rexbytes.github.io/SinceWhen/> (GitHub Pages)

## Status

The current milestone is **M1 (Pipeline without AI)**. M0 (Setup) is done except T-M0-08, the owner task of measuring each provider's free limits.

| | What |
|---|---|
| Done | Schemas, stores, fetch layer, `record` CLI and fixtures, Source Steward setup mode, A1 Collector, A2 Gatekeeper, A3 Grouper (all rules only, no AI), independence, grouping, entity and number rules, local models, source list with RSS feeds, site fonts and styles, site router and data loading, the AI-layer design |
| In progress | Rules for facts and labels (T-M1-13) |
| Next | A4 Verifier (T-M1-14), a live dry run of how many stories pass the bar (T-M1-14a), then T-M1-15 to T-M1-22 (Editor, fallback writer, Assembler, Orchestrator, Publisher, `build.yml`, Steward 429 handling); site pages from T-M3-03 |

Then M2 (AI writing), M3 (reader site), M4 (continuity), M5 (resilience) and M6 (burn-in and launch). The full ordered list is in [`docs/TASKS.md`](docs/TASKS.md).

## Repository

```
pipeline/        Python pipeline (python -m pipeline …)
site/            Reader site (TypeScript + Vite, no framework)
worker/trigger/  Cloudflare Worker that starts each build
config/          Tunable settings
fixtures/        Recorded inputs for offline tests
tests/           Python tests
docs/            Product, technical and design documentation
```

## Security

- The repository is public, so no secrets are ever in code, logs, fixtures or commits.
- Provider and deploy secrets live only in the GitHub environment `production`, which only `main` may use. The one dispatch token, `GH_DISPATCH_TOKEN`, is a Cloudflare Worker secret.
- `main` is protected by a ruleset: changes go through pull requests, and the checks `ci` and `secret-scan` must pass with the branch up to date.
- The leak guard, `.github/workflows/secret-scan.yml`, runs gitleaks (pinned, checksum-verified) over the history and `.github/scripts/check_workflows.py` over the workflows.
- Pull-request runs get no secrets, and tests never use the network.

Details are in `docs/TRD.md` §14 and `docs/RUNBOOK.md`.

## Documentation

| Document | What it covers |
|---|---|
| [`docs/README.md`](docs/README.md) | Map of all documents and how they relate |
| [`docs/IDEA.md`](docs/IDEA.md) | Why Since When exists and the rules of the paper |
| [`docs/PRD.md`](docs/PRD.md) | Requirements and acceptance checks for V1 |
| [`docs/TRD.md`](docs/TRD.md) | Stack, schemas, interfaces, rules, workflows, security, tests |
| [`docs/ProcessFlow.md`](docs/ProcessFlow.md) | What happens, in what order, for every edition |
| [`docs/Architecture.md`](docs/Architecture.md) | Where each block runs and how they connect |
| [`docs/Theme.md`](docs/Theme.md) | How the site looks and reads |
| [`docs/TASKS.md`](docs/TASKS.md) | Ordered task backlog, M0–M6 |
| [`docs/RUNBOOK.md`](docs/RUNBOOK.md) | Setup and day-to-day operations |
| [`AGENTS.md`](AGENTS.md) | How coding agents work in this repository (read first) |

## Development

```bash
# Pipeline (Python 3.12, uv)
uv sync
uv run python -m pipeline.local_models download   # once: fetch the pinned embedding model (network)
uv run ruff format . && uv run ruff check .
uv run mypy pipeline
uv run pytest --cov --cov-report=json
uv run python tests/coverage_gates.py   # coverage gates (TRD §15.5)

# Reader site
cd site && npm ci
npm run lint && npm run typecheck
npm run test           # Vitest, incl. banned-style and banned-HTML rule tests
npm run test:coverage  # Vitest with the coverage gate (TRD §15.5)
npm run e2e            # Playwright + axe (first run: npx playwright install chromium)

# Trigger Worker
cd worker/trigger && npm ci && npm test

# Workflow rules (also part of the secret-scan check)
python .github/scripts/check_workflows.py
```

CI (`.github/workflows/ci.yml`) runs the same checks. Read [`AGENTS.md`](AGENTS.md) before contributing.

## Licence

The code is released under the [MIT licence](LICENSE). Published editions are not openly licensed; original articles belong to their publishers and are linked and credited.
