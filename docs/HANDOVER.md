# Since When: handover for the next AI or developer

Written 2026-12-08. Read this after `AGENTS.md` and before picking a task. It says what runs today, what was learned the hard way, and what to do next. Update it whenever one of those changes.

## 1. What runs today

- One paper a day at 8:00 AM IST, and a weekly edition on Sunday. Built **without AI**, at no cost, with no computer of the owner involved.
- **Timer:** the Cloudflare Worker `since-when-trigger` (`worker/trigger/`) starts `build.yml` at 6:30, 7:00 and 7:30 AM IST. The first run builds; the others see the day is staged and stop. GitHub's own schedule is only a backup: on 2026-12-07 it started 9 hours late.
- **Path of a build (about 6 minutes):** A1 collect → A2 gate → A3 group → A4 verify (the bar) → plain text (A8) → A6 layout → A9 assemble → publish to Cloudflare Pages → commit the stores to `data` → GitHub Pages mirror.
- **Off switch:** the repository variable `PUBLISH_ENABLED`. Operations are in `RUNBOOK.md` §4.1.
- The timer needs the Worker secret `GH_DISPATCH_TOKEN`, a GitHub token that **expires**. When it does, the Worker cannot start anything (`RUNBOOK.md` §6.4).

## 2. Rules the owner has decided

Do not change these without the owner's written yes.

1. A story prints only when it is found in **2 independent places**, at least one of them an evidence outlet (FR-BAR-01). No backup, AI or ranking may change that decision.
2. AI never decides what is true. It may only write from labelled facts, and the Auditor checks it.
3. AI text goes live only after the owner has read and approved a sample paper (T-M2-12). Until then `_require_ai_preview` in `pipeline/orchestrator.py` allows `--ai` only with `--dry-run`.
4. Without AI, a story may print as a headline with its source links and 0 to 3 sentences of up to 140 characters. A story that would have no text may show one sentence of up to 240 characters (owner, 2026-12-08; in branch `quality/plaintext`, not merged yet).
5. Without AI, a number may stand in a headline only when 2 independent outlets state it.
6. Without AI, a story that was already printed prints again only when 2 independent outlets report a new number or name.
7. An "Official announcement" label for single-source company news is **not approved**.
8. Free services only. No secrets in the repo, the logs or the artifacts. No real article text in tests or docs.
9. No AI attribution in commits or pull requests. Commit with the GitHub noreply address.
10. Plain language and no emojis when writing to the owner, who is not a programmer.

## 3. What was learned

**Choosing stories**
- The most common reason a big story is missing: its reports are worded differently, so A3 does not join them and each looks like a single-outlet story. On 2026-12-07, 650 reports became 608 stories. Look here first, with `tools/quality_sample.py`.
- A wrong join is worse than a missed one, because it can falsely confirm a story. Tune on one saved day, check on another, and accept no wrong join. A change that named the topics of one day was rejected: rules must be general.
- Plain headlines are copied from outlets and must pass 7 checks. Good stories are lost when one headline is too long and the other has a number only one outlet states. AI headlines should solve this, so a Print story without plain text should still be offered to the writer when AI is on (not built).
- Doubtful A3 links are safe as a **ranking** signal (how widely is this covered?), never for counting outlets.
- Everyday words such as "update", "unveiled" and "agent" put world news in Tech when they count on their own.

**What the reader sees**
- The story page draws only the brief, not the card's sentences (`site/src/render/story.ts`). Without AI most stories have no brief, so on 2026-12-08 all 16 story pages showed only a headline and sources, and 6 stories had no text on the front page either.

**Counting outlets**
- The same agency report under two headlines is one place. A4 looks for agency credits and copied text in the article pages. Counting may only ever merge places, never split them.

**AI**
- Free models are often overloaded. In the first AI test paper (2026-12-07, 11:23 PM IST) Gemini answered 503 to 37 fact-extraction calls, and only 5 stories got facts.
- That paper had 0 AI stories. The writer had about 4 single-outlet claims per story, was asked for about 150 words, and padded; the Auditor rejected every draft. Fit the length to the facts. Do not loosen the Auditor.
- Groq allows 8,000 tokens a minute per model, so reviews need pacing.
- The Auditor's rules catch unsupported words, names, numbers, quotes and a dropped "not". A wrong action or subject built from supported words is caught only by the AI reviewer. Test that reviewer with deliberately wrong drafts before AI goes live.

**Engineering**
- The build has no checkpoints: a failed build is simply run again (T-M1-18 is partly done on purpose).
- Tests that use a frozen clock and the router need the clock to move, or every call falls into one minute of quota.
- The browser test about the exact story time failed once and passed on a re-run. Re-run it before suspecting your change.

## 4. How to work here

1. Branch from `main`, one change per pull request. `main` accepts only pull requests with `ci` and `secret-scan` green and the branch up to date.
2. Run what CI runs (`AGENTS.md` §5 and `.github/workflows/ci.yml`).
3. For anything that changes which stories print or where they appear: `capture` a day, `show` it, change the code, compare. Report the stories gained, lost and moved, with headlines, to the owner (not in the repo).
4. After merging, start `build.yml` with *dry_run* ticked and look at the preview and the Summary. Not between 6:15 and 8:00 AM IST: runs share one queue with the morning paper.
5. Changes to the bar, fact labels, independence, story matching or the Auditor need a second, separate review: give the diff to another AI and ask it only for ways to print something false.

