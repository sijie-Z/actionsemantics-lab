import assert from "node:assert/strict";
import test from "node:test";

import events from "../app/demo/data/events.json";
import report from "../app/demo/data/report.json";
import { DEMO_DATASETS } from "../app/demo/data/datasets";
import { laneForSource } from "../lib/lanes";

test("demo index contains fail, pass and UNKNOWN datasets", () => {
  assert.deepEqual(
    DEMO_DATASETS.map((dataset) => dataset.report.result),
    ["FAIL", "PASS", "UNKNOWN"],
  );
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
      knownLanes.includes(laneForSource(event.source_component)),
      `unmapped source: ${event.source_component}`,
    );
  }
});

for (const dataset of DEMO_DATASETS) {
  test(`demo dataset ${dataset.id} is internally consistent and safe`, () => {
    const serialized = JSON.stringify({
      report: dataset.report,
      events: dataset.events,
    });
    assert.doesNotMatch(serialized, /(token|password|secret|api[_-]?key)/i);
    assert.doesNotMatch(serialized, /https?:\/\//);
    for (const event of dataset.events) {
      assert.equal(event.run_id, dataset.report.run_id);
      assert.ok(
        ["agent", "mcp", "backend"].includes(
          laneForSource(event.source_component),
        ),
        `unmapped source: ${event.source_component}`,
      );
    }
    const sequences = dataset.events.map((event) => event.sequence_no);
    for (let index = 1; index < sequences.length; index += 1) {
      assert.ok(sequences[index] > sequences[index - 1]);
    }
    assert.equal(
      dataset.report.correlation_summary.linked_events,
      dataset.events.filter((event) => event.link_method !== "UNKNOWN").length,
    );
    assert.equal(
      dataset.report.correlation_summary.unknown_links,
      dataset.events.filter((event) => event.link_method === "UNKNOWN").length,
    );
    assert.equal(
      dataset.report.limitations.some((line) => line.includes("FAIL verdict")),
      dataset.report.result === "FAIL",
    );
  });
}
