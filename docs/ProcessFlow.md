# Since When — Process Flow

> **Where things stand (2026-12-08):** this document is the full design, including parts that are not built yet. The live paper runs without AI. Not live yet: AI text, story memory and updates, re-checking of unconfirmed stories, the Sunday week view, checkpoints and resume. `TASKS.md` says what is built.

This document describes, step by step, how Since When turns the internet into one checked paper a day. It is written for the people and agents who will build the system. It defines **what each block does, in what order, with what inputs and outputs, and what happens when something fails.** Hosting and tools are covered in `Architecture.md`. Each block will also get its own detailed `.md` file.

Related: `IDEA.md` (the product idea and rules).

---

## 1. Block overview

### 1.1 Three kinds of blocks

| Kind | What it is | Uses AI? |
|---|---|---|
| **Automation block** | Timing, running steps in order, publishing, health checks | Never |
| **Agent block** | One job in making an edition | Some do, under strict limits |
| **Store block** | Memory kept between runs | — |

### 1.2 The whole system at a glance

```mermaid
flowchart TD
    SCH["Scheduler"] --> ORC["Orchestrator"]

    subgraph BUILD["Edition build (once a day)"]
        A1["A1 Collector"] --> A2["A2 Gatekeeper"]
        A2 --> A3["A3 Grouper"]
        A3 --> A4["A4 Verifier"]
        A4 --> A5["A5 Historian"]
        A5 --> A6["A6 Editor"]
        A6 --> A7["A7 Writer"]
        A7 --> A8["A8 Auditor"]
        A8 --> A9["A9 Assembler"]
    end

    ORC --> A1
    A9 --> PUB["Publisher"]
    PUB --> SITE["Reader site"]

    WD["Watchdog"] -.->|"checks"| ORC
    WD -.->|"checks"| PUB

    STW["Source Steward (weekly)"] --> REG[("Source Registry")]
```

### 1.3 Block list

| ID | Block | Kind | One-line job |
|---|---|---|---|
| — | Scheduler | Automation | Starts each build on time |
| — | Orchestrator | Automation | Runs agent steps in order, saves checkpoints, manages the AI budget |
| A1 | Collector | Agent (rules) | Gathers recent items from all sources |
| A2 | Gatekeeper | Agent (rules at launch) | Keeps only legitimate, news-type items |
| A3 | Grouper | Agent (rules at launch) | Groups items about the same event into one story |
| A4 | Verifier | Agent (rules + AI) | Applies the bar; labels facts and figures |
| A5 | Historian | Agent (rules + AI) | Connects stories to earlier editions |
| A6 | Editor | Agent (rules + AI) | Assigns sections, ranks, picks Trending |
| A7 | Writer | Agent (AI) | Writes headline, bullets, brief from sources only |
| A8 | Auditor | Agent (rules + AI) | Checks everything the Writer produced |
| A9 | Assembler | Agent (rules) | Builds the finished edition package |
| — | Publisher | Automation | Releases the edition exactly on the hour |
| — | Watchdog | Automation | Health checks, delayed-edition handling, run log |
| — | Source Steward | Agent (rules + AI) | Maintains the Source Registry, weekly |

---

## 2. Schedule

### 2.1 Fixed times (IST)

| Edition | Build starts | Build cutoff | Published |
|---|---|---|---|
| Daily build (weekly paper on Sunday) | **6:30 AM** | **7:45 AM** | **8:00 AM sharp** |
| Source Steward | Sunday 9:00 AM | — | Updates the registry only |

The build window is **1.5 hours** before publishing: 75 minutes to build, 15 minutes of safety margin. Sunday uses the same window. Twice-a-day mode is deferred and can return through configuration.

### 2.2 Timeline

```mermaid
gantt
    title Daily schedule (IST)
    dateFormat HH:mm
    axisFormat %H:%M

    section Daily build
    Build            :m1, 06:30, 75m
    Safety margin    :m2, after m1, 15m
    Publish 8:00 AM  :milestone, 08:00, 0m

```

### 2.3 Timing rules
- Something happening between editions never triggers an extra run. It goes into the next edition.
- Free schedulers can start late. The Scheduler therefore has a **second check** inside the window: if the build hasn't started, it starts it.
- **Building and publishing are separate jobs.** Finishing early never means publishing early.

