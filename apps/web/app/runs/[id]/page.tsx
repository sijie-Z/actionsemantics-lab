"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";

import { ApiError, apiJson } from "@/lib/client";
import {
  mergeEvents,
  mergeTimelinePage,
  type Timeline,
  type TimelineEvent,
} from "@/lib/timeline";

type Run = {
  run_id: string;
  state: string;
  result: string | null;
  protocol_profile: string;
  seed: number;
  started_at: string | null;
  finished_at: string | null;
  error_code: string | null;
  config_snapshot?: {
    fault_plan?: { id?: string; type?: string; layer?: string }[];
    observation?: {
      oracle_checkpoints_ms?: number[];
      final_deadline_ms?: number;
      unknown_if_deadline_exceeded?: boolean;
    };
    proxy?: { fault_id?: string; fault_type?: string };
    attempt_plan?: Record<string, unknown>;
    isolation?: {
      profile?: string;
      database?: string;
      provider_instance?: boolean;
    };
  };
};

type Verdict = {
  verdict_id: string;
  version: number;
  status: string;
  reason: string;
  oracle_snapshot_id: string | null;
  event_watermark: number;
  contract_hash: string | null;
  issued_at: string;
  supersedes_verdict_id: string | null;
};

type CapabilityRevocation = {
  run_id: string;
  requested: string[];
  revoked: { producer: string; revoked_at: string }[];
  already_revoked: { producer: string; revoked_at: string }[];
  missing: string[];
};

type Event = TimelineEvent;

