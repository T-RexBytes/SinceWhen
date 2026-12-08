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
| Nameplate, headlines, body | **Newsreader** (600 variable in optical size; 400 and 400 italic fixed at optical size 18) | 400, 400 italic, 600 | Designed for reading news on screens. Optical sizing keeps headlines sharp from 20 to 56px; body text uses the cut drawn for its size. |
| Labels, meta, navigation, buttons, tables | **Since When Sans**: our subset of **IBM Plex Sans**, renamed (see below) | 400, 500, 600 | Precise and neutral, with a slight technical tone suited to a tech-leaning paper. Clearly different from the serif. |

- **Licence:** both are under the SIL Open Font License, which allows free use, self-hosting and modification. The licence texts ship next to the font files.
- **Since When Sans:** IBM Plex Sans has the Reserved Font Name "Plex", and a subset is a modified version under the OFL, so our subset can't use that name. It is renamed *Since When Sans* in the font file and in CSS. The origin is credited in `site/public/fonts/README.md` (owner's decision, T-M3-01).
- **Self-hosted** as WOFF2 files in `site/public/fonts/` (TRD §2), subset to Latin + Latin Extended + common punctuation and symbols. No requests to font CDNs. Four files, **at most 200 KB in total** (TRD §11.6):
  - `Newsreader-Regular.woff2`: 400, optical size fixed at 18 (body sizes 16.5–19px)
  - `Newsreader-Italic.woff2`: 400 italic, optical size fixed at 18
  - `Newsreader-SemiBold.woff2`: 600, variable optical size 20–56 (every headline size)
  - `SinceWhenSans.woff2`: variable weight 400–600
- Fixing the 400 styles at optical size 18 keeps the fonts within the size budget (variable optical size roughly doubles each file). It was the owner's decision (T-M3-01).
- `font-display: swap` with metric-matched fallbacks, so the layout doesn't jump while fonts load:
  - Serif fallback: `Georgia, "Times New Roman", serif`
  - Sans fallback: `system-ui, -apple-system, "Segoe UI", sans-serif`
  - Metric matching: `"Newsreader fallback"` (local Georgia) and `"Since When Sans fallback"` (local Segoe UI) are scaled with `size-adjust` and ascent/descent overrides to the web fonts' metrics, and come first in each fallback list (§14).
- Only the files used on every page are preloaded: Newsreader regular and semibold, Since When Sans (one file for all its weights).

