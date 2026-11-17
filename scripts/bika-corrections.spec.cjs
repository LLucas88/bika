// Synthetic HTTP fixtures; real database and public acceptance are separate.
const { test, expect } = require("@playwright/test");
const { install, tenant, presentation } = require("./bika-ui-fixtures.cjs");
test.use({
  baseURL: process.env.BIKA_TEST_ORIGIN || "http://127.0.0.1:43186",
  launchOptions: {
    executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
  },
});
test.beforeEach(async ({ page }) => install(page));

test("selecting a business metric synchronizes trend and ranking", async ({
  page,
}) => {
  await page.goto("/reports/business?tenant=" + tenant);
  await page
    .getByRole("region", { name: "经营", exact: true })
    .getByRole("button", { name: "去分析", exact: true })
    .click();
  for (const name of ["日店均曝光PV", "p1", "当月累计净GMV"]) {
    await page
      .locator(".bk-metric-grid button")
      .filter({
        has: page.locator("span", { hasText: new RegExp("^" + name + "$") }),
      })
      .click();
    await expect(
      page
        .locator('[aria-label="趋势指标"]')
        .getByRole("button", { name, exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(
      page
        .locator('[aria-label="排行指标"]')
        .getByRole("button", { name, exact: true }),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(page.locator(".bk-chart-period")).toContainText(name);
    await expect(page.locator(".bk-analysis-card table th").nth(2)).toHaveText(
      name,
    );
  }
});
test("JSON scale is native; arrows removed but nav still collapses", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1568, height: 914 });
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(page.locator(".bk-main")).toHaveCSS("zoom", "1");
  expect((await page.locator(".bk-topbar").boundingBox()).height).toBeCloseTo(
    70,
    0,
  );
  expect((await page.locator(".bk-sidebar").boundingBox()).width).toBeCloseTo(
    226,
    0,
  );
  await expect(page.locator(".bk-nav-toggle span")).toHaveCount(0);
  const group = page.getByRole("button", { name: "数据中心", exact: true });
  await group.click();
  await expect(
    page.getByRole("link", { name: "数据大屏", exact: true }),
  ).toBeHidden();
  await group.click();
  await expect(
    page.getByRole("link", { name: "数据大屏", exact: true }),
  ).toBeVisible();
  const select = await page.getByLabel("品牌", { exact: true }).boundingBox();
  const arrow = await page.locator(".bk-brand-chevron").boundingBox();
  expect(
    Math.abs(arrow.y + arrow.height / 2 - select.y - select.height / 2),
  ).toBeLessThan(1);
  await page
    .getByRole("region", { name: "经营", exact: true })
    .getByRole("button", { name: "选择统计日期" })
    .click({ position: { x: 8, y: 8 } });
  const popup = page.getByRole("dialog", { name: "统计日期范围" });
  await expect(popup).toBeVisible();
  const rect = await popup.boundingBox();
  expect(rect.x).toBeGreaterThanOrEqual(0);
  expect(rect.x + rect.width).toBeLessThanOrEqual(1568);
  await popup.getByRole("button", { name: "过去30天", exact: true }).click();
  await expect(popup).toBeHidden();
});
test("JSON comparison layout retains red increases and green decreases", async ({
  page,
}) => {
  const make = (v) => ({
    status: "available",
    value: v,
    display: v.startsWith("-") ? "-10.00%" : "+12.50%",
    reason: null,
    baseline_period: "202609",
    unit: "relative_change",
    version: "source-monthly-change-v1",
  });
  await page.route("**/presentation*", (r) =>
    r.fulfill({
      json: {
        ...presentation,
        period: "202610",
        overview: Object.fromEntries(
          Object.entries(presentation.overview).map(([k, v]) => [
            k,
            { ...v, comparisons: { mom: make(".125"), yoy: make("-.1") } },
          ]),
        ),
      },
    }),
  );
  await page.goto("/reports/business?tenant=" + tenant);
  await page
    .getByRole("region", { name: "经营", exact: true })
    .getByRole("button", { name: "去分析", exact: true })
    .click();
  await expect(
    page.locator('.bk-metric-grid .bk-change[data-direction="up"]').first(),
  ).toHaveCSS("color", "rgb(255, 73, 73)");
  await expect(
    page.locator('.bk-metric-grid .bk-change[data-direction="down"]').first(),
  ).toHaveCSS("color", "rgb(0, 184, 148)");
  await expect(page.locator(".bk-metric-grid small").first()).toHaveCSS(
    "text-align",
    "left",
  );
  const box = await page.locator(".bk-gmv > div").boundingBox(),
    rates = await page.locator(".bk-gmv small").boundingBox();
  expect(
    Math.abs(rates.x + rates.width / 2 - box.x - box.width / 2),
  ).toBeLessThan(2);
});
test("wallboard displays same-month member source values and explicit null reason", async ({
  page,
}) => {
  await page.route("**/presentation*", (r) =>
    r.fulfill({
      json: {
        ...presentation,
        period: "202610",
        members: {
          新会员当月下单ARPU: {
            value: "28.096527490698637",
            period: "202610",
            source: "CRM-品牌月维度",
          },
          会员活跃率: {
            value: "0.365035452749041",
            period: "202610",
            source: "CRM-品牌月维度",
          },
          老会员当月下单ARPU: {
            value: null,
            reason: "源字段为空",
            period: "202610",
            source: "CRM-品牌月维度",
          },
        },
      },
    }),
  );
  await page.goto("/reports/screen?tenant=" + tenant);
  const cards = page.locator(".bk-member-kpis");
  await expect(cards).toContainText("28.10");
  await expect(cards).toContainText("36.50%");
  await expect(cards).toContainText("源字段为空");
});
test("source tab labels are distinct from sheet titles; shared tabs group their tables", async ({
  page,
}) => {
  await page.route("**/snapshot", async (r) => {
    const { entries } = require("./bika-ui-fixtures.cjs");
    await r.fulfill({
      json: {
        batch_id: "ed97e601-c07d-44de-ab41-7e9cb8f12e68",
        captured_at: "2026-08-01T00:00:00Z",
        sheets: entries.map((e, i) => ({
          ...e,
          tab_name: i === 0 ? "生意" : i === 1 ? "生意" : undefined,
          table_title:
            i === 0 ? "月度生意" : i === 1 ? "另一张原表" : undefined,
        })),
      },
    });
  });
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(
    page
      .getByRole("region", { name: "经营", exact: true })
      .getByRole("tab", { name: "生意", exact: true }),
  ).toHaveCount(1);
  await expect(
    page
      .getByRole("region", { name: "经营", exact: true })
      .getByRole("heading", { name: "月度生意", exact: true }),
  ).toBeVisible();
  const region = page.getByRole("region", { name: "经营", exact: true });
  await region.getByLabel("经营原表").selectOption("2");
  await expect(
    region.getByRole("heading", { name: "另一张原表", exact: true }),
  ).toBeVisible();
  await expect(region.locator("tbody")).toContainText("流失竞对样本");
});
