import type { Metadata } from "next";
import Link from "next/link";

import { DEMO_DATASETS } from "./data/datasets";

export const metadata: Metadata = {
  description:
    "Read-only replay datasets of pre-recorded synthetic runs. No target, Control API, or API key is used.",
};

function badge(value: string): string {
  if (value === "PASS" || value === "COMPLETED") return "badge ok";
  if (value === "FAIL" || value === "ERROR" || value === "FAILED")
    return "badge bad";
  if (value === "UNKNOWN" || value === "RUNNING" || value === "QUEUED")
    return "badge warn";
  return "badge";
}

export default function DemoIndexPage() {
  return (
    <>
      <h1>Replay demo</h1>
      <p className="subtitle">
        Static, read-only replay datasets rendered from bundled JSON. No target
        is executed, no Control API call is made, and no API key is required.
      </p>

      <section className="panel" aria-label="Demo dataset index">
        <h2>Dataset index</h2>
        <table>
          <thead>
            <tr>
              <th scope="col">Dataset</th>
              <th scope="col">Result</th>
              <th scope="col">Protocol</th>
              <th scope="col">Seed</th>
              <th scope="col">Description</th>
              <th scope="col">Open</th>
            </tr>
          </thead>
          <tbody>
            {DEMO_DATASETS.map((dataset) => (
              <tr key={dataset.id}>
                <td className="mono">{dataset.id}</td>
                <td>
                  <span className={badge(dataset.report.result)}>
                    {dataset.report.result}
                  </span>
                </td>
                <td className="mono">{dataset.report.protocol_profile}</td>
                <td className="mono">{dataset.report.seed}</td>
                <td>{dataset.description}</td>
                <td>
                  <Link href={`/demo/${dataset.id}`}>Open replay</Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <h2>Safety</h2>
        <p className="muted">
          Every dataset is a frozen synthetic recording. The pages are
          read-only, require no credentials, and never contact a payment
          provider, MCP target, or the Control API.
        </p>
      </section>
    </>
  );
}
