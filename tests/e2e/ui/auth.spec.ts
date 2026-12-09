import { expect, test } from "@playwright/test";
import { STUB_EMAIL, STUB_PASSWORD, appAlert, expireAllSessions, resetStub, signIn } from "../support/helpers";

test.beforeEach(async () => {
  await resetStub();
});

test("a signed-out visitor is redirected to sign-in and returns to the page they asked for", async ({ page }) => {
  await page.goto("/traces?application=enterprise-rag");

  await expect(page).toHaveURL(/\/login\?next=%2Ftraces%3Fapplication%3Denterprise-rag/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();

  await page.getByLabel("Email").fill(STUB_EMAIL);
  await page.getByLabel("Password").fill(STUB_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page).toHaveURL(/\/traces\?application=enterprise-rag$/);
  await expect(page.getByRole("heading", { level: 1, name: "Trace Explorer" })).toBeVisible();
});

test("a valid sign-in lands on the Trace Explorer", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill(STUB_EMAIL);
  await page.getByLabel("Password").fill(STUB_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();

  await expect(page).toHaveURL(/\/traces$/);
  await expect(page.getByRole("heading", { level: 1, name: "Trace Explorer" })).toBeVisible();
  await expect(page.getByRole("table")).toBeVisible();
});

test("an invalid sign-in shows one generic error and stays on the form", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill(STUB_EMAIL);
  await page.getByLabel("Password").fill("not-the-right-password");
  await page.getByRole("button", { name: "Sign in" }).click();

  const alert = appAlert(page);
  await expect(alert).toHaveText("The email or password is incorrect. Check both and try again.");
  await expect(page).toHaveURL(/\/login/);

  // An unknown email gets exactly the same message, so the form never reveals which part was wrong.
  await page.getByLabel("Email").fill("nobody@trustops.test");
  await page.getByLabel("Password").fill("whatever");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(appAlert(page)).toHaveText("The email or password is incorrect. Check both and try again.");
});

test("the login page has no registration and no forgot-password link", async ({ page }) => {
  await page.goto("/login");
  await expect(page.getByRole("link")).toHaveCount(0);
  await expect(page.getByText(/forgot|register|sign up|create account/i)).toHaveCount(0);
});

test("blank fields are explained on blur and cleared as soon as they are fixed", async ({ page }) => {
  await page.goto("/login");
  const email = page.getByLabel("Email");
  await email.focus();
  await email.blur();
  await expect(page.getByText("Enter your email address.")).toBeVisible();

  await email.fill("engineer@trustops.test");
  await expect(page.getByText("Enter your email address.")).toHaveCount(0);
});

test("an expired session returns the user to sign-in, and signing in again restores the page", async ({ page }) => {
  await signIn(page, "/traces?application=procurement-agent");
  await expect(page.getByRole("heading", { level: 1, name: "Trace Explorer" })).toBeVisible();

  await expireAllSessions();
  await page.reload();

  await expect(page).toHaveURL(/\/login\?reason=expired/);
  await expect(page.getByRole("status")).toHaveText("Your session has ended. Sign in again to continue.");

  await page.getByLabel("Email").fill(STUB_EMAIL);
  await page.getByLabel("Password").fill(STUB_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/traces\?application=procurement-agent$/);
});

test("signing out ends the session", async ({ page }) => {
  await signIn(page);
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);

  await page.goto("/traces");
  await expect(page).toHaveURL(/\/login\?next=/);
});

/**
 * Post-login destinations. The `next` value is attacker-controlled, so every rejected form must
 * end on the dashboard's own landing page and never on another site. Each entry names what it
 * would do in a browser if it were followed.
 */
const DASHBOARD_ORIGIN = "http://127.0.0.1:3100";
const LANDING_URL = `${DASHBOARD_ORIGIN}/traces`;
const LOCAL_HOSTS = ["127.0.0.1", "localhost"];

const REJECTED_DESTINATIONS: Array<[label: string, value: string]> = [
  ["scheme-relative URL", "//evil.example/steal"],
  ["absolute https URL", "https://evil.example/steal"],
  ["slash then backslash", "/\\evil.example"],
  ["tab between slashes", "/\t/evil.example"],
  ["newline between slashes", "/\n/evil.example"],
  ["dot segment that normalises to //", "/..//evil.example"],
  ["percent-encoded dot segments", "/%2e%2e//evil.example"],
  ["javascript: URL", "javascript:alert(1)"],
  ["malformed percent escape", "/traces%zz"],
];

test.describe("post-login destination", () => {
  for (const [label, value] of REJECTED_DESTINATIONS) {
    test(`a ${label} in the next parameter lands on the explorer`, async ({ page }) => {
      await signIn(page, value);
      await expect(page).toHaveURL(LANDING_URL);
      expect(new URL(page.url()).origin).toBe(DASHBOARD_ORIGIN);
    });

    test(`a ${label} posted through a tampered hidden field lands on the explorer`, async ({ page }) => {
      await page.goto("/login");
      // An attacker does not need the page's own link: the hidden field can be set to anything.
      await page.locator('input[name="next"]').evaluate((input, destination) => {
        (input as HTMLInputElement).value = destination;
      }, value);
      await page.getByLabel("Email").fill(STUB_EMAIL);
      await page.getByLabel("Password").fill(STUB_PASSWORD);
      await page.getByRole("button", { name: "Sign in" }).click();

      await expect(page).toHaveURL(LANDING_URL);
      expect(new URL(page.url()).origin).toBe(DASHBOARD_ORIGIN);
    });

    test(`the session-expiry route replaces a ${label} with the explorer`, async ({ request }) => {
      const response = await request.get(`/auth/expire?next=${encodeURIComponent(value)}`, { maxRedirects: 0 });
      expect(response.status()).toBe(307);
      const location = new URL(response.headers()["location"] ?? "");
      // Next may name the local host "localhost" or "127.0.0.1"; it must never be another site.
      expect(LOCAL_HOSTS).toContain(location.hostname);
      expect(location.port).toBe("3100");
      expect(location.pathname).toBe("/login");
      expect(location.searchParams.get("next")).toBe("/traces");
    });
  }

  test("a valid internal destination with filters is followed", async ({ page }) => {
    await signIn(page, "/traces?application=enterprise-rag&to=2026-10-19");
    await expect(page).toHaveURL(`${LANDING_URL}?application=enterprise-rag&to=2026-10-19`);
  });

  test("a valid internal trace deep link is followed", async ({ page }) => {
    await signIn(page, "/traces/tr_w2_03_r1");
    await expect(page).toHaveURL(`${LANDING_URL}/tr_w2_03_r1`);
    await expect(page.getByRole("heading", { level: 1, name: "tr_w2_03_r1" })).toBeVisible();
  });

  test("the session-expiry route remembers a valid internal destination", async ({ request }) => {
    const response = await request.get(`/auth/expire?next=${encodeURIComponent("/traces?application=enterprise-rag")}`, {
      maxRedirects: 0,
    });
    const location = new URL(response.headers()["location"] ?? "");
    expect(location.searchParams.get("reason")).toBe("expired");
    expect(location.searchParams.get("next")).toBe("/traces?application=enterprise-rag");
  });
});
