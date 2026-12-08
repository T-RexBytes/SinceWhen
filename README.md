<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/assets/masthead-dark.svg">
  <img src=".github/assets/masthead-light.svg" alt="Since When. Checked news, once a day." width="1120" height="266">
</picture>

[![ci](https://github.com/T-RexBytes/SinceWhen/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/T-RexBytes/SinceWhen/actions/workflows/ci.yml) [![secret-scan](https://github.com/T-RexBytes/SinceWhen/actions/workflows/secret-scan.yml/badge.svg?branch=main)](https://github.com/T-RexBytes/SinceWhen/actions/workflows/secret-scan.yml) [![MIT licence](https://img.shields.io/badge/licence-MIT-555555)](LICENSE) [![Code of conduct](https://img.shields.io/badge/code_of_conduct-read-555555)](CODE_OF_CONDUCT.md) [![Live paper](https://img.shields.io/badge/live_paper-read-255642)](https://t-rexbytes.github.io/SinceWhen/)

Since When is a free newspaper that makes itself. Every morning it reads dozens of news outlets, keeps the stories that more than one independent place has found, and links you to the original reports.

<p align="center">
  <a href="https://t-rexbytes.github.io/SinceWhen/"><img src="https://raw.githubusercontent.com/T-RexBytes/SinceWhen/readme-assets/front-page.png" alt="The front page of the latest Since When paper. Open the live site to read it as text." width="820"></a>
</p>

<p align="center">
  <strong><a href="https://t-rexbytes.github.io/SinceWhen/">Read today's paper</a></strong> &nbsp;·&nbsp; <a href="https://since-when.pages.dev">second address</a><br>
  <sub>This picture is replaced every morning after the 8:00 AM IST paper. Headlines come from the linked outlets.</sub>
</p>

## Why it is different

| | |
| --- | --- |
| **Two independent places** | A story must be found in at least two independent places. At least one must be an established outlet that reports it. Copies of the same wire report count once. |
| **Original sources** | Printed stories link to the outlets behind them. **Still forming** may show stories with too little independent coverage to print. |
| **Room to be brief** | A story can be as short as a headline and source links. The paper can run fewer stories when fewer pass the checks. |

## How a story gets in

```mermaid
flowchart LR
    A[Read feeds] --> B[Filter reports]
    B --> C[Group reports about the same event]
    C --> D[Check independent coverage]
    D -->|Pass| E[Check headline and excerpts]
    E -->|Pass| F[Print with source links]
```

## What you will never find here

No ads, accounts or paywall on the paper. The news filter removes items it identifies as opinion, clickbait or sponsored content.

## At a glance

| | |
| --- | --- |
| **Cost** | Free to read. Free to run. |
| **Schedule** | 8:00 AM IST every day. Sunday carries the weekly label. A week in review is not built yet. |
| **Language** | English. |
| **Hosting** | GitHub Actions builds the paper. Cloudflare Pages and GitHub Pages serve it. |
| **AI** | The live paper is built without AI. |
| **Tracking** | None. |

## Good to know

The paper is automated and can get things wrong. Read the linked sources. The original articles belong to their publishers, and editions are not openly licensed.

To report a mistake, include the edition or story link and what needs correcting. [Open a GitHub issue](https://github.com/T-RexBytes/SinceWhen/issues/new).

## Run it yourself

From the repository root, use uv and Node.js LTS to build a local preview from public feeds. It needs no secrets. Open `http://127.0.0.1:8000` after the build. The preview shows today's edition from 8:00 AM IST.

```sh
uv sync --locked
uv run python -m pipeline.local_models download
npm --prefix site ci --ignore-scripts
npm --prefix site run build
uv run python -m pipeline build --data-dir fixtures/stores/empty --dry-run --no-ai
uv run python -m http.server --bind 127.0.0.1 --directory deploy
```

**Contributing** · Start with the [contribution guide](CONTRIBUTING.md).

**Security** · Use the [private reporting guide](SECURITY.md).

**Code of conduct** · Read the [community rules](CODE_OF_CONDUCT.md).

**Licence** · The code uses the [MIT licence](LICENSE).

For everything else, see the [documentation](docs/README.md).
