export type Lane = "agent" | "mcp" | "backend";

/**
 * Source-component → timeline lane mapping.
 *
 * This mirrors the Control API's `/runs/{id}/timeline` partition in
 * `services/api/app.py` exactly: agent/client/client_sdk/test_driver events are
 * the agent lane, proxy/mcp_server events are the MCP lane, and every other
 * producer (payment_simulator, business_backend, oracle, orchestrator, ...)
 * falls into the backend lane. Unknown sources must not be dropped silently —
 * the live API places them in the backend lane, and the static demo must render
 * the same partition it would get from a live run.
 */
const AGENT_SOURCES = new Set(["agent", "client", "client_sdk", "test_driver"]);
const MCP_SOURCES = new Set(["proxy", "mcp_server"]);

export function laneForSource(source: string): Lane {
  if (AGENT_SOURCES.has(source)) return "agent";
  if (MCP_SOURCES.has(source)) return "mcp";
  return "backend";
}
