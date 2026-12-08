# Since When — Product Requirements (PRD)

| | |
|---|---|
| **Product** | Since When |
| **Version** | V1 (first public release) |
| **Owner** | Sourish Panda |
| **Repository** | `github.com/t-rexbytes/SinceWhen` |
| **Related** | `IDEA.md` · `ProcessFlow.md` (PF) · `Architecture.md` (AR) · `Theme.md` (TH) · `TRD.md` |

**How to read this document.** Every requirement has an ID, a statement, an **acceptance check** (how to prove it's met) and a **trace** to the document that explains it. "Must" means required for V1 unless marked deferred. A requirement is done only when its check passes.

## Current branch status

- The paper has been public since 7 December 2026. It has one 8:00 AM IST slot each day. The primary build timer fires at 6:30, 7:00 and 7:30 AM IST. GitHub Actions also has backup triggers. The staging target is 7:45 AM. Late builds can still publish.
- Sunday gets a weekly key and masthead with the regular layout. The three-part weekly paper and archived recap are **not built yet** (FR-WK-01 to FR-WK-05).
- Live editions use checked source text. AI extraction, writing and review run only in private dry runs until the owner approves a sample. The plain writer can use a passing headline, evidence links and 0 to 3 checked sentences. It adds a short brief when the checks allow one. Headline numbers require agreement from two independent evidence outlets.
- A story prints when it is found in **two independent places**, at least one of them an evidence outlet (FR-BAR-01). The verifier can count an independent discovery source as one of the two places. It never uses discovery sources as evidence.
- The editor uses rules and source hints. Trending has up to 5 stories and labels each with its section. Those stories do not repeat in their sections. Each section has up to 8 stories. Forming has up to 5 and comes last. Empty sections stay visible. The same layout applies on Sunday.
- Live repeat suppression, linked Updates, and re-checking past Forming evidence are **not built yet** (FR-CON-01 to FR-CON-03, FR-CON-05). The owner requires a previously printed story to have a new number or name reported by two independent outlets before it can print again without AI.
- The reader site can store hidden sections and theme with consent. Read tracking, “Since your last visit”, phone installation and offline reading are **not built yet** (FR-PREF-02, FR-PREF-04, FR-SITE-02, FR-SITE-06).
- Source Steward setup checks configured seed entries. Scheduled source maintenance and automatic source additions, demotions and removals are **not built yet** (FR-SCH-05, FR-SRC-07, FR-STW-02).
- The Watchdog checks staged data and both hosts. It can request a fresh build or a redeploy. The weekly backup workflow saves up to four snapshots. Checkpoint resume, saving all continuity stores on withheld builds, automatic recovery from snapshots during builds, and the automatic 7:58 AM delayed status are **not built yet** (FR-PUB-02, FR-PUB-03, FR-WK-05, FR-BAK-04).
- The site renders About and Legal pages. Their wording about weekly content, source maintenance and AI use is out of date. `CONTENT.md` records the corrections.

---

## 1. Problem

- The internet is full of false and hyped claims, and checking them by hand takes time nobody has.
- What matters in AI, tools, research, tech, industry and world news is scattered across Hacker News, Reddit, X, blogs and news sites.
- Full articles take too long; most of the time an accurate overview with sources is enough.

## 2. Goal

A free, fully automated website that publishes a **checked newspaper once a day**, with a weekly paper on Sundays. Independent evidence backs the news. Stories have a sharp headline, evidence links, bullets when available and a brief when available (FR-CNT-01).

### 2.1 Goals
| ID | Goal |
|---|---|
| G-1 | The owner reads Since When daily instead of scrolling HN, Reddit and X to find out what's new. |
| G-2 | Nothing false is printed as fact. Every name and number in published text comes from the sources. |
| G-3 | It runs by itself, on time, with no dependence on the owner's computer or internet. |
| G-4 | It costs ₹0, permanently. |
| G-5 | It is a public, open-source portfolio project that shows a complete, verification-first system. |

### 2.2 Non-goals for V1
Accounts; reader-chosen topics or sources; email, bot or push delivery; scraping X or Instagram; languages other than English; analytics of any kind; any paid service or custom domain.

## 3. Readers

| Reader | Needs |
|---|---|
| **The owner** (primary) | A daily, trustworthy overview of AI, tools, research, tech, industry and world news, with continuity across days |
| **Public visitors** (secondary) | The same paper, readable without sign-up, with the option to hide sections and remember what they've read |

---

## 4. Release milestones

The milestones below record the V1 requirements. The paper is already public. Its public date does not establish that the exit checks or the formal V1 criteria in §12 passed.

| Milestone | Delivers | Exit check |
|---|---|---|
| **M0 Setup** | Accounts, public repo, `data` branch, secrets, config files, CI running tests | CI passes on an empty test suite; secrets present; data branch exists |
| **M1 Pipeline without AI** | Scheduler, Orchestrator, A1–A6, A9 with plain-fallback text, Publisher to a test location, stores, Run Log | A dry-run edition is built from live sources, passes schema validation, and every printed story meets the bar |
| **M2 AI writing** | AI layer, Quota Ledger, A7 Writer, A8 Auditor, quality ladder, provider fallback | A full edition is built with AI text; zero unsupported names or numbers; provider failover proven by a test that disables the primary |
| **M3 Reader site** | Site built to `Theme.md`: front page, story, past editions, About, Legal, Settings | All TH layouts render in both themes; accessibility checks pass; performance budgets met (TRD) |
| **M4 Continuity** | A5 Historian, timelines, updates, "since your last visit", read tracking | An important story with new facts appears as an Update with its timeline in a test sequence of 3 editions |
| **M5 Resilience** | Source Steward, Watchdog, backup trigger, checkpoint resume, store recovery, weekly snapshot, mirror host | Each backup path in PF §13 is exercised by a test or a forced-failure run |
| **M6 Burn-in → V1 launch** | 7 days of real scheduled runs on the live hosts (unannounced), tuning, then launch | Launch criteria (§12) met |

---

## 5. Functional requirements

### 5.1 Schedule (SCH)

Cadence approved by the owner on 2026-12-06.

| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-SCH-01 | Must publish **one paper a day at 8:00:00 AM IST**: the daily paper (`kind = daily`), or on Sunday the weekly paper (`kind = weekly`, FR-WK-01). Twice-a-day mode is deferred and can return through configuration (`morning` and `evening` are reserved). | Over a test day, the site shows the new edition from 8:00:00 IST (server time), not before; one edition a day. | PF §2, AR §11.2 |
| FR-SCH-02 | The build must start 1.5 hours before release (6:30 AM IST) and be staged by the cutoff (7:45 AM IST). | Run Log shows start and staged times inside the window. | PF §2.1 |
| FR-SCH-03 | A backup trigger must start the build if the primary trigger didn't, and must do nothing if a build is already running or staged. | Disabling the primary trigger still produces an on-time edition; firing both produces exactly one build. | PF §13.2, AR §4.3 |
| FR-SCH-04 | News arriving after the build starts must not cause an extra run. | No build runs outside the one daily window (except a Watchdog resume). | IDEA §4 |
| FR-SCH-05 | The Source Steward must run weekly (Sunday 9:00 AM IST), outside the build window (the weekly paper is released at 8:00 AM, the Steward starts an hour later). | Steward runs appear only in that slot. | AR §4.1 |

### 5.2 Sources (SRC)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-SRC-01 | Every source must have exactly one role: **discovery** or **evidence**. | Registry validation rejects a source with no role or two roles. | PF §3.1 |
| FR-SRC-02 | Discovery sources must never be shown to readers as sources and must never confirm a fact. | No published `sources[]` entry or fact source has role = discovery. | PF §3.2 |
| FR-SRC-03 | Official company blogs must be discovery, not evidence. | Seed and registry validation: company-blog sources have role = discovery. | PF §3.2 |
| FR-SRC-04 | Opinion, analysis, clickbait, entertainment, tabloids, state-directed media, content farms and forum or social threads must never be used as evidence. | Fixture items of each excluded type are dropped by A2 with a reason. | IDEA §6.2, PF §6.2 |
| FR-SRC-05 | Outlets with the same owner count as one source; republished copies count once, for the original. | Fixture: 3 items from 2 outlets of one owner + 1 wire copy → independent count = 1 (+ the original wire). | PF §3.2 |
| FR-SRC-06 | Sources are English only. | Registry validation: language = en. | IDEA §7 |
| FR-SRC-07 | The system, not a person, maintains the source list after the first setup run. | The Steward adds, demotes and removes sources with recorded reasons. | PF §7 |
| FR-SRC-08 | Every published source must carry a one-line reason it was chosen (≤ 100 characters). | Schema validation of every published `sources[].why`. | IDEA §7 |
| FR-SRC-09 | Paywalled outlets count toward "found" and "verified" but confirm a fact only from their visible text. | Fixture: a paywalled item's hidden facts are not used for confirmation. | PF §3.2 |

### 5.3 The bar (BAR)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-BAR-01 | A story is printed only if it is **found in 2+ independent places** and **reported by at least one evidence outlet**. | Fixtures covering every combination route correctly to Print or Forming. | IDEA §6.1, PF §6.4 |
| FR-BAR-02 | Stories failing the bar go to **Forming**, never to a section. | No section story fails FR-BAR-01 in any test edition. | PF §6.4 |
| FR-BAR-03 | The bar is applied by rules only; AI never decides whether a story is printed. | Code review + test: A4's print decision has no AI dependency (works with AI disabled). | PF §11 |
| FR-BAR-04 | A fact (numbers included) is **Confirmed** only when 2 independent evidence sources state it. | Fixture with 1 evidence source → Claim; 2 agreeing → Confirmed. | IDEA §6.4 |
| FR-BAR-05 | When sources give different numbers for the same fact, all values are kept with their sources and labelled **Figures differ**. | Fixture with differing values → both values shown, label set. | IDEA §6.4 |
| FR-BAR-06 | A statement from only one side is labelled **Claim** and attributed, never written as fact. | Auditor rejects a draft stating a Claim as fact. | IDEA §6.4 |
| FR-BAR-07 | Every fact the AI extracts must be found in the source text (name and normalised number match), or it is discarded. | Fixture with a hallucinated fact → discarded. | PF §6.4 |
| FR-BAR-08 | No backup, fallback or quality-ladder level may relax the bar. | Tests at every ladder level show identical Print/Forming decisions. | PF §13 |

### 5.4 Sections and ranking (SEC)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-SEC-01 | Sections, in order: **Trending, World News, Tools & Agents, Research, Tech News, Industry & Policy, Forming**. | Edition schema enforces the order. | IDEA §5 |
| FR-SEC-02 | Trending holds the **top 5** stories across all sections; a Trending story is not repeated in its own section and shows its section name. | No story ID appears twice in an edition. | PF §6.6 |
| FR-SEC-03 | Each section holds **at most 8** stories, ranked within the section; no padding when fewer pass. | Edition with 3 passing stories in a section shows 3. | PF §6.6 |
| FR-SEC-04 | Forming holds **at most 5** stories and always comes last. | Schema + render test. | PF §6.6 |
| FR-SEC-05 | Tech News = what a company did or shipped; Industry & Policy = money, deals, laws, courts. | Classification fixtures for each rule. | IDEA §5 |
| FR-SEC-06 | If every evidence source for a section is unreachable, the section shows "No confirmed stories in this section this edition." | Forced-failure test. | PF §13.5 |

### 5.5 Story content (CNT)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-CNT-01 | Each story has a headline and lists its evidence sources. AI-written stories have exactly 3 bullets and a full brief subject to the quality ladder. For plain-written stories (**owner decision 2026-12-06**), a passing headline and at least one evidence source suffice. Include 0 to 3 bullets using only sentences that pass the checks. Add a short brief when it passes and the story is eligible. | Schema and plain writer tests. | IDEA §8 |
| FR-CNT-02 | **Headline rule: sharp, and never false.** Lead with the most newsworthy concrete fact, active verb, specific names; a number only if Confirmed. Never: questions, exclamation marks, loaded or hype words, a claim written as fact (claims attributed: "…, X says"), or unsupported words. | Auditor rule tests for each banned case; every published headline passes. | IDEA §6.5 |
| FR-CNT-03 | Headline: 6–14 words and ≤ 90 characters. | Auditor check. | §7 |
| FR-CNT-04 | Each bullet: one sentence, ≤ 140 characters. | Auditor check. | §7 |
| FR-CNT-05 | Brief contains, in order: What it is (60–120 words), Why it matters (40–90 words), Key numbers, Confirmed vs claimed, Timeline (updates only), Sources. | Schema + length checks. | IDEA §8.2 |
| FR-CNT-06 | **Every name and number in published text must appear in the story's evidence sources.** | Auditor rule check on every story; regression test on fixture editions = 0 violations. | IDEA §12, PF §6.8 |
| FR-CNT-07 | Text is written only from the collected sources; the AI may not add knowledge of its own. | Auditor checks + fixture with tempting outside facts → removed. | IDEA §12 |
| FR-CNT-08 | Each story states whether its text was written by AI (and checked) or taken directly from sources. | `written_by` present on every story; disclosure rendered. | TH §9.2 |
| FR-CNT-09 | One event = one story. | Grouping fixtures: duplicates of one event → one story. | PF §6.3 |

### 5.6 Continuity (CON)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-CON-01 | Only an **important** printed story (in Trending or top 3 of its section) returns as a linked Update. | 3-edition fixture sequence. | PF §6.5 |
| FR-CON-02 | An important story with **real new facts** is always printed as an **Update**, linked to the earlier version, with its timeline extended. | 3-edition fixture sequence. | PF §6.5 |
| FR-CON-03 | A repeat with no new facts is not printed again. | Fixture: same facts → dropped. | PF §6.5 |
| FR-CON-04 | Stories and editions are kept **7 days**; a story that becomes big again after that returns as New. | Clean-up test; re-emergence fixture. | PF §4.2 |
| FR-CON-05 | Save bounded Forming evidence on the `data` branch for up to **7 days**. Each build re-checks it with new items using the current registry, copy rules and match-back. A story joins that day's confirmed news as soon as a second independent source brings it over the existing bar (FR-BAR-01). | Fixtures: one owner group on day 1, independent corroboration on day 3, first print on day 3. Same-owner and wire copies add no independent place. Uncorroborated evidence expires at 7 days. | PF §6.4, TRD §4.7 |

### 5.7 AI use (AI)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-AI-01 | Every AI job has a provider chain; a failed or rate-limited provider is replaced by the next. | Test disabling each primary in turn. | AR §6.2 |
| FR-AI-02 | The Auditor's AI review never uses the provider that wrote the story. | Router test. | AR §6.2 |
| FR-AI-03 | When AI capacity runs short, quality steps down the ladder (levels 0–4) as little as needed; rule checks always run. | Budget-limited test runs reach each level; the bar and Auditor rules still pass. | PF §5.2 |
| FR-AI-04 | The edition publishes even if every AI provider is down (plain fallback text). | Test with all providers disabled → valid edition. | PF §13.3 |
| FR-AI-05 | No reader data is ever sent to an AI provider. | Code review; AI inputs contain only source text and story data. | IDEA §12 |
| FR-AI-06 | AI usage per provider and model is tracked and never knowingly exceeds free limits. | Ledger present and updated each call; router skips exhausted models. | AR §6.4 |

### 5.8 Publishing and health (PUB)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-PUB-01 | Readers see either the previous edition or the new one, never a partial edition. | Release test at the switch moment. | PF §5.3 |
| FR-PUB-02 | If a new edition isn't valid by 7:58 AM IST, the previous edition stays live with "The [daily/weekly] edition is delayed." | Forced-failure run. | PF §5.4, TH §11 |
| FR-PUB-03 | A failed build resumes from its last checkpoint, not from scratch. | Kill-and-resume test. | PF §5.2 |
| FR-PUB-04 | The site is served from a main host and a mirror host with identical content. | Both hosts serve the same edition hash after release. | PF §13.6 |
| FR-PUB-05 | The footer shows the edition's run numbers (items read, stories found, printed, forming, sources unreachable). | Render test. | TH §7.10 |

### 5.9 Reader site (SITE)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-SITE-01 | Pages: Front page, Story, Past editions, a past edition, How this paper is made, **Legal (Disclaimer + Privacy Policy)**, Settings. | Route tests. | TH §6 |
| FR-SITE-02 | The front page follows TH §7: masthead, sticky nav, since-your-last-visit, Trending (lead + 4), sections (full-row lead + two columns), Forming, footer. | Visual/structure tests at phone, tablet, desktop widths. | TH §7 |
| FR-SITE-03 | Story cards follow TH §8; story pages follow TH §9. | Structure tests. | TH §8–9 |
| FR-SITE-04 | Light and dark themes per TH §3; default follows the device; switch is instant and has no flash on load. | Theme tests. | TH §3.3 |
| FR-SITE-05 | Past editions lists the last 7 days. | Route test. | TH §10.1 |
| FR-SITE-06 | The site can be installed on a phone and shows the last opened edition when offline (deferred after launch). | Install check; offline test. | TH §11 |
| FR-SITE-07 | All visual rules in TH §1.2 (the banned list) hold. | Style lint: no border-radius, box-shadow, gradients, filters; no icon fonts; no images. | TH §1.2 |
| FR-SITE-08 | Every story page has a working "Copy link". | Interaction test. | TH §9.4 |

### 5.10 Reader preferences (PREF)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-PREF-01 | Nothing is stored on the reader's device until they agree. | Fresh visit → storage empty. | IDEA §13 |
| FR-PREF-02 | With agreement, the device remembers only: hidden sections, read stories, last visit time, theme. | Storage contents test. | IDEA §13 |
| FR-PREF-03 | Hidden sections are removed from the page and the nav. | Interaction test. | TH §7.1 |
| FR-PREF-04 | Read stories show as read; "Since your last visit" lists new and updated stories since the last visit (at most 7 days back). | Interaction test. | TH §7.6, §8.2 |
| FR-PREF-05 | Readers cannot choose topics or sources. | No such control exists. | IDEA §13 |

### 5.11 Source Steward (STW)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-STW-01 | The first setup run builds the registry from the starting list and records which feeds work. | Setup run output. | PF §7 |
| FR-STW-02 | New evidence sources must pass every vetting check and are stored with a reason. | Fixture domains pass/fail as expected. | PF §7 |
| FR-STW-03 | A new registry that fails validation, leaves any section with evidence from fewer than 3 owner groups, or shrinks > 20% is rejected; the last-known-good stays. | Forced bad-registry test. | PF §13.5 |

### 5.12 Backups (BAK)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-BAK-01 | Every store write is validated before it replaces the current copy; the previous good copy is kept. | Corrupt-write test. | PF §13.4 |
| FR-BAK-02 | A weekly snapshot of all stores is kept; the last 4 are retained. | Snapshot run check. | PF §13.4 |
| FR-BAK-03 | Story Memory can be rebuilt from the Edition Archive. | Delete-and-rebuild test. | PF §13.4 |
| FR-BAK-04 | Stores recover automatically at build start (current → last-known-good → snapshot → rebuild). | Recovery test for each step. | AR §14.2 |

### 5.13 Legal (LEG)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-LEG-01 | A **Disclaimer** page section must state, at minimum: the paper is automated; summaries are written with AI and checked by rules but may still contain errors; readers should read the linked originals before relying on anything; nothing is professional advice; original articles belong to their publishers and are linked and credited; the site isn't affiliated with any outlet it cites; it's provided as is. | Content review against this list. | — |
| FR-LEG-02 | A **Privacy Policy** must state, at minimum: no accounts, ads, analytics or tracking; nothing is stored until the reader agrees; exactly what is stored and where (on the device only); how to clear it; nothing is sent to any server or AI provider; hosts may keep standard server logs under their own policies (naming the hosts); the date of the policy. | Content review against this list. | — |
| FR-LEG-03 | An **AI policy** section states how AI is used and limited (TH §10.2, IDEA §12). | Content review. | IDEA §12 |
| FR-LEG-04 | A **removal-request** route for publishers. | The Legal page links the approved issue route (§10). | — |
| FR-LEG-05 | Code is published under the **MIT licence**; editions carry no open licence; the site says originals belong to their publishers. | LICENSE file; footer and Legal text. | — |
| FR-LEG-06 | Article text is fetched only where the site's robots.txt allows it; only short summaries and links are published, never full article text. | Collector/Verifier tests; no published field contains more than the brief limits. | AR §8.4 |

### 5.14 Weekly paper (WK)
| ID | Requirement | Acceptance check | Trace |
|---|---|---|---|
| FR-WK-01 | On Sunday the 8:00 AM paper is the **weekly paper** (`kind = weekly`) and replaces the daily. Sunday's normal build still runs. It has three parts in order: **Today** (Sunday's fresh confirmed news, built as a normal daily), **The week**, and **Still forming**. | Sunday fixture build produces one `weekly` edition with the three parts; other days produce `daily`. | PF §6.9 |
| FR-WK-02 | **The week** holds the most important confirmed stories of the last 7 days, each with its since-when timeline, using the latest approved version of each story from the edition archives. | Fixture archive of 7 days: each week story is important and uses its newest approved version and timeline. | PF §6.9, TRD §4.6 |
| FR-WK-03 | The week part makes **zero AI calls**. It reuses text that already passed the bar and the Auditor. Every confirmed story must have reached the two independent places required by FR-BAR-01. | For the same archive and Today IDs, the week output matches with AI enabled or disabled and the call log records zero week calls. Only approved Print stories appear in Today and The week. | PF §6.9 |
| FR-WK-04 | **Still forming** is a short list (max 5), clearly labelled not confirmed. | Schema + render test. | PF §6.9 |
| FR-WK-05 | Save Story Memory, the day's edition archive and pending Forming evidence on the `data` branch every day, even when the paper is withheld. | Build a withheld edition. Check that all three stores are saved and the withheld archive stays out of the public index. | TRD §4.7, §10 |

