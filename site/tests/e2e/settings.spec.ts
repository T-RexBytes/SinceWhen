import { readFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { preferenceKey } from "../../src/prefs";
import { edition, serveEdition } from "./edition-fixture";

function stored(page: Page) {
  return page.evaluate(() => Object.fromEntries(Object.entries(localStorage)));
}

for (const width of [375, 768, 1280]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`settings sheet traps and restores focus at ${String(width)}px in ${colorScheme}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 800 });
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      await serveEdition(page);
      await page.goto("./");
      await expect(page.locator("#tech h2")).toBeVisible();
      const settings = page.getByRole("button", { name: "Settings" });
      const sheet = page.getByRole("dialog", { name: "Settings" });
      const done = sheet.getByRole("button", { name: "Done" });
      const first = sheet.getByRole("checkbox", { name: "Top stories" });

      await settings.click();
      await expect(sheet).toBeVisible();
      await expect(first).toBeFocused();
      await expect(sheet).toHaveCSS("animation-duration", "0s");
      await page.keyboard.press("Shift+Tab");
      await expect(done).toBeFocused();
      await page.keyboard.press("Tab");
      await expect(first).toBeFocused();
      expect(
        (await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze())
          .violations,
      ).toEqual([]);
      await page.keyboard.press("Escape");
      await expect(sheet).toBeHidden();
      await expect(settings).toBeFocused();

      await settings.click();
      await page.mouse.click(8, 8);
      await expect(sheet).toBeHidden();
      await expect(settings).toBeFocused();
      await settings.click();
      await done.click();
      await expect(sheet).toBeHidden();
      await expect(settings).toBeFocused();
    });
  }
}

test("keeps focus on a headline reached just after Settings closes", async ({ page }) => {
  const [lead] = edition.trending;
  if (lead === undefined) throw new Error("Missing lead story fixture");
  await page.setViewportSize({ width: 375, height: 667 });
  await serveEdition(page);
  await page.goto("./");
  const headline = page.getByRole("link", { name: lead.headline, exact: true });
  await expect(headline).toBeVisible();
  await page.getByRole("button", { name: "Settings" }).press("Enter");
  const sheet = page.getByRole("dialog", { name: "Settings" });
  await expect(sheet).toBeVisible();

  await headline.evaluate((link) => {
    const dialog = document.querySelector("dialog[open]");
    if (!(dialog instanceof HTMLDialogElement)) throw new Error("Missing Settings dialog");
    const closed = new Promise<void>((resolve) => {
      dialog.addEventListener(
        "close",
        () => {
          resolve();
        },
        { once: true },
      );
    });
    // Move focus after the native close and before the queued close event.
    dialog.close();
    link.focus();
    return closed;
  });

  await expect(headline).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`#/story/${lead.id}$`));
});

test("keeps preferences for the page only until consent, then revokes and clears them", async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: "light", reducedMotion: "reduce" });
  await serveEdition(page);
  await page.goto("./");
  await expect(page.locator("#tech h2")).toBeVisible();
  const settings = page.getByRole("button", { name: "Settings" });
  const sheet = page.getByRole("dialog");
  const remember = sheet.getByRole("checkbox", { name: "Remember my choices on this device" });
  const done = sheet.getByRole("button", { name: "Done" });
  const theme = page.locator("html");
  await expect(page.getByText("Remember your sections and theme on this device?")).toHaveCount(0);
  await settings.click();
  const no = sheet.getByRole("button", { name: "No", exact: true });
  await no.click();
  await expect(no).toBeHidden();
  await done.click();
  await page.getByRole("button", { name: "Dark", exact: true }).click();
  await expect(theme).toHaveAttribute("data-theme", "dark");
  await settings.click();
  await expect(sheet.getByRole("button", { name: "Dark", pressed: true })).toBeVisible();
  const tech = sheet.getByRole("checkbox", { name: "Tech News" });
  await tech.uncheck();
  await done.click();
  await expect(page.locator("#tech, a[href='#tech']")).toHaveCount(0);
  expect(await stored(page)).toEqual({});
  expect(
    await page.evaluate(async () => [
      sessionStorage.length,
      document.cookie,
      (await indexedDB.databases()).length,
    ]),
  ).toEqual([0, "", 0]);

  await page.reload();
  await expect(page.locator("#tech h2")).toBeVisible();
  await expect(theme).not.toHaveAttribute("data-theme", /.+/);
  await settings.click();
  await sheet.getByRole("button", { name: "Yes", exact: true }).click();
  await expect(remember).toBeChecked();
  await tech.uncheck();
  await sheet.getByRole("button", { name: "Dark" }).click();
  await done.click();
  await expect(page.getByRole("button", { name: "Light", exact: true })).toBeVisible();
  expect(await stored(page)).toEqual({
    [preferenceKey]: '{"v":1,"hidden":["tech"],"theme":"dark"}',
  });
  await page.reload();
  await expect(page.locator("#world h2")).toBeVisible();
  await expect(page.locator("#tech, a[href='#tech']")).toHaveCount(0);
  await expect(theme).toHaveAttribute("data-theme", "dark");
  await settings.click();
  await remember.uncheck();
  expect(await stored(page)).toEqual({});
  const sections = sheet.getByRole("group", { name: "Sections" }).getByRole("checkbox");
  for (const box of await sections.all()) await box.uncheck();
  await done.click();
  await expect(page.locator("main section, nav")).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Past editions" })).toBeVisible();
  await expect(settings).toBeFocused();
  await settings.click();
  await remember.check();
  expect(Object.keys(await stored(page))).toEqual([preferenceKey]);
  await sheet.getByRole("button", { name: "Clear my data" }).click();
  await expect(sheet.getByRole("status")).toHaveText("Cleared");
  await expect(remember).not.toBeChecked();
  await expect(sheet.getByRole("button", { name: "Device", pressed: true })).toBeVisible();
  await done.click();
  await expect(page.locator("#tech h2")).toBeVisible();
  expect(await stored(page)).toEqual({});
});

test("applies the saved theme before the app starts under the existing CSP", async ({ page }) => {
  const headers = readFileSync(new URL("../../public/_headers", import.meta.url), "utf8");
  const policy = /^ {2}Content-Security-Policy: (.+)$/m.exec(headers)?.[1];
  expect(policy).toBeDefined();
  await page.emulateMedia({ colorScheme: "light" });
  await page.addInitScript((key) => {
    localStorage.setItem(key, '{"v":1,"hidden":["retired-section"],"theme":"dark"}');
  }, preferenceKey);
  await page.route(/\/assets\/[^/]+\.js$/, (route) => route.abort());
  await page.route(/\/$/, async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      headers: {
        ...response.headers(),
        "Content-Security-Policy": policy ?? "",
      },
    });
  });
  await page.goto("./");
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(25, 22, 19)");
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(page.getByRole("button", { name: "Settings" })).toHaveCount(0);
});
