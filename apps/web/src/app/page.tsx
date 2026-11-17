"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Button, Card } from "@bi/ui";
import { MetricChart, type Point } from "./metric-chart";

type Tenant = { id: string; slug: string; display_name: string };
type Brand = { id: string; brand_code: string; name: string };
type Store = { id: string; brand_id: string; store_code: string; name: string };
type Metric = {
  id: string;
  metric_key: string;
  label: string;
  unit: string;
  version: number;
  status: string;
};
type Widget = {
  id: string;
  metric_id: string;
  title: string;
  visualization: string;
  query: Query;
  display: Record<string, unknown>;
};
type Dashboard = {
  id: string;
  title: string;
  status: string;
  revision: number;
  is_favorite?: boolean;
  widgets: Widget[];
};
type Query = {
  date_from: string;
  date_to: string;
  dimensions?: string[];
  brand_ids?: string[];
  store_ids?: string[];
  currencies?: string[];
  order_by?: string;
  limit?: number;
};
type MetricResult = {
  metric_id: string;
  version: number;
  data_as_of: string | null;
  freshness: "healthy" | "stale" | "failed" | "unknown";
  data_status: "has_data" | "no_data";
  source_of_truth: { dataset_name?: string; entity_type?: string };
  rows: Point[];
};
type Screen =
  "overview" | "brands" | "stores" | "dashboards" | "data" | "members";

const nav: { id: Screen; number: string; label: string; hint: string }[] = [
  { id: "overview", number: "01", label: "经营总览", hint: "指标与趋势" },
  { id: "brands", number: "02", label: "品牌经营", hint: "品牌拆解" },
  { id: "stores", number: "03", label: "门店经营", hint: "门店排行" },
  { id: "dashboards", number: "04", label: "我的看板", hint: "保存与分享" },
  { id: "data", number: "05", label: "数据更新", hint: "同步状态" },
  { id: "members", number: "06", label: "企业与权限", hint: "成员访问" },
];

function utcDate(date: Date) {
  return date.toISOString().slice(0, 10);
}
function shiftDate(date: string, days: number) {
  const value = new Date(`${date}T00:00:00Z`);
  value.setUTCDate(value.getUTCDate() + days);
  return utcDate(value);
}
function num(value: unknown) {
  return typeof value === "number" ? value : Number(value ?? 0);
}

