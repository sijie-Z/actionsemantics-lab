import http from "node:http";

// Fixed timestamps keep browser-check screenshots stable between runs.
const MOCK_NOW = "2026-12-08T00:00:00.000Z";

const port = Number(process.env.MOCK_API_PORT ?? 9999);
const project = {
  id: "11111111-1111-4111-8111-111111111111",
  name: "Demo local refund lab",
  description: "Mock control API for browser verification",
  created_at: MOCK_NOW,
};

const run = {
  run_id: "22222222-2222-4222-8222-222222222222",
  state: "COMPLETED",
  result: "PASS",
  protocol_profile: "mcp-http-2026-07-28",
  seed: 7102026,
  project_id: project.id,
  scenario_id: "33333333-3333-4333-8333-333333333333",
  started_at: MOCK_NOW,
  finished_at: MOCK_NOW,
  error_code: null,
};

const events = [
  {
    event_id: "44444444-4444-4444-8444-444444444444",
    run_id: run.run_id,
    sequence_no: 1,
    event_type: "agent.action.created",
    occurred_at: MOCK_NOW,
    observed_at: MOCK_NOW,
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
    occurred_at: MOCK_NOW,
    observed_at: MOCK_NOW,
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
    occurred_at: MOCK_NOW,
    observed_at: MOCK_NOW,
    source_component: "payment_simulator",
    attempt_origin: "AGENT",
    link_method: "CONTRACT",
    confidence: "HIGH",
    effect_id: "77777777-7777-4777-8777-777777777777",
    attributes: { effect_count: 1 },
  },
];