---

## 3. Sources: two roles

### 3.1 Discovery vs evidence

Every source has exactly one role.

| Role | Examples | Used to | Shown to readers as a source? | Can confirm a fact? |
|---|---|---|---|---|
| **Discovery** | Hacker News, selected subreddits, official company blogs, GitHub trending, arXiv listings | Notice that something is happening | **No** | **No** |
| **Evidence** | Established news outlets and authoritative publications in the Source Registry | Verify the story and its facts | **Yes** | **Yes** |

```mermaid
flowchart LR
    subgraph DISC["Discovery"]
        D1["Hacker News"]
        D2["Selected subreddits"]
        D3["Official company blogs"]
        D4["GitHub trending"]
        D5["arXiv listings"]
    end

    subgraph EVID["Evidence"]
        E1["Wire services"]
        E2["Major outlets"]
        E3["Established tech press"]
        E4["Science publications"]
    end

    DISC -->|"counts toward: found in 2+ places"| FOUND["Found check"]
    EVID -->|"counts toward: found in 2+ places"| FOUND
    EVID -->|"only evidence can verify"| VERIFIED["Verified check"]
    EVID -->|"only evidence can confirm"| FACTS["Confirmed facts"]
```

### 3.2 Source rules
- **Discovery sources are never shown to readers as sources** and never confirm a fact. They only help notice stories and count toward "found in 2+ places".
- **Official company blogs are discovery, not evidence.** A company is not independent of its own announcement. (Whether official primary sources may count as evidence for Tools & Agents and Research is parked for a later update; see `IDEA.md` §6.7.)
- **Paywalled evidence outlets** count toward "found" and "verified" from their headline and excerpt, but a fact is confirmed from them only if the fact appears in the visible text.
- **Excluded entirely:** opinion, analysis, clickbait, entertainment, tabloids, state-directed media, content farms, and random forum or social threads.
- **Independence:** outlets with the same owner count as one; republished copies count once, for the original.

The starting list of sources is in the **Appendix (§14)**. After setup, the Source Steward maintains it automatically.

---

## 4. Store blocks

### 4.1 What is stored

| Store | Holds | Kept for | Written by | Read by |
|---|---|---|---|---|
| **Source Registry** | Every source: role, type, owner group, sections, tier, paywall flag, reason accepted | Permanent (changes over time) | Source Steward | Collector, Gatekeeper, Verifier |
| **Story Memory** | Every printed story: ID, facts, sources, importance, timeline | **7 days rolling** | Historian (after Auditor) | Historian |
| **Edition Archive** | Each day's edition or withheld outcome | **7 days rolling** | Publisher | A9, reader site (public editions) |
| **Pending Forming evidence** | Bounded items, owner groups, short quotes and links | **Up to 7 days** | Build after A4 | A4 |
| **Run Log** | Per-run numbers, failures, rejections, AI usage | 7 days rolling | Every block | Watchdog, maintainer |
| **Checkpoints** | Each step's output for the current build | Until the edition is published | Orchestrator | Orchestrator |

### 4.2 The 7-day rule
- Stories and editions older than **7 days** are removed.
- Important printed stories continue as linked Updates when backed by new facts. Pending Forming evidence expires 7 days after first sighting.
- If a story older than 7 days becomes big again, it comes back as a **new** story because it once again meets the bar on its own.

### 4.3 How data moves through the stores

```mermaid
flowchart LR
    REG[("Source Registry")] --> A1["A1 Collector"]
    REG --> A2["A2 Gatekeeper"]
    REG --> A4["A4 Verifier"]

    MEM[("Story Memory")] --> A5["A5 Historian"]
    A8["A8 Auditor"] -->|"approved stories"| MEM
    PEND[("Pending Forming evidence")] --> A4
    A4 -->|"still forming"| PEND

    A9["A9 Assembler"] --> PUB["Publisher"]
    PUB --> ARC[("Edition Archive")]
    ARC -->|"approved stories for The week"| A9
    ARC --> SITE["Reader site"]

    STW["Source Steward"] --> REG

    ALL["Every block"] --> LOG[("Run Log")]
    LOG --> WD["Watchdog"]
```

