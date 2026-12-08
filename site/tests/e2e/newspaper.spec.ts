import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { edition, serveEdition } from "./edition-fixture";

const [lead] = edition.trending;
const [tech] = edition.sections.tech;
if (lead === undefined || tech === undefined) throw new Error("Missing fixture stories");

const headlineOnly = Array.from({ length: 8 }, (_, index) => ({
  ...tech,
  id: `abc000000${String(index)}`,
  headline: `Report ${String(index + 1)}`,
  bullets: [],
  brief: null,
}));
const outlets = ["BBC", "NPR", "Reuters", "BBC", "DW"].flatMap((outlet) => {
  const [source] = lead.sources;
  return source === undefined ? [] : [{ ...source, outlet }];
});

test("prints each story once, caps In brief and counts distinct outlets", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await serveEdition(page, () => ({
    ...edition,
    trending: [...headlineOnly.slice(0, 1), { ...lead, sources: outlets }],
    sections: { ...edition.sections, tech: [lead, tech, ...headlineOnly] },
  }));
  await page.goto("./");
  const rail = page.getByRole("complementary", { name: "In brief" });
  const feature = page.locator(".front-lead");
  await expect(feature.getByRole("heading", { name: lead.headline })).toBeVisible();
  await expect(feature.getByText("From BBC, NPR and 2 more", { exact: true })).toBeVisible();
  await expect(rail.getByRole("link")).toHaveText(headlineOnly.slice(0, 7).map((s) => s.headline));
  await expect(page.locator("#tech").getByRole("link", { name: "Report 8" })).toBeVisible();
  const hrefs = await page
    .locator("main .story-card h3 a")
    .evaluateAll((links) => links.map((link) => link.getAttribute("href")));
  expect(hrefs).toHaveLength(11);
  expect(new Set(hrefs).size).toBe(hrefs.length);
  const leadBox = await feature.boundingBox();
  const railBox = await rail.boundingBox();
  if (leadBox === null || railBox === null) throw new Error("Missing front-page lead or rail");
  expect(leadBox.width / (leadBox.width + railBox.width)).toBeCloseTo(2 / 3, 2);
});

test("links up to four other distinct outlets on the lead outside its story link", async ({
  page,
}) => {
  const source = lead.sources[0];
  if (source === undefined) throw new Error("Missing fixture source");
  const names = ["BBC", "NPR", "Reuters", "NPR", "DW", "The Hindu", "Wired", "BBC"];
  const sources = names.map((outlet, i) => ({
    ...source,
    outlet,
    title: i === 0 ? lead.headline : `On the record, Report ${String(i)}`,
    url: `https://example.org/report/${String(i)}`,
  }));
  await page.setViewportSize({ width: 1280, height: 900 });
  await serveEdition(page, () => ({ ...edition, trending: [{ ...lead, sources }] }));
  await page.goto("./");
  const feature = page.locator(".front-lead");
  const panel = feature.getByRole("region", { name: "How others reported it" });
  const links = panel.getByRole("link");
  const others = [1, 2, 4, 5];
  await expect(links).toHaveText(others.map((i) => sources[i]?.title ?? ""));
  await expect(panel.locator("li p").filter({ hasNot: page.locator("a") })).toHaveText(
    others.map((i) => names[i] ?? ""),
  );
  for (const [index, i] of others.entries()) {
    await expect(links.nth(index)).toHaveAttribute("href", sources[i]?.url ?? "");
  }
  await expect(feature.locator("h3 a")).toHaveAttribute("href", `#/story/${lead.id}`);
  await expect(feature.locator("h3 a a")).toHaveCount(0);
  await page.setViewportSize({ width: 375, height: 667 });
  await expect(panel).toBeHidden();
});

test("omits other reports when fewer than three distinct outlets supplied the lead", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await serveEdition(page, () => ({
    ...edition,
    trending: [
      { ...lead, sources: outlets.filter(({ outlet }) => ["BBC", "NPR"].includes(outlet)) },
    ],
  }));
  await page.goto("./");
  await expect(page.locator(".front-lead h3")).toHaveText(lead.headline);
  await expect(page.getByRole("heading", { name: "How others reported it" })).toHaveCount(0);
});

test("fits long unbroken headline words in narrow columns without changing the text", async ({
  page,
}) => {
  const headline =
    "Donaudampfschifffahrtsgesellschaftskapitaen Krzyżanowski İstanbul é Plans for the new regional train";
  const stories = Array.from({ length: 5 }, (_, i) => ({
    ...lead,
    id: `aba000000${String(i)}`,
    headline,
  }));
  await serveEdition(page, () => ({ ...edition, trending: stories }));
  for (const width of [320, 375, 1080, 1280]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("./");
    const headings = page.locator("#trending .story-card h3");
    await expect(headings).toHaveText(stories.map(() => headline));
    await page.evaluate(() => document.fonts.ready);
    const lines = await headings.evaluateAll((nodes) =>
      nodes.map((node) =>
        Math.round(
          node.getBoundingClientRect().height / parseFloat(getComputedStyle(node).lineHeight),
        ),
      ),
    );
    expect(Math.max(...lines), `headline lines at ${String(width)}px`).toBeLessThanOrEqual(5);
  }
});

