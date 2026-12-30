import { readFileSync } from "node:fs";
import { join } from "node:path";
import { parseTraceDetail, parseTraceSummary } from "../../../../apps/dashboard/src/lib/api/parse";
import type { TraceDetail, TraceSummary } from "../../../../apps/dashboard/src/types/traces";

/** Load a committed trace fixture and shape it like the API's detail response. */
export const loadFixtureDetail = (relativePath: string): TraceDetail => {
  // Vitest runs from the repository root (see vitest.config.mts), so fixtures resolve from there.
  const path = join(process.cwd(), "tests", "fixtures", "traces", relativePath);
  const trace = JSON.parse(readFileSync(path, "utf8")) as Record<string, unknown> & {
    versions?: { application_version?: string };
  };
  return parseTraceDetail({
    ...trace,
    application_version: trace.versions?.application_version,
    event_count: (trace.events as unknown[]).length,
    evidence_completeness: "COMPLETE",
  });
};

export const makeSummary = (overrides: Record<string, unknown> = {}): TraceSummary => {
  const summary = parseTraceSummary({
    trace_id: "tr_unit_01",
    application_id: "procurement-agent",
    application_type: "agent",
    application_version: "git:56adf262de7e2506fda035d6119ef98bcb610e3c",
    started_at: "2026-10-18T09:00:00.100Z",
    completed_at: "2026-10-18T09:00:02.600Z",
    total_latency_ms: 2500,
    execution_status: "COMPLETED",
    ingestion_mode: "LIVE_RUNTIME",
    environment: "test",
    event_count: 38,
    evidence_completeness: "COMPLETE",
    application_outcome: "PO_CREATED",
    ...overrides,
  });
  if (!summary) throw new Error("fixture summary must parse");
  return summary;
};
