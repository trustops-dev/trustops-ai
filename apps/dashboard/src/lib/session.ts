import { cookies } from "next/headers";
import { SESSION_COOKIE } from "./session-constants";

/**
 * Server-side session helpers. The access token lives in an httpOnly cookie, so
 * browser JavaScript never reads it. Server components and actions read it here
 * and attach it to API calls.
 */

const cookieShouldBeSecure = (): boolean =>
  process.env.NODE_ENV === "production" && process.env.TRUSTOPS_SESSION_COOKIE_SECURE !== "false";

export const getSessionToken = async (): Promise<string | null> => {
  const store = await cookies();
  return store.get(SESSION_COOKIE)?.value ?? null;
};

/** The cookie never outlives the token: it expires when the API says the token does. */
export const setSession = async (token: string, expiresInSeconds: number): Promise<void> => {
  const store = await cookies();
  store.set(SESSION_COOKIE, token, {
    httpOnly: true,
    sameSite: "lax",
    secure: cookieShouldBeSecure(),
    path: "/",
    maxAge: Math.max(1, Math.floor(expiresInSeconds)),
  });
};

export const clearSession = async (): Promise<void> => {
  const store = await cookies();
  store.delete(SESSION_COOKIE);
};
