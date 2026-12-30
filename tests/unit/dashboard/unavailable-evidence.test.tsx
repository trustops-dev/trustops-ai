import { render, screen, within } from "@testing-library/react";
import { describe, expect, test } from "vitest";
import { EventDetails } from "../../../apps/dashboard/src/features/trace-explorer/detail/event-details";
import { EventList } from "../../../apps/dashboard/src/features/trace-explorer/detail/event-list";
import type { TraceEvent } from "../../../apps/dashboard/src/types/traces";

/**
 * Unavailable evidence versus an observed value.
 *
 * A value the API did not supply is Unavailable. It must never read as an affirmative result
 * ("no tool executed", "no error", "no missing facets", "0 returned"), and an observed value
 * that happens to be empty, zero or none must never read as Unavailable. Each group below pairs
 * the unavailable case with the observed counterpart, so both directions are held.
 */

const event = (eventType: string, attributes: Record<string, unknown>, sequenceNumber = 1): TraceEvent => ({
  eventId: `e${sequenceNumber}`,
  parentEventId: null,
  sequenceNumber,
  eventType,
  timestamp: "2026-10-19T09:00:00.000Z",
  latencyMs: null,
  status: null,
  stepName: null,
  actor: null,
  attributes,
});

const renderEvent = (eventType: string, attributes: Record<string, unknown>) =>
  render(<EventDetails event={event(eventType, attributes)} />);

/** The value cell beside a label, for example the "Returned" row of a retrieval. */
const valueOf = (label: string): HTMLElement => {
  // Match label cells only: a value such as "Error" can also appear as text elsewhere.
  const cell = screen.getByText(label, { selector: "dt" }).closest(".facts__row")?.querySelector("dd");
  if (!cell) throw new Error(`No row labelled "${label}"`);
  return cell as HTMLElement;
};

const isUnavailable = (cell: HTMLElement): boolean =>
  within(cell).queryByRole("img", { name: /^Unavailable/ }) !== null;

const SUPPRESSION_BASE = {
  tool_name: "create_purchase_order",
  suppression_source: "PRE_TOOL_POLICY_GATE",
  suppression_reason: "Required approval absent",
  side_effect_state: "NONE",
};

