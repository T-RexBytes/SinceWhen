# Since When — Documentation

Everything needed to build, run and maintain **Since When**: a free, fully automated newspaper that publishes twice a day (8:00 AM and 7:00 PM IST) and prints only stories that independent sources confirm.

This folder becomes `docs/` in the repository **`github.com/t-rexbytes/SinceWhen`** (owner: Sourish Panda). At setup (M0), `AGENTS.md` is also copied to the repository root.

---

## Start here

| If you are… | Read, in order |
|---|---|
| **The owner** | `IDEA.md` → `PRD.md` → `RUNBOOK.md` |
| **A coding agent** | `AGENTS.md` → `TASKS.md` → the block spec for your task in `blocks/` → the sections it references |
| **Reviewing a design change** | `Theme.md` → `CONTENT.md` |
| **Reviewing AI behaviour** | `PROMPTS.md` → `blocks/ai-layer.md` |

---

## The documents

### Product
| File | What it answers |
|---|---|
| `IDEA.md` | Why Since When exists and what it is: the rules of the paper in plain words |
| `PRD.md` | What must be true for V1 to count as done: numbered requirements (`FR-…`, `NFR-…`), each with an acceptance check |
| `CONTENT.md` | Every piece of fixed text on the site: About, Disclaimer, Privacy Policy, AI policy, state messages |

### Design of the system
| File | What it answers |
|---|---|
| `ProcessFlow.md` | What happens, in what order, for every edition (diagrams of every block, backups) |
| `Architecture.md` | Where each block runs and how they connect (GitHub, Cloudflare, free AI providers) |
| `TRD.md` | The exact technical contracts: stack, schemas, interfaces, rules, workflows, budgets, security, tests |
| `PROMPTS.md` | The AI prompts for all 8 AI jobs, with their rules and examples |
| `Theme.md` | How the site looks and reads: fonts, colours, layout, components, both themes |

### Building and running
| File | What it answers |
|---|---|
| `AGENTS.md` | How coding agents work in this repo: rules, commands, where to look |
| `TASKS.md` | The ordered task backlog for milestones M0–M6, each task tied to requirement IDs |
| `blocks/` | One detailed spec per block (18 files) |
| `RUNBOOK.md` | One-time setup, measuring free limits, and day-to-day operations (delays, replays, key rotation) |
| `SOURCES.md` | The starting source list with roles, sections and owner groups |

### Block specs (`blocks/`)
| Automation | Agents | Shared |
|---|---|---|
| `scheduler.md` | `a1-collector.md` | `ai-layer.md` |
| `orchestrator.md` | `a2-gatekeeper.md` | `stores.md` |
| `publisher.md` | `a3-grouper.md` | `reader-site.md` |
| `watchdog.md` | `a4-verifier.md` | `backups.md` |
| | `a5-historian.md` | |
| | `a6-editor.md` | |
| | `a7-writer.md` | |
| | `a8-auditor.md` | |
| | `a9-assembler.md` | |
| | `source-steward.md` | |

---

## How the documents relate

```mermaid
flowchart TD
    IDEA["IDEA.md<br/>why and what"] --> PRD["PRD.md<br/>requirements"]
    IDEA --> PF["ProcessFlow.md<br/>order of work"]
    PF --> AR["Architecture.md<br/>where it runs"]
    AR --> TRD["TRD.md<br/>exact contracts"]
    PRD --> TRD
    IDEA --> TH["Theme.md<br/>look and read"]
    TH --> CT["CONTENT.md<br/>site text"]
    TRD --> PR["PROMPTS.md<br/>AI prompts"]
    TRD --> BL["blocks/<br/>one spec per block"]
    PRD --> TK["TASKS.md<br/>build order"]
    BL --> TK
    TK --> AG["AGENTS.md<br/>how agents work"]
    AR --> RB["RUNBOOK.md<br/>setup and operations"]
    AR --> SR["SOURCES.md<br/>starting sources"]
```

---

## Reference conventions

| Shorthand | Means |
|---|---|
| `PF §x` | `ProcessFlow.md`, section x |
| `AR §x` | `Architecture.md`, section x |
| `TH §x` | `Theme.md`, section x |
| `TRD §x` | `TRD.md`, section x |
| `FR-XXX-NN`, `NFR-NN` | Requirement IDs in `PRD.md` |
| `T-Mn-NN` | Task IDs in `TASKS.md` |

**Source of truth when documents disagree:** `PRD.md` for *what*, `TRD.md` for *how*, `Theme.md` for *look*. A disagreement is a bug: fix the other document in the same change.

---

## Decisions log

| Decision | Where |
|---|---|
| Name: Since When | `IDEA.md` |
| Two editions: 8:00 AM and 7:00 PM IST, built in the 1.5 hours before | `PRD.md` FR-SCH-01/02 |
| The bar: found in 2+ independent places + reported by an evidence outlet | `PRD.md` FR-BAR-01 |
| Headlines: sharp, never false | `PRD.md` FR-CNT-02 |
| 7-day retention | `PRD.md` FR-CON-04 |
| ₹0 forever, no custom domain, no analytics | `PRD.md` NFR-03/04 |
| Hosting: GitHub Actions + Cloudflare Worker trigger + Cloudflare Pages, GitHub Pages mirror | `Architecture.md` §1 |
| Pipeline in Python; site in TypeScript + Vite, no UI framework | `TRD.md` §1 |
| Reader preferences in opt-in device storage, not cookies | `TRD.md` §11.4 |
| Code under MIT; editions not openly licensed | `PRD.md` FR-LEG-05 |

## Open items

| ID | Item |
|---|---|
| OPEN-01 | Contact method for removal requests (before launch) |
| OPEN-02 | ~~Free subdomain availability on both hosts~~ Resolved 2026-12-04: `since-when.pages.dev` and `t-rexbytes.github.io/SinceWhen` (`CONTENT.md` §7) |

## Parked for later updates
- Whether official primary sources count as verification for Tools & Agents and Research
- An optional "new edition" reminder through another channel
