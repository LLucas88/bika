"use client";
import { useEffect, useMemo, useState } from "react";
import Image from "next/image";
import { NavGroup, SidebarNavigation } from "../_bika/navigation";
import { DateRange } from "../_bika/date-range";
import { Button } from "@bi/ui";
import { AccountMenu, reportLoginUrl } from "../account-menu";
import { AnalysisDrawer } from "../_bika/drawer";
import { AnalysisPanel } from "../analysis-panel";
import { reportTopics, belongsToTopic, shortSheetName } from "../report-topics";
import { useCollected } from "../_bika/use-collected";
import { useSheet } from "../_bika/use-sheet";
import {
  Entry,
  Field,
  Empty,
  Status,
  SourceNote,
  format,
  Presentation,
  useResource,
} from "../_bika/shared";
import "../_bika/design.css";

function TablePanel({
  sourceRoot,
  tenant,
  entries,
  group,
  brand,
  refresh,
  onAnalyze,
  onTable,
}: {
  sourceRoot: string;
  tenant: string;
  entries: Entry[];
  group: { id: string; label: string };
  brand: string;
  refresh: number;
  onAnalyze?: () => void;
  onTable: (sheet: number) => void;
}) {
  const [selected, setSelected] = useState(entries[0]?.sheet_index || 0);
  const [analysis, setAnalysis] = useState(false);
  const [hidden, setHidden] = useState<number[]>([]),
    [chooser, setChooser] = useState(false),
    [page, setPage] = useState(1),
    [size, setSize] = useState(20),
    [from, setFrom] = useState(""),
    [to, setTo] = useState("");
  const [sort, setSort] = useState<{ index: number; desc: boolean } | null>(
      null,
    ),
    [copied, setCopied] = useState("");
  const path = `${sourceRoot}/sheets/${selected}`;
  const catalog = useResource<{ fields: Field[]; header_rows: number }>(
    selected ? path + "/catalog" : "",
    refresh,
  );
  const sheet = useSheet(selected ? path : "", refresh);
  useEffect(() => {
    setHidden([]);
    setPage(1);
    setSort(null);
    setFrom("");
    setTo("");
    setChooser(false);
    setCopied("");
    setAnalysis(false);
  }, [selected]);
  useEffect(() => {
    setPage(1);
  }, [brand]);
  const fields = useMemo(() => catalog.data?.fields || [], [catalog.data]);
  const dateIndex = fields.find((f) =>
    f.label
      .split(" / ")
      .some((label) => /^(统计日期|统计月份|月份)$/.test(label)),
  )?.index;
  const rows = useMemo(() => {
    let all = (sheet.data?.rows || []).slice(catalog.data?.header_rows || 1);
    const bi = fields.find((f) =>
      f.label
        .split(" / ")
        .some((label) => /^(品牌名|目标品牌|目标品牌名|品牌)$/.test(label)),
    )?.index;
    if (brand && bi !== undefined)
      all = all.filter((r) => r.cells[bi]?.value === brand);
    if (dateIndex !== undefined && (from || to))
      all = all.filter((r) => {
        const v = (r.cells[dateIndex]?.value || "")
          .split(/[ T]/)[0]
          .replaceAll("-", "")
          .replaceAll("/", "");
        const day = v.length === 6 ? v + "01" : v;
        return (
          /^\d{8}$/.test(day) &&
          (!from || day >= from.replaceAll("-", "")) &&
          (!to || day <= to.replaceAll("-", ""))
        );
      });
    if (sort)
      all = [...all].sort((a, b) => {
        const av = a.cells[sort.index]?.value,
          bv = b.cells[sort.index]?.value;
        if (av == null && bv == null) return 0;
        if (av == null) return 1;
        if (bv == null) return -1;
        const diff =
          /^[-+]?\d+(\.\d+)?$/.test(av) && /^[-+]?\d+(\.\d+)?$/.test(bv)
            ? Number(av) - Number(bv)
            : av.localeCompare(bv, "zh-CN");
        return sort.desc ? -diff : diff;
      });
    return all;
  }, [sheet.data, catalog.data, fields, dateIndex, brand, from, to, sort]);
  const columns = fields.filter((f) => !hidden.includes(f.index));
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const selectedEntry = entries.find((e) => e.sheet_index === selected);
  const tabName = (e: Entry) => e.tab_name || shortSheetName(e.name);
  const activeTab = selectedEntry ? tabName(selectedEntry) : "";
  const tabs = [...new Map(entries.map((e) => [tabName(e), e])).keys()];
  const tabTables = entries.filter((e) => tabName(e) === activeTab);
  const title =
    selectedEntry?.table_title ||
    shortSheetName(selectedEntry?.name || "正在读取");
  const copy = async () => {
    try {
      const check = await fetch(`${sourceRoot}/sheets/${selected}?limit=1`, {
        cache: "no-store",
      });
      if (!check.ok) throw Error("账号权限已变更，请重新登录");
      const safe = (s: string) => (/^[=+\-@\t\r]/.test(s) ? "'" + s : s);
      await navigator.clipboard.writeText(
        [
          columns.map((f) => f.label),
          ...rows.map((r) => columns.map((f) => r.cells[f.index]?.value ?? "")),
        ]
          .map((r) =>
            r
              .map((x) => safe(x.replaceAll("\t", " ").replaceAll("\n", " ")))
              .join("\t"),
          )
          .join("\n"),
      );
      setCopied("已复制当前筛选数据");
    } catch (e) {
      setCopied(e instanceof Error ? e.message : "复制失败");
    }
  };
  const error =
    sheet.error ||
    catalog.error ||
    (from && to && from > to ? "开始日期不能晚于结束日期" : "");
  return (
    <section
      className="bk-business-panel"
      id={`section-${group.id}`}
      aria-label={group.label}
      onFocusCapture={() => onTable(selected)}
      onPointerDownCapture={() => onTable(selected)}
    >
      <div className="bk-tabline">
        <h2>{group.label}</h2>
        <div role="tablist" aria-label={`${group.label}专题`}>
          {tabs.map((name) => (
            <button
              key={name}
              role="tab"
              aria-selected={activeTab === name}
              onClick={() => {
                const e = entries.find((e) => tabName(e) === name)!;
                setSelected(e.sheet_index);
                onTable(e.sheet_index);
              }}
            >
              {name}
            </button>
          ))}
        </div>
      </div>
      <div className="bk-tablebody">
        <div className="bk-toolbar">
          <h3>{title}</h3>
          <div className="bk-table-controls">
            {tabTables.length > 1 && (
              <select
                aria-label={`${group.label}原表`}
                value={selected}
                onChange={(e) => {
                  setSelected(Number(e.target.value));
                  onTable(Number(e.target.value));
                }}
              >
                {tabTables.map((e) => (
                  <option key={e.sheet_index} value={e.sheet_index}>
                    {e.table_title || shortSheetName(e.name)}
                  </option>
                ))}
              </select>
            )}
            {dateIndex !== undefined && (
              <>
                <span className="bk-date-label">统计日期</span>
                <DateRange
                  from={from}
                  to={to}
                  onChange={(a, b) => {
                    setFrom(a);
                    setTo(b);
                    setPage(1);
                  }}
                />
              </>
            )}
            <div className="bk-column-wrap">
              <button
                aria-expanded={chooser}
                onClick={() => setChooser(!chooser)}
              >
                选择指标({columns.length})
              </button>
              {chooser && (
                <div className="bk-column-menu">
                  {fields.map((f) => (
                    <label key={f.index}>
                      <input
                        type="checkbox"
                        checked={!hidden.includes(f.index)}
                        onChange={() =>
                          setHidden((old) =>
                            old.includes(f.index)
                              ? old.filter((i) => i !== f.index)
                              : [...old, f.index],
                          )
                        }
                      />
                      {f.label}
                    </label>
                  ))}
                </div>
              )}
            </div>
            <Button
              className="bk-primary"
              onClick={onAnalyze || (() => setAnalysis(!analysis))}
            >
              <img src="/figma/bi/business-imgGroup7.svg" alt="" />
              {onAnalyze ? "去分析" : analysis ? "原始明细" : "去分析"}
            </Button>
            <button
              className="bk-copy"
              aria-label="复制数据"
              onClick={copy}
              disabled={
                !sheet.data ||
                !catalog.data ||
                !!error ||
                sheet.data.status === "source_failed"
              }
            >
              <span>
                <img src="/figma/bi/business-imgImage5.png" alt="" />
              </span>
            </button>
          </div>
        </div>
        <Status error={error} loading={sheet.loading || catalog.loading} />
        {copied && (
          <p role="status" className="bk-hint">
            {copied}
          </p>
        )}
        {analysis && (
          <AnalysisPanel
            sourceRoot={sourceRoot}
            key={selected}
            tenant={tenant}
            sheet={selected}
          />
        )}
        {!analysis &&
          !error &&
          sheet.data &&
          catalog.data &&
          (sheet.data.status === "source_failed" ? (
            <Empty>源表导出失败，未提供可用记录</Empty>
          ) : (
            <>
              <div className="bk-table-scroll">
                <table
                  data-testid={
                    group.id === "经营"
                      ? "business-table"
                      : `topic-table-${group.id}`
                  }
                  aria-label={`${group.label} · ${title}明细`}
                >
                  <thead>
                    <tr>
                      {columns.map((f) => (
                        <th
                          key={f.index}
                          aria-sort={
                            sort?.index === f.index
                              ? sort.desc
                                ? "descending"
                                : "ascending"
                              : "none"
                          }
                        >
                          <button
                            onClick={() => {
                              setSort({
                                index: f.index,
                                desc:
                                  sort?.index === f.index ? !sort.desc : false,
                              });
                              setPage(1);
                            }}
                          >
                            {f.label}
                            <span className="bk-sort-arrows" aria-hidden="true">
                              <i
                                className={
                                  sort?.index === f.index && !sort.desc
                                    ? "active"
                                    : ""
                                }
                              />
                              <i
                                className={
                                  sort?.index === f.index && sort.desc
                                    ? "active"
                                    : ""
                                }
                              />
                            </span>
                          </button>
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.slice((page - 1) * size, page * size).map((r) => (
                      <tr key={r.row_number}>
                        {columns.map((f) => (
                          <td key={f.index}>
                            {r.cells[f.index]?.display ??
                              (f.kind === "metric"
                                ? format(r.cells[f.index]?.value)
                                : (r.cells[f.index]?.value ?? "—"))}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {!rows.length && <Empty />}
              <div className="bk-pagination">
                <span>共 {rows.length} 条</span>
                <button
                  aria-label="上一页"
                  disabled={page <= 1}
                  onClick={() => setPage(page - 1)}
                >
                  ‹
                </button>
                <b>{page}</b>
                <button
                  aria-label="下一页"
                  disabled={page >= pages}
                  onClick={() => setPage(page + 1)}
                >
                  ›
                </button>
                <span>/ {pages} 页</span>
                <label>
                  每页显示{" "}
                  <select
                    aria-label="每页显示"
                    value={size}
                    onChange={(e) => {
                      setSize(Number(e.target.value));
                      setPage(1);
                    }}
                  >
                    {[20, 50, 100].map((n) => (
                      <option key={n}>{n}</option>
                    ))}
                  </select>
                </label>
              </div>
            </>
          ))}
      </div>
    </section>
  );
}
export default function Business() {
  const [draft, setDraft] = useState(""),
    [period, setPeriod] = useState(""),
    [refresh, setRefresh] = useState(0),
    [drawer, setDrawer] = useState(false),
    [account, setAccount] = useState(false),
    [currentSheet, setCurrentSheet] = useState(0),
    [exportError, setExportError] = useState(""),
    [exporting, setExporting] = useState(false);
  useEffect(() => {
    if (new URLSearchParams(window.location.search).get("analysis") === "open")
      setDrawer(true);
  }, []);
  const collected = useCollected(refresh);
  const tenant = collected.tenant;
  const entries = collected;
  const presentation = useResource<Presentation>(
    collected.root
      ? `${collected.root}/presentation${period ? "?period=" + encodeURIComponent(period) : ""}`
      : "",
    refresh,
  );
  useEffect(() => {
    setPeriod("");
    setCurrentSheet(0);
    setExportError("");
  }, [collected.root]);
  const sheets = useMemo(
    () =>
      [...(entries.data?.sheets || [])].sort(
        (a, b) => a.sheet_index - b.sheet_index,
      ),
    [entries.data],
  );
  const topics = reportTopics
    .map((group) => ({
      ...group,
      entries: sheets.filter((entry) => belongsToTopic(entry.name, group.id)),
    }))
    .filter((group) => group.entries.length > 0);
  const other = sheets.filter(
    (entry) =>
      !reportTopics.some((group) => belongsToTopic(entry.name, group.id)),
  );
  if (other.length)
    topics.push({ id: "其他", label: "其他原表", entries: other });
  const appliedBrand = collected.selected?.brand_id || "";
  const activeEntry =
    sheets.find((entry) => entry.sheet_index === currentSheet) ||
    topics[0]?.entries[0];
  const exportData = async () => {
    setExportError("");
    if (!collected.root || exporting) return;
    setExporting(true);
    const root = collected.root;
    try {
      const sessionResponse = await fetch("/auth/session", {
        cache: "no-store",
      });
      if (!sessionResponse.ok) throw Error("导出失败，请重新登录");
      const session = await sessionResponse.json();
      const created = await fetch(`${root}/exports`, {
        method: "POST",
        cache: "no-store",
        headers: { "x-csrf-token": session.csrf },
      });
      if (!created.ok)
        throw Error(
          created.status === 429
            ? "导出任务繁忙，请稍后重试"
            : "导出失败，请检查登录或导出权限",
        );
      const job = await created.json();
      let ready = false;
      for (let i = 0; i < 150; i++) {
        const response = await fetch(`${root}/exports/${job.job_id}`, {
          cache: "no-store",
        });
        if (!response.ok) throw Error("导出失败，登录或访问权限已变更");
        const state = await response.json();
        if (state.status === "failed")
          throw Error("导出失败，请检查源表完整性或稍后重试");
        if (state.status === "succeeded") {
          ready = true;
          break;
        }
        await new Promise((resolve) => setTimeout(resolve, 2000));
      }
      if (!ready) throw Error("导出等待超时，请稍后重试");
      const response = await fetch(`${root}/exports/${job.job_id}/download`, {
        cache: "no-store",
      });
      if (!response.ok) throw Error("导出下载失败，请重新验证账号权限");
      const url = URL.createObjectURL(await response.blob());
      const a = document.createElement("a");
      a.href = url;
      const encodedName = response.headers
        .get("content-disposition")
        ?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
      const stamp = new Intl.DateTimeFormat("sv-SE", {
        timeZone: "Asia/Shanghai",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
        hourCycle: "h23",
      })
        .format(new Date())
        .replaceAll("-", "")
        .replaceAll(":", "")
        .replace(" ", "-");
      a.download = encodedName
        ? decodeURIComponent(encodedName)
        : `${collected.selected?.name || "品牌"}-${stamp}.xlsx`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setExportError((e as Error).message);
    } finally {
      setExporting(false);
    }
  };
  return (
    <main className="bk-shell">
      <aside className="bk-sidebar">
        <a href={collected.link("business")} className="bk-logo">
          <Image
            src="/figma/bi/business-imgBika1.png"
            alt="bika"
            width={156}
            height={53}
            sizes="156px"
            loading="eager"
          />
        </a>
        <SidebarNavigation>
          <NavGroup label="业务中心">
            <span
              className="bk-nav-unavailable"
              aria-disabled="true"
              title="暂未配置跳转"
            >
              复盘报告
            </span>
            <NavGroup label="拜访记录" nested>
              <span className="bk-nav-sub" title="暂未开发">
                拜访录音
              </span>
            </NavGroup>
          </NavGroup>
          <NavGroup label="数据中心">
            <a href={collected.link("screen")}>数据大屏</a>
            <a
              className="bk-brand-details-link"
              href="#brand-details"
              aria-current="page"
            >
              品牌数据明细
            </a>
          </NavGroup>
        </SidebarNavigation>
      </aside>
      <div className="bk-main" id="brand-details">
        <header className="bk-topbar">
          <span>品牌数据明细</span>
          <AccountMenu
            tenant={tenant}
            open={account}
            onOpenChange={setAccount}
          />
        </header>
        <div className="bk-content">
          <section className="bk-filter">
            <label>
              品牌{" "}
              <span className="bk-brand-select">
                <select
                  aria-label="品牌"
                  value={draft || appliedBrand}
                  onChange={(e) => setDraft(e.target.value)}
                >
                  {collected.brands.map((b) => (
                    <option key={b.brand_id} value={b.brand_id}>
                      {b.name}
                    </option>
                  ))}
                </select>
                <span className="bk-brand-chevron" aria-hidden="true" />
              </span>
            </label>
            <Button
              className="bk-primary"
              onClick={() => {
                collected.select(draft || appliedBrand);
                setRefresh((x) => x + 1);
              }}
            >
              确定
            </Button>
            <Button
              variant="outline"
              className="bk-reset"
              onClick={() => {
                setDraft("");
                collected.select(collected.brands[0]?.brand_id || appliedBrand);
                setPeriod("");
                setRefresh((x) => x + 1);
              }}
            >
              重置
            </Button>
            <button
              className="bk-export"
              disabled={!collected.root || exporting}
              title="导出当前品牌、当前采集批次的全部业务表（Excel）"
              onClick={exportData}
            >
              <span className="bk-export-icon">
                <img src="/figma/bi/partner-placeholder.svg" alt="" />
              </span>
              {exporting ? "正在导出…" : "导出数据"}
            </button>
          </section>
          <Status
            error={entries.error || presentation.error || exportError}
            loading={entries.loading}
          />
          {!tenant && (
            <div className="bk-error">
              请先选择已授权工作区。<a href={reportLoginUrl("")}>登录账号</a>
            </div>
          )}
          {entries.error && <a href={reportLoginUrl(tenant)}>前往登录</a>}
          {!entries.loading &&
            !entries.error &&
            tenant &&
            topics.length === 0 && <Empty>当前工作区暂无已授权原表</Empty>}
          {topics.map((group) => (
            <TablePanel
              key={`${collected.root}:${group.id}`}
              sourceRoot={collected.root}
              group={group}
              tenant={tenant}
              entries={group.entries}
              brand={""}
              refresh={refresh}
              onAnalyze={
                group.id === "经营" ? () => setDrawer(true) : undefined
              }
              onTable={setCurrentSheet}
            />
          ))}
          {topics.some((group) => group.id === "经营") && (
            <section aria-label="经营分析入口">
              <div className="bk-analysis-entry">
                <label>
                  分析月份{" "}
                  <select
                    aria-label="分析月份"
                    value={period || presentation.data?.period || ""}
                    onChange={(e) => setPeriod(e.target.value)}
                  >
                    {presentation.data?.periods.map((p) => (
                      <option key={p}>{p}</option>
                    ))}
                  </select>
                </label>
                <Button
                  className="bk-primary"
                  disabled={!presentation.data}
                  onClick={() => setDrawer(true)}
                >
                  展开经营分析
                </Button>
                <a href={collected.link("screen")}>查看数据大屏 ↗</a>
              </div>
            </section>
          )}
          {!entries.loading &&
            !entries.error &&
            sheets.length > 0 &&
            !topics.some((g) => g.id === "品类") && (
              <section
                className="bk-business-panel"
                aria-label="品类环境"
                id="section-品类环境"
              >
                <h2>品类环境</h2>
                <Empty>当前采集库尚无独立品类环境表</Empty>
              </section>
            )}
          {collected.data?.captured_at && (
            <p className="bk-source-note">
              数据采集时间：
              {new Date(collected.data.captured_at).toLocaleString("zh-CN")} ·
              固定批次 {collected.data.batch_id}
            </p>
          )}
          <SourceNote />
        </div>
      </div>
      {drawer && (
        <AnalysisDrawer
          data={presentation.data}
          period={period || presentation.data?.period || ""}
          periods={presentation.data?.periods || []}
          onPeriodChange={setPeriod}
          error={presentation.error}
          onClose={() => setDrawer(false)}
        />
      )}
    </main>
  );
}