---

## 6. Non-functional requirements

| ID | Area | Requirement | Acceptance check |
|---|---|---|---|
| NFR-01 | Punctuality | ≥ 98% of editions published on the hour, measured over the first 30 days after launch | Run Logs |
| NFR-02 | Independence | Works with the owner's computer and internet off | Burn-in week run with no owner involvement |
| NFR-03 | Cost | ₹0: free plans only, no card on any account, no custom domain | Account review |
| NFR-04 | Privacy | No analytics, tracking, ads, third-party scripts or third-party fonts | Network check of a page load: only own-host requests |
| NFR-05 | Accessibility | WCAG 2.2 AA; automated accessibility checks pass on every page in both themes | Automated checks in CI (TRD) |
| NFR-06 | Performance | Fast on a mid-range phone on a slow connection (budgets in TRD) | Performance checks in CI |
| NFR-07 | Security | Strict security policy, untrusted-input handling, secrets never exposed (TRD security list) | TRD security checks |
| NFR-08 | Reliability | Every failure in PF §12 has a tested recovery | M5 exit check |
| NFR-09 | Maintainability | Tunable values in config, not code; every block documented in `docs/blocks/` | Review |
| NFR-10 | Testability | The whole pipeline runs offline on recorded fixtures with AI mocked | CI |

