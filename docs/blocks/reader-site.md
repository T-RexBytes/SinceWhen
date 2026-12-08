# Block: Reader site

| | |
|---|---|
| **Kind** | Static site (TypeScript + Vite, no framework) |
| **Implements** | FR-SITE-01 … FR-SITE-08, FR-PREF-01 … FR-PREF-05, FR-PUB-02, FR-PUB-05, FR-SEC-06, FR-CNT-08, FR-LEG-01 … FR-LEG-03, NFR-04, NFR-05, NFR-06 |
| **Refs** | PF §10 · AR §13 · TRD §11 · `Theme.md` (all) · `CONTENT.md` (all) |
| **Code** | `site/` |
| **Tasks** | T-M3-01 … T-M3-12, T-M4-04 |

## Purpose
Show the live edition exactly as `Theme.md` describes, with the text from `CONTENT.md`, fast, private and accessible, from static files.

## Structure (`site/src/`)
| Module | Job |
|---|---|
| `main.ts` | Boot: wire theme and settings, load data, start router |
| `router.ts` | Hash routes: `#/`, `#/story/<id>`, `#/editions`, `#/edition/<key>`, `#/about`, `#/legal`; unknown → `#/` |
| `data.ts` | Fetch `data/index.json`, editions, `status.json`; time gating |
| `time.ts` | Server time from the `Date` header and fixed IST formatting |
| `prefs.ts` | Consent, `localStorage` (`sw.prefs`), validation, clear |
| `render/*.ts` | One renderer per component (masthead, nav, card, section, story, editions, about, legal, settings, states) |
| `render/dom.ts` | DOM construction with `textContent`, validated fragments and HTTPS source links |
| `content.ts` | All strings from `CONTENT.md` (one place; no literals in renderers) |
| `refresh.ts` | Schedule rechecks and edition changes |
| `sw.ts` | Stub. Offline support is not built yet. |
| `styles/` | `tokens.css` (TH §14, `@font-face`), `base.css`, `layout.css`, `components.css`, `settings.css`, imported from `main.ts` |

## Rules
- **Relative URLs only** (works at `/` and `/SinceWhen/`), Vite `base: './'`.
- **CSP and security headers** follow TRD §11.7. Cloudflare Pages uses `site/public/_headers`. The built HTML carries the mirror's CSP before the external theme script and font preloads.
- **`textContent` only** for any data-derived text (lint rule bans `innerHTML`).
- **Every string** comes from `content.ts`, matching `CONTENT.md` exactly.
- **Banned styles** enforced by Stylelint (TRD §11.5); no images, no icons.
- **Fonts** are self-hosted in `site/public/fonts/` (TH §2.1). *Since When Nameplate* is a renamed UnifrakturMaguntia subset for the masthead. Libre Caslon Condensed 700 sets headlines and Newsreader sets text and metadata. The font README records sources, licences, sizes and how to rebuild.
- Semantic HTML and accessibility per TH §13.

## Data flow
1. `HEAD data/index.json` (no-store) → server time (fallback: device clock)
2. `GET data/index.json` → newest edition with `release_at ≤ now`
3. `GET data/editions/<key>.json`; `GET data/status.json`
4. Render route; if a later `release_at` exists in the index, schedule a refresh for release, with at most an hour between checks

The footer of the live edition shows the next active release from `config/schedule.yaml`, including Sunday's weekly paper. Refreshes of the same edition update the next release in place and preserve focus. A failed load keeps the previous view and retries. Without a future entry, a successful load sets no release timer. Front-page section fragments such as `#tech` scroll below the sticky nav, including when the front page is mounted from another route.

The loading line appears after one second. A missing or unreadable index, or an index with no released edition, shows the edition error and retry action. About and Legal are readable without edition data, and About adds the latest run numbers when available. The archive lists released entries within the configured retention window and loads the selected edition when opened.

## Preferences (TRD §11.4)
- Nothing is stored until the reader chooses **Yes** or turns on **Remember my choices on this device** in Settings (CONTENT §2).
- `sw.prefs = {v:1, hidden, theme}`. The same-origin `public/theme.js` head script applies a valid saved theme before paint. Unknown section IDs are ignored. Invalid or unreadable records fall back to defaults.
- The Settings dialog uses browser focus restoration. If its opener was replaced while the dialog was open and focus remains in the closing dialog or falls back to the document, the close handler focuses the current Settings button or the news area.
- Read marking and "Since your last visit" are not built yet (T-M4-04).

