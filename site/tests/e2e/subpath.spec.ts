// The built site served under a sub-path (`/SinceWhen/`, the GitHub Pages mirror) works:
// every URL is relative (TRD §11.1). A small local server serves dist/ under the prefix and
// fixture data under data/, with a Date header as server time. Same-origin only; no network.
import { readFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { expect, test, type Page } from "@playwright/test";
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

async function expectTechBelowStickyNav(page: Page): Promise<void> {
  const nav = page.getByRole("navigation");
  const heading = page.locator("#tech").getByRole("heading", { level: 2 });
  await expect(heading).toBeInViewport({ ratio: 1 });
  await expect.poll(async () => (await nav.boundingBox())?.y).toBeCloseTo(0);
  await expect
    .poll(async () => {
      const [navBox, headingBox] = await Promise.all([nav.boundingBox(), heading.boundingBox()]);
      if (navBox === null || headingBox === null) return false;
      const gap = headingBox.y - navBox.y - navBox.height;
      return gap >= 0 && gap <= 40;
    })
    .toBe(true);
}

test("jumps to Tech after mounting the front page from a story route", async ({ page }) => {
  await page.goto(`${origin}${PREFIX}#/story/example`);
  await expect(page.getByRole("main")).toHaveText("story | 2020-01-01-morning");
  await page.goto(`${origin}${PREFIX}#tech`);
  await expectTechBelowStickyNav(page);
});

test("an hourly refresh keeps the focused link when the edition is unchanged", async ({ page }) => {
  await page.clock.install();
  let clockReads = 0;
  await page.route("**/data/index.json", async (route) => {
    if (route.request().method() === "HEAD") {
      const time = new Date(Date.UTC(2026, 11, 5, 2 + clockReads));
      clockReads += 1;
      await route.fulfill({ status: 200, headers: { Date: time.toUTCString() } });
    } else {
      await route.continue();
    }
  });
  await page.goto(`${origin}${PREFIX}`);
  await expect(page.getByRole("banner")).toContainText("Next edition today at 8:00 AM IST");
  const link = page.locator("#trending article a").first();
  await link.focus();
  const focused = await link.elementHandle();

  await page.clock.fastForward("01:00:00");
  await expect(page.getByRole("banner")).toContainText("Next edition tomorrow at 8:00 AM IST");
  expect(await focused.evaluate((node) => node === document.activeElement)).toBe(true);
});

test.describe("exact story time", () => {
  test.use({ hasTouch: true, viewport: { width: 375, height: 800 } });

  test("opens the exact IST time by touch and keyboard without following the story link", async ({
    page,
  }) => {
    await page.goto(`${origin}${PREFIX}`);
    const card = page.locator("#trending article").first();
    const disclosure = card.locator("details");
    const summary = disclosure.locator("summary");
    const exact = disclosure.getByText("4 December 2026, 7:10 AM IST", { exact: true });
    await expect(exact).toBeHidden();
    await summary.tap();
    await expect(exact).toBeVisible();
    await expect(page).toHaveURL(`${origin}${PREFIX}`);
    await summary.tap();
    await expect(exact).toBeHidden();

    await summary.dispatchEvent("contextmenu");
    await expect(exact).toBeVisible();
    await expect(page).toHaveURL(`${origin}${PREFIX}`);
    await summary.tap();
    await expect(exact).toBeHidden();

    await summary.focus();
    await page.keyboard.press("Enter");
    await expect(exact).toBeVisible();
    await page.keyboard.press("Space");
    await expect(exact).toBeHidden();
    await page.keyboard.press("Tab");
    const storyLink = card.getByRole("link");
    await expect(storyLink).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/#\/story\//);
  });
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
      await expectTechBelowStickyNav(page);
    });
  }
}
