const { chromium, expect } = require("@playwright/test");
const assert = require("node:assert/strict");

(async () => {
  const email = process.env.BI_P5_EMAIL;
  const password = process.env.BI_P5_PASSWORD;
  if (!email || !password) {
    throw new Error("Required browser acceptance credentials missing: BI_P5_EMAIL / BI_P5_PASSWORD");
  }
  const base = process.env.BI_P5_BASE_URL || "https://localhost:19443";
  const browser = await chromium.launch({
    headless: true,
    ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH
      ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH }
      : {}),
  });
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 1000 },
      ignoreHTTPSErrors: true,
    });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(base + "/access");
    await page.getByRole("link", { name: /通过 OIDC 登录/ }).click();
    await page.getByLabel(/用户名|邮箱|username/i).fill(email);
    await page.locator('input[name="password"]').fill(password);
    await page.getByRole("button", { name: /登录|log in|sign in/i }).click();
    await page.waitForURL((url) => url.origin === new URL(base).origin, {
      timeout: 30000,
    });
    await page.goto(base);
    await page.getByRole("navigation", { name: "工作台导航" }).waitFor();
    const tenant = page.getByRole("combobox", { name: "选择组织" });
    await tenant.waitFor();
    await expect.poll(() => tenant.locator("option").count(), {
      timeout: 30000,
      message: "真实租户 API 必须加载至少两个获权工作区",
    }).toBeGreaterThanOrEqual(2);
    const selectedTenant = await tenant.locator('option').nth(1).getAttribute('value');
    const metricList = page.waitForResponse((response) =>
      response.url() === `${base}/api/v1/tenants/${selectedTenant}/metrics` &&
      response.request().method() === 'GET');
    await tenant.selectOption({ index: 1 });
    const catalogResponse = await metricList;
    assert.equal(catalogResponse.status(), 200, 'authorized metric catalog must load');
    const catalog = await catalogResponse.json();
    await page.getByRole("combobox", { name: "品牌筛选" }).waitFor();
    await page.getByRole("combobox", { name: "门店筛选" }).waitFor();
    const metricPicker = page.getByRole("combobox", { name: "选择指标" });
    const metricAvailable = catalog.length > 0;
    if (metricAvailable) await metricPicker.waitFor();
    await page.getByLabel("起始日期，包含").fill("2026-10-01");
    await page.getByLabel("结束日期，不包含").fill("2026-10-08");
    const queryResponse = metricAvailable
      ? page.waitForResponse((response) =>
          response.url().includes(`/api/v1/tenants/`) &&
          response.url().includes(`/metrics/`) &&
          response.url().endsWith(`/query`) &&
          response.request().method() === "POST",
        )
      : null;
    await page.getByRole("button", { name: "门店经营" }).click();
    await page
      .getByText(
        /时间趋势|当前工作区还没有可查询的已发布指标|当前条件下没有已同步记录/,
      )
      .first()
      .waitFor();
    if (metricAvailable) {
      assert.equal((await queryResponse).status(), 200, "dashboard values must come from a live controlled metric API");
    } else {
      await page.getByRole("heading", { name: "当前工作区还没有可查询的已发布指标" }).waitFor();
    }
    await page.setViewportSize({ width: 390, height: 844 });
    assert(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    );
    assert.deepEqual(errors, []);
    console.log(
      "PASS: real Keycloak login, authorized tenant/brand/store filters, metric-backed empty/data state, mobile layout, no page errors",
    );
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
