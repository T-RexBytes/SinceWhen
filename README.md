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

It costs nothing to run, uses no analytics or tracking, and stores reader preferences only on the reader's device, only after they agree.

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

Start with [`docs/README.md`](docs/README.md). Coding agents read [`AGENTS.md`](AGENTS.md) first.

## Development

```bash
uv sync                      # pipeline dependencies (Python 3.12)
uv run pytest                # Python tests
cd site && npm ci            # reader site
cd worker/trigger && npm ci  # trigger worker
```

## Licence

The code is released under the [MIT licence](LICENSE). Published editions are not openly licensed; original articles belong to their publishers and are linked and credited.
