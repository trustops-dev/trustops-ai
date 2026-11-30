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

test("the next parameter cannot send the user to another site", async ({ page }) => {
  await signIn(page, "//evil.example/steal");
  await expect(page).toHaveURL(/127\.0\.0\.1:3100\/traces$/);
});
