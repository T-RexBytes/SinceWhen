import { describe, expect, it } from "vitest";
import { editionIsToday, nextReloadDelay, waitUntilCapture } from "../scripts/front-page-time";

const at = Date.parse;

describe("front-page capture timing", () => {
  it("checks the edition against the IST day across midnight", () => {
    const release = "2026-12-07T02:30:00Z";
    expect(editionIsToday(release, at("2026-12-07T18:29:59Z"))).toBe(true);
    expect(editionIsToday(release, at("2026-12-07T18:30:00Z"))).toBe(false);
    expect(editionIsToday("2026-12-08T08:00:00+05:30", at("2026-12-08T02:32:00Z"))).toBe(true);
    expect(editionIsToday(undefined, at(release))).toBe(false);
    expect(editionIsToday("unavailable", at(release))).toBe(false);
  });

  it("waits until 8:02 IST on automatic runs only", () => {
    const beforeRelease = at("2026-12-08T02:30:00Z");
    expect(waitUntilCapture("workflow_run", beforeRelease)).toBe(120_000);
    expect(waitUntilCapture("workflow_dispatch", beforeRelease)).toBe(0);
    expect(waitUntilCapture("workflow_run", beforeRelease + 120_000)).toBe(0);
    expect(waitUntilCapture("workflow_run", beforeRelease + 120_001)).toBe(0);
    expect(waitUntilCapture("workflow_run", at("2026-12-07T18:30:00Z"))).toBe(28_920_000);
  });

  it("spaces reloads 30 seconds apart within the 15-minute window", () => {
    expect(nextReloadDelay(0, 1_000, 10_000)).toBe(21_000);
    expect(nextReloadDelay(0, 869_000, 874_000)).toBe(25_000);
    expect(nextReloadDelay(0, 870_000, 871_000)).toBeNull();
    expect(nextReloadDelay(0, 869_000, 900_000)).toBeNull();
  });
});
