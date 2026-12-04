import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Loaded } from "../src/data";
import { makeClock } from "../src/time";
import {
  MAX_WAIT_MS,
  RETRY_MAX_MS,
  createRefresher,
  releaseDelay,
  retryDelay,
} from "../src/refresh";

const NOW = Date.UTC(2026, 11, 4, 2, 30, 0);

function loadedWith(releaseAt: string | null): Loaded {
  return {
    clock: makeClock(NOW, () => NOW),
    index: {
      schema_version: 1,
      editions:
        releaseAt === null
          ? []
          : [
              {
                key: "k",
                kind: "morning",
                release_at: releaseAt,
                path: "editions/k.json",
                printed: 1,
              },
            ],
    },
    entry: null,
    edition: null,
    status: null,
  };
}

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

describe("release timer", () => {
  it("caps the wait so a release years away doesn't fire immediately", async () => {
    const load = vi.fn(() => Promise.resolve(loadedWith("2099-01-01T08:00:00+05:30")));
    expect(releaseDelay(await load())).toBe(MAX_WAIT_MS);
    load.mockClear();
    const r = createRefresher(load, () => undefined);
    await r.refresh();
    expect(load).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(MAX_WAIT_MS - 1);
    expect(load).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(load).toHaveBeenCalledTimes(2); // re-evaluates when the capped timer fires
  });
  it("keeps one timer: refreshing again clears the old one", async () => {
    const load = vi.fn(() => Promise.resolve(loadedWith("2099-01-01T08:00:00+05:30")));
    const r = createRefresher(load, () => undefined);
    await r.refresh();
    await r.refresh();
    expect(vi.getTimerCount()).toBe(1);
  });
  it("schedules nothing when no later release exists", async () => {
    const r = createRefresher(
      () => Promise.resolve(loadedWith(null)),
      () => undefined,
    );
    await r.refresh();
    expect(vi.getTimerCount()).toBe(0);
  });
  it("waits for a near release exactly", async () => {
    const load = vi.fn(() => Promise.resolve(loadedWith(new Date(NOW + 5000).toISOString())));
    await createRefresher(load, () => undefined).refresh();
    await vi.advanceTimersByTimeAsync(4999);
    expect(load).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(load).toHaveBeenCalledTimes(2);
  });
  it("still schedules the next refresh when painting throws", async () => {
    const load = vi.fn(() => Promise.resolve(loadedWith("2099-01-01T08:00:00+05:30")));
    const r = createRefresher(load, () => {
      throw new Error("paint failed");
    });
    await expect(r.refresh()).rejects.toThrow("paint failed");
    expect(vi.getTimerCount()).toBe(1);
  });
});

describe("failed loads", () => {
  it("backs off 30 s doubling to 10 min", () => {
    expect([1, 2, 3, 4, 5, 6, 7, 50].map(retryDelay)).toEqual([
      30_000,
      60_000,
      120_000,
      240_000,
      480_000,
      RETRY_MAX_MS,
      RETRY_MAX_MS,
      RETRY_MAX_MS,
    ]);
  });
  it("recovers after a boot failure", async () => {
    const good = loadedWith(null);
    const load = vi.fn<() => Promise<Loaded>>();
    load.mockRejectedValueOnce(new Error("down")).mockResolvedValue(good);
    const r = createRefresher(load, () => undefined);
    await r.refresh();
    expect(r.current()).toBeNull();
    await vi.advanceTimersByTimeAsync(30_000);
    expect(r.current()).toBe(good);
  });
  it("keeps the previous good view on failure", async () => {
    const good = loadedWith("2099-01-01T08:00:00+05:30");
    const load = vi.fn<() => Promise<Loaded>>();
    load.mockResolvedValueOnce(good).mockRejectedValue(new Error("down"));
    const r = createRefresher(load, () => undefined);
    await r.refresh();
    await r.refresh();
    expect(r.current()).toBe(good);
  });
  it("does not spin on repeated failures", async () => {
    const load = vi.fn<() => Promise<Loaded>>().mockRejectedValue(new Error("down"));
    const r = createRefresher(load, () => undefined);
    await r.refresh();
    await vi.advanceTimersByTimeAsync(10 * 60_000);
    // 30 s, 60 s, 120 s, 240 s retries fit in 10 minutes (plus the first call).
    expect(load.mock.calls.length).toBeLessThanOrEqual(6);
    expect(vi.getTimerCount()).toBe(1);
  });
});
