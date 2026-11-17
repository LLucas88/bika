const { chromium } = require("@playwright/test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
(async () => {
  const base = process.env.BI_BASE_URL || "https://localhost:19443";
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH
      ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH }
      : {}),
  });
  try {
    const page = await browser.newPage({
      viewport: { width: 1280, height: 900 },
      ignoreHTTPSErrors: true,
    });
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(base);
    await page.getByRole("heading", { name: "登录企业工作台" }).waitFor();
    assert.equal(
      (await page.request.get(base + "/api/v1/system/status")).status(),
      200,
    );
    assert.equal(
      (await page.request.get(base + "/api/v1/me/tenants")).status(),
      401,
    );
    assert.equal(
      (await page.request.get(base + "/api/platform/v1/identity")).status(),
      404,
    );
    const artifacts = process.env.BI_BROWSER_ARTIFACT_DIR || ".local";
    fs.mkdirSync(artifacts, { recursive: true });
    await page.screenshot({
      path: path.join(artifacts, "p5-login-desktop.png"),
      fullPage: true,
    });
    await page.setViewportSize({ width: 390, height: 844 });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    );
    await page.screenshot({
      path: path.join(artifacts, "p5-login-mobile.png"),
      fullPage: true,
    });
    assert.deepEqual(errors, []);
    console.log(
      "PASS: unauthenticated P5 login state, real health route, tenant auth fail-closed, platform API isolated, responsive layout, no page errors",
    );
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exitCode = 1;
});
