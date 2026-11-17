"use client";
import { useEffect, useState } from "react";
import type { components } from "../../../../../../packages/contracts/cloud-reader-api";
type Brand = components["schemas"]["Brand"];
type Snapshot = components["schemas"]["Snapshot"];
type Page = components["schemas"]["Page"];
async function read<T>(url: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch(url, {
    cache: "no-store",
    credentials: "same-origin",
    signal,
  });
  if (!r.ok)
    throw new Error(
      r.status === 401
        ? "请先登录云端账号"
        : r.status === 403
          ? "没有该品牌的完整查询权限"
          : `查询失败（${r.status}）`,
    );
  return r.json();
}
export default function CloudData() {
  const [brands, setBrands] = useState<Brand[]>([]),
    [selected, setSelected] = useState(""),
    [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [sheet, setSheet] = useState(""),
    [data, setData] = useState<Page | null>(null),
    [offset, setOffset] = useState(0),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false),
    [refresh, setRefresh] = useState(0);
  const brand = brands.find((b) => b.brand_id === selected);
  const root = brand
    ? `/cloud-api/tenants/${brand.tenant_id}/brands/${brand.brand_id}/sheets`
    : "";
  useEffect(() => {
    const c = new AbortController();
    setError("");
    read<Brand[]>("/cloud-api/brands", c.signal)
      .then((x) => {
        setBrands(x);
        setSelected((old) =>
          x.some((b) => b.brand_id === old) ? old : x[0]?.brand_id || "",
        );
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => c.abort();
  }, [refresh]);
  useEffect(() => {
    setSnapshot(null);
    setData(null);
    setSheet("");
    setOffset(0);
    if (!root) return;
    const c = new AbortController();
    setLoading(true);
    setError("");
    read<Snapshot>(root, c.signal)
      .then((s) => {
        setSnapshot(s);
        setSheet(s.sheets[0]?.key || "");
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [root, refresh]);
  useEffect(() => {
    setData(null);
    if (!root || !sheet || !snapshot?.batch_id) return;
    const c = new AbortController();
    setLoading(true);
    setError("");
    read<Page>(
      `${root}/${sheet}?batch=${snapshot.batch_id}&offset=${offset}&limit=50`,
      c.signal,
    )
      .then(setData)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [root, sheet, snapshot, offset]);
  const cell = (v: unknown) =>
    v === null || v === undefined
      ? "—"
      : typeof v === "string"
        ? v
        : JSON.stringify(v);
  return (
    <main
      style={{
        padding: 28,
        maxWidth: 1500,
        margin: "auto",
        fontFamily: "sans-serif",
        color: "#17334c",
      }}
    >
      <h1>云端数据库 · 真实采集数据</h1>
      <p>隔离测试数据 · 默认读取最新入库批次 · 原始精度 · 只读</p>
      <p>
        <a href="/auth/oidc/start">登录云端账号</a>　
        <a
          href="https://192.0.2.10/access"
          target="_blank"
          rel="noreferrer"
        >
          采集状态
        </a>
        　<a href="/reports">返回 BI</a>
      </p>
      <div
        style={{ display: "flex", gap: 12, flexWrap: "wrap", margin: "22px 0" }}
      >
        <label>
          品牌　
          <select
            aria-label="品牌"
            value={selected}
            onChange={(e) => {
              setData(null);
              setSnapshot(null);
              setSelected(e.target.value);
            }}
          >
            {brands.map((b) => (
              <option key={b.brand_id} value={b.brand_id}>
                {b.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          数据表　
          <select
            aria-label="数据表"
            value={sheet}
            onChange={(e) => {
              setData(null);
              setOffset(0);
              setSheet(e.target.value);
            }}
          >
            {snapshot?.sheets.map((s) => (
              <option key={s.key} value={s.key}>
                {s.name}（
                {s.status === "unavailable" ? "未采集" : s.rows + "行"}）
              </option>
            ))}
          </select>
        </label>
        <button onClick={() => setRefresh((x) => x + 1)}>刷新最新批次</button>
      </div>
      {error && (
        <p role="alert" style={{ color: "#b42424" }}>
          {error}
        </p>
      )}
      {loading && <p role="status">正在读取云端数据…</p>}
      {snapshot && (
        <section>
          <p>
            批次采集时间：
            {snapshot.captured_at
              ? new Date(snapshot.captured_at).toLocaleString("zh-CN", {
                  timeZone: "Asia/Shanghai",
                })
              : "暂无成功批次"}
            （北京时间）
          </p>
          <p>
            可用表{" "}
            {snapshot.sheets.filter((s) => s.status === "complete").length}/
            {snapshot.sheets.length}　未采集表{" "}
            {snapshot.sheets.filter((s) => s.status === "unavailable").length}
          </p>
          <details>
            <summary>全部表及完整性状态</summary>
            <ul>
              {snapshot.sheets.map((s) => (
                <li key={s.key}>
                  {s.name}：
                  {s.status === "unavailable"
                    ? "未采集 — " + s.reason
                    : s.source_empty
                      ? "源端真实空表"
                      : s.rows + "行"}
                </li>
              ))}
            </ul>
          </details>
        </section>
      )}
      {data && (
        <section style={{ marginTop: 20 }}>
          <h2>{data.sheet.name}</h2>
          {data.sheet.status === "unavailable" ? (
            <p role="status">
              此批次未采集该表：{data.sheet.reason}
              。没有用历史数据或零行冒充成功。
            </p>
          ) : (
            <>
              <p>
                {data.sheet.source_empty
                  ? "源端经验证为空表"
                  : `共 ${data.sheet.rows} 行；当前显示 ${data.rows.length ? offset + 1 : 0}–${offset + data.rows.length}`}
                。来源总计行保留，请勿重复汇总。
              </p>
              <div
                style={{
                  overflowX: "auto",
                  maxHeight: "60vh",
                  border: "1px solid #ccd5df",
                }}
              >
                <table
                  style={{
                    borderCollapse: "collapse",
                    width: "100%",
                    whiteSpace: "nowrap",
                  }}
                >
                  <thead>
                    <tr>
                      <th style={{ padding: 10 }}>源行号</th>
                      {data.names.map((n, i) => (
                        <th
                          key={i}
                          style={{
                            padding: 10,
                            borderBottom: "1px solid #ccd5df",
                            background: "#eff4f9",
                          }}
                        >
                          {n}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {data.rows.map((r) => (
                      <tr key={r.row_number}>
                        <td style={{ padding: 8 }}>{r.row_number}</td>
                        {r.cells.map((c, i) => (
                          <td
                            key={i}
                            style={{
                              padding: 8,
                              borderBottom: "1px solid #e3e9f0",
                            }}
                          >
                            {cell(c.v)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p>
                <button
                  disabled={offset === 0 || loading}
                  onClick={() => setOffset((n) => Math.max(0, n - 50))}
                >
                  上一页
                </button>
                　
                <button
                  disabled={!data.has_more || loading}
                  onClick={() => setOffset((n) => n + 50)}
                >
                  下一页
                </button>
              </p>
            </>
          )}
        </section>
      )}
    </main>
  );
}
