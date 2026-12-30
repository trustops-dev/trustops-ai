// @vitest-environment node
// The root package has no `next` dependency; the dashboard workspace does.
import { NextRequest } from "../../../apps/dashboard/node_modules/next/server";
import { describe, expect, test } from "vitest";
import { proxy } from "../../../apps/dashboard/src/proxy";
import { SESSION_COOKIE } from "../../../apps/dashboard/src/lib/session-constants";

const request = (path: string, signedIn = false) =>
  new NextRequest(`http://dashboard.test${path}`, {
    headers: signedIn ? { cookie: `${SESSION_COOKIE}=token-value` } : {},
  });

const location = (response: Response): string | null => response.headers.get("location");

describe("route guard", () => {
  test("sends a signed-out visitor to sign-in and remembers where they were going", () => {
    const response = proxy(request("/traces?application=enterprise-rag"));
    expect(response.status).toBe(307);
    expect(location(response)).toBe("http://dashboard.test/login?next=%2Ftraces%3Fapplication%3Denterprise-rag");
  });

  test.each(["/traces", "/traces/tr_1", "/"])("protects %s", (path) => {
    expect(location(proxy(request(path)))).toContain("/login?next=");
  });

  test("lets a signed-out visitor open the sign-in page and the session-expiry route", () => {
    expect(location(proxy(request("/login")))).toBeNull();
    expect(location(proxy(request("/auth/expire?next=%2Ftraces")))).toBeNull();
  });

  test("lets a signed-in visitor through to protected pages", () => {
    const response = proxy(request("/traces", true));
    expect(location(response)).toBeNull();
    expect(response.headers.get("x-middleware-next")).toBe("1");
  });

  test("sends a signed-in visitor away from the sign-in form", () => {
    expect(location(proxy(request("/login", true)))).toBe("http://dashboard.test/traces");
  });

  test("treats an empty session cookie as signed out", () => {
    const empty = new NextRequest("http://dashboard.test/traces", { headers: { cookie: `${SESSION_COOKIE}=` } });
    expect(location(proxy(empty))).toContain("/login");
  });
});
