const { test, expect } = require("@playwright/test");
const { install, tenant } = require("./bika-ui-fixtures.cjs");
test.use({
  baseURL: process.env.BIKA_TEST_ORIGIN || "http://127.0.0.1:43193",
  viewport: { width: 1829, height: 1085 },
  launchOptions: {
    executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
  },
});
test.beforeEach(async ({ page }) => {
  await install(page);
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(page.getByTestId("business-table").first()).toBeVisible();
});
test("top groups start black and exclusive selection follows clicks and keyboard", async ({
  page,
}) => {
  const business = page.getByRole("button", { name: "业务中心", exact: true });
  const data = page.getByRole("button", { name: "数据中心", exact: true });
  for (const item of [business, data]) {
    await expect(item).toHaveCSS("color", "rgb(38, 38, 38)");
    await expect(item).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  }
  await data.click();
  await expect(data).toHaveCSS("color", "rgb(0, 106, 255)");
  await expect(business).toHaveAttribute("aria-expanded", "false");
  await business.click();
  await expect(business).toHaveCSS("color", "rgb(0, 106, 255)");
  await expect(data).toHaveCSS("color", "rgb(38, 38, 38)");
  await expect(data).toHaveAttribute("aria-expanded", "false");
  await expect(business).toHaveAttribute("aria-expanded", "true");
  await business.press("Enter");
  await expect(business).toHaveAttribute("aria-expanded", "false");
  await business.press("Space");
  await expect(business).toHaveAttribute("aria-expanded", "true");
  await page.screenshot({ path: "test-results/bika-navigation-selected.png" });
});
test("nested clicks select their parent; removed sidebar topics do not remove data", async ({
  page,
}) => {
  const business = page.getByRole("button", { name: "业务中心", exact: true });
  const data = page.getByRole("button", { name: "数据中心", exact: true });
  await page.getByRole("button", { name: "拜访记录", exact: true }).click();
  await expect(business).toHaveCSS("color", "rgb(0, 106, 255)");
  await expect(data).toHaveAttribute("aria-expanded", "false");
  await page.getByRole("button", { name: "拜访记录", exact: true }).click();
  await page.getByText("拜访录音", { exact: true }).click();
  await expect(data).toHaveAttribute("aria-expanded", "false");
  await data.click();
  await page.getByRole("link", { name: "品牌数据明细", exact: true }).click();
  await expect(data).toHaveCSS("color", "rgb(0, 106, 255)");
  await expect(business).toHaveAttribute("aria-expanded", "false");
  await expect(page.locator(".bk-sidebar .bk-topic-links")).toHaveCount(0);
  for (const title of ["经营", "商品分析", "CRM运营"])
    await expect(
      page.getByRole("region", { name: title, exact: true }),
    ).toBeVisible();
  await page.screenshot({ path: "test-results/bika-navigation-data.png" });
});
