import { describe, expect, it } from "vitest";
import {
  loadAll,
  loadClock,
  newestReleased,
  nextReleaseMs,
  releasedEditions,
  type Fetcher,
} from "../src/data";
import type { ArchiveIndex } from "../src/types";

const T0 = Date.UTC(2026, 11, 4, 2, 30, 0); // 2026-12-04 08:00 IST
const index: ArchiveIndex = {
  schema_version: 1,
  editions: [
    {
      key: "2026-12-06-weekly",
      kind: "weekly",
      release_at: "2026-12-06T08:00:00+05:30",
      path: "editions/2026-12-06-weekly.json",
      printed: 3,
    },
    {
      key: "2026-12-04-daily",
      kind: "daily",
      release_at: "2026-12-04T08:00:00+05:30",
      path: "editions/2026-12-04-daily.json",
      printed: 5,
    },
    {
      key: "2026-12-03-daily",
      kind: "daily",
      release_at: "2026-12-03T08:00:00+05:30",
      path: "editions/2026-12-03-daily.json",
      printed: 4,
    },
  ],
};

describe("time gating (FR-SCH-01, TRD §11.3)", () => {
  it("shows the previous edition one second before release_at", () => {
    expect(newestReleased(index, T0 - 1000)?.key).toBe("2026-12-03-daily");
  });
  it("shows the new edition at the exact release second", () => {
    expect(newestReleased(index, T0)?.key).toBe("2026-12-04-daily");
  });
  it("never shows a staged future edition", () => {
    expect(releasedEditions(index, T0).map((e) => e.key)).toEqual([
      "2026-12-04-daily",
      "2026-12-03-daily",
    ]);
  });
  it("returns null when nothing is released", () => {
    expect(newestReleased(index, T0 - 10 * 86_400_000)).toBeNull();
  });
  it("finds the next release for the swap timer", () => {
    expect(nextReleaseMs(index, T0)).toBe(Date.UTC(2026, 11, 6, 2, 30, 0));
    expect(nextReleaseMs(index, Date.UTC(2026, 11, 6, 2, 30))).toBeNull();
  });
});

interface Calls {
  urls: string[];
}

function fakeFetch(
  dateHeader: string | null,
  calls: Calls,
  overrides: Record<string, Response> = {},
): Fetcher {
  const bodies: Record<string, unknown> = {
    "data/index.json": index,
    "data/editions/2026-12-04-daily.json": { key: "2026-12-04-daily" },
    "data/editions/2026-12-03-daily.json": { key: "2026-12-03-daily" },
    "data/status.json": {
      schema_version: 1,
      state: "live",
      edition_expected: null,
      message: null,
      updated_at: "x",
    },
  };
  return (input, init) => {
    calls.urls.push(`${init?.method ?? "GET"} ${input}`);
    const override = overrides[input];
    if (override) return Promise.resolve(override);
    const headers = new Headers();
    if (dateHeader !== null) headers.set("Date", dateHeader);
    if (init?.method === "HEAD") return Promise.resolve(new Response(null, { headers }));
    const body = bodies[input];
    return Promise.resolve(
      body === undefined ? new Response("", { status: 404 }) : new Response(JSON.stringify(body)),
    );
  };
}

describe("loadAll", () => {
  it("uses server time from the Date header, not the device clock", async () => {
    const calls: Calls = { urls: [] };
    // Server says 07:59:59 IST; the device clock claims it is long after release.
    const server = new Date(T0 - 1000).toUTCString();
    const loaded = await loadAll(fakeFetch(server, calls), () => T0 + 86_400_000);
    expect(loaded.clock.fromServer).toBe(true);
    expect(loaded.entry?.key).toBe("2026-12-03-daily");
    expect(calls.urls).toEqual([
      "HEAD data/index.json",
      "GET data/index.json",
      "GET data/editions/2026-12-03-daily.json",
      "GET data/status.json",
    ]);
  });
  it("falls back to the device clock when the Date header is missing", async () => {
    const loaded = await loadAll(fakeFetch(null, { urls: [] }), () => T0);
    expect(loaded.clock.fromServer).toBe(false);
    expect(loaded.entry?.key).toBe("2026-12-04-daily");
  });
  it("falls back to the device clock when the HEAD request fails", async () => {
    const failing: Fetcher = (input, init) =>
      init?.method === "HEAD"
        ? Promise.reject(new Error("offline"))
        : fakeFetch(null, { urls: [] })(input, init);
    const clock = await loadClock(failing, () => T0);
    expect(clock.fromServer).toBe(false);
  });
  it("treats a bad status file as live (null)", async () => {
    const bad = { "data/status.json": new Response("nope", { status: 500 }) };
    const loaded = await loadAll(
      fakeFetch(new Date(T0).toUTCString(), { urls: [] }, bad),
      () => T0,
    );
    expect(loaded.status).toBeNull();
    expect(loaded.edition?.key).toBe("2026-12-04-daily");
  });
  it("rejects an index that is not an archive index", async () => {
    const bad = { "data/index.json": new Response(JSON.stringify({ editions: [1] })) };
    await expect(loadAll(fakeFetch(null, { urls: [] }, bad), () => T0)).rejects.toThrow();
  });
  it("rejects a Sunday edition keyed as daily", async () => {
    const wrongKindIndex = {
      editions: [
        {
          key: "2026-12-06-daily",
          kind: "daily",
          path: "editions/2026-12-06-daily.json",
          release_at: "2026-12-06T08:00:00+05:30",
          printed: 1,
        },
      ],
      schema_version: 1,
    };
    const bad = { "data/index.json": new Response(JSON.stringify(wrongKindIndex)) };
    await expect(loadAll(fakeFetch(null, { urls: [] }, bad), () => T0)).rejects.toThrow();
  });
  it("rejects an edition whose key doesn't match the index entry", async () => {
    const bad = {
      "data/editions/2026-12-04-daily.json": new Response(JSON.stringify({ key: "other" })),
    };
    await expect(loadAll(fakeFetch(null, { urls: [] }, bad), () => T0)).rejects.toThrow();
  });
  it("loads no edition when none is released", async () => {
    const loaded = await loadAll(fakeFetch(null, { urls: [] }), () => T0 - 10 * 86_400_000);
    expect(loaded.edition).toBeNull();
  });
});
