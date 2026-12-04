// Server time and IST formatting (TRD §11.3).

const MS_MINUTE = 60_000;
const MS_HOUR = 60 * MS_MINUTE;
const MS_DAY = 24 * MS_HOUR;

/** IST is UTC+05:30 all year (no daylight saving). */
const IST_OFFSET_MS = 5.5 * MS_HOUR;

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

/**
 * Server time in epoch milliseconds from a `Date` header value, or `null` when the header is
 * missing or not a date (the caller then falls back to the device clock; TRD §11.3 step 1).
 */
export function parseServerTime(dateHeader: string | null): number | null {
  if (dateHeader === null) return null;
  const ms = Date.parse(dateHeader);
  return Number.isNaN(ms) ? null : ms;
}

/** Epoch milliseconds for an ISO 8601 date-time with offset, or `null` when it is invalid. */
export function parseReleaseAt(releaseAt: string): number | null {
  const ms = Date.parse(releaseAt);
  return Number.isNaN(ms) ? null : ms;
}

/** True when `release_at` has passed at the given server time (inclusive: at the exact second). */
export function isReleased(releaseAt: string, nowMs: number): boolean {
  const ms = parseReleaseAt(releaseAt);
  return ms !== null && ms <= nowMs;
}

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

/** `D Month YYYY` in IST, e.g. `4 December 2026`. */
export function formatIstDate(ms: number): string {
  const d = new Date(ms + IST_OFFSET_MS);
  const month = MONTHS[d.getUTCMonth()] ?? "";
  return `${String(d.getUTCDate())} ${month} ${String(d.getUTCFullYear())}`;
}

/** `HH:MM` in IST (24-hour), e.g. `08:00`. */
export function formatIstTime(ms: number): string {
  const d = new Date(ms + IST_OFFSET_MS);
  return `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}`;
}

/** Relative time such as `just now`, `5 min ago`, `3 h ago`, `2 d ago` (never in the future). */
export function relativeTime(thenMs: number, nowMs: number): string {
  const diff = Math.max(0, nowMs - thenMs);
  if (diff < MS_MINUTE) return "just now";
  if (diff < MS_HOUR) return `${String(Math.floor(diff / MS_MINUTE))} min ago`;
  if (diff < MS_DAY) return `${String(Math.floor(diff / MS_HOUR))} h ago`;
  return `${String(Math.floor(diff / MS_DAY))} d ago`;
}

/**
 * Time source for the page: server time taken from a response's `Date` header, advanced by the
 * device's elapsed time since it was read, so a wrong device clock can't move editions.
 */
export interface Clock {
  now(): number;
  /** True when server time was read from the header; false when the device clock is used. */
  readonly fromServer: boolean;
}

export function makeClock(serverMs: number | null, deviceNow: () => number = Date.now): Clock {
  if (serverMs === null) return { now: deviceNow, fromServer: false };
  const offset = serverMs - deviceNow();
  return { now: () => deviceNow() + offset, fromServer: true };
}
