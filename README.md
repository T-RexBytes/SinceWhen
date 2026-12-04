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

## Status

Building milestone **M0 (Setup)**. See [`docs/TASKS.md`](docs/TASKS.md) for the build order and what is done.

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
uv run mypy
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
```

## Licence

The code is released under the [MIT licence](LICENSE). Published editions are not openly licensed; original articles belong to their publishers and are linked and credited.
