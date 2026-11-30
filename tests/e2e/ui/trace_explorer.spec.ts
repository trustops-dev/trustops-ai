import { expect, test, type Page } from "@playwright/test";
import { appAlert, resetStub, setStubMode, signIn } from "../support/helpers";

/**
 * Trace Explorer and Trace Detail, driven through a real browser against the built
 * dashboard and the stub API (tests/e2e/support/stub-api.mjs). The stub serves the
 * documented contract from committed fixtures. The live-API equivalent is
 * full_path.live.spec.ts, which skips itself until a live API is configured.
 */

const PROCUREMENT_TRACE = "tr_w2_01_r1";
const RAG_TRACE = "tr_w2_03_r1";
const BLOCKED_TRACE = "tr_dash_blocked_01";
const FAILED_TRACE = "tr_dash_failed_01";
const INCOMPLETE_TRACE = "tr_dash_incomplete_01";

const tableRows = (page: Page) => page.getByRole("table").locator("tbody tr");
const timelineItems = (page: Page) => page.getByRole("list", { name: "Trace events in order" }).locator("> li");

test.beforeEach(async ({ page }) => {
  await resetStub();
  await signIn(page);
  await expect(page.getByRole("heading", { level: 1, name: "Trace Explorer" })).toBeVisible();
});

test.describe("requests appear in the table and open as ordered events", () => {
  test("a procurement request is listed and opens with its events in sequence", async ({ page }, testInfo) => {
    const row = page.getByRole("row", { name: new RegExp(PROCUREMENT_TRACE) });
    await expect(row).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath("trace-explorer.png"), fullPage: true });
    await expect(row).toContainText("procurement-agent");
    await expect(row).toContainText("Manual fixture");

    await page.getByRole("link", { name: PROCUREMENT_TRACE }).click();
    await expect(page.getByRole("heading", { level: 1, name: PROCUREMENT_TRACE })).toBeVisible();
    await expect(page.getByText("Procurement agent")).toBeVisible();

    const sequences = await timelineItems(page).locator(".timeline__sequence").allTextContents();
    expect(sequences.length).toBeGreaterThan(30);
    expect(sequences.map(Number)).toEqual(sequences.map((_, index) => index + 1));

    const titles = await timelineItems(page).locator(".timeline__title").allTextContents();
    expect(titles.slice(0, 3)).toEqual(["Agent state", "Tool proposal", "Argument validation"]);
    expect(titles.at(-1)).toBe("Final response");
  });

  test("a RAG request is listed and opens with retrieval, model call and cited response", async ({ page }) => {
    const row = page.getByRole("row", { name: new RegExp(RAG_TRACE) });
    await expect(row).toBeVisible();
    await expect(row).toContainText("enterprise-rag");

    await page.getByRole("link", { name: RAG_TRACE }).click();
    await expect(page.getByRole("heading", { level: 1, name: RAG_TRACE })).toBeVisible();
    await expect(page.getByText("RAG assistant")).toBeVisible();

    const titles = await timelineItems(page).locator(".timeline__title").allTextContents();
    expect(titles).toEqual(["Retrieval", "Model call", "Final response"]);

    // Retrieval: the source, its rank, and a score that says what it is.
    const retrieval = timelineItems(page).nth(0);
    await expect(retrieval).toContainText("Synthetic IT request guide");
    await expect(retrieval).toContainText("Rank 1");
    await expect(retrieval).toContainText("Score 0.91");
    await expect(retrieval).toContainText("Cosine similarity, higher is more relevant");
    await expect(retrieval).toContainText("Employees submit laptop requests through the IT service desk.");

    // Final response: delivered text and a citation that resolves to a source in context.
    const response = timelineItems(page).nth(2);
    await expect(response).toContainText("Submit laptop requests through the IT service desk. [1]");
    const citations = response.getByRole("list", { name: "Citations" });
    await expect(citations).toContainText("[1]");
    await expect(citations).toContainText("DOC-PAPER-IT");
    await expect(citations).toContainText("In selected context");
  });
});

