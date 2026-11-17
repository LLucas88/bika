import "./globals.css";
export const metadata = {
  title: "Atlas BI · 企业数据工作台",
  description: "受控指标查询与多租户经营分析工作台",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body>{children}</body>
    </html>
  );
}
