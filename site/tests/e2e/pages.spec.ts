import { readFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import type { Edition } from "../../src/types";

const sample = JSON.parse(
  readFileSync(new URL("../../../fixtures/schemas/edition.json", import.meta.url), "utf8"),
) as Edition;

const latest = {
  key: sample.key,
  kind: sample.kind,
  release_at: sample.release_at,
  path: `editions/${sample.key}.json`,
  printed: sample.stats.printed,
};
const previous = {
  ...latest,
  key: "2026-12-03-daily",
  release_at: "2026-12-03T08:00:00+05:30",
  path: "editions/2026-12-03-daily.json",
};
const AXE_TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"];

async function checkPage(page: Page, width: number): Promise<void> {
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  await expect(page.getByRole("contentinfo")).toBeVisible();
  await expect(page.getByRole("main")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  expect((await new AxeBuilder({ page }).withTags(AXE_TAGS).analyze()).violations).toEqual([]);
}

for (const width of [375, 768, 1280]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`reader pages and states have no overflow or axe violations at ${String(width)}px in ${colorScheme}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 800 });
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });

      let mode: "missing" | "empty" | "ready" = "missing";
      let releaseIndex = (): void => undefined;
      const pendingIndex = new Promise<void>((resolve) => {
        releaseIndex = resolve;
      });
      await page.route("**/data/index.json", async (route) => {
        if (route.request().method() === "HEAD") {
          await route.fulfill({ headers: { Date: "Sun, 06 Dec 2026 02:30:00 GMT" } });
        } else {
          await pendingIndex;
          if (mode === "missing") await route.fulfill({ status: 404 });
          else {
            await route.fulfill({
              json: { schema_version: 1, editions: mode === "empty" ? [] : [latest, previous] },
            });
          }
        }
      });
      await page.route("**/data/status.json", (route) =>
        route.fulfill({ json: { state: "delayed", edition_expected: "2026-12-06-weekly" } }),
      );
      await page.route(`**/data/${latest.path}`, (route) => route.fulfill({ json: sample }));
      await page.route(`**/data/${previous.path}`, (route) =>
        route.fulfill({
          json: {
            ...sample,
            key: previous.key,
            date: "2026-12-03",
            release_at: previous.release_at,
          },
        }),
      );

      await page.goto("./");
      await expect(page.getByRole("button", { name: "Settings" })).toBeVisible();
      await expect(page.getByRole("heading", { level: 1 })).toHaveText("Since When");
      await expect(page.getByRole("status")).toHaveText("Loading the edition…");
      await checkPage(page, width);
      releaseIndex();
      const error = page.getByText("The edition couldn't be loaded.", { exact: true });
      const retry = page.getByRole("button", { name: "Try again" });
      await expect(error).toBeVisible();
      await checkPage(page, width);

      await page.getByRole("link", { name: "How this paper is made" }).click();
      await expect(page.getByRole("heading", { level: 1 })).toHaveText("How this paper is made");
      await expect(page.getByRole("heading", { name: "THIS EDITION", exact: true })).toHaveCount(0);
      await checkPage(page, width);
      await page.getByRole("main").getByRole("link", { name: "Disclaimer & Privacy" }).click();
      await expect(page.getByRole("heading", { level: 1 })).toHaveText("Disclaimer & Privacy");
      await expect(
        page.getByText("github.com/T-RexBytes/SinceWhen/issues", { exact: true }),
      ).toBeVisible();
      await checkPage(page, width);

      mode = "empty";
      await page.goto("./");
      await expect(error).toBeVisible();
      await checkPage(page, width);
      mode = "ready";
      await retry.click();
      await expect(
        page.getByText(
          "The weekly edition is delayed. You're reading the daily edition of 4 December.",
        ),
      ).toBeVisible();
      await expect(
        page.locator("#world").getByText("No confirmed stories in this section this edition."),
      ).toBeVisible();
      const lead = sample.trending[0];
      if (lead === undefined) throw new Error("Expected a Trending story in the fixture");
      await expect(page.locator("#trending h3 a")).toHaveAccessibleName(lead.headline);
      await expect(page.locator("#trending .card-text p")).toHaveText(lead.bullets);
      await checkPage(page, width);

      await page.getByRole("link", { name: "Past editions" }).click();
      await expect(page.getByRole("heading", { level: 1 })).toHaveText("Past editions");
      const rows = page.getByRole("main").getByRole("link");
      await expect(rows).toHaveText([
        "4 Dec, 8:00 AM IST · Daily · 2 stories",
        "3 Dec, 8:00 AM IST · Daily · 2 stories",
      ]);
      await checkPage(page, width);
      await rows.last().click();
      await expect(page.getByRole("banner")).toContainText("Past Edition");
      await expect(page.getByRole("banner")).toContainText("Thursday, 3 December 2026");
      await expect(page.getByText("The weekly edition is delayed.", { exact: false })).toHaveCount(
        0,
      );
      await checkPage(page, width);
      await page.getByRole("navigation").getByRole("link", { name: "Tech", exact: true }).click();
      await expect(page).toHaveURL(/#\/edition\/2026-12-03-daily/);
      await page.getByRole("link", { name: "Go to today's edition" }).click();
      await expect(page).toHaveURL(/#\/$/);

      await page.goto("./#/story/expired");
      await expect(page.getByRole("main")).toContainText(
        "This story is no longer in the archive. Stories are kept for 7 days.",
      );
      await checkPage(page, width);
      await page.getByRole("link", { name: "Go to the front page" }).click();
      await expect(page).toHaveURL(/#\/$/);
    });
  }
}
