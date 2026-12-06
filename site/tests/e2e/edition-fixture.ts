import { readFileSync } from "node:fs";
import type { Page } from "@playwright/test";
import type { Edition } from "../../src/types";

export const edition = JSON.parse(
  readFileSync(new URL("../../../fixtures/schemas/edition.json", import.meta.url), "utf8"),
) as Edition;

export async function serveEdition(
  page: Page,
  current: () => Edition = () => edition,
): Promise<void> {
  const { key, kind, release_at, stats } = current();
  const path = `editions/${key}.json`;
  await page.route("**/data/index.json", (route) =>
    route.request().method() === "HEAD"
      ? route.fulfill({ headers: { Date: "Sun, 06 Dec 2026 02:30:00 GMT" } })
      : route.fulfill({
          json: {
            schema_version: 1,
            editions: [{ key, kind, release_at, path, printed: stats.printed }],
          },
        }),
  );
  await page.route("**/data/status.json", (route) => route.fulfill({ json: { state: "live" } }));
  await page.route(`**/data/${path}`, (route) => route.fulfill({ json: current() }));
}
