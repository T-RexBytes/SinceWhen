# Since When: the plan from here

Written 2026-12-08 for the owner and Codex. Read `AGENTS.md`, then `HANDOVER.md`, then this file. It has three parts: the **news rules** (§2 to §5), the **look of the paper** (§6) and the **work in order, with prompts to paste** (§7).

The owner asked on 2026-12-08 for the one-source rule, the closed sections and Sports. The exact details below are a proposal. Each package that changes what prints ends with a trial paper, and the owner says yes before it goes live. Until a package is merged, `PRD.md` describes what is true today. The package updates `PRD.md`.

## 1. What was wrong with the paper of 8 December

| What the reader saw | Cause | Fixed by |
|---|---|---|
| Open a story: only a headline and sources | `site/src/render/story.ts` draws only the AI brief. Without AI there is no brief, so all 16 story pages were empty. The bullets exist but only the front page draws them. | Package 1 |
| 6 of 16 stories had no text anywhere | The plain-text step found no sentence that passed its checks. The fix is finished in branch `quality/plaintext` but not merged. | Package 0 |
| Tools & Agents and Research were empty | Few such stories are reported by two outlets on the same day | Package 2 |
| Ordinary news is missing | 639 stories found, 618 held back. Two reasons: the same event worded differently is not joined (Package 3), and simple events need a second outlet (Package 6) | Packages 3 and 6 |

Real summaries, written in the paper's own words, need AI switched on (Package 5). Packages 0 and 1 give every story page its sentences before that.

## 2. How a news item gets into the paper

| Step | Question | Where | If the answer is no |
|---|---|---|---|
| 1 Scout | Is it in a feed on our source list, from the edition's time window? | A1 | Not seen |
| 2 Gate | Is it news? Not opinion, advert, quiz, video, live blog, rumour column, betting tip | A2 | Dropped, reason logged |
| 3 Group | Which other reports are about the same event? When in doubt, keep them apart | A3 | Stays on its own |
| 4 Lane | Open, Standard or Careful? (§3) Rules only, never AI | A4 | Standard |
| 5 Bar | Does it have the outlets its lane needs? | A4 | Forming |
| 6 Memory | Is it new, or a real update of a story printed in the last 7 days? | A5 | Not printed again |
| 7 Text | Is there at least one checked sentence? (§5) | A7, A8 | Goes to "In brief" |
| 8 Place | Which section and how high? (§4) | A6 | Over the cap: left out |
| 9 Publish | Does the whole paper pass validation? | A9 | Yesterday's paper stays |

## 3. The three lanes: how many outlets a story needs

"It really happened" cannot be the test, because a false report also says it happened. The test is: **if this report were wrong, would it hurt someone or mislead readers about something serious?**

| Lane | For | Needs | Reader sees |
|---|---|---|---|
| **Open** | Simple public events from the closed list in §3.1 | 1 trusted outlet | "One source: BBC Sport" |
| **Standard** | Everything not in another lane | Today's bar: 2 independent places, at least 1 an evidence outlet | "3 sources" |
| **Careful** | Anything with a warning sign from §3.2 | 2 independent **evidence** outlets. A discovery source does not count | "3 sources" |

Order of the decision: a warning sign makes it Careful. Otherwise an Open type with every condition met makes it Open. Otherwise Standard. If the program is unsure, it is never Open.

### 3.1 Open: the closed list

| Type | Example (invented) | Start |
|---|---|---|
| `sport_result` | "Rovers beat United 2-1 in cup final" | Stage 1 |
| `sport_official` | Squad, calendar or signing **announced by** the club, team or governing body | Stage 1 |
| `product_release` | A named company releases a product or version that is available now or has a date | Stage 1 |
| `space_milestone` | A space agency or launch company completes a launch, landing or docking | Stage 1 |
| `public_event` | A scheduled opening, ceremony, award or summit took place | Stage 2 |
| `measured_event` | An official agency measured an earthquake or a record temperature (no casualties) | Stage 2 |
| `official_decision` | A central bank sets a rate, a parliament passes a law | Stage 2 |

Stage 2 starts after 7 papers with no wrong Open story, and only with the owner's yes.

