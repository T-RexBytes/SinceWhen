import { describe, expect, it } from "vitest";
import {
  formatIstDate,
  formatIstTime,
  isReleased,
  makeClock,
  nextScheduledRelease,
  parseReleaseAt,
  parseServerTime,
  relativeTime,
} from "../src/time";

const RELEASE = "2026-12-04T08:00:00+05:30"; // 02:30:00 UTC
const RELEASE_MS = Date.UTC(2026, 11, 4, 2, 30, 0);

describe("server time", () => {
  it("reads the Date header", () => {
    expect(parseServerTime("Fri, 04 Dec 2026 02:30:00 GMT")).toBe(RELEASE_MS);
  });
  it("is null when the header is missing or invalid", () => {
    expect(parseServerTime(null)).toBeNull();
    expect(parseServerTime("not a date")).toBeNull();
  });
});

describe("gating (FR-SCH-01)", () => {
  it("is not released one second early, and is released at the exact second", () => {
    expect(isReleased(RELEASE, RELEASE_MS - 1000)).toBe(false);
    expect(isReleased(RELEASE, RELEASE_MS)).toBe(true);
    expect(isReleased(RELEASE, RELEASE_MS + 1000)).toBe(true);
  });
  it("treats an invalid release_at as not released", () => {
    expect(parseReleaseAt("garbage")).toBeNull();
    expect(isReleased("garbage", RELEASE_MS)).toBe(false);
  });
});

describe("clock", () => {
  it("follows server time, ignoring a wrong device clock", () => {
    let device = 1_000_000_000_000; // device is far in the past
    const clock = makeClock(RELEASE_MS, () => device);
    expect(clock.fromServer).toBe(true);
    expect(clock.now()).toBe(RELEASE_MS);
    device += 5000;
    expect(clock.now()).toBe(RELEASE_MS + 5000);
  });
  it("falls back to the device clock", () => {
    const clock = makeClock(null, () => 42);
    expect(clock.fromServer).toBe(false);
    expect(clock.now()).toBe(42);
  });
});

describe("IST formatting and relative times", () => {
  it("finds the next daily release across the IST day boundary and Sunday", () => {
    expect(nextScheduledRelease(RELEASE_MS - 1)).toBe(RELEASE_MS);
    expect(nextScheduledRelease(RELEASE_MS)).toBe(Date.UTC(2026, 11, 5, 2, 30));
    expect(nextScheduledRelease(Date.UTC(2026, 11, 4, 13, 30))).toBe(Date.UTC(2026, 11, 5, 2, 30));
    expect(nextScheduledRelease(Date.UTC(2026, 11, 5, 19))).toBe(Date.UTC(2026, 11, 6, 2, 30));
    expect(nextScheduledRelease(Date.UTC(2026, 11, 6, 2, 30))).toBe(Date.UTC(2026, 11, 7, 2, 30));
  });
  it("formats in IST", () => {
    expect(formatIstDate(RELEASE_MS)).toBe("4 December 2026");
    expect(formatIstTime(RELEASE_MS)).toBe("08:00");
    // 20:00 UTC is already the next day in IST.
    expect(formatIstDate(Date.UTC(2026, 11, 4, 20, 0, 0))).toBe("5 December 2026");
    expect(formatIstTime(Date.UTC(2026, 11, 4, 20, 0, 0))).toBe("01:30");
  });
  it("describes elapsed time", () => {
    const now = RELEASE_MS;
    expect(relativeTime(now - 10_000, now)).toBe("just now");
    expect(relativeTime(now + 10_000, now)).toBe("just now");
    expect(relativeTime(now - 5 * 60_000, now)).toBe("5 min ago");
    expect(relativeTime(now - 3 * 3_600_000, now)).toBe("3 h ago");
    expect(relativeTime(now - 2 * 86_400_000, now)).toBe("2 d ago");
  });
});