---

## 5. Automation blocks

### 5.1 Scheduler
- **Starts:** the daily build at 6:30 AM IST.
- **Second check:** about 15 minutes later, confirms the build is running; starts it if not.
- **Passes:** an **edition key** (e.g. `2026-12-04-daily`) that identifies the run everywhere.
- **Sunday:** uses `kind = weekly`; starts the Steward separately at 9:00 AM IST.

### 5.2 Orchestrator
- Runs A1 → A9 **in order**, passing each step's output to the next.
- **Checkpoints:** saves every step's output. If a step fails, the run resumes from that step instead of starting over, which saves time and free AI quota.
- **AI budget:** each edition has a cap on AI calls. When the budget runs low, lower-ranked stories get shorter briefs. They never get invented or unchecked text.
- **Quality ladder:** when free AI capacity runs short, quality steps down in this order, and never further than needed:

| Level | What changes | What never changes |
|---|---|---|
| 0 | Full quality for every story | — |
| 1 | Forming stories get a card only, no full brief | The bar, all rule checks |
| 2 | Stories ranked 6–8 in a section get a short brief | The bar, all rule checks |
| 3 | The Auditor's AI second review is skipped (its rule checks still run) | The bar, all rule checks |
| 4 | Plain fallback text for any story still unwritten | The bar, all rule checks |
- **Provider fallback:** if an AI provider fails or hits its free limit, it switches to the next provider in the chain.
- **Cutoff:** at 7:45 AM IST, anything unfinished is dropped and the edition is assembled from the stories that are ready.

```mermaid
sequenceDiagram
    participant S as Scheduler
    participant O as Orchestrator
    participant C as Checkpoints
    participant A as Agent step
    participant P as AI provider chain

    S->>O: Start build (edition key)
    O->>C: Any saved progress for this key?
    C-->>O: Resume point (or start)

    loop Each step from the resume point
        O->>A: Run with previous step's output
        opt Step needs AI
            A->>P: Request (within budget)
            alt Provider fails or limit hit
                P-->>A: Failure
                A->>P: Retry on next provider
            end
            P-->>A: Response
        end
        A-->>O: Step output
        O->>C: Save checkpoint
    end

    O->>O: Edition ready, hand to Publisher
```

### 5.3 Publisher
- **Hold and release:** the finished edition is staged and goes live **exactly at 8:00 AM IST**.
- **Single switch:** readers see either the old edition or the new one, never a half-updated paper.
- **Archive:** saves the day's edition or withheld outcome. The build also saves Story Memory and pending Forming evidence. Only public editions enter the published index.

### 5.4 Watchdog
- **After each build, checks:** did it start, did each step finish, is it staged before the publish time, is it a real edition (not empty or broken)?
- **If the check fails:** the previous edition stays live with a plain note such as *"The daily edition is delayed."*
- **Run Log:** records sources reached or failed, items collected, items dropped and why, stories found, stories passing the bar, AI calls used per provider, Auditor rejections.

```mermaid
stateDiagram-v2
    [*] --> Building
    Building --> Staged: finished before cutoff
    Building --> Partial: cutoff reached
    Partial --> Staged: assembled from ready stories
    Staged --> HealthCheck
    HealthCheck --> Live: passes at publish time
    HealthCheck --> Delayed: fails
    Delayed --> PreviousStaysLive
    PreviousStaysLive --> [*]
    Live --> Archived: next edition goes live
    Archived --> Removed: older than 7 days
    Removed --> [*]
```

---

## 6. Agent blocks: the edition build

### 6.1 A1 Collector

**Job:** gather every recent item from every source.

| | |
|---|---|
| **Input** | Source Registry (discovery and evidence sources) |
| **Time window** | New feed items since the previous staged build's start, with a **2-hour overlap**. First run: last 24 hours. A4 reads retained evidence from the store. |
| **Output per item** | headline, link, source, role (discovery or evidence), publish time, short excerpt |
| **Uses AI** | No |
| **On failure** | An unreachable source is skipped and logged. The run continues. |

