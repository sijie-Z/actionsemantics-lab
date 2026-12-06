import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import {
  DEMO_DATASETS,
  getDemoDataset,
  type DemoDataset,
  type DemoEvent,
} from "../data/datasets";

export const metadata: Metadata = {
  title: "Static Replay Demo | ActionSemantics Lab",
  description:
    "Read-only replay of a pre-recorded synthetic run. Not a live experiment; no target was executed.",
};

type Lane = "agent" | "mcp" | "backend";

const LANE_BY_SOURCE: Record<string, Lane> = {
  agent: "agent",
  mcp_server: "mcp",
  proxy: "mcp",
  client: "agent",
  client_sdk: "agent",
  test_driver: "agent",
  payment_simulator: "backend",
  business_backend: "backend",
  oracle: "backend",
  orchestrator: "backend",
};

const LANE_ORDER: Lane[] = ["agent", "mcp", "backend"];

const LANE_LABELS: Record<Lane, string> = {
  agent: "Agent",
  mcp: "MCP",
  backend: "Backend",
};

function eventsByLane(dataset: DemoDataset): Record<Lane, DemoEvent[]> {
  const lanes: Record<Lane, DemoEvent[]> = { agent: [], mcp: [], backend: [] };
  for (const event of dataset.events) {
    const lane = LANE_BY_SOURCE[event.source_component];
    if (lane) lanes[lane].push(event);
  }
  return lanes;
}

function badge(value: string): string {
  if (value === "PASS" || value === "COMPLETED") return "badge ok";
  if (value === "FAIL" || value === "ERROR" || value === "FAILED")
    return "badge bad";
  if (value === "UNKNOWN" || value === "RUNNING" || value === "QUEUED")
    return "badge warn";
  return "badge";
}

function formatTimestamp(value: string): string {
  return value.replace("T", " ").replace("Z", " UTC");
}

function formatMinorUnits(value: number, currency: string): string {
  return `${value.toLocaleString("en-US")} ${currency} minor units`;
}

