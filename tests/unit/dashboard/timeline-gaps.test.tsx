import { render, screen } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { EventList } from "../../../apps/dashboard/src/features/trace-explorer/detail/event-list";
import { TraceDetailView } from "../../../apps/dashboard/src/features/trace-explorer/detail/trace-detail-view";
import {
  analyzeTimeline,
  buildTimeline,
  type ExpectedEvents,
} from "../../../apps/dashboard/src/features/trace-explorer/detail/timeline";
import type { MissingEvent, TraceDetail, TraceEvent } from "../../../apps/dashboard/src/types/traces";
import { loadFixtureDetail } from "./helpers/trace-fixtures";

/**
 * Missing events: a complete sequence, an internal gap and a trailing gap.
 *
 * Gaps between received events are found from the sequence numbers. Events missing after the
 * last one received cannot be found that way, so they come from the evidence the API records
 * about what to expect: the expected event count (TRX-03) and the list of expected events that
 * did not arrive (TRD-82).
 */

const received = (...sequences: number[]): TraceEvent[] =>
  sequences.map((sequenceNumber) => ({
    eventId: `e${sequenceNumber}`,
    parentEventId: null,
    sequenceNumber,
    eventType: "agent_state",
    timestamp: "2026-10-19T09:00:00.000Z",
    latencyMs: null,
    status: null,
    stepName: null,
    actor: null,
    attributes: {},
  }));

const missing = (sequenceNumber: number | null, eventType: string | null = null): MissingEvent => ({
  sequenceNumber,
  eventType,
  reason: null,
});

const NOTHING_KNOWN: ExpectedEvents = { count: null, missing: null };

const kinds = (events: TraceEvent[], expected: ExpectedEvents = NOTHING_KNOWN) =>
  buildTimeline(events, expected).map((item) => item.kind);

const gaps = (events: TraceEvent[], expected: ExpectedEvents = NOTHING_KNOWN) =>
  buildTimeline(events, expected).flatMap((item) => (item.kind === "gap" ? [{ from: item.from, to: item.to, types: item.eventTypes }] : []));

describe("a complete sequence", () => {
  test("has no gap and is complete when the expected count matches", () => {
    const analysis = analyzeTimeline(received(1, 2, 3), { count: 3, missing: null });
    expect(analysis.items.map((item) => item.kind)).toEqual(["event", "event", "event"]);
    expect(analysis).toMatchObject({ state: "complete", expectedCount: 3, received: 3, missingCount: 0 });
  });

  test("is complete when the API reports an empty missing list", () => {
    expect(analyzeTimeline(received(1, 2, 3), { count: null, missing: [] })).toMatchObject({ state: "complete" });
  });

  test("is complete when the count matches and the missing list is empty", () => {
    expect(analyzeTimeline(received(1, 2), { count: 2, missing: [] })).toMatchObject({ state: "complete" });
  });

  test("is not called complete when nothing records what to expect", () => {
    const analysis = analyzeTimeline(received(1, 2, 3), NOTHING_KNOWN);
    expect(analysis.state).toBe("unknown");
    expect(analysis.items.map((item) => item.kind)).toEqual(["event", "event", "event"]);
  });

  test("is not called complete while an unreadable event is outstanding", () => {
    expect(analyzeTimeline(received(1, 2), { count: 2, missing: [] }, 1).state).not.toBe("complete");
  });
});

describe("an internal gap", () => {
  test("is found from the sequence numbers alone", () => {
    expect(kinds(received(1, 3))).toEqual(["event", "gap", "event"]);
    expect(gaps(received(1, 3))).toEqual([{ from: 2, to: 2, types: undefined }]);
  });

  test("reports a leading gap and a multi-event gap", () => {
    expect(gaps(received(3, 7))).toEqual([
      { from: 1, to: 2, types: undefined },
      { from: 4, to: 6, types: undefined },
    ]);
  });

  test("makes the trace incomplete even when the expected count matches the last sequence", () => {
    const analysis = analyzeTimeline(received(1, 3), { count: 3, missing: null });
    expect(analysis.state).toBe("incomplete");
    expect(analysis.missingCount).toBe(1);
    expect(gaps(received(1, 3), { count: 3, missing: null })).toEqual([{ from: 2, to: 2, types: undefined }]);
  });

  test("names the event type when the API lists the missing event", () => {
    expect(gaps(received(1, 3), { count: null, missing: [missing(2, "model_call")] })).toEqual([
      { from: 2, to: 2, types: ["model_call"] },
    ]);
  });
});