---

## 7. Content limits (summary)

| Item | Limit |
|---|---|
| Headline | 6–14 words, ≤ 90 characters, sharp and never false (FR-CNT-02) |
| Bullets | Exactly 3 for AI-written stories, 0 to 3 for plain-written stories. Each is one sentence of ≤ 140 characters. |
| What it is | 60–120 words |
| Why it matters | 40–90 words |
| Source reason | ≤ 100 characters |
| Trending | 5 stories |
| Stories per section | ≤ 8 (aim 5–8; never padded) |
| Forming | ≤ 5 |
| Retention | 7 days |

---

## 8. Success measures

| Measure | Target |
|---|---|
| On time | ≥ 98% of editions on the hour, measured over the first 30 days after launch |
| Accuracy | 0 published names or numbers missing from the sources |
| Usefulness | ≥ 15 printed stories from that day's build (Trending + sections, carry-over included) on at least 5 of 7 days |
| Cost | ₹0, always |
| Owner's test | The owner reads it daily and stops checking HN and Reddit to find out what's new |

---

## 9. Out of scope and undecided

**Out of V1:** see §2.2.

**Undecided:**
- Whether official primary sources count as verification for Tools & Agents and Research (IDEA §6.7)
- An optional "new edition" reminder through another channel

## 10. Open items (must be closed before launch)

