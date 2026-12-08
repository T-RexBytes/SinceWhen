# Block: Reader site

| | |
|---|---|
| **Kind** | Static site (TypeScript + Vite, no framework) |
| **Implements** | FR-SITE-01 … FR-SITE-08, FR-PREF-01 … FR-PREF-05, FR-PUB-02, FR-PUB-05, FR-CNT-08, FR-LEG-01 … FR-LEG-03, NFR-04, NFR-05, NFR-06 |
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
| `time.ts` | Server time from the `Date` header; IST formatting; relative times |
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
- **Fonts** are self-hosted in `site/public/fonts/` (TH §2.1): Newsreader and *Since When Sans*, our renamed subset of IBM Plex Sans (OFL Reserved Font Name). Rebuilt only with `site/scripts/build-fonts.py`; credits and licences in `site/public/fonts/README.md`.
- Semantic HTML and accessibility per TH §13.

## Data flow
1. `HEAD data/index.json` (no-store) → server time (fallback: device clock)
2. `GET data/index.json` → newest edition with `release_at ≤ now`
3. `GET data/editions/<key>.json`; `GET data/status.json`
4. Render route; if a later `release_at` exists in the index, schedule a refresh for release, with at most an hour between checks

The masthead shows the next active daily release from `config/schedule.yaml`, including Sunday's weekly paper, as today or tomorrow in IST. Refreshes of the same edition update times in place and preserve focus. A failed load keeps the previous view and retries. Without a future entry, a successful load sets no release timer. Front-page section fragments such as `#tech` scroll below the sticky nav, including when the front page is mounted from another route.

The loading line appears after one second. A missing or unreadable index, or an index with no released edition, shows the edition error and retry action. About and Legal are readable without edition data, and About adds the latest run numbers when available. The archive lists released entries within the configured retention window and loads the selected edition when opened.

## Preferences (TRD §11.4)
- Nothing stored until **Yes** on the consent line or **Remember my choices on this device** is turned on in Settings (CONTENT §2).
- `sw.prefs = {v:1, hidden, theme}`. The same-origin `public/theme.js` head script applies a valid saved theme before paint. Invalid or unreadable storage falls back to defaults.
- Read marking and "Since your last visit" are not built yet (T-M4-04).

## Pages and components
Follow TH §7 (front page), §8 (card), §9 (story page), §10 (other pages), §11 (states) exactly. Sunday uses the normal front page. The week view is not built yet. The Legal page (`#/legal`) holds CONTENT §6 (Disclaimer, Privacy Policy, AI policy) and is linked from the footer.

Story routes read from the edition already loaded. The story page shows the brief, timeline for an Update and source cards. Front-page bullets are not rendered on the story page. Source titles remain plain text when the URL cannot be used as an HTTPS link. Copy link announces the result, including when clipboard access is unavailable.

## Tests
- Vitest: time gating, relative times, prefs (consent, validation, clear), settings, layout structure, router
- Playwright at 375 / 768 / 1280 px, light and dark: every page and state; section layout (full-row lead, two columns, rank order L→R); Trending (lead + 4); Forming quieter styles; hidden sections removed from page and nav; Copy link
- Playwright runs axe on fixture pages. The full performance gates are not built yet (TRD §11.6).
- Sub-path test: built site served under `/SinceWhen/` works
- Network check: only same-origin requests

## Done when
All tests pass and the owner approves the look against `Theme.md` in both themes.

## Don't
- Add a framework, router library, analytics, remote fonts or any third-party request
- Use cookies
- Hard-code strings outside `content.ts`
