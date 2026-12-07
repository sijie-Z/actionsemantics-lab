import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import http from "node:http";
import path from "node:path";
import test from "node:test";

const BOOTSTRAP = "test-bootstrap-token";
const CONTROL = "test-control-token";
const SESSION_SECRET = "z".repeat(32);

function startMockApi() {
  const seen = [];
  const server = http.createServer((request, response) => {
    let body = "";
    request.on("data", (chunk) => {
      body += chunk;
    });
    request.on("end", () => {
      seen.push({
        method: request.method,
        url: request.url,
        authorization: request.headers.authorization,
        body,
      });
      const pathname = request.url.split("?")[0];
      if (
        request.method === "GET" &&
        /^\/api\/v1\/runs\/[^/]+\/report$/.test(pathname)
      ) {
        response.setHeader("content-type", "text/html; charset=utf-8");
        response.setHeader(
          "content-security-policy",
          "default-src 'none'; style-src 'unsafe-inline'",
        );
        response.setHeader("x-frame-options", "DENY");
        response.setHeader("x-content-type-options", "nosniff");
        response.end("<html>report</html>");
        return;
      }
      response.setHeader("content-type", "application/json");
      if (request.method === "GET" && request.url === "/api/v1/projects") {
        response.end(JSON.stringify([]));
        return;
      }
      if (request.method === "POST" && request.url === "/api/v1/projects") {
        response.statusCode = 201;
        response.end(JSON.stringify({ id: "p1", name: "BFF E2E" }));
        return;
      }
      response.statusCode = 404;
      response.end(JSON.stringify({ code: "NOT_FOUND" }));
    });
  });
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => {
      resolve({ server, seen, port: server.address().port });
    });
  });
}

async function waitFor(url, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url, { redirect: "manual" });
      if (response.status < 500) return;
    } catch {
      // not ready yet
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error("Next server did not become ready");
}

