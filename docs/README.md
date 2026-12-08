# Since When documentation

Since When is a free automated newspaper, live since 2026-12-07. Its scheduled paper is built without AI and goes live at 8:00 AM IST. Sunday uses the weekly label. The seven-day week view is not built yet.

## Start here

| If you are | Start with |
|---|---|
| A reader | Open [the paper](https://since-when.pages.dev/) or its [mirror](https://t-rexbytes.github.io/SinceWhen/). Read [About](https://since-when.pages.dev/#/about) for how stories are checked. Use [Past editions](https://since-when.pages.dev/#/editions) to find a recent paper. |
| The owner | Read [the handover](HANDOVER.md) for what runs and what you have approved. Use [the runbook](RUNBOOK.md) for previews, publishing and recovery. |
| A developer | Read [the handover](HANDOVER.md), then [the architecture](Architecture.md) and [the process flow](ProcessFlow.md). See [local commands](../AGENTS.md#5-commands) and the block spec for the area you are working on. |
| A coding agent | Start with [the rules at the repository root](../AGENTS.md). Then read [the handover](HANDOVER.md), [the task list](TASKS.md), the task's block spec and the sections it cites. |

## Find a document

| Document | What it covers |
|---|---|
| [IDEA.md](IDEA.md) | Why the paper exists and its editorial rules in plain language. |
| [PRD.md](PRD.md) | Product requirements and their acceptance checks. |
| [TRD.md](TRD.md) | Technical contracts, including schemas, workflows, budgets, security and tests. |
| [ProcessFlow.md](ProcessFlow.md) | How the edition steps fit together. |
| [Architecture.md](Architecture.md) | Where the system runs and how its parts connect. |
| [Theme.md](Theme.md) | Layout, typography, colours and reading states. |
| [CONTENT.md](CONTENT.md) | Fixed reader text, including About, Legal and state messages. |
| [PROMPTS.md](PROMPTS.md) | Prompts and output rules for AI jobs. |
| [SOURCES.md](SOURCES.md) | Seed outlets, source roles and ownership groups. |
| [RUNBOOK.md](RUNBOOK.md) | Setup, daily operation, incident checks and recovery. |
| [HANDOVER.md](HANDOVER.md) | Current behaviour, owner decisions and lessons from live runs. |
| [TASKS.md](TASKS.md) | Requirements, dependencies, acceptance checks and completion status. |
| [AGENTS.md](AGENTS.md) | The same working rules as the root copy. Keep both copies identical. |

Use the handover and task list to check what is built. The PRD defines what the paper must do. The TRD defines how it must work. The Theme defines how it must look.

## Block specs

| Automation | Pipeline and sources | Shared components |
|---|---|---|
| [Scheduler](blocks/scheduler.md) | [A1 Collector](blocks/a1-collector.md) | [AI layer](blocks/ai-layer.md) |
| [Orchestrator](blocks/orchestrator.md) | [A2 Gatekeeper](blocks/a2-gatekeeper.md) | [Stores](blocks/stores.md) |
| [Publisher](blocks/publisher.md) | [A3 Grouper](blocks/a3-grouper.md) | [Reader site](blocks/reader-site.md) |
| [Watchdog](blocks/watchdog.md) | [A4 Verifier](blocks/a4-verifier.md) | [Backups](blocks/backups.md) |
| | [A5 Historian](blocks/a5-historian.md) | |
| | [A6 Editor](blocks/a6-editor.md) | |
| | [A7 Writer](blocks/a7-writer.md) | |
| | [A8 Auditor](blocks/a8-auditor.md) | |
| | [A9 Assembler](blocks/a9-assembler.md) | |
| | [Source Steward](blocks/source-steward.md) | |

`PF`, `AR`, `TH` and `TRD` refer to the process flow, architecture, theme and technical requirements. A section number follows `§`. Requirement IDs such as `FR-BAR-01` are in the PRD. Task IDs such as `T-M1-14` are in the task list.
