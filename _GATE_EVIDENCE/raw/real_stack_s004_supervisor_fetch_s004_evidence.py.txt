"""Independent S-004 evidence fetch, run inside the review stack's api container.

Usage: python - <run_id>
Reads ASL_CONTROL_API_TOKEN from the container environment and prints one JSON
document with: run detail, all events, report, and run-list membership.
"""
import json
import os
import sys
import urllib.request

BASE = os.environ.get("ASL_EVIDENCE_FETCH_BASE", "http://127.0.0.1:8080")
run_id = sys.argv[1]
token = os.environ["ASL_CONTROL_API_TOKEN"]


def get(path):
    req = urllib.request.Request(
        BASE + path, headers={"Authorization": "Bearer " + token}
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


run = get("/api/v1/runs/" + run_id)
events = []
after = 0
while True:
    page = get(
        "/api/v1/runs/%s/events?after_sequence=%d&limit=1000" % (run_id, after)
    )
    events.extend(page)
    if len(page) < 1000:
        break
    after = page[-1]["sequence_no"]
report = get("/api/v1/runs/" + run_id + "/report")
run_list = get("/api/v1/runs")
listed = [
    row.get("run_id") if isinstance(row, dict) else row
    for row in run_list
] if isinstance(run_list, list) else run_list


def first(event_type, source=None):
    for event in events:
        if event.get("event_type") != event_type:
            continue
        if source is not None and event.get("source_component") != source:
            continue
        return event
    return None


def selected(event):
    if event is None:
        return None
    attrs = event.get("attributes") or {}
    return {
        "event_id": event.get("event_id"),
        "sequence_no": event.get("sequence_no"),
        "event_type": event.get("event_type"),
        "source_component": event.get("source_component"),
        "attempt_id": event.get("attempt_id"),
        "attempt_origin": event.get("attempt_origin"),
        "attributes": attrs,
    }


action = first("agent.action.created")
retry = first("agent.retry.decision")
proxy_faults = [
    selected(e)
    for e in events
    if e.get("event_type") == "proxy.fault.fired"
    and e.get("source_component") == "proxy"
]
client_timeouts = [
    selected(e)
    for e in events
    if e.get("event_type") == "client.timeout.observed"
    and e.get("source_component") == "client"
]
status_queries = [
    selected(e)
    for e in events
    if e.get("event_type") == "read_model.query.completed"
]
violations = [
    v.get("code") if isinstance(v, dict) else v
    for v in (report.get("violations") or [])
]

summary = {
    "run": {
        "run_id": run.get("run_id", run.get("id")),
        "state": run.get("state"),
        "result": run.get("result"),
        "scenario_id": run.get("scenario_id"),
        "project_id": run.get("project_id"),
    },
    "event_count": len(events),
    "event_types": sorted({e.get("event_type") for e in events}),
    "agent_action_created": selected(action),
    "agent_retry_decision": selected(retry),
    "proxy_fault_fired": proxy_faults,
    "client_timeout_observed": client_timeouts,
    "read_model_query_completed": status_queries,
    "report": {
        "result": report.get("result"),
        "metrics": report.get("metrics"),
        "oracle_verdict": report.get("oracle_verdict"),
        "violations": report.get("violations"),
        "violation_codes": violations,
    },
    "run_listed": run_id in (listed or []),
    "raw": {
        "run": run,
        "events": events,
        "report": report,
        "run_list": run_list,
    },
}
print(json.dumps(summary, indent=2, default=str))
