"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";

import { ApiError, apiJson } from "@/lib/client";

type Run = {
  run_id: string;
  state: string;
  result: string | null;
  protocol_profile: string;
  seed: number;
  started_at: string | null;
  finished_at: string | null;
  error_code: string | null;
};

type Event = {
  event_id: string;
  sequence_no: number;
  event_type: string;
  occurred_at: string;
  source_component: string;
  attempt_origin: string;
  link_method: string;
  confidence: string;
  effect_id: string | null;
  attributes: Record<string, unknown>;
};

type Timeline = {
  run_id: string;
  lanes: { lane: "agent" | "mcp" | "backend"; events: Event[] }[];
};

type Report = {
  result: string;
  run_state: string;
  oracle_verdict: {
    outcome: string;
    confidence: string;
    final_effect_count: number | null;
    final_amount_minor: number | null;
    delta_effect_count: number | null;
    link_method: string;
  };
  violations: { code: string; invariant_id: string }[];
  limitations: string[];
};

function badge(value: string | null): string {
  if (!value) return "badge";
  if (value === "PASS" || value === "COMPLETED") return "badge ok";
  if (
    value === "UNKNOWN" ||
    value === "RUNNING" ||
    value === "QUEUED" ||
    value === "PENDING"
  )
    return "badge warn";
  if (value === "FAIL" || value === "ERROR" || value === "FAILED")
    return "badge bad";
  return "badge";
}

