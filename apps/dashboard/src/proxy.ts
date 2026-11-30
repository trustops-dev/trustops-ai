import { NextResponse, type NextRequest } from "next/server";
import { DEFAULT_LANDING_PATH, PUBLIC_PATHS, SESSION_COOKIE } from "./lib/session-constants";

/**
 * Route guard. A signed-out visitor is sent to /login and returns to the page
 * they asked for after signing in. A signed-in visitor skips the login form.
 *
 * This checks that a session cookie exists, not that its token is still valid:
 * the API is the authority. When the API answers 401, the page redirects to
 * /auth/expire, which clears the cookie and returns the user to sign-in.
 */
export const proxy = (request: NextRequest) => {
  const { pathname, search } = request.nextUrl;
  const hasSession = Boolean(request.cookies.get(SESSION_COOKIE)?.value);
  const isPublic = PUBLIC_PATHS.some((path) => pathname === path);

  if (!hasSession && !isPublic) {
    const login = new URL("/login", request.url);
    login.searchParams.set("next", `${pathname}${search}`);
    return NextResponse.redirect(login);
  }

  if (hasSession && pathname === "/login") {
    return NextResponse.redirect(new URL(DEFAULT_LANDING_PATH, request.url));
  }

  return NextResponse.next();
};

export const config = {
  // Skip Next.js internals and static files so styles and scripts load while signed out.
  matcher: ["/((?!_next/static|_next/image|favicon.ico|.*\\.[a-zA-Z0-9]+$).*)"],
};