type Report = {
  result: string;
  run_state: string;
  scenario_hash?: string;
  contract_hash?: string;
  metrics?: {
    event_count?: number;
    effect_count?: number;
    duration_ms?: number | null;
    attempt_count?: number;
    duplicate_effect_count?: number | null;
    contract_result?: string | null;
  };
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
  const [verdicts, setVerdicts] = useState<Verdict[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [laneFilter, setLaneFilter] = useState<
    "all" | "agent" | "mcp" | "backend"
  >("all");
  const [typeFilter, setTypeFilter] = useState("");
  const [linkFilter, setLinkFilter] = useState("all");
  const [selectedEvent, setSelectedEvent] = useState<Event | null>(null);
  const [visibleLimit, setVisibleLimit] = useState(100);
  const [loadingMore, setLoadingMore] = useState(false);
  const [revokeAcknowledged, setRevokeAcknowledged] = useState(false);
  const [revokeReason, setRevokeReason] = useState("operator revocation");
  const [revokeResult, setRevokeResult] = useState<string | null>(null);
  const requestSeq = useRef(0);
  const activeRequest = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    if (!runId) return;
    const seq = ++requestSeq.current;
    activeRequest.current?.abort();
    const controller = new AbortController();
    activeRequest.current = controller;
    const stale = () => seq !== requestSeq.current;
    try {
      const runData = await apiJson<Run>(`/runs/${runId}`, {
        signal: controller.signal,
      });
      if (stale()) return;
      setRun(runData);
      setError(null);
      const [eventData, timelineData] = await Promise.all([
        apiJson<Event[]>(`/runs/${runId}/events`, {
          signal: controller.signal,
        }),
        apiJson<Timeline>(`/runs/${runId}/timeline`, {
          signal: controller.signal,
        }),
      ]);
      if (stale()) return;
      setEvents(eventData);
      setTimeline(timelineData);
      if (
        ["COMPLETED", "FAILED", "ERROR", "CANCELLED", "UNKNOWN"].includes(
          runData.state,
        )
      ) {
        try {
          const [reportData, verdictData] = await Promise.all([
            apiJson<Report>(`/runs/${runId}/report`, {
              signal: controller.signal,
            }),
            apiJson<Verdict[]>(`/runs/${runId}/verdicts`, {
              signal: controller.signal,
            }).catch(() => [] as Verdict[]),
          ]);
          if (!stale()) {
            setReport(reportData);
            setVerdicts(verdictData);
          }
        } catch (reportErr) {
          if (stale()) return;
          if (!(
            reportErr instanceof DOMException && reportErr.name === "AbortError"
          ))
            setError(
              "Run loaded, but the contract report is temporarily unavailable.",
            );
        }
      } else {
        setReport(null);
        setVerdicts([]);
      }
    } catch (err) {
      if (stale()) return;
      if (err instanceof DOMException && err.name === "AbortError") return;
      if (err instanceof ApiError && err.status === 404)
        setError("Run not found.");
      else if (err instanceof Error && err.message) setError(err.message);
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

  async function loadMoreEvents() {
    if (!runId || !timeline || loadingMore) return;
    setLoadingMore(true);
    try {
      const page = await apiJson<Timeline>(
        `/runs/${runId}/timeline?after_sequence=${timeline.next_after_sequence ?? 0}`,
      );
      setTimeline((current) =>
        current ? mergeTimelinePage(current, page) : page,
      );
      setEvents((current) =>
        mergeEvents(
          current,
          page.lanes.flatMap((lane) => lane.events),
        ),
      );
      setVisibleLimit((value) => value + 100);
      setError(null);
    } catch (err) {
      setError(
        err instanceof Error && err.message
          ? err.message
          : "Could not load more events.",
      );
    } finally {
      setLoadingMore(false);
    }
  }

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
    } catch (err) {
      setError(
        err instanceof Error && err.message ? err.message : "Replay failed.",
      );
      setBusy(false);
    }
  }

  async function revokeCapabilities() {
    setBusy(true);
    setRevokeResult(null);
    try {
      const result = await apiJson<CapabilityRevocation>(
        `/runs/${runId}/capabilities/revoke`,
        {
          method: "POST",
          body: JSON.stringify({
            revoked_by: "ui_operator",
            reason: revokeReason.trim() || "operator revocation",
          }),
        },
      );
      const parts: string[] = [];
      if (result.revoked.length > 0) {
        parts.push(
          `Revoked: ${result.revoked.map((item) => item.producer).join(", ")}`,
        );
      }
      if (result.already_revoked.length > 0) {
        parts.push(
          `Already revoked: ${result.already_revoked
            .map((item) => item.producer)
            .join(", ")}`,
        );
      }
      if (result.missing.length > 0) {
        parts.push(`No capability: ${result.missing.join(", ")}`);
      }
      setRevokeResult(
        parts.length > 0 ? `${parts.join(". ")}.` : "Nothing to revoke.",
      );
      await load();
    } catch (err) {
      setError(
        err instanceof Error && err.message
          ? err.message
          : "Capability revocation failed.",
      );
    } finally {
      setBusy(false);
    }
  }

  if (!run) {
    return (
      <div className="panel">
        {error ? (
          <p className="error" role="alert">
            {error}
          </p>
        ) : (
          <p className="muted">Loading run…</p>
        )}
        {error ? (
          <div className="row">
            <button type="button" onClick={() => void load()}>
              Retry
            </button>
            <Link href="/runs">← Back to runs</Link>
          </div>
        ) : null}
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
  const lanes = timeline?.lanes ?? [];
  const filteredLanes = lanes
    .filter((lane) => laneFilter === "all" || lane.lane === laneFilter)
    .map((lane) => ({
      ...lane,
      events: lane.events.filter(
        (event) =>
          (typeFilter.trim() === "" ||
            event.event_type
              .toLowerCase()
              .includes(typeFilter.toLowerCase())) &&
          (linkFilter === "all" || event.link_method === linkFilter),
      ),
    }));
  const totalFilteredEvents = filteredLanes.reduce(
    (sum, lane) => sum + lane.events.length,
    0,
  );
  const shownEvents = filteredLanes.reduce(
    (sum, lane) => sum + Math.min(lane.events.length, visibleLimit),
    0,
  );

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
            disabled={busy || !terminal}
          >
            Replay
          </button>
        </div>
      </div>

      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}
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
              <div
                className="table-scroll"
                role="region"
                aria-label="Scrollable table"
                tabIndex={0}
              >
                <table style={{ marginTop: 12 }}>
                  <tbody>
                    <tr>
                      <th>Contract result</th>
                      <td>
                        {report.metrics?.contract_result ? (
                          <span
                            className={badge(report.metrics.contract_result)}
                          >
                            {report.metrics.contract_result}
                          </span>
                        ) : (
                          "UNKNOWN"
                        )}
                      </td>
                    </tr>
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
              </div>
              <div className="row" style={{ marginTop: 14 }}>
                <a
                  className="button secondary"
                  href={`/api/control/runs/${runId}/report?format=json`}
                  target="_blank"
                  rel="noreferrer"
                >
                  JSON evidence
                </a>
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

        {verdicts.length > 0 ? (
          <section className="panel">
            <h2>Verdict history</h2>
            <div
              className="table-scroll"
              role="region"
              aria-label="Scrollable table"
              tabIndex={0}
            >
              <table>
                <thead>
                  <tr>
                    <th scope="col">Version</th>
                    <th scope="col">Status</th>
                    <th scope="col">Reason</th>
                    <th scope="col">Watermark</th>
                    <th scope="col">Oracle snapshot</th>
                    <th scope="col">Issued</th>
                  </tr>
                </thead>
                <tbody>
                  {verdicts.map((verdict) => (
                    <tr key={verdict.verdict_id}>
                      <td>v{verdict.version}</td>
                      <td>
                        <span className={badge(verdict.status)}>
                          {verdict.status}
                        </span>
                      </td>
                      <td>{verdict.reason}</td>
                      <td>{verdict.event_watermark}</td>
                      <td className="mono">
                        {verdict.oracle_snapshot_id ?? "—"}
                      </td>
                      <td>{verdict.issued_at}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        ) : null}

        <section className="panel">
          <h2>Capabilities</h2>
          <p className="muted">
            Emergency revocation immediately rejects this run&apos;s producer
            evidence capabilities. It cannot be undone.
          </p>
          <div className="row" style={{ alignItems: "flex-end" }}>
            <div style={{ flex: 1 }}>
              <label htmlFor="revoke-reason">Reason</label>
              <input
                id="revoke-reason"
                value={revokeReason}
                maxLength={500}
                onChange={(event) => setRevokeReason(event.target.value)}
              />
            </div>
            <button
              id="revoke-capabilities"
              className="danger"
              type="button"
              onClick={() => void revokeCapabilities()}
              disabled={busy || !revokeAcknowledged}
            >
              Revoke capabilities
            </button>
          </div>
          <label
            htmlFor="revoke-ack"
            style={{
              display: "flex",
              gap: 8,
              alignItems: "center",
              marginTop: 10,
            }}
          >
            <input
              id="revoke-ack"
              type="checkbox"
              checked={revokeAcknowledged}
              onChange={(event) => setRevokeAcknowledged(event.target.checked)}
              style={{ width: "auto" }}
            />
            I understand this cannot be undone.
          </label>
          {revokeResult ? (
            <p id="revoke-result" role="status">
              {revokeResult}
            </p>
          ) : null}
        </section>

        <section className="panel">
          <h2>Evidence summary</h2>
          <div
            className="table-scroll"
            role="region"
            aria-label="Scrollable table"
            tabIndex={0}
          >
            <table>
              <tbody>
                <tr>
                  <th>Events</th>
                  <td>{events.length}</td>
                </tr>
                <tr>
                  <th>Started</th>
                  <td>
                    {run.started_at?.replace("T", " ").slice(0, 19) ?? "—"}
                  </td>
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
                {run.config_snapshot?.isolation?.database ? (
                  <tr>
                    <th>Isolation</th>
                    <td className="mono">
                      {run.config_snapshot.isolation.profile ?? "database"} ·{" "}
                      {run.config_snapshot.isolation.database}
                      {run.config_snapshot.isolation.provider_instance
                        ? " · separate provider instance"
                        : ""}
                    </td>
                  </tr>
                ) : null}
                {report?.metrics ? (
                  <>
                    <tr>
                      <th>Attempts</th>
                      <td>{report.metrics.attempt_count ?? "—"}</td>
                    </tr>
                    <tr>
                      <th>Duration</th>
                      <td>
                        {report.metrics.duration_ms === null ||
                        report.metrics.duration_ms === undefined
                          ? "—"
                          : `${report.metrics.duration_ms} ms`}
                      </td>
                    </tr>
                    <tr>
                      <th>Duplicate effects</th>
                      <td>{report.metrics.duplicate_effect_count ?? "—"}</td>
                    </tr>
                  </>
                ) : null}
                {report?.scenario_hash ? (
                  <tr>
                    <th>Scenario hash</th>
                    <td className="mono" style={{ wordBreak: "break-all" }}>
                      {report.scenario_hash}
                    </td>
                  </tr>
                ) : null}
                {report?.contract_hash ? (
                  <tr>
                    <th>Contract hash</th>
                    <td className="mono" style={{ wordBreak: "break-all" }}>
                      {report.contract_hash}
                    </td>
                  </tr>
                ) : null}
              </tbody>
            </table>
          </div>
          {run.config_snapshot?.fault_plan?.length ? (
            <>
              <h2 style={{ marginTop: 18 }}>Fault schedule</h2>
              <ul>
                {run.config_snapshot.fault_plan.map((fault, index) => (
                  <li key={fault.id ?? index} className="mono">
                    {fault.id ?? "fault"} · {fault.layer ?? "—"} ·{" "}
                    {fault.type ?? "—"}
                  </li>
                ))}
              </ul>
              {run.config_snapshot.observation ? (
                <p className="muted">
                  Observation: checkpoints{" "}
                  {run.config_snapshot.observation.oracle_checkpoints_ms?.join(
                    ", ",
                  ) ?? "—"}{" "}
                  ms · deadline{" "}
                  {run.config_snapshot.observation.final_deadline_ms ?? "—"} ms
                </p>
              ) : null}
            </>
          ) : null}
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
        <div className="row" style={{ marginBottom: 12 }}>
          <div>
            <label htmlFor="lane-filter">Lane</label>
            <select
              id="lane-filter"
              value={laneFilter}
              onChange={(event) =>
                setLaneFilter(
                  event.target.value as "all" | "agent" | "mcp" | "backend",
                )
              }
            >
              <option value="all">All lanes</option>
              <option value="agent">Agent</option>
              <option value="mcp">MCP</option>
              <option value="backend">Backend</option>
            </select>
          </div>
          <div>
            <label htmlFor="event-type-filter">Event type contains</label>
            <input
              id="event-type-filter"
              value={typeFilter}
              onChange={(event) => setTypeFilter(event.target.value)}
              placeholder="e.g. provider.effect"
            />
          </div>
          <div>
            <label htmlFor="link-filter">Link method</label>
            <select
              id="link-filter"
              value={linkFilter}
              onChange={(event) => setLinkFilter(event.target.value)}
            >
              <option value="all">All links</option>
              <option value="EXPLICIT">EXPLICIT</option>
              <option value="CONTRACT">CONTRACT</option>
              <option value="HEURISTIC">HEURISTIC</option>
              <option value="UNKNOWN">UNKNOWN</option>
            </select>
          </div>
        </div>
        <p className="muted">
          Showing {shownEvents} of {totalFilteredEvents} matching event(s).
          {totalFilteredEvents > shownEvents
            ? ` Each lane is capped at ${visibleLimit}; raise the cap to load more.`
            : ""}
        </p>
        <div className="lanes">
          {filteredLanes.map((lane) => (
            <div className="lane" key={lane.lane}>
              <h3>{lane.lane}</h3>
              {lane.events.length === 0 ? (
                <p className="muted">No events.</p>
              ) : (
                lane.events.slice(0, visibleLimit).map((event) => (
                  <button
                    className="event"
                    key={event.event_id}
                    type="button"
                    aria-pressed={selectedEvent?.event_id === event.event_id}
                    onClick={() => setSelectedEvent(event)}
                  >
                    <div className="type">{event.event_type}</div>
                    <div className="meta">
                      #{event.sequence_no} · {event.source_component} ·{" "}
                      {event.link_method}/{event.confidence}
                    </div>
                    <div className="meta mono">
                      {event.occurred_at.replace("T", " ").slice(0, 23)} UTC
                    </div>
                    {event.effect_id ? (
                      <div className="meta mono">
                        effect {event.effect_id.slice(0, 8)}…
                      </div>
                    ) : null}
                  </button>
                ))
              )}
            </div>
          ))}
        </div>
        {timeline?.has_more ? (
          <div className="row" style={{ marginTop: 12 }}>
            <button
              type="button"
              className="secondary"
              onClick={() => void loadMoreEvents()}
              disabled={loadingMore}
            >
              {loadingMore ? "Loading…" : "Load more events from server"}
            </button>
          </div>
        ) : null}
        {totalFilteredEvents > shownEvents ? (
          <div className="row" style={{ marginTop: 12 }}>
            <button
              type="button"
              className="secondary"
              onClick={() => setVisibleLimit((value) => value + 100)}
            >
              Show 100 more per lane
            </button>
          </div>
        ) : null}
        {selectedEvent ? (
          <div className="panel" role="region" aria-label="Event detail">
            <div className="row">
              <h3>
                Event {selectedEvent.sequence_no}: {selectedEvent.event_type}
              </h3>
              <div className="spacer" />
              <button
                type="button"
                className="secondary"
                onClick={() => setSelectedEvent(null)}
              >
                Close detail
              </button>
            </div>
            <p className="muted mono">
              {selectedEvent.event_id} · {selectedEvent.occurred_at}
            </p>
            <pre tabIndex={0} aria-label="Scrollable raw data">
              {JSON.stringify(selectedEvent.attributes, null, 2)}
            </pre>
          </div>
        ) : null}
      </section>

      <section className="panel">
        <h2>Raw events</h2>
        <pre tabIndex={0} aria-label="Scrollable raw data">
          {JSON.stringify(events, null, 2)}
        </pre>
      </section>

      <p>
        <Link href="/runs">← Back to runs</Link>
      </p>
    </>
  );
}