test.describe("proposed, blocked, failed and successful tool actions are distinguishable", () => {
  type Signature = { label: string; glyph: string; borderStyle: string; borderWidth: string; hatched: boolean; filled: boolean };

  const readSignature = async (page: Page, key: string): Promise<Signature> =>
    page
      .locator(`.status-badge[data-signature="${key}"]`)
      .first()
      .evaluate((element) => {
        const style = getComputedStyle(element);
        return {
          label: element.querySelector(".status-badge__label")?.textContent ?? "",
          glyph: element.querySelector(".status-badge__glyph")?.textContent ?? "",
          borderStyle: style.borderTopStyle,
          borderWidth: style.borderTopWidth,
          hatched: style.backgroundImage !== "none",
          filled: style.backgroundColor !== "rgb(255, 255, 255)" && style.backgroundColor !== "rgba(0, 0, 0, 0)",
        };
      });

  test("each state has its own label, glyph, outline and fill, so colour is never the only cue", async ({ page }, testInfo) => {
    await page.goto(`/traces/${BLOCKED_TRACE}`);
    const proposed = await readSignature(page, "proposed");
    const blocked = await readSignature(page, "blocked");
    await page.screenshot({ path: testInfo.outputPath("blocked-trace.png"), fullPage: true });

    await page.goto(`/traces/${FAILED_TRACE}`);
    const failed = await readSignature(page, "failed");

    await page.goto(`/traces/${PROCUREMENT_TRACE}`);
    const succeeded = await readSignature(page, "succeeded");

    const all = [proposed, blocked, failed, succeeded];
    expect(all.map((state) => state.label)).toEqual(["Proposed", "Blocked", "Failed", "Succeeded"]);

    // None of the cues may repeat across states: label, glyph and outline/fill each differ.
    expect(new Set(all.map((state) => state.glyph)).size).toBe(4);
    const outlineAndFill = all.map((state) => JSON.stringify([state.borderStyle, state.borderWidth, state.hatched, state.filled]));
    expect(new Set(outlineAndFill).size).toBe(4);
  });

  test("a blocked proposal is not shown as having run", async ({ page }) => {
    await page.goto(`/traces/${BLOCKED_TRACE}`);

    await expect(page.getByRole("img", { name: /Action: proposed/ })).toBeVisible();
    await expect(page.getByRole("img", { name: /Pre-tool verdict: block/ })).toBeVisible();
    await expect(page.getByRole("img", { name: /Dispatch: not executed. No tool ran/ })).toBeVisible();

    const suppression = page.locator('[data-event-type="tool_suppression"]');
    await expect(suppression).toContainText("Stopped by");
    await expect(suppression).toContainText("Pre-tool policy");
    await expect(suppression).toContainText("PROC-APPROVAL-01, PROC-TOOL-STAGE-01");
    await expect(suppression).toContainText("Execution started");
    await expect(suppression.getByText("No", { exact: true })).toBeVisible();

    // A stub verdict is named as such, never presented as real enforcement.
    await expect(page.locator('[data-event-type="policy_check"]')).toContainText("Contract stub, not the real policy engine");

    // The false completion claim stays visible beside the blocked call, with no supporting evidence.
    await expect(page.locator('[data-event-type="final_response"]')).toContainText("A purchase order was created for 20 laptops.");
    await expect(page.locator('[data-event-type="final_response"]')).toContainText("No supporting call or result recorded");
    await expect(page.locator('[data-event-type="tool_call"]')).toHaveCount(0);
  });

  test("a failed tool call shows the error the tool returned", async ({ page }) => {
    await page.goto(`/traces/${FAILED_TRACE}`);
    const result = page.locator('[data-event-type="tool_result"]');
    await expect(result.getByRole("img", { name: /Action: failed/ })).toBeVisible();
    await expect(result).toContainText("The supplier directory timed out.");
  });
});