export default function RunDetailPage() {
  const params = useParams<{ id: string }>();
  const runId = params.id;
  const [run, setRun] = useState<Run | null>(null);
  const [events, setEvents] = useState<Event[]>([]);
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    if (!runId) return;
    try {
      const [runData, eventData, timelineData] = await Promise.all([
        apiJson<Run>(`/runs/${runId}`),
        apiJson<Event[]>(`/runs/${runId}/events`),
        apiJson<Timeline>(`/runs/${runId}/timeline`),
      ]);
      setRun(runData);
      setEvents(eventData);
      setTimeline(timelineData);
      if (
        ["COMPLETED", "FAILED", "ERROR", "CANCELLED", "UNKNOWN"].includes(
          runData.state,
        )
      ) {
        setReport(await apiJson<Report>(`/runs/${runId}/report`));
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 404)
        setError("Run not found.");
      else setError("Could not load run evidence.");
    }
  }, [runId]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (
      !run ||
      ["COMPLETED", "FAILED", "ERROR", "CANCELLED", "UNKNOWN"].includes(
        run.state,
      )
    ) {
      return;
    }
    const timer = window.setInterval(() => void load(), 1500);
    return () => window.clearInterval(timer);
  }, [run, load]);

  async function cancel() {
    setBusy(true);
    try {
      await apiJson(`/runs/${runId}/cancel`, { method: "POST" });
      await load();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409)
        setError("Run is already terminal.");
      else setError("Cancel request failed.");
    } finally {
      setBusy(false);
    }
  }

  async function replay() {
    setBusy(true);
    try {
      const replayRun = await apiJson<{ run_id: string }>(
        `/runs/${runId}/replay`,
        {
          method: "POST",
          body: "{}",
        },
      );
      window.location.href = `/runs/${replayRun.run_id}`;
    } catch {
      setError("Replay failed.");
      setBusy(false);
    }
  }

  if (!run) {
    return (
      <div className="panel">
        <p className="muted">{error ?? "Loading run…"}</p>
      </div>
    );
  }

  const terminal = [
    "COMPLETED",
    "FAILED",
    "ERROR",
    "CANCELLED",
    "UNKNOWN",
  ].includes(run.state);
  const cancelRequested = run.state === "CANCEL_REQUESTED";

  return (
    <>
      <div className="row">
        <div>
          <p className="muted mono">{run.run_id}</p>
          <h1>
            Run{" "}
            <span className={badge(run.result)}>
              {run.result ?? (terminal ? "UNKNOWN" : "PENDING")}
            </span>
          </h1>
          <p className="subtitle">
            State: <span className={badge(run.state)}>{run.state}</span> ·
            Protocol {run.protocol_profile} · Seed {run.seed}
          </p>
        </div>
        <div className="spacer" />
        <div className="row">
          <button
            className="secondary"
            onClick={() => void load()}
            disabled={busy}
          >
            Refresh
          </button>
          <button
            className="danger"
            onClick={() => void cancel()}
            disabled={busy || terminal || cancelRequested}
          >
            {cancelRequested ? "Cancel requested" : "Cancel"}
          </button>
          <button
            className="secondary"
            onClick={() => void replay()}
            disabled={busy}
          >
            Replay
          </button>
        </div>
      </div>

      {error ? <p className="error">{error}</p> : null}
      {report && report.result !== run.result ? (
        <p className="error" role="alert">
          Persisted run verdict is {run.result ?? "PENDING"}, but the contract
          report evaluates to {report.result}. Treat the contract report as
          authoritative and investigate before trusting the run verdict.
        </p>
      ) : null}

      <div className="grid">
        <section className="panel">
          <h2>Oracle verdict</h2>
          {report ? (
            <>
              <div className="row">
                <span className={badge(report.result)}>{report.result}</span>
                <span className={badge(report.oracle_verdict.outcome)}>
                  {report.oracle_verdict.outcome}
                </span>
                <span className="badge">
                  confidence {report.oracle_verdict.confidence}
                </span>
              </div>
              <table style={{ marginTop: 12 }}>
                <tbody>
                  <tr>
                    <th>Final effects</th>
                    <td>
                      {report.oracle_verdict.final_effect_count ?? "UNKNOWN"}
                    </td>
                  </tr>
                  <tr>
                    <th>Final amount</th>
                    <td>
                      {report.oracle_verdict.final_amount_minor === null
                        ? "UNKNOWN"
                        : `${report.oracle_verdict.final_amount_minor} minor units`}
                    </td>
                  </tr>
                  <tr>
                    <th>Delta effects</th>
                    <td>
                      {report.oracle_verdict.delta_effect_count ?? "UNKNOWN"}
                    </td>
                  </tr>
                  <tr>
                    <th>Link method</th>
                    <td>{report.oracle_verdict.link_method}</td>
                  </tr>
                </tbody>
              </table>
              <div className="row" style={{ marginTop: 14 }}>
                <a
                  className="button secondary"
                  href={`/api/control/runs/${runId}/report?format=html`}
                  target="_blank"
                  rel="noreferrer"
                >
                  HTML evidence
                </a>
                <a
                  className="button secondary"
                  href={`/api/control/runs/${runId}/report?format=junit`}
                  target="_blank"
                  rel="noreferrer"
                >
                  JUnit XML
                </a>
                <a
                  className="button secondary"
                  href={`/api/control/runs/${runId}/report?format=pytest`}
                  target="_blank"
                  rel="noreferrer"
                >
                  Pytest case
                </a>
              </div>
            </>
          ) : (
            <p className="muted">
              Report appears after the run reaches a terminal state.
            </p>
          )}
        </section>

        <section className="panel">
          <h2>Evidence summary</h2>
          <table>
            <tbody>
              <tr>
                <th>Events</th>
                <td>{events.length}</td>
              </tr>
              <tr>
                <th>Started</th>
                <td>{run.started_at?.replace("T", " ").slice(0, 19) ?? "—"}</td>
              </tr>
              <tr>
                <th>Finished</th>
                <td>
                  {run.finished_at?.replace("T", " ").slice(0, 19) ?? "—"}
                </td>
              </tr>
              <tr>
                <th>Error</th>
                <td>{run.error_code ?? "—"}</td>
              </tr>
            </tbody>
          </table>
          {report?.violations?.length ? (
            <>
              <h2 style={{ marginTop: 18 }}>Violations</h2>
              <ul>
                {report.violations.map((violation) => (
                  <li
                    key={`${violation.invariant_id}-${violation.code}`}
                    className="mono"
                  >
                    {violation.code} ({violation.invariant_id})
                  </li>
                ))}
              </ul>
            </>
          ) : null}
        </section>
      </div>

      <section className="panel">
        <h2>Three-lane effect timeline</h2>
        <p className="muted">
          Agent, MCP and Backend events are separate. Unknown links stay
          labeled, never inferred into PASS.
        </p>
        <div className="lanes">
          {(timeline?.lanes ?? []).map((lane) => (
            <div className="lane" key={lane.lane}>
              <h3>{lane.lane}</h3>
              {lane.events.length === 0 ? (
                <p className="muted">No events.</p>
              ) : (
                lane.events.map((event) => (
                  <div className="event" key={event.event_id}>
                    <div className="type">{event.event_type}</div>
                    <div className="meta">
                      #{event.sequence_no} · {event.source_component} ·{" "}
                      {event.link_method}/{event.confidence}
                    </div>
                    {event.effect_id ? (
                      <div className="meta mono">
                        effect {event.effect_id.slice(0, 8)}…
                      </div>
                    ) : null}
                  </div>
                ))
              )}
            </div>
          ))}
        </div>
      </section>

      <section className="panel">
        <h2>Raw events</h2>
        <pre>{JSON.stringify(events, null, 2)}</pre>
      </section>

      <p>
        <Link href="/runs">← Back to runs</Link>
      </p>
    </>
  );
}
