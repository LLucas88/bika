// Synthetic transport tests are UI tests, not real API/PG acceptance.
const { test, expect } = require("@playwright/test");
test.use({
  baseURL: process.env.BIKA_TEST_ORIGIN || "http://127.0.0.1:43173",
  viewport: { width: 1829, height: 1085 },
  launchOptions: {
    executablePath:
      process.env.BI_TEST_CHROME ||
      "C:/Program Files/Google/Chrome/Application/chrome.exe",
  },
});
const { tenant, install } = require("./bika-ui-fixtures.cjs");
test.beforeEach(async ({ page }) => install(page));

test("business table, columns, pagination, drawer focus and screen navigation", async ({
  page,
}) => {
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(
    page.getByRole("heading", { name: "月度生意", exact: true }),
  ).toBeVisible();
  await expect(
    page.locator('[data-testid="business-table"] tbody tr'),
  ).toHaveCount(20);
  await page.screenshot({
    path: ".local/figma-implementation-20261113/business.png",
  });
  expect(
    await page
      .locator("img:visible")
      .evaluateAll((nodes) =>
        nodes.every(
          (n) =>
            n.complete &&
            n.naturalWidth > 0 &&
            n.getBoundingClientRect().width > 0,
        ),
      ),
  ).toBe(true);
  const business = page.getByRole("region", { name: "经营", exact: true });
  await business.getByRole("button", { name: "下一页", exact: true }).click();
  await expect(
    page.locator('[data-testid="business-table"] tbody tr'),
  ).toHaveCount(5);
  await business.getByRole("button", { name: /选择指标/ }).click();
  await page
    .getByRole("checkbox", { name: "日均订单数", exact: true })
    .uncheck();
  await expect(
    page.getByRole("columnheader", { name: "日均订单数" }),
  ).toHaveCount(0);
  await business.getByRole("button", { name: /选择指标/ }).click();
  await page
    .getByRole("region", { name: "经营", exact: true })
    .getByRole("button", { name: "去分析", exact: true })
    .click();
  await expect(page.getByRole("dialog", { name: "经营分析" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "经营拆解" })).toBeVisible();
  await page
    .getByRole("button", { name: "日均订单数", exact: true })
    .first()
    .click();
  await page.getByRole("dialog").locator("canvas").first().waitFor();
  await page.screenshot({
    path: ".local/figma-implementation-20261113/drawer.png",
  });
  expect(
    await page
      .locator("dialog img")
      .evaluateAll((nodes) =>
        nodes.every(
          (n) =>
            n.complete &&
            n.naturalWidth > 0 &&
            n.getBoundingClientRect().width > 0,
        ),
      ),
  ).toBe(true);
  await page
    .getByRole("dialog")
    .evaluate((e) => (e.scrollTop = e.scrollHeight));
  await expect(
    page.getByRole("dialog").getByRole("heading", { name: "数据排行" }),
  ).toBeVisible();
  await page.screenshot({
    path: ".local/figma-implementation-20261113/drawer-lower.png",
  });
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(
    page
      .getByRole("region", { name: "经营", exact: true })
      .getByRole("button", { name: "去分析", exact: true }),
  ).toBeFocused();
  await expect(
    page.getByRole("link", { name: "数据大屏", exact: true }),
  ).toHaveAttribute(
    "href",
    `/reports/screen?tenant=${tenant}&brand=00000000-0000-4000-8000-000000000011&batch=ed97e601-c07d-44de-ab41-7e9cb8f12e68`,
  );
  await page.getByRole("link", { name: "数据大屏", exact: true }).click();
  await page.waitForLoadState("load");
  expect(new URL(page.url()).searchParams.get("tenant")).toBe(tenant);
  await expect(
    page.getByRole("heading", { name: "智能组织平台" }),
  ).toBeVisible();
  await expect(
    page.getByRole("columnheader", { name: "活动名称 / 周期 / 类型" }),
  ).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  await expect(page.locator(".bk-screen")).toContainText("合成甲");
  await expect(page.locator(".bk-main-kpi")).toContainText("13.44万");
  await expect(page.locator(".bk-member-kpis")).toContainText("74.39%");
  await expect(page.getByRole("cell", { name: /合成开卡礼/ })).toBeVisible();
  await expect(page.getByRole("cell", { name: /合成开卡礼/ })).toHaveCSS(
    "color",
    "rgb(244, 248, 255)",
  );
  await page.getByRole("button", { name: "会员特价菜", exact: true }).click();
  await expect(page.getByRole("cell", { name: /合成会员菜/ })).toBeVisible();
  await expect(page.getByRole("cell", { name: /合成开卡礼/ })).toHaveCount(0);
  await page.getByRole("button", { name: "开卡礼", exact: true }).click();
  await page.screenshot({
    path: ".local/figma-implementation-20261113/screen.png",
    fullPage: true,
  });
  const assets = await page.locator("img").evaluateAll((nodes) =>
    nodes.map((n) => ({
      src: n.getAttribute("src"),
      ready: n.complete && n.naturalWidth > 0,
      width: n.getBoundingClientRect().width,
      height: n.getBoundingClientRect().height,
    })),
  );
  expect(assets.every((a) => a.ready && a.width > 0 && a.height > 0)).toBe(
    true,
  );
});
test("default reports entry resolves an authorized workspace and keeps review report as placeholder", async ({
  page,
}) => {
  await page.goto("/reports");
  await expect(page.locator('[data-testid="business-table"]')).toBeVisible();
  await expect(page).toHaveURL(new RegExp("tenant=" + tenant));
  await expect(
    page.getByRole("link", { name: "复盘报告", exact: true }),
  ).toHaveCount(0);
});

test("request failure clears stale rows and never sticks loading", async ({
  page,
}) => {
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(page.locator('[data-testid="business-table"]')).toBeVisible();
  await page.route("**/api/v1/reports/**", (r) =>
    r.fulfill({ status: 403, json: { detail: "forbidden" } }),
  );
  await page.getByRole("button", { name: "确定", exact: true }).click();
  await expect(page.getByRole("alert").first()).toBeVisible();
  await expect(page.locator('[data-testid="business-table"]')).toHaveCount(0);
  await expect(
    page.getByText("正在读取授权数据…", { exact: true }),
  ).toHaveCount(0);
});
test("responsive layout and dark screen source-empty states", async ({
  page,
}) => {
  await page.goto(
    `/reports/screen?tenant=${tenant}&brand=00000000-0000-4000-8000-000000000011&batch=ed97e601-c07d-44de-ab41-7e9cb8f12e68`,
  );
  await expect(
    page.getByRole("heading", { name: "智能组织平台" }),
  ).toBeVisible();
  await expect(
    page.getByText("广告数据源尚未接入", { exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Trust 2.0", exact: true }).click();
  await expect(
    page.getByText("当前快照未提供可确认的 TRUST 2.0 人群占比", {
      exact: true,
    }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(
    page
      .getByRole("region", { name: "经营", exact: true })
      .getByRole("button", { name: "去分析", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});
