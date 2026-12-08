# Since When — Theme and Site Style

This document defines how Since When looks and reads: the design principles, fonts, colours for light and dark themes, labels, spacing, the grid, site structure, page layouts, components, states and accessibility. It is the single reference for building the reader site (`Architecture.md` §13) and how it shows the edition data (`Architecture.md` §10.2).

Related: `IDEA.md`, `ProcessFlow.md`, `Architecture.md`.

The current site uses the same layout for daily and Sunday editions. The Sunday masthead says *Weekly Edition*. The week recap, linked Updates in live data, read tracking, “Since your last visit”, installation and offline reading are **not built yet**.

---

## 1. Direction: a modern broadsheet

A serif-led newspaper made for screens. It is calm, premium and free of distraction, and built for reading every day.

### 1.1 Principles
1. **Typography carries the design.** Hierarchy comes from size, weight and spacing, not boxes or colour.
2. **Edgeless by default.** Lines appear only where they give structure: between sections, between columns, between stories in a list. Nothing else gets a border.
3. **Colour only means something.** The page is ink on warm paper. Colour appears only in verification labels and the single accent for links and focus.
4. **Quiet.** No motion, no decoration, no images. The news is the only thing on the page.
5. **The same paper everywhere.** The front page, story page, past editions, About page and settings share one background, one type system and one rhythm.

### 1.2 What this site never does
These are the visual habits that make a site look generic or AI-generated. All are banned:

- Gradients, glassmorphism, blur, glow, noise textures
- Drop shadows, hover lift, elevation
- Rounded cards, pill buttons, pill badges, rounded corners of any kind
- Card grids with boxes around every item
- Purple, teal or neon accents; rainbow section colours
- Emoji, icon sets, illustrations, stock photos, avatars
- Sparkle or "AI" marks, typing effects, shimmer loading skeletons
- Large hero banners, marketing copy, "Welcome to…" text
- Animated counters, carousels, auto-playing anything
- Centre-aligned body text; text in all caps longer than a label

### 1.3 What makes it feel premium instead
- Real typographic detail: curly quotes (" " ' '), en dashes for ranges (8–10), em dashes for breaks, a proper ellipsis (…), non-breaking spaces between numbers and units
- Balanced headline wrapping (no single word alone on the last line); good wrapping for body text
- Tabular figures wherever numbers line up
- One consistent spacing rhythm (§5)
- Hairline rules drawn at exactly 1px
- Generous margins and a strict reading width

---

## 2. Typography

### 2.1 Fonts

| Role | Family | Weights | Why |
|---|---|---|---|
| Masthead nameplate only | **Since When Nameplate**, a title-only subset of **UnifrakturMaguntia** | 400 | Blackletter nameplate with the accessible name “Since When” |
| Headlines and linked report titles | **Libre Caslon Condensed** | 700 | Compact display face with Latin and Latin Extended cuts |
| Prose, labels, navigation, outlet lines, times and tables | **Newsreader**, fixed at optical size 18 | 400, 400 italic | Small capitals for labels and section names, and italics for decks and attribution |
| Settings sheet | System sans | Native | Familiar controls |

- The WOFF2 files and their SIL Open Font License texts are self-hosted in `site/public/fonts/`. The UnifrakturMaguntia derivative is named *Since When Nameplate* in CSS and font metadata to respect its Reserved Font Name.
- Latin and Latin Extended headlines have separate `unicode-range` rules. Latin accents such as é load with Latin. Characters such as ż and İ trigger the extended cut.
- All faces use `font-display: swap`. Georgia regular and italic are adjusted to the Newsreader metrics. Times New Roman Bold and its metric-compatible Liberation Serif Bold are adjusted separately to match the nameplate and headlines.
- Preload the nameplate, headline Latin and Newsreader Regular only (53,732 bytes). The December 8 edition initially loads 85,528 font bytes, down from 168,628. All five shipped WOFF2s total 97,584 bytes, within the 200,000-byte budget (TRD §11.6).

