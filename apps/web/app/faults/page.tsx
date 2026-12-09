"use client";

import { useEffect, useState } from "react";

import { ApiError, apiJson } from "@/lib/client";

type DryRunFault = {
  id: string;
  type: string;
  at_ms: number;
  delay_ms: number;
};

type DryRunEvent = {
  event: string;
  faults: DryRunFault[];
};

type DryRunResult = {
  seed: number;
  fingerprint: string;
  events: DryRunEvent[];
  fired: string[];
  unmatched: string[];
};

const DEFAULT_PLAN = JSON.stringify(
  [
    {
      id: "FC-DRY-DROP",
      layer: "proxy",
      type: "drop_before_forward",
      trigger: "proxy.request.received",
      at_ms: 0,
    },
    {
      id: "FC-DRY-LATE",
      layer: "payment_simulator",
      type: "detach_and_delay_commit",
      trigger: "server.downstream.accepted",
      delay_ms: 250,
    },
  ],
  null,
  2,
);

export default function FaultsPage() {
  const [planText, setPlanText] = useState(DEFAULT_PLAN);
  const [seed, setSeed] = useState("0");
  const [eventsText, setEventsText] = useState("");
  const [result, setResult] = useState<DryRunResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setResult(null);
  }, [planText, seed, eventsText]);

  async function dryRun(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const parsedSeed = Number(seed);
      if (!Number.isInteger(parsedSeed)) {
        setError("Seed must be an integer.");
        return;
      }
      const plan = JSON.parse(planText) as unknown;
      const events = eventsText
        .split(",")
        .map((name) => name.trim())
        .filter(Boolean);
      const body: Record<string, unknown> = {
        fault_plan: plan,
        seed: parsedSeed,
      };
      if (events.length > 0) body.events = events;
      const data = await apiJson<DryRunResult>("/fault-plans/dry-run", {
        method: "POST",
        body: JSON.stringify(body),
      });
      setResult(data);
    } catch (err) {
      setResult(null);
      if (err instanceof ApiError) {
        setError(err.message || err.code);
      } else if (err instanceof SyntaxError) {
        setError(err.message || "Fault plan is not valid JSON.");
      } else {
        setError("Dry run failed.");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>Faults</h1>
      <p className="subtitle">
        Preview which event-gated faults would fire in a seeded fault plan. The
        dry run simulates event order only: it does not execute a target, create
        a run, or write to the database. Trigger names are canonical events from
        the event catalog; leave the event list empty to use the default
        lifecycle sequence.
      </p>

      {error ? (
        <p className="error" role="alert">
          {error}
        </p>
      ) : null}

      <section className="panel">
        <form onSubmit={dryRun}>
          <label htmlFor="fault-plan">Fault plan JSON</label>
          <textarea
            id="fault-plan"
            value={planText}
            onChange={(event) => setPlanText(event.target.value)}
            spellCheck={false}
          />
          <div className="grid" style={{ marginTop: 12 }}>
            <div>
              <label htmlFor="fault-seed">Seed</label>
              <input
                id="fault-seed"
                value={seed}
                onChange={(event) => setSeed(event.target.value)}
                inputMode="numeric"
                required
              />
            </div>
            <div>
              <label htmlFor="fault-events">
                Events (optional, comma-separated)
              </label>
              <input
                id="fault-events"
                value={eventsText}
                onChange={(event) => setEventsText(event.target.value)}
                placeholder="proxy.request.received, run.finalized"
              />
            </div>
          </div>
          <div className="row" style={{ marginTop: 12 }}>
            <button type="submit" disabled={busy}>
              Dry run
            </button>
          </div>
        </form>
      </section>

      {result ? (
        <section className="panel">
          <div className="row">
            <h2>Dry-run result</h2>
            <div className="spacer" />
            <span className="badge">seed {result.seed}</span>
            <span className={result.fired.length > 0 ? "badge ok" : "badge"}>
              {result.fired.length} fired
            </span>
            <span
              className={result.unmatched.length > 0 ? "badge warn" : "badge"}
            >
              {result.unmatched.length} unmatched
            </span>
          </div>

          <h3>Fingerprint</h3>
          <p className="mono" style={{ wordBreak: "break-all" }}>
            {result.fingerprint}
          </p>

          <div className="grid">
            <div>
              <h3>Fired fault IDs</h3>
              {result.fired.length === 0 ? (
                <p className="muted">No configured fault fired.</p>
              ) : (
                <div className="row">
                  {result.fired.map((id) => (
                    <span className="badge ok" key={id}>
                      {id}
                    </span>
                  ))}
                </div>
              )}
            </div>
            <div>
              <h3>Unmatched fault IDs</h3>
              {result.unmatched.length === 0 ? (
                <p className="muted">
                  Every configured fault matched an event.
                </p>
              ) : (
                <div className="row">
                  {result.unmatched.map((id) => (
                    <span className="badge warn" key={id}>
                      {id}
                    </span>
                  ))}
                </div>
              )}
            </div>
          </div>

          <h3>Event → fault</h3>
          <table>
            <thead>
              <tr>
                <th scope="col">Event</th>
                <th scope="col">Faults</th>
              </tr>
            </thead>
            <tbody>
              {result.events.map((item, index) => (
                <tr key={`${item.event}-${index}`}>
                  <td className="mono">{item.event}</td>
                  <td>
                    {item.faults.length === 0 ? (
                      <span className="muted">—</span>
                    ) : (
                      item.faults.map((fault) => (
                        <div className="mono" key={fault.id}>
                          {fault.id} · {fault.type} · at {fault.at_ms} ms ·
                          delay {fault.delay_ms} ms
                        </div>
                      ))
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted" style={{ marginTop: 12 }}>
            This preview reports scheduling only. It does not decide PASS, FAIL,
            or UNKNOWN for any run.
          </p>
        </section>
      ) : null}
    </>
  );
}
