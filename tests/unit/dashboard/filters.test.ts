import { describe, expect, test } from "vitest";
import {
  filtersFromBackQuery,
  hasNonCanonicalParams,
  isCalendarDate,
  parseFilters,
  serializeFilters,
  traceDetailHref,
  tracesHref,
  withoutFilter,
} from "../../../apps/dashboard/src/features/trace-explorer/filters";
import { DEFAULT_LANDING_PATH, safeNextPath } from "../../../apps/dashboard/src/lib/session-constants";

describe("parseFilters", () => {
  test("reads application, version, dates and page from the URL", () => {
    expect(
      parseFilters({ application: "enterprise-rag", version: "git:abc", from: "2026-10-01", to: "2026-10-31", page: "3" }),
    ).toEqual({ application: "enterprise-rag", version: "git:abc", from: "2026-10-01", to: "2026-10-31", page: 3 });
  });

  test("drops empty, invalid and oversized values instead of failing", () => {
    const filters = parseFilters({
      application: "   ",
      version: "x".repeat(500),
      from: "2026-02-31",
      to: "not-a-date",
      page: "-4",
    });
    expect(filters).toEqual({ application: undefined, version: undefined, from: undefined, to: undefined, page: 1 });
  });

  test("uses the first value when a parameter is repeated", () => {
    expect(parseFilters({ application: ["a", "b"], page: ["2", "9"] }).application).toBe("a");
    expect(parseFilters({ page: ["2", "9"] }).page).toBe(2);
  });

  test("swaps an inverted date range so it can still match", () => {
    expect(parseFilters({ from: "2026-10-20", to: "2026-10-10" })).toMatchObject({ from: "2026-10-10", to: "2026-10-20" });
  });

  test("accepts only real calendar dates", () => {
    expect(isCalendarDate("2026-10-18")).toBe(true);
    expect(isCalendarDate("2026-02-30")).toBe(false);
    expect(isCalendarDate("18-10-2026")).toBe(false);
  });
});

describe("serializing filters", () => {
  test("keeps page 1 and empty values out of the address", () => {
    expect(serializeFilters({ application: "enterprise-rag", page: 1 })).toBe("application=enterprise-rag");
    expect(tracesHref({ page: 1 })).toBe("/traces");
  });

  test("round-trips through the URL", () => {
    const filters = { application: "procurement-agent", version: "git:abc", from: "2026-10-01", to: "2026-10-31", page: 2 };
    expect(parseFilters(Object.fromEntries(new URLSearchParams(serializeFilters(filters))))).toEqual(filters);
  });

  test("removing the application also removes its version and returns to page 1", () => {
    const next = withoutFilter({ application: "a", version: "v", from: "2026-10-01", page: 4 }, "application");
    expect(next).toEqual({ from: "2026-10-01", page: 1 });
  });

  test("flags addresses that carry empty form fields or page=1 so they can be cleaned", () => {
    const params = { application: "a", version: "", from: "", to: "" };
    expect(hasNonCanonicalParams(params, parseFilters(params))).toBe(true);
    expect(hasNonCanonicalParams({ page: "1" }, parseFilters({ page: "1" }))).toBe(true);
    expect(hasNonCanonicalParams({ application: "a", page: "2" }, parseFilters({ application: "a", page: "2" }))).toBe(false);
  });
});

describe("returning from Trace Detail", () => {
  test("carries the list's filters in the back parameter", () => {
    const href = traceDetailHref("tr_1", { application: "enterprise-rag", to: "2026-10-17", page: 2 });
    expect(href).toBe(`/traces/tr_1?back=${encodeURIComponent("application=enterprise-rag&to=2026-10-17&page=2")}`);
  });

  test("restores exactly those filters, and nothing else", () => {
    const back = "application=enterprise-rag&to=2026-10-17&page=2&evil=1";
    expect(filtersFromBackQuery(back)).toEqual({
      application: "enterprise-rag",
      version: undefined,
      from: undefined,
      to: "2026-10-17",
      page: 2,
    });
  });

  test("a detail link with no filters has no back parameter", () => {
    expect(traceDetailHref("tr_1", { page: 1 })).toBe("/traces/tr_1");
  });

  test("encodes trace ids so they cannot break out of the path", () => {
    expect(traceDetailHref("a/b?c", { page: 1 })).toBe("/traces/a%2Fb%3Fc");
  });
});

describe("safeNextPath", () => {
  test.each([
    ["/traces?application=a", "/traces?application=a"],
    ["/traces/tr_1", "/traces/tr_1"],
    ["//evil.example", DEFAULT_LANDING_PATH],
    ["https://evil.example", DEFAULT_LANDING_PATH],
    ["/\\evil.example", DEFAULT_LANDING_PATH],
    ["/login", DEFAULT_LANDING_PATH],
    ["/auth/expire", DEFAULT_LANDING_PATH],
    ["", DEFAULT_LANDING_PATH],
    [null, DEFAULT_LANDING_PATH],
  ])("%s -> %s", (candidate, expected) => {
    expect(safeNextPath(candidate)).toBe(expected);
  });
});
