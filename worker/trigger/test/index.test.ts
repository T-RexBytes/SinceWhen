// Tooling smoke test (T-M0-03). Cron -> dispatch mapping and edition-key tests
// arrive with the Worker itself in T-M5-01 (TRD §9.7, §15.1).
import { expect, test } from "vitest";

test("worker module loads", async () => {
  const mod: unknown = await import("../src/index");
  expect(mod).toBeTypeOf("object");
});
