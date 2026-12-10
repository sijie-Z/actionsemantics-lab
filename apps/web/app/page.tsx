"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";

import { ApiError, apiJson, logout } from "@/lib/client";

type Project = { id: string; name: string; description: string };
type Target = {
  id: string;
  project_id: string;
  name: string;
  endpoint: string;
  protocol_profile: string;
  environment_profile: string;
  server_name: string | null;
  server_version: string | null;
  protocol_version: string | null;
  capabilities: Record<string, unknown> | null;
  instructions: string | null;
  last_seen_at: string | null;
  last_probe_error: string | null;
  probe_count: number;
};
type ContractCreated = { id: string; contract_id: string; version: number };
type ScenarioCreated = { id: string; scenario_id: string; version: number };
type Run = {
  run_id: string;
  state: string;
  result: string | null;
  protocol_profile: string;
  seed: number;
  started_at: string | null;
  finished_at: string | null;
};

const DEFAULT_CONTRACT = JSON.stringify(
  {
    contract_id: "refund-local-v1",
    version: 1,
    operation: "refund",
    tool_name: "issue_refund",
    description: "Local refund contract",
    identity_fields: ["refund_case_id"],
    effect_fields: [
      "refund_case_id",
      "order_id",
      "amount_minor",
      "provider_payment_id",
      "currency",
    ],
    ignored_fields: ["idempotency_key", "reason", "trace_id", "span_id"],
    optional_effect_fields: [],
    max_effects_per_action: 1,
    idempotency: {
      required: true,
      key_field: "idempotency_key",
      key_scope: "logical_action",
      payload_mismatch_policy: "reject",
      same_payload_policy: "return_original",
      canonicalization: "contract_canonical_v1",
    },
    reconciliation: {
      status_tool: "get_refund_status",
      max_wait_seconds: 8,
      poll_interval_ms: 250,
      unknown_policy: "report_unknown",
      read_model_eventual: true,
    },
    invariants: [
      {
        id: "REFUND-001",
        type: "max_effect_count",
        description: "At most one committed effect",
        field: "effect_count",
        value: 1,
        severity: "error",
      },
      {
        id: "REFUND-002",
        type: "total_amount_equals",
        description: "Effect amount matches the request",
        field: "amount_minor",
        value: 5000,
        severity: "error",
      },
    ],
  },
  null,
  2,
);

function statusClass(value: string | null): string {
  if (!value) return "badge";
  if (value === "PASS" || value === "COMPLETED") return "badge ok";
  if (value === "UNKNOWN" || value === "RUNNING" || value === "QUEUED")
    return "badge warn";
  if (value === "FAIL" || value === "ERROR" || value === "FAILED")
    return "badge bad";
  return "badge";
}

function capabilitySummary(
  capabilities: Record<string, unknown> | null,
): string {
  const names = capabilities ? Object.keys(capabilities) : [];
  return names.length > 0 ? names.join(", ") : "none advertised";
}

function formatTimestamp(value: string | null): string {
  if (!value) return "Never";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? value : parsed.toISOString();
}

