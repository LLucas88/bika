const { test, expect } = require("@playwright/test");
const { install, tenant } = require("./bika-ui-fixtures.cjs");
test.use({
  baseURL: process.env.BIKA_TEST_ORIGIN || "http://127.0.0.1:43176",
  launchOptions: {
    executablePath: "C:/Program Files/Google/Chrome/Application/chrome.exe",
  },
});
test("collected snapshot stays pinned across tables, analysis and wallboard", async ({
  page,
}) => {
  await install(page);
  const urls = [];
  page.on("request", (r) => urls.push(r.url()));
  await page.goto("/reports/business?tenant=" + tenant);
  const product = page.getByRole("region", { name: "商品分析", exact: true });
  await expect(
    product.getByRole("button", { name: "去分析", exact: true }),
  ).toBeVisible();
  await product.getByRole("button", { name: "去分析", exact: true }).click();
  await expect(
    product.getByRole("combobox", { name: "观察指标", exact: true }),
  ).toBeVisible();
  const link = page.getByRole("link", { name: "数据大屏", exact: true });
  await expect(link).toHaveAttribute("href", /brand=.*batch=/);
  expect(urls.some((u) => u.includes("/reports/collected/"))).toBeTruthy();
  expect(
    urls
      .filter((u) => /\/sheets\/\d+/.test(u))
      .every((u) => u.includes("/ed97e601-c07d-44de-ab41-7e9cb8f12e68/")),
  ).toBeTruthy();
});