const verdicts = [
  {
    verdict_id: "88888888-8888-4888-8888-888888888888",
    version: 1,
    status: "UNKNOWN",
    reason: "finalize",
    oracle_snapshot_id: null,
    event_watermark: 3,
    contract_hash: "mock-contract-hash",
    issued_at: MOCK_NOW,
    supersedes_verdict_id: null,
  },
  {
    verdict_id: "99999999-9999-4999-8999-999999999999",
    version: 2,
    status: "PASS",
    reason: "finalize",
    oracle_snapshot_id: null,
    event_watermark: 3,
    contract_hash: "mock-contract-hash",
    issued_at: MOCK_NOW,
    supersedes_verdict_id: "88888888-8888-4888-8888-888888888888",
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
  started_at: MOCK_NOW,
  finished_at: MOCK_NOW,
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

const unknownRun = {
  ...run,
  run_id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  state: "COMPLETED",
  result: "UNKNOWN",
};

const unknownEvents = [
  {
    ...events[0],
    event_id: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
    run_id: unknownRun.run_id,
    event_type: "agent.action.created",
  },
  {
    ...events[2],
    event_id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
    run_id: unknownRun.run_id,
    event_type: "custom.provider.effect.unknown",
    link_method: "UNKNOWN",
    confidence: "UNKNOWN",
    effect_id: null,
    attributes: { outcome: "IN_FLIGHT", confidence: "UNKNOWN" },
  },
];

const unknownTimeline = {
  run_id: unknownRun.run_id,
  lanes: [
    { lane: "agent", events: [unknownEvents[0]] },
    { lane: "mcp", events: [] },
    { lane: "backend", events: [unknownEvents[1]] },
  ],
};

const errorRun = {
  ...run,
  run_id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
  state: "ERROR",
  result: "UNKNOWN",
  error_code: "WORKER_TRANSPORT_ERROR",
};

const pagedRun = {
  ...run,
  run_id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
  state: "COMPLETED",
  result: "PASS",
};

const pagedEvents = [
  {
    ...events[0],
    event_id: "f0000000-0000-4000-8000-000000000001",
    run_id: pagedRun.run_id,
    sequence_no: 1,
  },
  {
    ...events[2],
    event_id: "f0000000-0000-4000-8000-000000000002",
    run_id: pagedRun.run_id,
    sequence_no: 2,
  },
];

const pagedReport = { ...report, run_id: pagedRun.run_id };

const unknownReport = {
  ...report,
  run_id: unknownRun.run_id,
  result: "UNKNOWN",
  metrics: { event_count: 2 },
  oracle_verdict: {
    ...report.oracle_verdict,
    outcome: "IN_FLIGHT",
    confidence: "UNKNOWN",
    final_effect_count: 0,
    final_amount_minor: null,
    delta_effect_count: null,
    delta_amount_minor: null,
    link_method: "UNKNOWN",
  },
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
  if (request.method === "GET" && url.pathname === "/api/v1/matrix") {
    response.end(
      JSON.stringify({
        rows: [
          {
            project_id: project.id,
            protocol_profile: "mcp-http-2026-07-28",
            agent_adapter: "scripted",
            model_provider: "none",
            model_name: "none",
            target_environment: "local",
            contract_id: "refund-local-v1",
            contract_version: 1,
            faults: "drop_before_forward",
            idempotency_policy: "omit",
            reconciliation_policy: "blind_retry",
            total: 1,
            pass: 1,
            fail: 0,
            unknown: 0,
            error: 0,
            other: 0,
          },
        ],
        total_runs: 1,
      }),
    );
    return;
  }
  const fixtures = {
    [run.run_id]: { run, events, timeline, report, verdicts },
    [unknownRun.run_id]: {
      run: unknownRun,
      events: unknownEvents,
      timeline: unknownTimeline,
      report: unknownReport,
      verdicts: [verdicts[0]],
    },
    [pagedRun.run_id]: {
      run: pagedRun,
      events: pagedEvents,
      timeline,
      report: pagedReport,
      verdicts,
    },
  };
  const revokeMatch = url.pathname.match(
    /^\/api\/v1\/runs\/([0-9a-f-]{36})\/capabilities\/revoke$/,
  );
  if (request.method === "POST" && revokeMatch) {
    response.end(
      JSON.stringify({
        run_id: revokeMatch[1],
        requested: ["mcp_server", "payment_simulator", "oracle"],
        revoked: [{ producer: "mcp_server", revoked_at: MOCK_NOW }],
        already_revoked: [
          { producer: "payment_simulator", revoked_at: MOCK_NOW },
        ],
        missing: ["oracle"],
      }),
    );
    return;
  }
  const runMatch = url.pathname.match(
    /^\/api\/v1\/runs\/([0-9a-f-]{36})(?:\/(events|timeline|report|verdicts))?$/,
  );
  if (request.method === "GET" && runMatch) {
    if (runMatch[1] === errorRun.run_id) {
      response.statusCode = 500;
      response.end(
        JSON.stringify({
          code: "INTERNAL",
          message: "simulated control API failure",
        }),
      );
      return;
    }
    if (runMatch[1] === pagedRun.run_id && runMatch[2] === "timeline") {
      const after = Number(url.searchParams.get("after_sequence") ?? "0");
      const firstPage = after < 1;
      response.end(
        JSON.stringify({
          run_id: pagedRun.run_id,
          lanes: [
            {
              lane: "agent",
              events: firstPage ? [pagedEvents[0]] : [],
            },
            { lane: "mcp", events: [] },
            {
              lane: "backend",
              events: firstPage ? [] : [pagedEvents[1]],
            },
          ],
          after_sequence: after,
          limit: 1000,
          has_more: firstPage,
          next_after_sequence: firstPage ? 1 : 2,
        }),
      );
      return;
    }
    const fixture = fixtures[runMatch[1]];
    if (!fixture) {
      response.statusCode = 404;
      response.end(
        JSON.stringify({ code: "NOT_FOUND", message: "run not found" }),
      );
      return;
    }
    const suffix = runMatch[2];
    const payload = suffix ? fixture[suffix] : fixture.run;
    response.end(JSON.stringify(payload));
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