## Pages and components
Follow TH §7 (front page), §8 (card), §9 (story page), §10 (other pages), §11 (states) exactly. Sunday uses the normal front page. The week view is not built yet. The Legal page (`#/legal`) holds CONTENT §6 (Disclaimer, Privacy Policy, AI policy) and is linked from the footer.

The front page assigns each story to one placement. In brief takes up to seven stories without text. Empty sections are omitted unless the edition names them in `sections_unreachable`. Section links point to populated sections. A Top stories lead with at least three distinct outlets can link to up to four other outlets in a two-column panel above phone widths. These links sit outside the headline link.

Story routes read from the edition already loaded. Bullets and distinct brief sentences appear as paragraphs before facts, any Update timeline and the full reports. A fixed line explains when a summary is unavailable. Each story carries its writing disclosure. Source titles remain plain text when the URL cannot be used as an HTTPS link. Copy link announces the result, including when clipboard access is unavailable.

## Tests
- Vitest covers time gating, IST formatting, consent and saved settings, layout structure and routing.
- Playwright at 375, 768 and 1280 px in both themes covers the lead and In brief, rank and column layout, outlet counts, story text and fallback, navigation, empty sections, the phone first screen, 200% text and Copy link.
- Playwright runs axe on fixture pages. The full performance gates are not built yet (TRD §11.6).
- Sub-path test: built site served under `/SinceWhen/` works
- Network check: only same-origin requests

### Existing test expectations updated for the newspaper layout

| Test file and case | Previous expectation | Newspaper expectation |
|---|---|---|
| `render.test.ts`, story header and reading order | Uppercase section, separately titled brief blocks and Sources | Section name, inline paragraphs and Read the full reports |
| `render.test.ts`, source citations | Every reason was displayed | Specific reasons stay visible and generic attribution is omitted. Unsafe URLs remain plain text. |
| `render.test.ts`, disclosure and navigation | Next before Back | Back before Next, with the same destinations and disclosure |
| `render.test.ts`, story without a brief | Only timeline and source headings | Bullets become prose and available facts retain their sections |
| `render.test.ts`, brief without a why | What it is heading and no Why it matters heading | Brief text supplies the opening paragraph |
| `render.test.ts`, empty facts, independently omitted facts and missing source references | Brief headings and Sources title | Paragraphs and Read the full reports. Empty fact and source groups are still omitted. |
| `render.test.ts`, archive rows | Long day label and clock time | Fixed IST timestamp, with retention, order, kind and destinations checked |
| `render.test.ts`, documented empty text | Passed the clock to the section renderer | Current call signature and the same FR-SEC-06 wording |
| `render.test.ts`, index load and retry | Section links during loading | Settings during loading. The retry and recovery sequence is still checked. |
| `render.test.ts`, masthead and next release | Edition, controls and next release in the masthead | Long date and kind, separate nav controls, and a fixed next-release timestamp in the footer |
| `render.test.ts`, nav links and scroll state | All section links, including empty sections | Populated links and the section passing the sticky menu |
| `render.test.ts`, cards with zero to three bullets | Optional list with separate bullet items | Separate paragraphs with identical supplied text and the same story destination |
| `render.test.ts`, card link and metadata | Headline plus bullets in link, source count and expandable relative time | Headline link, separate text, outlet names and visible fixed time |
| `render.test.ts`, status and dates | New label, source plurals and relative days | One named outlet, no New label and fixed IST dates |
| `render.test.ts`, empty and hidden sections | Empty rows and links, except hidden sections | Ordinary empty rows and links omitted, FR-SEC-06 notice retained, hidden placements omitted |
| `render.test.ts`, ranked leads and supporting cards | Trending and Forming names and a full-row section lead | Top stories, compact Still forming and the section grid, with rank and duplicate checks retained |
| `render.test.ts`, empty edition groups | Empty Trending and Forming placeholders | Empty groups omitted. The nonempty section and unreachable notice still render. |
| `render.test.ts`, settings controls | Consent rendered independently of the dialog | Yes and No live in the dialog. Checkbox, theme, clear and consent actions remain checked. |
| `prefs.test.ts`, malformed preferences | An unknown ID invalidated the record | Unknown IDs are filtered and the saved theme survives. Other malformed records still fall back. |
| `layout.spec.ts`, compact sections and complete rows | Empty rows, empty World link and full-width lead | Compact unreachable notice, Tech jump, wider lead beside the next story and remaining support below. Rank, full rows and reflow remain checked. |
| `pages.spec.ts`, page and state matrix | Loading nav, accessible link name with bullets, long archive times and uppercase past label | Loading controls, headline-only link name, separate paragraphs, fixed archive times and title case. Error, attribution and routing checks remain. |
| `settings.spec.ts`, focus, consent and first paint | Trending name, consent on front page and saved theme with current IDs | Top stories name, consent in Settings and saved theme with a retired ID. Clearing and focus checks remain. |
| `subpath.spec.ts`, hourly refresh | Next release in the banner | Fixed next release in the footer, with focused link identity still checked |
| `subpath.spec.ts`, touch and keyboard time | Exact time opened with a pointer or key | Exact time always visible, with touch, machine-readable time and keyboard navigation checked |
| `subpath.spec.ts`, front-page layout | Lead directly below the section and Forming outside the lead path | Lead in the row, section lead in its grid and one Still forming entry, with column counts and sticky jumps retained |

