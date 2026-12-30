import { expect, type Page } from "@playwright/test";

/** Synthetic credentials understood by tests/e2e/support/stub-api.mjs. Not a real account. */
export const STUB_EMAIL = "engineer@trustops.test";
export const STUB_PASSWORD = "e2e-password-not-a-secret";

const STUB_API_URL = "http://127.0.0.1:4010";

export const resetStub = async (): Promise<void> => {
  const response = await fetch(`${STUB_API_URL}/__test__/reset`, { method: "POST" });
  expect(response.ok).toBe(true);
};

export const expireAllSessions = async (): Promise<void> => {
  const response = await fetch(`${STUB_API_URL}/__test__/expire`, { method: "POST" });
  expect(response.ok).toBe(true);
};

export const setStubMode = async (mode: {
  listMode?: string;
  detailMode?: string;
  /** For detailMode "truncate-tail": how many trailing events never arrived. */
  tailMissing?: number;
  /** For detailMode "truncate-tail": what the API records about the expected events. */
  tailInfo?: "count" | "list" | "both" | "none";
}): Promise<void> => {
  const response = await fetch(`${STUB_API_URL}/__test__/mode`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(mode),
  });
  expect(response.ok).toBe(true);
};

export const signIn = async (page: Page, destination = "/traces"): Promise<void> => {
  await page.goto(`/login?next=${encodeURIComponent(destination)}`);
  await page.getByLabel("Email").fill(STUB_EMAIL);
  await page.getByLabel("Password").fill(STUB_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
};

/** The app's own alerts. Next.js adds a second, empty role="alert" live region for route announcements. */
export const appAlert = (page: Page) => page.locator('[role="alert"]:not(#__next-route-announcer__)');