## 5. What to do next, in this order

`TASKS.md` is the full list. Check open branches and pull requests first: on the evening of 2026-12-08 `quality/aifit` (PR 53), `quality/plaintext` and `continuity/history` were finished but not merged, in that order. `quality/matching2` (not reviewed), `quality/reviewer-test` and `continuity/memory` were unfinished. The watchdog and backup code is merged, but Cloudflare still runs the old timer without them.

| # | Work | Difficulty | Why |
|---|---|---|---|
| 1 | Story matching (A3) | Hard, bar-critical | Brings back the biggest lost stories |
| 2 | Story memory wired in (T-M4-01 to 03, T-M5-06) | Medium | No repeated stories, and updates are marked |
| 3 | Re-check unconfirmed stories (T-M4-05) | Hard, bar-critical | A story prints when a second outlet confirms it later |
| 4 | AI chain that yields approved stories, then a new test paper for the owner (T-M2-10, T-M2-12) | Hard | Better headlines and text |
| 5 | Watchdog and weekly backup (T-M5-03, T-M5-05) | Medium | Repairs a missed morning and emails the owner |
| 6 | Sunday week view (T-M4-06, T-M3-12) | Medium | The weekly paper is a normal day's paper so far |
| 7 | Weekly source check (T-M5-04) | Medium | Replaces dead feeds |
| 8 | Update labels and "since your last visit" (T-M4-04) | Easy | |
| 9 | `site.yml`, accessibility and speed gates (T-M3-10, T-M3-11) | Easy | Site changes go live without waiting for a paper |
| 10 | Failure tests, security pass, launch gates (T-M5-07, T-M5-08, M6) | Medium | |

## 6. Prompts to paste

**Any task**
> Read AGENTS.md, then docs/HANDOVER.md, then the row for task T-XX-XX in docs/TASKS.md and its block document. Do only that task. Never weaken the two-outlet rule, the fact labels or the Auditor. Write the tests with it, use no network in tests, and run all the checks. Then open one pull request and tell me in plain language what changed, what you tested and what could go wrong.

**The paper did not appear**
> Read docs/HANDOVER.md section 1 and docs/RUNBOOK.md sections 4.1 and 5. Today's paper is missing at https://t-rexbytes.github.io/SinceWhen/. Find out why from the GitHub Actions runs and, if you can see it, the Cloudflare Worker since-when-trigger. Change nothing yet. Tell me the cause in plain language and the safest way to publish today's paper.

**The paper is dull or misses big stories**
> Read docs/HANDOVER.md section 3. Run tools/quality_sample.py capture and show. List the big stories of the day that did not print and the exact rule that stopped each one. Suggest the smallest general fix. Change nothing until I agree.

**Review a risky change**
> Review this pull request only for ways it could print something false: one report counted as two outlets, two events joined as one, a claim shown as a fact, or an Auditor check that no longer runs. Try to build an example that breaks it. Do not comment on style.

**AI test paper**
> Read docs/HANDOVER.md sections 2 and 3 and RUNBOOK 4.1. Start build.yml with ai and dry_run ticked, not between 5:00 and 8:00 AM IST. Download the deploy artifact, and compare every AI story with its sources. Tell me how many stories the AI wrote, how many fell back to plain text and why, and every sentence you could not verify. Do not switch AI on.

## 7. What an outside reader suggested (2026-12-08)

An AI with no access to the code judged screenshots and the text of the live site (paper of 2026-12-07). These are suggestions, not decisions: ask the owner before changing the look or the fixed text (`Theme.md`, `CONTENT.md`, `PRD.md`).

1. One event was printed four times. Merge it into one story with a short timeline.
2. Several stories had a headline and no text, and three sections were empty. Hide empty sections, in the menu too, and set headline-only stories in a compact list.
3. The site never says what it is. Add one line under the name, and an About link at the top.
4. The story page shows less than the front page: the bullets are missing there. Show them, and the facts and labels when there are any. "Report from X" says nothing.
5. Profiles, analysis and predictions slipped in, against the paper's own rules.
6. On a phone, the header and the "Remember" question fill a third of the first screen, and the menu is cut off without a hint to scroll.
7. Headline size follows position, not importance. The right half beside the lead story is empty.
8. Times mix "17h ago" with "Yesterday, 10:51 PM". Use one fixed format and name the time zone.
9. Copy: mixed headline case, two spellings of one name, stray spaces before commas, two bullets saying the same thing, missing background.
10. Little brings a reader back: no RSS, no link to yesterday's paper, no "still developing" block.
11. Small grey text is hard to read, and it carries the trust information.
12. "NEW" on every story says nothing. The theme button and the Settings panel seem to disagree. The marked menu tab did not always match the section on screen (check by hand: the screenshots were made by a script).
