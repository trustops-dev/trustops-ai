import Link from "next/link";
import { ABSENCE_SIGNATURES, StatusBadge, TextTag } from "../../../components/ui/status-badge";
import type { TraceDetail } from "../../../types/traces";
import { tracesHref, type TraceFilters } from "../filters";
import { formatLatency, formatTimestamp, humanizeEnum, shortVersion } from "../format";
import { PartialNotice } from "../trace-states";
import { str } from "./attrs";
import { EventList } from "./event-list";

const Unavailable = ({ reason }: { reason?: string }) => (
  <StatusBadge signature={ABSENCE_SIGNATURES.unavailable} detail={reason} />
);

const APPLICATION_TYPE_LABEL = { agent: "Procurement agent", rag: "RAG assistant" } as const;

/** Version snapshot keys worth surfacing in the header; the full snapshot is a later section. */
const HEADER_VERSIONS: Array<[key: string, label: string]> = [
  ["model_version", "Model"],
  ["prompt_version", "Prompt"],
  ["retriever_version", "Retriever"],
  ["corpus_version", "Corpus"],
  ["policy_bundle_version", "Policy bundle"],
];

export const TraceDetailView = ({ trace, filters }: { trace: TraceDetail; filters: TraceFilters }) => {
  const backHref = tracesHref(filters);
  const started = formatTimestamp(trace.startedAt);
  const latency = formatLatency(trace.totalLatencyMs);
  const versions = HEADER_VERSIONS.flatMap(([key, label]): Array<[string, string]> => {
    const value = str(trace.versions[key]);
    return value ? [[label, value]] : [];
  });

  return (
    <>
      <nav aria-label="Breadcrumb" className="breadcrumb">
        <Link href={backHref}>Traces</Link>
        <span aria-hidden="true"> › </span>
        <span aria-current="page">{trace.traceId}</span>
      </nav>

      <header className="page-header">
        <h1>{trace.traceId}</h1>
        <p>
          {trace.applicationId} · {APPLICATION_TYPE_LABEL[trace.applicationType]}
        </p>
        <Link className="link-action" href={backHref}>
          Back to Trace Explorer
        </Link>
      </header>

      <section className="summary" aria-labelledby="summary-title">
        <h2 id="summary-title">Summary</h2>
        <dl className="facts facts--grid">
          <div className="facts__row">
            <dt>Outcome</dt>
            <dd>
              {trace.applicationOutcome ? (
                <TextTag scope="Outcome" value={humanizeEnum(trace.applicationOutcome)} />
              ) : (
                <Unavailable />
              )}
            </dd>
          </div>
          <div className="facts__row">
            <dt>Run status</dt>
            <dd>
              <TextTag scope="Run" value={humanizeEnum(trace.executionStatus)} />
            </dd>
          </div>
          <div className="facts__row">
            <dt>Evidence</dt>
            <dd>
              {trace.evidenceCompleteness === null ? (
                <Unavailable />
              ) : trace.evidenceCompleteness === "INCOMPLETE" ? (
                <StatusBadge signature={ABSENCE_SIGNATURES.missingEvidence} />
              ) : (
                <TextTag scope="Evidence" value={humanizeEnum(trace.evidenceCompleteness)} />
              )}
            </dd>
          </div>
          <div className="facts__row">
            <dt>Mode</dt>
            <dd>{trace.ingestionMode ? humanizeEnum(trace.ingestionMode) : <Unavailable />}</dd>
          </div>
          <div className="facts__row">
            <dt>Started</dt>
            <dd>{started ?? <Unavailable />}</dd>
          </div>
          <div className="facts__row">
            <dt>Duration</dt>
            <dd>{latency ?? <Unavailable reason="Latency was not measured" />}</dd>
          </div>
          <div className="facts__row">
            <dt>Environment</dt>
            <dd>{trace.environment ?? <Unavailable />}</dd>
          </div>
          <div className="facts__row">
            <dt>Application version</dt>
            <dd>{trace.applicationVersion ? <code>{shortVersion(trace.applicationVersion)}</code> : <Unavailable />}</dd>
          </div>
          {versions.map(([label, value]) => (
            <div key={label} className="facts__row">
              <dt>{label} version</dt>
              <dd>
                <code>{value}</code>
              </dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="timeline-section" aria-labelledby="timeline-title">
        <h2 id="timeline-title">Timeline</h2>
        <p className="section-lede">
          {trace.events.length} {trace.events.length === 1 ? "event" : "events"} in the order they happened.
        </p>
        {trace.skippedEvents > 0 ? <PartialNotice skipped={trace.skippedEvents} noun="event" /> : null}
        {trace.events.length === 0 ? (
          <p className="event-note">
            <StatusBadge
              signature={ABSENCE_SIGNATURES.missingEvidence}
              detail="This trace has no readable events. Whether the application ran is unknown."
            />
          </p>
        ) : (
          <EventList events={trace.events} />
        )}
      </section>
    </>
  );
};
