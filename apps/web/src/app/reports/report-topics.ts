// Keep the original report order and aliases for both report layouts.
export const reportTopics = [
  { id: "经营", label: "经营" },
  { id: "商品", label: "商品分析" },
  { id: "CRM", label: "CRM运营" },
  { id: "会员成长", label: "会员成长" },
  { id: "会员营销", label: "会员营销活动" },
  { id: "TRUST1", label: "TRUST1.0诊断" },
  { id: "TRUST2", label: "TRUST2.0诊断" },
  { id: "品类", label: "品类环境" },
];
export const belongsToTopic = (name: string, id: string) =>
  name.startsWith(id) || (id === "商品" && name.startsWith("货品洞察"));
export function shortSheetName(name: string) {
  return name
    .substring(name.indexOf("-") + 1)
    .replace(/-202606$/, "")
    .trim();
}