### 6.2 A2 Gatekeeper

**Job:** keep only legitimate, news-type items.

```mermaid
flowchart TD
    IN["Collected item"] --> R{"Source in registry<br/>or discovery list?"}
    R -->|"No"| DROP1["Drop"]
    R -->|"Yes"| DUP{"Duplicate link?"}
    DUP -->|"Yes"| DROP2["Drop"]
    DUP -->|"No"| TYPE{"Excluded type?<br/>opinion, analysis, clickbait,<br/>entertainment, tabloid"}
    TYPE -->|"Clearly yes"| DROP3["Drop"]
    TYPE -->|"Unsure"| RULE["Apply existing rule fallback"]
    RULE --> TAG
    TYPE -->|"Clearly no"| TAG["Tag: owner group,<br/>republished copy, role"]
    TAG --> OUT["Kept item"]
```

- **Rules first:** source type from the registry, link patterns (e.g. `/opinion/`), section labels on the page.
- **Unsure items:** use the rule-only path at launch. AI help is deferred after launch.
- Every drop is logged with its reason.

### 6.3 A3 Grouper

**Job:** one event = one story.

- **Rules first:** items sharing key names, products, organisations and close publish times are grouped.
- **Doubtful groups:** strong headline overlap can corroborate a join when timing, entities and headline claims agree under TRD §7.3. Remaining uncertain items stay separate. AI help is deferred after launch.
- **Output:** candidate stories, each with all its items attached.

### 6.4 A4 Verifier (the heart of the paper)

**Job:** decide what gets printed and how strong each fact is. **The bar is applied by rules, never by AI.**

```mermaid
flowchart TD
    S["Candidate story"] --> IND["Merge same-owner outlets<br/>and republished copies"]
    IND --> FOUND{"Found in 2+<br/>independent places?"}
    FOUND -->|"No"| FORM["Forming candidate"]
    FOUND -->|"Yes"| VER{"Reported by at least one<br/>evidence outlet?"}
    VER -->|"No"| FORM
    VER -->|"Yes"| PRINT["Print candidate"]
    PRINT --> EXT["Extract facts and figures<br/>(AI, matched back to text)"]
    EXT --> LAB{"Stated by 2 independent<br/>evidence sources?"}
    LAB -->|"Yes, same value"| CONF["Confirmed"]
    LAB -->|"Yes, values differ"| DIFF["Figures differ<br/>(all values kept)"]
    LAB -->|"No, one side only"| CLAIM["Claim"]
```

- **Found:** at least 2 independent places, discovery or evidence, after merging same-owner sources.
- **Verified:** at least 1 evidence outlet reports it.
- **Fact extraction:** AI pulls facts and numbers out of the text. **Every extracted fact must be found word-for-word or number-for-number in a source**, or it is discarded.
- **Labels:** *confirmed* (2 independent evidence sources agree), *figures differ* (they disagree; every value kept with its source), *claim* (one side only).
- **Carry-over:** match unexpired pending entries with new A3 candidates using A5's event match. Re-check the combined unique items with current registry owners, wire and republished-copy rules, and normal match-back. FR-BAR-01 and the fact labels still apply.
- **Output:** each story marked **Print** or **Forming**, with its labelled facts. Save pending evidence even for candidates outside the displayed Forming list.

### 6.5 A5 Historian (continuity)

**Job:** connect stories to earlier editions (within the last 7 days).

```mermaid
flowchart TD
    S["Story"] --> SEEN{"In Story Memory<br/>(last 7 days)?"}
    SEEN -->|"No"| NEW["Mark: new"]
    SEEN -->|"Yes"| IMP{"Earlier story<br/>was important?"}
    IMP -->|"No"| FRESH{"Real new facts?"}
    FRESH -->|"Yes"| NEW2["Mark: new<br/>(not linked)"]
    FRESH -->|"No"| SKIP1["Drop: repeat"]
    IMP -->|"Yes"| FACTS{"Real new facts?"}
    FACTS -->|"Yes"| UPD["Mark: update<br/>link + extend timeline"]
    FACTS -->|"No"| SKIP2["Drop: repeat"]
```