| ID | Item | Owner |
|---|---|---|
| OPEN-01 | Contact method for removal requests (FR-LEG-04). **Closed 2026-12-06:** github.com/T-RexBytes/SinceWhen/issues | Owner |
| OPEN-02 | ~~Free subdomain availability for "Since When" on both hosts~~ **Resolved 2026-12-04:** `https://since-when.pages.dev` (Cloudflare Pages project `since-when`) and `https://t-rexbytes.github.io/SinceWhen/` (GitHub Pages mirror); see `CONTENT.md` §7 | Owner, at M0 |

---

## 11. Risks

| Risk | Effect | Response |
|---|---|---|
| Free AI limits shrink or a free tier ends | Lower quality level more often | Provider chains, quota ledger, quality ladder (FR-AI-01..06) |
| Discovery sites block cloud requests | Fewer signals | Discovery is never required for evidence; other sources remain |
| Outlets block article fetching | Fewer confirmable facts | Excerpts still count; other evidence sources |
| Scheduler delays | Late starts | Worker primary, schedule backup, Watchdog (FR-SCH-03) |
| Incorrect summary slips through | Trust damage | Auditor rules, disclaimer, sources always linked |

---

## 12. V1 launch criteria

Formal V1 sign-off requires **all** of these checks:
1. Every launch requirement in §5 passes its acceptance check.
2. Every pre-launch NFR in §6 passes. NFR-01 is measured over the first 30 days after launch.
3. The 7-day burn-in (M6) had 7 of 7 editions on time, 0 accuracy violations, $0 spent and no manual fixes.
4. The Legal page meets FR-LEG-01 to FR-LEG-03 and OPEN-01 is closed.
5. The owner has read every burn-in edition and signs off.
6. The launch gates in `TASKS.md` (gates 0 to 5) are all passed.

---

## 13. Glossary

| Term | Meaning |
|---|---|
| Edition | One published paper (daily, or weekly on Sunday; `morning`/`evening` reserved) |
| Discovery source | Where a story is noticed (HN, subreddits, company blogs, GitHub trending, arXiv); never evidence |
| Evidence source | An established outlet in the registry; can verify stories and confirm facts |
| The bar | Found in two independent places, at least one of them an evidence outlet (FR-BAR-01). |
| Confirmed / Claim / Figures differ | Fact labels (FR-BAR-04..06) |
| Forming | Stories below the bar, shown last as unconfirmed. Retaining and re-checking their evidence for up to 7 days is **not built yet** (FR-CON-05). |
| Weekly paper | The Sunday 8:00 AM edition. The required Today, The week and Still forming layout is **not built yet** (FR-WK-01..04). |
| Important | In Trending or top 3 of its section |
| Quality ladder | Levels 0–4 of reduced AI writing when free capacity runs short (PF §5.2) |
| Plain fallback | Headline and bullets taken directly from evidence text, without AI |
