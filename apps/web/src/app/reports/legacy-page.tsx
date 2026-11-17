"use client";
import { useEffect, useMemo, useState } from "react";
import "./reports.css";
import { AccountMenu, reportError, reportLoginUrl } from "./account-menu";
import { AnalysisPanel, AnalysisBoards, type Widget } from "./analysis-panel";
import {
  reportTopics as groups,
  belongsToTopic as belongs,
  shortSheetName as shortName,
} from "./report-topics";
type Cell = { value: string | null; type: string; formula: string | null };
type Row = { row_number: number; cells: Cell[] };
type Sheet = {
  name: string;
  headers: (string | null)[];
  rows: Row[];
  status: string;
  total_rows: number;
  merges: string[];
};
type Entry = {
  sheet_index: number;
  name: string;
  status: string;
  rows: number;
};
function headerDepth(name: string) {
  if (name.includes("TOP30") || name.includes("人群价格带")) return 3;
  if (
    name.startsWith("TRUST2") ||
    name.includes("人群时段") ||
    name.includes("人群画像")
  )
    return 2;
  return 1;
}
function format(value: string | null, type: string) {
  if (value === null) return "—";
  if (
    type !== "n" ||
    !/^[-+]?\d+(\.\d+)?$/.test(value) ||
    /^\d{6}$|^\d{8}$/.test(value)
  )
    return value;
  const [a, b] = value.split(".");
  return (
    a.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (b === undefined ? "" : "." + b)
  );
}
function ReportSection({
  tenant,
  entries,
  group,
  refresh,
  onAdd,
}: {
  tenant: string;
  entries: Entry[];
  group: (typeof groups)[number];
  refresh: number;
  onAdd: (w: Widget) => void;
}) {
  const [analysis, setAnalysis] = useState(false);
  const [selected, setSelected] = useState(entries[0]?.sheet_index || 0),
    [data, setData] = useState<Sheet | null>(null);
  const [loading, setLoading] = useState(false),
    [error, setError] = useState("");
  const [page, setPage] = useState(1),
    [pageSize, setPageSize] = useState(20),
    [hidden, setHidden] = useState<number[]>([]),
    [chooser, setChooser] = useState(false);
  const [from, setFrom] = useState(""),
    [to, setTo] = useState(""),
    [sort, setSort] = useState<{ col: number; desc: boolean } | null>(null);
  useEffect(() => {
    if (!tenant || !selected) return;
    const ctl = new AbortController();
    setLoading(true);
    setError("");
    setData(null);
    setPage(1);
    setFrom("");
    setTo("");
    setHidden([]);
    setChooser(false);
    setSort(null);
    (async () => {
      let all: Row[] = [];
      let first: Sheet | null = null;
      for (let offset = 0; ; offset += 500) {
        const r = await fetch(
          `/api/v1/reports/${tenant}/sheets/${selected}?offset=${offset}&limit=500`,
          { signal: ctl.signal },
        );
        if (!r.ok) throw Error(`数据读取失败（${r.status}）`);
        const part: Sheet = await r.json();
        first = part;
        all = all.concat(part.rows);
        if (all.length >= part.total_rows) break;
      }
      if (!ctl.signal.aborted && first) setData({ ...first, rows: all });
    })()
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => {
        if (!ctl.signal.aborted) setLoading(false);
      });
    return () => ctl.abort();
  }, [tenant, selected, refresh]);
  const depth = data ? headerDepth(data.name) : 1;
  const labels = useMemo(
    () =>
      data
        ? data.headers.map((_, i) => {
            const parts = data.rows
              .slice(0, depth)
              .map((r) => r.cells[i]?.value)
              .filter(Boolean);
            return [...new Set(parts)].join(" / ") || `列 ${i + 1}`;
          })
        : [],
    [data, depth],
  );
  const dateIndex = labels.findIndex((x) =>
    /统计日期|统计月份|^月份$|^月份\//.test(x),
  );
  const records = useMemo(() => {
    let rows = (data?.rows || []).slice(depth);
    if (dateIndex >= 0 && (from || to)) {
      const lo = from.replaceAll("-", ""),
        hi = to.replaceAll("-", "");
      rows = rows.filter((r) => {
        const raw = r.cells[dateIndex]?.value || "";
        if (!/^\d{6}(\d{2})?$/.test(raw)) return false;
        const key = raw.length === 6 ? raw + "01" : raw;
        return (!lo || key >= lo) && (!hi || key <= hi);
      });
    }
    if (sort)
      rows = [...rows].sort((a, b) => {
        const av = a.cells[sort.col]?.value,
          bv = b.cells[sort.col]?.value;
        if (av === null) return 1;
        if (bv === null) return -1;
        const an = Number(av),
          bn = Number(bv);
        const cmp =
          av !== "" && bv !== "" && Number.isFinite(an) && Number.isFinite(bn)
            ? an - bn
            : String(av).localeCompare(String(bv), "zh-CN");
        return sort.desc ? -cmp : cmp;
      });
    return rows;
  }, [data, depth, dateIndex, from, to, sort]);
  const visible = records.slice((page - 1) * pageSize, page * pageSize),
    pages = Math.max(1, Math.ceil(records.length / pageSize));
  const columns = labels
    .map((label, i) => ({ label, i }))
    .filter((x) => !hidden.includes(x.i));
  return (
    <section
      className="xy-report"
      id={`section-${group.id}`}
      aria-label={group.label}
    >
      <div className="xy-tabline">
        <h2>{group.label}</h2>
        <div role="tablist" aria-label={group.label}>
          {entries.map((e) => (
            <button
              role="tab"
              aria-selected={selected === e.sheet_index}
              key={e.sheet_index}
              onClick={() => setSelected(e.sheet_index)}
            >
              {shortName(e.name)}
            </button>
          ))}
        </div>
      </div>
      <div className="xy-tablebody">
        <div className="xy-view-switch">
          <button aria-pressed={!analysis} onClick={() => setAnalysis(false)}>
            原始明细
          </button>
          <button aria-pressed={analysis} onClick={() => setAnalysis(true)}>
            图表分析
          </button>
        </div>
        {analysis && (
          <AnalysisPanel tenant={tenant} sheet={selected} onAdd={onAdd} />
        )}
        <div hidden={analysis}>
          <div className="xy-toolbar">
            <h3>
              {data
                ? data.name.includes("近60天")
                  ? "60日CRM"
                  : shortName(data.name)
                : "正在读取"}
            </h3>
            <div className="xy-controls">
              {dateIndex >= 0 && (
                <>
                  <label>
                    统计日期{" "}
                    <input
                      aria-label={`${group.label}开始日期`}
                      type="date"
                      value={from}
                      onChange={(e) => {
                        setFrom(e.target.value);
                        setPage(1);
                      }}
                    />
                  </label>
                  <span>～</span>
                  <input
                    aria-label={`${group.label}结束日期`}
                    type="date"
                    value={to}
                    onChange={(e) => {
                      setTo(e.target.value);
                      setPage(1);
                    }}
                  />
                </>
              )}
              <div className="xy-columns">
                <button
                  aria-expanded={chooser}
                  onClick={() => setChooser(!chooser)}
                >
                  选择指标({columns.length})
                </button>
                {chooser && (
                  <div className="xy-columnmenu">
                    <b>显示字段</b>
                    {labels.map((label, i) => (
                      <label key={i}>
                        <input
                          type="checkbox"
                          checked={!hidden.includes(i)}
                          onChange={() =>
                            setHidden(
                              hidden.includes(i)
                                ? hidden.filter((x) => x !== i)
                                : [...hidden, i],
                            )
                          }
                        />
                        {label}
                      </label>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
          {error && (
            <div className="xy-error" role="alert">
              {error}
            </div>
          )}
          {loading && (
            <div className="xy-loading" role="status">
              正在读取授权数据…
            </div>
          )}
          {data?.status === "source_failed" ? (
            <div className="xy-empty">
              <strong>源表导出失败</strong>
              <p>{data.headers.filter(Boolean).join(" · ")}</p>
              <small>没有可用业务记录，不按零值展示。</small>
            </div>
          ) : (
            data && (
              <>
                <div className="xy-table-scroll">
                  <table>
                    <thead>
                      <tr>
                        {columns.map((c) => (
                          <th key={c.i} scope="col">
                            <button
                              onClick={() => {
                                setSort({
                                  col: c.i,
                                  desc: sort?.col === c.i ? !sort.desc : false,
                                });
                                setPage(1);
                              }}
                            >
                              {c.label}
                              <span className="xy-sort" aria-hidden="true">
                                {sort?.col === c.i
                                  ? sort.desc
                                    ? "▼"
                                    : "▲"
                                  : "▴▾"}
                              </span>
                            </button>
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {visible.map((r) => (
                        <tr key={r.row_number}>
                          {columns.map((c) => (
                            <td
                              key={c.i}
                              className={
                                r.cells[c.i]?.type === "n" ? "xy-number" : ""
                              }
                              title={`${r.cells[c.i]?.value ?? "源空值"}${r.cells[c.i]?.formula ? "（公式缓存值，未重新计算）" : ""}`}
                            >
                              {format(
                                r.cells[c.i]?.value ?? null,
                                r.cells[c.i]?.type || "",
                              )}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {!records.length && (
                  <div className="xy-empty">
                    当前筛选下没有记录。缺失数据不补零。
                  </div>
                )}
                <div className="xy-pagination">
                  <span>共 {records.length} 条</span>
                  <button
                    aria-label={`${group.label}上一页`}
                    disabled={page === 1}
                    onClick={() => setPage(page - 1)}
                  >
                    ‹
                  </button>
                  <span className="xy-page-number">{page}</span>
                  <button
                    aria-label={`${group.label}下一页`}
                    disabled={page >= pages}
                    onClick={() => setPage(page + 1)}
                  >
                    ›
                  </button>
                  <span>/ {pages} 页</span>
                  <label>
                    每页显示{" "}
                    <select
                      aria-label={`${group.label}每页显示`}
                      value={pageSize}
                      onChange={(e) => {
                        setPageSize(Number(e.target.value));
                        setPage(1);
                      }}
                    >
                      {[20, 60, 100].map((x) => (
                        <option key={x}>{x}</option>
                      ))}
                    </select>
                  </label>
                </div>
              </>
            )
          )}
        </div>
      </div>
    </section>
  );
}
export default function Reports() {
  const [accountOpen, setAccountOpen] = useState(false);
  const [draft, setDraft] = useState<Widget[]>([]);
  const add = (w: Widget) =>
    setDraft((old) => (old.length < 24 ? [...old, w] : old));
  const [tenant, setTenant] = useState(""),
    [entries, setEntries] = useState<Entry[]>([]),
    [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0),
    [search, setSearch] = useState(""),
    [active, setActive] = useState("经营");
  useEffect(() => {
    setTenant(new URLSearchParams(location.search).get("tenant") || "");
  }, []);
  useEffect(() => {
    if (!tenant) return;
    const ctl = new AbortController();
    fetch(`/api/v1/reports/${tenant}/sheets`, { signal: ctl.signal })
      .then(async (r) => {
        if (!r.ok) throw Error(await reportError(r));
        return r.json();
      })
      .then((x) => {
        setEntries(x.sheets);
        setError("");
      })
      .catch((e) => {
        if (e.name !== "AbortError") {
          setEntries([]);
          setError(e.message);
        }
      });
    return () => ctl.abort();
  }, [tenant, refresh]);
  const available = groups.filter((g) =>
    entries.some((e) => belongs(e.name, g.id)),
  );
  return (
    <main className="xy-shell">
      <aside className="xy-sidebar">
        <a
          className="xy-logo"
          href={
            tenant
              ? `/reports?tenant=${encodeURIComponent(tenant)}`
              : "/reports"
          }
        >
          <span>A</span>Atlas BI
        </a>
        <input
          className="xy-menu-search"
          placeholder="搜索菜单"
          aria-label="搜索菜单"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <nav aria-label="数据中心导航">
          <div className="xy-center-title">
            ▥　数据中心 <span>⌃</span>
          </div>
          <a className="xy-current" href="#">
            品牌复盘
          </a>
          {available
            .filter(
              (g) =>
                g.label.includes(search) ||
                entries.some(
                  (e) => belongs(e.name, g.id) && e.name.includes(search),
                ),
            )
            .map((g) => (
              <a
                key={g.id}
                className={active === g.id ? "xy-section-active" : ""}
                href={`#section-${g.id}`}
                onClick={() => setActive(g.id)}
              >
                <span>▦</span>
                {g.label}
              </a>
            ))}
        </nav>
        <a className="xy-board-link" href="#analysis-boards">
          专题看板 · {draft.length} 张待保存
        </a>
        <button className="xy-settings" onClick={() => setAccountOpen(true)}>
          ⚙　账号信息
        </button>
      </aside>
      <div className="xy-main">
        <header className="xy-topbar">
          <span>品牌版　⌄</span>
          <span>品牌复盘</span>
          <div>
            <span className="xy-test-tag">真实样本 · 隔离测试</span>
            <AccountMenu
              tenant={tenant}
              open={accountOpen}
              onOpenChange={setAccountOpen}
            />
          </div>
        </header>
        <div className="xy-content">
          <section className="xy-brand-filter">
            <label>
              品牌{" "}
              <select aria-label="品牌">
                <option>演示品牌丙</option>
              </select>
            </label>
            <button
              onClick={() => {
                setRefresh(refresh + 1);
                setSearch("");
              }}
            >
              重置
            </button>
            <button
              className="xy-primary"
              onClick={() => setRefresh(refresh + 1)}
            >
              确定
            </button>
            <span>已接入 {entries.length} 张原表</span>
          </section>
          <div className="xy-notice">
            <b>演示品牌丙 · 品牌复盘</b>
            <span>
              2026-07-02 文件快照 · 日期以各表为准 · 保留原指标口径，缺失不补零
            </span>
            <small>真实样本测试，不代表实时数据或正式经营发布</small>
          </div>
          {error && (
            <div className="xy-error" role="alert">
              {error}　<a href={reportLoginUrl(tenant)}>前往登录</a>
            </div>
          )}
          {available.map((g) => (
            <ReportSection
              key={g.id}
              group={g}
              tenant={tenant}
              entries={entries.filter((e) => belongs(e.name, g.id))}
              refresh={refresh}
              onAdd={add}
            />
          ))}
          <AnalysisBoards
            tenant={tenant}
            draft={draft}
            onClear={() => setDraft([])}
          />
          <footer className="xy-footer">
            Atlas BI · 来源字段原值展示 · 全部数据经受控 API 与租户授权读取
          </footer>
        </div>
      </div>
    </main>
  );
}
