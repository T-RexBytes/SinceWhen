// The built site served under a sub-path (`/SinceWhen/`, the GitHub Pages mirror) works:
// every URL is relative (TRD §11.1). A small local server serves dist/ under the prefix and
// fixture data under data/, with a Date header as server time. Same-origin only; no network.
import { readFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { expect, test } from "@playwright/test";

const DIST = new URL("../../dist/", import.meta.url);
const PREFIX = "/SinceWhen/";
const TYPES: Record<string, string> = {
  html: "text/html",
  js: "text/javascript",
  css: "text/css",
  json: "application/json",
  woff2: "font/woff2",
};

const index = {
  schema_version: 1,
  editions: [
    {
      key: "2020-01-01-morning",
      kind: "morning",
      release_at: "2020-01-01T08:00:00+05:30",
      path: "editions/2020-01-01-morning.json",
      printed: 1,
    },
    {
      key: "2099-01-01-morning",
      kind: "morning",
      release_at: "2099-01-01T08:00:00+05:30",
      path: "editions/2099-01-01-morning.json",
      printed: 1,
    },
  ],
};
const data: Record<string, unknown> = {
  "data/index.json": index,
  "data/editions/2020-01-01-morning.json": { key: "2020-01-01-morning" },
  "data/editions/2099-01-01-morning.json": { key: "2099-01-01-morning" },
  "data/status.json": {
    schema_version: 1,
    state: "live",
    edition_expected: null,
    message: null,
    updated_at: "2026-12-04T02:00:00+00:00",
  },
};

let server: Server;
let origin = "";
const requested: string[] = [];

test.beforeAll(async () => {
  server = createServer((req, res) => {
    const url = req.url ?? "/";
    requested.push(url);
    if (!url.startsWith(PREFIX)) {
      res.writeHead(404);
      res.end();
      return;
    }
    const rel = url.slice(PREFIX.length).split("?")[0] ?? "";
    const json = data[rel];
    if (json !== undefined) {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify(json));
      return;
    }
    try {
      const file = rel === "" ? "index.html" : rel;
      const type = TYPES[file.split(".").pop() ?? ""] ?? "application/octet-stream";
      res.writeHead(200, { "Content-Type": type });
      res.end(readFileSync(new URL(file, DIST)));
    } catch {
      res.writeHead(404);
      res.end();
    }
  });
  await new Promise<void>((resolve) => {
    server.listen(0, "127.0.0.1", resolve);
  });
  const addr = server.address();
  origin = `http://127.0.0.1:${String(typeof addr === "object" && addr !== null ? addr.port : 0)}`;
});

test.afterAll(() => {
  server.closeAllConnections?.();
  server.close();
});

test("the built site loads its data and routes under /SinceWhen/", async ({ page }) => {
  const failed: string[] = [];
  page.on("response", (r) => {
    if (r.status() >= 400) failed.push(`${String(r.status())} ${r.url()}`);
  });
  await page.goto(`${origin}${PREFIX}`);
  // The newest released edition is shown; the staged 2099 edition is not.
  await expect(page.locator("#app")).toHaveText("front | 2020-01-01-morning");
  await page.goto(`${origin}${PREFIX}#/about`);
  await expect(page.locator("#app")).toHaveText("about | 2020-01-01-morning");
  await page.goto(`${origin}${PREFIX}#/no-such-page`);
  await expect(page.locator("#app")).toHaveText("front | 2020-01-01-morning");
  expect(page.url()).toBe(`${origin}${PREFIX}#/`);
  // Nothing was requested outside the sub-path.
  expect(requested.filter((u) => !u.startsWith(PREFIX))).toEqual([]);
  expect(failed.filter((f) => !f.includes("favicon"))).toEqual([]);
});
