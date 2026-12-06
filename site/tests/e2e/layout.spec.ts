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
          ...ranked
            .slice(0, 2)
            .map((story) => ({ ...forming, id: story.id, headline: story.headline })),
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
        await expect(grid.locator("h3")).toHaveText(
          id === "tech"
            ? ranked.map((story) => story.headline)
            : [forming.headline, ...ranked.slice(0, 2).map((story) => story.headline)],
        );
        expect((await grid.locator("article").last().boundingBox())?.width).toBe(
          (await grid.boundingBox())?.width,
        );
        await expect(grid.locator("article").last()).toHaveCSS("border-inline-end-width", "0px");
      }
      const compact = await page.locator("#world").evaluate((section) => {
        const heading = section.querySelector("h2")?.getBoundingClientRect();
        const message = section.querySelector("p")?.getBoundingClientRect();
        const row = section.getBoundingClientRect();
        return {
          height: row.height,
          headingTop: heading?.top ?? 0,
          headingBottom: heading?.bottom ?? 0,
          messageTop: message?.top ?? 0,
          gap: (section.nextElementSibling?.getBoundingClientRect().top ?? 0) - row.bottom,
        };
      });
      expect(compact.height).toBeLessThan(75);
      expect(compact.gap).toBeLessThanOrEqual(16);
      if (width < 720) expect(compact.messageTop).toBeGreaterThanOrEqual(compact.headingBottom);
      else expect(Math.abs(compact.messageTop - compact.headingTop)).toBeLessThan(5);
      await expect(page.locator("#tech")).toHaveCSS(
        "margin-block-start",
        width < 720 ? "48px" : "64px",
      );
      await page.getByRole("link", { name: "World", exact: true }).click();
      await expect(page).toHaveURL(/#world$/);
      await expect(page.getByRole("heading", { name: "World News" })).toBeInViewport();
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
    });
  }
}
