import { expect, test } from "@playwright/test";
import { edition, serveEdition } from "./edition-fixture";

for (const width of [375, 768, 1280]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test(`compact sections and complete story rows at ${String(width)}px in ${colorScheme}`, async ({
      page,
    }) => {
      await page.setViewportSize({ width, height: 800 });
      await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
      const [trend] = edition.trending;
      const [tech] = edition.sections.tech;
      const [forming] = edition.forming;
      if (trend === undefined || tech === undefined || forming === undefined)
        throw new Error("Missing fixture stories");
      const ranked = [1, 2, 3].map((rank) => ({
        ...tech,
        headline: `Tech rank ${String(rank)}`,
        id: `9a0000000${String(rank)}`,
      }));
      let supportCount = 1;
      await serveEdition(page, () => ({
        ...edition,
        trending: [
          trend,
          ...Array.from({ length: supportCount }, (_, i) => ({
            ...trend,
            id: `1a0000000${String(i)}`,
            headline: `Trending rank ${String(i + 1)}`,
          })),
        ],
        sections: { ...edition.sections, tech: [tech, ...ranked] },
        forming: [
          forming,
          ...ranked.slice(0, 2).map((story, index) => ({
            ...forming,
            id: `af0000000${String(index)}`,
            headline: story.headline,
          })),
        ],
      }));
      for (supportCount = 1; supportCount <= 4; supportCount += 1) {
        await page.goto("./");
        const supports = page.locator("#trending .columns");
        await expect(supports.locator("h3")).toHaveText(
          Array.from({ length: supportCount }, (_, i) => `Trending rank ${String(i + 1)}`),
        );
        const grid = await supports.boundingBox();
        const last = supports.locator("article").last();
        const box = await last.boundingBox();
        if (box === null || grid === null) throw new Error("Missing Trending layout");
        const cols = width >= 1080 ? supportCount : width >= 720 && supportCount % 2 === 0 ? 2 : 1;
        expect(box.width).toBeCloseTo(grid.width / cols, 0);
        await expect(last).toHaveCSS("border-inline-end-width", "0px");
      }
      for (const id of ["tech", "forming"]) {
        const grid = page.locator(`#${id} .columns`);
        const following = page.locator(
          `#${id} .section-stories > article:nth-child(2) h3, #${id} .columns h3`,
        );
        await expect(following).toHaveText(
          id === "tech"
            ? ranked.map((story) => story.headline)
            : [forming.headline, ...ranked.slice(0, 2).map((story) => story.headline)],
        );
        const gridBox = await grid.boundingBox();
        if (gridBox === null) throw new Error("Missing supporting grid");
        expect((await grid.locator("article").last().boundingBox())?.width).toBeCloseTo(
          id === "tech" && width >= 720 ? gridBox.width / 2 : gridBox.width,
        );
        await expect(grid.locator("article").last()).toHaveCSS("border-inline-end-width", "0px");
      }
      const [first, second] = await page
        .locator("#tech .section-stories > article")
        .evaluateAll((articles) =>
          articles.map((article) => article.getBoundingClientRect().width),
        );
      if (first === undefined || second === undefined) throw new Error("Missing section lead row");
      if (width >= 720) expect(first).toBeGreaterThan(second);
      else expect(first).toBe(second);
      const compact = await page.locator("#world").evaluate((section) => {
        const heading = section.querySelector("h2")?.getBoundingClientRect();
        const message = section.querySelector("p")?.getBoundingClientRect();
        const row = section.getBoundingClientRect();
        return {
          height: row.height,
          headingTop: heading?.top ?? 0,
          headingBottom: heading?.bottom ?? 0,
          messageTop: message?.top ?? 0,
        };
      });
      expect(compact.height).toBeLessThan(90);
      expect(compact.messageTop).toBeGreaterThanOrEqual(compact.headingBottom);
      await expect(page.locator("#tools_agents, #research, #industry_policy")).toHaveCount(0);
      await expect(page.locator("#tech")).toHaveCSS("margin-block-start", "32px");
      await page.getByRole("link", { name: "Tech", exact: true }).click();
      await expect(page).toHaveURL(/#tech$/);
      await expect(page.locator("#tech").getByRole("heading", { level: 2 })).toBeInViewport();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    });
  }
}