test("BFF login, CSRF, allowlist and bearer isolation", async () => {
  const mock = await startMockApi();
  const appDir = path.resolve(import.meta.dirname, "..");
  const nextBin = path.resolve(appDir, "node_modules/next/dist/bin/next");
  const next = spawn(
    process.execPath,
    [nextBin, "start", "-p", "3100", "-H", "127.0.0.1"],
    {
      cwd: appDir,
      env: {
        ...process.env,
        ASL_CONTROL_API_TOKEN: CONTROL,
        ASL_UI_BOOTSTRAP_TOKEN: BOOTSTRAP,
        ASL_SESSION_SECRET: SESSION_SECRET,
        CONTROL_API_BASE_URL: `http://127.0.0.1:${mock.port}`,
        ASL_ALLOWED_ORIGINS: "http://127.0.0.1:3100",
        ASL_ALLOWED_HOSTS: "127.0.0.1,localhost",
        ASL_HTTPS: "0",
      },
      stdio: ["ignore", "ignore", "inherit"],
    },
  );
  try {
    await waitFor("http://127.0.0.1:3100/login", 90000);
    const base = "http://127.0.0.1:3100";
    const shellResponse = await fetch(`${base}/login`);
    assert.equal(shellResponse.status, 200);
    assert.match(
      shellResponse.headers.get("content-security-policy") ?? "",
      /frame-ancestors 'none'/,
    );
    assert.equal(shellResponse.headers.get("x-frame-options"), "DENY");
    const browserHeaders = {
      origin: base,
      "sec-fetch-site": "same-origin",
      "content-type": "application/json",
    };
    const loginCsrf = "e2e-login-csrf-token";
    const loginCsrfHeaders = {
      "x-asl-csrf": loginCsrf,
      cookie: `asl_login_csrf=${loginCsrf}`,
    };
    const loginHeaders = { ...browserHeaders, ...loginCsrfHeaders };

    const wrong = await fetch(`${base}/api/auth/login`, {
      method: "POST",
      headers: loginHeaders,
      body: JSON.stringify({ bootstrap_token: "wrong" }),
    });
    assert.equal(wrong.status, 401);

    const nullOrigin = await fetch(`${base}/api/auth/login`, {
      method: "POST",
      headers: { ...loginHeaders, origin: "null" },
      body: JSON.stringify({ bootstrap_token: BOOTSTRAP }),
    });
    assert.equal(nullOrigin.status, 403);

    const noFetchMetadata = await fetch(`${base}/api/auth/login`, {
      method: "POST",
      headers: { ...loginHeaders, "sec-fetch-site": "" },
      body: JSON.stringify({ bootstrap_token: BOOTSTRAP }),
    });
    assert.equal(noFetchMetadata.status, 403);

    const login = await fetch(`${base}/api/auth/login`, {
      method: "POST",
      headers: loginHeaders,
      body: JSON.stringify({ bootstrap_token: BOOTSTRAP }),
    });
    assert.equal(login.status, 200);
    assert.equal(login.headers.get("cache-control"), "no-store");
    const cookie =
      login.headers.getSetCookie?.()[0] ?? login.headers.get("set-cookie");
    assert.ok(cookie);
    assert.match(cookie, /asl_session=/);
    assert.match(cookie, /HttpOnly/i);
    assert.match(cookie, /SameSite=Strict/i);
    assert.match(cookie, /Path=\//i);
    assert.equal(cookie.includes("Secure"), false);
    const { csrf } = await login.json();
    assert.ok(csrf.length >= 32);

    // Login is itself a mutation: a missing or mismatched double-submit CSRF
    // pair must be rejected. The successful login above cleared the rate-limit
    // bucket, so these two attempts start a fresh window.
    const loginMissingCsrf = await fetch(`${base}/api/auth/login`, {
      method: "POST",
      headers: { ...browserHeaders, cookie: `asl_login_csrf=${loginCsrf}` },
      body: JSON.stringify({ bootstrap_token: BOOTSTRAP }),
    });
    assert.equal(loginMissingCsrf.status, 403);

    const loginMismatchedCsrf = await fetch(`${base}/api/auth/login`, {
      method: "POST",
      headers: {
        ...browserHeaders,
        "x-asl-csrf": "different-value",
        cookie: `asl_login_csrf=${loginCsrf}`,
      },
      body: JSON.stringify({ bootstrap_token: BOOTSTRAP }),
    });
    assert.equal(loginMismatchedCsrf.status, 403);

    const csrfResponse = await fetch(`${base}/api/auth/csrf`, {
      headers: { cookie: cookie.split(";")[0] },
    });
    assert.equal(csrfResponse.status, 200);
    assert.equal((await csrfResponse.json()).csrf, csrf);

    const cookieHeader = { cookie: cookie.split(";")[0] };
    const projects = await fetch(`${base}/api/control/projects`, {
      headers: cookieHeader,
    });
    assert.equal(projects.status, 200);
    assert.deepEqual(await projects.json(), []);

    const missingCsrf = await fetch(`${base}/api/control/projects`, {
      method: "POST",
      headers: { ...browserHeaders, ...cookieHeader },
      body: JSON.stringify({ name: "blocked" }),
    });
    assert.equal(missingCsrf.status, 403);

    const wrongOrigin = await fetch(`${base}/api/control/projects`, {
      method: "POST",
      headers: {
        ...browserHeaders,
        ...cookieHeader,
        origin: "http://evil.example",
        "x-asl-csrf": csrf,
      },
      body: JSON.stringify({ name: "blocked" }),
    });
    assert.equal(wrongOrigin.status, 403);

    const created = await fetch(`${base}/api/control/projects`, {
      method: "POST",
      headers: { ...browserHeaders, ...cookieHeader, "x-asl-csrf": csrf },
      body: JSON.stringify({ name: "BFF E2E" }),
    });
    assert.equal(created.status, 201);
    assert.equal(created.headers.get("cache-control"), "no-store");
    assert.equal((await created.json()).name, "BFF E2E");
    const upstreamCreate = mock.seen.find(
      (entry) => entry.method === "POST" && entry.url === "/api/v1/projects",
    );
    assert.ok(upstreamCreate);
    assert.equal(upstreamCreate.authorization, `Bearer ${CONTROL}`);
    assert.equal(JSON.parse(upstreamCreate.body).name, "BFF E2E");

    const report = await fetch(
      `${base}/api/control/runs/00000000-0000-4000-8000-000000000000/report?format=html`,
      { headers: cookieHeader },
    );
    assert.equal(report.status, 200);
    // Next's global security headers apply to the BFF path; the API's stricter
    // report CSP is asserted on direct API access in the backend suite.
    assert.match(
      report.headers.get("content-security-policy") ?? "",
      /frame-ancestors 'none'/,
    );
    assert.equal(report.headers.get("x-frame-options"), "DENY");
    assert.equal(report.headers.get("x-content-type-options"), "nosniff");
    assert.equal(report.headers.get("cache-control"), "no-store");

    const arbitrary = await fetch(`${base}/api/control/admin`, {
      headers: cookieHeader,
    });
    assert.equal(arbitrary.status, 404);

    const shell = await fetch(`${base}/`);
    const html = await shell.text();
    assert.equal(html.includes(CONTROL), false);
    assert.equal(html.includes(BOOTSTRAP), false);
  } finally {
    next.kill();
    next.unref();
    mock.server.close();
  }
});