### 2.2 Font features
| Where | Feature |
|---|---|
| Everywhere | Kerning on, standard ligatures on |
| Numbers in tables, meta, counts | Tabular lining figures (`font-variant-numeric: tabular-nums lining-nums`) |
| Body text | Proportional lining figures (`font-variant-numeric: proportional-nums`). Newsreader has no old-style figures (owner's decision, T-M3-01) |
| Newsreader headlines (600) | Optical size matched automatically (`font-optical-sizing: auto`), 20–56 |

### 2.3 Type scale

Desktop / phone sizes. Phone applies below 720px.

| Token | Use | Font | Size | Weight | Line height | Tracking |
|---|---|---|---|---|---|---|
| `nameplate` | "Since When" | Newsreader | 56 / 36px | 600 | 1.0 | −0.02em |
| `lead` | Trending lead headline | Newsreader | 44 / 30px | 600 | 1.1 | −0.015em |
| `section-lead` | Section lead headline | Newsreader | 32 / 25px | 600 | 1.15 | −0.01em |
| `story-page` | Headline on story page | Newsreader | 40 / 29px | 600 | 1.12 | −0.015em |
| `headline` | Standard story headline | Newsreader | 22 / 20px | 600 | 1.25 | −0.005em |
| `body` | Briefs, fact lists and sources | Newsreader | 19 / 18px | 400 | 1.6 | 0 |
| `bullet` | Card bullets | Newsreader | 17 / 16.5px | 400 | 1.5 | 0 |
| `section-title` | Section names | Since When Sans | 13px | 600 | 1.2 | 0.12em, uppercase |
| `label` | Status and verification labels | Since When Sans | 11.5px | 600 | 1.2 | 0.1em, uppercase |
| `meta` | Dates, source counts, edition line | Since When Sans | 13px | 400 | 1.4 | 0.01em |
| `ui` | Nav, buttons, settings | Since When Sans | 14px | 500 | 1.3 | 0.01em |
| `table` | Numbers tables | Since When Sans | 14px | 400 | 1.45 | 0, tabular figures |

### 2.4 Text rules
- Body and bullets are left-aligned, never justified.
- Headlines use balanced wrapping (`text-wrap: balance`); body uses pretty wrapping (`text-wrap: pretty`).
- No hyphenation in headlines. Body hyphenation is automatic in English, on narrow screens only.
- Reading width: **at most 66 characters** on the story page and in section leads.
- Links in body text are accent-coloured with a 1px underline offset 3px below the text. No underline on headline links.
- The site inserts story text as text through the DOM, using `textContent` and text nodes.

---

## 3. Colour

### 3.1 Light theme: warm paper

| Token | Hex | Use | Contrast on background |
|---|---|---|---|
| `--bg` | `#F8F5EE` | Page background, the same on every page | — |
| `--ink` | `#1B1A17` | Nameplate, headlines, body | 16.0 : 1 |
| `--ink-2` | `#47443D` | Bullets, secondary text | 8.9 : 1 |
| `--muted` | `#6B665C` | Meta, timestamps, read headlines, Forming text | 5.2 : 1 |
| `--rule` | `#DDD7CA` | Hairlines (structure only, never text) | — |
| `--accent` | `#234B7A` | Links, focus outline, active nav item | 8.2 : 1 |
| `--sheet` | `#FCFAF6` | Settings sheet only, a step lighter than the page | — |
| `--selection` | `#E4DDCD` | Text selection background | — |

### 3.2 Dark theme: warm ink

| Token | Hex | Use | Contrast on background |
|---|---|---|---|
| `--bg` | `#151412` | Page background | — |
| `--ink` | `#ECE7DD` | Nameplate, headlines, body (warm off-white, less glare) | 14.9 : 1 |
| `--ink-2` | `#BEB8AC` | Bullets, secondary text | 9.3 : 1 |
| `--muted` | `#948E82` | Meta, read headlines, Forming text | 5.7 : 1 |
| `--rule` | `#2F2D28` | Hairlines | — |
| `--accent` | `#93B4E0` | Links, focus, active nav | 8.6 : 1 |
| `--sheet` | `#1C1B18` | Settings sheet only | — |
| `--selection` | `#3A372F` | Text selection background | — |

Every text colour meets WCAG AA on its background (the lowest is 5.2 : 1), so all text is comfortable to read, not just the large text.

### 3.3 Theme behaviour
- **Default:** follows the device setting (`prefers-color-scheme`).
- **Switch:** a text button in the masthead toggles *Light / Dark*. The choice is saved in opt-in device storage (`TRD.md` §11.4).
- **No flash:** a small, same-origin script in `<head>` applies the saved theme before the page paints.
- **Instant switch:** no fade or transition.
- `color-scheme` is set so browser controls (scrollbars, form fields) match the theme.

---

## 4. Labels

Labels are **words only**: small uppercase Since When Sans in colour, with **no border, no background and no pill shape**. They identify; they don't decorate.

| Label | Light | Dark | Where it appears | Meaning |
|---|---|---|---|---|
| **New** | `--muted` | `--muted` | Card status | The live build assigns New to each story it places. It does not check earlier editions. |
| **Update** | `--accent` | `--accent` | Card or story status when supplied | Continues an important earlier story. Live linked Updates are **not built yet**. |
| **Confirmed** | `#2E6A3E` (5.9 : 1) | `#8CC79B` (9.4 : 1) | Story page, beside facts and numbers | 2 independent sources agree |
| **Claim** | `#855A0C` (5.6 : 1) | `#E0B567` (9.6 : 1) | Story page | One side only |
| **Figures differ** | `#9E3A2C` (6.2 : 1) | `#E8917F` (7.7 : 1) | Card (only when it applies) and story page | Sources disagree on a number |
| **Forming** | `--muted` | `--muted` | Forming section | Not yet verified |
| **Read** | `--muted` | `--muted` | Required on cards after opening | Reader has opened it. **Not built yet.** |

- The **front page stays quiet**: cards show only the status (*New* / *Update*) and, when it applies, *Figures differ*. *Confirmed* and *Claim* appear in the full story, beside each fact.
- **Colour is never the only signal.** Every label is a word, so it works for colour-blind readers and in greyscale.

---

## 5. Spacing, grid and rules

### 5.1 Spacing scale
Base unit **4px**. Only these steps are used:

`4 · 8 · 12 · 16 · 24 · 32 · 48 · 64 · 96`

| Use | Space |
|---|---|
| Label → headline | 8 |
| Headline → bullets | 12 |
| Between bullets | 6 (the one half-step, for tight lists) |
| Between stories in a column | 32 (with a hairline at the midpoint) |
| Section title → section lead | 24 |
| Between sections | 64 tablet and desktop / 48 phone |
| Between consecutive empty sections | 12 |
| Page side margin | 48 desktop / 32 tablet / 20 phone |

### 5.2 Grid

| Breakpoint | Width | Columns | Gutter |
|---|---|---|---|
| Phone | < 720px | 1 | — |
| Tablet | 720–1079px | 2 | 32px |
| Desktop | ≥ 1080px | 2 (12-col underlying grid) | 48px |

- **Maximum content width:** 1180px, centred.
- **Story page reading column:** 66 characters (about 680px), centred.

### 5.3 Rules (the only edges on the site)

| Rule | Where | Style |
|---|---|---|
| Masthead rule | Under the masthead | 1px `--ink`, full content width |
| Section rule | Above each section title | 1px `--ink`, full content width |
| Column rule | Between the two newspaper columns | 1px `--rule`, vertical |
| Story divider | Between stories in a column | 1px `--rule`, column width |
| Section-lead divider | Under each section's lead story | 1px `--rule`, full width |
| Forming rule | Above Forming | 1px `--rule` (lighter than other section rules, to mark it as quieter) |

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
| **Settings** | A sheet opened from the masthead | Hide sections, theme, device storage |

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
- About, Past editions and Legal links are in the footer. The masthead has the paper's name. There is no motto or About link in the masthead.

---

## 7. Front page

### 7.1 Order, top to bottom
1. Masthead
2. Section nav (sticky)
3. Since your last visit (required with device storage on and new stories to show, **not built yet**)
4. Trending
5. World News
6. Tools & Agents
7. Research
8. Tech News
9. Industry & Policy
10. Forming
11. Footer

Hidden sections (from settings) are removed from both the page and the nav.
Empty sections remain in both places unless the reader hides them.

### 7.2 Desktop wireframe

```
──────────────────────────────────────────────────────────────────────
                            Since When
  DAILY EDITION · FRIDAY, 4 DECEMBER 2026 · 8:00 AM IST     Settings  Dark
                     Next edition tomorrow at 8:00 AM IST
══════════════════════════════════════════════════════════════════════
 Trending   World   Tools & Agents   Research   Tech   Industry & Policy   Forming
──────────────────────────────────────────────────────────────────────
 TRENDING
──────────────────────────────────────────────────────────────────────
 NEW · TECH NEWS                                     9 sources · 1h ago
 Lead headline set large across the full width,
 balanced over two lines
 · Bullet one
 · Bullet two
 · Bullet three
──────────────────────────────────────────────────────────────────────
 Headline two          │ Headline three       │ Headline four   │ Headline five
 · bullet              │ · bullet             │ · bullet        │ · bullet
 · bullet              │ · bullet             │ · bullet        │ · bullet
 · bullet              │ · bullet             │ · bullet        │ · bullet

══════════════════════════════════════════════════════════════════════
 WORLD NEWS
──────────────────────────────────────────────────────────────────────
 NEW                                                 6 sources · 3h ago
 Section lead headline across the full row
 · Bullet one · Bullet two · Bullet three  (stacked, max 66 characters wide)
──────────────────────────────────────────────────────────────────────
 Headline                          │ Headline
 · bullet                          │ · bullet
 · bullet                          │ · bullet
 · bullet                          │ · bullet
 ────────────────────────────      │ ────────────────────────────
 Headline                          │ Headline
 ...                               │ ...
```

### 7.3 Phone
- Everything becomes one column, in the same order.
- Trending: the lead first, then the supporting stories as a list with dividers.
- The section nav scrolls sideways; the active section is underlined in the accent colour.
- The masthead edition line wraps onto two lines; Settings and Dark stay in the top right corner.

### 7.4 Masthead
- **Nameplate:** "Since When", centred, `nameplate` style.
- **Edition line** under it, `meta` style, displayed in uppercase: *DAILY EDITION · FRIDAY, 4 DECEMBER 2026 · 8:00 AM IST*.
- **Sunday edition line** uses *WEEKLY EDITION · SUNDAY, 6 DECEMBER 2026 · 8:00 AM IST*.
- **Second line:** *Next edition tomorrow at 8:00 AM IST*, or *Next edition today at 8:00 AM IST* before the day's release.
- **Right side:** text buttons *Settings* and *Dark* / *Light*.
- **Past edition:** the edition line reads *PAST EDITION · …* and a link *Go to today's edition* appears.
- Rule under the masthead: 1px `--ink`.

### Weekly paper

The required layout is **Today** (the usual Trending and sections), **The week** (archived stories with timelines), and **Still forming** (up to 5 unconfirmed cards), in that order. This layout is **not built yet**. Sunday renders Trending, the five sections and Forming as on other days.

### 7.5 Section nav
- `ui` style, `--ink-2`; the current section is shown in `--ink` with a 2px accent underline.
- **Sticky:** once the masthead scrolls away, the nav sticks to the top with the `--bg` background and a 1px `--rule` line under it. No shadow.
- Clicking jumps to the section, with the target set so the sticky nav doesn't cover the title.

### 7.6 Since your last visit

**Not built yet.** The following design is required by FR-PREF-04.

- Only shown when device storage is on and there are new or updated stories since the last visit (looking back at most 7 days).
- One `meta` line: *Since your last visit: 7 new and 2 updates since Tuesday, 8:00 AM* with a *Show* text button.
- *Show* expands it into a plain list of those headlines (each with its *New* / *Update* label), linking to the stories. *Hide* collapses it.
- Thin `--rule` above and below. No box.

### 7.7 Trending
- **Lead story:** full content width with the `lead` headline style. Any bullets are in a single column at most 66 characters wide. The label row is above the headline with meta on the right.
- **Supporting stories:** one row on desktop with one column per story (up to 4), two columns on tablet with an unpaired final story spanning both, and a list on phones. Vertical rules separate adjacent columns. Use the `headline` style and show any bullets below it.
- Trending stories carry their section name in the label row (*UPDATE · TECH NEWS*) and are **not repeated** in their section.

### 7.8 Sections (World News → Industry & Policy)
- **Section title:** `section-title` style below a 1px `--ink` rule.
- **Section lead:** the top-ranked story in the section, **across the full row**, `section-lead` headline; bullets at most 66 characters wide. A full-width `--rule` divider below it.
- **The rest:** the remaining stories (up to 7) in **two newspaper columns** separated by a vertical `--rule`. They fill **in rank order, left to right then down**. An unpaired final story spans both columns with no vertical rule.
- **Empty section:** a section rule, the title and *No confirmed stories in this section this edition.* The message sits below the title on phones and beside it when space allows from tablet up. This also appears when all of a section's stories are in Trending. It applies to empty Trending too.

### 7.9 Forming
- Same structure as other sections, but quieter:
  - Title *FORMING* with the subtitle *Reported, not yet verified* (`meta`, `--muted`)
  - Rule above in `--rule` instead of `--ink`
  - Headlines in `--ink-2` instead of `--ink`
  - Each card's label row reads *FORMING* (`--muted`)
- No lead story: every Forming story uses the standard card in two columns, with an unpaired final story spanning both. When empty, Forming shows its title and subtitle in a compact row.
- Same background, fonts and spacing as every other section.

### 7.10 Footer
- 1px `--rule` above it.
- **Run numbers** (`meta`): *This edition: 2,140 items read · 312 stories found · 34 printed · 5 forming · 1 source unreachable*
- Links: *How this paper is made · Past editions · Disclaimer & Privacy*
- One line: *No accounts, ads or tracking.*
- One line: *Original reporting belongs to its publishers. Every story links to its sources.*

---

## 8. Story card

### 8.1 Anatomy

```
NEW                                             6 sources · 2h ago
Example headline
· First bullet, one short line
· Second bullet, one short line
· Third bullet, one short line
```

| Part | Style | Data (Architecture §10.2) |
|---|---|---|
| Label row, left | `label`: status, then *Figures differ* if any fact has that label; in Trending, the section name | `status`, `facts[].label`, `section` |
| Label row, right | `meta`: *N sources · relative time* | `independent_count`, `updated` |
| Headline | `headline` / `section-lead` / `lead` by position | `headline` |
| Bullets | `bullet` style, `--ink-2`, a thin en-dash or middle-dot marker in `--muted`, hanging outside the text. Omit the list when there are zero bullets. | `bullets` |

### 8.2 Behaviour
- The headline and any bullets share one link to the story page. The label row sits outside the link. The time has its own control for the exact IST date and time.
- **Hover (pointer devices only):** the headline gets a 1px underline in `--ink`. Nothing else changes: no colour shift, no movement.
- **Focus:** a 2px `--accent` outline 4px outside the card, square.
- **Read:** once opened with device storage on, the design calls for a `--muted` headline and a *READ* label. **Not built yet.**
- **Relative time:** *Just now* · *25m ago* · *3h ago* · *Yesterday, 8:00 AM* · *Tue, 8:00 AM*. Hover the timestamp or open its disclosure by tapping, long-pressing or pressing Enter or Space to see the exact IST time.

---

## 9. Story page

### 9.1 Layout
One centred reading column, 66 characters wide, on the same `--bg` as every page. Slim masthead at the top.

The layout below shows the optional sections. The live plain story may show only its headline, metadata, links and disclosure. The story page does not repeat card bullets. Numbers and fact lists render only when a brief points to those facts. The site renders a timeline for Update data, but the live build does not produce linked Updates.

```
                        Since When
──────────────────────────────────────────────
TECH NEWS · NEW
Headline set large, balanced
First seen 3 Dec, 8:00 AM · Updated 4 Dec, 8:00 AM · 6 independent sources
──────────────────────────────────────────────
WHAT IT IS
Body paragraph…

WHY IT MATTERS
Body paragraph…

KEY NUMBERS
┌ table, tabular figures ┐

CONFIRMED
· Fact …                          Reuters, The Verge
CLAIMED
· Claim … (claimed by Amazon)

SOURCES
Example outlet — Linked article title
4 Dec, 6:40 AM · Report from Example outlet

──────────────────────────────────────────────
Text taken directly from the sources.
Next in Tech News: Headline →          ← Back to the front page
```

### 9.2 Sections of the page
| Part | Style | Notes |
|---|---|---|
| Section · status | `label` | *TECH NEWS · UPDATE* |
| Headline | `story-page` | |
| Meta line | `meta` | First seen, updated, independent source count |
| Sub-heads (*What it is* …) | `section-title` | No rules under sub-heads; 48px space above each |
| Body | `body` | |
| Key numbers | `table` | See §9.3 |
| Confirmed / Claimed | `body` list; sources at the right in `meta` | Each fact carries its label word |
| Timeline | Two columns: date (`meta`, tabular figures) and event (`body`) | Updates only; newest first |
| Sources | Outlet in Since When Sans 600; linked title in Newsreader; date and reason in `meta` | Opens in a new tab |
| Disclosure | `meta`, `--muted` | *Written by AI from the sources above and checked against them.* or *Text taken directly from the sources.* |
| Navigation | `ui` | Next in section; back to the front page |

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
  *Friday, 4 December — Daily · 8:00 AM · 34 stories*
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
- Opens from the masthead **as a panel sliding in from the right on desktop and from the bottom on phones**: the only movement on the site, and instant when reduced motion is on.
- Background `--sheet`, with a 1px `--rule` on its inner edge. No shadow; the page behind is dimmed by a flat 40% `--bg` overlay.
- **Contents:**
  1. **Sections:** a checkbox per section (Trending and Forming included)
  2. **Theme:** *Device · Light · Dark* (text options; the current one in `--ink` with an accent underline)
  3. **Remember my choices on this device:** an on/off switch drawn as a square checkbox, with one line explaining what's stored
  4. *Clear my data* (text button)
  5. *Done*
- Checkboxes are square, 16px, 1px `--ink` border; checked = filled `--ink` with a `--bg` tick. The only boxed elements on the site, because a form control needs its edge.
- Closes with *Done*, Escape, or a click on the dimmed area. Focus is kept inside while it's open and returns to *Settings* afterwards.

### 10.4 Storage consent
- Shown once, **not as a banner over the content**: a single line under the masthead.
  *Remember your sections and theme on this device?  Yes · No*
- Until the reader answers, nothing is stored. *No* is remembered only for the current visit (storing a refusal would itself need storage).

---

## 11. States

| State | What the reader sees |
|---|---|
| **Loading** | The masthead and nav appear immediately (they're in the HTML); the edition fills in. No spinner and no shimmer skeleton. If loading takes more than 1 second, one `meta` line: *Loading the edition…* |
| **Delayed edition** | The previous edition remains available. The renderer can show *The weekly edition is delayed. You're reading the daily edition of 4 December.* It needs a delayed status for that edition. Automatic delayed status is **not built yet**. |
| **Past edition** | Masthead line *PAST EDITION · …* and a link to today's edition |
| **Empty section** | *No confirmed stories in this section this edition.* |
| **Story not found** (older than 7 days) | *This story is no longer in the archive. Stories are kept for 7 days.* with a link to the front page |
| **Offline** | Required offline view of the last opened edition, with a line such as *You're offline. Showing the edition from 8:00 AM.* **Not built yet.** |
| **Error** | *The edition couldn't be loaded. Try again* (*Try again* is a text button) |

All state messages are plain sentences in `meta` or `body` style. No icons, no coloured boxes.

---

## 12. Interaction and motion
- **Motion:** none, except the settings sheet sliding in (150ms, ease-out). Everything is instant under `prefers-reduced-motion`.
- **Smooth scrolling:** only for nav jumps, and off under reduced motion.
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
- The document language is `en`. Times are written out (*8:00 AM IST*), and machine-readable `<time>` elements carry ISO values.

---

## 14. Design tokens (CSS custom properties)

```css
:root {
  /* colour: light */
  --bg: #F8F5EE;  --ink: #1B1A17;  --ink-2: #47443D;  --muted: #6B665C;
  --rule: #DDD7CA;  --accent: #234B7A;  --sheet: #FCFAF6;  --selection: #E4DDCD;
  --label-confirmed: #2E6A3E;  --label-claim: #855A0C;  --label-differ: #9E3A2C;

  /* type */
  --font-serif: "Newsreader", "Newsreader fallback", Georgia, "Times New Roman", serif;
  --font-sans: "Since When Sans", "Since When Sans fallback", system-ui, -apple-system, "Segoe UI", sans-serif;

  /* space */
  --s-1: 4px; --s-2: 8px; --s-3: 12px; --s-4: 16px; --s-5: 24px;
  --s-6: 32px; --s-7: 48px; --s-8: 64px; --s-9: 96px;

  /* layout */
  --content-max: 1180px;  --measure: 66ch;  --rule-w: 1px;
}

[data-theme="dark"] {
  --bg: #151412;  --ink: #ECE7DD;  --ink-2: #BEB8AC;  --muted: #948E82;
  --rule: #2F2D28;  --accent: #93B4E0;  --sheet: #1C1B18;  --selection: #3A372F;
  --label-confirmed: #8CC79B;  --label-claim: #E0B567;  --label-differ: #E8917F;
}
```

- `border-radius` is never set anywhere; the default of 0 stays.
- `box-shadow`, `filter`, `backdrop-filter` and gradient backgrounds are never used.

---

## 15. Data → display map

| Edition / story field (`Architecture.md` §10.2) | Shown as |
|---|---|
| `kind`, `date`, `release_at` | Masthead edition line |
| `trending[0]` | Trending lead |
| `trending[1..4]` | Trending supporting row |
| `sections{name}[0]` | Section lead |
| `sections{name}[1..7]` | Two-column stories |
| `forming[]` | Forming section every day |
| `week[]` | Required for The week. **Not built yet.** |
| `status` | *New* / *Update* label |
| `facts[].label = figures_differ` (any) | *Figures differ* label on the card |
| `independent_count`, `updated` | Card meta |
| `headline`, `bullets[]` | Card headline and up to three bullets |
| `brief.what`, `brief.why` | *What it is*, *Why it matters* |
| `brief.numbers[]` | Key numbers table |
| `brief.confirmed[]`, `brief.claimed[]` | Confirmed / Claimed lists |
| `timeline[]` | Timeline (updates only) |
| `sources[]` (outlet, url, title, published_at, why) | Sources list |
| `written_by` | Disclosure line |
| `stats` | Footer run numbers |
| `status.json` delayed | Delayed-edition line |
