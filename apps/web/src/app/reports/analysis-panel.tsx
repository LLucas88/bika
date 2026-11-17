"use client";
import { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import type { components } from "../../../../../packages/contracts/report-api";

type Field = { index: number; label: string };
type Catalog = { metrics: Field[]; dimensions: Field[] };
export type Widget = components["schemas"]["Widget"] & {
  chart: "line" | "bar" | "horizontal";
  order: "source" | "value_desc" | "value_asc";
};
type Result = {
  source: string;
  version: string;
  status: string;
  total: number;
  truncated: boolean;
  duplicate_labels: boolean;
  metric: Field;
  dimension: Field;
  points: {
    label: string;
    value: string | null;
    display?: string;
    row_number: number;
    dimensions: Record<string, string | null>;
  }[];
  comparison: { reason: string };
};

function Chart({ data, kind }: { data: Result; kind: Widget["chart"] }) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!el.current) return;
    const chart = echarts.init(el.current);
    const horizontal = kind === "horizontal";
    const labels = data.points.map((p) =>
      data.duplicate_labels ? `${p.label} · 原行${p.row_number}` : p.label,
    );
    chart.setOption({
      animation: false,
      color: ["#697dff"],
      aria: { enabled: true },
      tooltip: {
        trigger: "axis",
        renderMode: "richText",
        formatter: (params: unknown) => {
          const first = (Array.isArray(params) ? params[0] : params) as {
            dataIndex: number;
          };
          const point = data.points[first.dataIndex];
          return point
            ? `${point.label}\n${data.metric.label}: ${point.display ?? point.value ?? "—"}`
            : "";
        },
      },
      grid: { left: horizontal ? 140 : 70, right: 35, top: 28, bottom: 75 },
      xAxis: horizontal
        ? { type: "value", scale: true }
        : { type: "category", data: labels, axisLabel: { hideOverlap: true } },
      yAxis: horizontal
        ? {
            type: "category",
            data: labels,
            inverse: true,
            axisLabel: { width: 125, overflow: "truncate" },
          }
        : { type: "value", scale: true },
      dataZoom: [
        {
          type: "slider",
          ...(horizontal ? { yAxisIndex: 0 } : { xAxisIndex: 0 }),
          start: 0,
          end: Math.min(100, (100 * 30) / Math.max(1, labels.length)),
        },
      ],
      series: [
        {
          name: data.metric.label,
          type: kind === "line" ? "line" : "bar",
          connectNulls: false,
          data: data.points.map((p) =>
            p.value === null ? null : Number(p.value),
          ),
          barMaxWidth: 30,
        },
      ],
    });
    const observer = new ResizeObserver(() => chart.resize());
    observer.observe(el.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [data, kind]);
  if (
    kind === "line" &&
    (data.duplicate_labels || !/日期|月份/.test(data.dimension.label))
  )
    return (
      <p className="xy-empty">
        趋势图需要唯一日期或月份维度；当前可使用柱状对比，避免将不同观察对象连接成趋势。
      </p>
    );
  return (
    <div
      ref={el}
      role="img"
      aria-label="源指标分析图"
      style={{ height: 360, width: "100%" }}
    />
  );
}

