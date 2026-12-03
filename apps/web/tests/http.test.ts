import assert from "node:assert/strict";
import test from "node:test";

process.env.ASL_SESSION_SECRET = "y".repeat(32);
process.env.ASL_ALLOWED_ORIGINS = "http://localhost:3000";
process.env.ASL_ALLOWED_HOSTS = "localhost,127.0.0.1";

import { NextRequest } from "next/server";

import {
  hostAllowed,
  mutationGuard,
  originAllowed,
  sameOriginFetch,
} from "../lib/http";
import { issueSession } from "../lib/session";

function request(headers: Record<string, string>): NextRequest {
  return new NextRequest("http://localhost:3000/api/control/projects", {
    method: "POST",
    headers,
  });
}

test("host and origin checks are exact", () => {
  assert.equal(hostAllowed(request({ host: "localhost:3000" })), true);
  assert.equal(hostAllowed(request({ host: "evil.example:3000" })), false);
  assert.equal(
    originAllowed(request({ origin: "http://localhost:3000" })),
    true,
  );
  assert.equal(
    originAllowed(request({ origin: "http://evil.example" })),
    false,
  );
  assert.equal(originAllowed(request({ origin: "null" })), false);
  assert.equal(
    sameOriginFetch(request({ "sec-fetch-site": "same-origin" })),
    true,
  );
  assert.equal(
    sameOriginFetch(request({ "sec-fetch-site": "cross-site" })),
    false,
  );
});

test("mutation guard rejects missing origin/fetch metadata/CSRF", () => {
  const { payload } = issueSession();
  const base = {
    host: "localhost:3000",
    origin: "http://localhost:3000",
    "sec-fetch-site": "same-origin",
    "x-asl-csrf": payload.csrf,
  };
  assert.equal(mutationGuard(request(base), payload), null);
  assert.equal(
    mutationGuard(request({ ...base, origin: "http://evil.example" }), payload)
      ?.status,
    403,
  );
  assert.equal(
    mutationGuard(request({ ...base, "sec-fetch-site": "cross-site" }), payload)
      ?.status,
    403,
  );
  assert.equal(
    mutationGuard(request({ ...base, "x-asl-csrf": "wrong" }), payload)?.status,
    403,
  );
  assert.equal(
    mutationGuard(request({ ...base, host: "evil.example" }), payload)?.status,
    400,
  );
});
