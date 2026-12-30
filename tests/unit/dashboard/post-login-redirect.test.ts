// @vitest-environment node
import { beforeEach, describe, expect, test, vi } from "vitest";
// The root package has no `next` dependency; the dashboard workspace does.
import { NextRequest } from "../../../apps/dashboard/node_modules/next/server";
import { GET as expireSession } from "../../../apps/dashboard/src/app/auth/expire/route";
import { signIn } from "../../../apps/dashboard/src/app/login/actions";
import { INITIAL_LOGIN_STATE } from "../../../apps/dashboard/src/app/login/validation";
import { DEFAULT_LANDING_PATH, safeNextPath } from "../../../apps/dashboard/src/lib/session-constants";

/**
 * Post-login destinations. The `next` value is attacker-controlled: it arrives in the query
 * string, in a hidden form field that anyone can edit, and in the session-expiry route. Every
 * entry point must accept a valid internal path and send anything else to the safe fallback.
 */

vi.mock("../../../apps/dashboard/src/lib/session", () => ({
  getSessionToken: vi.fn(async () => null),
  setSession: vi.fn(async () => undefined),
  clearSession: vi.fn(async () => undefined),
}));

vi.mock("../../../apps/dashboard/src/lib/api/client", () => ({
  apiBaseUrl: () => "http://api.test",
  apiRequest: vi.fn(async () => ({ access_token: "token", token_type: "bearer", expires_in: 3600 })),
}));

/** Every form that must never be followed. The comment says what each one does in a browser. */
const REJECTED: Array<[label: string, value: string]> = [
  ["absolute https URL", "https://evil.example/steal"],
  ["absolute http URL", "http://evil.example"],
  ["scheme-relative URL", "//evil.example"],
  ["triple slash", "///evil.example"],
  ["slash then backslash (browsers treat \\ as /)", "/\\evil.example"],
  ["leading backslashes", "\\\\evil.example"],
  ["single leading backslash", "\\evil.example"],
  ["tab between slashes (browsers delete the tab, leaving //)", "/\t/evil.example"],
  ["newline between slashes", "/\n/evil.example"],
  ["carriage return between slashes", "/\r/evil.example"],
  ["space between slashes", "/ /evil.example"],
  ["leading space before //", " //evil.example"],
  ["leading tab before //", "\t//evil.example"],
  ["dot segment that normalises to //", "/..//evil.example"],
  ["dot segment inside the path that normalises to //", "/traces/..//evil.example"],
  ["percent-encoded dot segments that normalise to //", "/%2e%2e//evil.example"],
  ["upper-case percent-encoded dot segments", "/traces/%2E%2E//evil.example"],
  ["embedded backslash", "/traces\\..\\evil"],
  ["javascript: URL", "javascript:alert(1)"],
  ["data: URL", "data:text/html,<script>alert(1)</script>"],
  ["no leading slash", "traces"],
  ["empty string", ""],
  ["only whitespace", "   "],
  ["NUL character", "/traces\u0000"],
  ["DEL character", "/traces\u007f"],
  ["Unicode line separator", "/traces /evil"],
  ["non-ASCII look-alike slash", "/∕evil.example"],
  ["malformed percent escape", "/traces%zz"],
  ["lone percent sign", "/traces%"],
  ["truncated percent escape", "/traces%4"],
  ["over-long value", `/traces?x=${"a".repeat(3000)}`],
  ["sign-in page (would loop)", "/login"],
  ["sign-in page with query", "/login?next=/traces"],
  ["sign-in page subpath", "/login/"],
  ["session-expiry route", "/auth/expire"],
  ["any auth route", "/auth/anything"],
];

