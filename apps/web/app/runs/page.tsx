"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";

import { apiJson } from "@/lib/client";

type Run = {
  run_id: string;
  state: string;
  result: string | null;
  protocol_profile: string;
  seed: number;
  project_id: string;
  scenario_id: string;
  started_at: string | null;
  finished_at: string | null;
};

function badge(value: string | null): string {
  if (!value) return "badge";
  if (value === "PASS" || value === "COMPLETED") return "badge ok";
  if (value === "UNKNOWN" || value === "RUNNING" || value === "QUEUED")
    return "badge warn";
  if (value === "FAIL" || value === "ERROR" || value === "FAILED")
    return "badge bad";
  return "badge";
}

export default function RunsPage() {
  const [runs, setRuns] = useState<Run[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);

  const load = useCallback(async () => {
    try {
      setRuns(await apiJson<Run[]>("/runs"));
      setError(null);
      setLoaded(true);
    } catch {
      setError("Could not load runs.");
      setLoaded(true);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <>
      <h1>Runs</h1>
      <p className="subtitle">
        Every row is a scripted experiment. Open a run to inspect the
        Agent/MCP/Backend timeline and the independent Oracle verdict.
      </p>
      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
      <div className="panel">
        {!loaded ? (
          <p className="muted">Loading runs…</p>
        ) : error ? (
          <p className="muted">Runs unavailable.</p>
        ) : runs.length === 0 ? (
          <p className="muted">No runs yet. Start one from the workspace.</p>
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
                  <th scope="col">Protocol</th>
                  <th scope="col">Seed</th>
                  <th scope="col">Started</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((run) => (
                  <tr key={run.run_id}>
                    <td>
                      <Link className="mono" href={`/runs/${run.run_id}`}>
                        {run.run_id}
                      </Link>
                    </td>
                    <td>
                      <span className={badge(run.state)}>{run.state}</span>
                    </td>
                    <td>
                      <span className={badge(run.result)}>
                        {run.result ?? "—"}
                      </span>
                    </td>
                    <td className="mono">{run.protocol_profile}</td>
                    <td className="mono">{run.seed}</td>
                    <td className="muted">
                      {run.started_at?.replace("T", " ").slice(0, 19) ?? "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}
