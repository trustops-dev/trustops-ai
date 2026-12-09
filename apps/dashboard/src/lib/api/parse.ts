import type {
  ApplicationOption,
  ApplicationType,
  EvidenceCompleteness,
  MissingEvent,
  TraceDetail,
  TraceEvent,
  TraceListPage,
  TraceSummary,
} from "../../types/traces";
import { MalformedResponseError } from "./errors";

/**
 * Wire-to-view-model parsing. Rules:
 * - A malformed envelope (not an object, wrong container) throws MalformedResponseError.
 * - A malformed row or event is skipped and counted, so the screen can say so.
 * - An optional field that is absent becomes null, never a made-up value.
 */

type Json = Record<string, unknown>;

export const isRecord = (value: unknown): value is Json =>
  typeof value === "object" && value !== null && !Array.isArray(value);

const asString = (value: unknown): string | null =>
  typeof value === "string" && value.length > 0 ? value : null;

const asFiniteNumber = (value: unknown): number | null =>
  typeof value === "number" && Number.isFinite(value) ? value : null;

const asPositiveInt = (value: unknown, fallback: number): number =>
  typeof value === "number" && Number.isInteger(value) && value >= 1 ? value : fallback;

const asNonNegativeInt = (value: unknown): number | null =>
  typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : null;

const APPLICATION_TYPES: readonly ApplicationType[] = ["agent", "rag"];
const COMPLETENESS: readonly EvidenceCompleteness[] = ["COMPLETE", "INCOMPLETE", "INCONCLUSIVE"];

const asApplicationType = (value: unknown): ApplicationType | null =>
  APPLICATION_TYPES.find((type) => type === value) ?? null;

const asCompleteness = (value: unknown): EvidenceCompleteness | null =>
  COMPLETENESS.find((state) => state === value) ?? null;

/** A trace summary needs an id, an application, a type, a start time and a run status. */
export const parseTraceSummary = (raw: unknown): TraceSummary | null => {
  if (!isRecord(raw)) return null;
  const traceId = asString(raw.trace_id);
  const applicationId = asString(raw.application_id);
  const applicationType = asApplicationType(raw.application_type);
  const startedAt = asString(raw.started_at);
  const executionStatus = asString(raw.execution_status);
  if (!traceId || !applicationId || !applicationType || !startedAt || !executionStatus) return null;

  return {
    traceId,
    applicationId,
    applicationType,
    applicationVersion: asString(raw.application_version),
    startedAt,
    completedAt: asString(raw.completed_at),
    totalLatencyMs: asFiniteNumber(raw.total_latency_ms),
    executionStatus,
    ingestionMode: asString(raw.ingestion_mode),
    environment: asString(raw.environment),
    eventCount: asNonNegativeInt(raw.event_count),
    evidenceCompleteness: asCompleteness(raw.evidence_completeness),
    applicationOutcome: asString(raw.application_outcome),
  };
};

export const parseTraceList = (body: unknown): TraceListPage => {
  if (!isRecord(body) || !Array.isArray(body.items)) {
    throw new MalformedResponseError("a trace list");
  }
  const rows: TraceSummary[] = [];
  let skippedRows = 0;
  for (const item of body.items) {
    const row = parseTraceSummary(item);
    if (row) rows.push(row);
    else skippedRows += 1;
  }
  return {
    rows,
    page: asPositiveInt(body.page, 1),
    pageSize: asPositiveInt(body.page_size, Math.max(rows.length + skippedRows, 1)),
    total: asNonNegativeInt(body.total) ?? rows.length + skippedRows,
    skippedRows,
  };
};

export const parseTraceEvent = (raw: unknown): TraceEvent | null => {
  if (!isRecord(raw)) return null;
  const eventId = asString(raw.event_id);
  const eventType = asString(raw.event_type);
  const sequenceNumber = raw.sequence_number;
  if (!eventId || !eventType) return null;
  if (typeof sequenceNumber !== "number" || !Number.isInteger(sequenceNumber) || sequenceNumber < 1) {
    return null;
  }
  return {
    eventId,
    parentEventId: asString(raw.parent_event_id),
    sequenceNumber,
    eventType,
    timestamp: asString(raw.timestamp),
    latencyMs: asFiniteNumber(raw.latency_ms),
    status: asString(raw.status),
    stepName: asString(raw.step_name),
    actor: asString(raw.actor),
    attributes: isRecord(raw.attributes) ? raw.attributes : {},
  };
};

/**
 * TRD-82: expected events that did not arrive. An absent or non-list value is null (the API did
 * not say); a list, even an empty one, is what the API recorded. Every entry counts as one
 * missing event: an entry that is not an object, or carries no readable fields, is kept as an
 * unidentified missing event rather than dropped.
 */
const parseMissingEvents = (value: unknown): MissingEvent[] | null => {
  if (!Array.isArray(value)) return null;
  return value.map((entry): MissingEvent => {
    if (!isRecord(entry)) return { sequenceNumber: null, eventType: null, reason: null };
    const sequence = entry.sequence_number;
    return {
      sequenceNumber:
        typeof sequence === "number" && Number.isInteger(sequence) && sequence >= 1 ? sequence : null,
      eventType: asString(entry.event_type),
      reason: asString(entry.reason),
    };
  });
};

export const parseTraceDetail = (body: unknown): TraceDetail => {
  const summary = parseTraceSummary(body);
  if (!summary || !isRecord(body) || !Array.isArray(body.events)) {
    throw new MalformedResponseError("a trace");
  }
  const events: TraceEvent[] = [];
  let skippedEvents = 0;
  for (const item of body.events) {
    const event = parseTraceEvent(item);
    if (event) events.push(event);
    else skippedEvents += 1;
  }
  events.sort((left, right) => left.sequenceNumber - right.sequenceNumber);
  return {
    ...summary,
    // eventCount stays exactly as served. Filling it from the events received would make a
    // trace with missing trailing events look complete.
    versions: isRecord(body.versions) ? body.versions : {},
    events,
    skippedEvents,
    missingEvents: parseMissingEvents(body.missing_events),
  };
};

export const parseApplications = (body: unknown): ApplicationOption[] => {
  if (!isRecord(body) || !Array.isArray(body.items)) {
    throw new MalformedResponseError("an application list");
  }
  const options: ApplicationOption[] = [];
  for (const item of body.items) {
    if (!isRecord(item)) continue;
    const applicationId = asString(item.application_id);
    if (!applicationId) continue;
    const versions = Array.isArray(item.versions)
      ? item.versions.filter((version): version is string => typeof version === "string" && version.length > 0)
      : [];
    options.push({
      applicationId,
      applicationType: asApplicationType(item.application_type),
      displayName: asString(item.display_name) ?? applicationId,
      versions,
    });
  }
  return options;
};
