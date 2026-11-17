"use client";
import { useEffect, useRef, useState } from "react";
import { Chart, Empty, format, Presentation, SourceNote } from "./shared";
const metrics = [
  "当月累计净GMV",
  "日均订单数",
  "日店均净G",
  "日均净客单价",
  "日均营业门店数",
  "日店均曝光PV",
  "p1",
  "p2",
];
type Change = NonNullable<
  Presentation["overview"][string]["comparisons"]
>[string];
function ChangeText({
  change,
  label = "",
}: {
  change?: Change;
  label?: string;
}) {
  return (
    <span
      className="bk-change"
      data-status={change?.status || "unavailable"}
      data-direction={
        change?.status === "available" &&
        change.value &&
        Number(change.value) !== 0
          ? change.value.startsWith("-")
            ? "down"
            : "up"
          : "neutral"
      }
      title={
        change?.reason ||
        `${change?.baseline_period || ""} · ${change?.version || ""}`
      }
    >
      {label}
      {change?.status === "available"
        ? change.display
        : change?.reason || "缺少对比数据"}
    </span>
  );
}
export function AnalysisDrawer({
  data,
  onClose,
  period = "",
  periods = [],
  onPeriodChange,
  error = "",
}: {
  data: Presentation | null;
  onClose: () => void;
  period?: string;
  periods?: string[];
  onPeriodChange?: (value: string) => void;
  error?: string;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [metric, setMetric] = useState(metrics[1]);
  const [ranking, setRanking] = useState(metrics[1]);
  useEffect(() => {
    const node = dialog.current;
    const focus = document.activeElement as HTMLElement | null;
    node?.showModal();
    const old = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.body.style.overflow = old;
      node?.close();
      focus?.focus();
    };
  }, []);
  const get = (key: string) =>
    data?.overview[key]?.display ??
    format(data?.overview[key]?.value, key === "p1" || key === "p2");
  const trends = data?.trends || [];
  const ranked = [...trends]
    .filter((p) => p.values[ranking] != null)
    .sort((a, b) => Number(b.values[ranking]) - Number(a.values[ranking]));
  return (
    <dialog
      ref={dialog}
      className="bk-drawer"
      aria-label="经营分析"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === dialog.current) onClose();
      }}
    >
      <div className="bk-drawer-body">
        <header className="bk-drawer-head">
          <h2>经营拆解</h2>
          <div>
            <span>
              {data?.brand} · {data?.period || "未选择月份"}
            </span>
            {onPeriodChange && (
              <select
                className="bk-analysis-month"
                aria-label="分析月份"
                value={period}
                onChange={(e) => onPeriodChange(e.target.value)}
                disabled={!data}
              >
                {(periods.length ? periods : [period])
                  .filter(Boolean)
                  .map((p) => (
                    <option key={p} value={p}>
                      {p.slice(0, 4)}年{p.slice(4)}月
                    </option>
                  ))}
              </select>
            )}
            <button onClick={onClose} aria-label="关闭经营分析">
              ×
            </button>
          </div>
        </header>
        {!data && (
          <p role={error ? "alert" : "status"}>
            {error || "正在读取当前月份…"}
          </p>
        )}
        <section className="bk-decomposition" aria-label="来源经营指标关系">
          <img
            className="bk-decomposition-connectors"
            src="/figma/bi-v2/drawer-connectors.svg"
            alt=""
          />
          <div className="bk-gmv">
            <span className="bk-growth" aria-hidden="true">
              <img src="/figma/bi-v2/drawer-growth.svg" alt="" />
            </span>
            <div>
              <b>日均净GMV</b>
              <strong>{get("日均净GMV")}</strong>
              <small>
                <ChangeText
                  label="年同比："
                  change={data?.overview["日均净GMV"]?.comparisons?.yoy}
                />
                <br />
                <ChangeText
                  label="月环比："
                  change={data?.overview["日均净GMV"]?.comparisons?.mom}
                />
              </small>
            </div>
          </div>
          <div className="bk-branches">
            <article>
              <h3>规模贡献</h3>
              <p>
                <span className="bk-step-icon">
                  <img src="/figma/bi/node-114-85-imgGroup2.svg" alt="" />
                </span>
                <span>
                  日均营业门店
                  <strong>
                    {get("日均营业门店数")} <small>家</small>
                  </strong>
                </span>
                <small>
                  <ChangeText
                    label="月环比："
                    change={data?.overview["日均营业门店数"]?.comparisons?.mom}
                  />
                </small>
              </p>
            </article>
            <article>
              <h3>效率贡献</h3>
              <p>
                <span className="bk-step-icon">
                  <img src="/figma/bi/node-114-108-imgGroup2.svg" alt="" />
                </span>
                <span>
                  日店均净G<strong>{get("日店均净G")}</strong>
                </span>
                <small>
                  <ChangeText
                    label="月环比："
                    change={data?.overview["日店均净G"]?.comparisons?.mom}
                  />
                </small>
              </p>
            </article>
          </div>
          <div className="bk-flow">
            <h3>单店经营效率拆解：曝光 · 点击 · 下单 · 客单价</h3>
            <div>
              {[
                ["日店均曝光PV", "imgGroup"],
                ["p1", "imgGroup1"],
                ["p2", "imgGroup2"],
                ["日店均订单数", "imgGroup3"],
                ["日均净客单价", "imgGroup4"],
              ].map(([name, icon], i) => (
                <div className="bk-flow-unit" key={name}>
                  <span className="bk-step-icon" aria-hidden="true">
                    <img src={`/figma/bi/node-114-136-${icon}.svg`} alt="" />
                  </span>
                  <div>
                    <b>
                      {name === "p1"
                        ? "p1（源字段）"
                        : name === "p2"
                          ? "p2（源字段）"
                          : name}
                    </b>
                    <strong>{get(name)}</strong>
                    <small>
                      <ChangeText
                        label="较上月："
                        change={data?.overview[name]?.comparisons?.mom}
                      />
                    </small>
                  </div>
                  {i < 4 && <span className="bk-flow-arrow">→</span>}
                </div>
              ))}
            </div>
          </div>
        </section>
        <h2 className="bk-section-title">
          经营指标 <small>{data?.period} · 来源原值</small>
        </h2>
        <div className="bk-metric-grid">
          {metrics.map((name) => (
            <button
              key={name}
              className={metric === name ? "selected" : ""}
              aria-pressed={metric === name}
              onClick={() => {
                setMetric(name);
                setRanking(name);
              }}
            >
              <span>{name}</span>
              <strong>{get(name)}</strong>
              <small>
                <ChangeText
                  label="月环比："
                  change={data?.overview[name]?.comparisons?.mom}
                />
                <br />
                <ChangeText
                  label="年同比："
                  change={data?.overview[name]?.comparisons?.yoy}
                />
              </small>
              <i aria-hidden="true">✓</i>
            </button>
          ))}
        </div>
        <section className="bk-analysis-card">
          <div className="bk-chart-head">
            <h2>趋势分析图</h2>
            <div className="bk-segment" aria-label="趋势指标">
              {metrics.map((x) => (
                <button
                  key={x}
                  aria-pressed={metric === x}
                  onClick={() => setMetric(x)}
                >
                  {x}
                </button>
              ))}
            </div>
          </div>
          <small className="bk-chart-period">
            {data?.period?.slice(0, 4)} 年 · 月粒度 · {metric}
          </small>
          <Chart
            title={`${metric}月度趋势`}
            labels={trends.map((x) => x.period)}
            values={trends.map((x) => x.values[metric] ?? null)}
            formatValue={(v) => format(v, metric === "p1" || metric === "p2")}
          />
        </section>
        <section className="bk-analysis-card">
          <div className="bk-chart-head">
            <h2>数据排行</h2>
            <div className="bk-segment" aria-label="排行指标">
              {metrics.map((x) => (
                <button
                  key={x}
                  aria-pressed={ranking === x}
                  onClick={() => setRanking(x)}
                >
                  {x}
                </button>
              ))}
            </div>
          </div>
          <p className="bk-hint bk-ranking-note">
            按所选品牌同年月份比较；未提供同口径竞对指标时不生成品牌排名。
          </p>
          <div className="bk-table-scroll">
            <table className="bk-ranking">
              <thead>
                <tr>
                  <th>排序</th>
                  <th>月份</th>
                  <th>{ranking}</th>
                  <th>月环比</th>
                  <th>年同比</th>
                </tr>
              </thead>
              <tbody>
                {ranked.map((r, i) => (
                  <tr key={r.period}>
                    <td className={i < 3 ? "bk-rank-hot" : ""}>{i + 1}</td>
                    <td>{r.period}</td>
                    <td>
                      {r.displays?.[ranking] ??
                        format(
                          r.values[ranking],
                          ranking === "p1" || ranking === "p2",
                        )}
                    </td>
                    <td>
                      <ChangeText change={r.comparisons?.[ranking]?.mom} />
                    </td>
                    <td>
                      <ChangeText change={r.comparisons?.[ranking]?.yoy} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!ranked.length && <Empty />}
        </section>
        <SourceNote />
      </div>
    </dialog>
  );
}