export default function Page() {
  const [csrf, setCsrf] = useState("");
  const [ready, setReady] = useState(false);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [tenantId, setTenantId] = useState("");
  const [brands, setBrands] = useState<Brand[]>([]);
  const [stores, setStores] = useState<Store[]>([]);
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [metricId, setMetricId] = useState("");
  const [dashboards, setDashboards] = useState<Dashboard[]>([]);
  const [selectedDashboard, setSelectedDashboard] = useState("");
  const [screen, setScreen] = useState<Screen>("overview");
  const [brandId, setBrandId] = useState("");
  const [storeId, setStoreId] = useState("");
  const [dateFrom, setDateFrom] = useState(() =>
    shiftDate(utcDate(new Date()), -7),
  );
  const [dateTo, setDateTo] = useState(() => utcDate(new Date()));
  const [current, setCurrent] = useState<MetricResult | null>(null);
  const [previous, setPrevious] = useState<MetricResult | null>(null);
  const [trend, setTrend] = useState<MetricResult | null>(null);
  const [ranking, setRanking] = useState<MetricResult | null>(null);
  const [sync, setSync] = useState<Record<string, unknown> | null>(null);
  const [members, setMembers] = useState<Record<string, unknown>[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [unauthenticated, setUnauthenticated] = useState(false);
  const [metricForbidden, setMetricForbidden] = useState(false);
  const [dashboardForbidden, setDashboardForbidden] = useState(false);
  const [queryForbidden, setQueryForbidden] = useState(false);

  const request = useCallback(
    async <T,>(path: string, method = "GET", body?: unknown): Promise<T> => {
      const response = await fetch(path, {
        method,
        credentials: "same-origin",
        cache: "no-store",
        headers: {
          "Content-Type": "application/json",
          ...(method === "GET" ? {} : { "X-CSRF-Token": csrf }),
        },
        ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      });
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        const code = payload?.detail?.code;
        throw Object.assign(new Error(code || `HTTP ${response.status}`), {
          status: response.status,
        });
      }
      if (response.status === 204) return undefined as T;
      return response.json();
    },
    [csrf],
  );

  useEffect(() => {
    let live = true;
    Promise.all([
      fetch("/auth/context", { cache: "no-store" }),
      fetch("/auth/session", { cache: "no-store" }),
      fetch("/api/v1/me/tenants", { cache: "no-store" }),
    ])
      .then(async ([contextResponse, sessionResponse, tenantResponse]) => {
        const context = await contextResponse.json();
        if (context.application === "platform") {
          window.location.replace("/platform");
          return;
        }
        if (tenantResponse.status === 401 || sessionResponse.status === 401) {
          if (live) setUnauthenticated(true);
          return;
        }
        if (!sessionResponse.ok || !tenantResponse.ok)
          throw new Error("无法验证当前登录状态");
        const [session, values] = await Promise.all([
          sessionResponse.json(),
          tenantResponse.json() as Promise<Tenant[]>,
        ]);
        if (!live) return;
        setCsrf(session.csrf);
        setTenants(values);
        setReady(true);
        if (values[0]) setTenantId(values[0].id);
      })
      .catch((e) => {
        if (live) setError((e as Error).message);
      });
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    if (!tenantId || !csrf) return;
    let live = true;
    setBusy(true);
    setError("");
    setCurrent(null);
    setPrevious(null);
    setTrend(null);
    setRanking(null);
    async function loadWorkspace() {
      try {
        await request(`/api/v1/tenants/${tenantId}/workspace`, "POST");
        const base = `/api/v1/tenants/${tenantId}`;
        const settled = await Promise.allSettled([
          request<Brand[]>(`${base}/brands`),
          request<Store[]>(`${base}/stores`),
          request<Metric[]>(`${base}/metrics`),
          request<Dashboard[]>(`${base}/dashboards`),
          request<Record<string, unknown>>(`${base}/sync-status`),
          request<Record<string, unknown>[]>(`${base}/members`),
        ]);
        if (!live) return;
        const [
          brandData,
          storeData,
          metricData,
          dashboardData,
          syncData,
          memberData,
        ] = settled;
        if (brandData.status === "fulfilled") setBrands(brandData.value);
        else setBrands([]);
        if (storeData.status === "fulfilled") setStores(storeData.value);
        else setStores([]);
        if (metricData.status === "fulfilled") {
          setMetricForbidden(false);
          setMetrics(metricData.value);
          setMetricId((old) =>
            metricData.value.some((x) => x.id === old)
              ? old
              : metricData.value[0]?.id || "",
          );
        } else setMetrics([]);
        if (dashboardData.status === "fulfilled") {
          setDashboardForbidden(false);
          setDashboards(dashboardData.value);
          setSelectedDashboard(
            dashboardData.value.find((x) => x.status === "published")?.id || "",
          );
        } else {
          setDashboards([]);
          setDashboardForbidden(
            (dashboardData.reason as { status?: number }).status === 403,
          );
        }
        if (metricData.status === "rejected")
          setMetricForbidden(
            (metricData.reason as { status?: number }).status === 403,
          );
        setSync(syncData.status === "fulfilled" ? syncData.value : null);
        setMembers(memberData.status === "fulfilled" ? memberData.value : []);
        if (settled.every((x) => x.status === "rejected"))
          throw new Error("当前账号没有此工作区的可用权限");
      } catch (e) {
        if (live) {
          setError((e as Error).message);
          if ((e as { status?: number }).status === 401)
            setUnauthenticated(true);
        }
      } finally {
        if (live) setBusy(false);
      }
    }
    void loadWorkspace();
    return () => {
      live = false;
    };
  }, [tenantId, csrf, request]);

  const metric = metrics.find((item) => item.id === metricId);
  const selectedDashboardData = dashboards.find(
    (item) => item.id === selectedDashboard,
  );
  const activeWidget = selectedDashboardData?.widgets[0];
  const effectiveMetricId =
    screen === "dashboards" && activeWidget ? activeWidget.metric_id : metricId;
  const effectiveMetric = metrics.find((item) => item.id === effectiveMetricId);
  const queryDimension =
    screen === "brands"
      ? "brand_id"
      : screen === "stores"
        ? "store_id"
        : "business_date";
  const filters = useMemo(
    () => ({
      ...((
        brandId
          ? [brandId]
          : screen === "dashboards"
            ? activeWidget?.query.brand_ids
            : undefined
      )
        ? { brand_ids: brandId ? [brandId] : activeWidget?.query.brand_ids }
        : {}),
      ...((
        storeId
          ? [storeId]
          : screen === "dashboards"
            ? activeWidget?.query.store_ids
            : undefined
      )
        ? { store_ids: storeId ? [storeId] : activeWidget?.query.store_ids }
        : {}),
    }),
    [brandId, storeId, screen, activeWidget?.query],
  );

  useEffect(() => {
    if (screen !== "dashboards" || !activeWidget) return;
    if (activeWidget.query.date_from) setDateFrom(activeWidget.query.date_from);
    if (activeWidget.query.date_to) setDateTo(activeWidget.query.date_to);
  }, [screen, selectedDashboard, activeWidget]);

  useEffect(() => {
    const queryFrom = dateFrom;
    const queryTo = dateTo;
    if (!tenantId || !csrf || !effectiveMetricId || !queryFrom || !queryTo)
      return;
    if (
      queryTo <= queryFrom ||
      (new Date(`${queryTo}T00:00:00Z`).getTime() -
        new Date(`${queryFrom}T00:00:00Z`).getTime()) /
        86400000 >
        93
    ) {
      setError("日期范围必须是左闭右开且不超过 93 天");
      return;
    }
    let live = true;
    setBusy(true);
    setError("");
    setQueryForbidden(false);
    setCurrent(null);
    setPrevious(null);
    setTrend(null);
    setRanking(null);
    const base = `/api/v1/tenants/${tenantId}/metrics/${effectiveMetricId}/query`;
    const previousDays =
      (new Date(`${queryTo}T00:00:00Z`).getTime() -
        new Date(`${queryFrom}T00:00:00Z`).getTime()) /
      86400000;
    const common = { ...filters, date_from: queryFrom, date_to: queryTo };
    const isAmount = effectiveMetric?.metric_key === "source.net_amount_sum";
    const dimensions = isAmount ? ["currency"] : [];
    const storedDimensions =
      screen === "dashboards" ? activeWidget?.query.dimensions : undefined;
    const trendDimensions = storedDimensions?.includes("business_date")
      ? storedDimensions
      : isAmount
        ? ["business_date", "currency"]
        : ["business_date"];
    const compare = {
      ...filters,
      date_from: shiftDate(queryFrom, -previousDays),
      date_to: queryFrom,
    };
    Promise.all([
      request<MetricResult>(base, "POST", { ...common, dimensions }),
      request<MetricResult>(base, "POST", { ...compare, dimensions }),
      request<MetricResult>(base, "POST", {
        ...common,
        dimensions: trendDimensions,
        limit: 1000,
      }),
      request<MetricResult>(base, "POST", {
        ...common,
        dimensions: isAmount ? [queryDimension, "currency"] : [queryDimension],
        order_by: "value_desc",
        limit: 10,
      }),
    ])
      .then(([now, prior, series, rank]) => {
        if (!live) return;
        setCurrent(now);
        setPrevious(prior);
        setTrend(series);
        setRanking(rank);
      })
      .catch((e) => {
        if (live) {
          setError((e as Error).message);
          setQueryForbidden((e as { status?: number }).status === 403);
          setCurrent(null);
        }
      })
      .finally(() => {
        if (live) setBusy(false);
      });
    return () => {
      live = false;
    };
  }, [
    tenantId,
    csrf,
    effectiveMetricId,
    effectiveMetric?.metric_key,
    dateFrom,
    dateTo,
    filters,
    queryDimension,
    request,
    screen,
    activeWidget?.query,
  ]);

  async function saveDashboard() {
    if (!metric) return;
    setError("");
    setNotice("");
    const query = {
      date_from: dateFrom,
      date_to: dateTo,
      dimensions:
        metric.metric_key === "source.net_amount_sum"
          ? ["business_date", "currency"]
          : ["business_date"],
      ...filters,
    };
    try {
      const path = `/api/v1/tenants/${tenantId}/dashboards`;
      const created = await request<Dashboard>(path, "POST", {
        title: `${metric.label} · ${dateFrom}`,
        layout: { columns: 12 },
        widgets: [
          {
            metric_id: metric.id,
            visualization: "line",
            title: metric.label,
            query,
            display: { unit: metric.unit },
          },
        ],
      });
      setDashboards((items) => [created, ...items]);
      setSelectedDashboard(created.id);
      setScreen("dashboards");
      setNotice("看板草稿已保存。发布需要 dashboard.publish 权限。");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function publishDashboard() {
    if (!selectedDashboard) return;
    try {
      const updated = await request<Dashboard>(
        `/api/v1/tenants/${tenantId}/dashboards/${selectedDashboard}/publish`,
        "POST",
      );
      setDashboards((items) =>
        items.map((item) => (item.id === updated.id ? updated : item)),
      );
      setNotice("看板已发布");
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function toggleFavorite() {
    if (!selectedDashboardData) return;
    try {
      await request(
        `/api/v1/tenants/${tenantId}/dashboards/${selectedDashboardData.id}/favorite`,
        selectedDashboardData.is_favorite ? "DELETE" : "POST",
      );
      setDashboards((items) =>
        items.map((item) =>
          item.id === selectedDashboardData.id
            ? { ...item, is_favorite: !selectedDashboardData.is_favorite }
            : item,
        ),
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function exportDashboard(format: "csv" | "xlsx") {
    if (!selectedDashboard) return;
    try {
      const job = await request<{ id: string }>(
        `/api/v1/tenants/${tenantId}/exports`,
        "POST",
        { dashboard_id: selectedDashboard, format },
      );
      setNotice(`导出任务已提交：${job.id}。任务完成后可在此页下载。`);
      for (let attempt = 0; attempt < 30; attempt += 1) {
        await new Promise((resolve) => setTimeout(resolve, 1000));
        const status = await request<{ status: string }>(
          `/api/v1/tenants/${tenantId}/exports/${job.id}`,
        );
        if (status.status === "failed")
          throw new Error("导出任务失败，请检查同步状态后重试");
        if (status.status !== "succeeded") continue;
        const response = await fetch(
          `/api/v1/tenants/${tenantId}/exports/${job.id}/download`,
          { credentials: "same-origin", cache: "no-store" },
        );
        if (!response.ok)
          throw new Error(`下载被拒绝：HTTP ${response.status}`);
        const url = URL.createObjectURL(await response.blob());
        const link = document.createElement("a");
        link.href = url;
        link.download = `bi-export.${format}`;
        link.click();
        URL.revokeObjectURL(url);
        setNotice(`导出已完成并下载：${job.id}`);
        return;
      }
      setNotice(`导出仍在队列中，可稍后重试下载：${job.id}`);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const rankingLabel = (row: Point) => {
    const id = String(row[queryDimension] ?? "");
    return queryDimension === "store_id"
      ? stores.find((item) => item.id === id)?.name || id.slice(0, 8)
      : queryDimension === "brand_id"
        ? brands.find((item) => item.id === id)?.name || id.slice(0, 8)
        : id;
  };
  const asOf = current?.data_as_of
    ? new Date(current.data_as_of).toLocaleString("zh-CN", { hour12: false })
    : "暂无成功同步水位";
  const valueDisplay = (result: MetricResult | null) =>
    result?.data_status === "has_data"
      ? result.rows
          .map(
            (row) =>
              `${new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(num(row.value))}${row.currency ? ` ${row.currency}` : ""}`,
          )
          .join(" / ")
      : "—";
  const freshnessLabel =
    current?.freshness === "healthy"
      ? "数据正常"
      : current?.freshness === "stale"
        ? "数据延迟"
        : current?.freshness === "failed"
          ? "同步失败"
          : "数据状态未知";

  if (unauthenticated)
    return (
      <main className="login-panel">
        <span className="eyebrow">ATLAS BI · WORKSPACE</span>
        <h1>登录企业工作台</h1>
        <p>通过组织身份提供方验证后，查看你获权的品牌、门店与指标。</p>
        <a className="login-link" href="/access">
          前往身份登录 <span aria-hidden="true">↗</span>
        </a>
      </main>
    );

  return (
    <main className="app-shell">
      <aside className="sidebar">
        <a className="brand-lockup" href="/" aria-label="Atlas BI 首页">
          <span className="brand-mark">A</span>
          <span>
            <strong>Atlas</strong>
            <small>BUSINESS INTELLIGENCE</small>
          </span>
        </a>
        <div className="side-caption">工作台</div>
        <nav aria-label="工作台导航" className="side-nav">
          {nav.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setScreen(item.id)}
              aria-current={screen === item.id ? "page" : undefined}
              className={`nav-item ${screen === item.id ? "active" : ""}`}
            >
              <span className="nav-number">{item.number}</span>
              <span>
                <strong>{item.label}</strong>
                <small>{item.hint}</small>
              </span>
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <span className="online-dot" />
          数据服务已连接<a href="/access">访问与成员管理 ↗</a>
        </div>
      </aside>

      <section className="workspace">
        <header className="topbar">
          <div className="crumb">
            工作台 <span>/</span>{" "}
            <strong>{nav.find((item) => item.id === screen)?.label}</strong>
          </div>
          <div className="top-actions">
            <label className="tenant-select">
              <span>当前组织</span>
              <select
                aria-label="选择组织"
                value={tenantId}
                onChange={(e) => setTenantId(e.target.value)}
              >
                {tenants.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.display_name}
                  </option>
                ))}
              </select>
            </label>
            <a className="avatar" href="/access" aria-label="账号和权限">
              BI
            </a>
          </div>
        </header>

        <div className="page-content">
          <div className="page-heading">
            <div>
              <span className="eyebrow">
                BUSINESS PULSE <span className="eyebrow-dot" />
              </span>
              <h1>
                {screen === "overview"
                  ? "经营总览"
                  : nav.find((item) => item.id === screen)?.label}
              </h1>
              <p>基于组织授权范围内的同步数据，口径由已发布指标统一提供。</p>
            </div>
            <div className="asof">
              <span
                className={`freshness-dot ${current?.freshness === "healthy" ? "good" : current?.freshness === "stale" || current?.freshness === "failed" ? "warn" : ""}`}
              />{" "}
              <span>{freshnessLabel}</span>
              <small>数据截至 {asOf}</small>
            </div>
          </div>

          <section className="filter-bar" aria-label="数据筛选条件">
            <label>
              <span>统计区间</span>
              <div className="date-range">
                <input
                  aria-label="起始日期，包含"
                  type="date"
                  value={dateFrom}
                  onChange={(e) => setDateFrom(e.target.value)}
                />
                <span>至</span>
                <input
                  aria-label="结束日期，不包含"
                  type="date"
                  value={dateTo}
                  onChange={(e) => setDateTo(e.target.value)}
                />
              </div>
            </label>
            <label>
              <span>品牌范围</span>
              <select
                aria-label="品牌筛选"
                value={brandId}
                onChange={(e) => {
                  setBrandId(e.target.value);
                  setStoreId("");
                }}
              >
                <option value="">全部获权品牌</option>
                {brands.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span>门店范围</span>
              <select
                aria-label="门店筛选"
                value={storeId}
                onChange={(e) => setStoreId(e.target.value)}
              >
                <option value="">全部获权门店</option>
                {stores
                  .filter((item) => !brandId || item.brand_id === brandId)
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
              </select>
            </label>
            {metrics.length > 0 && (
              <label>
                <span>指标口径</span>
                <select
                  aria-label="选择指标"
                  value={metricId}
                  onChange={(e) => setMetricId(e.target.value)}
                >
                  {metrics.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label} · v{item.version}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <span className="range-note">
              UTC · [起始日, 结束日) · 最长 93 天
            </span>
          </section>

          {error && (
            <div role="alert" className="notice error">
              <strong>当前请求未完成</strong>
              <span>{error}</span>
            </div>
          )}
          {notice && (
            <div role="status" className="notice">
              <span>{notice}</span>
              <button
                type="button"
                onClick={() => setNotice("")}
                aria-label="关闭提示"
              >
                ×
              </button>
            </div>
          )}

          {!ready || busy ? (
            <section className="loading-panel" role="status">
              <span className="loader" />
              正在读取授权数据与指标…
            </section>
          ) : null}

          {screen === "overview" ||
          screen === "brands" ||
          screen === "stores" ||
          screen === "dashboards" ? (
            <>
              {screen === "dashboards" && (
                <section className="dashboard-toolbar">
                  <label>
                    <span>我的看板</span>
                    <select
                      aria-label="选择我的看板"
                      value={selectedDashboard}
                      onChange={(e) => setSelectedDashboard(e.target.value)}
                    >
                      <option value="">选择已保存看板</option>
                      {dashboards.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.title}
                          {item.status === "draft" ? " · 草稿" : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                  {selectedDashboardData?.status === "draft" && (
                    <Button onClick={publishDashboard}>发布看板</Button>
                  )}
                  {selectedDashboardData?.status === "published" && (
                    <>
                      <Button variant="outline" onClick={toggleFavorite}>
                        {selectedDashboardData.is_favorite
                          ? "取消收藏"
                          : "收藏看板"}
                      </Button>
                      <Button
                        variant="outline"
                        onClick={() => exportDashboard("csv")}
                      >
                        导出 CSV
                      </Button>
                      <Button
                        variant="outline"
                        onClick={() => exportDashboard("xlsx")}
                      >
                        导出 XLSX
                      </Button>
                    </>
                  )}
                </section>
              )}
              {screen === "dashboards" && dashboardForbidden ? (
                <Card className="empty-panel" role="status">
                  <span className="eyebrow">FORBIDDEN</span>
                  <h2>当前身份无看板读取权限</h2>
                  <p>看板读取、发布和导出分别通过服务端权限控制。</p>
                </Card>
              ) : metricForbidden ? (
                <Card className="empty-panel" role="status">
                  <span className="eyebrow">FORBIDDEN</span>
                  <h2>当前身份无指标读取权限</h2>
                  <p>
                    请管理员授予指标读取权限；页面不会显示未经授权的指标数据。
                  </p>
                </Card>
              ) : queryForbidden ? (
                <Card className="empty-panel" role="status">
                  <span className="eyebrow">FORBIDDEN</span>
                  <h2>当前筛选范围超出授权</h2>
                  <p>
                    服务器拒绝了这次查询。仅展示服务器返回的授权品牌和门店。
                  </p>
                </Card>
              ) : metrics.length === 0 ? (
                <Card className="empty-panel">
                  <span className="empty-symbol">↗</span>
                  <span className="eyebrow">DATA MODEL NOT PUBLISHED</span>
                  <h2>当前工作区还没有可查询的已发布指标</h2>
                  <p>
                    看板不会填入演示数字。请由拥有指标管理权限的人员绑定已审批数据集并发布指标版本。
                  </p>
                  <a href="/access">查看当前身份与工作区访问情况 ↗</a>
                </Card>
              ) : current?.data_status === "no_data" && !busy ? (
                <Card className="empty-panel" role="status">
                  <span className="empty-symbol">—</span>
                  <span className="eyebrow">NO DATA IN THIS WINDOW</span>
                  <h2>当前条件下没有已同步记录</h2>
                  <p>
                    这表示查询范围内没有可用事实数据；不会将空值显示成零。可尝试调整日期、品牌或门店范围。
                  </p>
                </Card>
              ) : (
                <>
                  <div className="metric-grid">
                    <Card className="metric-card primary">
                      <div className="metric-card-head">
                        <span>{effectiveMetric?.label || "当前指标"}</span>
                        <span className="metric-badge">
                          已发布 · v{effectiveMetric?.version || "—"}
                        </span>
                      </div>
                      <strong className="metric-value">
                        {busy ? "读取中…" : valueDisplay(current)}
                      </strong>
                      <div className="metric-foot">
                        <span>
                          {effectiveMetric?.metric_key === "source.record_count"
                            ? "源事实行数，不代表有效订单数"
                            : "按源币种返回，不进行币种换算"}
                        </span>
                      </div>
                    </Card>
                    <Card className="metric-card">
                      <div className="metric-card-head">
                        <span>前一等长区间</span>
                        <span className="metric-index">01 / 02</span>
                      </div>
                      <strong className="metric-value">
                        {busy ? "读取中…" : valueDisplay(previous)}
                      </strong>
                      <div className="metric-foot">
                        <span>独立调用同一已发布指标</span>
                      </div>
                    </Card>
                    <Card className="metric-card">
                      <div className="metric-card-head">
                        <span>数据完整度</span>
                        <span
                          className={`status-pill ${current?.freshness === "healthy" ? "ok" : ""}`}
                        >
                          {freshnessLabel}
                        </span>
                      </div>
                      <strong className="metric-value smaller">
                        {current?.data_as_of
                          ? new Date(current.data_as_of).toLocaleDateString(
                              "zh-CN",
                            )
                          : "—"}
                      </strong>
                      <div className="metric-foot">
                        <span>
                          {current?.source_of_truth?.dataset_name ||
                            "来源信息随指标响应返回"}
                        </span>
                      </div>
                    </Card>
                  </div>
                  {current?.freshness === "stale" && (
                    <div role="status" className="stale-banner">
                      <strong>数据更新延迟</strong>
                      <span>
                        当前结果截至 {asOf}
                        。同步恢复前，页面持续标记最近可用水位。
                      </span>
                    </div>
                  )}
                  {current?.freshness === "failed" && (
                    <div role="alert" className="stale-banner failed">
                      <strong>最近一次同步失败</strong>
                      <span>
                        图表展示最近已提交的数据，不代表源库当前状态。
                      </span>
                    </div>
                  )}
                  <div className="analysis-grid">
                    <Card className="chart-card">
                      <div className="section-head">
                        <div>
                          <span className="eyebrow">
                            TREND / {dateFrom} — {dateTo}
                          </span>
                          <h2>时间趋势</h2>
                        </div>
                        <span className="chart-unit">
                          {effectiveMetric?.unit === "records"
                            ? "记录数"
                            : "源币种金额"}
                        </span>
                      </div>
                      {trend?.rows.length ? (
                        <MetricChart
                          rows={trend.rows}
                          dimension="business_date"
                          currencyAware={
                            effectiveMetric?.metric_key ===
                            "source.net_amount_sum"
                          }
                        />
                      ) : (
                        <div className="chart-empty">暂无可绘制的趋势数据</div>
                      )}
                      <div className="chart-source">
                        服务端指标查询 · UTC 业务日期 · 非空值按原样展示
                      </div>
                    </Card>
                    <Card className="rank-card">
                      <div className="section-head">
                        <div>
                          <span className="eyebrow">SCOPE BREAKDOWN</span>
                          <h2>
                            {screen === "brands"
                              ? "品牌拆解"
                              : screen === "stores"
                                ? "门店贡献"
                                : "获权范围排行"}
                          </h2>
                        </div>
                        <span className="rank-cap">TOP 10</span>
                      </div>
                      <div className="rank-table">
                        <div className="rank-row rank-heading">
                          <span>维度</span>
                          <span>指标值</span>
                        </div>
                        {ranking?.rows.map((row, index) => (
                          <div
                            className="rank-row"
                            key={`${row[queryDimension]}-${index}`}
                          >
                            <span className="rank-name">
                              <i>{String(index + 1).padStart(2, "0")}</i>
                              {rankingLabel(row)}
                            </span>
                            <strong>
                              {new Intl.NumberFormat("zh-CN", {
                                maximumFractionDigits: 2,
                              }).format(num(row.value))}
                              {row.currency ? ` ${row.currency}` : ""}
                            </strong>
                          </div>
                        ))}
                      </div>
                      {!ranking?.rows.length && (
                        <div className="table-empty">暂无可比较的维度结果</div>
                      )}
                      <div className="chart-source">
                        排序由指标 API 执行 · 仅返回当前获权品牌与门店
                      </div>
                    </Card>
                  </div>
                  <Card className="detail-card">
                    <div className="section-head">
                      <div>
                        <span className="eyebrow">QUERY RESULT</span>
                        <h2>指标明细</h2>
                      </div>
                      <span className="detail-count">
                        {trend?.rows.length || 0} 行 · 上限 1,000
                      </span>
                    </div>
                    <div className="table-wrap">
                      <table>
                        <caption className="sr-only">
                          指标接口返回的明细结果
                        </caption>
                        <thead>
                          <tr>
                            {trend?.rows[0] ? (
                              Object.keys(trend.rows[0]).map((key) => (
                                <th key={key} scope="col">
                                  {key === "value"
                                    ? "指标值"
                                    : key === "business_date"
                                      ? "业务日期"
                                      : key === "brand_id"
                                        ? "品牌 ID"
                                        : key === "store_id"
                                          ? "门店 ID"
                                          : key === "currency"
                                            ? "币种"
                                            : key}
                                </th>
                              ))
                            ) : (
                              <th scope="col">结果</th>
                            )}
                          </tr>
                        </thead>
                        <tbody>
                          {trend?.rows.map((row, index) => (
                            <tr key={index}>
                              {Object.values(row).map((value, col) => (
                                <td key={col}>{String(value)}</td>
                              ))}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </Card>
                  {screen !== "dashboards" && (
                    <div className="save-row">
                      <div>
                        <strong>把当前分析保存为看板</strong>
                        <span>
                          保存的是已发布指标引用和筛选条件，不复制或改写指标口径。
                        </span>
                      </div>
                      <Button
                        onClick={saveDashboard}
                        disabled={!metric || !current?.data_status}
                      >
                        保存看板草稿
                      </Button>
                    </div>
                  )}
                </>
              )}
            </>
          ) : null}

          {screen === "data" && (
            <Card className="detail-card">
              <div className="section-head">
                <div>
                  <span className="eyebrow">PIPELINE HEALTH</span>
                  <h2>数据更新状态</h2>
                </div>
                <span className="status-pill">同步服务</span>
              </div>
              {sync ? (
                <pre className="json-panel">
                  {JSON.stringify(sync, null, 2)}
                </pre>
              ) : (
                <p className="permission-empty">
                  当前身份无法读取同步状态，或该工作区尚未接入数据。
                </p>
              )}
            </Card>
          )}
          {screen === "members" && (
            <Card className="detail-card">
              <div className="section-head">
                <div>
                  <span className="eyebrow">ORGANIZATION ACCESS</span>
                  <h2>成员与权限</h2>
                </div>
                <a href="/access">打开访问管理 ↗</a>
              </div>
              {members.length ? (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>成员 ID</th>
                        <th>状态</th>
                        <th>权限版本</th>
                      </tr>
                    </thead>
                    <tbody>
                      {members.map((item, index) => (
                        <tr key={index}>
                          <td>{String(item.user_id || item.id)}</td>
                          <td>{String(item.status)}</td>
                          <td>{String(item.permission_version || "—")}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="permission-empty">
                  当前身份无成员管理权限。数据查询权限与成员管理权限分别控制。
                </p>
              )}
            </Card>
          )}

          <footer className="page-footer">
            <span>ATLAS BI / P5 WORKSPACE</span>
            <span>
              所有图表经受控指标 API 查询 · 操作受服务端租户及范围授权
            </span>
          </footer>
        </div>
      </section>
    </main>
  );
}
