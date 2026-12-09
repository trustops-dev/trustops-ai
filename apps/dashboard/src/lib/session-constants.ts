/**
 * Session constants shared by the route guard (proxy.ts, edge-safe) and the
 * server-side session helpers. Keep this file free of `next/headers` imports.
 */

export const SESSION_COOKIE = "trustops_session";

/** Paths a signed-out visitor may open. Everything else requires a session. */
export const PUBLIC_PATHS = ["/login", "/auth/expire"] as const;

export const DEFAULT_LANDING_PATH = "/traces";

const MAX_DESTINATION_LENGTH = 2048;

/** A stand-in origin used only to normalise a candidate the way a browser would. */
const PLACEHOLDER_ORIGIN = "http://internal.invalid";

/**
 * Printable ASCII with no space. Every legitimate destination the dashboard builds is
 * percent-encoded, so raw whitespace, control characters and non-ASCII never occur. Browsers
 * delete tabs and newlines inside a URL, so "/<TAB>/host" would otherwise become "//host".
 */
const SAFE_CHARACTERS = /^[\x21-\x7e]+$/;

/** A "%" that is not followed by two hex digits is a malformed escape. */
const MALFORMED_PERCENT_ESCAPE = /%(?![0-9a-fA-F]{2})/;

const isAuthPath = (pathname: string): boolean =>
  pathname === "/login" || pathname.startsWith("/login/") || pathname === "/auth" || pathname.startsWith("/auth/");

/**
 * Validate a post-login destination and return a safe internal path, or the landing page.
 *
 * Accepted: an internal path, optionally with a query, for example "/traces?page=2".
 * Rejected: absolute URLs, scheme-relative "//host", backslash forms, whitespace and control
 * characters, malformed percent escapes, over-long values, the sign-in and auth routes, and any
 * path that normalises to "//" (for example "/..//host" or "/%2e%2e//host").
 *
 * The result is the normalised pathname plus query, with any fragment dropped, so what the
 * caller navigates to is exactly what was validated.
 */
export const safeNextPath = (candidate: string | null | undefined): string => {
  if (typeof candidate !== "string") return DEFAULT_LANDING_PATH;
  if (candidate.length === 0 || candidate.length > MAX_DESTINATION_LENGTH) return DEFAULT_LANDING_PATH;
  if (!SAFE_CHARACTERS.test(candidate) || candidate.includes("\\")) return DEFAULT_LANDING_PATH;
  if (!candidate.startsWith("/") || candidate.startsWith("//")) return DEFAULT_LANDING_PATH;
  if (MALFORMED_PERCENT_ESCAPE.test(candidate)) return DEFAULT_LANDING_PATH;

  let parsed: URL;
  try {
    parsed = new URL(candidate, PLACEHOLDER_ORIGIN);
  } catch {
    return DEFAULT_LANDING_PATH;
  }

  if (parsed.origin !== PLACEHOLDER_ORIGIN) return DEFAULT_LANDING_PATH;
  // Dot segments can collapse a path into "//host", which a browser reads as another site.
  if (parsed.pathname.startsWith("//")) return DEFAULT_LANDING_PATH;
  if (isAuthPath(parsed.pathname)) return DEFAULT_LANDING_PATH;

  return `${parsed.pathname}${parsed.search}`;
};