describe("safeNextPath", () => {
  test.each(REJECTED)("rejects %s", (_label, value) => {
    expect(safeNextPath(value)).toBe(DEFAULT_LANDING_PATH);
  });

  test.each([undefined, null])("falls back for %s", (value) => {
    expect(safeNextPath(value)).toBe(DEFAULT_LANDING_PATH);
  });

  test.each([
    ["the explorer", "/traces", "/traces"],
    ["the explorer with filters and a page", "/traces?application=enterprise-rag&page=2", "/traces?application=enterprise-rag&page=2"],
    ["a trace with its back context", "/traces/tr_1?back=application%3Dx%26page%3D2", "/traces/tr_1?back=application%3Dx%26page%3D2"],
    ["the home page", "/", "/"],
    ["a destination with an external URL inside the query", "/traces?ref=https://evil.example", "/traces?ref=https://evil.example"],
    ["an encoded slash, which stays inside the path", "/%2F/evil.example", "/%2F/evil.example"],
    ["a destination with a fragment, which is dropped", "/traces#section", "/traces"],
    ["a destination with dot segments that stay internal", "/traces/./tr_1", "/traces/tr_1"],
  ])("accepts %s", (_label, value, expected) => {
    expect(safeNextPath(value)).toBe(expected);
  });

  test("never returns a value a browser could read as another site", () => {
    for (const [, value] of REJECTED) {
      const result = safeNextPath(value);
      expect(result.startsWith("/")).toBe(true);
      expect(result.startsWith("//")).toBe(false);
      expect(result).not.toContain("\\");
      // No whitespace or control characters, which browsers delete or reinterpret inside a URL.
      expect([...result].every((character) => character.charCodeAt(0) > 0x20 && character.charCodeAt(0) !== 0x7f)).toBe(true);
    }
  });
});

describe("the sign-in action", () => {
  /** Run the real action and return where it redirects, or null if it did not redirect. */
  const redirectTarget = async (next: string): Promise<string | null> => {
    const form = new FormData();
    form.set("email", "engineer@trustops.test");
    form.set("password", "a-password");
    form.set("next", next);
    try {
      await signIn(INITIAL_LOGIN_STATE, form);
      return null;
    } catch (error) {
      const digest = (error as { digest?: string }).digest ?? "";
      // Next encodes a redirect as "NEXT_REDIRECT;<type>;<url>;<status>;".
      return digest.startsWith("NEXT_REDIRECT") ? (digest.split(";")[2] ?? null) : null;
    }
  };

  beforeEach(() => vi.clearAllMocks());

  test.each(REJECTED)("a tampered hidden field with %s still lands on the explorer", async (_label, value) => {
    expect(await redirectTarget(value)).toBe(DEFAULT_LANDING_PATH);
  });

  test("a valid internal destination is followed", async () => {
    expect(await redirectTarget("/traces?application=enterprise-rag&page=2")).toBe(
      "/traces?application=enterprise-rag&page=2",
    );
  });

  test("a trace deep link is followed", async () => {
    expect(await redirectTarget("/traces/tr_w2_01_r1")).toBe("/traces/tr_w2_01_r1");
  });

  test("a missing destination lands on the explorer", async () => {
    const form = new FormData();
    form.set("email", "engineer@trustops.test");
    form.set("password", "a-password");
    let target: string | null = null;
    try {
      await signIn(INITIAL_LOGIN_STATE, form);
    } catch (error) {
      target = ((error as { digest?: string }).digest ?? "").split(";")[2] ?? null;
    }
    expect(target).toBe(DEFAULT_LANDING_PATH);
  });
});

describe("the session-expiry route", () => {
  const locationFor = (next: string | null): URL => {
    const query = next === null ? "" : `?next=${encodeURIComponent(next)}`;
    const response = expireSession(new NextRequest(`http://dashboard.test/auth/expire${query}`));
    return new URL(response.headers.get("location") ?? "");
  };

  test.each(REJECTED)("sends %s to the sign-in page with the safe fallback", (_label, value) => {
    const location = locationFor(value);
    expect(location.origin).toBe("http://dashboard.test");
    expect(location.pathname).toBe("/login");
    expect(location.searchParams.get("reason")).toBe("expired");
    expect(location.searchParams.get("next")).toBe(DEFAULT_LANDING_PATH);
  });

  test("remembers a valid internal destination", () => {
    const location = locationFor("/traces?application=enterprise-rag");
    expect(location.searchParams.get("next")).toBe("/traces?application=enterprise-rag");
  });

  test("falls back when there is no destination", () => {
    expect(locationFor(null).searchParams.get("next")).toBe(DEFAULT_LANDING_PATH);
  });

  test("clears the stale session cookie", () => {
    const response = expireSession(new NextRequest("http://dashboard.test/auth/expire?next=%2Ftraces"));
    expect(response.headers.get("set-cookie")).toMatch(/trustops_session=;/);
  });
});
