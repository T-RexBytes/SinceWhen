// Self-hosted fonts (Theme.md §2.1, T-M3-01): the size budget (TRD §11.6, NFR-06), the
// @font-face rules, the licences and the OFL renaming of the nameplate subset.
// Reads the files from disk; no network.
import { readdirSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { readWoff2 } from "./woff2";

const FONTS = new URL("../../public/fonts/", import.meta.url);
const TOKENS = new URL("../../src/styles/tokens.css", import.meta.url);

/** Total of all shipped font files (owner decision: a total, not per page). */
const BUDGET_BYTES = 200_000;

const woff2Files = readdirSync(FONTS).filter((f) => f.endsWith(".woff2"));
const read = (file: string): Uint8Array => readFileSync(new URL(file, FONTS));
const tokensCss = readFileSync(TOKENS, "utf8");

interface FontFace {
  family: string;
  style: string | undefined;
  weight: string | undefined;
  display: string | undefined;
  range: string | undefined;
  urls: string[];
}

const fontFaces: FontFace[] = [...tokensCss.matchAll(/@font-face\s*\{([^}]*)\}/g)].map((m) => {
  const body = m[1] ?? "";
  const prop = (name: string): string | undefined =>
    new RegExp(`(?:^|;|\\s)${name}\\s*:\\s*([^;]+);`).exec(body)?.[1]?.trim();
  return {
    family: (prop("font-family") ?? "").replace(/"/g, ""),
    style: prop("font-style"),
    weight: prop("font-weight"),
    display: prop("font-display"),
    range: prop("unicode-range"),
    urls: [...body.matchAll(/url\("([^"]+)"\)/g)].map((u) => u[1] ?? ""),
  };
});
const webFaces = fontFaces.filter((f) => f.urls.length > 0);

describe("font files", () => {
  it("ships exactly the five WOFF2 files Theme.md §2.1 needs", () => {
    expect(woff2Files.sort()).toEqual([
      "LibreCaslonCondensed-Bold-LatinExt.woff2",
      "LibreCaslonCondensed-Bold.woff2",
      "Newsreader-Italic.woff2",
      "Newsreader-Regular.woff2",
      "SinceWhenNameplate.woff2",
    ]);
  });

  it(`stays within the ${String(BUDGET_BYTES)}-byte budget in total (TRD §11.6)`, () => {
    const total = woff2Files.reduce((sum, file) => sum + read(file).byteLength, 0);
    expect(total).toBeLessThanOrEqual(BUDGET_BYTES);
  });

  it("are real WOFF2 files", () => {
    for (const file of woff2Files) {
      expect(new TextDecoder().decode(read(file).subarray(0, 4)), file).toBe("wOF2");
    }
  });

  it("ship with their SIL Open Font License texts", () => {
    for (const licence of [
      "Newsreader-OFL.txt",
      "LibreCaslonCondensed-OFL.txt",
      "UnifrakturMaguntia-OFL.txt",
    ]) {
      expect(readFileSync(new URL(licence, FONTS), "utf8")).toContain(
        "SIL OPEN FONT LICENSE Version 1.1",
      );
    }
    expect(readFileSync(new URL("UnifrakturMaguntia-OFL.txt", FONTS), "utf8")).toContain(
      "Reserved Font Name UnifrakturMaguntia",
    );
  });
});

describe("Since When Nameplate (renamed UnifrakturMaguntia subset)", () => {
  const font = readWoff2(read("SinceWhenNameplate.woff2"));

  it("is renamed in every name record except the copyright notice", () => {
    expect(font.names.get(1)).toBe("Since When Nameplate");
    expect(font.names.get(6)).toBe("SinceWhenNameplate");
    for (const [id, text] of font.names) {
      if (id !== 0) expect(text, `name ID ${String(id)}`).not.toMatch(/unifrakturmaguntia/i);
    }
    expect(font.names.get(0)).toContain("Peter Wiegel");
  });

  it("uses a single static face for the nameplate", () => {
    expect(font.axes).toEqual([]);
  });
});

describe("Newsreader", () => {
  it("is static at 400 and 400 italic (optical size fixed at 18)", () => {
    expect(readWoff2(read("Newsreader-Regular.woff2")).axes).toEqual([]);
    expect(readWoff2(read("Newsreader-Italic.woff2")).axes).toEqual([]);
  });
});

describe("Libre Caslon Condensed", () => {
  it("ships static bold headline cuts for Latin and Latin Extended", () => {
    for (const file of [
      "LibreCaslonCondensed-Bold.woff2",
      "LibreCaslonCondensed-Bold-LatinExt.woff2",
    ]) {
      const font = readWoff2(read(file));
      expect(font.axes).toEqual([]);
      expect(font.names.get(6)).toMatch(/^LibreCaslonCondensed-Bold/);
    }
    const cuts = webFaces.filter(({ family }) => family === "Libre Caslon Condensed");
    expect(cuts.map(({ range }) => range)).toEqual([
      expect.stringMatching(/U\+0100-02BA/i),
      expect.stringMatching(/U\+0000-00FF/i),
    ]);
  });
});

describe("@font-face rules in tokens.css", () => {
  it("declare each font file once, by a relative URL to public/fonts/", () => {
    const urls = webFaces.flatMap((f) => f.urls);
    expect(urls.sort()).toEqual(woff2Files.map((f) => `/fonts/${f}`).sort());
  });

  it("match Theme.md §2.1 families, styles and weights", () => {
    const faces = webFaces.map((f) => `${f.family} ${f.style ?? ""} ${f.weight ?? ""}`);
    expect(faces).toEqual([
      "Newsreader normal 400",
      "Newsreader italic 400",
      "Since When Nameplate normal 400",
      "Libre Caslon Condensed normal 700",
      "Libre Caslon Condensed normal 700",
    ]);
  });

  it("use font-display: swap", () => {
    for (const face of webFaces) expect(face.display, face.family).toBe("swap");
  });

  it("never use the reserved name UnifrakturMaguntia as a family name", () => {
    for (const face of fontFaces) expect(face.family).not.toMatch(/unifrakturmaguntia/i);
    expect(tokensCss).not.toMatch(/font-family:[^;]*unifrakturmaguntia/i);
    expect(tokensCss).not.toMatch(/--font-[a-z]+:[^;]*unifrakturmaguntia/i);
  });

  it("have metric-matched local fallbacks (Theme.md §2.1)", () => {
    const fallbacks = fontFaces.filter((f) => f.urls.length === 0).map((f) => f.family);
    expect(fallbacks).toEqual([
      "Newsreader fallback",
      "Newsreader fallback",
      "Since When Nameplate fallback",
      "Libre Caslon Condensed fallback",
    ]);
  });
});

describe("first-load fonts", () => {
  it("preloads only the nameplate, Latin headline and regular body within the Round 1 budget", () => {
    const html = readFileSync(new URL("../../index.html", import.meta.url), "utf8");
    const preloads = [...html.matchAll(/rel="preload"\s+href="\.\/fonts\/([^"]+)"/g)].map(
      (match) => match[1],
    );
    expect(preloads).toEqual([
      "Newsreader-Regular.woff2",
      "SinceWhenNameplate.woff2",
      "LibreCaslonCondensed-Bold.woff2",
    ]);
    const bytes = (files: string[]): number =>
      files.reduce((total, file) => total + read(file).byteLength, 0);
    expect(bytes(preloads.filter((file) => file !== undefined))).toBeLessThanOrEqual(136_832 * 1.2);
    expect(bytes(woff2Files)).toBeLessThanOrEqual(168_628 * 1.2);
  });
});