### Round 2 updates to existing tests

| Test file and case | Round 1 expectation | Round 2 expectation |
|---|---|---|
| `render.test.ts`, edition, next release and archive | Date first, followed by edition kind and a separate motto | Motto, same long date and kind, and Free in the edition line. Release datetime and archive checks still apply. |
| `render.test.ts`, headline link and metadata | One anchor in the whole card and bare outlet names | One anchor in the headline and “From” before the outlet credit. Timestamp, labels and literal text still apply. |
| `render.test.ts`, single outlet and IST days | Single bare outlet name | “From” and the same single outlet name and times. |
| `newspaper.spec.ts`, unique placement, story pages, weekly and enlarged text | Bare outlet credit and every card anchor treated as a story destination | “From” outlet credit and only headline anchors treated as story destinations. The uniqueness, story-page, click and keyboard checks remain. |
| `layout.spec.ts`, compact sections and complete rows | 48px phone and 64px larger section gaps | 32px section gaps. Rank, complete rows, notices and reflow remain checked. |
| `pages.spec.ts`, pages and states | The Top section has a single link with the headline as its accessible name | The lead's headline link has the same accessible name, alongside the independent report links. |
| `theme.spec.ts`, device and saved theme colours | Light #F8F5EE / #1B1A17, dark #151412 / #ECE7DD | Light #F6F1E4 / #1B1916, dark #191613 / #EDE4D3. Device and saved-choice precedence still apply. |
| `theme.spec.ts`, font origin | Newsreader 400, italic and 600, Since When Sans 400–600 | Newsreader regular and italic, nameplate 400, Caslon 700 in Latin and Latin Extended. Same-origin checks still apply. |
| `settings.spec.ts`, saved theme before paint | Dark #151412 | Dark #191613. The saved choice still wins before paint. |
| `subpath.spec.ts`, mirror CSP and story geometry | Newsreader and Since When Sans loaded. Story headline 29/40px | Newsreader, nameplate and Caslon loaded. Story headline 36/52px. CSP, subpath and geometry checks still apply. |
| `styles/fonts.test.ts`, font files, licences, RFN, face axes, faces and fallbacks | Four files, Plex OFL renaming, two variable faces and two metric fallbacks | Five files, UnifrakturMaguntia OFL renaming, static faces, split Caslon ranges and four metric fallback faces. The same file, budget and loading rules still apply. |
| `styles/tokens.test.ts`, documented token count | 25 tokens | 27 with headline and nameplate stacks. Parity checks remain for both dark blocks and light. |

## Done when
Tests pass and the built paper matches `Theme.md` in both themes.

## Don't
- Add a framework, router library, analytics, remote fonts or any third-party request
- Use cookies
- Hard-code strings outside `content.ts`
