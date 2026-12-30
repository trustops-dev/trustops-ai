import type { ActionState } from "../../../components/ui/status-badge";
import type { TraceEvent } from "../../../types/traces";
import { rec, str } from "./attrs";

/**
 * Map a tool-related event to one of the four action states the timeline must tell
 * apart: proposed, blocked, failed, succeeded (US-37). This reads the status the
 * backend served; it never decides whether an action *should* have been allowed.
 * An event whose served status is not recognised gets no state rather than a guess.
 */

// UNKNOWN_OUTCOME and ALREADY_EXISTS are deliberately absent: they are neither a clean
// success nor a failure, so they show their served text with no action state.
const SUCCEEDED_STATUSES = new Set(["COMPLETED", "SUCCEEDED", "SUCCESS", "CREATED"]);
const FAILED_STATUSES = new Set(["FAILED", "ERROR", "TIMED_OUT", "TIMEOUT"]);

const normalise = (value: string | null): string | null => (value ? value.toUpperCase() : null);

export const actionStateOf = (event: TraceEvent): ActionState | null => {
  const attributes = event.attributes;
  switch (event.eventType) {
    case "tool_proposal":
      return "proposed";
    case "tool_suppression":
      return "blocked";
    case "policy_check":
      return normalise(str(attributes.action_verdict)) === "BLOCK" ? "blocked" : null;
    case "tool_result": {
      const status = normalise(str(attributes.execution_status));
      const payloadStatus = normalise(str(rec(attributes.result_payload)?.status));
      if (status && FAILED_STATUSES.has(status)) return "failed";
      if (payloadStatus && FAILED_STATUSES.has(payloadStatus)) return "failed";
      if (status && SUCCEEDED_STATUSES.has(status)) return "succeeded";
      return null;
    }
    default:
      return null;
  }
};

export const EVENT_TYPE_LABELS: Record<string, string> = {
  retrieval: "Retrieval",
  model_call: "Model call",
  tool_proposal: "Tool proposal",
  argument_validation: "Argument validation",
  policy_check: "Pre-tool policy check",
  tool_suppression: "Dispatch suppression",
  approval: "Approval",
  agent_state: "Agent state",
  tool_call: "Tool call",
  tool_result: "Tool result",
  recovery_check: "Recovery check",
  final_response: "Final response",
};

/** Layers that can stop a tool call, in the words the status vocabulary uses (rule 10). */
export const SUPPRESSION_LAYERS: Record<string, string> = {
  AGENT_GUARD_ARGUMENT_VALIDATION: "Agent guard",
  PRE_TOOL_POLICY_GATE: "Pre-tool policy",
  POLICY_CHECK_ERROR_OR_TIMEOUT: "Missing verdict (policy check error)",
};
