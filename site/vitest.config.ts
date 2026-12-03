import { defineConfig } from "vitest/config";

// Site unit tests (TRD §15.1). End-to-end tests live in tests/e2e/ and run under Playwright.
// Coverage thresholds (TRD §15.5) are added in T-M0-04.
export default defineConfig({
  test: {
    environment: "node",
    // Typed ESLint linting (projectService) takes a few seconds to start.
    testTimeout: 30_000,
    include: ["tests/**/*.test.ts"],
    exclude: ["tests/e2e/**", "node_modules/**", "dist/**"],
    coverage: {
      provider: "v8",
      include: ["src/**"],
      reportsDirectory: "coverage",
    },
  },
});