export default async function DemoPage({
  params,
}: {
  params: Promise<{ datasetId: string }>;
}) {
  const { datasetId } = await params;
  const dataset = getDemoDataset(datasetId);
  if (!dataset) notFound();
  const report = dataset.report;
  const lanes = eventsByLane(dataset);
  return (
    <>
      <h1>Replay demo</h1>
      <p className="subtitle">
        Static, read-only view of a pre-recorded synthetic run. The page is
        rendered from bundled JSON, with no API key, Control API request, or
        target execution.
      </p>

      <section
        className="panel"
        aria-label="Demo disclaimer"
        style={{ borderColor: "#5c4a12" }}
      >
        <div className="row">
          <span className="badge warn">Pre-recorded</span>
          <span className="badge">Synthetic data</span>
          <span className="badge">No target executed</span>
        </div>
        <p style={{ marginBottom: 0 }}>
          This is a pre-recorded synthetic run, not a live experiment. No target
          was executed, no API key is required, and no Control API call is made.
        </p>
      </section>

      <section className="panel" aria-label="Demo dataset index">
        <h2>Dataset index</h2>
        <p className="muted">
          Bundled pre-recorded datasets. No live API or target is contacted.
        </p>
        <table>
          <thead>
            <tr>
              <th>Dataset</th>
              <th>Result</th>
              <th>Protocol</th>
              <th>Seed</th>
              <th>Open</th>
            </tr>
          </thead>
          <tbody>
            {DEMO_DATASETS.map((candidate) => (
              <tr key={candidate.id}>
                <td className="mono">{candidate.id}</td>
                <td>
                  <span className={badge(candidate.report.result)}>
                    {candidate.report.result}
                  </span>
                </td>
                <td className="mono">{candidate.report.protocol_profile}</td>
                <td className="mono">{candidate.report.seed}</td>
                <td>
                  {candidate.id === dataset.id ? (
                    <span className="muted">Current</span>
                  ) : (
                    <Link href={`/demo/${candidate.id}`}>Open replay</Link>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>Run metadata</h2>
        <table>
          <tbody>
            <tr>
              <th>Run ID</th>
              <td className="mono">{report.run_id}</td>
            </tr>
            <tr>
              <th>Result</th>
              <td>
                <span className={badge(report.result)}>{report.result}</span>
                <span className="badge" style={{ marginLeft: 8 }}>
                  {report.run_state}
                </span>
              </td>
            </tr>
            <tr>
              <th>Protocol</th>
              <td className="mono">{report.protocol_profile}</td>
            </tr>
            <tr>
              <th>Seed</th>
              <td className="mono">{report.seed}</td>
            </tr>
            <tr>
              <th>Duration</th>
              <td className="mono">{report.metrics.duration_ms} ms</td>
            </tr>
          </tbody>
        </table>
      </section>

      <div className="grid">
        <section className="panel">
          <h2>Oracle verdict</h2>
          <table>
            <tbody>
              <tr>
                <th>Outcome</th>
                <td>
                  <span className="badge">{report.oracle_verdict.outcome}</span>
                </td>
              </tr>
              <tr>
                <th>Confidence</th>
                <td>
                  <span className="badge">
                    {report.oracle_verdict.confidence}
                  </span>
                </td>
              </tr>
              <tr>
                <th>Final effects</th>
                <td className="mono">
                  {report.oracle_verdict.final_effect_count}
                </td>
              </tr>
              <tr>
                <th>Final amount</th>
                <td className="mono">
                  {formatMinorUnits(
                    report.oracle_verdict.final_amount_minor,
                    report.oracle_verdict.currency,
                  )}
                </td>
              </tr>
              <tr>
                <th>Delta effects</th>
                <td className="mono">
                  {report.oracle_verdict.delta_effect_count}
                </td>
              </tr>
              <tr>
                <th>Link method</th>
                <td className="mono">{report.oracle_verdict.link_method}</td>
              </tr>
            </tbody>
          </table>
        </section>

        <section className="panel">
          <h2>Contract violations</h2>
          {report.violations.length === 0 ? (
            <p className="muted">No violations in this replay.</p>
          ) : (
            <ul>
              {report.violations.map((violation) => (
                <li
                  key={`${violation.invariant_id}-${violation.code}`}
                  className="mono"
                >
                  {violation.code} ({violation.invariant_id}): expected{" "}
                  {String(violation.expected)}, observed{" "}
                  {String(violation.observed)}
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <section className="panel">
        <h2>Fault schedule</h2>
        <table>
          <thead>
            <tr>
              <th>Fault</th>
              <th>Type</th>
              <th>Layer</th>
              <th>Scheduled</th>
              <th>Fired</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {report.faults.map((fault) => (
              <tr key={fault.fault_id}>
                <td className="mono">{fault.fault_id}</td>
                <td className="mono">{fault.type}</td>
                <td className="mono">{fault.layer}</td>
                <td className="mono">{formatTimestamp(fault.scheduled_at)}</td>
                <td className="mono">{formatTimestamp(fault.fired_at)}</td>
                <td>
                  <span
                    className={
                      fault.status === "FIRED" ? "badge warn" : "badge"
                    }
                  >
                    {fault.status}
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel" id="timeline">
        <h2>Three-lane effect timeline</h2>
        <p className="muted">
          Events grouped by source component. Agent, MCP, and Backend evidence
          stay in separate lanes; sequence numbers are preserved from the
          recording.
        </p>
        <div className="lanes">
          {LANE_ORDER.map((lane) => (
            <div className="lane" key={lane}>
              <h3>{LANE_LABELS[lane]}</h3>
              {lanes[lane].length === 0 ? (
                <p className="muted">No events.</p>
              ) : (
                lanes[lane].map((event) => (
                  <div className="event" key={event.event_id}>
                    <div className="type">{event.event_type}</div>
                    <div className="meta">
                      #{event.sequence_no} · {event.source_component} ·{" "}
                      {event.link_method}/{event.confidence}
                    </div>
                    {event.effect_id ? (
                      <div className="meta mono">effect {event.effect_id}</div>
                    ) : null}
                  </div>
                ))
              )}
            </div>
          ))}
        </div>
      </section>

      <details className="panel">
        <summary style={{ cursor: "pointer" }}>
          Raw events ({dataset.events.length})
        </summary>
        <p className="muted">
          Untouched event records bundled with this static demo.
        </p>
        <pre>{JSON.stringify(dataset.events, null, 2)}</pre>
      </details>
    </>
  );
}