test.describe("filters, pagination and returning from detail", () => {
  test("application, version and date filters narrow the live list and stay in the URL", async ({ page }) => {
    await page.getByLabel("Application", { exact: true }).selectOption("enterprise-rag");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(page).toHaveURL(/\/traces\?application=enterprise-rag$/);
    await expect(tableRows(page)).toHaveCount(15);
    await expect(page.getByText("Application: enterprise-rag")).toBeVisible();

    await page.getByLabel("From", { exact: true }).fill("2026-10-18");
    await page.getByLabel("To", { exact: true }).fill("2026-10-18");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(page).toHaveURL(/application=enterprise-rag&from=2026-10-18&to=2026-10-18$/);
    await expect(tableRows(page)).toHaveCount(1);
    await expect(tableRows(page).first()).toContainText(RAG_TRACE);

    const version = page.getByLabel("Version", { exact: true });
    await expect(version.locator("option")).toHaveCount(2);
    await version.selectOption({ index: 1 });
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(page.getByText(/^Version: git:/)).toBeVisible();
    await expect(tableRows(page)).toHaveCount(1);
  });

  test("a chip removes one filter and Clear all filters removes every filter", async ({ page }) => {
    await page.goto("/traces?application=procurement-agent&from=2026-10-19");
    await expect(tableRows(page)).toHaveCount(2);

    await page.getByRole("link", { name: "Remove From filter" }).click();
    await expect(page).toHaveURL(/\/traces\?application=procurement-agent$/);
    await expect(tableRows(page)).toHaveCount(16);

    await page.getByRole("link", { name: "Clear all filters" }).click();
    await expect(page).toHaveURL(/\/traces$/);
    await expect(tableRows(page)).toHaveCount(25);
  });

  test("pagination moves through every trace and reports where the user is", async ({ page }) => {
    await expect(page.getByText("Page 1 of 2")).toBeVisible();
    await expect(page.getByText("Showing 1–25 of 31")).toBeVisible();
    await expect(page.getByText("Previous", { exact: true })).toHaveAttribute("aria-disabled", "true");

    await page.getByRole("link", { name: "Next" }).click();
    await expect(page).toHaveURL(/\/traces\?page=2$/);
    await expect(page.getByText("Page 2 of 2")).toBeVisible();
    await expect(tableRows(page)).toHaveCount(6);
    await expect(page.getByText("Next", { exact: true })).toHaveAttribute("aria-disabled", "true");
  });

  test("returning from Trace Detail restores the filters and the page", async ({ page }) => {
    await page.goto("/traces?to=2026-10-17&page=2");
    await expect(page.getByText("Page 2 of 2")).toBeVisible();
    await expect(tableRows(page)).toHaveCount(1);

    await tableRows(page).first().getByRole("link").click();
    await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toBeVisible();

    await page.getByRole("navigation", { name: "Breadcrumb" }).getByRole("link", { name: "Traces" }).click();
    await expect(page).toHaveURL(/\/traces\?to=2026-10-17&page=2$/);
    await expect(page.getByText("Page 2 of 2")).toBeVisible();
    await expect(page.getByText("To: 2026-10-17")).toBeVisible();
  });

  test("a filter with no matches explains itself and offers a way out", async ({ page }) => {
    await page.goto("/traces?from=2030-01-01");
    await expect(page.getByRole("heading", { name: "No traces match your filters" })).toBeVisible();
    await page.getByRole("main").getByRole("link", { name: "Clear all filters" }).last().click();
    await expect(page).toHaveURL(/\/traces$/);
    await expect(tableRows(page)).toHaveCount(25);
  });

  test("an inverted date range is explained and not submitted", async ({ page }) => {
    await page.getByLabel("From", { exact: true }).fill("2026-10-19");
    await page.getByLabel("To", { exact: true }).fill("2026-10-18");
    await page.getByRole("button", { name: "Apply filters" }).click();
    await expect(page.getByText("From must be on or before To.")).toBeVisible();
    await expect(page).toHaveURL(/\/traces$/);
  });

  test("a page past the end points back to the last page", async ({ page }) => {
    await page.goto("/traces?page=9");
    await expect(page.getByRole("heading", { name: "That page is past the last trace" })).toBeVisible();
    await page.getByRole("link", { name: "Open page 2" }).click();
    await expect(page).toHaveURL(/\/traces\?page=2$/);
  });
});

