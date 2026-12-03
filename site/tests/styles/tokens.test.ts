// Every design token in Theme.md §14 exists in tokens.css with the same value, in the
// light theme and in both dark blocks: the device default (prefers-color-scheme) and the
// saved choice ([data-theme="dark"]) (Theme.md §3.3, FR-SITE-04). Reads files from disk.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const THEME_MD = readFileSync(new URL("../../../docs/Theme.md", import.meta.url), "utf8");
const TOKENS_CSS = readFileSync(new URL("../../src/styles/tokens.css", import.meta.url), "utf8");

type Tokens = Map<string, string>;

/** The body of the first rule whose selector is exactly `selector`, inside `css`. */
function ruleBody(css: string, selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = new RegExp(`(?:^|[\\s}])${escaped}\\s*\\{([^}]*)\\}`).exec(css);
  if (match?.[1] === undefined) throw new Error(`No rule for ${selector}`);
  return match[1];
}

/** Custom properties declared in a rule body; values with whitespace collapsed. */
function customProperties(body: string): Tokens {
  const tokens: Tokens = new Map();
  const noComments = body.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const m of noComments.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/gi)) {
    tokens.set(m[1] ?? "", (m[2] ?? "").replace(/\s+/g, " ").trim());
  }
  return tokens;
}

/** Hex colours compare case-insensitively (Prettier lowercases them); the rest exactly. */
const normalise = (value: string): string =>
  /^#[0-9a-f]{3,8}$/i.test(value) ? value.toLowerCase() : value;

function expectSameTokens(actual: Tokens, expected: Tokens): void {
  for (const [name, value] of expected) {
    expect(actual.has(name), `${name} is missing`).toBe(true);
    expect(normalise(actual.get(name) ?? ""), name).toBe(normalise(value));
  }
}

const section14 = /## 14\. Design tokens[\s\S]*?```css\n([\s\S]*?)```/.exec(THEME_MD)?.[1];
if (section14 === undefined) throw new Error("Theme.md §14 token block not found");

const themeLight = customProperties(ruleBody(section14, ":root"));
const themeDark = customProperties(ruleBody(section14, '[data-theme="dark"]'));

const mediaDark = /@media \(prefers-color-scheme: dark\)\s*\{([\s\S]*?\})\s*\}/.exec(
  TOKENS_CSS,
)?.[1];
if (mediaDark === undefined) throw new Error("tokens.css has no prefers-color-scheme: dark block");

const cssLight = customProperties(ruleBody(TOKENS_CSS, ":root"));
const cssDarkSaved = customProperties(ruleBody(TOKENS_CSS, '[data-theme="dark"]'));
const cssDarkDevice = customProperties(ruleBody(mediaDark, ':root:not([data-theme="light"])'));

describe("Theme.md §14 tokens", () => {
  it("are found in Theme.md (colour, type, space, layout; light and dark)", () => {
    expect(themeLight.size).toBe(25);
    expect([...themeDark.keys()]).toEqual([...themeLight.keys()].slice(0, 11));
  });

  it("all exist in tokens.css :root with the same values (light)", () => {
    expectSameTokens(cssLight, themeLight);
  });

  it('all dark colours exist in [data-theme="dark"] with the same values', () => {
    expectSameTokens(cssDarkSaved, themeDark);
  });

  it("all dark colours exist in the prefers-color-scheme: dark block (device default)", () => {
    expectSameTokens(cssDarkDevice, themeDark);
    expect(cssDarkDevice).toEqual(cssDarkSaved);
  });

  it("tokens.css defines no tokens that Theme.md doesn't list", () => {
    expect([...cssLight.keys()].sort()).toEqual([...themeLight.keys()].sort());
    expect([...cssDarkSaved.keys()].sort()).toEqual([...themeDark.keys()].sort());
  });
});

describe("theme switching (Theme.md §3.3)", () => {
  it("sets color-scheme for each theme", () => {
    expect(ruleBody(TOKENS_CSS, ":root")).toMatch(/color-scheme:\s*light;/);
    expect(ruleBody(TOKENS_CSS, '[data-theme="dark"]')).toMatch(/color-scheme:\s*dark;/);
    expect(ruleBody(mediaDark, ':root:not([data-theme="light"])')).toMatch(/color-scheme:\s*dark;/);
  });

  it("has no transitions, so the switch is instant", () => {
    expect(TOKENS_CSS).not.toMatch(/transition/);
  });
});
