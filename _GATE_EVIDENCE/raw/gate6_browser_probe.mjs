import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { chromium } from "playwright-core";

function which(command) {
  try {
    return execFileSync("which", [command], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
    }).trim();
  } catch {
    return "";
  }
}

function chromiumPath() {
  const explicit = process.env.PLAYWRIGHT_CHROMIUM ?? process.env.CHROME_PATH;
  if (explicit) return explicit;
  const candidates = [];
  if (process.platform === "win32") {
    const root = path.join(process.env.LOCALAPPDATA ?? "", "ms-playwright");
    for (const revision of ["chromium-1248", "chromium-1243", "chromium-1208"]) {
      for (const folder of ["chrome-win64", "chrome-win"]) {
        candidates.push(path.join(root, revision, folder, "chrome.exe"));
      }
    }
  } else {
    for (const command of ["google-chrome", "chromium", "chromium-browser"]) {
      const resolved = which(command);
      if (resolved) candidates.push(resolved);
    }
  }
  const found = candidates.find((candidate) => candidate && fs.existsSync(candidate));
  if (!found) throw new Error(`no chromium found; tried ${candidates.join(", ")}`);
  return found;
}

const base = process.env.UI_BASE_URL ?? "http://127.0.0.1:13002";
const bootstrap =
  process.env.UI_BOOTSTRAP_TOKEN ??
  "local-only-generate-a-different-random-32-byte-secret";
const CONTROL = "local-only-generate-a-random-32-byte-secret";

const browser = await chromium.launch({ executablePath: chromiumPath(), headless: true });
const page = await browser.newPage();
try {
  await page.goto(`${base}/login`, { waitUntil: "networkidle" });
  await page.fill("#bootstrap", bootstrap);
  await Promise.all([
    page.waitForURL(`${base}/`, { timeout: 20000 }),
    page.click('button[type="submit"]'),
  ]);
  await page.waitForSelector("h1:has-text('Workspace')", { timeout: 20000 });
  const snapshot = await page.evaluate(() => ({
    local: Object.entries(localStorage),
    session: Object.entries(sessionStorage),
    cookie: document.cookie,
    html: document.documentElement.outerHTML,
  }));
  assert.deepEqual(snapshot.local, []);
  assert.deepEqual(snapshot.session, []);
  assert.equal(snapshot.cookie.includes("asl_session"), false);
  assert.equal(snapshot.cookie.includes("asl_login_csrf"), false);
  assert.equal(snapshot.html.includes(CONTROL), false);
  assert.equal(snapshot.html.includes(bootstrap), false);
  console.log(
    JSON.stringify({
      storage_keys: 0,
      document_cookie: snapshot.cookie,
      control_bearer_in_html: false,
      bootstrap_in_html: false,
    }),
  );
} finally {
  await browser.close();
}
