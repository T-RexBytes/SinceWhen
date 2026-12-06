// Server time and IST formatting (TRD §11.3).
import schedule from "../../config/schedule.yaml?raw";
import { copy, type EditionFrequency } from "./content";

const MS_MINUTE = 60_000;
const MS_HOUR = 60 * MS_MINUTE;
const MS_DAY = 24 * MS_HOUR;

/** IST is UTC+05:30 all year (no daylight saving). */
const IST_OFFSET_MS = 5.5 * MS_HOUR;
const IST = "Asia/Kolkata";
const clockFormat = new Intl.DateTimeFormat("en-US", {
  timeZone: IST,
  hour: "numeric",
  minute: "2-digit",
  hour12: true,
});
const weekday = new Intl.DateTimeFormat("en-GB", { timeZone: IST, weekday: "long" });
const longDate = new Intl.DateTimeFormat("en-GB", {
  timeZone: IST,
  day: "numeric",
  month: "long",
  year: "numeric",
});
const longDay = new Intl.DateTimeFormat("en-GB", {
  timeZone: IST,
  day: "numeric",
  month: "long",
});
const shortWeekday = new Intl.DateTimeFormat("en-GB", { timeZone: IST, weekday: "short" });
const shortDate = new Intl.DateTimeFormat("en-GB", {
  timeZone: IST,
  day: "numeric",
  month: "short",
});
const dailyRelease =
  schedule.match(/^ {2}daily:[^\r\n]*\r?\n(?: {4}.*\r?\n)*? {4}release: "(\d{2}:\d{2})"/m)?.[1] ??
  "08:00";

/** A calendar date followed by its scheduled kind (TRD §3.5). */
export function isEditionKey(key: string): boolean {
  if (!/^[0-9]{4}-[0-9]{2}-[0-9]{2}-(?:daily|weekly)$/.test(key)) return false;
  const day = key.slice(0, 10);
  if (day.startsWith("0000")) return false;
  const date = new Date(`${day}T00:00:00Z`);
  if (Number.isNaN(date.getTime()) || date.toISOString().slice(0, 10) !== day) return false;
  return key.slice(11) === (date.getUTCDay() === 0 ? "weekly" : "daily");
}

const retentionDays = Number(schedule.match(/^retention_days:\s*(\d+)/m)?.[1] ?? 7);

export function archiveCutoff(now: number): number {
  return now - retentionDays * MS_DAY;
}

/** Legacy morning and evening keys both use the daily copy. */
export function editionFrequency(key: string): EditionFrequency {
  return key.endsWith("-weekly") ? "weekly" : "daily";
}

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
  return longDate.format(ms);
}

/** `D Month` in IST, e.g. `4 December`. */
export function formatIstDay(ms: number): string {
  return longDay.format(ms);
}

/** `HH:MM` in IST (24-hour), e.g. `08:00`. */
export function formatIstTime(ms: number): string {
  const d = new Date(ms + IST_OFFSET_MS);
  return `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}`;
}

/** The next active release, including Sunday's weekly paper. */
export function nextScheduledRelease(now: number): number {
  const day = formatIstTime(now) < dailyRelease ? now : now + MS_DAY;
  const date = new Date(day + IST_OFFSET_MS).toISOString().slice(0, 10);
  return Date.parse(`${date}T${dailyRelease}:00+05:30`);
}

export function formatIstTime12(ms: number): string {
  return clockFormat.format(ms);
}

export function formatStoryTime(ms: number): string {
  return `${shortDate.format(ms)}, ${formatIstTime12(ms)}`;
}

export function formatIstWeekday(ms: number): string {
  return weekday.format(ms);
}

/** Calendar-day cutoffs in IST for the reader-facing card timestamps (Theme.md §8.2). */
export function formatCardTime(thenMs: number, nowMs: number): string {
  const minutes = Math.floor(Math.max(0, nowMs - thenMs) / MS_MINUTE);
  if (minutes === 0) return copy.justNow;
  const days =
    Math.floor((nowMs + IST_OFFSET_MS) / MS_DAY) - Math.floor((thenMs + IST_OFFSET_MS) / MS_DAY);
  if (days === 1) return copy.yesterday(formatIstTime12(thenMs));
  if (days > 1) return `${shortWeekday.format(thenMs)}, ${formatIstTime12(thenMs)}`;
  if (minutes < 60) return copy.minutesAgo(minutes);
  return copy.hoursAgo(Math.floor(minutes / 60));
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