An Open story must meet **all** of these:
1. The outlet is marked `solo_types: [...]` for that type in the source list. Evidence role, tier 1, readable without paying. Company blogs never qualify (FR-SRC-03).
2. The headline **and** the article's first paragraphs state the event as finished or officially announced. "Set to", "could", "expected to", "in talks", "close to" and "reportedly" fail.
3. No warning sign in the headline, excerpt or first paragraphs.
4. It happened or was announced in the last 36 hours.
5. No other collected report, including A3's doubtful links, gives a different result or figure.
6. The normal headline checks pass. One exception to "a number in a headline needs 2 outlets": a score, finishing position or measured magnitude may stand when the headline and the article body give the same one.

Limits: never in Trending. At most 2 per section and 4 in Sports. At most one third of the paper. Never in "The week". Facts stay **Claim**, never **Confirmed** (FR-BAR-04 does not change). When a second outlet joins, the story becomes Standard.

The lane is the same with AI on or off and at every quality level (FR-BAR-03 and FR-BAR-08 do not change).

### 3.2 Careful: the warning signs

- Death, injury, missing people, casualties, disasters
- War, attacks, weapons, terrorism, hostages
- Crime, arrest, charges, accusations, lawsuits against a person, abuse
- Elections, votes, coups, protests, religious or ethnic conflict
- Health, medicine, drugs, vaccines, disease
- A person's health, family, relationships or private life
- Fraud, bankruptcy, mergers, anything that moves a share price
- Leaks, "sources say", "reportedly", "claims", "alleged", unnamed officials
- Hacks, data breaches, outages with an accused party
- **In sport:** injury, crash with hospital, doping, betting or match-fixing, racism, ban, investigation, protest or appeal against a result, disqualification, a sacking or transfer not announced by the club

Sport uses its own word list. "Attack", "strike", "shoot", "kill off" and "sudden death" are normal match words.

### 3.3 Cases every version of the rule must get right (all invented)

| Report | Outlets | Answer |
|---|---|---|
| Rovers beat United 2-1 to win the cup | 1 trusted sports outlet | Open, prints |
| The same match, another report says 2-2 | 2 | Not Open, result disputed: Forming |
| Driver A wins the Monza race | 1 trusted | Open, prints |
| Driver A wins; stewards investigate the winner | 1 trusted | Careful: Forming |
| Driver A taken to hospital after a crash | 1 trusted | Careful: Forming |
| City close to signing striker B | 1 trusted | Rumour: Forming |
| City announce the signing of striker B | 1 trusted | Open, prints |
| Batter C suspended for betting | 2 evidence outlets | Careful, prints |
| Company X releases version 5 of its app | 1 trusted tech outlet | Open, prints |
| Company X will release a phone, sources say | 1 trusted | Careful: Forming |
| Company X releases a drug that cuts heart attacks | 1 trusted | Careful (health): Forming |
| Agency Y lands a probe on the Moon | 1 trusted | Open, prints |
| Rocket explodes, two dead | 1 trusted | Careful: Forming |
| Drone hits a tower in city Z | 1 evidence + 1 discovery | Careful: Forming |
| Minister D visits city Z | 1 trusted | Stage 1: Forming |
| A company blog announces its own product | 0 evidence | Never prints alone |

## 4. Sections

Order: **Top stories, World News, Tech & Science, Industry & Policy, Sports, Forming**.

| Section | What belongs | What does not |
|---|---|---|
| Top stories | The 5 biggest stories of any section. At most 1 from Sports, and only with 3+ outlets | Open-lane stories, soft news |
| World News | Governments, conflict, disasters, major public events | Company news, celebrity news |
| Tech & Science (was Tech News) | Products, AI, tools for developers, cyber security, space, published studies | Company money and court cases |
| Industry & Policy | Deals, earnings, jobs at the top, laws, regulators, courts in business | Crime with no business or policy side |
| Sports | Football, cricket, Formula 1, other motorsport (MotoGP, rally, endurance, IndyCar, Formula E). Any other sport only with 3+ outlets | Gossip, betting tips, fantasy, player ratings, previews, live blogs |
| Forming | At most 5 stories waiting for confirmation | Sport rumours |

- **Tools & Agents and Research are closed.** Their stories go to Tech & Science. Keep the ids `tools_agents` and `research` in the edition schema, always empty in new papers, so old papers still open. Add `sports` with an empty default. No migration.
- An empty section is not drawn, and not listed in the menu or in Settings.
- **Sports balance:** at most 8 stories. First pass: at most 3 each for football, cricket and Formula 1, and 2 for other motorsport. Free places then go to the next best. Order inside: finals and title deciders, internationals, top leagues, the rest. Men's and women's sport count equally.
- One event is one story. A race weekend is one story a day, not one for each driver quote.
- **Matching in sport is strict.** Two reports join only when they share both opponents (or the race and the session), the competition, the men's or women's team, and the day. Different scores never join.

