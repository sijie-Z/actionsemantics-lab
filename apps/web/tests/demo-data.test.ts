import assert from "node:assert/strict";
import test from "node:test";

import events from "../app/demo/data/events.json";
import report from "../app/demo/data/report.json";

const LANE_BY_SOURCE = {
  agent: "agent",
  mcp_server: "mcp",
  proxy: "mcp",
  client: "mcp",
  payment_simulator: "backend",
  business_backend: "backend",
  oracle: "backend",
  orchestrator: "backend",
} as const;

test("demo report is the FAIL run with two committed effects", () => {
  assert.equal(report.result, "FAIL");
  assert.equal(report.oracle_verdict.final_effect_count, 2);
});

test("demo events share the report run and use strictly increasing sequences", () => {
  assert.equal(events.length, 14);
  for (const event of events) {
    assert.equal(event.run_id, report.run_id);
  }
  const sequences = events.map((event) => event.sequence_no);
  for (let index = 1; index < sequences.length; index += 1) {
    assert.ok(
      sequences[index] > sequences[index - 1],
      `sequence ${sequences[index]} is not greater than ${sequences[index - 1]}`,
    );
  }
});

test("every event source maps to a known timeline lane", () => {
  const knownLanes = ["agent", "mcp", "backend"];
  for (const event of events) {
    assert.ok(
      Object.hasOwn(LANE_BY_SOURCE, event.source_component),
      `unmapped source: ${event.source_component}`,
    );
    const lane =
      LANE_BY_SOURCE[event.source_component as keyof typeof LANE_BY_SOURCE];
    assert.ok(knownLanes.includes(lane));
  }
});

test("demo data contains no secret-like keys or values", () => {
  const serialized = JSON.stringify({ report, events });
  assert.doesNotMatch(serialized, /(token|password|secret|api[_-]?key)/i);
});

test("demo data requires no live HTTP endpoints", () => {
  const serialized = JSON.stringify({ report, events });
  assert.doesNotMatch(serialized, /https?:\/\//);
});
