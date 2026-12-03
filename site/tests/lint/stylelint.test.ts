// Proves the banned-style rules (TRD §11.5, FR-SITE-07, Theme.md §1.2) fail on each banned item
// and leave allowed CSS alone. Runs the real stylelint.config.js through the Stylelint Node API.
import stylelint from "stylelint";
import { describe, expect, it } from "vitest";

const STYLES = "src/styles/components.css";
const TOKENS = "src/styles/tokens.css";

interface Hit {
  rule: string;
  text: string;
}

async function lintCss(code: string, codeFilename = STYLES): Promise<Hit[]> {
  const { results } = await stylelint.lint({
    code,
    codeFilename,
    configFile: "stylelint.config.js",
  });
  const [result] = results;
  if (result === undefined) throw new Error("Stylelint returned no result");
  expect(result.invalidOptionWarnings).toEqual([]);
  return result.warnings.map((w) => ({ rule: w.rule, text: w.text }));
}

async function expectRule(code: string, rule: string, codeFilename = STYLES): Promise<void> {
  const hits = await lintCss(code, codeFilename);
  const hit = hits.find((h) => h.rule === rule);
  expect(hit, `expected ${rule} in ${JSON.stringify(hits)}`).toBeDefined();
  expect(hit?.text).toContain("TRD §11.5");
}

describe("rounded corners", () => {
  it.each([
    "border-radius: 4px",
    "border-radius: 50%",
    "border-top-left-radius: 2px",
    "border-end-start-radius: 1px",
  ])("bans %s", async (decl) => {
    await expectRule(`a { ${decl}; }`, "declaration-property-value-allowed-list");
  });
});

describe("shadows and filters", () => {
  it.each([
    "box-shadow: 0 1px 2px var(--ink)",
    "text-shadow: 0 0 1px var(--ink)",
    "filter: blur(2px)",
    "backdrop-filter: blur(4px)",
    "-webkit-backdrop-filter: blur(4px)",
    "box-shadow: none",
  ])("bans %s", async (decl) => {
    await expectRule(`a { ${decl}; }`, "property-disallowed-list");
  });
});

describe("gradients", () => {
  it.each([
    "background: linear-gradient(var(--a), var(--b))",
    "background-image: radial-gradient(var(--a), var(--b))",
    "background: repeating-conic-gradient(var(--a), var(--b))",
    "background: -webkit-linear-gradient(top, var(--a), var(--b))",
    "--wash: linear-gradient(var(--a), var(--b))",
  ])("bans %s", async (decl) => {
    await expectRule(`a { ${decl}; }`, "function-disallowed-list");
  });

  it("bans gradients even in tokens.css", async () => {
    await expectRule(
      ":root { --wash: linear-gradient(#fff, #000); }",
      "function-disallowed-list",
      TOKENS,
    );
  });
});

describe("remote CSS and URLs", () => {
  it("bans @import of a remote stylesheet", async () => {
    await expectRule('@import url("https://fonts.example.com/css");', "at-rule-disallowed-list");
  });

  it("bans @import in string form", async () => {
    await expectRule('@import "https://fonts.example.com/css";', "at-rule-disallowed-list");
  });

  it("bans remote fonts", async () => {
    await expectRule(
      '@font-face { font-family: X; src: url("https://cdn.example.com/x.woff2"); }',
      "function-url-scheme-allowed-list",
    );
  });

  it("bans data: URLs", async () => {
    await expectRule(
      '@font-face { font-family: X; src: url("data:font/woff2;base64,AAAA"); }',
      "function-url-scheme-allowed-list",
    );
  });

  it("bans protocol-relative URLs", async () => {
    await expectRule(
      '@font-face { font-family: X; src: url("//cdn.example.com/x.woff2"); }',
      "function-url-no-scheme-relative",
    );
  });
});

describe("colours outside tokens.css", () => {
  it("bans hex colours", async () => {
    await expectRule("a { color: #fff; }", "color-no-hex");
  });

  it("bans named colours", async () => {
    await expectRule("a { color: red; }", "color-named");
  });

  it.each([
    "rgb(0 0 0)",
    "rgba(0, 0, 0, 0.5)",
    "hsl(0 0% 0%)",
    "hsla(0, 0%, 0%, 0.5)",
    "hwb(0 0% 0%)",
    "lab(50% 0 0)",
    "lch(50% 0 0)",
    "oklab(0.5 0 0)",
    "oklch(0.5 0 0)",
    "color(srgb 0 0 0)",
    "color-mix(in srgb, var(--a), var(--b))",
  ])("bans %s", async (value) => {
    await expectRule(`a { color: ${value}; }`, "function-disallowed-list");
  });
});

describe("images in CSS", () => {
  it.each([
    'background: url("./a.png")',
    'background-image: url("./a.png")',
    'border-image: url("./a.png") 30',
    'border-image-source: url("./a.png")',
    'list-style: url("./a.png")',
    'list-style-image: url("./a.png")',
    'mask: url("./a.svg")',
    'mask-image: url("./a.svg")',
    '-webkit-mask-image: url("./a.svg")',
    'content: url("./a.png")',
    'cursor: url("./a.cur"), auto',
    'background-image: image-set("./a.png" 1x)',
    'background-image: -webkit-image-set("./a.png" 1x)',
  ])("bans %s", async (decl) => {
    await expectRule(`a { ${decl}; }`, "declaration-property-value-disallowed-list");
  });
});

describe("allowed CSS", () => {
  it("passes square corners, tokens and self-hosted fonts", async () => {
    const code = [
      '@font-face { font-family: "Newsreader"; src: url("./fonts/x.woff2") format("woff2"); }',
      "a {",
      "  border-radius: 0;",
      "  border-top-left-radius: 0;",
      "  color: var(--ink);",
      "  background: var(--paper);",
      "  border-bottom: 1px solid var(--rule);",
      "  background-color: transparent;",
      "  outline-color: currentcolor;",
      "}",
    ].join("\n");
    expect(await lintCss(code)).toEqual([]);
  });

  it("lets tokens.css define raw colours", async () => {
    const code = [
      ":root {",
      "  --ink: #1a1a1a;",
      "  --paper: oklch(0.98 0.01 90);",
      "  --rule: rgb(0 0 0 / 0.2);",
      "  --white: white;",
      "}",
    ].join("\n");
    expect(await lintCss(code, TOKENS)).toEqual([]);
  });
});
