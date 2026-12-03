import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

import { chromium } from "playwright-core";

const base = process.env.UI_BASE_URL ?? "http://127.0.0.1:3000";
const bootstrap =
  process.env.UI_BOOTSTRAP_TOKEN ??
  "local-only-generate-a-different-random-32-byte-secret";
const outputDir = path.resolve(process.cwd(), "../../_GATE_EVIDENCE/raw");
const runSuffix = Date.now().toString(36);

function chromiumPath() {
  if (process.env.PLAYWRIGHT_CHROMIUM) return process.env.PLAYWRIGHT_CHROMIUM;
  const root = path.join(process.env.LOCALAPPDATA ?? "", "ms-playwright");
  for (const revision of ["chromium-1248", "chromium-1243", "chromium-1208"]) {
    for (const folder of ["chrome-win64", "chrome-win"]) {
      const candidate = path.join(root, revision, folder, "chrome.exe");
      if (fs.existsSync(candidate)) return candidate;
    }
  }
  throw new Error("No cached Chromium found; set PLAYWRIGHT_CHROMIUM");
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
