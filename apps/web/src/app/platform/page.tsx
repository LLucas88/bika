"use client";

import { useCallback, useEffect, useState } from "react";

type Connection = {
  id: string;
  connection_key: string;
  display_name: string;
  engine: string;
  scope_mode: string;
  status: string;
  last_error_code?: string | null;
};
type Pipeline = {
  id: string;
  tenant_id: string;
  dataset_id: string;
  pipeline_key: string;
  status: string;
  sync_mode: string;
  interval_minutes: number;
  next_run_at: string | null;
};
type Row = Record<string, unknown>;

export default function PlatformPage() {
  const [csrf, setCsrf] = useState("");
  const [identity, setIdentity] = useState<Row | null>(null);
  const [connections, setConnections] = useState<Connection[]>([]);
  const [pipelines, setPipelines] = useState<Pipeline[]>([]);
  const [tenantId, setTenantId] = useState("");
  const [selectedConnection, setSelectedConnection] = useState("");
  const [routes, setRoutes] = useState<Row[]>([]);
  const [mappings, setMappings] = useState<Row[]>([]);
  const [runs, setRuns] = useState<Row[]>([]);
  const [pipelineRuns, setPipelineRuns] = useState<Row[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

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
        const value = await response.json().catch(() => ({}));
        throw new Error(value?.detail?.code || `HTTP ${response.status}`);
      }
      return response.status === 204 ? (undefined as T) : response.json();
    },
    [csrf],
  );

  const load = useCallback(async () => {
    if (!csrf) return;
    setBusy(true);
    setError("");
    try {
      const [connectionsResult, auditResult] = await Promise.allSettled([
        request<Connection[]>("/api/platform/v1/source-connections"),
        request<Row[]>("/api/platform/v1/audit-events"),
      ]);
      if (connectionsResult.status === "rejected")
        throw connectionsResult.reason;
      setConnections(connectionsResult.value);
      setRuns(auditResult.status === "fulfilled" ? auditResult.value : []);
      if (tenantId)
        setPipelines(
          await request<Pipeline[]>(
            `/api/platform/v1/pipelines?tenant_id=${encodeURIComponent(tenantId)}`,
          ),
        );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [csrf, request, tenantId]);

  useEffect(() => {
    Promise.all([
      fetch("/auth/context", { cache: "no-store" }),
      fetch("/auth/session", { cache: "no-store" }),
    ])
      .then(async ([contextResponse, sessionResponse]) => {
        const context = await contextResponse.json();
        if (context.application !== "platform") {
          setError("平台控制台只能从独立平台入口访问。");
          return;
        }
        if (!sessionResponse.ok) return;
        const session = await sessionResponse.json();
        setCsrf(session.csrf);
        const result = await fetch("/api/platform/v1/identity", {
          cache: "no-store",
        });
        if (!result.ok) throw new Error("平台成员身份或 MFA 校验未通过");
        setIdentity(await result.json());
      })
      .catch((e) => setError((e as Error).message));
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function refreshMappings(connectionId = selectedConnection) {
    if (!connectionId || !tenantId) return;
    try {
      const [routeRows, mappingRows] = await Promise.all([
        request<Row[]>(
          `/api/platform/v1/source-connections/${connectionId}/routes`,
        ),
        request<Row[]>(
          `/api/platform/v1/source-connections/${connectionId}/store-mappings?tenant_id=${encodeURIComponent(tenantId)}`,
        ),
      ]);
      setRoutes(routeRows.filter((row) => row.tenant_id === tenantId));
      setMappings(mappingRows);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function createConnection(form: HTMLFormElement) {
    const formData = new FormData(form);
    try {
      const row = await request<Connection>(
        "/api/platform/v1/source-connections",
        "POST",
        {
          connection_key: formData.get("connection_key"),
          display_name: formData.get("display_name"),
          engine: formData.get("engine"),
          scope_mode: formData.get("scope_mode"),
          ...(formData.get("dedicated_tenant_id")
            ? { dedicated_tenant_id: formData.get("dedicated_tenant_id") }
            : {}),
          endpoint_ref: formData.get("endpoint_ref"),
          secret_ref: formData.get("secret_ref"),
        },
      );
      setNotice(`已登记 ${row.display_name}。连接尚未批准，批准前不能同步。`);
      form.reset();
      await load();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function createOrganizationRoute(form: HTMLFormElement) {
    const values = new FormData(form);
    try {
      await request(
        `/api/platform/v1/source-connections/${selectedConnection}/routes`,
        "POST",
        {
          tenant_id: tenantId,
          external_org_key: values.get("external_org_key"),
          name: values.get("route_name"),
        },
      );
      form.reset();
      setNotice("组织路由已保存并记录平台审计");
      await refreshMappings();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function createStoreMapping(form: HTMLFormElement) {
    const values = new FormData(form);
    try {
      await request(
        `/api/platform/v1/source-connections/${selectedConnection}/store-mappings`,
        "POST",
        {
          tenant_id: tenantId,
          data_source_id: values.get("data_source_id"),
          external_org_key: values.get("mapping_org_key"),
          external_store_key: values.get("external_store_key"),
          brand_id: values.get("brand_id"),
          store_id: values.get("store_id"),
        },
      );
      form.reset();
      setNotice("门店映射已保存并记录平台审计");
      await refreshMappings();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  async function doAction(action: () => Promise<unknown>, message: string) {
    setError("");
    try {
      await action();
      setNotice(message);
      await load();
      if (selectedConnection) await refreshMappings();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const input =
    "min-h-10 rounded-md border border-slate-300 bg-white px-3 text-sm text-slate-800";
  if (!identity)
    return (
      <main className="min-h-screen bg-[#f1f3ef] p-8 text-[#192923]">
        <a href="/access">返回身份登录</a>
        <h1 className="mt-6 text-3xl font-semibold">平台数据控制台</h1>
        <p className="mt-3">
          {error || "请从独立平台入口登录，并完成多因素认证。"}
        </p>
        <a
          className="mt-5 inline-block rounded bg-[#153b35] px-4 py-3 text-white"
          href="/auth/oidc/start"
        >
          平台 OIDC 登录
        </a>
      </main>
    );

  return (
    <main className="min-h-screen bg-[#f1f3ef] text-[#192923]">
      <header className="sticky top-0 z-10 border-b border-[#dfe6df] bg-white/95 px-6 py-4 backdrop-blur sm:px-10">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4">
          <div>
            <div className="text-[10px] font-bold tracking-[.18em] text-[#168477]">
              ATLAS BI · PLATFORM CONTROL
            </div>
            <h1 className="mt-1 text-xl font-semibold">数据连接与同步运营</h1>
          </div>
          <div className="text-right text-xs">
            <strong>{String(identity.platform_role)}</strong>
            <div className="mt-1 text-emerald-700">MFA 已验证</div>
          </div>
        </div>
      </header>
      <div className="mx-auto grid max-w-7xl gap-6 px-5 py-7 lg:grid-cols-[minmax(0,1fr)_320px] sm:px-10">
        <div className="space-y-6">
          {error && (
            <div
              role="alert"
              className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
            >
              {error}
            </div>
          )}
          {notice && (
            <div
              role="status"
              className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800"
            >
              {notice}
            </div>
          )}
          <section className="rounded-lg border border-[#e1e7e1] bg-white p-5 shadow-sm">
            <div className="mb-4 flex items-center justify-between">
              <div>
                <div className="text-[9px] font-bold tracking-[.16em] text-slate-500">
                  APPROVED SOURCES
                </div>
                <h2 className="mt-1 text-lg font-semibold">源连接登记簿</h2>
              </div>
              <button
                className="rounded border px-3 py-2 text-xs"
                onClick={() => void load()}
                disabled={busy}
              >
                {busy ? "读取中…" : "刷新"}
              </button>
            </div>
            <div className="overflow-auto">
              <table className="w-full min-w-[620px] text-left text-xs">
                <thead>
                  <tr className="bg-slate-50 text-slate-500">
                    <th className="p-3">连接</th>
                    <th className="p-3">引擎 / 模式</th>
                    <th className="p-3">状态</th>
                    <th className="p-3">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {connections.map((item) => (
                    <tr key={item.id} className="border-t">
                      <td className="p-3">
                        <strong>{item.display_name}</strong>
                        <div className="mt-1 text-[10px] text-slate-500">
                          {item.connection_key}
                        </div>
                      </td>
                      <td className="p-3">
                        {item.engine} · {item.scope_mode}
                      </td>
                      <td className="p-3">
                        {item.status}
                        {item.last_error_code
                          ? ` · ${item.last_error_code}`
                          : ""}
                      </td>
                      <td className="p-3">
                        <div className="flex gap-2">
                          <button
                            className="rounded border px-2 py-1"
                            onClick={() => {
                              setSelectedConnection(item.id);
                              void refreshMappings(item.id);
                            }}
                          >
                            路由 / 映射
                          </button>
                          <button
                            className="rounded border px-2 py-1"
                            onClick={() =>
                              void doAction(
                                () =>
                                  request(
                                    `/api/platform/v1/source-connections/${item.id}/discover`,
                                    "POST",
                                  ),
                                "已启动结构探查",
                              )
                            }
                          >
                            探查
                          </button>
                          {item.status !== "active" &&
                            identity.platform_role === "platform_owner" && (
                              <button
                                className="rounded border px-2 py-1"
                                onClick={() =>
                                  void doAction(
                                    () =>
                                      request(
                                        `/api/platform/v1/source-connections/${item.id}/approve`,
                                        "POST",
                                      ),
                                    "连接已审批",
                                  )
                                }
                              >
                                审批
                              </button>
                            )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!connections.length && (
                <p className="p-5 text-sm text-slate-500">
                  暂无已登记连接。新连接只引用预批准 endpoint 与 Secret Manager
                  引用。
                </p>
              )}
            </div>
          </section>
          <section className="rounded-lg border border-[#e1e7e1] bg-white p-5 shadow-sm">
            <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
              <div>
                <div className="text-[9px] font-bold tracking-[.16em] text-slate-500">
                  SCHEDULED PIPELINES
                </div>
                <h2 className="mt-1 text-lg font-semibold">管线与执行记录</h2>
              </div>
              <label className="grid gap-1 text-[9px] text-slate-500">
                租户 ID
                <input
                  className={`${input} w-72`}
                  value={tenantId}
                  onChange={(e) => setTenantId(e.target.value)}
                  placeholder="粘贴受控租户 UUID"
                />
              </label>
            </div>
            <div className="overflow-auto">
              <table className="w-full min-w-[650px] text-left text-xs">
                <thead>
                  <tr className="bg-slate-50 text-slate-500">
                    <th className="p-3">管线</th>
                    <th className="p-3">模式 / 周期</th>
                    <th className="p-3">状态</th>
                    <th className="p-3">下次计划</th>
                    <th className="p-3">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {pipelines.map((item) => (
                    <tr key={item.id} className="border-t">
                      <td className="p-3">
                        {item.pipeline_key}
                        <div className="mt-1 text-[10px] text-slate-500">
                          {item.id}
                        </div>
                      </td>
                      <td className="p-3">
                        {item.sync_mode} · {item.interval_minutes} 分钟
                      </td>
                      <td className="p-3">{item.status}</td>
                      <td className="p-3">
                        {item.next_run_at
                          ? new Date(item.next_run_at).toLocaleString("zh-CN")
                          : "—"}
                      </td>
                      <td className="p-3">
                        <div className="flex gap-2">
                          <button
                            className="rounded border px-2 py-1"
                            onClick={() =>
                              void doAction(
                                () =>
                                  request(
                                    `/api/platform/v1/pipelines/${item.id}/runs`,
                                    "POST",
                                    {
                                      tenant_id: tenantId,
                                      run_type: "backfill",
                                      full_reconcile: false,
                                    },
                                  ),
                                "已提交补跑请求",
                              )
                            }
                          >
                            提交补跑
                          </button>
                          <button
                            className="rounded border px-2 py-1"
                            onClick={() =>
                              void request<Row[]>(
                                `/api/platform/v1/pipelines/${item.id}/runs?tenant_id=${encodeURIComponent(tenantId)}`,
                              )
                                .then(setPipelineRuns)
                                .catch((e) => setError((e as Error).message))
                            }
                          >
                            执行历史
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!pipelines.length && (
                <p className="p-5 text-sm text-slate-500">
                  输入受控租户 UUID 后读取管线；未输入时不会跨租户枚举。
                </p>
              )}
            </div>
          </section>
          {selectedConnection && (
            <section className="rounded-lg border border-[#e1e7e1] bg-white p-5 shadow-sm">
              <div className="mb-4 flex items-center justify-between">
                <div>
                  <div className="text-[9px] font-bold tracking-[.16em] text-slate-500">
                    TENANT ROUTING
                  </div>
                  <h2 className="mt-1 text-lg font-semibold">
                    组织路由与门店映射
                  </h2>
                </div>
                <button
                  className="rounded border px-3 py-2 text-xs"
                  onClick={() => void refreshMappings()}
                >
                  读取映射
                </button>
              </div>
              <div className="grid gap-4 md:grid-cols-2">
                <div>
                  <h3 className="mb-2 text-xs font-semibold">组织路由</h3>
                  <pre className="max-h-64 overflow-auto rounded bg-slate-50 p-3 text-[10px]">
                    {JSON.stringify(routes, null, 2)}
                  </pre>
                </div>
                <div>
                  <h3 className="mb-2 text-xs font-semibold">门店映射</h3>
                  <pre className="max-h-64 overflow-auto rounded bg-slate-50 p-3 text-[10px]">
                    {JSON.stringify(mappings, null, 2)}
                  </pre>
                </div>
              </div>
              <div className="mt-5 grid gap-4 border-t pt-5 md:grid-cols-2">
                <form
                  className="grid gap-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void createOrganizationRoute(e.currentTarget);
                  }}
                >
                  <h3 className="text-xs font-semibold">新增组织路由</h3>
                  <input
                    className={input}
                    name="external_org_key"
                    placeholder="源组织键"
                    required
                  />
                  <input
                    className={input}
                    name="route_name"
                    placeholder="数据源显示名称"
                    required
                  />
                  <button className="rounded bg-[#153b35] px-3 py-2 text-xs text-white">
                    保存路由
                  </button>
                </form>
                <form
                  className="grid gap-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    void createStoreMapping(e.currentTarget);
                  }}
                >
                  <h3 className="text-xs font-semibold">新增门店映射</h3>
                  <input
                    className={input}
                    name="data_source_id"
                    placeholder="data_source_id（从组织路由返回值复制）"
                    required
                  />
                  <input
                    className={input}
                    name="mapping_org_key"
                    placeholder="源组织键"
                    required
                  />
                  <input
                    className={input}
                    name="external_store_key"
                    placeholder="源门店键"
                    required
                  />
                  <input
                    className={input}
                    name="brand_id"
                    placeholder="获批品牌 UUID"
                    required
                  />
                  <input
                    className={input}
                    name="store_id"
                    placeholder="获批门店 UUID"
                    required
                  />
                  <button className="rounded bg-[#153b35] px-3 py-2 text-xs text-white">
                    保存门店映射
                  </button>
                </form>
              </div>
              <p className="mt-3 text-[10px] text-slate-500">
                修改组织归属和门店映射必须由 data_integrator 或 platform_owner
                通过平台 API 审计；页面不展示连接密码或生产经营数据。
              </p>
            </section>
          )}
          {pipelineRuns.length > 0 && (
            <section className="rounded-lg border border-[#e1e7e1] bg-white p-5 shadow-sm">
              <div className="mb-3 flex items-center justify-between">
                <h2 className="text-lg font-semibold">同步执行历史</h2>
                <button
                  className="rounded border px-3 py-1 text-xs"
                  onClick={() => setPipelineRuns([])}
                >
                  收起
                </button>
              </div>
              <div className="overflow-auto">
                <table className="w-full min-w-[600px] text-left text-xs">
                  <thead>
                    <tr className="bg-slate-50 text-slate-500">
                      <th className="p-2">状态 / 类型</th>
                      <th className="p-2">处理 / 写入</th>
                      <th className="p-2">隔离 / 错误</th>
                      <th className="p-2">开始</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pipelineRuns.map((item, index) => (
                      <tr key={String(item.id || index)} className="border-t">
                        <td className="p-2">
                          {String(item.status)} · {String(item.run_type)}
                        </td>
                        <td className="p-2">
                          {String(item.processed_rows)} /{" "}
                          {String(item.upserted_rows)}
                        </td>
                        <td className="p-2">
                          {String(item.quarantined_rows)} ·{" "}
                          {String(item.error_code || "—")}
                        </td>
                        <td className="p-2">{String(item.created_at)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </div>
        <aside className="space-y-5">
          <section className="rounded-lg border border-[#e1e7e1] bg-white p-5 shadow-sm">
            <div className="text-[9px] font-bold tracking-[.16em] text-slate-500">
              REGISTER A SOURCE
            </div>
            <h2 className="mt-1 text-lg font-semibold">登记只读连接</h2>
            <p className="mt-2 text-[10px] leading-5 text-slate-500">
              这里只提交已批准 endpoint 名与密钥引用。真实凭据保留在受控本地配置
              / Secret Manager。
            </p>
            <form
              className="mt-4 grid gap-3"
              onSubmit={(e) => {
                e.preventDefault();
                void createConnection(e.currentTarget);
              }}
            >
              <input
                name="connection_key"
                className={input}
                placeholder="连接键"
                required
              />
              <input
                name="display_name"
                className={input}
                placeholder="连接名称"
                required
              />
              <select name="engine" className={input}>
                <option value="postgresql">PostgreSQL</option>
                <option value="mysql">MySQL</option>
              </select>
              <select name="scope_mode" className={input}>
                <option value="shared">共享源</option>
                <option value="dedicated">专属租户源（需后端校验）</option>
              </select>
              <input
                name="dedicated_tenant_id"
                className={input}
                placeholder="专属租户 UUID（仅专属源）"
              />
              <input
                name="endpoint_ref"
                className={input}
                placeholder="已批准 endpoint_ref"
                required
              />
              <input
                name="secret_ref"
                className={input}
                placeholder="Secret Manager secret_ref"
                required
              />
              <button className="rounded bg-[#153b35] px-4 py-3 text-xs font-semibold text-white">
                提交登记
              </button>
            </form>
          </section>
          <section className="rounded-lg border border-[#e1e7e1] bg-white p-5 shadow-sm">
            <div className="text-[9px] font-bold tracking-[.16em] text-slate-500">
              PLATFORM AUDIT
            </div>
            <h2 className="mt-1 text-lg font-semibold">最近操作记录</h2>
            <ul className="mt-3 divide-y text-[10px]">
              {runs.slice(0, 12).map((item, index) => (
                <li key={String(item.id || index)} className="py-2">
                  <strong>{String(item.action)}</strong>
                  <span className="ml-2 text-slate-500">
                    {String(item.outcome)}
                  </span>
                  <div className="mt-1 text-slate-400">
                    {String(item.occurred_at)}
                  </div>
                </li>
              ))}
            </ul>
          </section>
        </aside>
      </div>
    </main>
  );
}