- **Important** = it was in Trending, or in the top 3 of its section.
- **Real new facts** = new confirmed facts, new figures, or a new development. Rewording doesn't count. AI judges this, and the result is matched against the stored facts.
- **Updates are always printed** when an important story has real new facts.
- **First print from Forming:** keep the first-seen date for the timeline. Use New for its first print and apply repeat and Update rules to prior printed versions.

### 6.6 A6 Editor (placement and ranking)

**Job:** decide where each story goes and in what order.

```mermaid
flowchart TD
    IN["Approved stories"] --> SEC{"Section clear<br/>from rules?"}
    SEC -->|"Yes"| PLACE["Assign section"]
    SEC -->|"No"| AIS["AI suggests from the<br/>fixed section list"] --> PLACE
    PLACE --> SCORE["Score every story"]
    SCORE --> TREND["Top 5 overall to Trending"]
    TREND --> RANK["Rank each section separately"]
    RANK --> CAP["Keep top 5 to 8 per section"]
    CAP --> FORMR["Rank Forming, keep top 5"]
```

- **Sections:** World News, Tools & Agents, Research, Tech News, Industry & Policy (+ Trending and Forming).
- **Boundary rule:** what a company did or shipped → Tech News; money, deals, laws, courts → Industry & Policy.
- **Score signals:** independent evidence count, number of places found, recency, whether it updates an important story, number of confirmed facts.
- **Trending:** the top 5 across all sections. A story in Trending is **not repeated** in its own section; it carries its section label instead.
- **Per section:** at most 8 stories, aiming for 5–8. **No padding:** if only 3 pass the bar, 3 are printed.
- **Forming:** at most 5 on the page, always last. The display cap does not prune pending evidence.

### 6.7 A7 Writer

**Job:** write each story's text, **only from its sources and labelled facts.**

| Produces | Rules |
|---|---|
| **Headline** | Sharp and never false: leads with the most newsworthy concrete fact, active verb, specific names, a number only if confirmed. No questions, exclamation marks, loaded or hype words; claims attributed ("…, X says") |
| **3 bullets** | Short, factual, enough to make the reader want to open it |
| **Brief** | What it is → Why it matters → Key numbers (with labels) → Confirmed vs claimed → Timeline (updates only) |
| **Source lines** | One line per evidence source explaining why it was used |

- Inputs: the story's evidence items, labelled facts, and (for updates) the earlier timeline.
- Discovery sources are never quoted or listed.

### 6.8 A8 Auditor

**Job:** treat everything the Writer produced as **untrusted** and check it.

```mermaid
flowchart TD
    W["Writer output"] --> C1{"Every name and number<br/>found in sources?"}
    C1 -->|"No"| STRIP["Remove offending lines"]
    STRIP --> C2
    C1 -->|"Yes"| C2{"Confirmed facts re-match<br/>2 evidence sources?"}
    C2 -->|"No"| FAIL["Fail"]
    C2 -->|"Yes"| C3{"Claims written as claims?<br/>Headline plain?"}
    C3 -->|"No"| FAIL
    C3 -->|"Yes"| PASS["Approved"]
    FAIL --> RW{"First failure?"}
    RW -->|"Yes"| REWRITE["Send back to Writer once"] --> W
    RW -->|"No"| FB{"Plain fallback possible<br/>from source text?"}
    FB -->|"Yes"| PLAIN["Use plain fallback"] --> PASS
    FB -->|"No"| DROP["Drop story"]
```

- **Rules do the main checks** (text and number matching). AI acts as a second reviewer for tone and claim wording.
- **Plain fallback:** use a passing evidence headline, its evidence links and up to 3 passing evidence sentences as bullets. A headline may appear with zero bullets.
- Approved stories are written to **Story Memory**.

### 6.9 A9 Assembler

**Job:** build one finished, self-contained edition.

| Part | Contents |
|---|---|
| **Edition info** | Edition key, kind (`daily` or `weekly`), IST date, 8:00 AM release |
| **Trending** | Top 5 cards |
| **Sections** | World News, Tools & Agents, Research, Tech News, Industry & Policy, in that order |
| **Forming** | Up to 5 cards, labelled unconfirmed |
| **Every story** | ID, card (headline, bullets as specified in FR-CNT-01, source count, new/update), brief if available, evidence sources with reasons and links, first-seen and updated times |
| **Run numbers** | Items collected → stories found → printed → forming, sources unreachable |

