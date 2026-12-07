// Gate 6 supervisor browser storage/token probe.
// Verifies that after a real login the authenticated UI keeps no bearer,
// bootstrap token or other credential in localStorage/sessionStorage or the
// served HTML.
import { createRequire } from "node:module";

const REPO = "D:/Desktop/MyProjects/ActionSemantics_Lab/ActionSemantics_Lab_Development_Pack/ActionSemantics_Lab_Development_Pack/.scratch/gate6_review/repo";
const require = createRequire(`${REPO}/apps/web/package.json`);
const { chromium } = require("playwright-core");

const base = process.env.UI_BASE_URL ?? "http://127.0.0.1:13003";
const bootstrap =
  process.env.UI_BOOTSTRAP_TOKEN ??
  "local-only-generate-a-different-random-32-byte-secret";
const chromiumPath =
  process.env.PLAYWRIGHT_CHROMIUM ??
  "C:/Users/lenovo/AppData/Local/ms-playwright/chromium-1248/chrome-win64/chrome.exe";

const secrets = [
  "local-only-generate-a-random-32-byte-secret",
  "local-only-generate-a-different-random-32-byte-secret",
  "local-only-generate-another-random-32-byte-secret",
  "local-only-payment-internal-token",
  "local-only-payment-evidence-token",
  "local-only-oracle-http-token",
];

const results = [];
const failures = [];
function record(name, ok, detail) {
  results.push({ check: name, result: ok ? "PASS" : "FAIL", detail });
  if (!ok) failures.push(`${name}: ${detail}`);
}

const browser = await chromium.launch({ executablePath: chromiumPath, headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 1000 } });
  await page.goto(`${base}/login`, { waitUntil: "networkidle" });
  await page.fill("#bootstrap", bootstrap);
  await Promise.all([
    page.waitForURL(`${base}/`, { timeout: 20000 }),
    page.click('button[type="submit"]'),
  ]);
  await page.waitForSelector("h1:has-text('Workspace')", { timeout: 20000 });

  const inspect = async (label) => {
    const state = await page.evaluate(() => ({
      local: Object.keys(localStorage),
      session: Object.keys(sessionStorage),
      html: document.documentElement.outerHTML,
    }));
    record(`${label}: localStorage empty`, state.local.length === 0, state.local);
    record(`${label}: sessionStorage empty`, state.session.length === 0, state.session);
    for (const secret of secrets) {
      record(
        `${label}: HTML free of secret ${secret.slice(0, 24)}...`,
        !state.html.includes(secret),
        secret,
      );
    }
  };

  await inspect("authenticated workspace");

  await page.goto(`${base}/runs`, { waitUntil: "networkidle" });
  await inspect("runs list");

  const runLink = await page.locator('a[href^="/runs/"]').first().getAttribute("href").catch(() => null);
  if (runLink) {
    await page.goto(`${base}${runLink}`, { waitUntil: "networkidle" });
    await page.waitForTimeout(1000);
    await inspect("run detail");
  } else {
    record("run detail available", false, "no run link found on /runs");
  }

  const cookies = await page.context().cookies();
  const session = cookies.find((cookie) => cookie.name === "asl_session");
  record("session cookie present after login", Boolean(session), session?.name ?? null);
  if (session) {
    record("session cookie HttpOnly", session.httpOnly === true, session.httpOnly);
    record("session cookie SameSite=Strict", String(session.sameSite).toLowerCase() === "strict", session.sameSite);
    record("session cookie Secure false on HTTP", session.secure === false, session.secure);
  }
} finally {
  await browser.close();
}

console.log(JSON.stringify({ results, failures }, null, 2));
process.exit(failures.length === 0 ? 0 : 1);