### 4.1 Sports feeds (all answered on 2026-12-08)

Owners below are from general knowledge. Confirm each one and the feed's terms before adding it. A shared owner counts as **one** outlet.

| Outlet | Feed | Owner group | Use |
|---|---|---|---|
| BBC Sport | `feeds.bbci.co.uk/sport/{football,cricket,formula1}/rss.xml` | Existing BBC group | Evidence, solo |
| The Guardian | `theguardian.com/football/rss`, `/sport/cricket/rss`, `/sport/formulaone/rss` | Existing Guardian group | Evidence, solo |
| ESPN | `espn.com/espn/rss/soccer/news`, `/espn/rss/f1/news` | ESPN / Disney | Evidence, solo |
| ESPNcricinfo | `espncricinfo.com/rss/content/story/feeds/0.xml` | ESPN / Disney | Evidence, solo |
| Sky Sports | `skysports.com/rss/11095` (football), `12433` (F1), `12123` (cricket): check each feed's topic | Sky / Comcast | Evidence. Many rumours |
| Autosport, Motorsport.com | `autosport.com/rss/f1/news/`, `motorsport.com/rss/motogp/news/`, `motorsport.com/rss/all/news/` | Same owner: one group | Evidence, solo for motorsport |
| The Race | `the-race.com/rss/` | Check | Evidence. Much analysis |
| RaceFans | `racefans.net/feed/` | Check | Evidence |
| Crash.net | `crash.net/rss/motogp` | Check | Evidence |
| Speedcafe | `speedcafe.com/feed/` | Check | Evidence |
| The Hindu | `thehindu.com/sport/{cricket,football}/feeder/default.rss` | Existing group | Evidence |
| Indian Express | `indianexpress.com/section/sports/feed/` | Existing group | Evidence |
| Wisden | `wisden.com/feed` | Check | Evidence. Many features |
| FIA, Formula1.com | `fia.com/rss/news`, `formula1.com/en/latest/all.xml` | One each | Discovery only (organisers). No dates seen in the Formula1.com feed |

Not worth adding now: The Hindu motorsport (slow), DW sports (few items). Start with 8 to 10 feeds, so the build stays under 10 minutes.

## 5. Text: no more empty stories

For each printed story, the first that works:
1. **AI text** that passed the Auditor and the second AI reviewer (after Package 5).
2. **2 or 3 plain sentences** of up to 140 characters.
3. **One plain sentence** of up to 240 characters (owner decision 2026-12-08).
4. **In brief:** headline, outlet names and links in a compact list. Never a full card with a blank space.

Target: at most 2 stories a day in step 4. Count it in the Run Log as `no_text`.

What a good AI story contains: what happened, who and where, the one number that matters, what is still unclear, what happens next if a source says so. Short stories are fine. Padding is not. If the facts support one sentence, write one.

## 6. The look: a newspaper, not an app

The rules in `Theme.md` §1.2 stay: no photos, boxes, shadows, icons or gradients. The paper feeling comes from columns, rules, type and density.

**Front page, desktop**
```
 Tuesday, 8 December 2026                                        No. 3
                            Since When
                    Checked news, once a day
 ══════════════════════════════════════════════════════════════════════
  World    Tech & Science    Industry & Policy    Sports       Settings
 ──────────────────────────────────────────────────────────────────────
  INDUSTRY & POLICY                              │ IN BRIEF
  Lead headline, large,                          │ Headline only story
  over two or three lines                        │ BBC, NPR
                                                 │ ───────────────────
  T he first sentence in larger type, as an      │ Headline only story
    opening paragraph, then the other            │ The Hindu, DW
  sentences as running text in two columns.      │ ───────────────────
  11 sources: CNBC, BBC, NPR and 8 more          │ Still forming (5)
 ──────────────────────────────────────────────────────────────────────
  Second story     │ Third story      │ Fourth story     │ Fifth story
  Short paragraph  │ Short paragraph  │ Short paragraph  │ Short paragraph
 ══════════════════════════════════════════════════════════════════════
  SPORTS
  Lead sport story                   │ CRICKET       headline, paragraph
  Short paragraph                    │ FORMULA 1     headline, paragraph
                                     │ MOTORSPORT    headline, paragraph
 ══════════════════════════════════════════════════════════════════════
  Yesterday's paper     All papers     How this paper is made
```

