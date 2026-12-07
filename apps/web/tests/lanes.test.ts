import assert from "node:assert/strict";
import test from "node:test";

import { DEMO_DATASETS } from "../app/demo/data/datasets";
import { laneForSource } from "../lib/lanes";

test("lane mapping matches the Control API timeline partition", () => {
  for (const source of ["agent", "client", "client_sdk", "test_driver"]) {
    assert.equal(laneForSource(source), "agent", source);
  }
  for (const source of ["proxy", "mcp_server"]) {
    assert.equal(laneForSource(source), "mcp", source);
  }
  for (const source of [
    "payment_simulator",
    "business_backend",
    "oracle",
    "orchestrator",
  ]) {
    assert.equal(laneForSource(source), "backend", source);
  }
});

test("unknown producers fall into the backend lane instead of being dropped", () => {
  for (const source of ["future_component", "external_sidecar", ""]) {
    assert.equal(laneForSource(source), "backend", source);
  }
});

test("every demo event lands in exactly one lane", () => {
  for (const dataset of DEMO_DATASETS) {
    const counts = { agent: 0, mcp: 0, backend: 0 };
    for (const event of dataset.events) {
      counts[laneForSource(event.source_component)] += 1;
    }
    assert.equal(
      counts.agent + counts.mcp + counts.backend,
      dataset.events.length,
      dataset.id,
    );
  }
});
