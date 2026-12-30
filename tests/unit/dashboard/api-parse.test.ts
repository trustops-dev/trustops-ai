import { describe, expect, test } from "vitest";
import { MalformedResponseError } from "../../../apps/dashboard/src/lib/api/errors";
import {
  parseApplications,
  parseTraceDetail,
  parseTraceList,
  parseTraceSummary,
} from "../../../apps/dashboard/src/lib/api/parse";

const validRow = {
  trace_id: "tr_1",
  application_id: "enterprise-rag",
  application_type: "rag",
  started_at: "2026-10-18T11:30:00.000Z",
  execution_status: "COMPLETED",
};

describe("parseTraceList", () => {
  test("turns a valid page into rows and keeps the served counts", () => {
    const page = parseTraceList({ items: [validRow], page: 2, page_size: 25, total: 31 });
    expect(page).toMatchObject({ page: 2, pageSize: 25, total: 31, skippedRows: 0 });
    expect(page.rows[0]).toMatchObject({ traceId: "tr_1", applicationType: "rag" });
  });

  test("optional fields that are absent become null, never zero or a made-up value", () => {
    const [row] = parseTraceList({ items: [validRow], total: 1 }).rows;
    expect(row).toMatchObject({
      applicationVersion: null,
      totalLatencyMs: null,
      eventCount: null,
      evidenceCompleteness: null,
      applicationOutcome: null,
      ingestionMode: null,
    });
  });

  test("skips and counts rows that are missing required fields", () => {
    const page = parseTraceList({ items: [validRow, { trace_id: "x" }, "garbage", null, { ...validRow, application_type: "other" }] });
    expect(page.rows).toHaveLength(1);
    expect(page.skippedRows).toBe(4);
  });

  test("rejects a body that is not the list contract", () => {
    expect(() => parseTraceList({ rows: [] })).toThrow(MalformedResponseError);
    expect(() => parseTraceList(null)).toThrow(MalformedResponseError);
    expect(() => parseTraceList([])).toThrow(MalformedResponseError);
    expect(() => parseTraceList("<html>")).toThrow(MalformedResponseError);
  });

  test("ignores out-of-range paging values rather than trusting them", () => {
    const page = parseTraceList({ items: [validRow], page: 0, page_size: -5, total: -1 });
    expect(page.page).toBe(1);
    expect(page.pageSize).toBeGreaterThanOrEqual(1);
    expect(page.total).toBe(1);
  });

  test("does not accept an unknown completeness value", () => {
    expect(parseTraceSummary({ ...validRow, evidence_completeness: "MOSTLY" })?.evidenceCompleteness).toBeNull();
  });
});

describe("parseTraceDetail", () => {
  const event = (sequence: number, extra: Record<string, unknown> = {}) => ({
    event_id: `e${sequence}`,
    sequence_number: sequence,
    event_type: "retrieval",
    ...extra,
  });

  test("orders events by sequence number even when served out of order", () => {
    const detail = parseTraceDetail({ ...validRow, events: [event(3), event(1), event(2)] });
    expect(detail.events.map((item) => item.sequenceNumber)).toEqual([1, 2, 3]);
  });

  test("skips and counts events that cannot be read", () => {
    const detail = parseTraceDetail({
      ...validRow,
      events: [event(1), { event_id: "x" }, event(0), event(2, { event_type: "" }), "nope"],
    });
    expect(detail.events).toHaveLength(1);
    expect(detail.skippedEvents).toBe(4);
  });

  test("keeps event attributes and defaults a missing attributes object to empty", () => {
    const detail = parseTraceDetail({ ...validRow, events: [event(1, { attributes: { a: 1 } }), event(2)] });
    expect(detail.events[0].attributes).toEqual({ a: 1 });
    expect(detail.events[1].attributes).toEqual({});
  });

  test("rejects a detail body without a header or an events list", () => {
    expect(() => parseTraceDetail({ trace_id: "tr_1" })).toThrow(MalformedResponseError);
    expect(() => parseTraceDetail({ ...validRow })).toThrow(MalformedResponseError);
    expect(() => parseTraceDetail(undefined)).toThrow(MalformedResponseError);
  });
});

describe("parseApplications", () => {
  test("reads applications with their versions and skips unreadable entries", () => {
    const options = parseApplications({
      items: [{ application_id: "a", versions: ["v1", 7, ""] }, { display_name: "no id" }, "x"],
    });
    expect(options).toEqual([{ applicationId: "a", applicationType: null, displayName: "a", versions: ["v1"] }]);
  });

  test("rejects a body that is not a list", () => {
    expect(() => parseApplications({ applications: [] })).toThrow(MalformedResponseError);
  });
});

describe("parseTraceDetail: what the API recorded about expected events", () => {
  const header = {
    trace_id: "tr_1",
    application_id: "enterprise-rag",
    application_type: "rag",
    started_at: "2026-10-18T11:30:00.000Z",
    execution_status: "COMPLETED",
  };
  const event = (sequence: number) => ({ event_id: `e${sequence}`, sequence_number: sequence, event_type: "retrieval" });

  test("keeps the expected count as served, and does not derive it from the events received", () => {
    expect(parseTraceDetail({ ...header, event_count: 5, events: [event(1)] }).eventCount).toBe(5);
    expect(parseTraceDetail({ ...header, events: [event(1), event(2)] }).eventCount).toBeNull();
  });

  test("an absent missing_events list is unavailable (null); a served empty list is an observation", () => {
    expect(parseTraceDetail({ ...header, events: [event(1)] }).missingEvents).toBeNull();
    expect(parseTraceDetail({ ...header, events: [event(1)], missing_events: [] }).missingEvents).toEqual([]);
    expect(parseTraceDetail({ ...header, events: [event(1)], missing_events: "nope" }).missingEvents).toBeNull();
  });

  test("reads each missing event's sequence number, type and reason", () => {
    const detail = parseTraceDetail({
      ...header,
      events: [event(1)],
      missing_events: [
        { sequence_number: 2, event_type: "model_call", reason: "never emitted" },
        { event_type: "final_response" },
        { sequence_number: 0 },
        "garbage",
      ],
    });
    expect(detail.missingEvents).toEqual([
      { sequenceNumber: 2, eventType: "model_call", reason: "never emitted" },
      { sequenceNumber: null, eventType: "final_response", reason: null },
      { sequenceNumber: null, eventType: null, reason: null },
      { sequenceNumber: null, eventType: null, reason: null },
    ]);
  });
});