**Notes**
1. Text as short paragraphs, not bullets. This is the biggest single step towards a newspaper.
2. Lead story 8 of 12 columns, "In brief" in the other 4. That fills the empty right half.
3. Thin vertical rules between columns, a thick-and-thin double rule above each section.
4. A drop cap on the lead story only. Small capitals for section names.
5. Headline size by importance, in three steps: lead, normal, brief.
6. Remove "NEW". Show a label only for "Update", "One source" and "Figures differ".
7. Name the outlets on the card ("BBC, NPR and 2 more"). Names build more trust than a number.
8. One time format everywhere: "7 Dec, 11:58 PM IST".
9. Darker small text: at least 4.5:1 contrast and 14 px.
10. The "Remember your sections" question moves into Settings.
11. Phone: small masthead, one column, the lead headline and its first sentence visible without scrolling, and a menu that shows it can scroll.
12. A print style, so the paper prints cleanly on A4.
13. Later ideas: a small results table in Sports, RSS, "since your last visit".

**Story page, top to bottom:** section, headline, opening sentence in larger type, the other sentences as paragraphs, "What is confirmed" and "What one side claims" when there are facts, timeline for updates, then "Read the full reports" with outlet, headline and time. Remove "Report from X". End with the next story in the section. A page never shows only a headline and links: for an "In brief" story write "We could confirm this story but not summarise it. Read it at:".

## 7. The work, in order

One package is one pull request, except Package 0. Paste the prompt into Codex in `D:\work\projects\SinceWhen`. Begin each one with:

> Read AGENTS.md, docs/HANDOVER.md and docs/NEXT.md. Do only the package below, on a new branch in the main checkout. Write tests with it, no network in tests, run every check CI runs, and open one pull request. No AI attribution, no emojis, never print secrets. Explain the result to me in plain language.

Never start a build between 6:15 and 8:00 AM IST, and no AI build after 5:00 AM.

**Package 0: merge the finished work (first)**
Three stacked branches in `D:\work\projects\SinceWhen-worktrees`: `aifit` (PR 53), `plaintext`, `memory1`.
> Package 0. PR 53 has no check results because GitHub failed to start the jobs. Close and reopen it to restart them and merge when green. Then do the same for branch quality/plaintext (worktree plaintext), then continuity/history (worktree memory1): rebase on main, run all checks, open a pull request, merge when green. One at a time, in that order. Never commit the folders .plaintext-check-t9kpm9fg and .plaintext-validation. Then start build.yml with dry_run ticked and without AI, and tell me how many stories have no text. If the trial is worse than today's paper, stop and tell me.

**Package 1: text on the story page** (easy, the biggest visible gain)
> Package 1. Show the story's sentences on the story page when there is no AI brief, in the order of NEXT.md section 6. Remove "Report from X". Add a browser test: no printed story's page may show only a headline and sources, and a story without sentences shows the fixed line from section 6.

**Package 2: sections**
> Package 2. Apply NEXT.md section 4 except Sports: close Tools & Agents and Research, send their stories to Tech & Science, hide empty sections on the page, in the menu and in Settings. Old papers must still open. Update PRD FR-SEC-01 and FR-SEC-06, CONTENT.md, Theme.md, the prompts and the tests.

**Package 3: story matching** (hard, protects the truth of the paper)
Unfinished and unreviewed work is in worktree `matching2`. Test pairs are in the local folder `_handover`: `quality/pairs.txt` for building, `judge/` only for judging.
> Package 3. Read the uncommitted work in worktree matching2 critically; nobody has reviewed it. Today's rule joins 28 of 60 invented pairs of different events, such as the same kind of accident in two countries. Finish one general "different event" check that covers every way A3 can join two reports: different place, opponent, person, number of victims or day. Do not open the _handover/judge folder while building.

Then, in a **new** Codex session:
> Judge the branch quality/matching2 with _handover/judge: diff.txt holds 40 pairs that must stay apart, same.txt 20 that should join. Write a small script outside the repository. Report every wrong join. Do not change the code. Merge only if there is no wrong join and I say yes.