On Sunday the same build produces one `weekly` edition, with these parts in order:

1. **Today** has Sunday's newly approved Trending and section stories, including any first print from carry-over.
2. **The week** uses archived approved Print stories from the 7 IST dates ending Sunday. Take the latest approved version per story ID, select important stories by the archived importance flag and rank score, and copy each with its since-when timeline. Skip stories already in Today and earlier weekly recap copies. Use only approved stories if a withheld edition has a validated snapshot. This step makes zero AI calls.
3. **Still forming** lists up to 5 current Forming cards, clearly labelled unconfirmed. Each story ID appears in only one part.

Output goes to the **Publisher**.

---

## 7. Source Steward (weekly)

**Job:** keep the Source Registry healthy without anyone curating it by hand. It runs separately so it never threatens the publish deadline or the edition's AI budget.

```mermaid
flowchart TD
    START["Weekly run"] --> FIND["List domains linked from<br/>discovery sources this week"]
    FIND --> NEWD["Frequent domains not<br/>yet in the registry"]
    NEWD --> VET{"Vetting checks"}
    VET -->|"Pass"| ADD["Add: role, owner group,<br/>sections, tier, reason"]
    VET -->|"Fail"| REJ["Record rejection + reason"]

    START --> HEALTH["Check existing sources"]
    HEALTH --> BAD{"Failing, quiet,<br/>or unreliable?"}
    BAD -->|"Yes"| DEMOTE["Demote or remove"]
    BAD -->|"No"| KEEP["Keep"]
```

**Vetting checks for a new evidence source:**
- Real, identifiable publication with a known owner
- Publishes reporting, not mainly opinion or analysis
- Not a content farm, tabloid or state-directed outlet
- Consistently reports stories that other evidence sources confirm
- Has a working feed or listing the Collector can read

**First setup run:** checks every source in the starting list (§14) and records which ones work.

---

## 8. Story lifecycle

```mermaid
stateDiagram-v2
    [*] --> Collected
    Collected --> Dropped: fails Gatekeeper
    Collected --> Candidate: grouped into a story
    Candidate --> Forming: below the bar
    Candidate --> Printed: passes the bar and Auditor
    Forming --> Candidate: next build re-checks saved and new items
    Forming --> Expired: pending evidence reaches 7 days
    Printed --> Updated: important and real new facts
    Updated --> Updated: more real new facts
    Printed --> Expired: 7 days without update
    Updated --> Expired: 7 days without update
    Dropped --> [*]
    Expired --> [*]
```

---

## 9. One full edition, end to end

```mermaid
sequenceDiagram
    participant SCH as Scheduler
    participant ORC as Orchestrator
    participant AG as Agents A1 to A9
    participant MEM as Stores
    participant PUB as Publisher
    participant WD as Watchdog
    participant SITE as Reader site

    SCH->>ORC: 6:30 AM start (2026-12-04-daily)
    ORC->>AG: A1 Collect
    AG->>MEM: Read Source Registry
    ORC->>AG: A2 Filter, A3 Group, A4 Verify
    ORC->>AG: A5 Continuity
    AG->>MEM: Read Story Memory
    ORC->>AG: A6 Rank, A7 Write, A8 Audit
    AG->>MEM: Save approved stories
    ORC->>AG: A9 Assemble
    AG-->>PUB: Edition staged (before 7:45)
    WD->>PUB: Health check
    PUB->>SITE: 8:00 AM release
    PUB->>MEM: Archive, remove older than 7 days
    WD->>MEM: Write Run Log
```

---

## 10. Reader site flow

```mermaid
flowchart TD
    OPEN["Visitor opens the site"] --> LOAD["Load the live edition"]
    LOAD --> CONSENT{"Device storage allowed?"}
    CONSENT -->|"No"| PLAIN["Show full edition,<br/>remember nothing"]
    CONSENT -->|"Yes"| PREF["Read saved preferences"]
    PREF --> HIDE["Hide chosen sections"]
    PREF --> READ["Mark stories already read"]
    PREF --> LAST["Show: since your last visit"]
    PREF --> THEME["Apply light or dark"]
    HIDE --> SHOW["Show edition"]
    READ --> SHOW
    LAST --> SHOW
    THEME --> SHOW
    SHOW --> MORE["Tap story: open full brief"]
```

