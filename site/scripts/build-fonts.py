"""Build the self-hosted WOFF2 fonts in site/public/fonts/ (Theme.md §2.1, T-M3-01).

This is a one-off maintenance tool, not part of the build. fontTools and brotli are run
through `uvx` and are NOT project dependencies (TRD §1). Run from the repository root:

    uvx --with brotli==1.2.1 --from fonttools==4.69.1 \
        python -I site/scripts/build-fonts.py <work-dir>

<work-dir> must be OUTSIDE the repository. The full upstream fonts are downloaded there
(pinned to one google/fonts commit and checked by SHA-256) and are never committed.

Output (owner decision, Option A, December 2026):
  Newsreader-Regular.woff2   Newsreader 400, static, optical size fixed at 18 (body text)
  Newsreader-Italic.woff2    Newsreader 400 italic, static, optical size fixed at 18
  Newsreader-SemiBold.woff2  Newsreader 600, variable optical size 20-56 (headlines)
  SinceWhenSans.woff2        IBM Plex Sans, variable weight 400-600, width 100, RENAMED
                             "Since When Sans": IBM Plex Sans has the Reserved Font Name
                             "Plex", and a subset is a Modified Version (OFL-FAQ 2.6-2.8)

It also prints the metric overrides for the fallback @font-face rules in tokens.css,
measured against Georgia and Segoe UI if their files are found (Windows paths by default;
override with the SW_GEORGIA and SW_SEGOE_UI environment variables).
"""

from __future__ import annotations

import hashlib
import io
import os
import sys
import urllib.request
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont
from fontTools.varLib import instancer

GOOGLE_FONTS_COMMIT = "ea38d571f5afd617cab890d5e86377c75ced3e99"
RAW = f"https://raw.githubusercontent.com/google/fonts/{GOOGLE_FONTS_COMMIT}/ofl"

SOURCES = {
    "newsreader-roman.ttf": (
        f"{RAW}/newsreader/Newsreader%5Bopsz%2Cwght%5D.ttf",
        "8a08d13f8a6c0d51be379a60af84f945f65369a67e509ee3c3bdcc421254d7c1",
    ),
    "newsreader-italic.ttf": (
        f"{RAW}/newsreader/Newsreader-Italic%5Bopsz%2Cwght%5D.ttf",
        "796668611f80b64d5adf182fde3b6f29ed83b4e7cbec7b96937e84ac01364792",
    ),
    "plex-sans.ttf": (
        f"{RAW}/ibmplexsans/IBMPlexSans%5Bwdth%2Cwght%5D.ttf",
        "3b031aa4216174205bd8471f88a49b91f093169e9e87bd5262242bc5967fe2e3",
    ),
    "Newsreader-OFL.txt": (
        f"{RAW}/newsreader/OFL.txt",
        "fdfad38143ec470553cae82a1e45320bdd1b9ec70415d37bd0171051d8a4ded8",
    ),
    "SinceWhenSans-OFL.txt": (
        f"{RAW}/ibmplexsans/OFL.txt",
        "7e6b2818edbd8f6a01ae80641cc8f16a51080d08fb4e532be3a0b6f74adb07da",
    ),
}

# Latin, Latin-1, Latin Extended-A, the Latin Extended-B letters in common use, spacing
# and combining accents, general punctuation, € ₹ ℓ № ™, arrows, minus, division slash,
# the fi/fl ligatures, BOM and the replacement character (Theme.md §2.1).
UNICODES = (
    "U+0000-00FF,U+0100-017F,U+0192,U+0218-021B,U+0237,U+0259,U+02BB-02BC,U+02C6-02DD,"
    "U+0300-0308,U+0326-0328,U+2000-206F,U+20AC,U+20B9,U+2113,U+2116,U+2122,U+2190-2193,"
    "U+2212,U+2215,U+FB01-FB02,U+FEFF,U+FFFD"
)

# Name IDs kept: copyright, family, subfamily, unique ID, full name, version, PostScript
# name, licence description and licence URL. IDs used by fvar/STAT are kept by fontTools.
NAME_IDS = [0, 1, 2, 3, 4, 5, 6, 13, 14]

# Text used to compare average glyph widths for the metric-matched fallbacks.
SAMPLE = (
    "The quick brown fox jumps over the lazy dog. Since When prints only stories that "
    "independent sources confirm, at 8:00 AM and 7:00 PM IST, every day of the year."
)


def fetch(work: Path) -> None:
    for name, (url, sha256) in SOURCES.items():
        path = work / name
        if not path.exists():
            print(f"download {url}")
            with urllib.request.urlopen(url, timeout=60) as response:
                path.write_bytes(response.read())
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != sha256:
            sys.exit(f"{name}: SHA-256 {digest} does not match the pinned {sha256}")