test("opens every printed story with text or the fixed fallback", async ({ page }) => {
  const short = headlineOnly[0];
  if (short === undefined) throw new Error("Missing headline-only fixture");
  const first = "The first sentence remains separate.";
  const second = "The next sentence remains separate too.";
  const brief = lead.brief;
  if (brief === null) throw new Error("Missing brief fixture");
  await serveEdition(page, () => ({
    ...edition,
    trending: [{ ...lead, bullets: [first], brief: { ...brief, what: `${first} ${second}` } }],
    sections: { ...edition.sections, tech: [tech, short] },
  }));
  await page.goto("./");
  const printed = page.locator("main .story-card h3 a");
  await expect(printed).toHaveCount(4);
  const hrefs = await printed.evaluateAll((links) =>
    links.map((link) => link.getAttribute("href")),
  );
  for (const href of hrefs) {
    if (href === null) throw new Error("Missing story link");
    await page.goto(`./${href}`);
    const story = page.locator(".story-page");
    if (href.endsWith(short.id)) {
      await expect(
        story.getByText("We could not summarise this story. Read the full reports below.", {
          exact: true,
        }),
      ).toBeVisible();
      await expect(story.getByText(/^Report from /)).toHaveCount(0);
    } else {
      await expect(story.locator(".story-text > p").first()).toBeVisible();
    }
    if (href.endsWith(lead.id)) {
      await expect(story.locator(".story-text > p")).toHaveText([first, second, brief.why ?? ""]);
      await expect(story.getByRole("heading", { name: "Read the full reports" })).toBeVisible();
    }
  }
});

test("hides empty sections and marks the first populated section at page top", async ({ page }) => {
  await serveEdition(page, () => ({ ...edition, trending: [] }));
  await page.goto("./");
  const nav = page.getByRole("navigation", { name: "Sections" });
  await expect(nav.locator("[aria-current=location]")).toHaveText("Tech");
  await expect(page.locator("#trending, #research, #tools_agents, #industry_policy")).toHaveCount(
    0,
  );
  await expect(page.locator("#world")).toContainText(
    "No confirmed stories in this section this edition.",
  );
  await expect(nav.getByRole("link", { name: "World", exact: true })).toHaveCount(0);
  await page.locator("#forming").scrollIntoViewIfNeeded();
  await page.evaluate(() => {
    window.scrollTo(0, 0);
  });
  await expect(nav.locator("[aria-current=location]")).toHaveText("Tech");
});

test("shows the lead headline and opening sentence on the first phone screen", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  await serveEdition(page, () => ({
    ...edition,
    sections: {
      ...edition.sections,
      world: [{ ...tech, id: "abc0000021", section: "world" }],
      research: [{ ...tech, id: "abc0000022", section: "research" }],
      industry_policy: [{ ...tech, id: "abc0000023", section: "industry_policy" }],
    },
  }));
  await page.goto("./");
  const feature = page.locator(".front-lead");
  await expect(page.getByRole("heading", { name: "Since When" })).toBeInViewport({ ratio: 1 });
  await expect(page.getByRole("navigation")).toBeInViewport({ ratio: 1 });
  await expect(page.getByText("Scroll for more", { exact: true })).toBeVisible();
  await expect(feature.getByRole("heading")).toBeInViewport({ ratio: 1 });
  await expect(feature.locator(".opening")).toBeInViewport({ ratio: 1 });
});

test("keeps a single headline-only story in a weekly edition", async ({ page }) => {
  const single = headlineOnly[0];
  if (single === undefined) throw new Error("Missing headline-only fixture");
  await serveEdition(page, () => ({
    ...edition,
    key: "2026-12-06-weekly",
    kind: "weekly",
    date: "2026-12-06",
    release_at: "2026-12-06T08:00:00+05:30",
    trending: [single],
    sections: { world: [], tools_agents: [], research: [], tech: [], industry_policy: [] },
    forming: [],
    sections_unreachable: [],
  }));
  await page.goto("./");
  await expect(page.getByRole("banner")).toContainText("Weekly Edition");
  await expect(page.locator(".masthead .edition-line time")).toHaveAttribute(
    "datetime",
    "2026-12-06T08:00:00+05:30",
  );
  await expect(page.locator(".story-card h3")).toHaveText([single.headline]);
  await expect(page.getByRole("complementary")).toHaveCount(0);
  await page.locator(".front-lead h3 a").click();
  await expect(page.locator(".story-text")).toHaveText(
    "We could not summarise this story. Read the full reports below.",
  );
});

test("reflows long words and keeps settings usable at 200% text on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  const long = "UnusuallyLongUnbrokenWord".repeat(5);
  await serveEdition(page, () => ({
    ...edition,
    trending: [{ ...lead, headline: long, bullets: [long] }],
  }));
  await page.goto("./");
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  await expect(page.locator(".front-lead .opening")).toHaveText(long);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375);
  const settings = page.getByRole("button", { name: "Settings" });
  await settings.focus();
  await page.keyboard.press("Enter");
  const sheet = page.getByRole("dialog");
  await expect(sheet).toBeVisible();
  expect(await sheet.evaluate((node) => node.scrollWidth)).toBeLessThanOrEqual(375);
  await page.keyboard.press("Shift+Tab");
  await expect(sheet.getByRole("button", { name: "Done" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(settings).toBeFocused();
  await page.locator(".front-lead h3 a").focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(`#/story/${lead.id}$`));
  await expect(page.locator(".story-text .opening")).toHaveText(long);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(375);
});

for (const width of [375, 768, 1280]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`newspaper lead and In brief pass axe at ${String(width)}px in ${colorScheme}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 800 });
      await page.emulateMedia({ colorScheme });
      await serveEdition(page, () => ({
        ...edition,
        trending: [lead, ...headlineOnly.slice(0, 3)],
      }));
      await page.goto("./");
      await expect(page.getByRole("complementary", { name: "In brief" })).toBeVisible();
      expect(
        (
          await new AxeBuilder({ page })
            .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
            .analyze()
        ).violations,
      ).toEqual([]);
    });
  }
}
