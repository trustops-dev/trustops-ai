import { expect, test } from "@playwright/test";

/**
 * Full-path check: request -> application -> trace -> database -> dashboard, with no
 * manual database insertion.
 *
 * This spec targets a REAL stack, not the stub. It cannot run yet because the pieces it
 * depends on do not exist in the repository: apps/api has no routes, the reference
 * applications have no runnable request entry point, and there is no database service.
 * It skips itself rather than passing against fixtures, so a green run always means a
 * real run. Remove the skip when S2-02's live API lands.
 *
 * To run it once the stack exists:
 *   1. Start the stack and the dashboard with TRUSTOPS_API_URL pointing at the live API.
 *   2. Send one procurement request and one RAG request through the reference
 *      applications (the apps owner defines the command; do not insert rows by hand).
 *   3. TRUSTOPS_LIVE_API_URL=<api> TRUSTOPS_LIVE_EMAIL=<email> TRUSTOPS_LIVE_PASSWORD=<password> \
 *      TRUSTOPS_DASHBOARD_URL=<dashboard> pnpm exec playwright test -c playwright.live.config.ts
 */

const LIVE = process.env.TRUSTOPS_LIVE_API_URL;
const EMAIL = process.env.TRUSTOPS_LIVE_EMAIL ?? "";
const PASSWORD = process.env.TRUSTOPS_LIVE_PASSWORD ?? "";

test.skip(!LIVE, "TRUSTOPS_LIVE_API_URL is not set: no live API exists yet, so the full path cannot be exercised.");

const APPLICATIONS = [
  { applicationId: "procurement-agent", firstEvent: "Agent state" },
  { applicationId: "enterprise-rag", firstEvent: "Retrieval" },
];

for (const { applicationId, firstEvent } of APPLICATIONS) {
  test(`a live ${applicationId} request reaches the dashboard and opens as ordered events`, async ({ page }) => {
    await page.goto("/login");
    await page.getByLabel("Email").fill(EMAIL);
    await page.getByLabel("Password").fill(PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/traces$/);

    await page.goto(`/traces?application=${applicationId}`);
    const liveRow = page
      .getByRole("table")
      .locator("tbody tr")
      .filter({ hasText: "Live runtime" })
      .first();
    await expect(liveRow, "a trace produced by a real run must be listed").toBeVisible();

    await liveRow.getByRole("link").click();
    const events = page.getByRole("list", { name: "Trace events in order" }).locator("> li");
    await expect(events.first().locator(".timeline__title")).toHaveText(firstEvent);

    const sequences = (await events.locator(".timeline__sequence").allTextContents()).map(Number);
    expect(sequences).toEqual([...sequences].sort((a, b) => a - b));
  });
}
