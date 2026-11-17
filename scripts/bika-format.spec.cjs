const { test, expect } = require("@playwright/test");
const { install, tenant } = require("./bika-ui-fixtures.cjs");
test.use({
  baseURL: process.env.BIKA_TEST_ORIGIN || "http://127.0.0.1:43181",
  launchOptions: {
    executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
  },
});
test.beforeEach(async ({ page }) => install(page));
test("source display text applies to date dimensions as well as metrics", async ({
  page,
}) => {
  const { sheet } = require("./bika-ui-fixtures.cjs");
  await page.route("**/sheets/1?**", (r) =>
    r.fulfill({
      json: {
        ...sheet,
        rows: sheet.rows.map((row, i) => ({
          ...row,
          cells: row.cells.map((cell, j) =>
            i === 1 && j === 1
              ? { ...cell, value: "2026-07-01 00:00:00", display: "202607" }
              : cell,
          ),
        })),
      },
    }),
  );
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(
    page.locator('[data-testid="business-table"] tbody tr').first(),
  ).toContainText("202607");
  await expect(
    page.locator('[data-testid="business-table"] tbody'),
  ).not.toContainText("00:00:00");
});
test("hierarchical navigation collapses exclusively and review report does not navigate", async ({
  page,
}) => {
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(page.locator(".bk-topbar")).toContainText("品牌数据明细");
  await expect(
    page.getByRole("link", { name: "复盘报告", exact: true }),
  ).toHaveCount(0);
  await expect(page).toHaveURL(/batch=/);
  const report = page.getByText("复盘报告", { exact: true });
  const url = page.url();
  await report.click();
  expect(page.url()).toBe(url);
  const data = page.getByRole("button", { name: "数据中心", exact: true });
  await data.click();
  await expect(report).toBeHidden();
  await expect(page.getByRole("link", { name: "品牌数据明细", exact: true })).toBeVisible();
  await expect(page.locator(".bk-topic-links")).toHaveCount(0);
  await data.click();
  await expect(page.getByRole("link", { name: "数据大屏", exact: true })).toBeHidden();
  await page.getByRole("button", { name: "业务中心", exact: true }).click();
  await expect(report).toBeVisible();
});
test("workbook export uses whole pinned batch and downloads xlsx", async ({
  page,
}) => {
  let create;
  await page.route("**/exports", (r) => {
    create = r.request();
    return r.fulfill({
      status: 202,
      json: {
        job_id: "00000000-0000-4000-8000-000000000099",
        status: "queued",
      },
    });
  });
  await page.route("**/exports/00000000-0000-4000-8000-000000000099", (r) =>
    r.fulfill({ json: { status: "succeeded" } }),
  );
  await page.route(
    "**/exports/00000000-0000-4000-8000-000000000099/download",
    (r) =>
      r.fulfill({
        body: "fixture-xlsx",
        contentType:
          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
      }),
  );
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(page.locator('[data-testid="business-table"]')).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出数据", exact: true }).click();
  expect((await download).suggestedFilename()).toMatch(/\.xlsx$/);
  expect(create.method()).toBe("POST");
  expect(create.url()).toContain(
    "/ed97e601-c07d-44de-ab41-7e9cb8f12e68/exports",
  );
});
test("screen two decimals, GMV unit threshold and updated right panels", async ({
  page,
}) => {
  await page.goto("/reports/screen?tenant=" + tenant);
  await expect(page.locator(".bk-main-kpi strong")).toHaveText("13.44万");
  await expect(
    page.locator(".bk-screen-primary article").first().locator("strong"),
  ).toHaveText("586.00");
  await expect(page.locator(".bk-reserved")).toHaveCount(2);
  await expect(page.locator(".bk-screen-partner")).toBeVisible();
});
