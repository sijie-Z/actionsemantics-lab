import assert from "node:assert/strict";
import test from "node:test";

process.env.ASL_SESSION_SECRET = "x".repeat(32);
process.env.ASL_HTTPS = "0";

import {
  constantTimeEquals,
  issueSession,
  sessionCookieName,
  sessionCookieOptions,
  verifySession,
} from "../lib/session";

test("issued session verifies and carries a CSRF token", () => {
  const { payload, token } = issueSession();
  const verified = verifySession(token);
  assert.ok(verified);
  assert.equal(verified.sid, payload.sid);
  assert.equal(verified.csrf, payload.csrf);
  assert.equal(payload.csrf.length >= 32, true);
  assert.ok(payload.exp - Math.floor(Date.now() / 1000) <= 8 * 60 * 60);
});

test("tampered or malformed sessions are rejected", () => {
  const { token } = issueSession();
  assert.equal(verifySession(`${token}x`), null);
  assert.equal(verifySession(token.slice(0, -2)), null);
  assert.equal(verifySession("not-a-token"), null);
  assert.equal(verifySession(`${token}.extra`), null);
  assert.equal(verifySession(`${token} `), null);
  assert.equal(verifySession(undefined), null);
});

test("cookie is HttpOnly/same-site strict and Secure only under HTTPS", () => {
  const options = sessionCookieOptions();
  assert.equal(sessionCookieName(), "asl_session");
  assert.equal(options.httpOnly, true);
  assert.equal(options.sameSite, "strict");
  assert.equal(options.path, "/");
  assert.equal(options.secure, false);
  assert.equal(options.maxAge, 8 * 60 * 60);
});

test("HTTPS uses the __Host cookie and Secure", () => {
  process.env.ASL_HTTPS = "1";
  try {
    assert.equal(sessionCookieName(), "__Host-asl_session");
    assert.equal(sessionCookieOptions().secure, true);
  } finally {
    process.env.ASL_HTTPS = "0";
  }
});

test("constant-time comparison rejects different lengths and values", () => {
  assert.equal(constantTimeEquals("abc", "abc"), true);
  assert.equal(constantTimeEquals("abc", "abd"), false);
  assert.equal(constantTimeEquals("abc", "abcd"), false);
});
