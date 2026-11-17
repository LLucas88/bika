"use client";
import { useEffect, useState } from "react";
import { Button, Card } from "@bi/ui";
import type { components } from "@bi/contracts/api";
import { SyncStatus } from "./sync-status";

type Row = Record<string, string | number | boolean>;
export default function Access() {
  const [session, setSession] = useState<
    components["schemas"]["SessionView"] | null
  >(null);
  const [tenants, setTenants] = useState<
    components["schemas"]["TenantSummary"][]
  >([]);
  const [selected, setSelected] = useState("");
  const [stores, setStores] = useState<components["schemas"]["StoreSummary"][]>(
    [],
  );
  const [members, setMembers] = useState<Row[]>([]);
  const [roles, setRoles] = useState<components["schemas"]["RoleSummary"][]>(
    [],
  );
  const [brands, setBrands] = useState<components["schemas"]["BrandSummary"][]>(
    [],
  );
  const [platform, setPlatform] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [invitation, setInvitation] = useState("");
  const [incoming, setIncoming] = useState("");
  const [role, setRole] = useState("");
  const [scope, setScope] = useState("brand");
  const [brand, setBrand] = useState("");
  const [store, setStore] = useState("");

  async function request(path: string, method = "GET", data?: unknown) {
    const result = await fetch(path, {
      method,
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": String(session?.csrf || ""),
      },
      ...(data ? { body: JSON.stringify(data) } : {}),
    });
    if (!result.ok) {
      const body = await result.json().catch(() => ({}));
      throw new Error(body.detail?.code || `HTTP ${result.status}`);
    }
    return result.json();
  }
  useEffect(() => {
    const readInvitation = () => {
      const token = new URLSearchParams(location.hash.slice(1)).get("invite");
      if (token) {
        setIncoming(token);
        history.replaceState(null, "", location.pathname);
      }
    };
    readInvitation();
    window.addEventListener("hashchange", readInvitation);
    return () => window.removeEventListener("hashchange", readInvitation);
  }, []);
  useEffect(() => {
    fetch("/auth/context", { cache: "no-store" })
      .then((r) => r.json())
      .then(async (context) => {
        const isPlatform = context.application === "platform";
        setPlatform(isPlatform);
        const r = await fetch("/auth/session", { cache: "no-store" });
        if (!r.ok) return;
        setSession(await r.json());
        if (isPlatform) {
          const response = await fetch("/api/platform/v1/identity", {
            cache: "no-store",
          });
          if (!response.ok) throw new Error("平台成员资格或 MFA 校验未通过");
          const identity = await response.json();
          setNotice(`平台身份：${identity.platform_role} · 已验证密码与 OTP`);
        } else {
          const response = await fetch("/api/v1/me/tenants", {
            cache: "no-store",
          });
          if (!response.ok) throw new Error("无法读取工作区");
          setTenants(await response.json());
        }
      })
      .catch((e) => setError(e.message));
  }, []);

  async function choose(id: string) {
    setSelected("");
    setStores([]);
    setMembers([]);
    setRoles([]);
    setBrands([]);
    setError("");
    setNotice("");
    setInvitation("");
    setRole("");
    setBrand("");
    setStore("");
    if (!id) return;
    try {
      await request(`/api/v1/tenants/${id}/workspace`, "POST");
      const base = `/api/v1/tenants/${id}`;
      const [visibleStores, visibleBrands] = await Promise.all([
        request(base + "/stores"),
        request(base + "/brands"),
      ]);
      setStores(visibleStores);
      setBrands(visibleBrands);
      // Management endpoints independently enforce action and tenant scope.
      const [memberResult, roleResult] = await Promise.allSettled([
        request(base + "/members"),
        request(base + "/roles"),
      ]);
      if (memberResult.status === "fulfilled") setMembers(memberResult.value);
      if (roleResult.status === "fulfilled") setRoles(roleResult.value);
      setSelected(id);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  const field =
    "rounded-md border border-slate-300 bg-white px-3 py-2 text-sm w-full";
  return (
    <main className="mx-auto max-w-5xl space-y-6 px-5 py-10">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <p className="text-sm text-blue-700">
            BI SAAS · P1 {platform ? "平台安全入口" : "租户工作区"}
          </p>
          <h1 className="mt-2 text-3xl font-semibold">身份与访问管理</h1>
        </div>
        <a href="/" className="text-sm underline">
          工程状态
        </a>
      </header>
      <p className="text-sm text-slate-600">
        本地 Keycloak 验收环境。组织样例明确为 Synthetic；当前不接入经营数据。
      </p>
      {error && (
        <p role="alert" className="rounded border border-red-200 bg-red-50 p-4">
          {error}
        </p>
      )}
      {notice && (
        <p
          role="status"
          className="rounded border border-teal-200 bg-teal-50 p-4"
        >
          {notice}
        </p>
      )}
      {!session ? (
        <Card>
          <h2 className="mb-3 font-semibold">使用企业身份登录</h2>
          <p className="mb-4 text-sm">
            密码由 Keycloak 校验。平台入口还必须完成 OTP。
          </p>
          <a
            className="inline-block rounded bg-blue-700 px-4 py-2 text-white"
            href="/auth/oidc/start"
          >
            通过 OIDC 登录
          </a>
        </Card>
      ) : (
        <>
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-4">
              <p>已登录：{String(session.email)}</p>
              <Button
                variant="outline"
                onClick={async () => {
                  try {
                    await fetch("/auth/logout", {
                      method: "POST",
                      headers: { "X-CSRF-Token": String(session.csrf) },
                    });
                    location.reload();
                  } catch (e) {
                    setError((e as Error).message);
                  }
                }}
              >
                退出会话
              </Button>
            </div>
          </Card>
          {platform ? (
            <Card>
              <h2 className="font-semibold">平台审计</h2>
              <p className="my-3 text-sm">
                此入口无商户数据隐式访问权。源连接配置属于 P2，本轮不提供。
              </p>
              <Button
                onClick={async () => {
                  try {
                    const rows = await request("/api/platform/v1/audit-events");
                    setMembers(rows);
                  } catch (e) {
                    setError((e as Error).message);
                  }
                }}
              >
                读取审计记录
              </Button>
              <ul className="mt-4 space-y-2 text-sm">
                {members.map((r) => (
                  <li key={String(r.id)}>
                    {String(r.action)} · {String(r.outcome)} ·{" "}
                    {String(r.occurred_at)}
                  </li>
                ))}
              </ul>
            </Card>
          ) : (
            <>
              <Card>
                <label className="mb-2 block font-semibold" htmlFor="workspace">
                  选择工作区
                </label>
                <select
                  id="workspace"
                  className={field}
                  value={selected}
                  onChange={(e) => void choose(e.target.value)}
                >
                  <option value="">请选择</option>
                  {tenants.map((t) => (
                    <option key={String(t.id)} value={String(t.id)}>
                      {String(t.display_name)}
                    </option>
                  ))}
                </select>
                {tenants.length === 0 && (
                  <p className="mt-3 text-sm">
                    当前没有有效成员资格，请联系管理员取得邀请。
                  </p>
                )}
              </Card>
              <Card>
                <h2 className="mb-3 font-semibold">接受邀请</h2>
                <form
                  className="flex gap-3"
                  onSubmit={async (e) => {
                    e.preventDefault();
                    const token = String(
                      new FormData(e.currentTarget).get("token"),
                    );
                    try {
                      await request("/api/v1/invitations/accept", "POST", {
                        token,
                      });
                      location.reload();
                    } catch (err) {
                      setError((err as Error).message);
                    }
                  }}
                >
                  <input
                    required
                    name="token"
                    value={incoming}
                    onChange={(e) => setIncoming(e.target.value)}
                    aria-label="邀请令牌"
                    className={field}
                    placeholder="粘贴管理员提供的一次性邀请令牌"
                    autoComplete="off"
                  />
                  <Button>接受</Button>
                </form>
              </Card>
              {selected && (
                <Card>
                  <h2 className="mb-3 font-semibold">已授权门店</h2>
                  <ul className="divide-y">
                    {stores.map((s) => (
                      <li className="py-3" key={String(s.id)}>
                        {String(s.name)}{" "}
                        <span className="text-sm text-slate-500">
                          {String(s.store_code)}
                        </span>
                      </li>
                    ))}
                  </ul>
                  {!stores.length && <p>当前范围没有门店。</p>}
                  <Button
                    variant="outline"
                    onClick={() => void choose(selected)}
                  >
                    重新验证权限
                  </Button>
                </Card>
              )}
              {!!members.length && (
                <Card>
                  <h2 className="mb-3 font-semibold">成员资格</h2>
                  <div className="overflow-auto">
                    <table className="w-full text-left text-sm">
                      <thead>
                        <tr>
                          <th>成员 ID</th>
                          <th>状态</th>
                          <th>权限版本</th>
                          <th>操作</th>
                        </tr>
                      </thead>
                      <tbody>
                        {members.map((m) => (
                          <tr key={String(m.id)}>
                            <td className="py-3">{String(m.id)}</td>
                            <td>{String(m.status)}</td>
                            <td>{String(m.permission_version)}</td>
                            <td>
                              <Button
                                variant="outline"
                                onClick={async () => {
                                  try {
                                    await request(
                                      `/api/v1/tenants/${selected}/members/${m.id}`,
                                      "PATCH",
                                      {
                                        status:
                                          m.status === "active"
                                            ? "suspended"
                                            : "active",
                                      },
                                    );
                                    await choose(selected);
                                  } catch (e) {
                                    setError((e as Error).message);
                                  }
                                }}
                              >
                                {m.status === "active" ? "停用" : "启用"}
                              </Button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </Card>
              )}
              {!!roles.length && (
                <Card>
                  <h2 className="mb-4 font-semibold">创建邀请</h2>
                  <form
                    className="grid gap-3 sm:grid-cols-2"
                    onSubmit={async (e) => {
                      e.preventDefault();
                      const email = String(
                        new FormData(e.currentTarget).get("email"),
                      );
                      try {
                        const data = await request(
                          `/api/v1/tenants/${selected}/invitations`,
                          "POST",
                          {
                            email,
                            grants: [
                              {
                                role_id: role,
                                scope_type: scope,
                                brand_id: scope === "brand" ? brand : null,
                                store_id: scope === "store" ? store : null,
                              },
                            ],
                          },
                        );
                        setInvitation(data.invitation_url);
                        setNotice(
                          "邀请已创建，仅显示一次；通过受信任渠道交给对应邮箱的用户。",
                        );
                      } catch (err) {
                        setError((err as Error).message);
                      }
                    }}
                  >
                    <input
                      name="email"
                      type="email"
                      required
                      aria-label="受邀邮箱"
                      className={field}
                      placeholder="受邀邮箱"
                    />
                    <select
                      aria-label="邀请角色"
                      required
                      className={field}
                      value={role}
                      onChange={(e) => setRole(e.target.value)}
                    >
                      <option value="">选择角色</option>
                      {roles.map((r) => (
                        <option key={String(r.id)} value={String(r.id)}>
                          {String(r.label)}
                        </option>
                      ))}
                    </select>
                    <select
                      aria-label="授权范围"
                      className={field}
                      value={scope}
                      onChange={(e) => setScope(e.target.value)}
                    >
                      <option value="brand">品牌</option>
                      <option value="store">门店</option>
                      <option value="tenant">整个租户</option>
                    </select>
                    {scope === "brand" && (
                      <select
                        aria-label="品牌"
                        required
                        className={field}
                        value={brand}
                        onChange={(e) => setBrand(e.target.value)}
                      >
                        <option value="">选择品牌</option>
                        {brands.map((b) => (
                          <option key={String(b.id)} value={String(b.id)}>
                            {String(b.name)}
                          </option>
                        ))}
                      </select>
                    )}
                    {scope === "store" && (
                      <select
                        aria-label="门店"
                        required
                        className={field}
                        value={store}
                        onChange={(e) => setStore(e.target.value)}
                      >
                        <option value="">选择门店</option>
                        {stores.map((s) => (
                          <option key={String(s.id)} value={String(s.id)}>
                            {String(s.name)}
                          </option>
                        ))}
                      </select>
                    )}
                    <Button>创建一次性邀请</Button>
                  </form>
                  {invitation && (
                    <textarea
                      className={field + " mt-4"}
                      readOnly
                      aria-label="新邀请链接"
                      value={invitation}
                    />
                  )}
                </Card>
              )}
            </>
          )}
        </>
      )}
      {!platform && selected && <SyncStatus key={selected} tenant={selected} />}
    </main>
  );
}
