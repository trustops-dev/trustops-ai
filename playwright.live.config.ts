import { defineConfig, devices } from "@playwright/test";

/**
 * Runs only the *.live.spec.ts checks against a real, already-running stack. It starts
 * nothing: set TRUSTOPS_DASHBOARD_URL to the running dashboard. See full_path.live.spec.ts.
 */
export default defineConfig({
  testDir: "tests/e2e/ui",
  testMatch: "**/*.live.spec.ts",
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: process.env.TRUSTOPS_DASHBOARD_URL ?? "http://127.0.0.1:3000",
    trace: "retain-on-failure",
    video: "on",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
