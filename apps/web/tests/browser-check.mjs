import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";

import AxeBuilder from "@axe-core/playwright";
import { chromium } from "playwright-core";

const appDir = path.resolve(import.meta.dirname, "..");

/**
 * Run axe over the current page with the WCAG 2 A/AA rule set and fail on
 * serious or critical violations. Moderate/minor findings are printed but do
 * not gate the check.
 */
async function assertNoSeriousAxeViolations(page, label) {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"])
    .analyze();
  const blocking = results.violations.filter(
    (violation) =>
      violation.impact === "serious" || violation.impact === "critical",
  );
  const described = blocking.map((violation) => ({
    id: violation.id,
    impact: violation.impact,
    nodes: violation.nodes.length,
    targets: violation.nodes.map((node) => node.target),
    help: violation.help,
  }));
  assert.deepEqual(
    described,
    [],
    `${label}: serious or critical accessibility violations`,
  );
  const advisory = results.violations
    .filter(
      (violation) =>
        violation.impact !== "serious" && violation.impact !== "critical",
    )
    .map((violation) => violation.id);
  if (advisory.length > 0) {
    console.log(`axe ${label}: advisory findings ${advisory.join(",")}`);
  }
}
const controlToken = "test-control-token";
const bootstrap = process.env.UI_BOOTSTRAP_TOKEN ?? "test-bootstrap-token";
const sessionSecret = "z".repeat(32);
const outputDir = path.resolve(appDir, "../../_GATE_EVIDENCE/raw");

