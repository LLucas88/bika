"use client";
import { useEffect, useRef, useState } from "react";
import { useCollected } from "../_bika/use-collected";
import Image from "next/image";
import { screenFormat as format, screenGMV } from "../_bika/screen-format";
import {
  Chart,
  Empty,
  Status,
  useResource,
  Presentation,
  SourceNote,
} from "../_bika/shared";
import "../_bika/design.css";
const memberMetrics = [
  ["新会员当月下单ARPU", "新会员ARPU"],
  ["新会员当月下单净G", "新会员净G"],
  ["会员月累计净G", "会员累计净G"],
  ["老会员当月下单净G", "老会员净G"],
  ["老会员当月下单ARPU", "老会员ARPU"],
  ["会员当月下单ARPU", "会员ARPU"],
  ["会员净G占比", "会员净G占比"],
  ["入会人数", "入会人数"],
  ["会员活跃率", "会员活跃率"],
  ["会员当月下单频次", "会员频次"],
];
function Surface({ name }: { name: string }) {
  return (
    <img
      className="bk-screen-surface"
      src={`/figma/bi-v2/screen-${name}.svg`}
      alt=""
      aria-hidden="true"
    />
  );
}
export default function Screen() {
  const viewport = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(1);
  const [mobile, setMobile] = useState(false);
  useEffect(() => {
    const node = viewport.current;
    if (!node) return;
    const update = () => {
      setMobile(node.clientWidth < 700);
      setScale(node.clientWidth / 1806);
    };
    const observer = new ResizeObserver(update);
    observer.observe(node);
    update();
    return () => observer.disconnect();
  }, []);
  const [period, setPeriod] = useState(""),
    [refresh, setRefresh] = useState(0),
    [trust, setTrust] = useState(1),
    [regionMetric, setRegionMetric] = useState("用户下单净G"),
    [activity, setActivity] = useState("gifts"),
    [ad, setAd] = useState("基础效果"),
    [fullError, setFullError] = useState("");
  const collected = useCollected(refresh);
  const tenant = collected.tenant;
  const result = useResource<Presentation>(
    collected.root
      ? `${collected.root}/presentation${period ? "?period=" + encodeURIComponent(period) : ""}`
      : "",
    refresh,
  );
  const state = {
      ...result,
      error: collected.error || result.error,
      loading: collected.loading || result.loading,
    },
    d = state.data;
  const regions = [...(d?.regions || [])]
    .filter((x) => x[regionMetric] != null)
    .sort((a, b) => Number(b[regionMetric]) - Number(a[regionMetric]))
    .slice(0, 4);
  const activities = d?.activities[activity] || [];
  const shares = d?.trust || [];
  const total = shares.reduce((sum, p) => sum + (Number(p.value) || 0), 0);
  const donut =
    shares.every((p) => p.value !== null && Number(p.value) >= 0) &&
    Math.abs(total - 1) < 0.0001;
  const val = (key: string) => format(d?.overview[key]?.value);
  const full = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else await document.documentElement.requestFullscreen();
      setFullError("");
    } catch {
      setFullError("浏览器未允许全屏，可使用 F11");
    }
  };
  return (
    <div
      className="bk-screen-viewport"
      ref={viewport}
      style={{ height: mobile ? "auto" : 1289 * scale }}
    >
      <main
        className="bk-screen"
        style={{ transform: mobile ? "none" : `scale(${scale})` }}
      >
        <div className="bk-screen-tools">
          <a href={collected.link("business")}>‹ 品牌数据明细</a>
          <span>隔离测试快照</span>
        </div>
        <Status error={state.error || fullError} loading={state.loading} />
        {!tenant && (
          <div className="bk-error">请从已授权品牌数据明细进入大屏。</div>
        )}
        <div className="bk-screen-grid">
          <div className="bk-screen-left">
            <section className="bk-glass bk-trust">
              <div className="bk-screen-tabs">
                <button aria-pressed={trust === 1} onClick={() => setTrust(1)}>
                  Trust 1.0
                </button>
                <button aria-pressed={trust === 2} onClick={() => setTrust(2)}>
                  Trust 2.0
                </button>
              </div>
              {trust === 2 ? (
                <Empty>当前快照未提供可确认的 TRUST 2.0 人群占比</Empty>
              ) : shares.length ? (
                <div className="bk-trust-content">
                  <Chart
                    title="TRUST 1.0 人群资产占比"
                    kind={donut ? "donut" : "bar"}
                    labels={shares.map((p) => p.label)}
                    values={shares.map((p) => p.value)}
                    formatValue={(v) =>
                      format(v == null ? null : String(v), true)
                    }
                    dark
                  />
                  <ul>
                    {shares.map((p, i) => (
                      <li key={p.label}>
                        <i
                          style={{
                            background: [
                              "#38b5f6",
                              "#f6de68",
                              "#75dfbf",
                              "#b88ce8",
                              "#85a4ff",
                            ][i % 5],
                          }}
                        />
                        {p.label}
                        <b>{format(p.value, true)}</b>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : (
                <Empty>本月尚无人群资产记录</Empty>
              )}
              <small className="bk-screen-source">
                来源：TRUST1.0 人群资产占比 · {d?.trust_date || "—"}
              </small>
            </section>
            <section className="bk-glass bk-funnel">
              <h2>
                流量转化 <span title="仅展示来源原值，不推导转化率">ⓘ</span>
              </h2>
              <div className="bk-funnel-legend">
                <span>● 来源流量</span>
                <span>● 转化字段</span>
              </div>
              <div
                className="bk-funnel-shape"
                role="img"
                aria-label="流量漏斗，未提供广告和自然流量拆分，不展示拆分比例"
              >
                <img
                  className="bk-funnel-connectors"
                  src="/figma/bi-v2/screen-imgConversionGuideConnectors.svg"
                  alt=""
                />
                <div
                  className="bk-funnel-layer layer-1"
                  title={`日店均曝光PV：${val("日店均曝光PV")}`}
                >
                  <img src="/figma/bi-v2/screen-imgFunnelStage1.svg" alt="" />
                </div>
                <div
                  className="bk-funnel-layer layer-2"
                  title={`日店均点击PV：${val("日店均点击PV")}`}
                >
                  <img src="/figma/bi-v2/screen-imgFunnelStage2.svg" alt="" />
                </div>
                {[
                  ["imgVector12", "imgVector13", "商品点击"],
                  ["imgVector14", "imgVector15", "创建订单"],
                  ["imgVector16", "imgVector17", "成交"],
                ].map(([a, b, label], i) => (
                  <div key={a} className={`bk-funnel-layer layer-${i + 3}`}>
                    <img src={`/figma/bi-v2/screen-${a}.svg`} alt="" />
                    <img src={`/figma/bi-v2/screen-${b}.svg`} alt="" />
                    <span>{label}</span>
                  </div>
                ))}
              </div>
              <div className="bk-funnel-rates">
                <span>
                  p1（源字段）<b>{format(d?.overview.p1?.value, true)}</b>
                </span>
                <span>
                  p2（源字段）<b>{format(d?.overview.p2?.value, true)}</b>
                </span>
              </div>
            </section>
            <section className="bk-glass bk-regions">
              <div className="bk-screen-tabs">
                {[
                  ["用户下单净G", "地区成交"],
                  ["用户下单笔数", "地区订单"],
                ].map(([k, label]) => (
                  <button
                    key={k}
                    aria-pressed={regionMetric === k}
                    onClick={() => setRegionMetric(k)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <h3>
                地区 <small>TOP 4 · 来源原值</small>
              </h3>
              <div className="bk-region-bars" aria-label="地区排行">
                {regions.map((r, i) => (
                  <div key={i}>
                    <b>{r["城市"] || "源空值"}</b>
                    <div className="bk-region-track">
                      <span
                        style={{
                          width: `${(Math.max(0, Number(r[regionMetric])) / Math.max(1, ...regions.map((x) => Number(x[regionMetric]) || 0))) * 100}%`,
                        }}
                      />
                      <strong>{format(r[regionMetric])}</strong>
                    </div>
                  </div>
                ))}
                {!regions.length && <Empty />}
              </div>
              <small className="bk-screen-source">
                来源：品牌X城市CRM · {d?.period || "—"}
              </small>
            </section>
          </div>
          <div className="bk-screen-center">
            <header className="bk-screen-title">
              <div>
                <img
                  className="bk-screen-partner"
                  src="/figma/bi-v2/screen-partner.svg"
                  alt="示例合作方"
                />
                <img
                  className="bk-screen-title-rule"
                  src="/figma/bi-v2/screen-imgAtlasBi.svg"
                  alt=""
                />
                <span className="bk-screen-mark">
                  <Image
                    src="/figma/bi/bigscreen-imgBika1.png"
                    alt="bika"
                    width={156}
                    height={53}
                    sizes="156px"
                    loading="eager"
                  />
                </span>
                <h1>智能组织平台</h1>
              </div>
              <div className="bk-screen-filters">
                <label>
                  时间周期：{" "}
                  <select
                    aria-label="大屏月份"
                    value={period || d?.period || ""}
                    onChange={(e) => setPeriod(e.target.value)}
                  >
                    {d?.periods.map((p) => (
                      <option key={p}>{p}</option>
                    ))}
                  </select>
                </label>
                <button className="bk-fullscreen-button" onClick={full}>
                  <Surface name="imgGroup2" />
                  <img src="/figma/bi-v2/screen-imgGroup3.svg" alt="" />
                  全屏
                </button>
                <a className="bk-screen-more" href={collected.link("business")}>
                  <Surface name="imgGroup4" />
                  <img src="/figma/bi-v2/screen-imgGroup5.svg" alt="" />
                  查看更多
                </a>
                <select
                  aria-label="大屏品牌"
                  value={collected.selected?.brand_id || ""}
                  onChange={(e) => {
                    collected.select(e.target.value);
                    setPeriod("");
                  }}
                >
                  {collected.brands.map((b) => (
                    <option key={b.brand_id} value={b.brand_id}>
                      {b.name}
                    </option>
                  ))}
                </select>
              </div>
            </header>
            <section className="bk-screen-kpis">
              <Surface name="imgGroup" />
              <Surface name="imgGroup1" />
              <div className="bk-screen-primary">
                <article>
                  <span>日店均净G</span>
                  <strong>{val("日店均净G")}</strong>
                  <small>环比 —</small>
                </article>
                <article className="bk-main-kpi">
                  <span>当月累计净GMV</span>
                  <strong>
                    {screenGMV(d?.overview["当月累计净GMV"]?.value)}
                  </strong>
                  <small>
                    {d?.brand || "—"} · {d?.period || "—"}
                  </small>
                </article>
                <article>
                  <span>日均订单数</span>
                  <strong>{val("日均订单数")}</strong>
                  <small>环比 —</small>
                </article>
              </div>
              <div className="bk-member-kpis">
                {memberMetrics.map(([key, label]) => (
                  <article key={key}>
                    <span title={key}>{label}</span>
                    <strong>
                      {format(d?.members[key]?.value, /占比|活跃率/.test(key))}
                    </strong>
                    <small title={d?.members[key]?.source || "CRM-品牌月维度"}>
                      {d?.members[key]?.value == null
                        ? d?.members[key]?.reason ||
                          d?.member_status?.reason ||
                          "源字段未提供"
                        : `${d?.members[key]?.period || d?.period || "—"} · 原表值`}
                    </small>
                  </article>
                ))}
              </div>
              <small className="bk-screen-source">
                经营与 CRM 各自取原表同月记录，不混加不同粒度。
              </small>
            </section>
            <section className="bk-glass bk-activities">
              <div className="bk-screen-tabs">
                {[
                  ["gifts", "开卡礼"],
                  ["dishes", "会员特价菜"],
                  ["day", "会员日"],
                  ["level", "会员等级"],
                ].map(([id, title]) => (
                  <button
                    key={id}
                    onClick={() => setActivity(id)}
                    aria-pressed={activity === id}
                  >
                    {title}
                  </button>
                ))}
              </div>
              <div className="bk-table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>活动名称 / 周期 / 类型</th>
                      <th>优惠效果</th>
                      <th>带动净G</th>
                      <th>{activity === "dishes" ? "订单数" : "核券数"}</th>
                      <th>源 ROI</th>
                    </tr>
                  </thead>
                  <tbody>
                    {activities.map((r, i) => (
                      <tr key={i}>
                        <td>
                          <img
                            className="bk-coupon"
                            src="/figma/bi-v2/screen-img.svg"
                            alt=""
                          />
                          {r["券名称"] || r["菜品名"] || "—"}
                          <small>
                            {r["统计月份"] || r["月份"] || "—"} /{" "}
                            {r["券类型"] || r["活动类型"] || "—"}
                          </small>
                        </td>
                        <td>
                          <small>
                            {activity === "dishes" ? "优惠金额" : "发券数"}：
                            {format(
                              r[activity === "dishes" ? "优惠金额" : "发券数"],
                            )}
                          </small>
                          <small>
                            {activity === "dishes" ? "核销门店数" : "核券数"}：
                            {format(
                              r[
                                activity === "dishes" ? "核销门店数" : "核券数"
                              ],
                            )}
                          </small>
                        </td>
                        <td>
                          {format(
                            r[activity === "dishes" ? "核销净G" : "带动净G"],
                          )}
                        </td>
                        <td>
                          {format(
                            r[activity === "dishes" ? "订单数" : "核券数"],
                          )}
                        </td>
                        <td>{format(r["券ROI"])}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {!activities.length && (
                <Empty>
                  {activity === "day" || activity === "level"
                    ? "当前快照未提供该活动效果表"
                    : "本月暂无活动记录"}
                </Empty>
              )}
              <small className="bk-screen-source">
                最多展示 100 条原始活动记录；未提供字段显示 —
              </small>
            </section>
          </div>
          <div className="bk-screen-right">
            <section className="bk-glass bk-advertising">
              <div className="bk-screen-tabs">
                {["基础效果", "成交转化", "人气互动", "付费占比"].map((x) => (
                  <button
                    key={x}
                    aria-pressed={ad === x}
                    onClick={() => setAd(x)}
                  >
                    {x}
                  </button>
                ))}
              </div>
              <div className="bk-ad-kpis">
                {["广告ROI", "广告成单率", "广告点击率"].map((k) => (
                  <div key={k}>
                    <small>● {k}</small>
                    <strong>—</strong>
                  </div>
                ))}
              </div>
              <div className="bk-ad-plot">
                <div className="bk-ad-grid" aria-hidden="true">
                  {["—", "—", "—", "—", "0"].map((v, i) => (
                    <span key={i}>{v}</span>
                  ))}
                </div>
                <Empty>广告数据源尚未接入</Empty>
              </div>
              <p className="bk-hint">{ad} · 待来源字段与指标口径确认后展示</p>
            </section>
            <section
              className="bk-glass bk-reserved bk-reserved-middle"
              aria-label="预留图表区域一"
            />
            <section
              className="bk-glass bk-reserved bk-reserved-bottom"
              aria-label="预留图表区域二"
            ></section>
          </div>
        </div>
        <span>
          采集于{" "}
          {collected.data?.captured_at
            ? new Date(collected.data.captured_at).toLocaleString("zh-CN")
            : "—"}
        </span>
        <SourceNote />
      </main>
    </div>
  );
}
