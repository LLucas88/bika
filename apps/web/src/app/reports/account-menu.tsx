"use client";
import { useEffect, useRef, useState } from "react";
import type { components } from "../../../../../packages/contracts/api";

type Session = components["schemas"]["SessionView"];

export function reportLoginUrl(tenant: string) {
  const target = tenant
    ? `/reports?tenant=${encodeURIComponent(tenant)}`
    : "/reports";
  return `/auth/oidc/start?return_to=${encodeURIComponent(target)}`;
}

export async function reportError(response: Response): Promise<string> {
  if (response.status === 401) return "请登录账号，登录后将自动返回品牌复盘";
  const body = await response.json().catch(() => null);
  const code =
    typeof body?.detail === "string" ? body.detail : body?.detail?.code;
  if (code === "mfa_required")
    return "当前入口仍要求二次验证，请联系管理员核查登录配置";
  if (response.status === 403)
    return "当前账号没有此报表的访问权限，请联系管理员";
  return "报表暂时无法加载，请稍后重试";
}

export function AccountMenu({
  tenant,
  open,
  onOpenChange,
}: {
  tenant: string;
  open: boolean;
  onOpenChange: (value: boolean) => void;
}) {
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const ctl = new AbortController();
    setLoading(true);
    fetch("/auth/session", { signal: ctl.signal, cache: "no-store" })
      .then(async (r) => {
        if (r.status === 401) {
          setSession(null);
          setError("");
          return;
        }
        if (!r.ok) throw Error("暂时无法读取账号信息");
        setSession(await r.json());
        setError("");
      })
      .catch((e) => {
        if (e.name !== "AbortError") {
          setSession(null);
          setError(e.message);
        }
      })
      .finally(() => {
        if (!ctl.signal.aborted) setLoading(false);
      });
    return () => ctl.abort();
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const outside = (e: MouseEvent) => {
      if (!root.current?.contains(e.target as Node)) onOpenChange(false);
    };
    const keyboard = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onOpenChange(false);
        trigger.current?.focus();
      }
    };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", keyboard);
    return () => {
      document.removeEventListener("mousedown", outside);
      document.removeEventListener("keydown", keyboard);
    };
  }, [open, onOpenChange]);
  async function logout() {
    setBusy(true);
    setError("");
    try {
      const current = await fetch("/auth/session", { cache: "no-store" });
      if (current.status !== 401) {
        if (!current.ok) throw Error("无法确认登录状态，请重试");
        const value: Session = await current.json();
        const result = await fetch("/auth/logout", {
          method: "POST",
          headers: { "X-CSRF-Token": value.csrf },
        });
        if (!result.ok && result.status !== 401)
          throw Error("退出失败，请重试");
      }
      window.location.replace(
        tenant ? `/reports?tenant=${encodeURIComponent(tenant)}` : "/reports",
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "退出失败");
      setBusy(false);
    }
  }
  return (
    <div className="xy-account" ref={root}>
      <button
        ref={trigger}
        type="button"
        aria-expanded={open}
        aria-controls="report-account-menu"
        onClick={() => onOpenChange(!open)}
      >
        我的账号
      </button>
      {open && (
        <div
          id="report-account-menu"
          className="xy-account-menu"
          role="dialog"
          aria-label="账号信息"
        >
          <strong>账号信息</strong>
          <p>{loading ? "读取中…" : session?.email || "未登录"}</p>
          {error && <p role="alert">{error}</p>}
          {!loading &&
            (session ? (
              <button type="button" disabled={busy} onClick={logout}>
                {busy ? "正在退出…" : "退出登录"}
              </button>
            ) : (
              <a href={reportLoginUrl(tenant)}>登录账号</a>
            ))}
          <button
            type="button"
            onClick={() => {
              onOpenChange(false);
              trigger.current?.focus();
            }}
          >
            关闭
          </button>
        </div>
      )}
    </div>
  );
}
