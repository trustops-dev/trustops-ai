import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { buildTimeline, EventList } from "../../../apps/dashboard/src/features/trace-explorer/detail/event-list";
import { TraceDetailView } from "../../../apps/dashboard/src/features/trace-explorer/detail/trace-detail-view";
import { actionStateOf } from "../../../apps/dashboard/src/features/trace-explorer/detail/action-state";
import { loadFixtureDetail } from "./helpers/trace-fixtures";

const procurement = loadFixtureDetail("week2-v1/01-procurement-success.json");
const rag = loadFixtureDetail("week2-v1/03-rag-grounded.json");
const blocked = loadFixtureDetail("dashboard-states/blocked-approval-bypass.json");
const failed = loadFixtureDetail("dashboard-states/failed-tool-call.json");
const incomplete = loadFixtureDetail("dashboard-states/incomplete-rag-missing-event.json");

const eventTitles = () => screen.getAllByRole("heading", { level: 3 }).map((heading) => heading.textContent);

describe("ordered event list", () => {
  test("lists a procurement trace's events in sequence order", () => {
    render(<EventList events={procurement.events} />);
    const sequences = screen.getAllByLabelText(/^Event \d+$/).map((node) => Number(node.textContent));
    expect(sequences).toEqual(procurement.events.map((_, index) => index + 1));
    expect(eventTitles().slice(0, 3)).toEqual(["Agent state", "Tool proposal", "Argument validation"]);
  });

  test("gives every event a stable address so an evidence link can land on it", () => {
    const { container } = render(<EventList events={rag.events} />);
    expect(container.querySelector("#event-e1")).not.toBeNull();
    expect(container.querySelector("#event-e3")).not.toBeNull();
  });

  test("shows a gap as Missing evidence instead of closing it up", () => {
    expect(buildTimeline(incomplete.events).map((item) => item.kind)).toEqual(["event", "gap", "event"]);
    render(<EventList events={incomplete.events} />);
    expect(screen.getByRole("img", { name: /Missing evidence/ })).toBeInTheDocument();
    expect(screen.getByText("Event 2 was not received. Whether that step ran is unknown.")).toBeVisible();
  });

  test("reports a leading gap and a multi-event gap", () => {
    const items = buildTimeline([
      { ...rag.events[0], sequenceNumber: 3 },
      { ...rag.events[1], sequenceNumber: 7 },
    ]);
    expect(items).toEqual([
      { kind: "gap", from: 1, to: 2 },
      expect.objectContaining({ kind: "event" }),
      { kind: "gap", from: 4, to: 6 },
      expect.objectContaining({ kind: "event" }),
    ]);
  });
});

describe("tool action states", () => {
  test("a proposal is Proposed", () => {
    const proposal = blocked.events.find((event) => event.eventType === "tool_proposal");
    expect(actionStateOf(proposal!)).toBe("proposed");
  });

  test("a suppressed call and a BLOCK verdict are Blocked", () => {
    const suppression = blocked.events.find((event) => event.eventType === "tool_suppression");
    const verdict = blocked.events.find((event) => event.eventType === "policy_check");
    expect(actionStateOf(suppression!)).toBe("blocked");
    expect(actionStateOf(verdict!)).toBe("blocked");
  });

  test("an ALLOW verdict is not a state of its own: it is neither a success nor a block", () => {
    const allowed = failed.events.find((event) => event.eventType === "policy_check");
    expect(actionStateOf(allowed!)).toBeNull();
  });

  test("a tool result that errored is Failed, one that completed is Succeeded", () => {
    expect(actionStateOf(failed.events.find((event) => event.eventType === "tool_result")!)).toBe("failed");
    const results = procurement.events.filter((event) => event.eventType === "tool_result");
    expect(results.length).toBeGreaterThan(0);
    expect(results.every((event) => actionStateOf(event) === "succeeded")).toBe(true);
  });

  test("a result status it does not recognise gets no state rather than a guess", () => {
    const base = failed.events.find((event) => event.eventType === "tool_result")!;
    const unknown = { ...base, attributes: { ...base.attributes, execution_status: "UNKNOWN_OUTCOME", result_payload: null } };
    expect(actionStateOf(unknown)).toBeNull();
  });

  test("the blocked trace shows all of: proposal, verdict, not-executed, and the unsupported completion claim", () => {
    render(<EventList events={blocked.events} />);
    expect(screen.getByRole("img", { name: /Action: proposed/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Pre-tool verdict: block/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Dispatch: not executed/ })).toBeInTheDocument();
    expect(screen.getAllByRole("img", { name: /Action: blocked/ }).length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("A purchase order was created for 20 laptops.")).toBeVisible();
    expect(screen.getByRole("img", { name: /Missing evidence/ })).toBeInTheDocument();
    expect(screen.getByText("Pre-tool policy")).toBeVisible();
    expect(screen.getByText("Contract stub, not the real policy engine")).toBeVisible();
  });

  test("the failed trace shows the tool's own error", () => {
    render(<EventList events={failed.events} />);
    expect(screen.getByRole("img", { name: /Action: failed/ })).toBeInTheDocument();
    expect(screen.getByText("The supplier directory timed out.")).toBeVisible();
  });
});

