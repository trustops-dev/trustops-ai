import { NextResponse, type NextRequest } from "next/server";
import { SESSION_COOKIE, safeNextPath } from "../../../lib/session-constants";

/**
 * The API rejected the session token. A server component cannot clear a cookie,
 * so it redirects here: the stale cookie is removed and the user returns to
 * sign-in with the page they were on remembered.
 */
export const GET = (request: NextRequest) => {
  const destination = new URL("/login", request.url);
  destination.searchParams.set("reason", "expired");
  destination.searchParams.set("next", safeNextPath(request.nextUrl.searchParams.get("next")));

  const response = NextResponse.redirect(destination);
  response.cookies.delete(SESSION_COOKIE);
  return response;
};
