import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { chromium } from "playwright-core";

const base = process.env.UI_BASE_URL ?? "http://127.0.0.1:3103";
const bootstrap = process.env.UI_BOOTSTRAP_TOKEN ?? "test-bootstrap-token";
const outputDir = path.resolve(process.cwd(), "../../_GATE_EVIDENCE/raw");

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

const browser = await chromium.launch({
  executablePath: chromiumPath(),
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
try {
  await page.goto(`${base}/login`, { waitUntil: "networkidle" });
  await page.screenshot({
    path: path.join(outputDir, "ui-login.png"),
    fullPage: true,
  });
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

  const body = await page.locator("body").innerText();
  assert.match(body, /Workspace/);
  await page.goto(`${base}/runs/22222222-2222-4222-8222-222222222222`, {
    waitUntil: "networkidle",
  });
  await page.waitForSelector("h2:has-text('Three-lane effect timeline')", {
    timeout: 15000,
  });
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

  const storage = await page.evaluate(() => ({
    local: Object.keys(localStorage),
    session: Object.keys(sessionStorage),
    html: document.documentElement.innerHTML,
  }));
  assert.deepEqual(storage.local, []);
  assert.deepEqual(storage.session, []);
  assert.equal(storage.html.includes("test-control-token"), false);
  console.log(
    JSON.stringify(
      {
        login_screenshot: path.join(outputDir, "ui-login.png"),
        dashboard_screenshot: path.join(outputDir, "ui-dashboard.png"),
        run_screenshot: path.join(outputDir, "ui-run.png"),
        unknown_run_screenshot: path.join(outputDir, "ui-run-unknown.png"),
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
}
