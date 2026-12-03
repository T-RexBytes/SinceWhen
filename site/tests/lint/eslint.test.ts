// Proves the security and look rules in eslint.config.js fire on each banned pattern
// (SEC-07, TRD §12: text only via textContent; Theme.md §1.2: no images or icons).
import { ESLint } from "eslint";
import { beforeAll, describe, expect, it } from "vitest";

// A real file inside the TypeScript project, so typed linting resolves the snippet.
const FILE = "tests/lint/fixtures/sample.ts";

let eslint: ESLint;

beforeAll(() => {
  eslint = new ESLint();
});

interface Hit {
  ruleId: string | null;
  message: string;
}

async function lintTs(code: string): Promise<Hit[]> {
  const [result] = await eslint.lintText(code, { filePath: FILE });
  if (result === undefined) throw new Error("ESLint returned no result");
  return result.messages.map((m) => ({ ruleId: m.ruleId, message: m.message }));
}

async function expectRule(code: string, ruleId: string, cites: string): Promise<void> {
  const hits = await lintTs(code);
  const hit = hits.find((h) => h.ruleId === ruleId);
  expect(hit, `expected ${ruleId} in ${JSON.stringify(hits)}`).toBeDefined();
  expect(hit?.message).toContain(cites);
}

const EL = 'const el = document.createElement("p");\n';

describe("HTML sinks (SEC-07)", () => {
  it.each([
    ["innerHTML assignment", `${EL}el.innerHTML = "x";\nexport {};`],
    ["outerHTML assignment", `${EL}el.outerHTML = "x";\nexport {};`],
    ["computed innerHTML", `${EL}el["innerHTML"] = "x";\nexport {};`],
    ["innerHTML append", `${EL}el.innerHTML += "x";\nexport {};`],
    ["insertAdjacentHTML", `${EL}el.insertAdjacentHTML("beforeend", "x");\nexport {};`],
  ])("bans %s", async (_name, code) => {
    await expectRule(code, "no-restricted-syntax", "TRD §12");
  });

  it.each([
    ["document.write", 'document.write("x");\nexport {};'],
    ["document.writeln", 'document.writeln("x");\nexport {};'],
  ])("bans %s", async (_name, code) => {
    await expectRule(code, "no-restricted-properties", "TRD §12");
  });
});

describe("dynamic code", () => {
  it.each([
    ["eval", 'export const x: unknown = eval("1");'],
    ["new Function", 'export const f = new Function("return 1");'],
    ["Function()", 'export const f = Function("return 1");'],
  ])("bans %s", async (_name, code) => {
    await expectRule(code, "no-restricted-syntax", "SEC-07");
  });
});

describe("images, icons and media (Theme.md §1.2)", () => {
  it.each(["img", "picture", "svg", "iframe", "video", "IMG"])(
    'bans document.createElement("%s")',
    async (tag) => {
      await expectRule(
        `document.body.append(document.createElement("${tag}"));\nexport {};`,
        "no-restricted-syntax",
        "Theme.md §1.2",
      );
    },
  );
});

describe("allowed code", () => {
  it("passes text inserted with textContent", async () => {
    const code = [
      'const el = document.createElement("p");',
      'const s = "Since When";',
      "el.textContent = s;",
      "document.body.append(el);",
      "export {};",
    ].join("\n");
    expect(await lintTs(code)).toEqual([]);
  });
});
