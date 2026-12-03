import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { chromium } from "playwright-core";

const base = process.env.UI_BASE_URL ?? "http://127.0.0.1:3000";
const bootstrap =
  process.env.UI_BOOTSTRAP_TOKEN ??
  "local-only-generate-a-different-random-32-byte-secret";
const outputDir = path.resolve(process.cwd(), "../../_GATE_EVIDENCE/raw");
const runSuffix = Date.now().toString(36);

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
  const explicit = process.env.PLAYWRIGHT_CHROMIUM ?? process.env.CHROME_PATH;
  if (explicit) {
    if (!fs.existsSync(explicit)) {
      throw new Error(
        `PLAYWRIGHT_CHROMIUM/CHROME_PATH points to a missing file: ${explicit}`,
      );
    }
    return explicit;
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

  for (const candidate of candidates) {
    if (candidate && fs.existsSync(candidate)) return candidate;
  }
  throw new Error(
    `No Chromium/Chrome executable found (platform ${process.platform}); ` +
      `searched: ${candidates.join(", ") || "(none)"}. ` +
      "Set PLAYWRIGHT_CHROMIUM or CHROME_PATH to a browser executable.",
  );
}

const browser = await chromium.launch({
  executablePath: chromiumPath(),
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } });
try {
  await page.goto(`${base}/login`, { waitUntil: "networkidle" });
  await page.fill("#bootstrap", bootstrap);
  await Promise.all([
    page.waitForURL(`${base}/`, { timeout: 20000 }),
    page.click('button[type="submit"]'),
  ]);
  await page.waitForSelector("h1:has-text('Workspace')", { timeout: 20000 });

  await page.fill("#project-name", `Gate6 real stack ${runSuffix}`);
  await page.click("button:has-text('Create project')");
  await page.waitForFunction(
    (name) =>
      [...document.querySelectorAll("#project-select option")].some((option) =>
        option.textContent?.includes(name),
      ),
    `Gate6 real stack ${runSuffix}`,
    { timeout: 20000 },
  );

  await page.fill("#target-name", "compose-mcp");
  await page.fill("#target-endpoint", "http://mcp:58001/mcp");
  await page.selectOption("#target-environment", "docker_compose");
  await page.click("button:has-text('Register target')");
  await page.waitForSelector("text=1 registered target", { timeout: 20000 });

  await page.click("button:has-text('Validate and create contract')");
  await page.waitForSelector(".badge:has-text('refund-local-v1')", {
    timeout: 20000,
  });

  await page.click("button:has-text('Create scenario')");
  await page.waitForSelector(
    "button:has-text('Start scripted run'):not([disabled])",
    {
      timeout: 20000,
    },
  );
  await page.click("button:has-text('Start scripted run')");
  await page.waitForURL(/\/runs\/[0-9a-f-]{36}$/, { timeout: 20000 });
  await page.waitForSelector("text=provider.effect.committed", {
    timeout: 30000,
  });
  await page.waitForSelector("text=PASS", { timeout: 30000 });
  await page.screenshot({
    path: path.join(outputDir, "ui-real-run.png"),
    fullPage: true,
  });
  const body = await page.locator("body").innerText();
  assert.match(body, /provider\.effect\.committed/);
  assert.match(body, /COMMITTED/);
  assert.match(body, /PASS/);
  console.log(
    JSON.stringify(
      {
        run_url: page.url(),
        screenshot: path.join(outputDir, "ui-real-run.png"),
        real_stack: true,
      },
      null,
      2,
    ),
  );
} finally {
  await browser.close();
}
