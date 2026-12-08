export const IST = "Asia/Kolkata";

const MINUTE_MS = 60_000;
const DAY_MS = 24 * 60 * MINUTE_MS;
const IST_OFFSET_MS = 330 * MINUTE_MS;
const CAPTURE_TIME_MS = (8 * 60 + 2) * MINUTE_MS;
const RELOAD_INTERVAL_MS = 30_000;
const RETRY_WINDOW_MS = 15 * MINUTE_MS;

function istDay(ms: number): number {
  return Math.floor((ms + IST_OFFSET_MS) / DAY_MS);
}

export function editionIsToday(release: string | undefined, now: number): boolean {
  const published = Date.parse(release ?? "");
  return istDay(published) === istDay(now);
}

export function waitUntilCapture(event: string | undefined, now: number): number {
  if (event !== "workflow_run") return 0;
  const todayAtCapture = istDay(now) * DAY_MS - IST_OFFSET_MS + CAPTURE_TIME_MS;
  return Math.max(0, todayAtCapture - now);
}

export function nextReloadDelay(started: number, attempt: number, now: number): number | null {
  const next = Math.max(now, attempt + RELOAD_INTERVAL_MS);
  return next < started + RETRY_WINDOW_MS ? next - now : null;
}
