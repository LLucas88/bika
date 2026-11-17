"use client";

import { useEffect, useRef } from "react";
import * as echarts from "echarts";

export type Point = Record<string, string | number>;

export function MetricChart({
  rows,
  dimension,
  currencyAware = false,
}: {
  rows: Point[];
  dimension: string;
  currencyAware?: boolean;
}) {
  const element = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!element.current) return;
    const chart = echarts.init(element.current, undefined, {
      renderer: "canvas",
    });
    const dates = [...new Set(rows.map((row) => String(row[dimension] ?? "")))];
    const currencies = currencyAware
      ? [...new Set(rows.map((row) => String(row.currency ?? "未知币种")))]
      : [""];
    chart.setOption({
      animation: false,
      aria: { enabled: true, decal: { show: true } },
      grid: { left: 48, right: 18, top: 22, bottom: 42 },
      tooltip: { trigger: "axis" },
      legend: { show: currencies.length > 1, bottom: 0 },
      xAxis: {
        type: "category",
        data: dates,
        axisLabel: { color: "#66736d" },
        axisLine: { lineStyle: { color: "#d6ded8" } },
      },
      yAxis: {
        type: "value",
        min: 0,
        axisLabel: { color: "#66736d" },
        splitLine: { lineStyle: { color: "#e8ede9" } },
      },
      series: currencies.map((currency) => ({
        name: currency || "记录数",
        type: "line",
        smooth: 0.25,
        showSymbol: true,
        lineStyle: { width: 3 },
        itemStyle: { color: currencyAware ? "#168477" : "#bb623b" },
        data: dates.map(
          (date) =>
            rows.find(
              (row) =>
                String(row[dimension]) === date &&
                (!currency || row.currency === currency),
            )?.value ?? null,
        ),
      })),
    });
    const resize = () => chart.resize();
    const observer = new ResizeObserver(resize);
    observer.observe(element.current);
    return () => {
      observer.disconnect();
      chart.dispose();
    };
  }, [rows, dimension, currencyAware]);
  return (
    <div
      ref={element}
      role="img"
      aria-label={
        currencyAware
          ? "按日期及币种显示的源金额趋势"
          : "按日期显示的源记录数趋势"
      }
      className="h-72 w-full"
    />
  );
}
