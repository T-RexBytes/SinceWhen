import { expect, test, vi } from "vitest";
import { CRON_WORKFLOWS, dispatch, editionKey } from "../src/index";
import wranglerConfig from "../wrangler.jsonc?raw";

declare const console: { log: (line: string) => void };

const MONDAY = Date.parse("2026-12-07T01:00:00Z");
const BUILD_CRON = "0,30 1 * * *";
const env = { GH_DISPATCH_TOKEN: "test-token" };
const noWait = () => Promise.resolve();

test.each([
  ["2026-12-07T01:00:00Z", "2026-12-07-daily"],
  ["2026-12-05T18:29:59Z", "2026-12-05-daily"],
  ["2026-12-05T18:30:00Z", "2026-12-06-weekly"],
  ["2026-12-06T18:29:59Z", "2026-12-06-weekly"],
  ["2026-12-06T18:30:00Z", "2026-12-07-daily"],
])("the edition key of %s follows the IST date", (time, key) => {
  expect(editionKey(Date.parse(time))).toBe(key);
});

test.each([
  [BUILD_CRON, "2026-12-07T01:00:00Z", "build.yml", { edition: "2026-12-07-daily", dry_run: "false", timer: "true" }],
  [BUILD_CRON, "2026-12-07T01:30:00Z", "build.yml", { edition: "2026-12-07-daily", dry_run: "false", timer: "true" }],
  ["0 2 * * *", "2026-12-06T02:00:00Z", "build.yml", { edition: "2026-12-06-weekly", dry_run: "false", timer: "true" }],
  ["15,45 2 * * *", "2026-12-07T02:15:00Z", "watchdog.yml", { edition: "2026-12-07-daily", post_release: "false" }],
  ["15,45 2 * * *", "2026-12-07T02:45:00Z", "watchdog.yml", { edition: "2026-12-07-daily", post_release: "true" }],
  ["15 4 * * SUN", "2026-12-06T04:15:00Z", "backup.yml", { dry_run: "false" }],
] as const)("dispatches cron %s at %s to %s", async (cron, time, workflow, inputs) => {
  const send = vi.fn().mockResolvedValue({ ok: true, status: 204 });
  await dispatch(cron, Date.parse(time), env, send, noWait);
  expect(send).toHaveBeenCalledTimes(1);
  const [url, request] = send.mock.calls[0] as [string, { body: string }];
  expect(url).toBe(`https://api.github.com/repos/T-RexBytes/SinceWhen/actions/workflows/${workflow}/dispatches`);
  expect(JSON.parse(request.body)).toEqual({ ref: "main", inputs });
});

test("wrangler config and the dispatch map use the same crons within the free limit", () => {
  const config = JSON.parse(wranglerConfig.replace(/^\s*\/\/.*$/gm, ""));
  expect(config.triggers.crons.slice().sort()).toEqual([...CRON_WORKFLOWS.keys()].sort());
  expect(CRON_WORKFLOWS.size).toBeLessThanOrEqual(5);
});

test("an unknown cron does not dispatch anything", async () => {
  const send = vi.fn();
  await expect(dispatch("wrong", MONDAY, env, send, noWait)).rejects.toThrow("Unknown cron");
  expect(send).not.toHaveBeenCalled();
});

test("retries twice, then fails loudly without logging the token", async () => {
  const log = vi.spyOn(console, "log").mockImplementation(() => undefined);
  const send = vi
    .fn()
    .mockRejectedValueOnce(new Error("test-token"))
    .mockResolvedValue({ ok: false, status: 401 });
  await expect(dispatch(BUILD_CRON, MONDAY, env, send, noWait)).rejects.toThrow("failed 3 times");
  expect(send).toHaveBeenCalledTimes(3);
  expect(JSON.stringify(log.mock.calls)).not.toContain("test-token");
  log.mockRestore();
});

test("a missing token sends nothing", async () => {
  const send = vi.fn();
  await expect(dispatch(BUILD_CRON, MONDAY, {}, send, noWait)).rejects.toThrow("not set");
  expect(send).not.toHaveBeenCalled();
});
