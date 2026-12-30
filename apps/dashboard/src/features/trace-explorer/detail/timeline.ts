import type { MissingEvent, TraceEvent } from "../../../types/traces";

/**
 * Finding missing events in a trace's timeline.
 *
 * Two kinds of gap exist:
 * - An internal gap sits between received events. It is found from the sequence numbers alone.
 * - A trailing gap sits after the last event received. Sequence numbers cannot show it, because
 *   nothing follows it. It is found from the evidence the API records about what to expect:
 *   the expected event count (TRX-03) and the list of expected events that did not arrive
 *   (TRD-82).
 *
 * A missing event is evidence of an incomplete trace, so it is shown and never closed up. When
 * the API records nothing about what to expect, the timeline says so; it does not claim the
 * trace is complete.
 */

export type ExpectedEvents = {
  /** The expected total number of events (TRX-03), or null when the API did not say. */
  count: number | null;
  /** Expected events that did not arrive (TRD-82), or null when the API did not say. */
  missing: MissingEvent[] | null;
};

export type TimelineItem =
  | { kind: "event"; event: TraceEvent }
  /** `eventTypes` is present only when the API names the type of every event in the range. */
  | { kind: "gap"; from: number; to: number; eventTypes?: string[] }
  /** Listed missing events that carry no sequence number, so they cannot be placed. */
  | { kind: "unplaced"; eventTypes: Array<string | null> };

export type CompletenessState =
  /** Every expected event arrived, and the API recorded what to expect. */
  | "complete"
  /** At least one expected event did not arrive. */
  | "incomplete"
  /** The API recorded nothing about what to expect, or an event could not be read. */
  | "unknown"
  /** What the API recorded contradicts the events received. */
  | "inconsistent";

export type TimelineAnalysis = {
  items: TimelineItem[];
  state: CompletenessState;
  /** The expected total, when the API recorded it and it is usable. */
  expectedCount: number | null;
  received: number;
  /** The highest sequence number among the events received (0 when none). */
  highestSequence: number;
  /** How many events are shown as missing: gap sizes plus unplaced entries, each counted once. */
  missingCount: number;
  /** Why the state is "inconsistent". */
  inconsistency?: "count-below-highest" | "listed-but-all-present";
};

const NO_EXPECTATION: ExpectedEvents = { count: null, missing: null };

/** Group sorted sequence numbers into contiguous ranges. */
const toRanges = (sequences: number[]): Array<{ from: number; to: number }> => {
  const ranges: Array<{ from: number; to: number }> = [];
  for (const sequence of sequences) {
    const last = ranges[ranges.length - 1];
    if (last && sequence === last.to + 1) last.to = sequence;
    else ranges.push({ from: sequence, to: sequence });
  }
  return ranges;
};

/**
 * The listed events with no sequence number that are missing beyond what the gaps already show.
 *
 * Without a usable expected count, nothing else accounts for them, so each counts once. With one,
 * the number of missing events is already fixed at `count - received`; the positioned gaps are
 * part of that total, and an unplaced event can only be one of the events left over. Counting it
 * on top of a gap that already covers it would count the same missing event twice.
 */
const unplacedStillMissing = (
  unplaced: Array<string | null>,
  deficitNotYetShown: number | null,
): Array<string | null> =>
  deficitNotYetShown === null ? unplaced : unplaced.slice(0, Math.max(0, deficitNotYetShown));

export const analyzeTimeline = (
  events: TraceEvent[],
  expected: ExpectedEvents = NO_EXPECTATION,
  unreadableEvents = 0,
): TimelineAnalysis => {
  const highestSequence = events.reduce((highest, event) => Math.max(highest, event.sequenceNumber), 0);
  const listed = expected.missing ?? [];

  const typeAt = new Map<number, string>();
  for (const entry of listed) {
    if (entry.sequenceNumber !== null && entry.eventType) typeAt.set(entry.sequenceNumber, entry.eventType);
  }

  const gapItem = (from: number, to: number): TimelineItem => {
    const types: string[] = [];
    for (let sequence = from; sequence <= to; sequence += 1) {
      const type = typeAt.get(sequence);
      if (!type) return { kind: "gap", from, to };
      types.push(type);
    }
    return { kind: "gap", from, to, eventTypes: types };
  };

  const items: TimelineItem[] = [];
  let next = 1;
  for (const event of events) {
    if (event.sequenceNumber > next) items.push(gapItem(next, event.sequenceNumber - 1));
    items.push({ kind: "event", event });
    next = event.sequenceNumber + 1;
  }

  // An expected total below the highest sequence received cannot be right, so it is not used.
  const countBelowHighest = expected.count !== null && expected.count < highestSequence;
  const usableCount = expected.count !== null && !countBelowHighest ? expected.count : null;

  const trailing = new Set<number>();
  for (let sequence = highestSequence + 1; usableCount !== null && sequence <= usableCount; sequence += 1) {
    trailing.add(sequence);
  }
  for (const entry of listed) {
    if (entry.sequenceNumber !== null && entry.sequenceNumber > highestSequence) trailing.add(entry.sequenceNumber);
  }
  for (const range of toRanges([...trailing].sort((left, right) => left - right))) {
    items.push(gapItem(range.from, range.to));
  }

  const positionedMissing = items.reduce(
    (total, item) => (item.kind === "gap" ? total + (item.to - item.from + 1) : total),
    0,
  );
  const unplaced = unplacedStillMissing(
    listed.filter((entry) => entry.sequenceNumber === null).map((entry) => entry.eventType),
    usableCount === null ? null : usableCount - events.length - positionedMissing,
  );
  if (unplaced.length > 0) items.push({ kind: "unplaced", eventTypes: unplaced });

  // Every missing event is counted once: positioned gaps by their size, unplaced entries one each.
  const missingCount = positionedMissing + unplaced.length;

  const nothingRecorded = expected.count === null && expected.missing === null;
  const base = { items, expectedCount: usableCount, received: events.length, highestSequence, missingCount };

  if (missingCount > 0) return { ...base, state: "incomplete" };
  if (countBelowHighest) return { ...base, state: "inconsistent", inconsistency: "count-below-highest" };
  // The API lists missing events, yet nothing in the timeline accounts for them.
  if (listed.length > 0) return { ...base, state: "inconsistent", inconsistency: "listed-but-all-present" };
  if (nothingRecorded || unreadableEvents > 0) return { ...base, state: "unknown" };
  return { ...base, state: "complete" };
};

/** The timeline items alone, for callers that do not need the completeness summary. */
export const buildTimeline = (events: TraceEvent[], expected: ExpectedEvents = NO_EXPECTATION): TimelineItem[] =>
  analyzeTimeline(events, expected).items;
