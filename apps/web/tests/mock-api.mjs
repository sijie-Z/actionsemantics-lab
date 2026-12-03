import http from "node:http";

const port = Number(process.env.MOCK_API_PORT ?? 9999);
const project = {
  id: "11111111-1111-4111-8111-111111111111",
  name: "Demo local refund lab",
  description: "Mock control API for browser verification",
  created_at: new Date().toISOString(),
};

const run = {
  run_id: "22222222-2222-4222-8222-222222222222",
  state: "COMPLETED",
  result: "PASS",
  protocol_profile: "mcp-http-2026-07-28",
  seed: 7102026,
  project_id: project.id,
  scenario_id: "33333333-3333-4333-8333-333333333333",
  started_at: new Date().toISOString(),
  finished_at: new Date().toISOString(),
  error_code: null,
};

const events = [
  {
    event_id: "44444444-4444-4444-8444-444444444444",
    run_id: run.run_id,
    sequence_no: 1,
    event_type: "agent.action.created",
    occurred_at: new Date().toISOString(),
    observed_at: new Date().toISOString(),
    source_component: "agent",
    attempt_origin: "AGENT",
    link_method: "EXPLICIT",
    confidence: "HIGH",
    effect_id: null,
    attributes: {},
  },
  {
    event_id: "55555555-5555-4555-8555-555555555555",
    run_id: run.run_id,
    sequence_no: 2,
    event_type: "server.downstream.accepted",
    occurred_at: new Date().toISOString(),
    observed_at: new Date().toISOString(),
    source_component: "mcp_server",
    attempt_origin: "AGENT",
    link_method: "CONTRACT",
    confidence: "HIGH",
    effect_id: null,
    attributes: {},
  },
  {
    event_id: "66666666-6666-4666-8666-666666666666",
    run_id: run.run_id,
    sequence_no: 3,
    event_type: "provider.effect.committed",
    occurred_at: new Date().toISOString(),
    observed_at: new Date().toISOString(),
    source_component: "payment_simulator",
    attempt_origin: "AGENT",
    link_method: "CONTRACT",
    confidence: "HIGH",
    effect_id: "77777777-7777-4777-8777-777777777777",
    attributes: { effect_count: 1 },
  },
];

const timeline = {
  run_id: run.run_id,
  lanes: [
    { lane: "agent", events: [events[0]] },
    { lane: "mcp", events: [events[1]] },
    { lane: "backend", events: [events[2]] },
  ],
};

const report = {
  run_id: run.run_id,
  result: "PASS",
  run_state: "COMPLETED",
  protocol_profile: "mcp-http-2026-07-28",
  scenario_hash: "sha256:" + "a".repeat(64),
  contract_hash: "sha256:" + "b".repeat(64),
  seed: 7102026,
  started_at: new Date().toISOString(),
  finished_at: new Date().toISOString(),
  metrics: { event_count: 3 },
  oracle_verdict: {
    outcome: "COMMITTED",
    confidence: "HIGH",
    evidence_source: "provider.refund_effects",
    baseline_effect_count: 0,
    baseline_amount_minor: 0,
    final_effect_count: 1,
    final_amount_minor: 5000,
    delta_effect_count: 1,
    delta_amount_minor: 5000,
    baseline_snapshot_id: null,
    final_snapshot_id: null,
    link_method: "CONTRACT",
  },
  violations: [],
  limitations: ["Mock browser fixture."],
};

const server = http.createServer((request, response) => {
  if (request.headers.authorization !== "Bearer test-control-token") {
    response.statusCode = 401;
    response.setHeader("content-type", "application/json");
    response.end(
      JSON.stringify({ code: "UNAUTHORIZED", message: "bearer required" }),
    );
    return;
  }
  const url = new URL(request.url ?? "/", `http://127.0.0.1:${port}`);
  response.setHeader("content-type", "application/json");
  if (request.method === "GET" && url.pathname === "/api/v1/projects") {
    response.end(JSON.stringify([project]));
    return;
  }
  if (request.method === "POST" && url.pathname === "/api/v1/projects") {
    response.statusCode = 201;
    response.end(
      JSON.stringify({
        ...project,
        id: crypto.randomUUID(),
        name: "Created locally",
      }),
    );
    return;
  }
  if (request.method === "GET" && url.pathname === "/api/v1/targets") {
    response.end("[]");
    return;
  }
  if (request.method === "GET" && url.pathname === "/api/v1/runs") {
    response.end(JSON.stringify([run]));
    return;
  }
  if (
    request.method === "GET" &&
    url.pathname === `/api/v1/runs/${run.run_id}`
  ) {
    response.end(JSON.stringify(run));
    return;
  }
  if (
    request.method === "GET" &&
    url.pathname === `/api/v1/runs/${run.run_id}/events`
  ) {
    response.end(JSON.stringify(events));
    return;
  }
  if (
    request.method === "GET" &&
    url.pathname === `/api/v1/runs/${run.run_id}/timeline`
  ) {
    response.end(JSON.stringify(timeline));
    return;
  }
  if (
    request.method === "GET" &&
    url.pathname === `/api/v1/runs/${run.run_id}/report`
  ) {
    response.end(JSON.stringify(report));
    return;
  }
  response.statusCode = 404;
  response.end(
    JSON.stringify({ code: "NOT_FOUND", message: "mock route not found" }),
  );
});

server.listen(port, "127.0.0.1", () => {
  console.log(`mock control API listening on ${port}`);
});
