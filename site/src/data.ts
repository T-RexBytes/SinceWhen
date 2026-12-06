// Fetch index, edition and status; time gating (TRD §11.3). All URLs are relative (TRD §11.1).
import type { ArchiveEntry, ArchiveIndex, Edition, Status } from "./types";
import {
  archiveCutoff,
  isEditionKey,
  isReleased,
  makeClock,
  parseReleaseAt,
  parseServerTime,
  type Clock,
} from "./time";

export const INDEX_URL = "data/index.json";
export const STATUS_URL = "data/status.json";

export type Fetcher = (input: string, init?: RequestInit) => Promise<Response>;

/** Step 1: `HEAD data/index.json` with no-store; the `Date` header is server time. */
export async function loadClock(
  fetcher: Fetcher,
  deviceNow: () => number = Date.now,
): Promise<Clock> {
  try {
    const res = await fetcher(INDEX_URL, { method: "HEAD", cache: "no-store" });
    return makeClock(parseServerTime(res.headers.get("Date")), deviceNow);
  } catch {
    return makeClock(null, deviceNow);
  }
}

async function getJson(fetcher: Fetcher, url: string, init?: RequestInit): Promise<unknown> {
  const res = await fetcher(url, init);
  if (!res.ok) throw new Error(`${url}: HTTP ${String(res.status)}`);
  return (await res.json()) as unknown;
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function isEntry(v: unknown): v is ArchiveEntry {
  return (
    isRecord(v) &&
    typeof v["key"] === "string" &&
    isEditionKey(v["key"]) &&
    v["kind"] === v["key"].slice(11) &&
    typeof v["release_at"] === "string" &&
    v["path"] === `editions/${v["key"]}.json`
  );
}

/** Step 2: `GET data/index.json` (no-store, so no visitor is stuck on an old list). */
export async function loadIndex(fetcher: Fetcher): Promise<ArchiveIndex> {
  const body = await getJson(fetcher, INDEX_URL, { cache: "no-store" });
  if (!isRecord(body) || !Array.isArray(body["editions"]) || !body["editions"].every(isEntry)) {
    throw new Error(`${INDEX_URL}: not an archive index`);
  }
  return body as unknown as ArchiveIndex;
}

/** Editions released at `nowMs`, newest first. */
export function releasedEditions(index: ArchiveIndex, nowMs: number): ArchiveEntry[] {
  return index.editions
    .filter((e) => isReleased(e.release_at, nowMs))
    .sort((a, b) => (parseReleaseAt(b.release_at) ?? 0) - (parseReleaseAt(a.release_at) ?? 0));
}

/** The newest edition whose `release_at` has passed, or `null` when none has. */
export function newestReleased(index: ArchiveIndex, nowMs: number): ArchiveEntry | null {
  return releasedEditions(index, nowMs)[0] ?? null;
}

export function retainedEditions(index: ArchiveIndex, nowMs: number): ArchiveEntry[] {
  const cutoff = archiveCutoff(nowMs);
  return releasedEditions(index, nowMs).filter((entry) => Date.parse(entry.release_at) >= cutoff);
}

/** Earliest `release_at` still in the future, as epoch ms (drives the swap timer), or `null`. */
export function nextReleaseMs(index: ArchiveIndex, nowMs: number): number | null {
  let next: number | null = null;
  for (const e of index.editions) {
    const ms = parseReleaseAt(e.release_at);
    if (ms !== null && ms > nowMs && (next === null || ms < next)) next = ms;
  }
  return next;
}

/** Step 3: `GET data/editions/<key>.json` via the index entry's relative path. */
export async function loadEdition(fetcher: Fetcher, entry: ArchiveEntry): Promise<Edition> {
  // `path` is relative to the index file's folder (`data/`).
  const body = await getJson(fetcher, `data/${entry.path}`);
  if (!isRecord(body) || body["key"] !== entry.key) {
    throw new Error(`data/${entry.path}: not edition ${entry.key}`);
  }
  return body as unknown as Edition;
}

/** Step 4: `GET data/status.json`. A missing or invalid file means "live" is assumed (`null`). */
export async function loadStatus(fetcher: Fetcher): Promise<Status | null> {
  try {
    const body = await getJson(fetcher, STATUS_URL, { cache: "no-store" });
    if (!isRecord(body) || (body["state"] !== "live" && body["state"] !== "delayed")) return null;
    return body as unknown as Status;
  } catch {
    return null;
  }
}

export interface Loaded {
  clock: Clock;
  index: ArchiveIndex;
  entry: ArchiveEntry | null;
  edition: Edition | null;
  status: Status | null;
}

/** Steps 1 to 4 in order. Throws when the index or the chosen edition can't be loaded. */
export async function loadAll(
  fetcher: Fetcher,
  deviceNow: () => number = Date.now,
): Promise<Loaded> {
  const clock = await loadClock(fetcher, deviceNow);
  const index = await loadIndex(fetcher);
  const entry = newestReleased(index, clock.now());
  const edition = entry === null ? null : await loadEdition(fetcher, entry);
  const status = await loadStatus(fetcher);
  return { clock, index, entry, edition, status };
}