export function AnalysisPanel({
  sourceRoot,
  tenant,
  sheet,
  initial,
  onAdd,
}: {
  sourceRoot?: string;
  tenant: string;
  sheet: number;
  initial?: Widget;
  onAdd?: (w: Widget) => void;
}) {
  const root = sourceRoot || `/api/v1/reports/${tenant}`;
  const [catalog, setCatalog] = useState<Catalog | null>(null),
    [query, setQuery] = useState<Widget | null>(initial || null),
    [data, setData] = useState<Result | null>(null),
    [error, setError] = useState(""),
    [loading, setLoading] = useState(false),
    [table, setTable] = useState(false);
  useEffect(() => {
    const ctl = new AbortController();
    setCatalog(null);
    setData(null);
    setError("");
    setQuery(initial || null);
    fetch(`${root}/sheets/${sheet}/catalog`, {
      signal: ctl.signal,
    })
      .then(async (r) => {
        if (!r.ok) throw Error(`字段读取失败（${r.status}）`);
        return r.json();
      })
      .then((c: Catalog) => {
        setCatalog(c);
        if (!initial && c.dimensions.length && c.metrics.length)
          setQuery({
            sheet,
            dimension: c.dimensions[0].index,
            metric: c.metrics[0].index,
            chart: "bar",
            order: "source",
          });
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      });
    return () => ctl.abort();
  }, [root, sheet, initial]);
  useEffect(() => {
    if (!query) return;
    const ctl = new AbortController();
    setLoading(true);
    setError("");
    setData(null);
    const params = new URLSearchParams({
      dimension: String(query.dimension),
      metric: String(query.metric),
      order: query.order,
    });
    if (query.date_from) params.set("date_from", query.date_from);
    if (query.date_to) params.set("date_to", query.date_to);
    fetch(`${root}/sheets/${sheet}/analysis?${params}`, {
      signal: ctl.signal,
    })
      .then(async (r) => {
        if (!r.ok)
          throw Error(`分析查询失败（${r.status}），请检查字段及日期范围`);
        return r.json();
      })
      .then(setData)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => {
        if (!ctl.signal.aborted) setLoading(false);
      });
    return () => ctl.abort();
  }, [root, sheet, query]);
  const update = (patch: Partial<Widget>) =>
    setQuery((q) => (q ? { ...q, ...patch } : q));
  return (
    <div className="xy-analysis">
      {catalog && query && (
        <div className="xy-analysis-controls">
          <label>
            分析维度{" "}
            <select
              aria-label="分析维度"
              value={query.dimension}
              onChange={(e) => update({ dimension: Number(e.target.value) })}
            >
              {catalog.dimensions.map((f) => (
                <option key={f.index} value={f.index}>
                  {f.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            观察指标{" "}
            <select
              aria-label="观察指标"
              value={query.metric}
              onChange={(e) => update({ metric: Number(e.target.value) })}
            >
              {catalog.metrics.map((f) => (
                <option key={f.index} value={f.index}>
                  {f.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            展示{" "}
            <select
              aria-label="图表类型"
              value={query.chart}
              onChange={(e) =>
                update({ chart: e.target.value as Widget["chart"] })
              }
            >
              <option value="bar">柱状对比</option>
              <option value="line">趋势折线</option>
              <option value="horizontal">横向排名</option>
            </select>
          </label>
          <label>
            排序{" "}
            <select
              aria-label="分析排序"
              value={query.order}
              onChange={(e) =>
                update({ order: e.target.value as Widget["order"] })
              }
            >
              <option value="source">原表顺序</option>
              <option value="value_desc">原值降序</option>
              <option value="value_asc">原值升序</option>
            </select>
          </label>
          {catalog.dimensions.some((f) => /日期|月份/.test(f.label)) && (
            <>
              <label>
                开始{" "}
                <input
                  aria-label="分析开始日期"
                  type="date"
                  value={query.date_from || ""}
                  onChange={(e) =>
                    update({ date_from: e.target.value || null })
                  }
                />
              </label>
              <label>
                结束{" "}
                <input
                  aria-label="分析结束日期"
                  type="date"
                  value={query.date_to || ""}
                  onChange={(e) => update({ date_to: e.target.value || null })}
                />
              </label>
            </>
          )}
          <button onClick={() => setTable(!table)}>
            {table ? "切换图表" : "查看图表数据"}
          </button>
          {onAdd && (
            <button
              disabled={!data || data.status !== "available"}
              onClick={() => onAdd(query)}
            >
              加入看板
            </button>
          )}
        </div>
      )}
      {error && (
        <p role="alert" className="xy-error">
          {error}
        </p>
      )}
      {loading && <p role="status">正在查询授权指标…</p>}
      {catalog && (!catalog.metrics.length || !catalog.dimensions.length) && (
        <p className="xy-empty">此表没有可验证的分析字段，请查看原始明细。</p>
      )}
      {data && (
        <>
          <p className="xy-analysis-caption">
            {data.source} · {data.metric.label} · 源字段单位 · {data.total}{" "}
            条原始观察{data.truncated ? "（仅展示前1000条）" : ""}
          </p>
          {data.status === "available" ? (
            table ? (
              <div className="xy-table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>{data.dimension.label}</th>
                      <th>{data.metric.label}</th>
                      <th>原行</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.points.map((p) => (
                      <tr key={p.row_number}>
                        <td>{p.label}</td>
                        <td>{p.display ?? p.value ?? "—"}</td>
                        <td>{p.row_number}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <Chart data={data} kind={query!.chart} />
            )
          ) : (
            <p className="xy-empty">
              {data.status === "source_failed"
                ? "源表导出失败"
                : "当前条件没有数据"}
            </p>
          )}
          <p className="xy-analysis-caption">
            {data.duplicate_labels ? "同名维度保留独立原行，不自动合并。" : ""}
            逐行展示，不跨表汇总；缺失不补零。{data.comparison.reason}。
          </p>
        </>
      )}
    </div>
  );
}

type Saved = { id: string; title: string; config: { widgets: Widget[] } };
export function AnalysisBoards({
  tenant,
  draft,
  onClear,
}: {
  tenant: string;
  draft: Widget[];
  onClear: () => void;
}) {
  const [boards, setBoards] = useState<Saved[]>([]),
    [title, setTitle] = useState("我的品牌分析"),
    [error, setError] = useState(""),
    [selected, setSelected] = useState<Saved | null>(null),
    [busy, setBusy] = useState(false);
  const base = `/api/v1/reports/${tenant}/boards`;
  async function writeHeaders() {
    const session = await fetch("/auth/session");
    if (!session.ok) throw Error("登录会话已失效，请重新登录");
    return {
      "Content-Type": "application/json",
      "X-CSRF-Token": (await session.json()).csrf,
    };
  }
  async function reload() {
    const r = await fetch(base);
    if (!r.ok) throw Error(`看板读取失败（${r.status}）`);
    setBoards((await r.json()).boards);
  }
  useEffect(() => {
    setSelected(null);
    if (tenant) reload().catch((e) => setError(e.message));
  }, [tenant]); // current tenant only
  async function save() {
    setBusy(true);
    setError("");
    try {
      const r = await fetch(base, {
        method: "POST",
        headers: await writeHeaders(),
        body: JSON.stringify({ title, widgets: draft }),
      });
      if (!r.ok) throw Error(`保存失败（${r.status}）`);
      await reload();
      onClear();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function remove(id: string) {
    setBusy(true);
    try {
      const r = await fetch(`${base}/${id}`, {
        method: "DELETE",
        headers: await writeHeaders(),
      });
      if (!r.ok) throw Error(`删除失败（${r.status}）`);
      setSelected(null);
      await reload();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="xy-report" id="analysis-boards" aria-label="专题看板">
      <div className="xy-tabline">
        <h2>专题看板</h2>
        <span>跨专题组合 · 每张图独立查询</span>
      </div>
      <div className="xy-tablebody">
        <div className="xy-analysis-controls">
          <input
            aria-label="看板名称"
            maxLength={120}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
          <span>已选 {draft.length}/24 张图</span>
          <button
            disabled={busy || !draft.length || !title.trim()}
            onClick={save}
          >
            保存看板
          </button>
          <button disabled={!draft.length} onClick={onClear}>
            清空选择
          </button>
        </div>
        {error && (
          <p role="alert" className="xy-error">
            {error}
          </p>
        )}
        <div className="xy-board-list">
          {boards.map((b) => (
            <button key={b.id} onClick={() => setSelected(b)}>
              {b.title} · {b.config.widgets.length} 图
            </button>
          ))}
        </div>
        {selected && (
          <>
            <h3>{selected.title}</h3>
            <button disabled={busy} onClick={() => remove(selected.id)}>
              删除此看板
            </button>
            {selected.config.widgets.map((w, i) => (
              <AnalysisPanel
                key={`${selected.id}-${i}`}
                tenant={tenant}
                sheet={w.sheet}
                initial={w}
              />
            ))}
          </>
        )}
        {!boards.length && (
          <p className="xy-analysis-caption">
            在任一专题的“图表分析”中选择指标，再点“加入看板”。保存仅包含配置，不复制原始数据。
          </p>
        )}
      </div>
    </section>
  );
}