describe("a trailing gap", () => {
  test("is found from the expected event count", () => {
    expect(kinds(received(1, 2), { count: 4, missing: null })).toEqual(["event", "event", "gap"]);
    expect(gaps(received(1, 2), { count: 4, missing: null })).toEqual([{ from: 3, to: 4, types: undefined }]);
    expect(analyzeTimeline(received(1, 2), { count: 4, missing: null })).toMatchObject({
      state: "incomplete",
      expectedCount: 4,
      received: 2,
      missingCount: 2,
    });
  });

  test("is a single event when only one is missing", () => {
    expect(gaps(received(1, 2), { count: 3, missing: null })).toEqual([{ from: 3, to: 3, types: undefined }]);
  });

  test("is found from the list of expected events that did not arrive", () => {
    expect(gaps(received(1, 2), { count: null, missing: [missing(3, "final_response")] })).toEqual([
      { from: 3, to: 3, types: ["final_response"] },
    ]);
  });

  test("a range from the list carries the event types in order", () => {
    expect(gaps(received(1, 2), { count: null, missing: [missing(4, "final_response"), missing(3, "tool_result")] })).toEqual([
      { from: 3, to: 4, types: ["tool_result", "final_response"] },
    ]);
  });

  test("the count and the list agreeing produce one gap, not two", () => {
    const expected = { count: 4, missing: [missing(3, "tool_result"), missing(4, "final_response")] };
    expect(gaps(received(1, 2), expected)).toEqual([{ from: 3, to: 4, types: ["tool_result", "final_response"] }]);
    expect(analyzeTimeline(received(1, 2), expected).missingCount).toBe(2);
  });

  test("the list reaching past the count extends the gap to cover it", () => {
    expect(gaps(received(1, 2), { count: 3, missing: [missing(4, "final_response")] })).toEqual([
      { from: 3, to: 4, types: undefined },
    ]);
  });

  test("an internal gap and a trailing gap are both shown", () => {
    expect(kinds(received(1, 3), { count: 5, missing: null })).toEqual(["event", "gap", "event", "gap"]);
    expect(gaps(received(1, 3), { count: 5, missing: null })).toEqual([
      { from: 2, to: 2, types: undefined },
      { from: 4, to: 5, types: undefined },
    ]);
    expect(analyzeTimeline(received(1, 3), { count: 5, missing: null }).missingCount).toBe(3);
  });

  test("a listed missing event with no sequence number is still shown", () => {
    const items = buildTimeline(received(1, 2), { count: null, missing: [missing(null, "final_response")] });
    expect(items.map((item) => item.kind)).toEqual(["event", "event", "unplaced"]);
    expect(items[2]).toMatchObject({ kind: "unplaced", eventTypes: ["final_response"] });
    expect(analyzeTimeline(received(1, 2), { count: null, missing: [missing(null, "final_response")] }).state).toBe("incomplete");
  });

  test("when no events were received, the expected count shows every event as missing", () => {
    expect(gaps([], { count: 3, missing: null })).toEqual([{ from: 1, to: 3, types: undefined }]);
  });

  test("an expected count lower than the last sequence received is inconsistent, not a gap", () => {
    const analysis = analyzeTimeline(received(1, 2, 3), { count: 2, missing: null });
    expect(analysis.state).toBe("inconsistent");
    expect(analysis.items.map((item) => item.kind)).toEqual(["event", "event", "event"]);
  });
});

