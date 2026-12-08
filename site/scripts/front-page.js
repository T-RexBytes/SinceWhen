import { chromium, errors } from "@playwright/test";
import { Buffer } from "node:buffer";
import { log } from "node:console";
import { appendFile, writeFile } from "node:fs/promises";
import { performance } from "node:perf_hooks";
import { env } from "node:process";
import { setTimeout as sleep } from "node:timers/promises";
import { editionIsToday, IST, nextReloadDelay, waitUntilCapture } from "./front-page-time.ts";

const URL = "https://t-rexbytes.github.io/SinceWhen/";
const VIEWPORT = { width: 1280, height: 1600 };
const PNG_SIGNATURE = Buffer.from("89504e470d0a1a0a", "hex");
const LOAD_TIMEOUT_MS = 25_000;

async function readEdition(page, reload) {
  const deadline = performance.now() + LOAD_TIMEOUT_MS;
  const options = { waitUntil: "domcontentloaded", timeout: LOAD_TIMEOUT_MS };
  try {
    if (reload) await page.reload(options);
    else await page.goto(URL, options);
    await page
      .locator(".story-card h3")
      .first()
      .waitFor({
        timeout: Math.max(1, deadline - performance.now()),
      });
    return await page
      .locator(".masthead .edition-line time")
      .evaluateAll((times) => times[0]?.dateTime);
  } catch (error) {
    if (!(error instanceof errors.TimeoutError)) throw error;
    return undefined;
  }
}

async function capture(page) {
  const started = performance.now();
  for (let reload = false; ; reload = true) {
    const attempt = performance.now();
    const release = await readEdition(page, reload);
    if (editionIsToday(release, Date.now())) {
      const no = page.locator(".storage-consent").getByRole("button", { name: "No", exact: true });
      if (await no.isVisible()) await no.click({ timeout: LOAD_TIMEOUT_MS });
      await page.waitForFunction(() => globalThis.document.fonts.status === "loaded", null, {
        timeout: LOAD_TIMEOUT_MS,
      });
      return page.screenshot({
        clip: { x: 0, y: 0, ...VIEWPORT },
        animations: "disabled",
        timeout: LOAD_TIMEOUT_MS,
      });
    }
    const delay = nextReloadDelay(started, attempt, performance.now());
    if (delay === null) return undefined;
    await sleep(delay);
  }
}

const wait = waitUntilCapture(env.GITHUB_EVENT_NAME, Date.now());
if (wait > 0) {
  log("Waiting until 8:02 AM IST before checking the front page.");
  await sleep(wait);
}

const browser = await chromium.launch();
try {
  const page = await browser.newPage({
    viewport: VIEWPORT,
    deviceScaleFactor: 1,
    colorScheme: "light",
    timezoneId: IST,
  });
  const png = await capture(page);
  if (png === undefined) {
    log("Today's IST edition did not appear within 15 minutes. No picture was made.");
  } else {
    if (
      !png.subarray(0, 8).equals(PNG_SIGNATURE) ||
      png.length < 20 * 1024 ||
      png.length > 2 * 1024 ** 2
    ) {
      throw new Error("Front page must be a PNG between 20 KB and 2 MB.");
    }
    await writeFile("front-page.png", png);
    if (env.GITHUB_OUTPUT) await appendFile(env.GITHUB_OUTPUT, "made=true\n");
  }
} finally {
  await browser.close();
}
