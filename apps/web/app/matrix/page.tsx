"use client";

import { useCallback, useEffect, useState } from "react";

import { apiJson } from "@/lib/client";

type MatrixRow = {
  project_id: string;
  protocol_profile: string;
  agent_adapter: string;
  model_provider: string;
  model_name: string;
  target_environment: string;
  contract_id: string;
  contract_version: number;
  faults: string;
  idempotency_policy: string;
  reconciliation_policy: string;
  total: number;
  pass: number;
  fail: number;
  unknown: number;
  error: number;
  other: number;
};

type MatrixResponse = {
  rows: MatrixRow[];
  total_runs: number;
};

export default function MatrixPage() {
  const [matrix, setMatrix] = useState<MatrixResponse>({
    rows: [],
    total_runs: 0,
  });
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    try {
      setMatrix(await apiJson<MatrixResponse>("/matrix"));
      setError(null);
      setLoaded(true);
    } catch {
      setError("Could not load the reliability matrix.");
      setLoaded(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <>
      <h1>Reliability Matrix</h1>
      <p className="subtitle">
        Deterministic run matrix grouped by protocol profile, agent adapter,
        effect contract, idempotency policy, reconciliation policy and fault
        signature. These are observed counts, not a statistical benchmark: PASS
        and FAIL are kept separate from UNKNOWN, ERROR and other non-verdict
        states.
      </p>
      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
      <div className="panel">
        {!loaded ? (
          <p className="muted">Loading matrix…</p>
        ) : error ? (
          <p className="muted">Matrix unavailable.</p>
        ) : (
          <p className="muted">
            {matrix.total_runs} run(s) across {matrix.rows.length} matrix
            row(s).
          </p>
        )}
        {loaded && !error && matrix.rows.length === 0 ? (
          <p className="muted">
            No runs yet. Start a run from the workspace to populate the matrix.
          </p>
        ) : null}
        {loaded && !error && matrix.rows.length > 0 ? (
          <div
            className="table-scroll"
            role="region"
            aria-label="Scrollable table"
            tabIndex={0}
          >
            <table>
              <thead>
                <tr>
                  <th scope="col">Project</th>
                  <th scope="col">Protocol</th>
                  <th scope="col">Agent</th>
                  <th scope="col">Model</th>
                  <th scope="col">Environment</th>
                  <th scope="col">Contract</th>
                  <th scope="col">Idempotency</th>
                  <th scope="col">Reconciliation</th>
                  <th scope="col">Faults</th>
                  <th scope="col">PASS</th>
                  <th scope="col">FAIL</th>
                  <th scope="col">UNKNOWN</th>
                  <th scope="col">ERROR</th>
                  <th scope="col">Other</th>
                  <th scope="col">Total</th>
                </tr>
              </thead>
              <tbody>
                {matrix.rows.map((row) => (
                  <tr
                    key={`${row.project_id}|${row.protocol_profile}|${row.agent_adapter}|${row.model_provider}|${row.model_name}|${row.target_environment}|${row.contract_id}|${row.contract_version}|${row.idempotency_policy}|${row.reconciliation_policy}|${row.faults}`}
                  >
                    <td className="mono">{row.project_id.slice(0, 8)}…</td>
                    <td className="mono">{row.protocol_profile}</td>
                    <td className="mono">{row.agent_adapter}</td>
                    <td className="mono">
                      {row.model_provider}/{row.model_name}
                    </td>
                    <td className="mono">{row.target_environment}</td>
                    <td className="mono">
                      {row.contract_id}@{row.contract_version}
                    </td>
                    <td className="mono">{row.idempotency_policy}</td>
                    <td className="mono">{row.reconciliation_policy}</td>
                    <td className="mono">{row.faults}</td>
                    <td className="mono">{row.pass}</td>
                    <td className="mono">{row.fail}</td>
                    <td className="mono">{row.unknown}</td>
                    <td className="mono">{row.error}</td>
                    <td className="mono">{row.other}</td>
                    <td className="mono">{row.total}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </div>
    </>
  );
}
