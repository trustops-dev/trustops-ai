import { ABSENCE_SIGNATURES, ACTION_SIGNATURES, StatusBadge } from "../../../components/ui/status-badge";
import type { TraceEvent } from "../../../types/traces";
import { formatLatency, formatTimestamp, humanizeEnum } from "../format";
import { EVENT_TYPE_LABELS, actionStateOf } from "./action-state";
import { EventDetails } from "./event-details";
import { analyzeTimeline, type ExpectedEvents, type TimelineItem } from "./timeline";

export { buildTimeline } from "./timeline";

const labelFor = (eventType: string): string => EVENT_TYPE_LABELS[eventType] ?? humanizeEnum(eventType);

const joinWithAnd = (labels: string[]): string =>
  labels.length <= 1 ? (labels[0] ?? "") : `${labels.slice(0, -1).join(", ")} and ${labels[labels.length - 1]}`;

/**
 * What a gap says. If an event could not be read, a gap may be that event rather than one that
 * never arrived, so the wording says either is possible instead of claiming it was not received.
 */
const gapMessage = (item: Extract<TimelineItem, { kind: "gap" }>, unreadableEvents: number): string => {
  const single = item.from === item.to;
  const subject = single ? `Event ${item.from}` : `Events ${item.from} to ${item.to}`;
  const types = item.eventTypes ? ` (${item.eventTypes.map(labelFor).join(", ")})` : "";
  const verb = single ? "was" : "were";
  const how = unreadableEvents > 0 ? "not received or could not be read" : "not received";
  const consequence = single ? "Whether that step ran is unknown." : "Whether those steps ran is unknown.";
  return `${subject}${types} ${verb} ${how}. ${consequence}`;
};

const unplacedMessage = (item: Extract<TimelineItem, { kind: "unplaced" }>): string => {
  const count = item.eventTypes.length;
  const single = count === 1;
  const consequence = single ? "Whether that step ran is unknown." : "Whether those steps ran is unknown.";
  const known = item.eventTypes.filter((type): type is string => type !== null);
  if (known.length === count) {
    const labels = joinWithAnd(known.map(labelFor));
    return single
      ? `Expected ${labels} event was not received. ${consequence}`
      : `Expected ${labels} events were not received. ${consequence}`;
  }
  return single
    ? `1 expected event (type not recorded) was not received. ${consequence}`
    : `${count} expected events (types not all recorded) were not received. ${consequence}`;
};

const EventItem = ({ event }: { event: TraceEvent }) => {
  const label = labelFor(event.eventType);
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

type EventListProps = {
  events: TraceEvent[];
  /** What the API recorded about the events to expect. Without it, only internal gaps show. */
  expected?: ExpectedEvents;
  /** How many events the API returned that could not be read. */
  unreadableEvents?: number;
};

export const EventList = ({ events, expected, unreadableEvents = 0 }: EventListProps) => {
  const { items } = analyzeTimeline(events, expected, unreadableEvents);
  return (
    <ol className="timeline" aria-label="Trace events in order">
      {items.map((item) => {
        if (item.kind === "event") return <EventItem key={item.event.eventId} event={item.event} />;
        const key = item.kind === "gap" ? `gap-${item.from}` : "gap-unplaced";
        return (
          <li key={key} className="timeline__item timeline__item--gap">
            <StatusBadge
              signature={ABSENCE_SIGNATURES.missingEvidence}
              detail={item.kind === "gap" ? gapMessage(item, unreadableEvents) : unplacedMessage(item)}
            />
          </li>
        );
      })}
    </ol>
  );
};