- **Since your last visit** looks back at most **7 days** (the archive limit).
- Device storage (opt-in, on the device only) holds only: hidden sections, read story IDs, last visit time, theme.
- Nothing from the reader is ever sent anywhere.

---

## 11. Where AI is used

| Block | Rules do | AI does |
|---|---|---|
| Scheduler, Orchestrator, Publisher, Watchdog | Everything | Nothing |
| A1 Collector | Everything | Nothing |
| A2 Gatekeeper | Source and type filtering, including unsure items | Deferred after launch |
| A3 Grouper | Grouping with headline corroboration; remaining uncertain items stay separate | Deferred after launch |
| A4 Verifier | **The bar, counting, labels** | Extract facts (always matched back) |
| A5 Historian | Matching, importance | Judge "real new facts" |
| A6 Editor | Scoring, ranking, caps | Section tie-breaks |
| A7 Writer | — | Writing |
| A8 Auditor | Main checks | Second review |
| A9 Assembler | Everything | Nothing |
| Source Steward | Vetting rules | Judging candidate sources |

**Principle: rules decide, AI assists.** AI never decides what is true or what gets printed.

---

## 12. Failure handling

| What fails | What happens |
|---|---|
| A source is unreachable | Skipped, logged, run continues |
| An AI provider fails or hits its limit | Next provider in the chain |
| All AI providers unavailable | Stories use the plain fallback (§6.8); edition still publishes |
| AI budget running low | Lower-ranked stories get shorter briefs |
| A step crashes | Orchestrator resumes from the last checkpoint |
| Build doesn't start | Scheduler's second check starts it |
| Cutoff reached | Edition assembled from ready stories |
| Edition fails health check | Previous edition stays live with a "delayed" note |
| Too few stories pass the bar | Fewer stories printed, never padded |
| All evidence sources for a section unreachable | That section shows "No confirmed stories this edition"; the bar is never relaxed |
| A store file is corrupted | Restored from its last-known-good copy (§13.4) |
| The Source Steward produces a bad registry | Rejected; the last-known-good registry stays in use (§13.5) |
| The main site host is down | The mirror copy serves the same edition (§13.6) |

---

## 13. Backups and redundancy

Every layer has a primary path and at least one backup. **No backup ever weakens the bar:** a backup may make an edition later, shorter or plainer, but never less checked.

### 13.1 Backup map

```mermaid
flowchart TD
    subgraph TRIG["Trigger"]
        T1["Primary trigger"] --> T2["Backup trigger"]
        T2 --> T3["Watchdog resume"]
    end

    subgraph RUN["Build"]
        R1["Run step"] --> R2["Resume from checkpoint"]
        R2 --> R3["One automatic retry"]
    end

    subgraph AIL["AI"]
        P1["Primary provider"] --> P2["Backup providers"]
        P2 --> P3["Quality ladder"]
        P3 --> P4["Plain fallback text"]
    end

    subgraph SRC["Sources"]
        S1["Several sources per section"] --> S2["Skip unreachable source"]
        S2 --> S3["Last-known-good registry"]
    end

    subgraph ED["Edition"]
        E1["New edition"] --> E2["Previous edition stays live"]
        E2 --> E3["Delayed note"]
    end

    subgraph STO["Stores"]
        D1["Validated write"] --> D2["Last-known-good copy"]
        D2 --> D3["Weekly snapshot"]
        D3 --> D4["Rebuild memory from archive"]
    end

    subgraph SITE["Site"]
        H1["Main host"] --> H2["Mirror host"]
    end
```

### 13.2 Trigger and build
| Primary | Backup 1 | Backup 2 |
|---|---|---|
| Main trigger starts the build | Second, independent trigger 15 minutes later (does nothing if the build is already running) | Watchdog starts a resume at 7:50 AM if nothing is staged |
| Step runs | Resume from the last checkpoint | One automatic retry of the failed step |

