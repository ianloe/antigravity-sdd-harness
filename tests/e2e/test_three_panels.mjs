import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const STUDIO_URL = process.env.STUDIO_URL || "http://127.0.0.1:8081";
const STUDIO_PASSWORD = process.env.STUDIO_PASSWORD || "specstudio-dev-password";
const CHROME_PATH =
  process.env.CHROME_PATH || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";

const browser = await chromium.launch({
  executablePath: CHROME_PATH,
  headless: true,
  args: ["--no-proxy-server"],
});

let page;
try {
  page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.goto(STUDIO_URL, { waitUntil: "networkidle" });

  // 1. Sign in
  await page.fill('input[type="password"]', STUDIO_PASSWORD);
  await page.click('button[type="submit"]');

  // 2. Verify all three panels are visible
  const specsPanel = page.locator('section[aria-label="Specs panel"]');
  const promptPanel = page.locator('section[aria-label="Prompt panel"]');
  const previewPanel = page.locator('section[aria-label="Preview panel"]');
  await specsPanel.waitFor({ state: "visible" });
  await promptPanel.waitFor({ state: "visible" });
  await previewPanel.waitFor({ state: "visible" });

  // Verify starter specs in Specs panel (wait for async /api/specs fetch)
  await specsPanel.locator("text=Security Baseline").waitFor({ timeout: 5000 });
  const specsText = await specsPanel.innerText();
  assert(specsText.includes("Security Baseline"), "Missing Security Baseline spec");
  assert(specsText.includes("Testing Standards"), "Missing Testing Standards spec");
  assert(specsText.includes("Python Style"), "Missing Python Style spec");

  // 3. Switch backend to fake for deterministic E2E, start a new session, send a prompt, and verify streaming response + active spec chips
  await page.evaluate(async () => {
    const tok = sessionStorage.getItem("spec_studio_bearer_token");
    await fetch("/api/settings/backend?mode=fake", {
      method: "POST",
      headers: { Authorization: `Bearer ${tok}` },
    });
  });
  await promptPanel.locator('button:has-text("+ New")').click();
  const chipsText = await promptPanel.locator('div[aria-label="Active specs"]').innerText();
  assert(chipsText.includes("security-baseline"), "Missing active spec chip");

  await promptPanel.locator("textarea").fill("Hello from browser test");
  await promptPanel.locator('button[type="submit"]').click();

  await promptPanel.locator('.msg-agent', { hasText: "Hello from browser test" }).waitFor({ timeout: 10000 });

  // 4. Verify Preview panel tabs (Activity, Changes, Checks, App)
  const activityPanel = previewPanel.locator('[aria-labelledby="tab-activity"]');
  await activityPanel.locator("text=Result: SUCCESS").waitFor({ timeout: 10000 });

  for (const tab of ["changes", "checks", "app"]) {
    await previewPanel.locator(`#tab-${tab}`).click();
    const panel = previewPanel.locator(`[aria-labelledby="tab-${tab}"]`);
    assert(await panel.isVisible(), `${tab} tabpanel should be visible`);
  }

  console.log("Browser 3-panel E2E test PASSED");
} finally {
  await page
    .evaluate(async () => {
      const tok = sessionStorage.getItem("spec_studio_bearer_token");
      if (tok) {
        await fetch("/api/settings/backend?mode=live", {
          method: "POST",
          headers: { Authorization: `Bearer ${tok}` },
        });
      }
    })
    .catch(() => {});
  await browser.close();
}
