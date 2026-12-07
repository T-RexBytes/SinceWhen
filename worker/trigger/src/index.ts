// Cloudflare Worker: cron -> workflow dispatch (TRD §9.7; docs/blocks/scheduler.md).
// A day that is already staged exits early in build.yml, so firing three times gives one paper.
// The token is a Worker secret and is never logged.

const WORKFLOWS_URL = "https://api.github.com/repos/T-RexBytes/SinceWhen/actions/workflows";
export const CRON_WORKFLOWS = new Map([
  ["0,30 1 * * *", "build.yml"],
  ["0 2 * * *", "build.yml"],
  ["15,45 2 * * *", "watchdog.yml"],
  ["15 4 * * SUN", "backup.yml"],
]);
const IST_OFFSET_MS = 330 * 60_000;
const RETRY_DELAYS_MS = [2_000, 8_000];

interface Env {
  GH_DISPATCH_TOKEN?: string;
}

interface Request {
  method: "POST";
  headers: Record<string, string>;
  body: string;
}

declare const fetch: (url: string, init: Request) => Promise<{ ok: boolean; status: number }>;
declare const setTimeout: (done: () => void, ms: number) => unknown;
declare const console: { log: (line: string) => void };

/** `YYYY-MM-DD-daily`, or `-weekly` on a Sunday, for the IST date of `time`. */
export function editionKey(time: number): string {
  const ist = new Date(time + IST_OFFSET_MS);
  const kind = ist.getUTCDay() === 0 ? "weekly" : "daily";
  return `${ist.toISOString().slice(0, 10)}-${kind}`;
}

const pause = (ms: number): Promise<void> =>
  new Promise((resolve) => {
    setTimeout(resolve, ms);
  });

export async function dispatch(
  cron: string,
  time: number,
  env: Env,
  send: typeof fetch = fetch,
  wait: (ms: number) => Promise<void> = pause,
): Promise<void> {
  const workflow = CRON_WORKFLOWS.get(cron);
  if (!workflow) throw new Error("Unknown cron expression");
  const edition = editionKey(time);
  if (!env.GH_DISPATCH_TOKEN) throw new Error("GH_DISPATCH_TOKEN is not set");
  const inputs =
    workflow === "backup.yml"
      ? { dry_run: "false" }
      : workflow === "watchdog.yml"
        ? { edition, post_release: String(new Date(time).getUTCMinutes() === 45) }
        : { edition, dry_run: "false", timer: "true" }; // timer obeys PUBLISH_ENABLED
  const request: Request = {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GH_DISPATCH_TOKEN}`,
      Accept: "application/vnd.github+json",
      "Content-Type": "application/json",
      "User-Agent": "SinceWhen-Trigger",
      "X-GitHub-Api-Version": "2022-11-28",
    },
    body: JSON.stringify({ ref: "main", inputs }),
  };
  for (const delay of [0, ...RETRY_DELAYS_MS]) {
    if (delay > 0) await wait(delay);
    let outcome: string;
    try {
      const response = await send(`${WORKFLOWS_URL}/${workflow}/dispatches`, request);
      outcome = String(response.status);
      if (response.ok) {
        console.log(`dispatch ${workflow} ${edition}: ${outcome}`);
        return;
      }
    } catch {
      outcome = "network error";
    }
    console.log(`dispatch ${workflow} ${edition} failed: ${outcome}`);
  }
  throw new Error(`dispatch ${workflow} ${edition} failed 3 times`);
}

export default {
  async scheduled(event: { cron: string; scheduledTime: number }, env: Env): Promise<void> {
    await dispatch(event.cron, event.scheduledTime, env);
  },
};