- **Only one build per edition:** if two triggers fire, the second sees the first and stops.

### 13.3 AI
- Provider chain per job (each job has its own primary and backups).
- Then the quality ladder (§5.2).
- Then plain fallback text built straight from evidence sentences (§6.8).
- **The edition always publishes,** even if every AI provider is down.

### 13.4 Stores
- **Validated writes:** a store is written to a new copy, checked (format, required fields, sensible size), and only then swapped in. A failed check keeps the old copy.
- **Last-known-good copy:** each store keeps its previous good version beside the current one.
- **Weekly snapshot:** a full copy of all stores is saved every week; the last **4 weekly snapshots** are kept. Restoring a snapshot does not extend pending evidence's expiry.
- **Story Memory can be rebuilt** from the Edition Archive if it is lost (every printed story is inside the archived editions).

```mermaid
flowchart TD
    W["New store content"] --> V{"Passes checks?"}
    V -->|"Yes"| SW["Swap in; old copy becomes<br/>last-known-good"]
    V -->|"No"| KEEP["Keep current copy; log error"]
    LOSS["Store lost or corrupted"] --> LKG{"Last-known-good<br/>copy valid?"}
    LKG -->|"Yes"| R1["Restore it"]
    LKG -->|"No"| SNAP["Restore latest weekly snapshot"]
    SNAP --> MEMQ{"Story Memory<br/>still missing?"}
    MEMQ -->|"Yes"| REB["Rebuild from Edition Archive"]
    MEMQ -->|"No"| DONE["Done"]
    R1 --> DONE
    REB --> DONE
```

### 13.5 Sources and registry
- Every section has **several evidence sources**, so one outage never empties a section.
- The Source Steward's changes are **checked before they replace the registry**. If the new registry fails validation, leaves any section with evidence from fewer than 3 owner groups, or shrinks by more than 20% in one run, it is rejected and the last-known-good registry stays in use.
- If every evidence source for a section is unreachable, the section says so. The bar is never lowered to fill it.

### 13.6 Edition and site
- If a new edition fails its health check, the **previous edition stays live** with a plain "delayed" note.
- The site and editions are published to a **main host and a mirror host** with identical files. If the main host is down, the mirror still serves the paper.

---

## 14. Appendix: starting Source Registry

The **Source Steward** checks every entry on the first setup run, records working feeds and owner groups, and maintains the list after that. Sources must be in English.

### 14.1 Evidence sources

**Wire services and major general outlets** (World News; also confirm stories in every section)
- Reuters
- Associated Press (AP)
- AFP
- BBC News
- The Guardian
- NPR
- Deutsche Welle (DW)
- The Hindu
- The Indian Express

**Established tech press** (Tech News, Tools & Agents)
- Ars Technica
- The Verge
- TechCrunch
- Wired
- The Register
- VentureBeat
- InfoQ
- The New Stack
- IEEE Spectrum
- MIT Technology Review

**Business, industry and policy** (Industry & Policy)
- Reuters Business
- AP Business
- CNBC
- Axios
- Politico (technology coverage)
- Mint
- Bloomberg (paywalled: headline and excerpt only)
- Financial Times (paywalled: headline and excerpt only)

**Science and research publications** (Research)
- Nature (news)
- Science (news)
- New Scientist
- Quanta Magazine
- Scientific American
- MIT Technology Review
- IEEE Spectrum

### 14.2 Discovery sources

- **Hacker News:** front page and Show HN
- **Subreddits:** r/opencode, r/google_antigravity, r/LocalLLaMA, r/MachineLearning
- **Official company blogs:** OpenAI, Anthropic, Google, Google DeepMind, Meta AI, Microsoft, Amazon / AWS, NVIDIA, Hugging Face, Mistral AI, GitHub
- **GitHub trending**
- **arXiv listings:** cs.AI, cs.CL, cs.LG

### 14.3 Always excluded
Opinion and analysis sections of any outlet, clickbait, entertainment, tabloids, state-directed media, content farms, press-release aggregators, and forum or social threads other than the discovery list above (which never count as evidence).
