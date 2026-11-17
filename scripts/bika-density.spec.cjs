const { test, expect } = require("@playwright/test");
const { install, tenant } = require("./bika-ui-fixtures.cjs");
test.use({
  baseURL: process.env.BIKA_TEST_ORIGIN || "http://127.0.0.1:43184",
  launchOptions: {
    executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
  },
});
test.beforeEach(async ({ page }) => {
  await install(page);
  await page.goto("/reports/business?tenant=" + tenant);
});
test("JSON navigation density preserves detail entry without topic shortcuts", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1568, height: 914 });
  await expect(page.locator(".bk-sidebar")).toHaveCSS("width", "226px");
  await expect(page.locator(".bk-nav-toggle").first()).toHaveCSS(
    "font-size",
    "20px",
  );
  await expect(
    page.getByRole("link", { name: "品牌数据明细", exact: true }),
  ).toHaveCSS("color", "rgb(0, 106, 255)");
  await expect(
    page.getByRole("button", { name: "数据中心", exact: true }),
  ).toHaveCSS("color", "rgb(38, 38, 38)");
  await expect(page.locator(".bk-topic-links")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "我的账号", exact: true }),
  ).toHaveText("我的账号");
  await expect(page.locator(".bk-filter label")).toHaveCSS(
    "white-space",
    "nowrap",
  );
});
test("range picker opens from whitespace, shows two months, accepts range and closes with Escape", async ({
  page,
}) => {
  const region = page.getByRole("region", { name: "经营", exact: true });
  const trigger = region.getByRole("button", { name: "选择统计日期" });
  await trigger.click({ position: { x: 8, y: 8 } });
  const picker = page.getByRole("dialog", { name: "统计日期范围" });
  await expect(picker).toBeVisible();
  await expect(picker.locator(".bk-calendar")).toHaveCount(2);
  await expect(
    picker.getByRole("button", { name: "过去365天", exact: true }),
  ).toBeVisible();
  await picker.getByLabel("范围开始日期").fill("2026-06-01");
  await picker.getByLabel("范围结束日期").fill("2026-07-31");
  await picker.getByLabel("范围结束日期").press("Enter");
  await expect(picker).toBeHidden();
  await expect(trigger).toContainText("20260601");
  await expect(
    region.getByTestId("business-table").locator("tbody tr"),
  ).toHaveCount(2);
  await trigger.click();
  await page.keyboard.press("Escape");
  await expect(picker).toBeHidden();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await picker.getByRole("button", { name: "清除日期", exact: true }).click();
  await expect(
    region.getByTestId("business-table").locator("tbody tr"),
  ).toHaveCount(20);
});

test("server comparisons render in cards and ranking, and unavailable reasons remain visible", async ({
  page,
}) => {
  const { presentation } = require("./bika-ui-fixtures.cjs");
  const change = {
    status: "available",
    value: "0.125",
    display: "+12.50%",
    reason: null,
    baseline_period: "202606",
    unit: "relative_change",
    version: "source-monthly-change-v1",
  };
  const missing = {
    ...change,
    status: "unavailable",
    value: null,
    display: "—",
    reason: "缺少基期月份",
  };
  await page.route("**/presentation*", (r) => {
    const period =
      new URL(r.request().url()).searchParams.get("period") || "202607";
    return r.fulfill({
      json: {
        ...presentation,
        period,
        overview: Object.fromEntries(
          Object.entries(presentation.overview).map(([key, value]) => [
            key,
            {
              ...value,
              comparisons: {
                mom:
                  key === "p1"
                    ? {
                        ...change,
                        display: "+2.34 个百分点",
                        unit: "percentage_point",
                      }
                    : change,
                yoy: missing,
              },
            },
          ]),
        ),
        trends: presentation.trends.map((t) => ({
          ...t,
          comparisons: { 日均订单数: { mom: change, yoy: missing } },
        })),
      },
    });
  });
  await page.reload();
  await page
    .getByRole("region", { name: "经营", exact: true })
    .getByRole("button", { name: "去分析", exact: true })
    .click();
  const dialog = page.getByRole("dialog", { name: "经营分析" });
  await expect(dialog.locator(".bk-flow")).toContainText(
    "较上月：+2.34 个百分点",
  );
  await expect(dialog.locator(".bk-metric-grid")).toContainText(
    "月环比：+12.50%",
  );
  await expect(dialog.locator("tbody")).toContainText("+12.50%");
  await expect(dialog.locator("tbody")).toContainText("缺少基期月份");
  const response = page.waitForResponse((r) =>
    r.url().includes("/presentation?period=202606"),
  );
  await dialog.getByLabel("分析月份").selectOption("202606");
  await response;
  await expect(dialog.locator(".bk-section-title")).toContainText("202606");
});

test("calendar day selection, shortcuts, invalid range and narrow viewport stay usable", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1000, height: 800 });
  const trigger = page
    .getByRole("region", { name: "经营", exact: true })
    .getByRole("button", { name: "选择统计日期" });
  await trigger.click();
  const popup = page.getByRole("dialog", { name: "统计日期范围" });
  await popup.getByLabel("范围开始日期").fill("2026-07-31");
  await popup.getByLabel("范围结束日期").fill("2026-07-01");
  await popup.getByLabel("范围结束日期").press("Enter");
  await expect(popup.getByRole("alert")).toContainText(
    "开始日期不能晚于结束日期",
  );
  await page.keyboard.press("Escape");
  await trigger.click();
  const cells = popup
    .locator(".bk-calendar")
    .first()
    .locator("button[aria-pressed]:not(.outside)");
  const a = await cells.nth(2).getAttribute("aria-label"),
    b = await cells.nth(6).getAttribute("aria-label");
  await cells.nth(2).click();
  await cells.nth(6).click();
  await expect(popup).toBeHidden();
  await expect(trigger).toContainText(a.replaceAll("-", ""));
  await expect(trigger).toContainText(b.replaceAll("-", ""));
  await trigger.click();
  await popup.getByRole("button", { name: "过去365天", exact: true }).click();
  await expect(popup).toBeHidden();
  await trigger.click();
  await expect(popup).toContainText("已选择365天");
  const box = await popup.boundingBox();
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(1000);
});
