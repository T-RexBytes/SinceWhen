// Themes and fonts in a real browser (Theme.md §2.1, §3.3, FR-SITE-04): the default follows
// the device, a saved data-theme wins, and the self-hosted fonts load from this origin only.
import { expect, test, type Page } from "@playwright/test";

const LIGHT_BG = "rgb(246, 241, 228)"; // --bg #F6F1E4
const DARK_BG = "rgb(25, 22, 19)"; // --bg #191613
const LIGHT_INK = "rgb(27, 25, 22)"; // --ink #1B1916
const DARK_INK = "rgb(237, 228, 211)"; // --ink #EDE4D3

async function pageColours(page: Page): Promise<{ bg: string; ink: string; scheme: string }> {
  return page.evaluate(() => {
    const body = getComputedStyle(document.body);
    return {
      bg: body.backgroundColor,
      ink: body.color,
      scheme: getComputedStyle(document.documentElement).colorScheme,
    };
  });
}

async function setSavedTheme(page: Page, theme: "light" | "dark"): Promise<void> {
  await page.evaluate((t) => {
    document.documentElement.dataset.theme = t;
  }, theme);
}

test.describe("theme follows the device by default", () => {
  test("light device: warm paper", async ({ page }) => {
    await page.emulateMedia({ colorScheme: "light" });
    await page.goto("./");
    expect(await pageColours(page)).toEqual({ bg: LIGHT_BG, ink: LIGHT_INK, scheme: "light" });
  });

  test("dark device: warm ink", async ({ page }) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto("./");
    expect(await pageColours(page)).toEqual({ bg: DARK_BG, ink: DARK_INK, scheme: "dark" });
  });
});

test.describe("a saved theme wins over the device", () => {
  test("light device, saved dark", async ({ page }) => {
    await page.emulateMedia({ colorScheme: "light" });
    await page.goto("./");
    await setSavedTheme(page, "dark");
    expect(await pageColours(page)).toEqual({ bg: DARK_BG, ink: DARK_INK, scheme: "dark" });
  });

  test("dark device, saved light", async ({ page }) => {
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto("./");
    await setSavedTheme(page, "light");
    expect(await pageColours(page)).toEqual({ bg: LIGHT_BG, ink: LIGHT_INK, scheme: "light" });
  });
});

test("self-hosted fonts load from this origin only", async ({ page, baseURL }) => {
  const requests: string[] = [];
  page.on("request", (request) => requests.push(request.url()));
  await page.goto("./");

  const loaded = await page.evaluate(async () => {
    const specs = [
      ['400 19px "Newsreader"', "Body text"],
      ['italic 400 19px "Newsreader"', "Opening sentence"],
      ['400 100px "Since When Nameplate"', "Since When"],
      ['700 44px "Libre Caslon Condensed"', "Café"],
      ['700 44px "Libre Caslon Condensed"', "żİ"],
    ] as const;
    const results = await Promise.all(specs.map(([spec, text]) => document.fonts.load(spec, text)));
    return results.map((faces) => faces.map((f) => f.status));
  });
  for (const statuses of loaded) expect(statuses).toEqual(["loaded"]);

  const fontRequests = requests.filter((url) => url.endsWith(".woff2"));
  expect(fontRequests.length).toBeGreaterThan(0);
  for (const url of requests) expect(url.startsWith(baseURL ?? "")).toBe(true);
});
