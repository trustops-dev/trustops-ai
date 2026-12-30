import { defineConfig, devices } from "@playwright/test";

/**
 * Browser tests for the dashboard. They run against the built dashboard (`pnpm build`
 * first) and the stub API in tests/e2e/support/stub-api.mjs, which serves the documented
 * contract from committed fixtures. Specs named *.live.spec.ts target a real API instead
 * and skip themselves unless TRUSTOPS_LIVE_API_URL is set.
 */

const DASHBOARD_PORT = 3100;
const STUB_API_PORT = 4010;

export const DASHBOARD_URL = `http://127.0.0.1:${DASHBOARD_PORT}`;
export const STUB_API_URL = `http://127.0.0.1:${STUB_API_PORT}`;

const isCi = Boolean(process.env.CI);

export default defineConfig({
  testDir: "tests/e2e/ui",
  testIgnore: "**/*.live.spec.ts",
  fullyParallel: false,
  workers: 1,
  forbidOnly: isCi,
  retries: isCi ? 1 : 0,
  reporter: isCi ? [["github"], ["html", { open: "never" }]] : [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: DASHBOARD_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: process.env.TRUSTOPS_RECORD_VIDEO ? "on" : "off",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "node tests/e2e/support/stub-api.mjs",
      url: `${STUB_API_URL}/healthz`,
      env: { PORT: String(STUB_API_PORT) },
      reuseExistingServer: !isCi,
      timeout: 30_000,
    },
    {
      command: `pnpm --filter @trustops/dashboard exec next start --hostname 127.0.0.1 --port ${DASHBOARD_PORT}`,
      url: `${DASHBOARD_URL}/login`,
      env: {
        TRUSTOPS_API_URL: STUB_API_URL,
        // The test server is plain HTTP, so the session cookie cannot be Secure here.
        TRUSTOPS_SESSION_COOKIE_SECURE: "false",
      },
      reuseExistingServer: !isCi,
      timeout: 120_000,
    },
  ],
});