### 2.2 Font features
| Where | Feature |
|---|---|
| Everywhere | Kerning on, standard ligatures on |
| Numbers in tables, meta, counts | Tabular lining figures (`font-variant-numeric: tabular-nums lining-nums`) |
| Body text | Proportional lining figures (`font-variant-numeric: proportional-nums`). Newsreader has no old-style figures (owner's decision, T-M3-01) |
| Section headings, labels and edition kind | Small capitals |
| Decks, outlet names and timestamps | Italic |

### 2.3 Type scale

Desktop / phone sizes. The phone layout applies below 720px.

| Token | Use | Font | Size | Weight | Line height | Tracking |
|---|---|---|---|---|---|---|
| `nameplate` | "Since When" | Since When Nameplate | 100 / 54px | 400 | 1.0 | 0 |
| `lead` | Top stories lead headline | Libre Caslon Condensed | 60–72 / 38px | 700 | 1.04 | 0 |
| `section-lead` | Standalone information page heading | Libre Caslon Condensed | 32 / 25px | 700 | 1.1 | 0 |
| `story-page` | Headline on story page | Libre Caslon Condensed | 52 / 36px | 700 | 1.06 | 0 |
| `headline` | Standard story headline | Libre Caslon Condensed | 28 / 24px | 700 | 1.08 | 0 |
| `body` | Briefs, fact lists and sources | Newsreader | 19 / 18px | 400 | 1.6 | 0 |
| `brief` | Compact headline | Libre Caslon Condensed | 19px | 700 | 1.1 | 0 |
| `opening` | Opening deck | Newsreader italic | 26 / 22px | 400 | 1.24 | 0 |
| `section-title` | Section names | Newsreader | 18px | 600 | 1.2 | 0.07em, small caps |
| `label` | Status and verification labels | Newsreader | 16px | 600 | 1.2 | 0.05em, small caps |
| `meta` | Dates, outlet credit, edition line | Newsreader | 14px and up | 400 | 1.4 | 0.01em |
| `ui` | Nav and buttons | Newsreader or system sans inside Settings | 14px | 500 | 1.3 | 0.01em |
| `table` | Numbers tables | Newsreader | 14px | 400 | 1.45 | 0, tabular figures |

### 2.4 Text rules
- Running text is justified with English hyphenation when the type has a comfortable measure. Narrow columns and columns made narrow by larger text align at the left. Subsequent paragraphs use first-line indents.
- Headlines balance their lines. The wide lead beside In brief uses natural wrapping to keep phrases together. Headlines and decks keep their supplied words and case. Headlines with unusually long unbroken words use more compact type in narrow columns.
- Running paragraphs are capped at 56ch. The story page uses a 66ch reading column for the headline, source links and fact tables.
- Links in body text are accent-coloured with a 1px underline offset 3px below the text. No underline on headline links.
- The site inserts story text as text through the DOM, using `textContent` and text nodes.

---

## 3. Colour

### 3.1 Light theme: warm paper

| Token | Hex | Use | Contrast on background |
|---|---|---|---|
| `--bg` | `#F6F1E4` | Page background, the same on every page | — |
| `--ink` | `#1B1916` | Nameplate, headlines, body | 15.6 : 1 |
| `--ink-2` | `#47443D` | Bullets, secondary text | 8.6 : 1 |
| `--muted` | `#6B665C` | Meta, timestamps, read headlines, Forming text | 5.1 : 1 |
| `--rule` | `#C5B9A7` | Hairlines (structure only, never text) | — |
| `--accent` | `#304761` | Links, focus outline, active nav item | 8.5 : 1 |
| `--sheet` | `#FCFAF6` | Settings sheet only, a step lighter than the page | — |
| `--selection` | `#E4DDCD` | Text selection background | — |

### 3.2 Dark theme: warm ink

| Token | Hex | Use | Contrast on background |
|---|---|---|---|
| `--bg` | `#191613` | Page background | — |
| `--ink` | `#EDE4D3` | Nameplate, headlines, body (warm off-white, less glare) | 14.3 : 1 |
| `--ink-2` | `#BEB8AC` | Bullets, secondary text | 9.1 : 1 |
| `--muted` | `#948E82` | Meta, read headlines, Forming text | 5.5 : 1 |
| `--rule` | `#585044` | Hairlines | — |
| `--accent` | `#A5BAD1` | Links, focus, active nav | 9.0 : 1 |
| `--sheet` | `#1C1B18` | Settings sheet only | — |
| `--selection` | `#3A372F` | Text selection background | — |

Text contrast is at least 4.5 : 1 in both themes.

### 3.3 Theme behaviour
- **Default:** follows the device setting (`prefers-color-scheme`).
- **Switch:** a text button in the navigation toggles *Light / Dark*. The choice is saved in opt-in device storage (`TRD.md` §11.4).
- **No flash:** a small, same-origin script in `<head>` applies the saved theme before the page paints.
- **Instant switch:** no fade or transition.
- `color-scheme` is set so browser controls (scrollbars, form fields) match the theme.

---

## 4. Labels

Labels use Newsreader small capitals and ink or verification colours, without borders or fills.

| Label | Light | Dark | Where it appears | Meaning |
|---|---|---|---|---|
| **Update** | `--accent` | `--accent` | Card or story status when supplied | Continues an important earlier story. Live linked Updates are **not built yet**. |
| **Confirmed** | `#2E6A3E` (5.7 : 1) | `#8CC79B` (9.2 : 1) | Story page, beside facts and numbers | 2 independent sources agree |
| **Claim** | `#855A0C` (5.4 : 1) | `#E0B567` (9.4 : 1) | Story page | One side only |
| **Figures differ** | `#9E3A2C` (6.0 : 1) | `#E8917F` (7.5 : 1) | Card (only when it applies) and story page | Sources disagree on a number |
| **Forming** | `--muted` | `--muted` | Forming section | Not yet verified |
| **Read** | `--muted` | `--muted` | Required on cards after opening | Reader has opened it. **Not built yet.** |

- The **front page stays quiet**: cards show the *Update* status when supplied and, when it applies, *Figures differ*. *Confirmed* and *Claim* appear in the full story, beside each fact.
- **Colour is never the only signal.** Every label is a word, so it works for colour-blind readers and in greyscale.

---

## 5. Spacing, grid and rules

### 5.1 Spacing scale
Base unit **4px**. Only these steps are used:

`4 · 8 · 12 · 16 · 24 · 32 · 48 · 64 · 96`

| Use | Space |
|---|---|
| Label → headline | 8 |
| Headline → paragraphs | 12 |
| Between stories in a column | 32 (with a hairline at the midpoint) |
| Section title → section lead | 24 |
| Between sections | 32 |
| Before an unreachable notice | 24 |
| Page side margin | 48 desktop / 32 tablet / 20 phone |

### 5.2 Grid

| Breakpoint | Width | Columns | Gutter |
|---|---|---|---|
| Phone | < 720px | 1 | — |
| Tablet | 720–1079px | 2 | 32px |
| Desktop | ≥ 1080px | 12 tracks, lead uses 8 alongside In brief | 24–32px |

- **Maximum content width:** 1180px, centred.
- **Story page reading column:** 66 characters (about 680px), centred.

### 5.3 Rules (the only edges on the site)

| Rule | Where | Style |
|---|---|---|
| Masthead rules | Above the ears and under the nameplate | 1px above, 3px and 1px below, full content width |
| Section rule | Above each section title | 3px and 1px `--ink`, full content width |
| Column rule | Between newspaper columns | 1px `--rule`, vertical |
| Story divider | Between stories in a column | 1px `--rule`, column width |
| In brief divider | Between brief entries | Short centred 1px `--rule` |
| Forming rule | Above Forming | 1px `--muted` |

Nothing else has a border: no cards, no boxes, no outlined buttons, no outlined labels. **All corners are square.**

---

## 6. Site structure

### 6.1 Pages

| Page | Address | Purpose |
|---|---|---|
| **Front page** | `/` | The live edition |
| **Story** | `/#/story/<id>` | Headline, any available brief, evidence links and disclosure |
| **Past editions** | `/#/editions` | The last 7 days |
| **A past edition** | `/#/edition/<key>` | That edition's front page, marked as past |
| **How this paper is made** | `/#/about` | The bar, sources, AI disclosure, latest run numbers |
| **Disclaimer & Privacy** | `/#/legal` | Disclaimer, Privacy Policy, AI policy (`CONTENT.md` §6) |
| **Settings** | A sheet opened from the navigation | Hide sections, theme, device storage |

```mermaid
flowchart TD
    FP["Front page"] --> ST["Story page"]
    ST --> FP
    ST --> NX["Next story in section"]
    FP --> PE["Past editions"]
    PE --> PED["A past edition"]
    PED --> ST
    FP --> AB["How this paper is made"]
    FP --> LG["Disclaimer and Privacy"]
    FP --> SE["Settings sheet"]
```

### 6.2 Persistent elements
- **Masthead** on the front page and past editions (full); a slim version (nameplate only, smaller) on the story, past editions list, About and Legal pages.
- **Section nav** on the front page and past editions only.
- **Footer** on every page.
- About, Past editions and Legal links are in the footer. About also appears in the front-page navigation.

---

## 7. Front page

### 7.1 Order, top to bottom

1. Masthead and sticky section navigation
2. Top stories, with the lead and any In brief entries
3. World News, Tools & Agents, Research, Tech News and Industry & Policy, in that order
4. Still forming
5. Footer

Hidden sections and their placements leave the front page and navigation. Sections with no stories to display are omitted. The FR-SEC-06 notice appears for an empty section named in `sections_unreachable`.

### 7.2 Desktop wireframe

```text
──────────────────────────────────────────────────────────────────────
Checked news, once a day    Tuesday, 8 December 2026  Daily Edition Free
                             Since When
══════════════════════════════════════════════════════════════════════
Top stories   World   Tech   Still forming      Settings   Dark  About
──────────────────────────────────────────────────────────────────────
Section of the lead                           │ IN BRIEF
The lead headline, balanced over              │ Headline
two or three lines                            │ Tech News · From BBC and NPR
                                              │ ──────────────────────
Larger opening sentence in italic       │ Headline
                                              │ World News · From DW and BBC
Continuation column   │ Continuation column  │
From BBC, NPR and 2 more · 8 Dec, 7:10 AM IST  │
HOW OTHERS REPORTED IT                        │
Outlet · report title │ Outlet · report title │
──────────────────────────────────────────────────────────────────────
Supporting story      │ Supporting story     │ Supporting story
══════════════════════════════════════════════════════════════════════
WORLD NEWS
Section lead                         │ Supporting stories
```

### 7.3 Phone

The date, nameplate and navigation leave room for the lead headline and opening sentence at 375 × 667. Stories stack in reading order, with the lead before In brief and the supporting stories. A scroll hint appears alongside the controls when the links overflow.

### 7.4 Masthead

A thin rule tops the masthead ears. The tagline sits on the left, the long IST date sits in the middle, and the edition kind and Free sit on the right. The nameplate sits below the ears and above a thick-and-thin rule. Past editions retain the kind and show *Past Edition* and a link to today's paper. Sunday uses the same layout and says *Weekly Edition*. The seven-day view remains deferred.

### 7.5 Section nav

Only sections with displayed stories have links. The first link is current at the top of the page, and the underline follows the sections during scrolling. On narrow screens the links scroll horizontally. A jump lands below the sticky menu. *Settings*, *Dark* or *Light*, and *About* are in the menu line.

### 7.6 Since your last visit

Deferred. FR-PREF-04 specifies the view of new or updated stories since the last visit for readers who enable device storage.

### 7.7 Top stories

The first story with text leads, or the first story if they all lack text. A lead with text uses eight of twelve desktop columns beside In brief. Without a rail the lead takes the full width. Its opening sentence is a larger italic deck. Running text flows in two columns on desktop when there are multiple paragraphs and the columns have sufficient measure. How others reported it gives up to four distinct other outlets and their unchanged report titles as links in two columns. The source whose title matches the lead headline supplies the primary outlet, with the first source as a fallback. The lead needs at least three distinct outlets to show this panel. Phones omit it. In brief takes up to seven headline-only printed stories, in Top stories order and then section order. It shows their headline, section and outlets. A story appears once. Remaining headline-only stories keep their original placement in compact type. If Top stories is empty, the first populated section can carry In brief. A headline-only lead sits above a multi-column In brief on desktop so the long list has room to spread across the page.

The other Top stories use equal columns with thin dividing rules on desktop, up to four across. Tablet uses pairs when there are two or four and a single stack for one or three. Phones use a single stack.

### 7.8 Sections (World News to Industry & Policy)

A thick-and-thin rule and centred small-cap heading introduce each section. The lead stands alone when the section has one story. On tablet and desktop it takes the wider column when it shares a row with the next story. Remaining stories fill a separate two-column grid in reading order. A final unpaired story spans that grid.

### 7.9 Still forming

A lighter rule and the line *Reported, not yet verified* introduce the final section when it has stories. Its entries use a compact headline and smaller paragraphs.

### 7.10 Footer

A small centred square marks the end of the last news section. A rule separates the footer from the paper. The live front page shows the next release here. Edition counts, archive and policy links, and the privacy and publisher credits follow.

---


## 8. Story card

### 8.1 Anatomy

The headline links to the full story. Sentences run as separate paragraphs in their supplied order. Cards use the available bullets first and fall back to brief text when there are no bullets. The italic credit begins with *From*, names up to two distinct outlets from `sources[]`, and gives the number of remaining distinct outlets. Timestamps are displayed as *7 Dec, 11:58 PM IST* and carry the original ISO date-time. In brief entries show their section and outlets below the headline in one metadata line.

### 8.2 Behaviour

Lead, everyday and compact headlines establish the hierarchy. Section leads use the everyday headline size in a wider column. Update, Figures differ and Forming stay visible where they apply. The link gets an underline on hover and a square accent outline on keyboard focus. Opened-story marking remains deferred.

---


## 9. Story page

### 9.1 Layout

A slim nameplate sits above a centred reading column of up to 66 characters. The story starts with the section and any Update label, then the headline, outlet names, first-seen and updated times, and independent source count.

### 9.2 Reading order

The first supplied sentence is a larger italic deck. Other sentences run in separate paragraphs, with bullets first and any distinct brief sentences after them. A story without text shows *We could not summarise this story. Read the full reports below.*

Facts retain their labels, attribution and source names. The brief selects the key numbers and fact lists when supplied. Without a brief the available facts determine which groups to show. The timeline for an Update runs newest first.

*Read the full reports* lists the outlet, linked headline and IST publication time for each report. A specific reason for including a report follows its time. The story ends with the writing disclosure, a link back to the front page and, when available, the next story. The next story in the same section takes precedence.

### 9.3 Key numbers table
- No vertical lines and no outer border. A 1px `--ink` rule under the header row and 1px `--rule` lines between rows.
- Columns: *What · Value · Label · Source*.
- **Figures differ:** one row per source value, with the *What* cell spanning those rows and the label *Figures differ* shown once.
- Numbers right-aligned in tabular figures; units in `--muted`.
- On phones the table becomes stacked rows (*What* above, then value · label · source).

### 9.4 Sharing
- A *Copy link* text button beside the meta line. It copies the story address and confirms with the button text changing to *Copied* for 2 seconds.
- The browser title includes the story headline. A separate link preview for each story is **not built yet**.

---

## 10. Other pages

### 10.1 Past editions (`/#/editions`)
- Slim masthead, page title *Past editions* (`section-lead` style).
- A list, newest first, grouped by day:
  *4 Dec, 8:00 AM IST · Daily · 34 stories*
- Each row is a link; `--rule` dividers between rows.
- Note at the bottom (`meta`): *Editions are kept for 7 days.*

### 10.2 How this paper is made (`/#/about`)
Slim masthead; one reading column; plain prose with `section-title` sub-heads:
- When editions are published
- The bar and fact labels (see the difference between the current verifier and the owner rule in `PRD.md`)
- What is left out
- How sources are chosen
- AI use and checks. The current site wording predates the plain live build. See `CONTENT.md` §5.
- The latest run's numbers
- Privacy: no accounts, ads or tracking; what optional device storage keeps

### 10.3 Settings sheet

*Settings* opens a modal sheet from the nav line. The sheet sits on the right on desktop and at the bottom on phones. It opens instantly. A thin rule marks the inner edge and a flat overlay dims the page behind it.

The sheet contains a checkbox for each section, the *Device*, *Light* and *Dark* theme options, device storage controls, *Clear my data* and *Done*. Focus stays inside while it is open and returns to *Settings* when the reader closes it with *Done*, Escape or a click outside.

### 10.4 Storage consent

The sheet asks *Remember your sections and theme on this device?* with *Yes* and *No*. Choices stay in memory until the reader accepts with *Yes* or enables *Remember my choices on this device*. A refusal lasts for the current visit. Unknown section IDs in a saved record are ignored and its valid theme still applies before paint.

---


## 11. States

| State | What the reader sees |
|---|---|
| **Loading** | The masthead and reader controls appear immediately. Section links appear with the edition. No spinner and no shimmer skeleton. If loading takes more than 1 second, one `meta` line: *Loading the edition…* |
| **Delayed edition** | The previous edition remains available. The renderer can show *The weekly edition is delayed. You're reading the daily edition of 4 December.* It needs a delayed status for that edition. Automatic delayed status is **not built yet**. |
| **Past edition** | Masthead note *Past Edition* and a link to today's edition |
| **Unreachable section (FR-SEC-06)** | *No confirmed stories in this section this edition.* |
| **Story not found** (older than 7 days) | *This story is no longer in the archive. Stories are kept for 7 days.* with a link to the front page |
| **Offline** | Required offline view of the last opened edition, with a line such as *You're offline. Showing the edition from 8:00 AM.* **Not built yet.** |
| **Error** | *The edition couldn't be loaded. Try again* (*Try again* is a text button) |

All state messages are plain sentences in `meta` or `body` style. No icons, no coloured boxes.

---

## 12. Interaction and motion
- **Motion:** navigation, theme changes and Settings respond instantly.
- **Hover:** only underlines. Never colour fills, shadows or movement.
- **Buttons are words:** *Settings*, *Dark*, *Show*, *Copy link*, *Done*, *Try again*, in `ui` style, `--ink`; underline on hover.
- **Cursor:** the default pointer on links; nothing custom.
- **Tap targets:** at least 44 × 44px on phones, achieved with padding, not visible boxes.

---

## 13. Accessibility
- All text meets WCAG AA contrast (§3).
- A visible **focus outline** on everything that can be focused: 2px `--accent`, square, offset 3–4px.
- A **skip link** (*Skip to the news*) as the first focusable element.
- Real structure: one `<h1>` per page (the nameplate on the front page, the headline on story pages); `<h2>` for sections; `<h3>` for story headlines; `<nav>`, `<main>`, `<article>`, `<footer>`.
- Labels are words, never colour alone.
- Works at 200% zoom and with larger browser text sizes. All sizes are in `rem`.
- Respects `prefers-reduced-motion` and `prefers-color-scheme`.
- A4 print uses dark ink on white paper with 15mm margins, headline and paragraph break rules, and the source citations. Screen controls are hidden.
- The document language is `en`. Timestamps use *7 Dec, 11:58 PM IST*, and machine-readable `<time>` elements carry ISO values.

---

## 14. Design tokens (CSS custom properties)

```css
:root {
  /* colour: light */
  --bg: #F6F1E4;  --ink: #1B1916;  --ink-2: #47443D;  --muted: #6B665C;
  --rule: #C5B9A7;  --accent: #304761;  --sheet: #FCFAF6;  --selection: #E4DDCD;
  --label-confirmed: #2E6A3E;  --label-claim: #855A0C;  --label-differ: #9E3A2C;

  /* type */
  --font-serif: "Newsreader", "Newsreader fallback", Georgia, "Times New Roman", serif;
  --font-nameplate: "Since When Nameplate", "Since When Nameplate fallback", Georgia, serif;
  --font-headline: "Libre Caslon Condensed", "Libre Caslon Condensed fallback", Georgia, serif;
  --font-sans: system-ui, -apple-system, "Segoe UI", sans-serif;

  /* space */
  --s-1: 4px; --s-2: 8px; --s-3: 12px; --s-4: 16px; --s-5: 24px;
  --s-6: 32px; --s-7: 48px; --s-8: 64px; --s-9: 96px;

  /* layout */
  --content-max: 1180px;  --measure: 66ch;  --rule-w: 1px;
}

[data-theme="dark"] {
  --bg: #191613;  --ink: #EDE4D3;  --ink-2: #BEB8AC;  --muted: #948E82;
  --rule: #585044;  --accent: #A5BAD1;  --sheet: #1C1B18;  --selection: #3A372F;
  --label-confirmed: #8CC79B;  --label-claim: #E0B567;  --label-differ: #E8917F;
}
```

- `border-radius` is never set anywhere; the default of 0 stays.
- `box-shadow`, `filter`, `backdrop-filter` and gradient backgrounds are never used.

---

## 15. Data → display map

| Edition or story field | Shown as |
|---|---|
| `kind`, `date`, `release_at` | Masthead kind and long date, with the original release timestamp in `datetime` |
| `trending[]` | Top stories lead, In brief entries and supporting row |
| `sections` | Section lead, supporting stories and eligible In brief entries |
| `sections_unreachable` | FR-SEC-06 notice for an empty section |
| `forming[]` | Still forming when stories are present |
| `status`, `facts[].label` | Update and verification labels |
| `headline`, `bullets[]`, `brief.what`, `brief.why` | Headline and separate paragraphs |
| `brief.numbers[]`, `brief.confirmed[]`, `brief.claimed[]` | Key numbers and fact lists |
| `timeline[]` | Update timeline |
| `sources[]` | Outlet credits, other reports on the front-page lead, and full reports |
| `written_by` | Writing disclosure |
| `stats` | Footer run numbers |
| `status.json` delayed | Delayed-edition line |
