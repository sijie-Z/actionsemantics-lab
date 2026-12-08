export type TimelineEvent = {
  event_id: string;
  sequence_no: number;
  event_type: string;
  occurred_at: string;
  source_component: string;
  attempt_origin: string;
  link_method: string;
  confidence: string;
  effect_id: string | null;
  attributes: Record<string, unknown>;
};

export type TimelineLaneName = "agent" | "mcp" | "backend";

export type TimelineLane = {
  lane: TimelineLaneName;
  events: TimelineEvent[];
};

export type Timeline = {
  run_id: string;
  lanes: TimelineLane[];
  after_sequence?: number;
  limit?: number;
  has_more?: boolean;
  next_after_sequence?: number;
};

/**
 * Append one server page to an already-loaded timeline.
 *
 * The API pages by global `sequence_no`, so a page can contain events for any
 * lane. Events are deduplicated by `event_id` in case a page boundary is
 * retried, and the page's `has_more`/`next_after_sequence` replace the current
 * cursor values.
 */
export function mergeTimelinePage(current: Timeline, page: Timeline): Timeline {
  const seen = new Set(
    current.lanes.flatMap((lane) => lane.events.map((event) => event.event_id)),
  );
  const lanes = current.lanes.map((lane) => {
    const incoming =
      page.lanes.find((candidate) => candidate.lane === lane.lane)?.events ??
      [];
    const fresh = incoming.filter((event) => !seen.has(event.event_id));
    return { ...lane, events: [...lane.events, ...fresh] };
  });
  return {
    ...current,
    lanes,
    has_more: page.has_more ?? false,
    next_after_sequence:
      page.next_after_sequence ?? current.next_after_sequence,
  };
}

/** Merge a page's events into the raw event list without duplicates. */
export function mergeEvents(
  current: TimelineEvent[],
  incoming: TimelineEvent[],
): TimelineEvent[] {
  const seen = new Set(current.map((event) => event.event_id));
  return [...current, ...incoming.filter((event) => !seen.has(event.event_id))];
}
