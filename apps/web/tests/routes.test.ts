import assert from "node:assert/strict";
import test from "node:test";

import { documentTitle, routeTitle } from "../lib/routes";

test("route titles cover the app routes", () => {
  assert.equal(routeTitle("/"), "Workspace");
  assert.equal(routeTitle(""), "Workspace");
  assert.equal(routeTitle("/runs"), "Runs");
  assert.equal(
    routeTitle("/runs/22222222-2222-4222-8222-222222222222"),
    "Run detail",
  );
  assert.equal(routeTitle("/matrix"), "Matrix");
  assert.equal(routeTitle("/faults"), "Faults");
  assert.equal(routeTitle("/demo"), "Replay demo");
  assert.equal(routeTitle("/demo/refund-pass-single"), "Replay demo");
  assert.equal(routeTitle("/login"), "Sign in");
  assert.equal(routeTitle("/unmapped"), "Not found");
  assert.equal(documentTitle("/unmapped"), "Not found · ActionSemantics Lab");
});

test("document titles append the product name", () => {
  assert.equal(documentTitle("/"), "Workspace · ActionSemantics Lab");
  assert.equal(documentTitle("/runs"), "Runs · ActionSemantics Lab");
  assert.equal(documentTitle("/runs/abc"), "Run detail · ActionSemantics Lab");
});
