"use client";
import { useEffect, useRef, useState } from "react";
import * as echarts from "echarts/core";
import type { EChartsOption } from "echarts";
import { BarChart, LineChart, PieChart } from "echarts/charts";
import { GridComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import { reportError } from "../account-menu";
import type { components } from "../../../../../../packages/contracts/collected-api";

echarts.use([
  BarChart,
  LineChart,
  PieChart,
  GridComponent,
  TooltipComponent,
  CanvasRenderer,
]);

export type Presentation = components["schemas"]["PresentationView"];
export type Entry = {
  sheet_index: number;
  name: string;
  status: string;
  rows: number | null;
  tab_name?: string | null;
  table_title?: string | null;
};
export type Field = { index: number; label: string; kind: string };
export type Row = {
  row_number: number;
  cells: { value: string | null; type: string; display?: string | null }[];
};
export type Sheet = {
  name: string;
  status: string;
  headers: (string | null)[];
  rows: Row[];
  total_rows: number;
  merges: string[];
};
export function useTenant() {
  const [tenant, setTenant] = useState("");
  useEffect(() => {
    const selected = new URLSearchParams(location.search).get("tenant");
    if (selected) {
      setTenant(selected);
      return;
    }
    const ctl = new AbortController();
    fetch("/api/v1/reports/workspaces", {
      signal: ctl.signal,
      cache: "no-store",
    })
      .then(async (response) => (response.ok ? response.json() : []))
      .then((workspaces: { id: string }[]) => {
        if (ctl.signal.aborted || !workspaces.length) return;
        const url = new URL(location.href);
        url.searchParams.set("tenant", workspaces[0].id);
        history.replaceState(null, "", url);
        setTenant(workspaces[0].id);
      })
      .catch(() => {
        /* Login and explicit tenant errors are handled by the page. */
      });
    return () => ctl.abort();
  }, []);
  return tenant;
}
export function useResource<T>(url: string, refresh = 0) {
  const key = url + "|" + refresh;
  const [state, setState] = useState<{
    key: string;
    data: T | null;
    error: string;
    loading: boolean;
  }>({ key: "", data: null, error: "", loading: true });
  useEffect(() => {
    if (!url) return;
    const ctl = new AbortController();
    setState({ key, data: null, error: "", loading: true });
    fetch(url, { signal: ctl.signal, cache: "no-store" })
      .then(async (r) => {
        if (!r.ok) throw Error(await reportError(r));
        return r.json() as Promise<T>;
      })
      .then((data) => {
        if (!ctl.signal.aborted)
          setState({ key, data, error: "", loading: false });
      })
      .catch((e) => {
        if (!ctl.signal.aborted)
          setState({ key, data: null, error: e.message, loading: false });
      });
    return () => ctl.abort();
  }, [url, key]);
  return state.key === key ? state : { data: null, error: "", loading: !!url };
}
export function usePresentation(
  tenant: string,
  brand: string,
  period: string,
  refresh = 0,
) {
  const q = new URLSearchParams();
  if (brand) q.set("brand", brand);
  if (period) q.set("period", period);
  return useResource<Presentation>(
    tenant
      ? `/api/v1/reports/${encodeURIComponent(tenant)}/presentation?${q}`
      : "",
    refresh,
  );
}
export const href = (page: string, tenant: string) =>
  `/reports/${page}?tenant=${encodeURIComponent(tenant)}`;
export function format(value: unknown, percent = false): string {
  if (value === null || value === undefined || value === "") return "—";
  const s = String(value);
  if (!/^[-+]?\d+(\.\d+)?$/.test(s)) return s;
  if (percent)
    return (
      (Number(s) * 100).toLocaleString("zh-CN", { maximumFractionDigits: 2 }) +
      "%"
    );
  // Retain source decimal text (no rounding of money or large identifiers).
  const [a, b] = s.split(".");
  return a.replace(/\B(?=(\d{3})+(?!\d))/g, ",") + (b ? "." + b : "");
}
export function Empty({
  children = "当前筛选下暂无来源记录",
}: {
  children?: React.ReactNode;
}) {
  return (
    <div className="bk-empty" role="status">
      <span>—</span>
      <p>{children}</p>
    </div>
  );
}
export function Status({
  error,
  loading,
}: {
  error: string;
  loading: boolean;
}) {
  return error ? (
    <div role="alert" className="bk-error">
      {error}
    </div>
  ) : loading ? (
    <div role="status" className="bk-loading">
      正在读取授权数据…
    </div>
  ) : null;
}
export function SourceNote() {
  return (
    <p className="bk-source-note">
      隔离测试快照 · 按原表口径展示，缺失不补零 · 对比结果以周期与来源校验为准
    </p>
  );
}
export function Chart({
  labels,
  values,
  kind = "line",
  dark = false,
  title,
  formatValue,
}: {
  labels: string[];
  values: (string | null)[];
  kind?: "line" | "bar" | "donut";
  dark?: boolean;
  title: string;
  formatValue?: (value: unknown) => string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!ref.current || !values.some((v) => v !== null)) return;
    let chart: echarts.ECharts | undefined;
    const ink = dark ? "#dae5fa" : "#8a9099";
    const palette = [
      "#38b5f6",
      "#f6de68",
      "#75dfbf",
      "#b88ce8",
      "#85a4ff",
      "#fc9b8c",
    ];
    const option: EChartsOption = {
      animation: false,
      textStyle: { fontFamily: "Bika Noto, Microsoft YaHei, sans-serif" },
      color: kind === "donut" ? palette : [dark ? "#38b5f6" : "#0673ff"],
      aria: { enabled: true },
      tooltip: {
        trigger: kind === "donut" ? "item" : "axis",
        renderMode: "richText",
        valueFormatter: (v: unknown) =>
          formatValue ? formatValue(v) : format(v),
      },
      grid: {
        left: kind === "bar" ? 75 : 60,
        right: 18,
        top: kind === "line" ? 60 : 28,
        bottom: 40,
      },
      ...(kind !== "donut"
        ? {
            xAxis:
              kind === "bar"
                ? {
                    type: "value",
                    axisLabel: { color: ink },
                    splitLine: {
                      lineStyle: { color: dark ? "#ffffff12" : "#eceef1" },
                    },
                  }
                : {
                    type: "category",
                    data: labels,
                    boundaryGap: false,
                    axisLabel: { color: ink, hideOverlap: true, fontSize: 14 },
                    axisLine: {
                      lineStyle: { color: dark ? "#ffffff20" : "#eee" },
                    },
                  },
            yAxis:
              kind === "bar"
                ? {
                    type: "category",
                    data: labels,
                    inverse: true,
                    axisLabel: { color: ink, width: 65, overflow: "truncate" },
                    axisLine: { show: false },
                    axisTick: { show: false },
                  }
                : {
                    type: "value",
                    splitNumber: 4,
                    axisLabel: { color: ink, fontSize: 14 },
                    splitLine: {
                      lineStyle: { color: dark ? "#ffffff12" : "#eceef1" },
                    },
                  },
          }
        : {}),
      series: [
        kind === "donut"
          ? {
              type: "pie",
              radius: ["85%", "100%"],
              center: ["50%", "50%"],
              label: { show: false },
              data: labels.map((name, i) => ({
                name,
                value: values[i] === null ? undefined : Number(values[i]),
              })),
            }
          : {
              type: kind,
              smooth: kind === "line",
              connectNulls: false,
              symbolSize: 5,
              symbol: "emptyCircle",
              barMaxWidth: 14,
              itemStyle: { borderRadius: kind === "bar" ? 8 : 0 },
              data: values.map((v) => (v === null ? null : Number(v))),
            },
      ],
    };
    const render = () => {
      const node = ref.current;
      if (!node || node.clientWidth === 0 || node.clientHeight === 0) return;
      if (!chart) {
        chart = echarts.init(node);
        chart.setOption(option);
      } else chart.resize();
    };
    const ob = new ResizeObserver(render);
    ob.observe(ref.current);
    render();
    return () => {
      ob.disconnect();
      chart?.dispose();
    };
  }, [labels, values, kind, dark, formatValue]);
  return (
    <div
      className="bk-chart"
      role="img"
      aria-label={title}
      style={{ position: "relative" }}
    >
      <div ref={ref} style={{ position: "absolute", inset: 0 }} />
      {!values.some((v) => v !== null) && <Empty />}
    </div>
  );
}