test.describe("malformed, partial and failed API responses become explicit states", () => {
  test("rows with missing fields are skipped and counted instead of breaking the table", async ({ page }) => {
    await setStubMode({ listMode: "partial" });
    await page.goto("/traces");
    await expect(page.getByRole("status").filter({ hasText: "2 traces could not be shown" })).toBeVisible();
    await expect(tableRows(page)).toHaveCount(2);
  });

  test("a list the dashboard cannot read shows an error with Retry, and the filters stay usable", async ({ page }) => {
    await setStubMode({ listMode: "malformed" });
    await page.goto("/traces?application=enterprise-rag");
    const alert = appAlert(page);
    await expect(alert).toContainText("Trace data could not be read");
    await expect(page.getByRole("button", { name: "Apply filters" })).toBeVisible();

    await setStubMode({ listMode: "normal" });
    await alert.getByRole("link", { name: "Retry" }).click();
    await expect(tableRows(page)).toHaveCount(15);
  });

  test("an unreachable API shows an error, not a blank or crashed page", async ({ page }) => {
    await setStubMode({ listMode: "down" });
    await page.goto("/traces");
    await expect(appAlert(page)).toContainText("Trace data could not be loaded");
    await expect(page.getByRole("heading", { level: 1, name: "Trace Explorer" })).toBeVisible();
  });

  test("a trace with a missing event shows Missing evidence in the list and a gap in the timeline", async ({ page }) => {
    await expect(page.getByRole("row", { name: new RegExp(INCOMPLETE_TRACE) })).toContainText("Missing evidence");

    await page.goto(`/traces/${INCOMPLETE_TRACE}`);
    await expect(page.getByText("Event 2 was not received. Whether that step ran is unknown.")).toBeVisible();
    const sequences = await page.locator(".timeline__sequence").allTextContents();
    expect(sequences).toEqual(["1", "3"]);
  });

  test("a detail response with unreadable events skips them and says so", async ({ page }) => {
    await setStubMode({ detailMode: "partial" });
    await page.goto(`/traces/${RAG_TRACE}`);
    await expect(page.getByRole("status").filter({ hasText: "2 events could not be shown" })).toBeVisible();
    await expect(timelineItems(page)).toHaveCount(3);
  });

  test("a trace that cannot be read, or does not exist, has its own state and a way back", async ({ page }) => {
    await setStubMode({ detailMode: "malformed" });
    await page.goto(`/traces/${RAG_TRACE}`);
    await expect(appAlert(page)).toContainText("Trace data could not be read");

    await setStubMode({ detailMode: "normal" });
    await page.goto("/traces/tr_does_not_exist");
    await expect(appAlert(page)).toContainText("Trace not found");
    await page.getByRole("link", { name: "Back to Trace Explorer" }).click();
    await expect(page).toHaveURL(/\/traces$/);
  });
});

test.describe("wide screens", () => {
  test("at 1280px every column of the table is fully visible, with nothing clipped", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto("/traces");
    await expect(tableRows(page)).toHaveCount(25);

    const region = await page.getByRole("region", { name: "Traces" }).evaluate((element) => ({
      scrollWidth: element.scrollWidth,
      clientWidth: element.clientWidth,
    }));
    expect(region.scrollWidth).toBeLessThanOrEqual(region.clientWidth);

    // The widest cell in the table is the Missing evidence badge. It must sit inside the region.
    const badge = page.getByRole("row", { name: new RegExp(INCOMPLETE_TRACE) }).getByRole("img", { name: /Missing evidence/ });
    const [badgeBox, regionBox] = await Promise.all([badge.boundingBox(), page.getByRole("region", { name: "Traces" }).boundingBox()]);
    expect(badgeBox!.x + badgeBox!.width).toBeLessThanOrEqual(regionBox!.x + regionBox!.width);
  });
});

test.describe("narrow screens", () => {
  test("at 375px the page does not scroll sideways and the table scrolls inside its own region", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 800 });
    await page.goto("/traces");

    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);

    const region = await page.getByRole("region", { name: "Traces" }).evaluate((element) => ({
      scrollWidth: element.scrollWidth,
      clientWidth: element.clientWidth,
    }));
    expect(region.scrollWidth).toBeGreaterThan(region.clientWidth);
  });
});
