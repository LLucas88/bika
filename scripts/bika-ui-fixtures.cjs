// Synthetic UI-only fixtures. Never used by application code.
const tenant = "00000000-0000-4000-8000-000000000001";
const headers = [
  "品牌名",
  "统计月份",
  "城市数",
  "日均营业门店数",
  "日店均曝光PV",
  "日店均点击PV",
  "当月累计净GMV",
  "日均订单数",
  "日均净GMV",
  "日均净客单价",
  "日店均净G",
  "日店均订单数",
  "p1",
  "p2",
  "进店下单转化率",
];
const row = (n, v) => ({
  row_number: n,
  cells: v.map((value, i) => ({
    value: value == null ? null : String(value),
    type: i > 1 ? "n" : "s",
    formula: null,
  })),
});
const sheet = {
  name: "经营-月度生意",
  status: "available",
  headers,
  merges: [],
  total_rows: 26,
  rows: [
    row(1, headers),
    ...Array.from({ length: 25 }, (_, i) =>
      row(i + 2, [
        "合成甲",
        new Date(Date.UTC(2026, 6 - i, 1))
          .toISOString()
          .slice(0, 7)
          .replace("-", ""),
        92,
        217,
        1902,
        176,
        134429 - i * 100,
        7040 - i,
        134429,
        18.62,
        586,
        31.5,
        0.093,
        0.1784,
        0.0166,
      ]),
    ),
  ],
};
// Each topic/tab has its own source fields and records. These values deliberately
// differ so a wrong sheet request cannot pass by displaying the monthly fixture.
function source(name, labels, records, headerRows = 1, status = "available") {
  return {
    name,
    status,
    headers: labels,
    merges: [],
    total_rows: headerRows + records.length,
    rows: [
      ...Array.from({ length: headerRows }, (_, i) => row(i + 1, labels)),
      ...records.map((values, i) => row(i + headerRows + 1, values)),
    ],
    headerRows,
  };
}
const sources = new Map([
  [1, { ...sheet, headerRows: 1 }],
  ...["流失竞对", "性别年龄段", "竞对月度生意"].map((name, i) => [
    i + 2,
    source(
      "经营-" + name,
      ["品牌名", "观察对象", "源值"],
      [["合成甲", name + "样本", 10 + i]],
    ),
  ]),
  [
    5,
    source(
      "货品洞察-TOP30",
      ["品牌名", "商品名", "销售 / 数量"],
      [["合成甲", "合成商品甲", 17]],
      3,
    ),
  ],
  [
    6,
    source(
      "商品-人群价格带",
      ["品牌名", "价格带", "源人数"],
      [["合成甲", "合成价格带乙", 28]],
      3,
    ),
  ],
  [
    7,
    source(
      "CRM-品牌月维度",
      ["品牌名", "统计月份", "会员 / 数量"],
      [["合成甲", "202607", 120]],
    ),
  ],
  [
    8,
    source(
      "CRM-品牌近60天日维度",
      ["统计日期", "记录名", "目标品牌名", "源人数"],
      Array.from({ length: 503 }, (_, i) => [
        "20260701",
        `CRM日${i + 1}`,
        "合成甲",
        i + 1,
      ]),
    ),
  ],
  [
    9,
    source(
      "会员成长-人群画像",
      ["品牌名", "成长人群", "源人数"],
      [["合成甲", "合成成长组", 39]],
      2,
    ),
  ],
  [
    10,
    source(
      "会员营销-开卡礼",
      ["品牌名", "活动名称", "源核券数"],
      [["合成甲", "合成活动甲", 46]],
    ),
  ],
  [
    11,
    source(
      "TRUST1-人群分布",
      ["品牌名", "人群", "源占比"],
      [["合成甲", "合成人群一", null]],
    ),
  ],
  [
    12,
    source(
      "TRUST2-人群分布",
      ["品牌名", "人群", "源人数"],
      [["合成甲", "合成人群二", 62]],
      2,
    ),
  ],
  [13, source("品类-环境", ["品类名", "源门店数"], [["合成品类甲", 73]])],
  [14, source("品类-导出失败", ["源表导出失败"], [], 1, "source_failed")],
]);
const entries = Array.from(sources, ([sheet_index, data]) => ({
  sheet_index,
  name: data.name,
  status: data.status,
  rows: data.total_rows,
}));
function sourceCatalog(data) {
  const fields = data.headers.map((label, index) => ({
    label,
    index,
    kind:
      index === data.headers.length - 1 ||
      (data === sources.get(1) && index > 1)
        ? "metric"
        : "dimension",
  }));
  return {
    header_rows: data.headerRows,
    fields,
    metrics: fields.filter((f) => f.kind === "metric"),
    dimensions: fields.filter((f) => f.kind === "dimension"),
  };
}
const presentation = {
  version: "source-presentation-v1",
  test_only: true,
  brand: "合成甲",
  brands: ["合成甲", "合成乙"],
  period: "202607",
  periods: ["202607", "202606"],
  overview: Object.fromEntries(
    [
      "日均营业门店数",
      "当月累计净GMV",
      "日均净GMV",
      "日均订单数",
      "日店均曝光PV",
      "日店均点击PV",
      "日店均净G",
      "日店均订单数",
      "日均净客单价",
      "p1",
      "p2",
    ].map((k, i) => [
      k,
      {
        value: String(
          [
            217, 134429, 134429, 7040, 1902, 176, 586, 31.5, 18.62, 0.093,
            0.1784,
          ][i],
        ),
        source: sheet.name,
        period: "202607",
      },
    ]),
  ),
  members: Object.fromEntries(
    [
      ["新会员当月下单ARPU", "35.80"],
      ["新会员当月下单净G", "2500"],
      ["会员月累计净G", "100000"],
      ["老会员当月下单净G", "97500"],
      ["老会员当月下单ARPU", "49.50"],
      ["会员当月下单ARPU", "48.80"],
      ["会员净G占比", "0.7439"],
      ["入会人数", "1200"],
      ["会员活跃率", "0.38"],
      ["会员当月下单频次", "2.4"],
    ].map(([key, value]) => [
      key,
      { value, source: "CRM-品牌月维度", period: "202607" },
    ]),
  ),
  trends: [
    "202601",
    "202602",
    "202603",
    "202604",
    "202605",
    "202606",
    "202607",
  ].map((period, i) => ({
    period,
    values: {
      当月累计净GMV: String(
        [115000, 124000, 163000, 119000, 148000, 175000, 134429][i],
      ),
      日均订单数: String([6100, 7200, 9600, 6500, 8100, 10400, 7040][i]),
    },
  })),
  trust: [
    { label: "O机会潜客", value: "0.4" },
    { label: "T1曝光潜客", value: "0.35" },
    { label: "R互动", value: "0.25" },
  ],
  trust_date: "20260701",
  regions: ["甲", "乙", "丙", "丁"].map((label, i) => ({
    城市: "合成城市" + label,
    用户下单净G: String(40000 - i * 5000),
    用户下单笔数: String(2000 - i * 250),
  })),
  activities: {
    gifts: [
      {
        券名称: "合成开卡礼",
        统计月份: "202607",
        券类型: "开卡礼",
        发券数: "120",
        核券数: "60",
        带动净G: "2400",
        券ROI: "4.2",
      },
    ],
    dishes: [
      {
        菜品名: "合成会员菜",
        月份: "202607",
        活动类型: "会员特价菜",
        优惠金额: "300",
        核销门店数: "8",
        核销净G: "1800",
        订单数: "90",
        券ROI: null,
      },
    ],
  },
  sources: {},
  warnings: [],
  comparison: { status: "unavailable", reason: "尚未确认完整可比周期" },
};
async function install(page) {
  await page.route("**/auth/session", (r) =>
    r.fulfill({
      json: {
        email: "synthetic@example.invalid",
        display_name: "合成测试",
        csrf: "test",
      },
    }),
  );
  await page.route("**/api/v1/reports/**", (r) => {
    const url = new URL(r.request().url());
    if (url.pathname.endsWith("/collected/brands"))
      return r.fulfill({
        json: [
          {
            tenant_id: tenant,
            brand_id: "00000000-0000-4000-8000-000000000011",
            name: "合成甲",
          },
          {
            tenant_id: tenant,
            brand_id: "8d52c262-fae8-431d-a681-746df28474c4",
            name: "合成乙",
          },
        ],
      });
    if (url.pathname.endsWith("/snapshot"))
      return r.fulfill({
        json: {
          batch_id: "ed97e601-c07d-44de-ab41-7e9cb8f12e68",
          captured_at: "2026-11-16T01:00:00Z",
          sheets: entries,
          test_only: true,
          source: "cloud_collection",
        },
      });
    if (url.pathname.endsWith("/workspaces"))
      return r.fulfill({
        json: [{ id: tenant, display_name: "合成测试工作区" }],
      });
    if (url.pathname.endsWith("/presentation"))
      return r.fulfill({
        json: {
          ...presentation,
          brand: url.pathname.includes("000000000012")
            ? "合成乙"
            : url.searchParams.get("brand") || "合成甲",
        },
      });
    const id = Number(url.pathname.match(/\/sheets\/(\d+)/)?.[1]);
    const original = sources.get(id);
    const emptyBrand =
      url.pathname.includes("000000000012") &&
      original &&
      !original.name.startsWith("品类");
    const data = emptyBrand
      ? {
          ...original,
          rows: original.rows.slice(0, original.headerRows),
          total_rows: original.headerRows,
        }
      : original;
    if (url.pathname.endsWith("/catalog") && data)
      return r.fulfill({
        json: sourceCatalog(data),
      });
    if (url.pathname.endsWith("/analysis") && data) {
      const catalog = sourceCatalog(data);
      const dimension = catalog.dimensions.find(
        (f) => f.index === Number(url.searchParams.get("dimension")),
      );
      const metric = catalog.metrics.find(
        (f) => f.index === Number(url.searchParams.get("metric")),
      );
      if (!dimension || !metric)
        return r.fulfill({
          status: 422,
          json: { detail: "FIELD_NOT_APPROVED" },
        });
      const points = data.rows.slice(data.headerRows).map((r) => ({
        label: r.cells[dimension.index].value,
        value: r.cells[metric.index].value,
        row_number: r.row_number,
        dimensions: {},
      }));
      return r.fulfill({
        json: {
          source: data.name,
          version: "synthetic-ui-only",
          status: data.status,
          total: points.length,
          truncated: false,
          duplicate_labels: false,
          dimension,
          metric,
          points,
          comparison: { reason: "合成测试不提供可比周期" },
        },
      });
    }
    if (/\/sheets\/\d+$/.test(url.pathname) && data) {
      const offset = Number(url.searchParams.get("offset") || 0);
      const limit = Number(url.searchParams.get("limit") || 100);
      return r.fulfill({
        json: {
          ...data,
          rows: data.rows.slice(offset, offset + limit),
          offset,
          limit,
        },
      });
    }
    if (url.pathname.endsWith("/sheets"))
      return r.fulfill({
        json: {
          sheets: entries,
        },
      });
    return r.fulfill({ status: 404, json: { detail: "not found" } });
  });
}

module.exports = {
  tenant,
  headers,
  sheet,
  presentation,
  sources,
  entries,
  sourceCatalog,
  install,
};
