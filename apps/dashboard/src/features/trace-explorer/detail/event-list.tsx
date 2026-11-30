import { ABSENCE_SIGNATURES, ACTION_SIGNATURES, StatusBadge } from "../../../components/ui/status-badge";
import type { TraceEvent } from "../../../types/traces";
import { formatLatency, formatTimestamp, humanizeEnum } from "../format";
import { EVENT_TYPE_LABELS, actionStateOf } from "./action-state";
import { EventDetails } from "./event-details";

type TimelineItem =
  | { kind: "event"; event: TraceEvent }
  | { kind: "gap"; from: number; to: number };

/**
 * Insert a visible gap wherever sequence numbers skip. A missing event is evidence of an
 * incomplete trace, so it is shown as Missing evidence and never silently closed up.
 */
export const buildTimeline = (events: TraceEvent[]): TimelineItem[] => {
  const items: TimelineItem[] = [];
  let expected = 1;
  for (const event of events) {
    if (event.sequenceNumber > expected) {
      items.push({ kind: "gap", from: expected, to: event.sequenceNumber - 1 });
    }
    items.push({ kind: "event", event });
    expected = event.sequenceNumber + 1;
  }
  return items;
};

const EventItem = ({ event }: { event: TraceEvent }) => {
  const label = EVENT_TYPE_LABELS[event.eventType] ?? humanizeEnum(event.eventType);
  const state = actionStateOf(event);
  const when = formatTimestamp(event.timestamp);
  const latency = formatLatency(event.latencyMs);
  return (
    <li id={`event-${event.eventId}`} className="timeline__item" data-event-type={event.eventType}>
      <header className="timeline__header">
        <span className="timeline__sequence" aria-label={`Event ${event.sequenceNumber}`}>
          {event.sequenceNumber}
        </span>
        <h3 className="timeline__title">{label}</h3>
        {state ? <StatusBadge signature={ACTION_SIGNATURES[state]} /> : null}
        <span className="timeline__meta">
          {when ?? <StatusBadge signature={ABSENCE_SIGNATURES.unavailable} detail="Time not recorded" />}
          {latency ? ` · ${latency}` : ""}
          {` · ${event.eventId}`}
        </span>
      </header>
      <div className="timeline__body">
        <EventDetails event={event} />
      </div>
    </li>
  );
};

export const EventList = ({ events }: { events: TraceEvent[] }) => {
  const items = buildTimeline(events);
  return (
    <ol className="timeline" aria-label="Trace events in order">
      {items.map((item) =>
        item.kind === "event" ? (
          <EventItem key={item.event.eventId} event={item.event} />
        ) : (
          <li key={`gap-${item.from}`} className="timeline__item timeline__item--gap">
            <StatusBadge
              signature={ABSENCE_SIGNATURES.missingEvidence}
              detail={
                item.from === item.to
                  ? `Event ${item.from} was not received. Whether that step ran is unknown.`
                  : `Events ${item.from} to ${item.to} were not received. Whether those steps ran is unknown.`
              }
            />
          </li>
        ),
      )}
    </ol>
  );
};
