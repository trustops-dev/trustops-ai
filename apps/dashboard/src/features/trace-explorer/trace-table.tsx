import Link from "next/link";
import { ABSENCE_SIGNATURES, StatusBadge, TextTag } from "../../components/ui/status-badge";
import type { EvidenceCompleteness, TraceSummary } from "../../types/traces";
import { formatLatency, formatTimestamp, humanizeEnum, shortVersion } from "./format";
import { traceDetailHref, type TraceFilters } from "./filters";

const Unavailable = () => <StatusBadge signature={ABSENCE_SIGNATURES.unavailable} />;

const EvidenceCell = ({ completeness }: { completeness: EvidenceCompleteness | null }) => {
  if (completeness === null) return <Unavailable />;
  // An incomplete trace carries the Missing evidence signature (information-architecture.md, SCR-TRX).
  if (completeness === "INCOMPLETE") return <StatusBadge signature={ABSENCE_SIGNATURES.missingEvidence} />;
  return <TextTag scope="Evidence" value={humanizeEnum(completeness)} />;
};

const TraceRow = ({ trace, filters }: { trace: TraceSummary; filters: TraceFilters }) => {
  const started = formatTimestamp(trace.startedAt);
  const latency = formatLatency(trace.totalLatencyMs);
  return (
    <tr>
      <th scope="row" className="cell-trace">
        <Link className="trace-link" href={traceDetailHref(trace.traceId, filters)}>
          {trace.traceId}
        </Link>
      </th>
      <td className="cell-nowrap">{trace.applicationId}</td>
      <td className="cell-nowrap">
        {trace.applicationVersion ? <code>{shortVersion(trace.applicationVersion)}</code> : <Unavailable />}
      </td>
      <td className="cell-nowrap">
        {started ?? <Unavailable />}
        {latency ? <span className="cell-sub">{latency}</span> : null}
      </td>
      <td>{trace.ingestionMode ? humanizeEnum(trace.ingestionMode) : <Unavailable />}</td>
      <td>
        {trace.applicationOutcome ? (
          <TextTag scope="Outcome" value={humanizeEnum(trace.applicationOutcome)} />
        ) : (
          <Unavailable />
        )}
      </td>
      <td>
        <TextTag scope="Run" value={humanizeEnum(trace.executionStatus)} />
      </td>
      <td>
        <EvidenceCell completeness={trace.evidenceCompleteness} />
        {trace.eventCount !== null ? (
          <span className="cell-sub">
            {trace.eventCount} {trace.eventCount === 1 ? "event" : "events"}
          </span>
        ) : null}
      </td>
    </tr>
  );
};

/** The table scrolls inside its own region so the page never scrolls sideways. */
export const TraceTable = ({ rows, filters }: { rows: TraceSummary[]; filters: TraceFilters }) => (
  <div className="table-region" role="region" aria-label="Traces">
    <table className="data-table">
      <caption className="visually-hidden">Ingested traces, newest first</caption>
      <thead>
        <tr>
          <th scope="col">Trace</th>
          <th scope="col">Application</th>
          <th scope="col">Version</th>
          <th scope="col">Started</th>
          <th scope="col">Mode</th>
          <th scope="col">Outcome</th>
          <th scope="col">Run</th>
          <th scope="col">Evidence</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((trace) => (
          <TraceRow key={trace.traceId} trace={trace} filters={filters} />
        ))}
      </tbody>
    </table>
  </div>
);
