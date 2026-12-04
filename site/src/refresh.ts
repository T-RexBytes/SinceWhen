// Scheduling for data refreshes (TRD §11.3 step 5): swap in the next edition at its
// release_at, and retry after a failed load with a bounded back-off.
import type { Loaded } from "./data";
import { nextReleaseMs } from "./data";

/** setTimeout fires immediately above 2^31-1 ms, so waits are capped well below it. */
export const MAX_WAIT_MS = 60 * 60_000;
export const RETRY_FIRST_MS = 30_000;
export const RETRY_MAX_MS = 10 * 60_000;
const MIN_WAIT_MS = 1000;

export function retryDelay(failures: number): number {
  return Math.min(RETRY_FIRST_MS * 2 ** Math.max(0, failures - 1), RETRY_MAX_MS);
}

export function releaseDelay(loaded: Loaded): number | null {
  const now = loaded.clock.now();
  const next = nextReleaseMs(loaded.index, now);
  if (next === null) return null;
  return Math.min(Math.max(next - now, MIN_WAIT_MS), MAX_WAIT_MS);
}

export interface Refresher {
  refresh(): Promise<void>;
  current(): Loaded | null;
}

/**
 * `load` fetches everything; `onChange` is called after every attempt. A failed load keeps the
 * previous good view and retries later. Only one timer is ever pending.
 */
export function createRefresher(load: () => Promise<Loaded>, onChange: () => void): Refresher {
  let loaded: Loaded | null = null;
  let failures = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;

  const schedule = (delay: number | null): void => {
    if (timer !== undefined) clearTimeout(timer);
    timer = undefined;
    if (delay !== null) {
      timer = setTimeout(() => {
        void refresh();
      }, delay);
    }
  };

  async function refresh(): Promise<void> {
    if (timer !== undefined) clearTimeout(timer);
    timer = undefined;
    let delay: number | null;
    try {
      loaded = await load();
      failures = 0;
      delay = releaseDelay(loaded);
    } catch {
      failures += 1;
      delay = retryDelay(failures);
    }
    try {
      onChange();
    } finally {
      // A paint error must not stop future refreshes.
      schedule(delay);
    }
  }

  return { refresh, current: () => loaded };
}
