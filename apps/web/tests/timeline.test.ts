import assert from "node:assert/strict";
import test from "node:test";

import {
  mergeEvents,
  mergeTimelinePage,
  type Timeline,
  type TimelineEvent,
} from "../lib/timeline";

function event(
  sequence: number,
  source: string,
  id = `event-${sequence}`,
): TimelineEvent {
  return {
    event_id: id,
    sequence_no: sequence,
    event_type: `event.${sequence}`,
    occurred_at: "2026-12-08T00:00:00Z",
    source_component: source,
    attempt_origin: "AGENT",
    link_method: "EXPLICIT",
    confidence: "HIGH",
    effect_id: null,
    attributes: {},
  };
}

const firstPage: Timeline = {
  run_id: "run-1",
  lanes: [
    { lane: "agent", events: [event(1, "agent")] },
    { lane: "mcp", events: [event(2, "mcp_server")] },
    { lane: "backend", events: [] },
  ],
  has_more: true,
  next_after_sequence: 2,
};

test("mergeTimelinePage appends page events into their lanes and dedupes", () => {
  const secondPage: Timeline = {
    run_id: "run-1",
    lanes: [
      { lane: "agent", events: [] },
      { lane: "mcp", events: [] },
      { lane: "backend", events: [event(3, "payment_simulator")] },
    ],
    has_more: false,
    next_after_sequence: 3,
  };
  const merged = mergeTimelinePage(firstPage, secondPage);
  assert.deepEqual(
    merged.lanes.map((lane) => lane.events.map((item) => item.sequence_no)),
    [[1], [2], [3]],
  );
  assert.equal(merged.has_more, false);
  assert.equal(merged.next_after_sequence, 3);

  const retried = mergeTimelinePage(merged, secondPage);
  assert.deepEqual(
    retried.lanes.map((lane) => lane.events.map((item) => item.sequence_no)),
    [[1], [2], [3]],
  );
});

test("mergeEvents keeps order and drops duplicate event ids", () => {
  const merged = mergeEvents(
    [event(1, "agent")],
    [event(1, "agent"), event(2, "mcp_server")],
  );
  assert.deepEqual(
    merged.map((item) => item.event_id),
    ["event-1", "event-2"],
  );
});
