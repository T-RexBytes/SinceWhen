// The built site served under a sub-path (`/SinceWhen/`, the GitHub Pages mirror) works:
// every URL is relative (TRD §11.1). A small local server serves dist/ under the prefix and
// fixture data under data/, with a Date header as server time. Same-origin only; no network.
import { readFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { expect, test } from "@playwright/test";
import type { Edition } from "../../src/types";

const DIST = new URL("../../dist/", import.meta.url);
const PREFIX = "/SinceWhen/";
const sample = JSON.parse(
  readFileSync(new URL("../../../fixtures/schemas/edition.json", import.meta.url), "utf8"),
) as Edition;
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
      printed: 9,
    },
    {
      key: "2099-01-01-morning",
      kind: "morning",
      release_at: "2099-01-01T08:00:00+05:30",
      path: "editions/2099-01-01-morning.json",
      printed: 2,
    },
  ],
};
const data: Record<string, unknown> = {
  "data/index.json": index,
  "data/editions/2020-01-01-morning.json": {
    ...sample,
    key: "2020-01-01-morning",
    date: "2020-01-01",
    release_at: "2020-01-01T08:00:00+05:30",
    stats: { ...sample.stats, printed: 9 },
    trending: [
      ...sample.trending,
      ...sample.trending.flatMap((story) =>
        Array.from({ length: 4 }, (_, i) => ({ ...story, id: `1a0000000${String(i)}` })),
      ),
    ],
    sections: {
      ...sample.sections,
      tech: [
        ...sample.sections.tech,
        ...sample.sections.tech.flatMap((story) =>
          Array.from({ length: 3 }, (_, i) => ({ ...story, id: `2a0000000${String(i)}` })),
        ),
      ],
    },
  },
  "data/editions/2099-01-01-morning.json": {
    ...sample,
    key: "2099-01-01-morning",
    date: "2099-01-01",
    release_at: "2099-01-01T08:00:00+05:30",
  },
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
  await expect(page.locator("header time").first()).toHaveAttribute(
    "datetime",
    "2020-01-01T08:00:00+05:30",
  );
  await page.goto(`${origin}${PREFIX}#/about`);
  await expect(page.getByRole("main")).toHaveText("about | 2020-01-01-morning");
  await page.goto(`${origin}${PREFIX}#/no-such-page`);
  await expect(page.locator("header time").first()).toHaveAttribute(
    "datetime",
    "2020-01-01T08:00:00+05:30",
  );
  expect(page.url()).toBe(`${origin}${PREFIX}#/`);
  // Nothing was requested outside the sub-path.
  expect(requested.filter((u) => !u.startsWith(PREFIX))).toEqual([]);
  expect(failed.filter((f) => !f.includes("favicon"))).toEqual([]);
});

for (const width of [375, 768, 1280]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`front-page layout at ${String(width)}px in ${colorScheme}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 });
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await page.goto(`${origin}${PREFIX}`);
      const nav = page.getByRole("navigation");
      await expect(nav).toHaveCSS("position", "sticky");
      await expect(page.getByRole("heading", { level: 1 })).toHaveText("Since When");
      await expect(page.getByRole("contentinfo")).toContainText("This edition: 2,140 items read");

      const tech = page.locator("#tech");
      const supports = page.locator("#trending .columns");
      await expect(page.locator("#trending > article")).toHaveCount(1);
      await expect(supports.locator("article")).toHaveCount(4);
      await expect(tech.locator(":scope > article")).toHaveCount(1);
      await expect(page.locator("#forming > article")).toHaveCount(0);
      const columns = (grid: Element): number =>
        getComputedStyle(grid).gridTemplateColumns.split(" ").length;
      expect(await supports.evaluate(columns)).toBe(width < 720 ? 1 : width < 1080 ? 2 : 4);
      expect(await tech.locator(".columns").evaluate(columns)).toBe(width < 720 ? 1 : 2);

      await nav.getByRole("link", { name: "Tech", exact: true }).click();
      await expect(page).toHaveURL(/#tech$/);
      await expect(nav.getByRole("link", { name: "Tech", exact: true })).toHaveAttribute(
        "aria-current",
        "location",
      );
      expect((await tech.boundingBox())?.y).toBeGreaterThanOrEqual(
        (await nav.boundingBox())?.height ?? 0,
      );
    });
  }
}
