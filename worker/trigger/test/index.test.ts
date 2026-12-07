import { expect, test, vi } from "vitest";
import { dispatch, editionKey } from "../src/index";

declare const console: { log: (line: string) => void };

const MONDAY = Date.parse("2026-12-07T01:00:00Z");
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

test("asks GitHub once to publish the day's edition from main", async () => {
  const send = vi.fn().mockResolvedValue({ ok: true, status: 204 });
  await dispatch(MONDAY, env, send, noWait);
  expect(send).toHaveBeenCalledTimes(1);
  const [url, request] = send.mock.calls[0] as [string, { body: string }];
  expect(url).toMatch(/T-RexBytes\/SinceWhen\/actions\/workflows\/build\.yml\/dispatches$/);
  expect(JSON.parse(request.body)).toEqual({
    ref: "main",
    inputs: { edition: "2026-12-07-daily", dry_run: "false", timer: "true" },
  });
});

test("retries twice, then fails loudly without logging the token", async () => {
  const log = vi.spyOn(console, "log").mockImplementation(() => undefined);
  const send = vi
    .fn()
    .mockRejectedValueOnce(new Error("test-token"))
    .mockResolvedValue({ ok: false, status: 401 });
  await expect(dispatch(MONDAY, env, send, noWait)).rejects.toThrow("failed 3 times");
  expect(send).toHaveBeenCalledTimes(3);
  expect(JSON.stringify(log.mock.calls)).not.toContain("test-token");
  log.mockRestore();
});

test("a missing token sends nothing", async () => {
  const send = vi.fn();
  await expect(dispatch(MONDAY, {}, send, noWait)).rejects.toThrow("not set");
  expect(send).not.toHaveBeenCalled();
});