describe("how the timeline reads", () => {
  test("a complete sequence says so and shows no gap", () => {
    const trace = loadFixtureDetail("week2-v1/01-procurement-success.json");
    render(<TraceDetailView trace={trace} filters={{ page: 1 }} />);
    expect(screen.getByText(`All ${trace.events.length} expected events were received.`)).toBeVisible();
    expect(document.querySelector(".timeline__item--gap")).toBeNull();
  });

  test("a trace whose count matches but lists no missing events reports none reported", () => {
    const trace: TraceDetail = { ...loadFixtureDetail("week2-v1/03-rag-grounded.json"), eventCount: null, missingEvents: [] };
    render(<TraceDetailView trace={trace} filters={{ page: 1 }} />);
    expect(screen.getByText("No missing events were reported.")).toBeVisible();
  });

  test("an internal gap is described and the trace is not called complete", () => {
    const trace = loadFixtureDetail("dashboard-states/incomplete-rag-missing-event.json");
    render(<TraceDetailView trace={{ ...trace, eventCount: 3 }} filters={{ page: 1 }} />);
    expect(screen.getByText("Event 2 was not received. Whether that step ran is unknown.")).toBeVisible();
    expect(screen.queryByText(/expected events were received/)).not.toBeInTheDocument();
    expect(screen.getByText("2 of 3 expected events received, in the order they happened.")).toBeVisible();
  });

  test("a trailing gap from the count is described", () => {
    const trace = { ...loadFixtureDetail("week2-v1/03-rag-grounded.json"), eventCount: 5 };
    const events = trace.events.slice(0, 2);
    render(<TraceDetailView trace={{ ...trace, events }} filters={{ page: 1 }} />);
    expect(screen.getByText("Events 3 to 5 were not received. Whether those steps ran is unknown.")).toBeVisible();
    expect(screen.getByText("2 of 5 expected events received, in the order they happened.")).toBeVisible();
    expect(screen.getByText("3 of 5 expected events were not received.")).toBeVisible();
  });

  test("a trailing gap from the list names the event types", () => {
    const trace = loadFixtureDetail("week2-v1/03-rag-grounded.json");
    const events = trace.events.slice(0, 1);
    render(
      <TraceDetailView
        trace={{ ...trace, events, eventCount: null, missingEvents: [missing(2, "model_call"), missing(3, "final_response")] }}
        filters={{ page: 1 }}
      />,
    );
    expect(
      screen.getByText("Events 2 to 3 (Model call, Final response) were not received. Whether those steps ran is unknown."),
    ).toBeVisible();
  });

  test("a single trailing event is described in the singular, with its type", () => {
    const trace = loadFixtureDetail("week2-v1/03-rag-grounded.json");
    render(
      <TraceDetailView
        trace={{ ...trace, events: trace.events.slice(0, 2), missingEvents: [missing(3, "final_response")] }}
        filters={{ page: 1 }}
      />,
    );
    expect(screen.getByText("Event 3 (Final response) was not received. Whether that step ran is unknown.")).toBeVisible();
  });

  test("when something unreadable was skipped, a gap does not claim the event was never received", () => {
    const trace = loadFixtureDetail("week2-v1/03-rag-grounded.json");
    render(
      <TraceDetailView
        trace={{ ...trace, events: [trace.events[0], trace.events[2]], skippedEvents: 1 }}
        filters={{ page: 1 }}
      />,
    );
    expect(screen.getByText("Event 2 was not received or could not be read. Whether that step ran is unknown.")).toBeVisible();
  });

  test("when the API does not say what to expect, the page says so instead of claiming completeness", () => {
    const trace: TraceDetail = { ...loadFixtureDetail("week2-v1/03-rag-grounded.json"), eventCount: null, missingEvents: null };
    render(<TraceDetailView trace={trace} filters={{ page: 1 }} />);
    expect(screen.getByText(/did not say which events to expect/)).toBeVisible();
    expect(screen.queryByText(/expected events were received/)).not.toBeInTheDocument();
    expect(screen.queryByText(/No missing events were reported/)).not.toBeInTheDocument();
  });

  test("an inconsistent count is called out and not used", () => {
    const trace = { ...loadFixtureDetail("week2-v1/03-rag-grounded.json"), eventCount: 2 };
    render(<TraceDetailView trace={trace} filters={{ page: 1 }} />);
    expect(screen.getByText(/lower than the highest event number received/)).toBeVisible();
    expect(document.querySelector(".timeline__item--gap")).toBeNull();
  });

  test("a listed event with no sequence number is shown after the last event", () => {
    render(<EventList events={received(1, 2)} expected={{ count: null, missing: [missing(null, "final_response")] }} />);
    expect(screen.getByText("Expected Final response event was not received. Whether that step ran is unknown.")).toBeVisible();
  });

  test("when no events were received but some were expected, every event is shown as missing", () => {
    const trace = loadFixtureDetail("week2-v1/03-rag-grounded.json");
    render(<TraceDetailView trace={{ ...trace, events: [], eventCount: 3 }} filters={{ page: 1 }} />);
    expect(screen.getByText("Events 1 to 3 were not received. Whether those steps ran is unknown.")).toBeVisible();
  });

  test("a trace with no events and nothing recorded about what to expect is still Missing evidence", () => {
    const trace: TraceDetail = { ...loadFixtureDetail("week2-v1/03-rag-grounded.json"), events: [], eventCount: null, missingEvents: null };
    render(<TraceDetailView trace={trace} filters={{ page: 1 }} />);
    expect(screen.getByText(/no readable events/)).toBeVisible();
  });
});
