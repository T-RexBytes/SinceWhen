# Fonts

Self-hosted WOFF2 files for the reader site (Theme.md §2.1).

| File                                       | Family (CSS)           | Style                                      |      Bytes |
| ------------------------------------------ | ---------------------- | ------------------------------------------ | ---------: |
| `SinceWhenNameplate.woff2`                 | Since When Nameplate   | 400, masthead glyphs only                  |      2,592 |
| `LibreCaslonCondensed-Bold.woff2`          | Libre Caslon Condensed | 700, Latin                                 |     21,756 |
| `LibreCaslonCondensed-Bold-LatinExt.woff2` | Libre Caslon Condensed | 700, Latin Extended                        |     12,056 |
| `Newsreader-Regular.woff2`                 | Newsreader             | 400, optical size fixed at 18              |     29,384 |
| `Newsreader-Italic.woff2`                  | Newsreader             | 400 italic, optical size fixed at 18       |     31,796 |
| **Total**                                  |                        | Budget ≤ 200,000 bytes (TRD §11.6, NFR-06) | **97,584** |

The nameplate, headline Latin and regular body are preloaded (53,732 bytes).
With Newsreader Italic, the December 8 paper loads 85,528 font bytes on a cold
visit. The previous paper loaded 168,628 font bytes with 136,832 preloaded.

## Credits and licences

- **Since When Nameplate** is a title-only subset of UnifrakturMaguntia by
  j. “mach” wust and Peter Wiegel. The family and PostScript names are changed
  because UnifrakturMaguntia is a Reserved Font Name. The original copyright
  and SIL Open Font License 1.1 ship in
  [UnifrakturMaguntia-OFL.txt](UnifrakturMaguntia-OFL.txt).
- **Libre Caslon Condensed** by the Libre Caslon Condensed Project Authors
  ships as the supplied Fontsource 700 Latin and Latin Extended cuts.
  [LibreCaslonCondensed-OFL.txt](LibreCaslonCondensed-OFL.txt).
- **Newsreader** by Production Type and the Newsreader Project Authors uses
  instanced, subsetted files with no reserved family name.
  [Newsreader-OFL.txt](Newsreader-OFL.txt).

## Coverage and rebuilding

The nameplate includes the characters in “Since When”. The Libre Caslon
Condensed cuts use the supplied Unicode ranges in `src/styles/tokens.css`.
Latin covers characters such as é and common punctuation. Latin Extended
covers additional letters, including ż and İ, and loads when needed.
Newsreader covers Latin, Latin Extended and the common symbols in
`UNICODES` in `site/scripts/build-fonts.py`.

The original nameplate input is the Fontsource file
`unifrakturmaguntia-latin-400-normal.woff2`. Place it in an external working
directory for the one-off build helper. The helper also verifies the pinned
Newsreader inputs, fetching missing files when needed. It uses fontTools and
brotli as maintenance tools outside the site's build.

```sh
uvx --with brotli==1.2.1 --from fonttools==4.69.1 \
  python -I site/scripts/build-fonts.py /path/outside/the/repo
```

The helper prints fallback metrics for the regular and italic body, nameplate
and headline faces.
