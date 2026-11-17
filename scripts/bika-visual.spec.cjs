// Drawer/screen geometry: Figma SVG. Workspace density superseded by user source screenshot.
// Synthetic API transport: this is visual/interaction acceptance, not PG acceptance.
const { test, expect } = require("@playwright/test");
const { tenant, install } = require("./bika-ui-fixtures.cjs");
test.use({
  baseURL: process.env.BIKA_TEST_ORIGIN || "http://127.0.0.1:43173",
  launchOptions: {
    executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
  },
});
test.beforeEach(async ({ page }) => install(page));
async function box(locator, desired) {
  // ResizeObserver updates the screen transform asynchronously after a viewport
  // change. Wait for the measured geometry, retaining the same 3px tolerance.
  for (const [key, value] of Object.entries(desired))
    await expect
      .poll(
        async () => {
          const actual = await locator.boundingBox();
          return actual ? Math.abs(actual[key] - value) : Infinity;
        },
        { message: `${key} must match Figma ${value} within 3px` },
      )
      .toBeLessThanOrEqual(3);
}
test("business: 226px navigation and rows match approved JSON", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1829, height: 1085 });
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(page.locator('[data-testid="business-table"]')).toBeVisible();
  await box(page.locator(".bk-sidebar"), { width: 226 });
  await box(page.locator(".bk-business-panel").first(), {
    x: 256,
    y: 181,
    width: 1554,
    height: 719,
  });
  await box(page.getByRole("region", { name: "商品分析", exact: true }), {
    y: 920,
  });
  await box(page.locator('[data-testid="business-table"] thead'), {
    y: 306,
    height: 39,
  });
  await page.screenshot({
    path: ".local/figma-revision-20261116/business-actual.png",
  });
});
test("drawer: decomposition, two metric rows and chart retain design vertical rhythm", async ({
  page,
}) => {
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
  await page.screenshot({
    path: ".local/figma-revision-20261116/drawer-actual.png",
  });
});
test("screen: exported 1806x1289 composition and scaled desktop fit", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1806, height: 1289 });
  await page.goto(
    `/reports/screen?tenant=${tenant}&brand=00000000-0000-4000-8000-000000000011&batch=ed97e601-c07d-44de-ab41-7e9cb8f12e68`,
  );
  await expect(
    page.getByRole("heading", { name: "智能组织平台" }),
  ).toBeVisible();
  await box(page.locator(".bk-trust"), {
    x: 27,
    y: 53,
    width: 422,
    height: 307,
  });
  await box(page.locator(".bk-funnel"), {
    x: 27,
    y: 386,
    width: 422,
    height: 308,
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
  await box(page.locator(".bk-advertising"), {
    x: 1357,
    y: 46,
    width: 428,
    height: 430,
  });
  await box(page.locator(".bk-reserved-middle"), {
    x: 1357,
    y: 500,
    width: 424,
    height: 327,
  });
  await box(page.locator(".bk-reserved-bottom"), {
    x: 1357,
    y: 849,
    width: 424,
    height: 397,
  });
  await page.screenshot({
    path: ".local/figma-revision-20261116/screen-actual.png",
  });
  await page.setViewportSize({ width: 1440, height: 1028 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await box(page.locator(".bk-screen-kpis"), {
    x: (471 * 1440) / 1806,
    width: (869 * 1440) / 1806,
  });
});
