const { test, expect } = require("@playwright/test");
const { install, tenant } = require("./bika-ui-fixtures.cjs");
test.use({
  baseURL: process.env.BIKA_TEST_ORIGIN || "http://127.0.0.1:43191",
  viewport: { width: 1829, height: 1085 },
  launchOptions: {
    executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
  },
});
test.beforeEach(async ({ page }) => install(page));
test("date field distributes two values centrally and sort arrows stack vertically", async ({
  page,
}) => {
  await page.goto("/reports/business?tenant=" + tenant);
  const trigger = page.getByRole("button", { name: "选择统计日期" }).first();
  const values = trigger.locator(".bk-range-value");
  await expect(values).toHaveCount(2);
  const geo = await trigger.evaluate((el) => {
    const r = el.getBoundingClientRect();
    return {
      width: r.width,
      display: getComputedStyle(el).display,
      values: [...el.querySelectorAll(".bk-range-value")].map((e) => ({
        align: getComputedStyle(e).textAlign,
        width: e.getBoundingClientRect().width,
      })),
    };
  });
  expect(geo.width).toBe(426);
  expect(geo.display).toBe("grid");
  expect(geo.values.every((v) => v.align === "center" && v.width > 140)).toBe(
    true,
  );
  await trigger.click({ position: { x: 4, y: 15 } });
  await expect(
    page.getByRole("dialog", { name: "统计日期范围" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  const head = page.locator('[data-testid="business-table"] th').first();
  const arrows = head.locator(".bk-sort-arrows i");
  await expect(arrows).toHaveCount(2);
  const a = await arrows.nth(0).boundingBox(),
    b = await arrows.nth(1).boundingBox();
  expect(Math.abs(a.x - b.x)).toBeLessThan(1);
  expect(b.y).toBeGreaterThan(a.y);
  await head.getByRole("button").click();
  await expect(head).toHaveAttribute("aria-sort", "ascending");
  await head.getByRole("button").click();
  await expect(head).toHaveAttribute("aria-sort", "descending");
});
test("download preserves server brand and Beijing timestamp filename", async ({
  page,
}) => {
  await page.route("**/exports", (r) =>
    r.fulfill({
      status: 202,
      json: { job_id: "filename-test", status: "queued" },
    }),
  );
  await page.route("**/exports/filename-test", (r) =>
    r.fulfill({ json: { status: "succeeded" } }),
  );
  const name = "合成甲-20261118-000509.xlsx";
  await page.route("**/exports/filename-test/download", (r) =>
    r.fulfill({
      body: "fixture",
      headers: {
        "content-type":
          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "content-disposition": `attachment; filename="brand-export.xlsx"; filename*=UTF-8''${encodeURIComponent(name)}`,
      },
    }),
  );
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(page.locator('[data-testid="business-table"]')).toBeVisible();
  const event = page.waitForEvent("download");
  await page.getByRole("button", { name: "导出数据", exact: true }).click();
  expect((await event).suggestedFilename()).toBe(name);
});
