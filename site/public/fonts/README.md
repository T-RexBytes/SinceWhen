# Fonts

Self-hosted WOFF2 files for the reader site (Theme.md §2.1). No font CDN is ever contacted.

| File                        | Family (CSS)      | Style                                                              | Bytes       |
| --------------------------- | ----------------- | ------------------------------------------------------------------ | ----------- |
| `Newsreader-Regular.woff2`  | `Newsreader`      | 400, static, optical size fixed at 18 (body text)                  | 29,384      |
| `Newsreader-Italic.woff2`   | `Newsreader`      | 400 italic, static, optical size fixed at 18                       | 31,796      |
| `Newsreader-SemiBold.woff2` | `Newsreader`      | 600, variable optical size 20–56 (headlines)                       | 57,496      |
| `SinceWhenSans.woff2`       | `Since When Sans` | variable weight 400–600 (400, 500, 600 used), width 100, hinted    | 49,952      |
| **Total**                   |                   | Budget: all shipped font files ≤ 200,000 bytes (TRD §11.6, NFR-06) | **168,628** |

The split between fixed and variable optical sizes, and the renamed sans, are the owner's
decision (Option A, T-M3-01, December 2026). It keeps every font under the size budget.

## Credits and licences

- **Newsreader** by Production Type, © 2020 The Newsreader Project Authors
  (<https://github.com/productiontype/Newsreader>). SIL Open Font License 1.1:
  [`Newsreader-OFL.txt`](Newsreader-OFL.txt). Subset and instanced; it has no Reserved Font
  Name, so it keeps its name.
- **Since When Sans** is a **modified subset of IBM Plex Sans** by IBM Corp.
  (<https://github.com/IBM/plex>), © 2017 IBM Corp., used under the SIL Open Font License
  1.1: [`SinceWhenSans-OFL.txt`](SinceWhenSans-OFL.txt) (IBM's licence text, unchanged).
  IBM Plex Sans has the Reserved Font Name "Plex". A subset is a Modified Version
  (OFL-FAQ 2.6–2.8), so it must not use that name: the family is renamed in the font's name
  table and in CSS. IBM's copyright notice is kept in the font.

## Coverage

Basic Latin, Latin-1, Latin Extended-A and the Latin Extended-B letters in common use, plus
general punctuation (curly quotes, dashes, ellipsis, spaces), €, ₹, ℓ, №, ™, arrows, minus
and the fi/fl ligatures. All OpenType features are kept (kerning, ligatures, figure styles).

Exact Unicode ranges: `UNICODES` in `site/scripts/build-fonts.py`.

Notes:

- Newsreader has no old-style figures, so body text uses proportional lining figures
  (Theme.md §2.2).
- Newsreader has no arrows and no thin or narrow no-break spaces (U+2009, U+202F). Those
  characters fall back to the next font in the stack. Arrows appear only in `ui` text, which
  is set in Since When Sans.

## Rebuilding

The full upstream fonts are never committed. `site/scripts/build-fonts.py` downloads them
from google/fonts at a pinned commit into a folder outside the repository, checks each file
against a pinned SHA-256, then instances, subsets, renames and compresses them into this
folder. The output is byte-for-byte reproducible. fontTools and brotli are used once through
`uvx` and are not project dependencies (TRD §1). From the repository root:

```sh
uvx --with brotli==1.2.1 --from fonttools==4.69.1 \
  python -I site/scripts/build-fonts.py /path/outside/the/repo
```

It also prints the metric overrides for the fallback `@font-face` rules in
`src/styles/tokens.css` (Georgia for Newsreader, Segoe UI for Since When Sans). Update those
rules if the values change.
