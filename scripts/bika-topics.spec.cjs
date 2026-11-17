// Synthetic HTTP transport exercises real React rendering, not production data or RLS.
const { test, expect } = require("@playwright/test");
const { tenant, install } = require("./bika-ui-fixtures.cjs");
test.use({
  baseURL: process.env.BIKA_TEST_ORIGIN || "http://127.0.0.1:43175",
  viewport: { width: 1829, height: 1085 },
  launchOptions: {
    executablePath:
      process.env.BI_TEST_CHROME ||
      "C:/Program Files/Google/Chrome/Application/chrome.exe",
  },
});
test.beforeEach(async ({ page }) => install(page));
const topic = (page, name) => page.getByRole("region", { name, exact: true });
const labels = [
  "经营",
  "商品分析",
  "CRM运营",
  "会员成长",
  "会员营销活动",
  "TRUST1.0诊断",
  "TRUST2.0诊断",
  "品类环境",
];

test("all eight legacy topics render in order with their own source rows and headers", async ({
  page,
}) => {
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(page.locator(".bk-business-panel h2")).toHaveText(labels);
  const expected = [
    "134,429",
    "合成商品甲",
    "120",
    "合成成长组",
    "合成活动甲",
    "合成人群一",
    "合成人群二",
    "合成品类甲",
  ];
  for (let i = 0; i < labels.length; i++) {
    const section = topic(page, labels[i]);
    await expect(section.getByRole("table")).toBeVisible();
    await expect(section.locator("tbody")).toContainText(expected[i]);
  }
  await expect(topic(page, "商品分析").locator("tbody tr")).toHaveCount(1);
  await expect(
    topic(page, "商品分析").getByRole("columnheader", { name: "销售 / 数量" }),
  ).toBeVisible();
  await expect(topic(page, "TRUST2.0诊断").locator("tbody tr")).toHaveCount(1);
  await expect(
    topic(page, "TRUST1.0诊断").getByRole("cell", { name: "—", exact: true }),
  ).toBeVisible();
  await expect(
    topic(page, "品类环境").getByRole("button", {
      name: "选择统计日期",
      exact: true,
    }),
  ).toHaveCount(0);
});

test("tabs, filters and pagination are independent, including records beyond row 500", async ({
  page,
}) => {
  const requests = [];
  page.on("request", (r) => {
    if (r.url().includes("/sheets/")) requests.push(r.url());
  });
  await page.goto("/reports/business?tenant=" + tenant);
  const business = topic(page, "经营"),
    product = topic(page, "商品分析"),
    crm = topic(page, "CRM运营");
  await expect(business.getByRole("table")).toBeVisible();
  await business.getByRole("button", { name: "选择统计日期" }).click();
  await page.getByLabel("范围开始日期").fill("2026-07-01");
  await page.getByLabel("范围结束日期").fill("2026-07-31");
  await page.getByLabel("范围结束日期").press("Enter");
  await expect(business.locator("tbody tr")).toHaveCount(1);
  await product.getByRole("tab", { name: "人群价格带", exact: true }).click();
  await expect(product.locator("tbody")).toContainText("合成价格带乙");
  await expect(product.locator("tbody")).not.toContainText("合成商品甲");
  await crm.getByRole("tab", { name: "品牌近60天日维度", exact: true }).click();
  await expect(crm.getByText("共 503 条", { exact: true })).toBeVisible();
  await crm.getByLabel("每页显示").selectOption("100");
  for (let i = 0; i < 5; i++)
    await crm.getByRole("button", { name: "下一页", exact: true }).click();
  await expect(crm.locator("tbody tr")).toHaveCount(3);
  await expect(
    crm.getByRole("cell", { name: "CRM日503", exact: true }),
  ).toBeVisible();
  expect(
    requests.some(
      (s) =>
        s.includes("/sheets/8?") &&
        new URL(s).searchParams.get("offset") === "500",
    ),
  ).toBe(true);
  await expect(business.locator("tbody tr")).toHaveCount(1);
  await expect(
    business.getByRole("tab", { name: "月度生意", exact: true }),
  ).toHaveAttribute("aria-selected", "true");
  await expect(
    product.getByRole("tab", { name: "人群价格带", exact: true }),
  ).toHaveAttribute("aria-selected", "true");
  await crm.getByRole("tab", { name: "品牌月维度", exact: true }).click();
  await expect(crm.locator("tbody tr")).toHaveCount(1);
  await expect(crm.locator("tbody")).not.toContainText("CRM日");
});