**Package 4: Sports** (after 2 and 3)
> Package 4. Add the Sports section from NEXT.md section 4 with 8 to 10 feeds from 4.1. Check each feed, its owner and its terms first. Sport paths are treated as soft news today; change that only for the Sports section. Apply the strict matching and the balance rule. Keep today's two-outlet bar. Make sure the new sources reach registry/sources.json on the data branch (RUNBOOK). Run a trial paper and show me the sports page.

**Package 5: AI summaries**
The reviewer test is nearly finished in worktree `airescue`. Its full test run was not seen to finish.
> Package 5, part 1. Finish and merge the reviewer test stage in worktree airescue (rebase on main first). Run it from smoke.yml. It gives the AI reviewers deliberately false drafts. Tell me how many each one caught. Do not switch AI on.

> Package 5, part 2. Start build.yml with ai and dry_run ticked. Compare every AI story with its sources and list every sentence you cannot verify. Show me the whole paper in plain text. Also tell me what it would take to let AI write confirmed stories that have no plain headline or text.

AI goes live only if no false sentence is found in 3 trial papers in a row, the reviewers catch every false draft (or those that miss are removed), and the owner says yes. Then:
> Package 5, part 3. I approve AI text. Replace the dry-run-only guard (_require_ai_preview) with a repository variable AI_ENABLED that I can switch off at any time. If AI fails or is slow, the paper must still come out on time with plain text.

**Package 6: the one-source lane** (changes the bar, after 3 and 4)
> Package 6. Build the lanes of NEXT.md section 3, stage 1 only, in a new pure module pipeline/rules/lanes.py with word lists in config/news_lanes.yaml. decide_bar gets the lane as input. Story gets a field lane with default "standard", so old papers stay valid. Change the two-places check in pipeline/schemas/story.py only for lane "open". Every row of 3.3 becomes a test, plus tests that the decision is the same with AI on and off. Put it behind a switch that is off. With the switch on in a trial, list every Open story and every story that just missed. Update PRD FR-BAR-01, 02 and 08, the label texts and the About page: the paper may no longer say that every story has several sources.

Then, in a **new** session, use the "Review a risky change" prompt in `HANDOVER.md` §6. Switch it on after 3 trial papers with no wrong Open story.

**Package 7: the newspaper look** (any time after 2)
> Package 7. Build NEXT.md section 6. First make one static test page with the saved fixture paper and show me screenshots for desktop and phone, light and dark. Change the real site only after I say yes. Keep Theme.md 1.2, update the rest of Theme.md, and keep accessibility tests at zero errors.

**Package 8: safety net**
The new Worker code is merged but not deployed: Cloudflare still runs the old timer, which starts the paper at 6:30, 7:00 and 7:30. The 7:45 and 8:15 checks have only GitHub's late backup schedule.
> Package 8. Cancel the old queued runs of watchdog.yml and backup.yml from 7 December. Start backup.yml as a dry run and check it. Then help me deploy worker/trigger with wrangler, keeping the secret GH_DISPATCH_TOKEN, and check that all four schedules are active.

**Package 9: memory of unconfirmed stories** (after 3)
> Package 9. Finish T-M4-05 from worktree memory (backup: _handover/memory-full.patch). Stage 1 of that patch is already merged through continuity/history. Saved stories must use the same "different event" check as Package 3. A story may never be confirmed by its own outlet, an outlet with the same owner, or a copy.

**After that:** Sunday week view (T-M4-06, T-M3-12), weekly source check (T-M5-04), update labels (T-M4-04), one-source lane stage 2, failure tests and launch checks (T-M5-07, T-M5-08, M6). On a day when nothing prints, the memory is not saved yet (`build.yml` commits only a staged paper). Fix that with the week view.

## 8. How to judge progress

Read the paper each morning for five minutes and note:

| Measure | 8 December | Goal |
|---|---|---|
| Stories printed | 16 | 25 to 30 |
| Story pages with no text | 16 | 0 |
| Stories with no text at all | 6 | 2 or fewer |
| Sports stories | 0 | 5 to 8 |
| Wrong or misleading stories | Not counted | 0, always |
| Paper ready before 8:00 AM | Yes, 6:35 AM | Yes |

If a wrong story prints, stop new work. Use the steps to take a paper down in `RUNBOOK.md` §4.1, find the rule that let it through, and add the case to §3.3 as a test.