function which(command) {
  try {
    const resolved = execFileSync("which", [command], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
    return resolved.length > 0 ? resolved : null;
  } catch {
    return null;
  }
}

function chromiumPath() {
  if (process.env.PLAYWRIGHT_CHROMIUM) {
    if (!fs.existsSync(process.env.PLAYWRIGHT_CHROMIUM)) {
      throw new Error("PLAYWRIGHT_CHROMIUM points to a missing file");
    }
    return process.env.PLAYWRIGHT_CHROMIUM;
  }
  const candidates = [];
  if (process.platform === "win32") {
    const root = path.join(process.env.LOCALAPPDATA ?? "", "ms-playwright");
    for (const revision of [
      "chromium-1248",
      "chromium-1243",
      "chromium-1208",
    ]) {
      for (const folder of ["chrome-win64", "chrome-win"]) {
        candidates.push(path.join(root, revision, folder, "chrome.exe"));
      }
    }
  } else {
    candidates.push(
      "/usr/bin/google-chrome",
      "/usr/bin/google-chrome-stable",
      "/usr/bin/chromium",
      "/usr/bin/chromium-browser",
    );
    for (const command of [
      "google-chrome",
      "google-chrome-stable",
      "chromium",
      "chromium-browser",
      "chrome",
    ]) {
      const resolved = which(command);
      if (resolved) candidates.push(resolved);
    }
  }
  const found = candidates.find((candidate) => fs.existsSync(candidate));
  if (found) return found;
  throw new Error("No Chromium found; set PLAYWRIGHT_CHROMIUM");
}

function freePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.on("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const { port } = address;
      server.close(() => resolve(port));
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
  throw new Error(`server did not become ready: ${url}`);
}

async function startServers() {
  const mockPort = await freePort();
  const uiPort = await freePort();
  const mock = spawn(
    process.execPath,
    [path.join(appDir, "tests/mock-api.mjs")],
    {
      cwd: appDir,
      env: { ...process.env, MOCK_API_PORT: String(mockPort) },
      stdio: ["ignore", "ignore", "inherit"],
    },
  );
  const base = `http://127.0.0.1:${uiPort}`;
  const next = spawn(
    process.execPath,
    [
      path.join(appDir, "node_modules/next/dist/bin/next"),
      "start",
      "-p",
      String(uiPort),
      "-H",
      "127.0.0.1",
    ],
    {
      cwd: appDir,
      env: {
        ...process.env,
        ASL_CONTROL_API_TOKEN: controlToken,
        ASL_UI_BOOTSTRAP_TOKEN: bootstrap,
        ASL_SESSION_SECRET: sessionSecret,
        CONTROL_API_BASE_URL: `http://127.0.0.1:${mockPort}`,
        ASL_ALLOWED_ORIGINS: base,
        ASL_ALLOWED_HOSTS: "127.0.0.1,localhost",
        ASL_HTTPS: "0",
      },
      stdio: ["ignore", "ignore", "inherit"],
    },
  );
  try {
    await waitFor(`http://127.0.0.1:${mockPort}/api/v1/projects`, 30000);
    await waitFor(`${base}/login`, 90000);
  } catch (error) {
    mock.kill();
    next.kill();
    throw error;
  }
  return { base, children: [mock, next] };
}

async function main() {
  let servers = null;
  let base = process.env.UI_BASE_URL ?? null;
  if (!base) {
    servers = await startServers();
    base = servers.base;
    process.on("exit", () => {
      for (const child of servers.children) child.kill();
    });
  }
  const browser = await chromium.launch({
    executablePath: chromiumPath(),
    headless: true,
  });
  try {
    const anonContext = await browser.newContext();
    const anonPage = await anonContext.newPage();
    await anonPage.goto(`${base}/`, { waitUntil: "networkidle" });
    await anonPage.waitForURL(`${base}/login`, { timeout: 20000 });
    assert.equal(new URL(anonPage.url()).pathname, "/login");
    await anonContext.close();

    const pageContext = await browser.newContext({
      viewport: { width: 1280, height: 900 },
    });
    const page = await pageContext.newPage();
    await page.goto(`${base}/login`, { waitUntil: "networkidle" });
    await page.screenshot({
      path: path.join(outputDir, "ui-login.png"),
      fullPage: true,
    });
    // Mobile form controls must be at least 16px or iOS zooms on focus.
    await page.setViewportSize({ width: 390, height: 844 });
    const smallLoginControls = await page.evaluate(() =>
      Array.from(document.querySelectorAll("input, select, textarea"))
        .filter((element) => element.offsetParent !== null)
        .map((element) => ({
          tag: element.tagName.toLowerCase(),
          size: Number.parseFloat(window.getComputedStyle(element).fontSize),
        }))
        .filter((control) => control.size < 16),
    );
    assert.deepEqual(
      smallLoginControls,
      [],
      "login form controls below 16px cause iOS focus zoom",
    );
    await page.setViewportSize({ width: 1280, height: 900 });

    await page.fill("#bootstrap", "wrong-bootstrap-token");
    await page.click('button[type="submit"]');
    await page.waitForSelector("p.error[role='alert']", { timeout: 15000 });
    const loginError = await page.locator("p.error[role='alert']").innerText();
    assert.ok(loginError.trim().length > 0, "wrong token produced no error");
    await page.screenshot({
      path: path.join(outputDir, "ui-login-error.png"),
      fullPage: true,
    });

    await assertNoSeriousAxeViolations(page, "login (error state)");

    await page.fill("#bootstrap", bootstrap);
    await Promise.all([
      page.waitForURL(`${base}/`, { timeout: 15000 }),
      page.click('button[type="submit"]'),
    ]);
    await page.waitForSelector("h1:has-text('Workspace')", { timeout: 15000 });
    await page.waitForSelector(
      "#project-select option:has-text('Demo local refund lab')",
      { state: "attached", timeout: 15000 },
    );
    const selectedProject = await page
      .locator("#project-select option:checked")
      .innerText();
    assert.equal(selectedProject, "Demo local refund lab");
    await page.screenshot({
      path: path.join(outputDir, "ui-dashboard.png"),
      fullPage: true,
    });

    await page.waitForFunction(
      () => document.title === "Workspace · ActionSemantics Lab",
      undefined,
      { timeout: 15000 },
    );
    await page.waitForFunction(() =>
      document
        .querySelector('[aria-live="polite"]')
        ?.textContent?.includes("Workspace page loaded"),
    );
    assert.equal(
      await page.evaluate(() =>
        document.getElementById("main-content")?.getAttribute("tabindex"),
      ),
      "-1",
    );
    for (const field of [
      "#fault-plan",
      "#expected-effects",
      "#provider-profile",
      "#observation-checkpoints",
      "#observation-deadline",
      "#unknown-on-deadline",
    ]) {
      assert.equal(await page.locator(field).count(), 1, `missing ${field}`);
    }
    assert.equal(await page.inputValue("#observation-checkpoints"), "0");
    assert.equal(await page.inputValue("#observation-deadline"), "15000");
    assert.equal(await page.isChecked("#unknown-on-deadline"), true);
    assert.equal(await page.isDisabled("#unknown-on-deadline"), true);
    assert.equal(
      await page
        .locator("#unknown-on-deadline-note")
        .textContent()
        .then((text) => (text ?? "").includes("Required")),
      true,
    );
    assert.equal(
      await page.evaluate(() => {
        const skip = document.querySelector('a[href="#main-content"]');
        const focusables = Array.from(
          document.querySelectorAll(
            "a[href], button, input, select, textarea, [tabindex]",
          ),
        ).filter((element) => !element.disabled && element.tabIndex >= 0);
        return focusables[0] === skip;
      }),
      true,
      "skip link is not the first focusable element",
    );
    await page.locator("a.skip-link").focus();
    assert.equal(
      await page.evaluate(() => document.activeElement?.textContent?.trim()),
      "Skip to content",
    );
    const skipBox = await page.locator("a.skip-link").boundingBox();
    assert.ok(
      skipBox !== null && skipBox.x >= 0 && skipBox.y >= 0,
      "skip link is not visible when focused",
    );
    await page.keyboard.press("Enter");
    await page.waitForFunction(
      () => window.location.hash === "#main-content",
      undefined,
      { timeout: 5000 },
    );

    assert.equal(
      await page.locator('nav[aria-label="Primary"]').count(),
      1,
      "primary navigation is not labelled",
    );
    assert.equal(
      await page.evaluate(() => {
        const current = document.querySelectorAll(
          'nav[aria-label="Primary"] a[aria-current="page"]',
        );
        return (
          current.length === 1 &&
          current[0]?.textContent?.trim() === "Workspace"
        );
      }),
      true,
      "workspace is not the single aria-current nav link",
    );
    await assertNoSeriousAxeViolations(page, "workspace");

    // Keyboard audit: the skip link is first, the primary nav follows in
    // order, and every Tab stop paints a visible focus indicator. Reload so
    // the sequential focus starting point is the document start (the route
    // announcer focuses <main> after client navigation).
    await page.goto(`${base}/`, { waitUntil: "networkidle" });
    await page.waitForSelector("h1:has-text('Workspace')", { timeout: 15000 });
    await page.evaluate(() => {
      if (document.activeElement instanceof HTMLElement) {
        document.activeElement.blur();
      }
    });
    const tabStops = [];
    for (let index = 0; index < 9; index += 1) {
      await page.keyboard.press("Tab");
      tabStops.push(
        await page.evaluate(() => {
          const element = document.activeElement;
          if (!(element instanceof HTMLElement)) {
            return null;
          }
          const style = window.getComputedStyle(element);
          return {
            name: (
              element.getAttribute("aria-label") ||
              element.innerText ||
              element.textContent ||
              ""
            )
              .trim()
              .replace(/\s+/g, " ")
              .slice(0, 40),
            tag: element.tagName.toLowerCase(),
            visible:
              (style.outlineStyle !== "none" && style.outlineWidth !== "0px") ||
              style.boxShadow !== "none",
          };
        }),
      );
    }
    assert.equal(
      tabStops[0]?.name,
      "Skip to content",
      "skip link is not the first Tab stop",
    );
    assert.equal(
      tabStops[1]?.name,
      "AS ActionSemantics Lab",
      "brand link should follow the skip link",
    );
    assert.deepEqual(
      tabStops.slice(2, 8).map((stop) => stop?.name),
      ["Workspace", "Runs", "Matrix", "Faults", "Demo", "Login"],
      "primary navigation Tab order changed",
    );

    // The workspace form controls are also at least 16px at a phone width.
    await page.setViewportSize({ width: 390, height: 844 });
    const smallWorkspaceControls = await page.evaluate(() =>
      Array.from(document.querySelectorAll("input, select, textarea"))
        .filter((element) => element.offsetParent !== null)
        .map((element) => ({
          tag: element.tagName.toLowerCase(),
          size: Number.parseFloat(window.getComputedStyle(element).fontSize),
        }))
        .filter((control) => control.size < 16),
    );
    assert.deepEqual(
      smallWorkspaceControls,
      [],
      "workspace form controls below 16px cause iOS focus zoom",
    );
    await page.setViewportSize({ width: 1280, height: 900 });
    const withoutFocusRing = tabStops.filter((stop) => !stop?.visible);
    assert.deepEqual(
      withoutFocusRing,
      [],
      "Tab stops without a visible focus indicator",
    );

    const body = await page.locator("body").innerText();
    assert.match(body, /Workspace/);
    await page.goto(`${base}/runs/22222222-2222-4222-8222-222222222222`, {
      waitUntil: "networkidle",
    });
    await page.waitForSelector("h2:has-text('Three-lane effect timeline')", {
      timeout: 15000,
    });
    await page.waitForFunction(
      () => document.title === "Run detail · ActionSemantics Lab",
      undefined,
      { timeout: 15000 },
    );
    assert.equal(
      await page.evaluate(() => {
        const current = document.querySelectorAll(
          'nav[aria-label="Primary"] a[aria-current="page"]',
        );
        return (
          current.length === 1 && current[0]?.textContent?.trim() === "Runs"
        );
      }),
      true,
      "run detail does not mark Runs as aria-current",
    );
    assert.ok(
      (await page.locator(".table-scroll").count()) >= 1,
      "run detail tables are not in a horizontal scroll region",
    );
    const verdictHistory = page.locator("section.panel", {
      hasText: "Verdict history",
    });
    assert.equal(await verdictHistory.count(), 1, "verdict history missing");
    assert.equal(
      await verdictHistory.locator("tbody tr").count(),
      2,
      "verdict history does not list both versions",
    );
    const latestVerdict = await verdictHistory
      .locator("tbody tr")
      .nth(1)
      .innerText();
    assert.match(latestVerdict, /PASS/, "latest verdict version is not PASS");
    assert.match(latestVerdict, /3/, "verdict watermark missing");
    assert.match(latestVerdict, /—/, "no-snapshot placeholder missing");

    const revokeButton = page.locator("#revoke-capabilities");
    assert.equal(
      await revokeButton.isDisabled(),
      true,
      "revoke button must require acknowledgement",
    );
    await page.check("#revoke-ack");
    assert.equal(await revokeButton.isDisabled(), false);
    await page.click("#revoke-capabilities");
    await page.waitForFunction(
      () =>
        document
          .querySelector("#revoke-result")
          ?.textContent?.includes("Revoked: mcp_server") ?? false,
      undefined,
      { timeout: 15000 },
    );
    await assertNoSeriousAxeViolations(page, "run detail");
    await page.screenshot({
      path: path.join(outputDir, "ui-run.png"),
      fullPage: true,
    });
    const runBody = await page.locator("body").innerText();
    assert.match(runBody, /COMMITTED/);
    assert.match(runBody, /provider.effect.committed/);

    await page.goto(`${base}/runs/aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa`, {
      waitUntil: "networkidle",
    });
    await page.waitForSelector("h2:has-text('Three-lane effect timeline')", {
      timeout: 15000,
    });
    const unknownBadge = await page.locator("h1 .badge").innerText();
    assert.equal(unknownBadge.trim(), "UNKNOWN");
    const oracleText = await page
      .locator("section.panel:has(h2:text('Oracle verdict'))")
      .innerText();
    assert.match(oracleText, /IN_FLIGHT/);
    assert.doesNotMatch(oracleText, /\b(PASS|FAIL|COMMITTED)\b/);
    assert.equal(await page.locator(".lane").count(), 3);
    const backendLane = page
      .locator(".lane")
      .filter({ hasText: "custom.provider.effect.unknown" });
    assert.equal(await backendLane.count(), 1);
    assert.match(await backendLane.locator("h3").innerText(), /backend/i);
    assert.equal(await page.locator(".error").count(), 0);
    await page.screenshot({
      path: path.join(outputDir, "ui-run-unknown.png"),
      fullPage: true,
    });

    await page.goto(`${base}/runs/dddddddd-dddd-4ddd-8ddd-dddddddddddd`, {
      waitUntil: "networkidle",
    });
    await page.waitForSelector("p.error[role='alert']", { timeout: 15000 });
    const runError = await page.locator("p.error[role='alert']").innerText();
    assert.match(runError, /simulated control API failure/i);
    assert.equal(await page.locator(".badge.ok").count(), 0);
    assert.doesNotMatch(await page.locator("body").innerText(), /PASS/);
    await page.screenshot({
      path: path.join(outputDir, "ui-run-error.png"),
      fullPage: true,
    });

    await page.goto(`${base}/runs/eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee`, {
      waitUntil: "networkidle",
    });
    await page.waitForSelector("h2:has-text('Three-lane effect timeline')", {
      timeout: 15000,
    });
    assert.equal(
      await page.locator(".lane .event").count(),
      1,
      "first timeline page should expose one lane event",
    );
    const loadMore = page.getByRole("button", {
      name: "Load more events from server",
    });
    assert.equal(await loadMore.count(), 1);
    await loadMore.click();
    await page.waitForFunction(
      () => document.querySelectorAll(".lane .event").length === 2,
      undefined,
      { timeout: 15000 },
    );
    const pagedBackend = page
      .locator(".lane")
      .filter({ hasText: "provider.effect.committed" });
    assert.equal(await pagedBackend.count(), 1);
    assert.equal(
      await page
        .getByRole("button", {
          name: "Load more events from server",
        })
        .count(),
      0,
      "load-more button should disappear on the final page",
    );
    await page.screenshot({
      path: path.join(outputDir, "ui-run-paged.png"),
      fullPage: true,
    });

    await page.goto(`${base}/demo`, { waitUntil: "networkidle" });
    await page.waitForSelector("h1:has-text('Replay demo')", {
      timeout: 15000,
    });
    assert.equal(
      await page.locator("a:has-text('Open replay')").count(),
      3,
      "demo index does not list fail, PASS and UNKNOWN datasets",
    );
    await assertNoSeriousAxeViolations(page, "demo index");

    await page.goto(`${base}/demo/refund-fail-duplicate`, {
      waitUntil: "networkidle",
    });
    await page.waitForSelector("h2:has-text('Three-lane effect timeline')", {
      timeout: 15000,
    });
    assert.equal(await page.locator(".lane").count(), 3);
    assert.equal(
      await page.locator(".lane .event").count(),
      14,
      "static demo dropped events while building lanes",
    );
    const demoBackend = page
      .locator(".lane")
      .filter({ hasText: "provider.effect.committed" });
    assert.equal(await demoBackend.count(), 1);
    assert.match(await demoBackend.locator("h3").innerText(), /backend/i);
    await assertNoSeriousAxeViolations(page, "demo dataset");
    await page.screenshot({
      path: path.join(outputDir, "ui-demo.png"),
      fullPage: true,
    });

    await page.goto(`${base}/matrix`, { waitUntil: "networkidle" });
    await page.waitForSelector("h1:has-text('Reliability Matrix')", {
      timeout: 15000,
    });
    await page.waitForSelector("table thead th", { timeout: 15000 });
    const matrixHeaders = (await page.locator("table thead th").allInnerTexts())
      .join(" ")
      .toLowerCase();
    assert.ok(matrixHeaders.includes("idempotency"));
    assert.ok(matrixHeaders.includes("reconciliation"));
    const matrixRowText = (
      await page.locator("table tbody tr").first().innerText()
    ).toLowerCase();
    assert.match(matrixRowText, /omit/);
    assert.match(matrixRowText, /blind_retry/);
    await assertNoSeriousAxeViolations(page, "matrix");
    await page.screenshot({
      path: path.join(outputDir, "ui-matrix.png"),
      fullPage: true,
    });

    await page.goto(`${base}/faults`, { waitUntil: "networkidle" });
    await page.waitForSelector("h1", { timeout: 15000 });
    await assertNoSeriousAxeViolations(page, "faults");

    await page.goto(`${base}/definitely-not-a-route`, {
      waitUntil: "networkidle",
    });
    await page.waitForFunction(
      () => document.title === "Not found · ActionSemantics Lab",
      undefined,
      { timeout: 15000 },
    );
    assert.equal(
      await page.evaluate(() => document.querySelectorAll("title").length),
      1,
      "not-found route emits multiple title elements",
    );

    const storage = await page.evaluate(() => ({
      local: Object.keys(localStorage),
      session: Object.keys(sessionStorage),
      html: document.documentElement.innerHTML,
    }));
    assert.deepEqual(storage.local, []);
    assert.deepEqual(storage.session, []);
    assert.equal(storage.html.includes(controlToken), false);
    console.log(
      JSON.stringify(
        {
          anonymous_redirect: `${base}/login`,
          wrong_bootstrap_error: loginError.trim(),
          run_error_displayed: runError.trim(),
          login_screenshot: path.join(outputDir, "ui-login.png"),
          login_error_screenshot: path.join(outputDir, "ui-login-error.png"),
          dashboard_screenshot: path.join(outputDir, "ui-dashboard.png"),
          run_screenshot: path.join(outputDir, "ui-run.png"),
          unknown_run_screenshot: path.join(outputDir, "ui-run-unknown.png"),
          error_run_screenshot: path.join(outputDir, "ui-run-error.png"),
          paged_run_screenshot: path.join(outputDir, "ui-run-paged.png"),
          demo_screenshot: path.join(outputDir, "ui-demo.png"),
          localStorage_keys: storage.local,
          sessionStorage_keys: storage.session,
          control_token_in_html: false,
        },
        null,
        2,
      ),
    );
  } finally {
    await browser.close();
    if (servers) {
      for (const child of servers.children) child.kill();
    }
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