export default function WorkspacePage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState("");
  const [targets, setTargets] = useState<Target[]>([]);
  const [targetId, setTargetId] = useState("");
  const [runs, setRuns] = useState<Run[]>([]);
  const [contract, setContract] = useState<ContractCreated | null>(null);
  const [scenario, setScenario] = useState<ScenarioCreated | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const projectRequest = useRef(0);
  const projectIdRef = useRef(projectId);

  const [projectName, setProjectName] = useState("");
  const [targetName, setTargetName] = useState("local-refund");
  const [targetEndpoint, setTargetEndpoint] = useState(
    "http://127.0.0.1:8090/mcp",
  );
  const [targetEnvironment, setTargetEnvironment] = useState("local");
  const [contractText, setContractText] = useState(DEFAULT_CONTRACT);
  const [scenarioName, setScenarioName] = useState("refund-single-attempt");
  const [seed, setSeed] = useState("7102026");
  const [caseId, setCaseId] = useState("CASE-G1-001");
  const [orderId, setOrderId] = useState("ORDER-G1-001");
  const [paymentId, setPaymentId] = useState("PAY-G1-001");
  const [amountMinor, setAmountMinor] = useState("5000");
  const [faultPlanText, setFaultPlanText] = useState("[]");
  const [expectedEffectCount, setExpectedEffectCount] = useState("1");
  const [observationCheckpoints, setObservationCheckpoints] = useState("0");
  const [observationDeadline, setObservationDeadline] = useState("15000");
  // UNKNOWN-on-deadline is an invariant, not a Scenario choice.
  const unknownOnDeadline = true;
  const [providerProfile, setProviderProfile] = useState("default");
  const [agentAdapter, setAgentAdapter] = useState("scripted");

  const selectedProject =
    projects.find((project) => project.id === projectId) ?? null;

  const loadProjects = useCallback(async () => {
    try {
      const data = await apiJson<Project[]>("/projects");
      setProjects(data);
      setProjectId((current) => current || data[0]?.id || "");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) return;
      setError("Could not load projects.");
    }
  }, []);

  const loadProjectData = useCallback(async (id: string) => {
    const request = projectRequest.current + 1;
    projectRequest.current = request;
    setTargets([]);
    setRuns([]);
    setContract(null);
    setScenario(null);
    setError(null);
    if (!id) return;
    try {
      const [targetData, runData] = await Promise.all([
        apiJson<Target[]>(`/targets?project_id=${encodeURIComponent(id)}`),
        apiJson<Run[]>(`/runs?project_id=${encodeURIComponent(id)}`),
      ]);
      if (request !== projectRequest.current) return;
      setTargets(targetData);
      setTargetId((current) =>
        targetData.some((target) => target.id === current)
          ? current
          : (targetData[0]?.id ?? ""),
      );
      setRuns(runData);
      setError(null);
    } catch {
      if (request !== projectRequest.current) return;
      setError("Could not load targets or runs.");
    }
  }, []);

  useEffect(() => {
    void loadProjects();
  }, [loadProjects]);

  useEffect(() => {
    projectIdRef.current = projectId;
    void loadProjectData(projectId);
  }, [projectId, loadProjectData]);

  async function runAction(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message || err.code : "Request failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function createProject(event: React.FormEvent) {
    event.preventDefault();
    await runAction(async () => {
      const created = await apiJson<Project>("/projects", {
        method: "POST",
        body: JSON.stringify({ name: projectName }),
      });
      setProjectName("");
      await loadProjects();
      setProjectId(created.id);
    });
  }

  async function createTarget(event: React.FormEvent) {
    event.preventDefault();
    if (!projectId) return;
    const activeProjectId = projectId;
    await runAction(async () => {
      await apiJson<Target>("/targets", {
        method: "POST",
        body: JSON.stringify({
          project_id: activeProjectId,
          name: targetName,
          endpoint: targetEndpoint,
          protocol_profile: "mcp-http-2026-07-28",
          environment_profile: targetEnvironment,
        }),
      });
      if (projectIdRef.current === activeProjectId) {
        await loadProjectData(activeProjectId);
      }
    });
  }

  async function probeTarget(id: string) {
    if (!projectId) return;
    const activeProjectId = projectId;
    await runAction(async () => {
      try {
        await apiJson<Target>(`/targets/${id}/probe`, {
          method: "POST",
          body: JSON.stringify({}),
        });
      } finally {
        if (projectIdRef.current === activeProjectId) {
          await loadProjectData(activeProjectId);
        }
      }
    });
  }

  async function createContract(event: React.FormEvent) {
    event.preventDefault();
    if (!projectId) return;
    const activeProjectId = projectId;
    await runAction(async () => {
      const parsed = JSON.parse(contractText) as Record<string, unknown>;
      const created = await apiJson<ContractCreated>("/contracts", {
        method: "POST",
        body: JSON.stringify({ project_id: activeProjectId, contract: parsed }),
      });
      if (projectIdRef.current !== activeProjectId) return;
      setContract(created);
    });
  }

  async function createScenario(event: React.FormEvent) {
    event.preventDefault();
    if (!projectId || !targets[0] || !contract) return;
    const activeProjectId = projectId;
    await runAction(async () => {
      let faultPlan: unknown;
      try {
        faultPlan = JSON.parse(faultPlanText) as unknown;
      } catch (err) {
        throw new Error(
          err instanceof SyntaxError
            ? `Fault plan JSON: ${err.message}`
            : "Fault plan is not valid JSON.",
        );
      }
      if (!Array.isArray(faultPlan)) {
        throw new Error("Fault plan must be a JSON array.");
      }
      const expectedEffects = Number(expectedEffectCount);
      if (!Number.isInteger(expectedEffects) || expectedEffects < 0) {
        throw new Error(
          "Expected effect count must be a non-negative integer.",
        );
      }
      const checkpoints = observationCheckpoints
        .split(",")
        .map((item) => item.trim())
        .filter((item) => item.length > 0)
        .map((item) => Number(item));
      if (
        checkpoints.length === 0 ||
        checkpoints.some((value) => !Number.isInteger(value) || value < 0)
      ) {
        throw new Error(
          "Oracle checkpoints must be a comma-separated list of non-negative integers.",
        );
      }
      const deadline = Number(observationDeadline);
      if (!Number.isInteger(deadline) || deadline <= 0) {
        throw new Error(
          "Final deadline must be a positive integer (milliseconds).",
        );
      }
      const selectedTarget =
        targets.find((target) => target.id === targetId) ?? targets[0];
      const created = await apiJson<ScenarioCreated>("/scenarios", {
        method: "POST",
        body: JSON.stringify({
          project_id: activeProjectId,
          name: scenarioName,
          target_id: selectedTarget.id,
          contract_id: contract.id,
          protocol_profile: selectedTarget.protocol_profile,
          seed: Number(seed),
          initial_state: {
            refund_case_id: caseId,
            order_id: orderId,
            provider_payment_id: paymentId,
            amount_minor: Number(amountMinor),
            currency: "USD",
            order_total_minor: 10000,
            captured_amount_minor: 10000,
          },
          fault_plan: faultPlan,
          observation: {
            oracle_checkpoints_ms: checkpoints,
            final_deadline_ms: deadline,
            unknown_if_deadline_exceeded: unknownOnDeadline,
          },
          agent_profile: {
            adapter: agentAdapter,
            strategy:
              agentAdapter === "llm" ? "single_attempt" : "single_attempt",
          },
          expected_contract: {
            max_effects_per_action: Math.max(1, expectedEffects),
            same_logical_action_across_retries: true,
            expected_result_for_this_arm:
              expectedEffects > 1 ? "DUPLICATE_EFFECT" : "SINGLE_EFFECT",
            expected_effect_count_for_this_arm: expectedEffects,
            result_is_deterministic_fixture_only: true,
          },
          ...(providerProfile === "detached"
            ? {
                provider_profile: {
                  idempotency_enforcement: "enforce_if_key_present",
                  commit_mode: "detached_durable_job",
                  read_model_mode: "eventual",
                },
              }
            : {}),
        }),
      });
      if (projectIdRef.current !== activeProjectId) return;
      setScenario(created);
    });
  }

  async function startRun() {
    if (!scenario) return;
    await runAction(async () => {
      const run = await apiJson<{ run_id: string; state: string }>("/runs", {
        method: "POST",
        body: JSON.stringify({ scenario_id: scenario.id }),
      });
      window.location.href = `/runs/${run.run_id}`;
    });
  }

  return (
    <>
      <div className="row">
        <div>
          <h1>Workspace</h1>
          <p className="subtitle">
            Create a local test project, register the reference MCP target, bind
            a contract, and start a scripted refund run. The Oracle, not the
            agent, decides the effect count.
          </p>
        </div>
        <div className="spacer" />
        <button
          className="secondary"
          onClick={() =>
            void logout().then(() => (window.location.href = "/login"))
          }
        >
          Sign out
        </button>
      </div>

      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}

      <div className="grid">
        <section className="panel">
          <h2>1. Project</h2>
          <form onSubmit={createProject}>
            <label htmlFor="project-name">Project name</label>
            <input
              id="project-name"
              value={projectName}
              onChange={(event) => setProjectName(event.target.value)}
              placeholder="Local refund lab"
              required
            />
            <div className="row" style={{ marginTop: 12 }}>
              <button type="submit" disabled={busy || !projectName}>
                Create project
              </button>
            </div>
          </form>
          <label htmlFor="project-select">Active project</label>
          <select
            id="project-select"
            value={projectId}
            onChange={(event) => setProjectId(event.target.value)}
          >
            {projects.length === 0 ? (
              <option value="">No projects yet</option>
            ) : null}
            {projects.map((project) => (
              <option key={project.id} value={project.id}>
                {project.name}
              </option>
            ))}
          </select>
          {selectedProject ? (
            <p className="muted mono" style={{ marginTop: 10 }}>
              {selectedProject.id}
            </p>
          ) : null}
        </section>

        <section className="panel">
          <h2>2. MCP target</h2>
          <form onSubmit={createTarget}>
            <label htmlFor="target-name">Name</label>
            <input
              id="target-name"
              value={targetName}
              onChange={(event) => setTargetName(event.target.value)}
              required
            />
            <label htmlFor="target-endpoint">Endpoint</label>
            <input
              id="target-endpoint"
              value={targetEndpoint}
              onChange={(event) => setTargetEndpoint(event.target.value)}
              required
            />
            <label htmlFor="target-environment">Environment</label>
            <select
              id="target-environment"
              value={targetEnvironment}
              onChange={(event) => setTargetEnvironment(event.target.value)}
            >
              <option value="local">Local host (loopback only)</option>
              <option value="docker_compose">
                Docker Compose (private network)
              </option>
            </select>
            <div className="row" style={{ marginTop: 12 }}>
              <button type="submit" disabled={busy || !projectId}>
                Register target
              </button>
            </div>
          </form>
          {targets.length > 0 ? (
            <div
              className="table-scroll"
              role="region"
              aria-label="Scrollable table"
              tabIndex={0}
            >
              <table style={{ marginTop: 12 }}>
                <thead>
                  <tr>
                    <th scope="col">Target</th>
                    <th scope="col">Protocol</th>
                    <th scope="col">Server</th>
                    <th scope="col">Last seen</th>
                    <th scope="col">Probe</th>
                  </tr>
                </thead>
                <tbody>
                  {targets.map((target) => (
                    <tr key={target.id}>
                      <td>
                        <div>{target.name}</div>
                        <div className="muted mono">{target.endpoint}</div>
                        {target.last_probe_error ? (
                          <div className="error" style={{ marginTop: 6 }}>
                            {target.last_probe_error}
                          </div>
                        ) : null}
                      </td>
                      <td>
                        <div className="mono">{target.protocol_profile}</div>
                        <div className="muted mono">
                          {target.protocol_version ?? "not discovered"}
                        </div>
                      </td>
                      <td>
                        <div>
                          {target.server_name ?? "Unknown server"}
                          {target.server_version
                            ? ` ${target.server_version}`
                            : ""}
                        </div>
                        <div className="muted">
                          {capabilitySummary(target.capabilities)}
                        </div>
                      </td>
                      <td className="mono">
                        {formatTimestamp(target.last_seen_at)}
                        <div className="muted">
                          probes: {target.probe_count}
                        </div>
                      </td>
                      <td>
                        <button
                          type="button"
                          className="secondary"
                          disabled={busy}
                          onClick={() => void probeTarget(target.id)}
                        >
                          Probe
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          <p className="muted" style={{ marginTop: 12 }}>
            {targets.length} registered target{targets.length === 1 ? "" : "s"}.
          </p>
          <label htmlFor="target-select">Scenario target</label>
          <select
            id="target-select"
            value={targetId}
            onChange={(event) => setTargetId(event.target.value)}
            disabled={targets.length === 0}
          >
            {targets.length === 0 ? (
              <option value="">Register a target first</option>
            ) : null}
            {targets.map((target) => (
              <option key={target.id} value={target.id}>
                {target.name} · {target.protocol_profile}
              </option>
            ))}
          </select>
        </section>
      </div>

      <section className="panel">
        <h2>3. Effect contract</h2>
        <p className="muted">
          Contract versions are immutable. Edit the JSON and create a new
          version deliberately.
        </p>
        <form onSubmit={createContract}>
          <label htmlFor="contract-json">Contract JSON</label>
          <textarea
            id="contract-json"
            value={contractText}
            onChange={(event) => setContractText(event.target.value)}
            spellCheck={false}
          />
          <div className="row" style={{ marginTop: 12 }}>
            <button type="submit" disabled={busy || !projectId}>
              Validate and create contract
            </button>
            {contract ? (
              <span className="badge ok">
                {contract.contract_id} v{contract.version}
              </span>
            ) : null}
          </div>
        </form>
      </section>

      <section className="panel">
        <h2>4. Scenario and run</h2>
        <form onSubmit={createScenario}>
          <div className="grid">
            <div>
              <label htmlFor="scenario-name">Scenario name</label>
              <input
                id="scenario-name"
                value={scenarioName}
                onChange={(event) => setScenarioName(event.target.value)}
                required
              />
              <label htmlFor="seed">Seed</label>
              <input
                id="seed"
                value={seed}
                onChange={(event) => setSeed(event.target.value)}
                inputMode="numeric"
                required
              />
              <label htmlFor="case-id">Refund case</label>
              <input
                id="case-id"
                value={caseId}
                onChange={(event) => setCaseId(event.target.value)}
                required
              />
            </div>
            <div>
              <label htmlFor="order-id">Order</label>
              <input
                id="order-id"
                value={orderId}
                onChange={(event) => setOrderId(event.target.value)}
                required
              />
              <label htmlFor="payment-id">Provider payment</label>
              <input
                id="payment-id"
                value={paymentId}
                onChange={(event) => setPaymentId(event.target.value)}
                required
              />
              <label htmlFor="amount">Amount (minor units)</label>
              <input
                id="amount"
                value={amountMinor}
                onChange={(event) => setAmountMinor(event.target.value)}
                inputMode="numeric"
                required
              />
            </div>
          </div>
          <div className="grid" style={{ marginTop: 14 }}>
            <div>
              <label htmlFor="expected-effects">Expected effect count</label>
              <input
                id="expected-effects"
                value={expectedEffectCount}
                onChange={(event) => setExpectedEffectCount(event.target.value)}
                inputMode="numeric"
                required
              />
              <label htmlFor="provider-profile">Provider profile</label>
              <select
                id="provider-profile"
                value={providerProfile}
                onChange={(event) => setProviderProfile(event.target.value)}
              >
                <option value="default">Default (immediate commit)</option>
                <option value="detached">Detached durable job</option>
              </select>
              <label htmlFor="observation-checkpoints">
                Oracle checkpoints (ms, comma-separated)
              </label>
              <input
                id="observation-checkpoints"
                value={observationCheckpoints}
                onChange={(event) =>
                  setObservationCheckpoints(event.target.value)
                }
                required
              />
            </div>
            <div>
              <label htmlFor="observation-deadline">Final deadline (ms)</label>
              <input
                id="observation-deadline"
                value={observationDeadline}
                onChange={(event) => setObservationDeadline(event.target.value)}
                inputMode="numeric"
                required
              />
              <label
                htmlFor="unknown-on-deadline"
                style={{ display: "flex", gap: 8, alignItems: "center" }}
              >
                <input
                  id="unknown-on-deadline"
                  type="checkbox"
                  checked={unknownOnDeadline}
                  disabled
                  readOnly
                  aria-describedby="unknown-on-deadline-note"
                  style={{ width: "auto" }}
                />
                UNKNOWN if the deadline is exceeded
              </label>
              <p
                id="unknown-on-deadline-note"
                className="muted"
                style={{ margin: "4px 0 0" }}
              >
                Required. A deadline without an authoritative outcome is never
                converted to PASS or FAIL.
              </p>
            </div>
            <div>
              <label htmlFor="fault-plan">Fault plan JSON</label>
              <textarea
                id="fault-plan"
                value={faultPlanText}
                onChange={(event) => setFaultPlanText(event.target.value)}
                spellCheck={false}
              />
            </div>
          </div>
          <div className="row" style={{ marginTop: 14 }}>
            <button
              type="submit"
              disabled={busy || !projectId || !contract || targets.length === 0}
            >
              Create scenario
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() => void startRun()}
              disabled={busy || !scenario}
            >
              Start scripted run
            </button>
            {scenario ? (
              <span className="badge ok">{scenario.scenario_id}</span>
            ) : null}
          </div>
        </form>
      </section>

      <section className="panel">
        <div className="row">
          <h2>Recent runs</h2>
          <div className="spacer" />
          <Link className="button secondary" href="/runs">
            Open run list
          </Link>
        </div>
        {runs.length === 0 ? (
          <p className="muted">No runs for this project yet.</p>
        ) : (
          <div
            className="table-scroll"
            role="region"
            aria-label="Scrollable table"
            tabIndex={0}
          >
            <table>
              <thead>
                <tr>
                  <th scope="col">Run</th>
                  <th scope="col">State</th>
                  <th scope="col">Result</th>
                  <th scope="col">Seed</th>
                </tr>
              </thead>
              <tbody>
                {runs.slice(0, 8).map((run) => (
                  <tr key={run.run_id}>
                    <td>
                      <Link className="mono" href={`/runs/${run.run_id}`}>
                        {run.run_id.slice(0, 8)}…
                      </Link>
                    </td>
                    <td>
                      <span className={statusClass(run.state)}>
                        {run.state}
                      </span>
                    </td>
                    <td>
                      <span className={statusClass(run.result)}>
                        {run.result ?? "—"}
                      </span>
                    </td>
                    <td className="mono">{run.seed}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
