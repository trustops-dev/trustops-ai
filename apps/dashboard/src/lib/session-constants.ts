/**
 * Session constants shared by the route guard (proxy.ts, edge-safe) and the
 * server-side session helpers. Keep this file free of `next/headers` imports.
 */

export const SESSION_COOKIE = "trustops_session";

/** Paths a signed-out visitor may open. Everything else requires a session. */
export const PUBLIC_PATHS = ["/login", "/auth/expire"] as const;

export const DEFAULT_LANDING_PATH = "/traces";

/**
 * Accept only same-origin relative paths as a post-login destination, so the
 * `next` parameter can never become an open redirect.
 */
export const safeNextPath = (candidate: string | null | undefined): string => {
  if (!candidate) return DEFAULT_LANDING_PATH;
  if (!candidate.startsWith("/") || candidate.startsWith("//") || candidate.startsWith("/\\")) {
    return DEFAULT_LANDING_PATH;
  }
  if (candidate === "/login" || candidate.startsWith("/login?") || candidate.startsWith("/auth/")) {
    return DEFAULT_LANDING_PATH;
  }
  return candidate;
};