test("non-business analysis uses the selected sheet and can return to its source details", async ({
  page,
}) => {
  await page.goto("/reports/business?tenant=" + tenant);
  const product = topic(page, "商品分析");
  await product.getByRole("tab", { name: "人群价格带", exact: true }).click();
  const request = page.waitForRequest((r) =>
    new URL(r.url()).pathname.endsWith("/sheets/6/analysis"),
  );
  await product.getByRole("button", { name: "去分析", exact: true }).click();
  await request;
  await expect(product.locator("canvas")).toBeVisible();
  await product
    .getByRole("button", { name: "查看图表数据", exact: true })
    .click();
  await expect(
    product.getByRole("cell", { name: "28", exact: true }),
  ).toBeVisible();
  await product.getByRole("button", { name: "原始明细", exact: true }).click();
  await expect(product.locator("tbody")).toContainText("合成价格带乙");
});

test("brand refresh clears prior rows in every brand-owned topic while retaining source-neutral category rows", async ({
  page,
}) => {
  await page.goto("/reports/business?tenant=" + tenant);
  await expect(topic(page, "商品分析").locator("tbody")).toContainText(
    "合成商品甲",
  );
  await page
    .getByLabel("品牌", { exact: true })
    .selectOption({ label: "合成乙" });
  await page.getByRole("button", { name: "确定", exact: true }).click();
  for (const label of labels.slice(0, -1)) {
    await expect(
      topic(page, label).getByText("当前筛选下暂无来源记录", { exact: true }),
    ).toBeVisible();
    await expect(topic(page, label).locator("tbody tr")).toHaveCount(0);
  }
  await expect(topic(page, "品类环境").locator("tbody")).toContainText(
    "合成品类甲",
  );
  await page.getByRole("button", { name: "重置", exact: true }).click();
  await expect(topic(page, "商品分析").locator("tbody")).toContainText(
    "合成商品甲",
  );
});

test("export targets all sheets in the pinned batch and handles authorization rejection", async ({
  page,
}) => {
  await page.route("**/exports", (r) =>
    r.fulfill({ status: 403, json: { detail: "forbidden" } }),
  );
  await page.goto("/reports/business?tenant=" + tenant);
  await topic(page, "商品分析")
    .getByRole("tab", { name: "人群价格带", exact: true })
    .click();
  await expect(topic(page, "商品分析").locator("tbody")).toContainText(
    "合成价格带乙",
  );
  const request = page.waitForRequest((r) =>
    new URL(r.url()).pathname.endsWith(
      "/ed97e601-c07d-44de-ab41-7e9cb8f12e68/exports",
    ),
  );
  await page.getByRole("button", { name: "导出数据", exact: true }).click();
  await request;
  await expect(page.locator(".bk-content").getByRole("alert")).toContainText(
    "导出失败",
  );
});

test("failed source or a failed later page shows no stale/partial data and leaves other topics intact", async ({
  page,
}) => {
  await page.route("**/sheets/8?**", (route) => {
    const u = new URL(route.request().url());
    return Number(u.searchParams.get("offset")) >= 500
      ? route.fulfill({ status: 403, json: { detail: "forbidden" } })
      : route.fallback();
  });
  await page.goto("/reports/business?tenant=" + tenant);
  const category = topic(page, "品类环境"),
    crm = topic(page, "CRM运营");
  await expect(category.getByRole("table")).toBeVisible();
  await category.getByRole("tab", { name: "导出失败" }).click();
  await expect(
    category.getByText("源表导出失败，未提供可用记录", { exact: true }),
  ).toBeVisible();
  await expect(category.getByRole("table")).toHaveCount(0);
  await crm.getByRole("tab", { name: "品牌近60天日维度", exact: true }).click();
  await expect(crm.getByRole("alert")).toBeVisible();
  await expect(crm.getByRole("table")).toHaveCount(0);
  await expect(crm.getByText("正在读取授权数据…", { exact: true })).toHaveCount(
    0,
  );
  await expect(topic(page, "经营").getByRole("table")).toBeVisible();
  await crm.getByRole("tab", { name: "品牌月维度", exact: true }).click();
  await expect(crm.getByRole("table")).toBeVisible();
  await expect(crm.getByRole("alert")).toHaveCount(0);
});

test("a quick tab change cannot allow a late response to replace the current sheet", async ({
  page,
}) => {
  let release;
  const held = new Promise((resolve) => {
    release = resolve;
  });
  await page.route("**/sheets/8?**", async (route) => {
    await held;
    await route.fallback().catch(() => {});
  });
  await page.goto("/reports/business?tenant=" + tenant);
  const crm = topic(page, "CRM运营");
  await expect(crm.getByRole("table")).toBeVisible();
  const pending = page.waitForRequest((r) =>
    new URL(r.url()).pathname.endsWith("/sheets/8"),
  );
  await crm.getByRole("tab", { name: "品牌近60天日维度", exact: true }).click();
  await pending;
  await crm.getByRole("tab", { name: "品牌月维度", exact: true }).click();
  release();
  await expect(crm.getByRole("table")).toBeVisible();
  await expect(crm.locator("tbody")).toContainText("120");
  await expect(crm.locator("tbody")).not.toContainText("CRM日");
});
