import assert from "node:assert/strict";
import test from "node:test";

import {
  allowedQuery,
  isAllowed,
  isUuid,
  normalizePath,
} from "../lib/allowlist";

test("allowlisted method/path pairs pass", () => {
  assert.equal(isAllowed("GET", "/projects"), true);
  assert.equal(isAllowed("POST", "/projects"), true);
  assert.equal(isAllowed("GET", "/runs"), true);
  assert.equal(isAllowed("GET", "/matrix"), true);
  assert.equal(isAllowed("POST", "/runs"), true);
  assert.equal(
    isAllowed("GET", "/runs/11111111-1111-4111-8111-111111111111"),
    true,
  );
  assert.equal(
    isAllowed("GET", "/runs/11111111-1111-4111-8111-111111111111/timeline"),
    true,
  );
  assert.equal(
    isAllowed("POST", "/runs/11111111-1111-4111-8111-111111111111/replay"),
    true,
  );
});

test("fault-plan dry-run is allowlisted for POST only", () => {
  assert.equal(isAllowed("POST", "/fault-plans/dry-run"), true);
  assert.equal(isAllowed("GET", "/fault-plans/dry-run"), false);
  assert.equal(isAllowed("POST", "/fault-plans"), false);
  assert.equal(isAllowed("POST", "/fault-plans/dry-run/extra"), false);
});

test("target probe route is POST-only and requires a UUID", () => {
  const id = "11111111-1111-4111-8111-111111111111";
  assert.equal(isAllowed("POST", `/targets/${id}/probe`), true);
  assert.equal(isAllowed("GET", `/targets/${id}/probe`), false);
  assert.equal(isAllowed("POST", "/targets/not-a-uuid/probe"), false);
  assert.equal(isAllowed("POST", `/targets/${id}/probe/extra`), false);
});

test("unlisted methods and arbitrary paths are rejected", () => {
  assert.equal(isAllowed("DELETE", "/projects"), false);
  assert.equal(isAllowed("PUT", "/runs"), false);
  assert.equal(isAllowed("GET", "/admin"), false);
  assert.equal(isAllowed("GET", "/runs/../../etc/passwd"), false);
  assert.equal(
    isAllowed("GET", "/runs/11111111-1111-4111-8111-111111111111/report/extra"),
    false,
  );
});

test("path segments cannot traverse", () => {
  assert.equal(normalizePath(["runs", "abc"]), "/runs/abc");
  assert.throws(() => normalizePath(["..", "etc"]));
  assert.throws(() => normalizePath(["a/b"]));
});

test("query parameters are filtered", () => {
  const query = allowedQuery(
    new URL("http://localhost/api?project_id=p&evil=1&state=RUNNING&limit=50"),
  );
  assert.deepEqual([...query.keys()], ["project_id", "state", "limit"]);
  assert.equal(query.get("evil"), null);
});

test("UUID helper", () => {
  assert.equal(isUuid("11111111-1111-4111-8111-111111111111"), true);
  assert.equal(isUuid("not-a-uuid"), false);
});