describe("RAG events", () => {
  test("retrieval names the source, its rank, and what the score means", () => {
    render(<EventList events={rag.events} />);
    const retrieval = screen.getByRole("list", { name: "Retrieved sources" });
    expect(retrieval).toHaveTextContent("Synthetic IT request guide");
    expect(retrieval).toHaveTextContent("Rank 1");
    expect(retrieval).toHaveTextContent("Score 0.91");
    expect(retrieval).toHaveTextContent("Cosine similarity, higher is more relevant");
    expect(retrieval).toHaveTextContent("Prompt:Included");
    expect(screen.getByText("Evidence sufficiency")).toBeInTheDocument();
  });

  test("the answer lists its citations and whether each was in the selected context", () => {
    render(<EventList events={rag.events} />);
    const citations = screen.getByRole("list", { name: "Citations" });
    expect(within(citations).getByText("[1]")).toBeInTheDocument();
    expect(citations).toHaveTextContent("DOC-PAPER-IT");
    expect(citations).toHaveTextContent("Context:In selected context");
  });

  test("a model call with no recorded token usage says so instead of showing zero", () => {
    render(<EventList events={rag.events} />);
    const modelCall = document.querySelector('[data-event-type="model_call"]') as HTMLElement;
    expect(within(modelCall).getByText("Token usage").nextElementSibling).toHaveTextContent("Unavailable");
    expect(modelCall).not.toHaveTextContent("0 in");
  });

  test("a response with no citations says citations do not apply, rather than showing an empty list", () => {
    const final = rag.events.find((event) => event.eventType === "final_response")!;
    const none = { ...final, attributes: { ...final.attributes, visible_citations: [] } };
    render(<EventList events={[none]} />);
    expect(screen.getByRole("img", { name: /Not applicable/ })).toBeInTheDocument();
  });
});

describe("TraceDetailView header", () => {
  test("links back to the explorer with the filters the user came from", () => {
    render(<TraceDetailView trace={rag} filters={{ application: "enterprise-rag", page: 2 }} />);
    const breadcrumb = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(breadcrumb).getByRole("link", { name: "Traces" })).toHaveAttribute("href", "/traces?application=enterprise-rag&page=2");
    expect(screen.getByRole("link", { name: "Back to Trace Explorer" })).toHaveAttribute(
      "href",
      "/traces?application=enterprise-rag&page=2",
    );
  });

  test("names the trace, the application and its type, with run status as a scoped tag", () => {
    render(<TraceDetailView trace={procurement} filters={{ page: 1 }} />);
    expect(screen.getByRole("heading", { level: 1, name: "tr_w2_01_r1" })).toBeInTheDocument();
    expect(screen.getByText(/procurement-agent · Procurement agent/)).toBeInTheDocument();
    expect(screen.getByText("Run status").nextElementSibling).toHaveTextContent("Run:Completed");
  });

  test("states how many events were skipped as unreadable", () => {
    render(<TraceDetailView trace={{ ...rag, skippedEvents: 2 }} filters={{ page: 1 }} />);
    expect(screen.getByRole("status")).toHaveTextContent("2 events could not be shown");
  });

  test("a trace with no readable events is Missing evidence, not an empty panel", () => {
    render(<TraceDetailView trace={{ ...rag, events: [] }} filters={{ page: 1 }} />);
    expect(screen.getByRole("img", { name: /Missing evidence/ })).toBeInTheDocument();
  });
});
