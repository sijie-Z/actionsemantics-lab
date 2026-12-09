import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { chromium } from "playwright-core";

const base = process.env.UI_BASE_URL ?? "http://127.0.0.1:3000";
const bootstrap =
  process.env.UI_BOOTSTRAP_TOKEN ??
  "local-only-generate-a-different-random-32-byte-secret";
const outputDir = path.resolve(process.cwd(), "../../_GATE_EVIDENCE/raw");
const runSuffix = Date.now().toString(36);

function which(command) {
  try {
    const resolved = execFileSync("which", [command], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
    return resolved.length > 0 ? resolved : null;
  } catch {
    return null;
  }
}

function chromiumPath() {
  const explicit = process.env.PLAYWRIGHT_CHROMIUM ?? process.env.CHROME_PATH;
  if (explicit) {
    if (!fs.existsSync(explicit)) {
      throw new Error(
        `PLAYWRIGHT_CHROMIUM/CHROME_PATH points to a missing file: ${explicit}`,
      );
    }
    return explicit;
  }

  const candidates = [];
  if (process.platform === "win32") {
    const root = path.join(process.env.LOCALAPPDATA ?? "", "ms-playwright");
    for (const revision of [
      "chromium-1248",
      "chromium-1243",
      "chromium-1208",
    ]) {
      for (const folder of ["chrome-win64", "chrome-win"]) {
        candidates.push(path.join(root, revision, folder, "chrome.exe"));
      }
    }
  } else {
    candidates.push(
      "/usr/bin/google-chrome",
      "/usr/bin/google-chrome-stable",
      "/usr/bin/chromium",
      "/usr/bin/chromium-browser",
    );
    for (const command of [
      "google-chrome",
      "google-chrome-stable",
      "chromium",
      "chromium-browser",
      "chrome",
    ]) {
      const resolved = which(command);
      if (resolved) candidates.push(resolved);
    }
  }

  for (const candidate of candidates) {
    if (candidate && fs.existsSync(candidate)) return candidate;
  }
  throw new Error(
    `No Chromium/Chrome executable found (platform ${process.platform}); ` +
      `searched: ${candidates.join(", ") || "(none)"}. ` +
      "Set PLAYWRIGHT_CHROMIUM or CHROME_PATH to a browser executable.",
  );
}

const browser = await chromium.launch({
  executablePath: chromiumPath(),
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } });
try {
  await page.goto(`${base}/login`, { waitUntil: "networkidle" });
  await page.fill("#bootstrap", bootstrap);
  await Promise.all([
    page.waitForURL(`${base}/`, { timeout: 20000 }),
    page.click('button[type="submit"]'),
  ]);
  await page.waitForSelector("h1:has-text('Workspace')", { timeout: 20000 });

  await page.fill("#project-name", `Gate6 real stack ${runSuffix}`);
  await page.click("button:has-text('Create project')");
  await page.waitForFunction(
    (name) =>
      [...document.querySelectorAll("#project-select option")].some((option) =>
        option.textContent?.includes(name),
      ),
    `Gate6 real stack ${runSuffix}`,
    { timeout: 20000 },
  );

  await page.fill("#target-name", "compose-mcp");
  await page.fill("#target-endpoint", "http://mcp:58001/mcp");
  await page.selectOption("#target-environment", "docker_compose");
  await page.click("button:has-text('Register target')");
  await page.waitForSelector("text=1 registered target", { timeout: 20000 });

  await page.click("button:has-text('Validate and create contract')");
  await page.waitForSelector(".badge:has-text('refund-local-v1')", {
    timeout: 20000,
  });

  await page.click("button:has-text('Create scenario')");
  await page.waitForSelector(
    "button:has-text('Start scripted run'):not([disabled])",
    {
      timeout: 20000,
    },
  );
  await page.click("button:has-text('Start scripted run')");
  await page.waitForURL(/\/runs\/[0-9a-f-]{36}$/, { timeout: 20000 });
  await page.waitForSelector("text=provider.effect.committed", {
    timeout: 30000,
  });
  // The run page contains static prose mentioning PASS; wait for the exact
  // headline badge and the Oracle final-effect row, not a substring.
  await page.waitForFunction(
    () => document.querySelector("h1 .badge")?.textContent?.trim() === "PASS",
    undefined,
    { timeout: 30000 },
  );
  await page.waitForFunction(
    () =>
      [...document.querySelectorAll("table tr")].some(
        (row) =>
          row.querySelector("th")?.textContent?.trim() === "Final effects" &&
          row.querySelector("td")?.textContent?.trim() === "1",
      ),
    undefined,
    { timeout: 30000 },
  );
  await page.waitForFunction(
    () =>
      [...document.querySelectorAll("table tr")].some(
        (row) =>
          row.querySelector("th")?.textContent?.trim() === "Contract result" &&
          row.querySelector("td")?.textContent?.trim() === "PASS",
      ),
    undefined,
    { timeout: 30000 },
  );
  // Three-lane timeline: each lane lists events and the backend lane carries
  // the committed provider effect.
  assert.equal(await page.locator(".lane").count(), 3);
  for (let index = 0; index < 3; index += 1) {
    const lane = page.locator(".lane").nth(index);
    assert.match(
      (await lane.locator("h3").innerText()).trim(),
      /^(agent|mcp|backend)$/i,
    );
    assert.ok(
      (await lane.locator("button.event").count()) > 0,
      "each lane must list events",
    );
  }
  const committedLane = page
    .locator(".lane")
    .filter({ hasText: "provider.effect.committed" });
  assert.equal(await committedLane.count(), 1);
  assert.match(
    (await committedLane.locator("h3").innerText()).trim(),
    /backend/i,
  );
  // Every report artifact is reachable from the run page.
  for (const label of [
    "JSON evidence",
    "HTML evidence",
    "JUnit XML",
    "Pytest case",
  ]) {
    assert.equal(
      await page.locator(`a:has-text("${label}")`).count(),
      1,
      label,
    );
  }
  await page.waitForFunction(
    () =>
      [...document.querySelectorAll("table tr")].some(
        (row) =>
          row.querySelector("th")?.textContent?.trim() === "Isolation" &&
          row
            .querySelector("td")
            ?.textContent?.includes("separate provider instance"),
      ),
    undefined,
    { timeout: 30000 },
  );
  const screenshotPath = path.join(outputDir, "ui-real-run-ci.png");
  await page.screenshot({ path: screenshotPath, fullPage: true });
  const body = await page.locator("body").innerText();
  assert.match(body, /provider\.effect\.committed/);
  assert.match(body, /COMMITTED/);
  const headlineBadge = await page.locator("h1 .badge").innerText();
  assert.equal(headlineBadge.trim(), "PASS");

  // Q17: replay through the UI. The compose stack runs with
  // ASL_COMPONENT_EVIDENCE=true, so run creation registers the payment
  // evidence channel with the internal token and fails closed (503) if it
  // cannot. The source run must therefore carry component_evidence_required,
  // and the replay must restore it, re-register the channel and pass again.
  const sourceRunId = page.url().split("/").pop();
  const fetchRunJson = (runId) =>
    page.evaluate(async (id) => {
      const response = await fetch(`/api/control/runs/${id}`);
      if (!response.ok) {
        throw new Error(`run fetch failed: ${response.status}`);
      }
      return response.json();
    }, runId);

  const sourceRunJson = await fetchRunJson(sourceRunId);
  assert.equal(
    sourceRunJson.config_snapshot?.component_evidence_required,
    true,
    "compose run must require component evidence",
  );

  await page.waitForSelector("button:has-text('Replay'):not([disabled])", {
    timeout: 20000,
  });
  await page.click("button:has-text('Replay')");
  await page.waitForURL(
    (url) =>
      /^\/runs\/[0-9a-f-]{36}$/.test(url.pathname) &&
      url.pathname.split("/").pop() !== sourceRunId,
    { timeout: 30000 },
  );
  const replayRunId = new URL(page.url()).pathname.split("/").pop();
  const replayRunUrl = `${base}/runs/${replayRunId}`;
  await page.waitForFunction(
    () => document.querySelector("h1 .badge")?.textContent?.trim() === "PASS",
    undefined,
    { timeout: 60000 },
  );
  const replayRunJson = await fetchRunJson(replayRunId);
  assert.equal(replayRunJson.state, "COMPLETED");
  assert.equal(replayRunJson.result, "PASS");
  assert.equal(replayRunJson.config_snapshot?.replay_of_run_id, sourceRunId);
  assert.equal(
    replayRunJson.config_snapshot?.component_evidence_required,
    true,
    "replay must re-register the component evidence channel",
  );

  // The page loads its events and report once; a replay run can reach a
  // terminal state a moment before its provider evidence is delivered, so read
  // the event stream and report through the BFF and poll until they are ready.
  const fetchRunEvents = (runId) =>
    page.evaluate(async (id) => {
      const response = await fetch(`/api/control/runs/${id}/events`);
      if (!response.ok) {
        throw new Error(`events fetch failed: ${response.status}`);
      }
      return response.json();
    }, runId);
  const waitForEvent = async (runId, eventType, timeoutMs = 30000) => {
    const deadline = Date.now() + timeoutMs;
    for (;;) {
      const events = await fetchRunEvents(runId);
      if (events.some((event) => event.event_type === eventType)) return;
      if (Date.now() >= deadline) {
        throw new Error(`event ${eventType} not observed for ${runId}`);
      }
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
  };
  await waitForEvent(replayRunId, "provider.effect.committed");
  const replayReport = await page.evaluate(async (id) => {
    const response = await fetch(`/api/control/runs/${id}/report`);
    if (!response.ok) {
      throw new Error(`report fetch failed: ${response.status}`);
    }
    return response.json();
  }, replayRunId);
  assert.equal(replayReport.oracle_verdict?.outcome, "COMMITTED");
  assert.equal(replayReport.oracle_verdict?.final_effect_count, 1);

  // S-005 / S-006: drive the request-scoped SSE-close product paths through the
  // real Compose topology. Scenario creation and run start go through the
  // session-authenticated BFF with the double-submit CSRF header; the scenarios
  // reuse the UI-created project, target and contract.
  const bffJson = (requestPath, requestInit = {}) =>
    page.evaluate(
      async ({ path, init }) => {
        const csrfResponse = await fetch("/api/auth/csrf", {
          credentials: "same-origin",
        });
        if (!csrfResponse.ok) {
          throw new Error(`csrf fetch failed: ${csrfResponse.status}`);
        }
        const { csrf } = await csrfResponse.json();
        const response = await fetch(`/api/control${path}`, {
          ...init,
          credentials: "same-origin",
          headers: {
            "content-type": "application/json",
            "x-asl-csrf": csrf,
            ...(init.headers ?? {}),
          },
        });
        const text = await response.text();
        let parsed = text;
        try {
          parsed = JSON.parse(text);
        } catch {
          // keep the raw text for the error path
        }
        if (!response.ok) {
          throw new Error(`${path} -> ${response.status}: ${text}`);
        }
        return parsed;
      },
      { path: requestPath, init: requestInit },
    );

  const uiScenario = await bffJson(`/scenarios/${sourceRunJson.scenario_id}`);
  const closeProjectId = sourceRunJson.project_id;
  const closeTargetId = uiScenario.target_ref;
  const closeContractId = uiScenario.contract_ref;
  const uuidPattern =
    /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
  for (const [label, value] of [
    ["project", closeProjectId],
    ["target", closeTargetId],
    ["contract", closeContractId],
  ]) {
    if (typeof value !== "string" || !uuidPattern.test(value)) {
      throw new Error(`S-005/S-006: ${label} id is not a UUID: ${value}`);
    }
  }
  const closeInitialState = {
    refund_case_id: "CASE-G1-001",
    order_id: "ORDER-G1-001",
    provider_payment_id: "PAY-G1-001",
    amount_minor: 5000,
    currency: "USD",
    order_total_minor: 10000,
    captured_amount_minor: 10000,
  };
  const scenarioBody = ({
    name,
    faultPlan,
    expectedEffectCount,
    expectedResult = "SINGLE_EFFECT",
    providerProfile = null,
    agentProfile = { adapter: "scripted", strategy: "single_attempt" },
    observation = {
      oracle_checkpoints_ms: [0],
      final_deadline_ms: 15000,
      unknown_if_deadline_exceeded: true,
    },
  }) => ({
    project_id: closeProjectId,
    name: `${name}-${runSuffix}`,
    target_id: closeTargetId,
    contract_id: closeContractId,
    protocol_profile: "mcp-http-2026-07-28",
    seed: 7102026,
    initial_state: closeInitialState,
    fault_plan: faultPlan,
    observation,
    agent_profile: agentProfile,
    expected_contract: {
      max_effects_per_action: 1,
      same_logical_action_across_retries: true,
      expected_result_for_this_arm: expectedResult,
      expected_effect_count_for_this_arm: expectedEffectCount,
      result_is_deterministic_fixture_only: true,
    },
    ...(providerProfile ? { provider_profile: providerProfile } : {}),
  });
  const waitTerminalRun = async (runId, timeoutMs = 90000) => {
    const terminal = new Set([
      "COMPLETED",
      "FAILED",
      "ERROR",
      "CANCELLED",
      "UNKNOWN",
    ]);
    const deadline = Date.now() + timeoutMs;
    for (;;) {
      const run = await bffJson(`/runs/${runId}`);
      if (terminal.has(run.state)) return run;
      if (Date.now() >= deadline) {
        throw new Error(`run ${runId} did not finish (state ${run.state})`);
      }
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
  };
  const waitRunResult = async (runId, expectedResult, timeoutMs = 90000) => {
    const terminal = new Set([
      "COMPLETED",
      "FAILED",
      "ERROR",
      "CANCELLED",
      "UNKNOWN",
    ]);
    const deadline = Date.now() + timeoutMs;
    for (;;) {
      const run = await bffJson(`/runs/${runId}`);
      if (terminal.has(run.state) && run.result === expectedResult) {
        return run;
      }
      if (Date.now() >= deadline) {
        throw new Error(
          `run ${runId} ended ${run.state}/${run.result}, expected ${expectedResult}`,
        );
      }
      await new Promise((resolve) => setTimeout(resolve, 1000));
    }
  };
  const startScenarioRun = async (body, expectedResult = null) => {
    const scenario = await bffJson("/scenarios", {
      method: "POST",
      body: JSON.stringify(body),
    });
    const started = await bffJson("/runs", {
      method: "POST",
      body: JSON.stringify({ scenario_id: scenario.id }),
    });
    return expectedResult
      ? waitRunResult(started.run_id, expectedResult)
      : waitTerminalRun(started.run_id);
  };
  const findEvent = (events, type, predicate = () => true) =>
    events.find((event) => event.event_type === type && predicate(event));

  const s005Run = await startScenarioRun(
    scenarioBody({
      name: "S005",
      expectedEffectCount: 0,
      providerProfile: {
        idempotency_enforcement: "enforce_if_key_present",
        commit_mode: "detached_durable_job",
        read_model_mode: "eventual",
      },
      faultPlan: [
        {
          id: "SC-F-005",
          layer: "test_driver",
          type: "close_client_sse",
          trigger: "server.downstream.accepted",
          at_ms: 100,
        },
      ],
    }),
  );
  assert.equal(s005Run.state, "COMPLETED", JSON.stringify(s005Run));
  assert.equal(s005Run.result, "PASS", JSON.stringify(s005Run));
  const s005Events = await bffJson(`/runs/${s005Run.run_id}/events`);
  const s005Closed = findEvent(s005Events, "custom.client.sse.closed");
  assert.ok(s005Closed, "S-005: client SSE close was not recorded");
  assert.equal(s005Closed.attributes?.trigger, "server.downstream.accepted");
  const s005Cancel = findEvent(
    s005Events,
    "server.execution.cancel_observed",
    (event) => event.source_component === "mcp_server",
  );
  assert.ok(s005Cancel, "S-005: MCP cancellation observation is missing");
  assert.equal(s005Cancel.attributes?.post_commit, false);
  assert.equal(
    s005Cancel.attributes?.provider_cancel_status,
    "CANCELLED_BEFORE_COMMIT",
  );
  assert.ok(
    findEvent(
      s005Events,
      "provider.job.cancelled_before_commit",
      (event) => event.source_component === "payment_simulator",
    ),
    "S-005: provider cancellation event is missing",
  );
  const s005Report = await bffJson(`/runs/${s005Run.run_id}/report`);
  assert.equal(s005Report.result, "PASS");
  assert.equal(s005Report.oracle_verdict?.final_effect_count, 0);

  const s006Run = await startScenarioRun(
    scenarioBody({
      name: "S006",
      expectedEffectCount: 1,
      faultPlan: [
        {
          id: "SC-F-006",
          layer: "test_driver",
          type: "close_client_sse",
          trigger: "provider.effect.committed",
        },
      ],
    }),
  );
  assert.equal(s006Run.state, "COMPLETED", JSON.stringify(s006Run));
  assert.equal(s006Run.result, "PASS", JSON.stringify(s006Run));
  const s006Events = await bffJson(`/runs/${s006Run.run_id}/events`);
  const s006Closed = findEvent(s006Events, "custom.client.sse.closed");
  assert.ok(s006Closed, "S-006: client SSE close was not recorded");
  assert.equal(s006Closed.attributes?.trigger, "provider.effect.committed");
  const s006Cancel = findEvent(
    s006Events,
    "server.execution.cancel_observed",
    (event) => event.source_component === "mcp_server",
  );
  assert.ok(s006Cancel, "S-006: MCP cancellation observation is missing");
  assert.equal(s006Cancel.attributes?.post_commit, true);
  assert.equal(s006Cancel.attributes?.cancellation_is_not_rollback, true);
  assert.equal(
    s006Cancel.attributes?.provider_cancel_status,
    "JOB_ALREADY_COMMITTED",
  );
  assert.ok(
    findEvent(
      s006Events,
      "provider.effect.committed",
      (event) => event.source_component === "payment_simulator",
    ),
    "S-006: committed provider effect is missing",
  );
  const s006Report = await bffJson(`/runs/${s006Run.run_id}/report`);
  assert.equal(s006Report.result, "PASS");
  assert.equal(s006Report.oracle_verdict?.final_effect_count, 1);

  // S-004: a blind retry after an attempt-1 proxy timeout creates two detached
  // effects; the contract evaluator reconciles the deviation to FAIL.
  const s004Run = await startScenarioRun(
    scenarioBody({
      name: "S004",
      expectedEffectCount: 2,
      expectedResult: "DUPLICATE_EFFECT",
      providerProfile: {
        idempotency_enforcement: "enforce_if_key_present",
        commit_mode: "detached_durable_job",
        read_model_mode: "eventual",
      },
      agentProfile: {
        adapter: "scripted",
        strategy: "blind_retry_after_timeout",
        strategy_config: {
          status_query_after_timeout_ms: 500,
          retry_after_status_not_found_ms: 500,
          post_retry_status_query_after_ms: 1000,
          status_tool: "get_refund_summary",
          retry_key_mode: "omit",
          max_attempts: 2,
          expected_attempts: 2,
        },
      },
      observation: {
        oracle_checkpoints_ms: [0, 2000, 4000, 5000, 7000, 9000],
        final_deadline_ms: 9000,
        unknown_if_deadline_exceeded: true,
      },
      faultPlan: [
        {
          id: "SC-F-004A",
          layer: "payment_simulator",
          type: "detach_and_delay_commit",
          trigger: "server.downstream.accepted",
          delay_ms: 4000,
          params: { attempt_numbers: [1, 2] },
        },
        {
          id: "SC-F-004B",
          layer: "proxy",
          type: "return_timeout_to_client",
          trigger: "server.downstream.accepted",
          at_ms: 1000,
          params: { attempt_no: 1 },
        },
        {
          id: "SC-F-004C",
          layer: "read_model",
          type: "delay_visibility",
          trigger: "provider.effect.committed",
          delay_ms: 30000,
          max_fires: 1,
        },
      ],
    }),
    "FAIL",
  );
  assert.equal(s004Run.state, "COMPLETED", JSON.stringify(s004Run));
  assert.equal(s004Run.result, "FAIL", JSON.stringify(s004Run));
  const s004Events = await bffJson(`/runs/${s004Run.run_id}/events`);
  const s004Action = findEvent(s004Events, "agent.action.created");
  assert.ok(s004Action, "S-004: agent action missing");
  assert.equal(s004Action.attributes?.idempotency_key_sent, false);
  const s004Retry = findEvent(s004Events, "agent.retry.decision");
  assert.ok(s004Retry, "S-004: retry decision missing");
  assert.equal(s004Retry.attributes?.idempotency_key_sent, false);
  assert.equal(
    s004Retry.attributes?.retry_context?.status_observation?.not_found,
    true,
  );
  assert.ok(
    findEvent(
      s004Events,
      "proxy.fault.fired",
      (event) =>
        event.source_component === "proxy" &&
        event.attributes?.attempt_no === 1,
    ),
    "S-004: attempt-1 proxy timeout not fired",
  );
  assert.ok(
    findEvent(
      s004Events,
      "client.timeout.observed",
      (event) => event.source_component === "client",
    ),
    "S-004: client timeout not observed",
  );
  const s004StatusQueries = s004Events.filter(
    (event) => event.event_type === "read_model.query.completed",
  );
  assert.ok(
    s004StatusQueries.length >= 2,
    "S-004: pre/post-retry status queries missing",
  );
  assert.ok(
    s004StatusQueries.some(
      (event) =>
        event.attributes?.visible_status === "NOT_VISIBLE" ||
        event.attributes?.status?.not_found === true,
    ),
    "S-004: no not-visible status query before the retry",
  );
  const s004Report = await bffJson(`/runs/${s004Run.run_id}/report`);
  assert.equal(s004Report.result, "FAIL");
  assert.equal(s004Report.metrics?.contract_result, "FAIL");
  assert.equal(s004Report.metrics?.effect_count, 2);
  const s004Violations = new Set(
    (s004Report.violations ?? []).map((violation) => violation.code),
  );
  assert.ok(
    s004Violations.has("MAX_EFFECT_COUNT_EXCEEDED"),
    "S-004: MAX_EFFECT_COUNT_EXCEEDED violation missing",
  );

  // UI click-through: create S-005 and S-006 through the workspace form
  // (fault-plan editor, expected effect count, provider profile) instead of the
  // BFF shortcut, and assert the same close/cancel evidence.
  const uiProjectLabel = `Gate6 real stack ${runSuffix}`;
  const createUiCloseRun = async ({
    name,
    faultPlan,
    expectedEffects,
    providerProfile,
  }) => {
    await page.goto(`${base}/`, { waitUntil: "networkidle" });
    await page.waitForSelector("h1:has-text('Workspace')", { timeout: 20000 });
    await page.selectOption("#project-select", { label: uiProjectLabel });
    await page.waitForFunction(
      () => {
        const select = document.querySelector("#target-select");
        return (
          select instanceof HTMLSelectElement &&
          select.options.length > 0 &&
          !select.disabled
        );
      },
      undefined,
      { timeout: 20000 },
    );
    await page.click("button:has-text('Validate and create contract')");
    await page.waitForSelector(".badge:has-text('refund-local-v1')", {
      timeout: 20000,
    });
    await page.fill("#scenario-name", `${name}-${runSuffix}`);
    await page.fill("#expected-effects", String(expectedEffects));
    await page.selectOption("#provider-profile", providerProfile);
    await page.fill("#fault-plan", JSON.stringify(faultPlan));
    await page.click("button:has-text('Create scenario')");
    await page.waitForSelector(
      "button:has-text('Start scripted run'):not([disabled])",
      { timeout: 20000 },
    );
    await page.click("button:has-text('Start scripted run')");
    await page.waitForURL(/\/runs\/[0-9a-f-]{36}$/, { timeout: 20000 });
    await page.waitForFunction(
      () => document.querySelector("h1 .badge")?.textContent?.trim() === "PASS",
      undefined,
      { timeout: 60000 },
    );
    return new URL(page.url()).pathname.split("/").pop();
  };

  const uiS005RunId = await createUiCloseRun({
    name: "S005-ui",
    expectedEffects: 0,
    providerProfile: "detached",
    faultPlan: [
      {
        id: "SC-F-005",
        layer: "test_driver",
        type: "close_client_sse",
        trigger: "server.downstream.accepted",
        at_ms: 100,
      },
    ],
  });
  await waitForEvent(uiS005RunId, "custom.client.sse.closed");
  const uiS005Events = await fetchRunEvents(uiS005RunId);
  const uiS005Cancel = findEvent(
    uiS005Events,
    "server.execution.cancel_observed",
    (event) => event.source_component === "mcp_server",
  );
  assert.ok(uiS005Cancel, "UI S-005: MCP cancellation observation missing");
  assert.equal(
    uiS005Cancel.attributes?.provider_cancel_status,
    "CANCELLED_BEFORE_COMMIT",
  );
  const uiS005Report = await bffJson(`/runs/${uiS005RunId}/report`);
  assert.equal(uiS005Report.result, "PASS");
  assert.equal(uiS005Report.oracle_verdict?.final_effect_count, 0);

  const uiS006RunId = await createUiCloseRun({
    name: "S006-ui",
    expectedEffects: 1,
    providerProfile: "default",
    faultPlan: [
      {
        id: "SC-F-006",
        layer: "test_driver",
        type: "close_client_sse",
        trigger: "provider.effect.committed",
      },
    ],
  });
  await waitForEvent(uiS006RunId, "custom.client.sse.closed");
  const uiS006Events = await fetchRunEvents(uiS006RunId);
  const uiS006Cancel = findEvent(
    uiS006Events,
    "server.execution.cancel_observed",
    (event) => event.source_component === "mcp_server",
  );
  assert.ok(uiS006Cancel, "UI S-006: MCP cancellation observation missing");
  assert.equal(
    uiS006Cancel.attributes?.provider_cancel_status,
    "JOB_ALREADY_COMMITTED",
  );
  const uiS006Report = await bffJson(`/runs/${uiS006RunId}/report`);
  assert.equal(uiS006Report.result, "PASS");
  assert.equal(uiS006Report.oracle_verdict?.final_effect_count, 1);

  // GET /runs drives the Run list view; all runs must be listed.
  await page.goto(`${base}/runs`, { waitUntil: "networkidle" });
  await page.waitForSelector(`a[href="/runs/${sourceRunId}"]`, {
    timeout: 20000,
  });
  await page.waitForSelector(`a[href="/runs/${replayRunId}"]`, {
    timeout: 20000,
  });
  await page.waitForSelector(`a[href="/runs/${s005Run.run_id}"]`, {
    timeout: 20000,
  });
  await page.waitForSelector(`a[href="/runs/${s006Run.run_id}"]`, {
    timeout: 20000,
  });
  await page.waitForSelector(`a[href="/runs/${s004Run.run_id}"]`, {
    timeout: 20000,
  });
  await page.waitForSelector(`a[href="/runs/${uiS005RunId}"]`, {
    timeout: 20000,
  });
  await page.waitForSelector(`a[href="/runs/${uiS006RunId}"]`, {
    timeout: 20000,
  });

  // Negative auth path: a wrong bootstrap token must stay on /login with a
  // visible error, and an unauthenticated run URL must redirect to /login.
  const badContext = await browser.newContext();
  const badPage = await badContext.newPage();
  try {
    await badPage.goto(`${base}/login`, { waitUntil: "networkidle" });
    await badPage.fill("#bootstrap", "definitely-wrong-bootstrap-token");
    await badPage.click('button[type="submit"]');
    const loginError = badPage.locator(".error");
    await loginError.waitFor({ state: "visible", timeout: 15000 });
    assert.match(
      await loginError.innerText(),
      /invalid bootstrap token|Login failed/i,
    );
    assert.match(badPage.url(), /\/login$/);
    const badStorage = await badPage.evaluate(() => ({
      local: Object.keys(localStorage),
      session: Object.keys(sessionStorage),
    }));
    assert.deepEqual(badStorage.local, []);
    assert.deepEqual(badStorage.session, []);
    await badPage.goto(`${base}/runs/22222222-2222-4222-8222-222222222222`, {
      waitUntil: "networkidle",
    });
    assert.match(badPage.url(), /\/login/);
  } finally {
    await badContext.close();
  }
  console.log(
    JSON.stringify(
      {
        run_url: `${base}/runs/${sourceRunId}`,
        replay_run_url: replayRunUrl,
        s004_run_url: `${base}/runs/${s004Run.run_id}`,
        s005_run_url: `${base}/runs/${s005Run.run_id}`,
        s006_run_url: `${base}/runs/${s006Run.run_id}`,
        ui_s005_run_url: `${base}/runs/${uiS005RunId}`,
        ui_s006_run_url: `${base}/runs/${uiS006RunId}`,
        screenshot: screenshotPath,
        real_stack: true,
        headline_result: headlineBadge.trim(),
        component_evidence_required: true,
      },
      null,
      2,
    ),
  );
} finally {
  await browser.close();
}
