// Presentation only. Raw API values, metrics, filters and exports remain unchanged.
export function screenFormat(
  value: string | number | null | undefined,
  percent = false,
): string {
  if (value == null || value === "") return "—";
  const text = String(value);
  if (!/^[-+]?\d+(\.\d+)?([eE][-+]?\d+)?%?$/.test(text)) return text;
  let n = Number(text.replace("%", ""));
  if (!Number.isFinite(n)) return "—";
  if (percent && !text.endsWith("%")) n *= 100;
  return (
    n.toLocaleString("en-US", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }) + (percent || text.endsWith("%") ? "%" : "")
  );
}
export function screenGMV(value: string | number | null | undefined): string {
  if (value == null || value === "") return "—";
  const n = Number(value);
  if (!Number.isFinite(n)) return "—";
  const unit = Math.abs(n) >= 100000000 ? "亿" : "万";
  return screenFormat(n / (unit === "亿" ? 100000000 : 10000)) + unit;
}
