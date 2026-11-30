/**
 * Dashboard view models for the Trace Explorer and Trace Detail screens.
 *
 * The API wire format is snake_case JSON (see docs/api/trace-explorer-contract.md).
 * `lib/api/parse.ts` is the only place that converts wire data into these types,
 * so a field that is renamed or missing on the wire is handled in one location.
 *
 * Fields the API may legitimately omit are `null`, never an invented default.
 * The dashboard never derives a decision, an outcome or a count the owner did
 * not serve (status-vocabulary.md, rule 6).
 */

export type ApplicationType = "agent" | "rag";

/** TRX-03: whether every expected event arrived. */
export type EvidenceCompleteness = "COMPLETE" | "INCOMPLETE" | "INCONCLUSIVE";

export type TraceSummary = {
  traceId: string;
  applicationId: string;
  applicationType: ApplicationType;
  applicationVersion: string | null;
  startedAt: string;
  completedAt: string | null;
  totalLatencyMs: number | null;
  /** TRD-02 run status, exactly as served. */
  executionStatus: string;
  /** TRX-04 execution mode, exactly as served (for example LIVE_RUNTIME). */
  ingestionMode: string | null;
  /** TRX-06 execution environment. */
  environment: string | null;
  eventCount: number | null;
  evidenceCompleteness: EvidenceCompleteness | null;
  /** TRD-01 application outcome, served by the application owner. */
  applicationOutcome: string | null;
};

export type TraceListPage = {
  rows: TraceSummary[];
  page: number;
  pageSize: number;
  total: number;
  /** Rows the API returned that could not be shown because required fields were missing. */
  skippedRows: number;
};

export type TraceEvent = {
  eventId: string;
  parentEventId: string | null;
  sequenceNumber: number;
  eventType: string;
  timestamp: string | null;
  latencyMs: number | null;
  /** Event-level status when the API serves one. */
  status: string | null;
  stepName: string | null;
  actor: string | null;
  attributes: Record<string, unknown>;
};

/** An expected event the API recorded as not having arrived (TRD-82). */
export type MissingEvent = {
  /** Where the event belongs in the sequence, when the API says. */
  sequenceNumber: number | null;
  eventType: string | null;
  reason: string | null;
};

export type TraceDetail = TraceSummary & {
  versions: Record<string, unknown>;
  events: TraceEvent[];
  /** Events the API returned that could not be shown because required fields were missing. */
  skippedEvents: number;
  /**
   * Expected events that did not arrive (TRD-82). null means the API did not say, which is not
   * the same as an empty list: an empty list is the API recording that nothing is missing.
   * `eventCount` (inherited from the summary) is the expected total (TRX-03), also null when
   * the API did not say. Neither is ever derived from the events that were received.
   */
  missingEvents: MissingEvent[] | null;
};

export type ApplicationOption = {
  applicationId: string;
  applicationType: ApplicationType | null;
  displayName: string;
  versions: string[];
};
