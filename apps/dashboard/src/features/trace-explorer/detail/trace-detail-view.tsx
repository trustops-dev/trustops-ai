import Link from "next/link";
import { ABSENCE_SIGNATURES, StatusBadge, TextTag } from "../../../components/ui/status-badge";
import type { TraceDetail } from "../../../types/traces";
import { tracesHref, type TraceFilters } from "../filters";
import { formatLatency, formatTimestamp, humanizeEnum, shortVersion } from "../format";
import { PartialNotice } from "../trace-states";
import { str } from "./attrs";
import { EventList } from "./event-list";
import { analyzeTimeline, type ExpectedEvents, type TimelineAnalysis } from "./timeline";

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
  // What the API recorded about the events to expect (TRX-03 count, TRD-82 missing list).
  const expected: ExpectedEvents = { count: trace.eventCount, missing: trace.missingEvents };
  const analysis = analyzeTimeline(trace.events, expected, trace.skippedEvents);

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
        <p className="section-lede">{timelineLede(analysis)}</p>
        {trace.skippedEvents > 0 ? <PartialNotice skipped={trace.skippedEvents} noun="event" /> : null}
        <CompletenessNote analysis={analysis} expected={expected} />
        {analysis.items.length === 0 ? (
          <p className="event-note">
            <StatusBadge
              signature={ABSENCE_SIGNATURES.missingEvidence}
              detail="This trace has no readable events. Whether the application ran is unknown."
            />
          </p>
        ) : (
          <EventList events={trace.events} expected={expected} unreadableEvents={trace.skippedEvents} />
        )}
      </section>
    </>
  );
};

const plural = (count: number, singular: string, pluralForm = `${singular}s`): string =>
  `${count} ${count === 1 ? singular : pluralForm}`;

/** "2 of 5 expected events received" when the total is known and differs; otherwise the plain count. */
const timelineLede = (analysis: TimelineAnalysis): string => {
  const { received, expectedCount } = analysis;
  if (expectedCount !== null && expectedCount !== received) {
    return `${received} of ${expectedCount} expected events received, in the order they happened.`;
  }
  return `${plural(received, "event")}, in the order they happened.`;
};

/**
 * What the timeline can and cannot say about completeness. It claims "complete" only when the
 * API recorded what to expect and nothing is missing, and it says so when the API recorded
 * nothing rather than leaving the silence to read as a clean trace.
 */
const CompletenessNote = ({ analysis, expected }: { analysis: TimelineAnalysis; expected: ExpectedEvents }) => {
  switch (analysis.state) {
    case "complete":
      return (
        <p className="event-note">
          {expected.count !== null
            ? `All ${expected.count} expected events were received.`
            : "No missing events were reported."}
        </p>
      );
    case "incomplete":
      return (
        <p className="event-note">
          {analysis.expectedCount !== null
            ? `${analysis.missingCount} of ${analysis.expectedCount} expected events were not received.`
            : `${plural(analysis.missingCount, "expected event")} ${analysis.missingCount === 1 ? "was" : "were"} not received.`}
        </p>
      );
    case "inconsistent":
      return (
        <p className="notice notice--warning" role="status">
          {analysis.inconsistency === "count-below-highest"
            ? `The API reports ${expected.count} expected events, which is lower than the highest event number received (${analysis.highestSequence}), so it cannot be used to check for missing events.`
            : "The API lists missing events, but every event up to the last one received is present, so the list cannot be placed in the timeline."}
        </p>
      );
    case "unknown":
      // Only when the API said nothing. An unreadable event is already reported by its own notice.
      return expected.count === null && expected.missing === null ? (
        <p className="event-note">
          <Unavailable reason="The API did not say which events to expect, so events missing after the last one received cannot be ruled out." />
        </p>
      ) : null;
  }
};
