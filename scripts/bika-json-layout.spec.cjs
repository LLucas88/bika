const { test, expect } = require("@playwright/test");
const { install, tenant } = require("./bika-ui-fixtures.cjs");
test.use({
  baseURL: process.env.BIKA_TEST_ORIGIN || "http://localhost:43189",
  launchOptions: {
    executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
  },
});
test.beforeEach(async ({ page }) => install(page));
async function box(locator, values) {
  for (const [k, v] of Object.entries(values))
    await expect
      .poll(async () => {
        const b = await locator.boundingBox();
        return b ? Math.abs(b[k] - v) : Infinity;
      })
      .toBeLessThanOrEqual(3);
}
test("JSON business geometry, unchanged collapse and calendar", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1829, height: 1085 });
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(page.locator('[data-testid="business-table"]')).toBeVisible();
  await box(page.locator(".bk-sidebar"), { width: 226 });
  await box(page.locator(".bk-filter"), {
    x: 256,
    y: 94,
    width: 1554,
    height: 67,
  });
  await box(page.locator(".bk-business-panel").first(), {
    x: 256,
    y: 181,
    width: 1554,
    height: 719,
  });
  await box(page.locator('[data-testid="business-table"] thead'), {
    y: 306,
    height: 39,
  });
  await page.getByRole("button", { name: "数据中心", exact: true }).click();
  await expect(
    page.getByRole("link", { name: "数据大屏", exact: true }),
  ).toBeHidden();
  await page.getByRole("button", { name: "数据中心", exact: true }).click();
  await expect(
    page.getByRole("link", { name: "数据大屏", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("region", { name: "经营", exact: true })
    .getByRole("button", { name: "选择统计日期" })
    .click({ position: { x: 8, y: 8 } });
  await expect(
    page.getByRole("dialog", { name: "统计日期范围" }),
  ).toBeVisible();
});
test("JSON drawer geometry and linked selections", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1906 });
  await page.goto("/reports/business?tenant=" + tenant);
  await page
    .getByRole("region", { name: "经营", exact: true })
    .getByRole("button", { name: "去分析", exact: true })
    .click();
  await box(page.getByRole("dialog"), { x: 487, width: 953 });
  await box(page.locator(".bk-gmv"), {
    x: 771,
    y: 80,
    width: 407,
    height: 108,
  });
  await box(page.locator(".bk-metric-grid"), { x: 524, y: 617, height: 253 });
  await box(page.locator(".bk-analysis-card").first(), { y: 915, height: 466 });
  await box(page.locator(".bk-flow-unit").first(), { y: 461, height: 79 });
  await page
    .locator(".bk-metric-grid button")
    .filter({ has: page.locator("span", { hasText: /^日店均曝光PV$/ }) })
    .click();
  for (const label of ["趋势指标", "排行指标"])
    await expect(
      page
        .getByLabel(label)
        .getByRole("button", { name: "日店均曝光PV", exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
});
test("JSON screen grid geometry and fit", async ({ page }) => {
  await page.setViewportSize({ width: 1806, height: 1289 });
  await page.goto("/reports/screen?tenant=" + tenant);
  await expect(page.locator(".bk-member-kpis")).toBeVisible();
  await expect(page.locator(".bk-screen-grid")).toHaveCSS("display", "grid");
  await box(page.locator(".bk-trust"), {
    x: 27,
    y: 53,
    width: 422,
    height: 307,
  });
  await box(page.locator(".bk-screen-kpis"), {
    x: 471,
    y: 208,
    width: 869,
    height: 484,
  });
  await box(page.locator(".bk-activities"), {
    x: 470,
    y: 720,
    width: 865,
    height: 530,
  });
  await box(page.locator(".bk-reserved-middle"), {
    x: 1357,
    y: 500,
    width: 424,
    height: 327,
  });
  await page.setViewportSize({ width: 1440, height: 1028 });
  await box(page.locator(".bk-screen-kpis"), {
    x: (471 * 1440) / 1806,
    width: (869 * 1440) / 1806,
  });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});
