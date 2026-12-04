// Proves the security and look rules in eslint.config.js fire on each banned pattern
// (SEC-07, TRD §12: text only via textContent; Theme.md §1.2: no images or icons).
import { ESLint } from "eslint";
import { beforeAll, describe, expect, it } from "vitest";

// Lint the snippets as reader code at a path that the TypeScript project knows.
const FILE = "src/main.ts";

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
    ["computed outerHTML", `${EL}el["outerHTML"] = "x";\nexport {};`],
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

describe("additional HTML sinks (SEC-07)", () => {
  it.each(["setHTMLUnsafe", "parseHTMLUnsafe", "createContextualFragment"])(
    "bans calls and member access for %s",
    async (method) => {
      await expectRule(`${method}("x");`, "no-restricted-syntax", "textContent");
      await expectRule(`${EL}el.${method};`, "no-restricted-syntax", "textContent");
      await expectRule(`${EL}el["${method}"]("x");`, "no-restricted-syntax", "textContent");
    },
  );

  it.each([
    ["DOMParser constructor", "export const parser = new DOMParser();"],
    ["DOMParser reference", "export const parser = DOMParser;"],
    ["DOMParser member reference", "export const parser = window.DOMParser;"],
    ["DOMParser type reference", "export type Parser = DOMParser;"],
    ["srcdoc read", "export const value = window.document.body.srcdoc;"],
    ["computed srcdoc assignment", `${EL}el["srcdoc"] = "x";`],
  ])("bans %s", async (_name, code) => {
    await expectRule(code, "no-restricted-syntax", "textContent");
  });
});

describe("attributes and URLs (SEC-07)", () => {
  it.each(["href", "src", "srcdoc", "action", "formaction", "ONclick"])(
    'bans setAttribute("%s", ...)',
    async (attribute) => {
      await expectRule(
        `${EL}el.setAttribute("${attribute}", "x");`,
        "no-restricted-syntax",
        "textContent",
      );
    },
  );

  it("bans restricted attribute names in the second argument of setAttributeNS", async () => {
    await expectRule(
      `${EL}el["setAttributeNS"](null, "HREF", "x");`,
      "no-restricted-syntax",
      "textContent",
    );
    await expectRule(
      `${EL}el.setAttributeNS("http://www.w3.org/1999/xlink", "onclick", "x");`,
      "no-restricted-syntax",
      "textContent",
    );
  });

  it("allows setAttributeNS with a safe attribute name", async () => {
    const hits = await lintTs(`${EL}el.setAttributeNS(null, "title", "x");
export {};`);
    expect(hits.filter((h) => h.ruleId === "no-restricted-syntax")).toEqual([]);
  });

  it.each([
    'document.createElement("a").href = "x";',
    'document.createElement("link")["href"] = "x";',
    'document.createElement("audio").src = "x";',
    'document.createElement("form").action = "x";',
  ])("bans %s", async (code) => {
    await expectRule(
      code,
      "no-restricted-syntax",
      "use the safe URL helper (to be added in T-M3-05)",
    );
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

  it.each([
    'setTimeout("x", 1);',
    "setTimeout(`x`, 1);",
    'window.setInterval("x", 1);',
    'window["setInterval"](`x`, 1);',
  ])("bans %s", async (code) => {
    await expectRule(code, "no-restricted-syntax", "pass a function");
  });
});

describe("unsafe element creation (SEC-07)", () => {
  it.each(["script", "iframe", "object", "EMBED"])(
    'bans document.createElement("%s")',
    async (tag) => {
      await expectRule(
        `document.body.append(document.createElement("${tag}"));`,
        "no-restricted-syntax",
        "SEC-07",
      );
    },
  );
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

  it("allows ordinary attributes, URL reads and timer functions", async () => {
    const code = [
      'const el = document.createElement("a");',
      'el.setAttribute("title", "Since When");',
      "const href = el.href;",
      "setTimeout(() => { el.textContent = href; }, 1);",
      "window.setInterval(() => { el.textContent = href; }, 1);",
    ].join("\n");
    expect(await lintTs(code)).toEqual([]);
  });
});