def subset_to_woff2(font: TTFont, out: Path, *, rename_family: bool = False) -> None:
    # Round-trip the instanced font through bytes first: subsetting a freshly instanced,
    # lazily loaded font in memory fails on gvar. Timestamps are kept from upstream so that
    # the output is byte-for-byte reproducible.
    font.recalcTimestamp = False
    buffer = io.BytesIO()
    font.save(buffer)
    buffer.seek(0)
    font = TTFont(buffer, recalcTimestamp=False)
    options = subset.Options()
    options.layout_features = ["*"]  # kerning, ligatures, figures: Theme.md §2.2
    options.name_IDs = NAME_IDS
    options.flavor = "woff2"
    subsetter = subset.Subsetter(options)
    subsetter.populate(unicodes=subset.parse_unicodes(UNICODES))
    subsetter.subset(font)
    if rename_family:
        rename(font)  # after subsetting, which drops the unkept name IDs
    font.flavor = "woff2"
    font.save(out)
    print(f"{out.name}: {out.stat().st_size} bytes")


def rename(font: TTFont) -> None:
    """Replace the IBM Plex Sans family names with "Since When Sans" (OFL RFN "Plex")."""
    for record in font["name"].names:
        if record.nameID == 0:
            continue  # copyright notice: must be kept as is (OFL condition 2)
        text = record.toUnicode()
        text = text.replace("IBM Plex Sans", "Since When Sans")
        text = text.replace("IBMPlexSans", "SinceWhenSans")
        record.string = text
    for record in font["name"].names:
        if record.nameID != 0 and "plex" in record.toUnicode().lower():
            sys.exit(f"name ID {record.nameID} still names Plex: {record.toUnicode()!r}")


def build(work: Path, out_dir: Path) -> None:
    roman = work / "newsreader-roman.ttf"
    italic = work / "newsreader-italic.ttf"
    plex = work / "plex-sans.ttf"

    regular = instancer.instantiateVariableFont(TTFont(roman), {"wght": 400, "opsz": 18})
    subset_to_woff2(regular, out_dir / "Newsreader-Regular.woff2")

    italic_400 = instancer.instantiateVariableFont(TTFont(italic), {"wght": 400, "opsz": 18})
    subset_to_woff2(italic_400, out_dir / "Newsreader-Italic.woff2")

    semibold = instancer.instantiateVariableFont(
        TTFont(roman), {"wght": 600, "opsz": instancer.AxisTriple(20, 20, 56)}
    )
    subset_to_woff2(semibold, out_dir / "Newsreader-SemiBold.woff2")

    sans = instancer.instantiateVariableFont(
        TTFont(plex), {"wdth": 100, "wght": instancer.AxisTriple(400, 400, 600)}
    )
    subset_to_woff2(sans, out_dir / "SinceWhenSans.woff2", rename_family=True)

    for licence in ("Newsreader-OFL.txt", "SinceWhenSans-OFL.txt"):
        (out_dir / licence).write_bytes((work / licence).read_bytes())

    total = sum(p.stat().st_size for p in out_dir.glob("*.woff2"))
    print(f"total: {total} bytes (budget 200000, TRD §11.6)")


def average_width(font: TTFont) -> float:
    cmap = font.getBestCmap()
    hmtx = font["hmtx"]
    upem = font["head"].unitsPerEm
    widths = [hmtx[cmap[ord(ch)]][0] for ch in SAMPLE]
    return sum(widths) / len(widths) / upem


def fallback_overrides(web: Path, local: Path, family: str, local_name: str) -> None:
    if not local.exists():
        print(f"/* {local} not found: skipped {family} */")
        return
    web_font = TTFont(web)
    size_adjust = average_width(web_font) / average_width(TTFont(local))
    upem = web_font["head"].unitsPerEm
    hhea = web_font["hhea"]

    def pct(value: int) -> str:
        return f"{abs(value) / upem / size_adjust * 100:.2f}%"

    print(
        f'@font-face {{ font-family: "{family}"; src: local("{local_name}"); '
        f"size-adjust: {size_adjust * 100:.2f}%; ascent-override: {pct(hhea.ascent)}; "
        f"descent-override: {pct(hhea.descent)}; line-gap-override: {pct(hhea.lineGap)}; }}"
    )


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    work = Path(sys.argv[1]).resolve()
    repo = Path(__file__).resolve().parents[2]
    if work.is_relative_to(repo):
        sys.exit("The work directory must be outside the repository.")
    work.mkdir(parents=True, exist_ok=True)
    out_dir = repo / "site" / "public" / "fonts"
    out_dir.mkdir(parents=True, exist_ok=True)

    fetch(work)
    build(work, out_dir)

    windows_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    georgia = Path(os.environ.get("SW_GEORGIA", windows_fonts / "georgia.ttf"))
    segoe = Path(os.environ.get("SW_SEGOE_UI", windows_fonts / "segoeui.ttf"))
    fallback_overrides(out_dir / "Newsreader-Regular.woff2", georgia, "Newsreader fallback", "Georgia")
    fallback_overrides(out_dir / "SinceWhenSans.woff2", segoe, "Since When Sans fallback", "Segoe UI")


if __name__ == "__main__":
    main()