describe("tool suppression: whether a tool ran", () => {
  test("says nothing about execution when the event does not record it", () => {
    renderEvent("tool_suppression", SUPPRESSION_BASE);

    expect(screen.queryByRole("img", { name: /Dispatch: not executed/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/No tool executed/)).not.toBeInTheDocument();
    expect(isUnavailable(valueOf("Execution started"))).toBe(true);
    expect(isUnavailable(valueOf("Tool dispatched"))).toBe(true);
    expect(screen.getByText(/does not say whether the tool ran/)).toBeVisible();
  });

  test("shows Not executed only when execution is recorded as not started", () => {
    renderEvent("tool_suppression", { ...SUPPRESSION_BASE, execution_started: false, tool_dispatched: false });

    expect(screen.getByRole("img", { name: /Dispatch: not executed/ })).toBeVisible();
    expect(screen.getByText(/No tool executed/)).toBeVisible();
    expect(valueOf("Execution started")).toHaveTextContent("No");
    expect(valueOf("Tool dispatched")).toHaveTextContent("No");
  });

  test("shows Not executed when execution_started is false and dispatch is simply not recorded", () => {
    renderEvent("tool_suppression", { ...SUPPRESSION_BASE, execution_started: false });

    expect(screen.getByRole("img", { name: /Dispatch: not executed/ })).toBeVisible();
    expect(isUnavailable(valueOf("Tool dispatched"))).toBe(true);
  });

  test.each([
    ["execution started", { execution_started: true }],
    ["the tool was dispatched", { execution_started: false, tool_dispatched: true }],
  ])("does not claim Not executed when the event reports that %s", (_label, flags) => {
    renderEvent("tool_suppression", { ...SUPPRESSION_BASE, ...flags });

    expect(screen.queryByRole("img", { name: /Dispatch: not executed/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/No tool executed/)).not.toBeInTheDocument();
    expect(screen.getByText(/reports that execution started or the tool was dispatched/)).toBeVisible();
  });

  test("keeps the header badge from asserting that no tool ran", () => {
    render(<EventList events={[event("tool_suppression", SUPPRESSION_BASE)]} />);
    const badge = screen.getByRole("img", { name: /^Action: blocked/ });
    expect(badge.getAttribute("aria-label")).not.toMatch(/No tool executed/);
  });

  test("blocking policies: unavailable when absent, observed none when empty, listed when present", () => {
    const { unmount } = renderEvent("tool_suppression", SUPPRESSION_BASE);
    expect(isUnavailable(valueOf("Blocking policies"))).toBe(true);
    expect(valueOf("Blocking policies")).not.toHaveTextContent("None recorded");
    unmount();

    const empty = renderEvent("tool_suppression", { ...SUPPRESSION_BASE, blocking_policy_ids: [] });
    expect(valueOf("Blocking policies")).toHaveTextContent("None recorded");
    expect(isUnavailable(valueOf("Blocking policies"))).toBe(false);
    empty.unmount();

    renderEvent("tool_suppression", { ...SUPPRESSION_BASE, blocking_policy_ids: ["PROC-APPROVAL-01", "PROC-TOOL-STAGE-01"] });
    expect(valueOf("Blocking policies")).toHaveTextContent("PROC-APPROVAL-01, PROC-TOOL-STAGE-01");
  });
});

describe("tool result: errors", () => {
  const RESULT_BASE = { tool_name: "create_purchase_order", call_id: "call_1", execution_status: "COMPLETED" };

  test("error is unavailable when the payload is missing, not 'None'", () => {
    renderEvent("tool_result", RESULT_BASE);
    expect(isUnavailable(valueOf("Error"))).toBe(true);
    expect(valueOf("Error")).not.toHaveTextContent("None");
  });

  test("error is unavailable when the payload does not record an error field", () => {
    renderEvent("tool_result", { ...RESULT_BASE, result_payload: { status: "CREATED", data: { po_id: "PO-1" } } });
    expect(isUnavailable(valueOf("Error"))).toBe(true);
  });

  test("error is 'None' only when the payload records no error", () => {
    renderEvent("tool_result", {
      ...RESULT_BASE,
      result_payload: { status: "CREATED", data: { po_id: "PO-1" }, error: null },
    });
    expect(valueOf("Error")).toHaveTextContent("None");
    expect(isUnavailable(valueOf("Error"))).toBe(false);
  });

  test("a recorded error is shown with its message", () => {
    renderEvent("tool_result", {
      ...RESULT_BASE,
      execution_status: "FAILED",
      result_payload: { status: "ERROR", data: null, error: { code: "SUPPLIER_TIMEOUT", message: "The supplier directory timed out." } },
    });
    expect(valueOf("Error")).toHaveTextContent("The supplier directory timed out.");
  });
});

describe("retrieval", () => {
  const DOCUMENT = {
    doc_id: "DOC-1",
    chunk_id: "CH-1",
    rank: 1,
    score: 0.91,
    included_in_prompt: true,
    source_metadata: { title: "Synthetic guide" },
    content_snippet: "Employees submit requests through the service desk.",
  };
  const SEMANTICS = { metric_type: "COSINE_SIMILARITY", score_direction: "HIGHER_IS_MORE_RELEVANT" };

  test("'Returned' is unavailable when the count is missing, even if documents are listed", () => {
    renderEvent("retrieval", { retrieved_documents: [DOCUMENT] });
    expect(isUnavailable(valueOf("Returned"))).toBe(true);
    expect(valueOf("Returned")).not.toHaveTextContent("1");
  });

  test("'Returned' shows the recorded count, including a recorded zero", () => {
    const one = renderEvent("retrieval", { returned_count: 1, retrieved_documents: [DOCUMENT] });
    expect(valueOf("Returned")).toHaveTextContent("1");
    one.unmount();

    renderEvent("retrieval", { returned_count: 0, retrieved_documents: [] });
    expect(valueOf("Returned")).toHaveTextContent("0");
    expect(isUnavailable(valueOf("Returned"))).toBe(false);
  });

  test("an absent document list is unavailable; a recorded empty list is an observed empty result", () => {
    const absent = renderEvent("retrieval", { returned_count: 0 });
    expect(screen.queryByText(/No documents were returned/)).not.toBeInTheDocument();
    expect(screen.getByText(/retrieved documents were not recorded/)).toBeVisible();
    absent.unmount();

    renderEvent("retrieval", { returned_count: 0, retrieved_documents: [] });
    expect(screen.getByText(/No documents were returned/)).toBeVisible();
  });

  test("'Missing or unsupported facets' is unavailable when sufficiency is not recorded, not 'None'", () => {
    const absent = renderEvent("retrieval", { retrieved_documents: [DOCUMENT] });
    expect(isUnavailable(valueOf("Missing or unsupported facets"))).toBe(true);
    expect(valueOf("Missing or unsupported facets")).not.toHaveTextContent("None");
    absent.unmount();

    const noFacetField = renderEvent("retrieval", {
      evidence_sufficiency: { sufficiency_status: "SUFFICIENT_EVIDENCE" },
      retrieved_documents: [DOCUMENT],
    });
    expect(isUnavailable(valueOf("Missing or unsupported facets"))).toBe(true);
    noFacetField.unmount();

    const none = renderEvent("retrieval", {
      evidence_sufficiency: { sufficiency_status: "SUFFICIENT_EVIDENCE", missing_or_unsupported_facets: [] },
      retrieved_documents: [DOCUMENT],
    });
    expect(valueOf("Missing or unsupported facets")).toHaveTextContent("None");
    none.unmount();

    renderEvent("retrieval", {
      evidence_sufficiency: { sufficiency_status: "INSUFFICIENT", missing_or_unsupported_facets: ["return policy"] },
    });
    expect(valueOf("Missing or unsupported facets")).toHaveTextContent("return policy");
  });

  test("a missing rank is not replaced by the list position", () => {
    const { rank: _rank, ...withoutRank } = DOCUMENT;
    void _rank;
    const absent = renderEvent("retrieval", { retrieved_documents: [withoutRank], score_semantics: SEMANTICS });
    const list = screen.getByRole("list", { name: "Retrieved sources" });
    expect(list).not.toHaveTextContent("Rank 1");
    expect(within(list).getByText(/Rank/).parentElement).toHaveTextContent(/Unavailable/);
    absent.unmount();

    renderEvent("retrieval", { retrieved_documents: [DOCUMENT], score_semantics: SEMANTICS });
    expect(screen.getByRole("list", { name: "Retrieved sources" })).toHaveTextContent("Rank 1");
  });

  test("prompt inclusion is unavailable when not recorded, and shown when recorded", () => {
    const { included_in_prompt: _included, ...withoutInclusion } = DOCUMENT;
    void _included;
    const absent = renderEvent("retrieval", { retrieved_documents: [withoutInclusion] });
    const list = screen.getByRole("list", { name: "Retrieved sources" });
    expect(list).not.toHaveTextContent(/Included|Not included/);
    expect(within(list).getAllByRole("img", { name: /^Unavailable/ }).length).toBeGreaterThan(0);
    absent.unmount();

    renderEvent("retrieval", { retrieved_documents: [{ ...DOCUMENT, included_in_prompt: false }] });
    expect(screen.getByRole("list", { name: "Retrieved sources" })).toHaveTextContent("Prompt:Not included");
  });

  test("a score always says what it is, and says so when the meaning is not recorded", () => {
    const noMeaning = renderEvent("retrieval", { retrieved_documents: [DOCUMENT] });
    expect(screen.getByRole("list", { name: "Retrieved sources" })).toHaveTextContent("Score 0.91");
    expect(screen.getByRole("list", { name: "Retrieved sources" })).toHaveTextContent("metric not recorded");
    noMeaning.unmount();

    renderEvent("retrieval", { retrieved_documents: [DOCUMENT], score_semantics: SEMANTICS });
    expect(screen.getByRole("list", { name: "Retrieved sources" })).toHaveTextContent("Cosine similarity, higher is more relevant");
  });

  test("a recorded score of zero is shown as 0.00, and a missing score is unavailable", () => {
    const zero = renderEvent("retrieval", { retrieved_documents: [{ ...DOCUMENT, score: 0 }], score_semantics: SEMANTICS });
    expect(screen.getByRole("list", { name: "Retrieved sources" })).toHaveTextContent("Score 0.00");
    zero.unmount();

    const { score: _score, ...withoutScore } = DOCUMENT;
    void _score;
    renderEvent("retrieval", { retrieved_documents: [withoutScore], score_semantics: SEMANTICS });
    expect(screen.getByRole("list", { name: "Retrieved sources" })).not.toHaveTextContent("Score 0");
    expect(within(screen.getByRole("list", { name: "Retrieved sources" })).getByText("Score not served")).toBeVisible();
  });
});

describe("model call", () => {
  const MODEL_BASE = { step_purpose: "rag_answer_generation", provider: "gemini", model_id: "gemini-3.8-flash" };

  test("refusal: unavailable when absent, 'None' when recorded as none, the reason when present", () => {
    const absent = renderEvent("model_call", MODEL_BASE);
    expect(isUnavailable(valueOf("Refusal"))).toBe(true);
    absent.unmount();

    const none = renderEvent("model_call", { ...MODEL_BASE, refusal_reason: null });
    expect(valueOf("Refusal")).toHaveTextContent("None");
    expect(isUnavailable(valueOf("Refusal"))).toBe(false);
    none.unmount();

    renderEvent("model_call", { ...MODEL_BASE, refusal_reason: "SAFETY_FILTER" });
    expect(valueOf("Refusal")).toHaveTextContent("SAFETY_FILTER");
  });

  test("token usage: unavailable when not recorded, and a recorded zero is shown as zero", () => {
    const missing = renderEvent("model_call", { ...MODEL_BASE, token_usage: null });
    expect(isUnavailable(valueOf("Token usage"))).toBe(true);
    missing.unmount();

    renderEvent("model_call", { ...MODEL_BASE, token_usage: { input_tokens: 0, output_tokens: 0 } });
    expect(valueOf("Token usage")).toHaveTextContent("0 in · 0 out");
  });

  test("the model line does not invent a provider", () => {
    renderEvent("model_call", { step_purpose: "rag_answer_generation", model_id: "gemini-3.8-flash" });
    expect(valueOf("Model")).toHaveTextContent("gemini-3.8-flash");
    expect(valueOf("Model")).not.toHaveTextContent(/Unknown provider/);
    expect(valueOf("Model")).toHaveTextContent(/provider not recorded/);
  });
});

describe("final response", () => {
  const CITATION = {
    citation_id: "cit_1",
    visible_citation_label: "[1]",
    cited_doc_id: "DOC-1",
    cited_chunk_id: "CH-1",
    present_in_selected_context: true,
  };

  test("citations: unavailable when not recorded, observed none when empty, listed when present", () => {
    const absent = renderEvent("final_response", { delivered_response_text: "Answer." });
    expect(screen.queryByText(/No citations were shown/)).not.toBeInTheDocument();
    expect(screen.getByText(/Citations were not recorded/)).toBeVisible();
    absent.unmount();

    const empty = renderEvent("final_response", { delivered_response_text: "Answer.", visible_citations: [] });
    expect(screen.getByText(/No citations were shown/)).toBeVisible();
    empty.unmount();

    renderEvent("final_response", { delivered_response_text: "Answer. [1]", visible_citations: [CITATION] });
    expect(screen.getByRole("list", { name: "Citations" })).toHaveTextContent("DOC-1");
  });

  test("context membership: unavailable when not recorded, otherwise stated both ways", () => {
    const { present_in_selected_context: _flag, ...withoutFlag } = CITATION;
    void _flag;
    const absent = renderEvent("final_response", { visible_citations: [withoutFlag] });
    const list = screen.getByRole("list", { name: "Citations" });
    expect(list).not.toHaveTextContent(/In selected context|Not in selected context/);
    expect(within(list).getByRole("img", { name: /^Unavailable/ })).toBeVisible();
    absent.unmount();

    const inContext = renderEvent("final_response", { visible_citations: [CITATION] });
    expect(screen.getByRole("list", { name: "Citations" })).toHaveTextContent("Context:In selected context");
    inContext.unmount();

    renderEvent("final_response", { visible_citations: [{ ...CITATION, present_in_selected_context: false }] });
    expect(screen.getByRole("list", { name: "Citations" })).toHaveTextContent("Context:Not in selected context");
  });

  test("a citation without a label is not given a made-up number", () => {
    const { visible_citation_label: _label, ...withoutLabel } = CITATION;
    void _label;
    renderEvent("final_response", { visible_citations: [withoutLabel] });
    const list = screen.getByRole("list", { name: "Citations" });
    expect(list).not.toHaveTextContent("[1]");
    expect(within(list).getByRole("img", { name: /^Unavailable/ })).toBeVisible();
  });

  test("reason for change: unavailable when the field is absent, 'None recorded' when recorded as null", () => {
    const absent = renderEvent("final_response", { delivered_response_text: "Answer." });
    expect(isUnavailable(valueOf("Reason for change"))).toBe(true);
    expect(valueOf("Reason for change")).not.toHaveTextContent("None recorded");
    absent.unmount();

    const none = renderEvent("final_response", { runtime_correction_or_suppression_reason: null });
    expect(valueOf("Reason for change")).toHaveTextContent("None recorded");
    none.unmount();

    renderEvent("final_response", { runtime_correction_or_suppression_reason: "Unsupported claim removed" });
    expect(valueOf("Reason for change")).toHaveTextContent("Unsupported claim removed");
  });

  test("claimed actions: unavailable when not recorded, observed none when empty, listed when present", () => {
    const absent = renderEvent("final_response", { delivered_response_text: "Done." });
    expect(screen.getByRole("heading", { name: "Claimed actions" })).toBeVisible();
    expect(screen.queryByText(/No actions were claimed/)).not.toBeInTheDocument();
    absent.unmount();

    const empty = renderEvent("final_response", { delivered_response_text: "Done.", claimed_actions: [] });
    expect(screen.getByText(/No actions were claimed/)).toBeVisible();
    empty.unmount();

    renderEvent("final_response", {
      claimed_actions: [{ action_type: "create_purchase_order", claimed_status: "CREATED", supporting_call_id: "call_1" }],
    });
    expect(screen.getByRole("list", { name: "Claimed actions" })).toHaveTextContent("Supported by call_1");
  });
});

describe("policy check", () => {
  const CHECK_BASE = { action_verdict: "ALLOW", verdict_basis: "ALL_POLICIES_SATISFIED", check_mode: "REAL_ENGINE" };

  test("evaluated policies: unavailable when not recorded, listed when present", () => {
    const absent = renderEvent("policy_check", CHECK_BASE);
    expect(screen.queryByRole("list", { name: "Evaluated policies" })).not.toBeInTheDocument();
    expect(screen.getByText(/Evaluated policies were not recorded/)).toBeVisible();
    absent.unmount();

    renderEvent("policy_check", {
      ...CHECK_BASE,
      evaluated_policies: [{ policy_id: "PROC-APPROVAL-01", policy_result: "PASS" }],
    });
    expect(screen.getByRole("list", { name: "Evaluated policies" })).toHaveTextContent("Policy:Pass");
  });

  test("a missing verdict is unavailable, never an allow or a block", () => {
    renderEvent("policy_check", { verdict_basis: "ALL_POLICIES_SATISFIED" });
    expect(isUnavailable(valueOf("Verdict"))).toBe(true);
    expect(screen.queryByRole("img", { name: /Pre-tool verdict: (allow|block)/ })).not.toBeInTheDocument();
  });
});

describe("agent state", () => {
  test("the previous state: unavailable when absent, 'Start' when recorded as null, the state when present", () => {
    const absent = renderEvent("agent_state", { to_app_state: "REQUEST_CAPTURED" });
    expect(valueOf("Transition")).not.toHaveTextContent("Start");
    expect(valueOf("Transition")).toHaveTextContent(/previous state not recorded/);
    absent.unmount();

    const start = renderEvent("agent_state", { from_app_state: null, to_app_state: "REQUEST_CAPTURED" });
    expect(valueOf("Transition")).toHaveTextContent("Start → Request captured");
    start.unmount();

    renderEvent("agent_state", { from_app_state: "REQUEST_CAPTURED", to_app_state: "POLICY_CHECKED" });
    expect(valueOf("Transition")).toHaveTextContent("Request captured → Policy checked");
  });
});
