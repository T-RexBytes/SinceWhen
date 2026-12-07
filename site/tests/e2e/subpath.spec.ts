// The built site served under a sub-path (`/SinceWhen/`, the GitHub Pages mirror) works:
// every URL is relative (TRD §11.1). A small local server serves dist/ under the prefix and
// fixture data under data/, with a Date header as server time. Same-origin only; no network.
import { readFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import AxeBuilder from "@axe-core/playwright";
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
      key: "2020-01-01-daily",
      kind: "daily",
      release_at: "2020-01-01T08:00:00+05:30",
      path: "editions/2020-01-01-daily.json",
      printed: 9,
    },
    {
      key: "2099-01-01-daily",
      kind: "daily",
      release_at: "2099-01-01T08:00:00+05:30",
      path: "editions/2099-01-01-daily.json",
      printed: 2,
    },
  ],
};
const data: Record<string, unknown> = {
  "data/index.json": index,
  "data/editions/2020-01-01-daily.json": {
    ...sample,
    key: "2020-01-01-daily",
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
  "data/editions/2099-01-01-daily.json": {
    ...sample,
    key: "2099-01-01-daily",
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
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("How this paper is made");
  await expect(page.getByRole("main")).toContainText("47 sources reached, 3 unreachable.");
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

test("the mirror CSP allows the theme, fonts and edition data", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.addInitScript(() => {
    localStorage.setItem("sw.prefs", '{"v":1,"hidden":[],"theme":"dark"}');
  });
  const violations: string[] = [];
  page.on("console", (message) => {
    if (message.text().includes("Content Security Policy")) violations.push(message.text());
  });
  await page.goto(`${origin}${PREFIX}`);
  await expect(page.locator('meta[http-equiv="Content-Security-Policy"]')).toHaveCount(1);
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.locator("header time").first()).toHaveAttribute(
    "datetime",
    "2020-01-01T08:00:00+05:30",
  );
  const fonts = await page.evaluate(async () => {
    await document.fonts.ready;
    return [...document.fonts]
      .filter((font) => font.status === "loaded")
      .map((font) => font.family);
  });
  expect(fonts).toEqual(expect.arrayContaining(["Newsreader", "Since When Sans"]));
  expect(requested).toContain(`${PREFIX}theme.js`);
  expect(requested).toContain(`${PREFIX}data/status.json`);
  expect(violations).toEqual([]);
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
  await expect(page.getByRole("main")).toContainText("This story is no longer in the archive.");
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

  test("opens the exact IST time by touch without following the story link", async ({ page }) => {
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
  });

  // A page of its own: Chromium clears the pressed state shortly after a tap, which can cancel
  // a Space key that is down at that moment.
  test("opens the exact IST time by keyboard, then the story link", async ({ page }) => {
    await page.goto(`${origin}${PREFIX}`);
    const card = page.locator("#trending article").first();
    const disclosure = card.locator("details");
    const summary = disclosure.locator("summary");
    const exact = disclosure.getByText("4 December 2026, 7:10 AM IST", { exact: true });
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

for (const width of [375, 768, 1280]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`story-page layout and axe at ${String(width)}px in ${colorScheme}`, async ({ page }) => {
      await page.setViewportSize({ width, height: 800 });
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await page.goto(`${origin}${PREFIX}#/story/3fa9c1e07b`);
      const main = page.getByRole("main");
      const article = main.getByRole("article");
      const headline = article.getByRole("heading", { level: 1 });
      await expect(headline).toHaveText(
        "Acme cuts Atlas API prices by 20% a day after the Atlas 2 release",
      );
      await expect(page).toHaveTitle(await headline.innerText());
      await expect(page.getByRole("banner")).toHaveText("Since When");
      await expect(headline).toHaveCSS("font-size", width < 720 ? "29px" : "40px");
      await expect(page.getByRole("contentinfo")).toBeVisible();
      await expect(page.locator(".section-nav")).toHaveCount(0);

      await page.evaluate(async () => {
        await document.fonts.ready;
      });
      const measure = await article.evaluate((node) => {
        const probe = document.createElement("span");
        probe.style.display = "block";
        probe.style.inlineSize = "66ch";
        node.append(probe);
        const measure = probe.getBoundingClientRect().width;
        probe.remove();
        return measure;
      });
      const box = await article.boundingBox();
      if (box === null) throw new Error("Expected a visible story article");
      expect(box.x + box.width / 2).toBeCloseTo(width / 2, 0);
      const margin = width < 720 ? 20 : width < 1080 ? 32 : 48;
      expect(box.width).toBeCloseTo(Math.min(measure, width - 2 * margin), 0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);

      const [what, value, label, source] = await article
        .getByRole("table")
        .locator("tbody tr")
        .first()
        .locator("th, td")
        .evaluateAll((cells) =>
          cells.map((cell) => ({
            x: cell.getBoundingClientRect().x,
            y: cell.getBoundingClientRect().y,
          })),
        );
      if (!what || !value || !label || !source) throw new Error("Expected all four table cells");
      if (width < 720) {
        expect(what.y).toBeLessThan(value.y);
        expect(what.x).toBeCloseTo(value.x);
      } else {
        expect(what.y).toBeCloseTo(value.y);
        expect(what.x).toBeLessThan(value.x);
      }
      expect(value.y).toBeCloseTo(label.y);
      expect(label.y).toBeCloseTo(source.y);
      expect(value.x).toBeLessThan(label.x);
      expect(label.x).toBeLessThan(source.x);
      const copyLink = article.getByRole("button", { name: "Copy link" });
      await expect(copyLink).toBeVisible();
      if (width < 720) {
        for (const target of [
          copyLink,
          article.locator(".story-sources a").first(),
          article.getByRole("link", { name: "Back to the front page" }),
        ]) {
          const targetBox = await target.boundingBox();
          expect(targetBox?.height).toBeGreaterThanOrEqual(44);
        }
      }
      const results = await new AxeBuilder({ page })
        .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
        .analyze();
      expect(results.violations).toEqual([]);
    });
  }
}

test("opens a loaded story and returns to the front page with Back", async ({ page }) => {
  await page.goto(`${origin}${PREFIX}`);
  const story = page.locator("#trending article a").first();
  await story.click();
  await expect(page.getByRole("heading", { level: 2, name: "KEY NUMBERS" })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: "Since When" })).toBeVisible();

  await story.click();
  await page.getByRole("link", { name: "Back to the front page" }).click();
  await expect(page).toHaveURL(`${origin}${PREFIX}#/`);
  await expect(page.getByRole("heading", { level: 1, name: "Since When" })).toBeVisible();
  await expect(page).toHaveTitle("Since When");
});

test("copies the story address by keyboard and announces success for two seconds", async ({
  page,
}) => {
  await page.clock.install();
  await page.addInitScript(() => {
    let clipboard = "";
    Object.defineProperty(navigator, "clipboard", {
      value: {
        writeText: (text: string) => {
          clipboard = text;
          return Promise.resolve();
        },
        readText: () => Promise.resolve(clipboard),
      },
    });
  });
  const url = `${origin}${PREFIX}#/story/3fa9c1e07b`;
  await page.goto(url);
  const button = page.getByRole("button", { name: "Copy link" });
  await button.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Copied" })).toBeFocused();
  await expect(page.getByRole("status")).toHaveText("Copied");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(url);
  await page.clock.fastForward(2000);
  await expect(button).toBeFocused();
  await expect(page.getByRole("status")).toBeEmpty();
});

for (const clipboard of ["unavailable", "denied"] as const) {
  test(`keeps Copy link usable when clipboard access is ${clipboard}`, async ({ page }) => {
    await page.addInitScript((kind) => {
      Object.defineProperty(navigator, "clipboard", {
        value:
          kind === "unavailable"
            ? undefined
            : {
                writeText: () =>
                  Promise.reject(new DOMException("Permission denied", "NotAllowedError")),
              },
      });
    }, clipboard);
    await page.goto(`${origin}${PREFIX}#/story/3fa9c1e07b`);
    const button = page.getByRole("button", { name: "Copy link" });
    await button.focus();
    await page.keyboard.press("Space");
    await expect(page.getByRole("status")).toHaveText("Could not copy the link.");
    await expect(button).toBeFocused();
  });
}
