"use client";
import { useEffect, useState } from "react";
import { Card } from "@bi/ui";
import type { components } from "@bi/contracts/api";

export function SyncStatus({ tenant }: { tenant: string }) {
  const [rows, setRows] = useState<components["schemas"]["SyncStatus"][]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    setRows([]);
    setError("");
    setLoading(true);
    async function refresh() {
      try {
        const result = await fetch(`/api/v1/tenants/${tenant}/sync-status`, {
          cache: "no-store",
          signal: controller.signal,
        });
        if (!result.ok)
          throw new Error(
            result.status === 403
              ? "当前角色无同步状态查看权限"
              : "同步状态暂时不可用",
          );
        setRows(await result.json());
        setError("");
      } catch (e) {
        if (!controller.signal.aborted) setError((e as Error).message);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }
    void refresh();
    const timer = setInterval(() => void refresh(), 15000);
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [tenant]);
  const labels = {
    healthy: "同步正常",
    stale: "数据可能过期",
    failed: "同步失败 · 数据可能过期",
    unknown: "尚未成功同步",
  };
  return (
    <Card>
      <h2 className="text-xl font-semibold">数据同步状态</h2>
      <p className="mt-2 text-sm text-slate-600">
        测试环境仅使用合成数据。源数据水位与同步完成时间分别展示。
      </p>
      {error ? (
        <p role="alert" className="mt-3 text-amber-800">
          {error}，不能确认数据新鲜度。
        </p>
      ) : loading ? (
        <p className="mt-3">正在读取同步状态…</p>
      ) : rows.length === 0 ? (
        <p className="mt-3">尚未配置同步流水线。</p>
      ) : (
        <ul className="mt-4 space-y-4">
          {rows.map((row) => (
            <li key={row.id} className="rounded-md border p-3">
              <strong>{row.pipeline_key}</strong>
              <p>{labels[row.freshness]}</p>
              <p className="text-sm">
                源数据水位：
                {row.data_as_of
                  ? new Date(row.data_as_of).toLocaleString()
                  : "未知"}
              </p>
              <p className="text-sm">
                上次成功同步：
                {row.last_success_at
                  ? new Date(row.last_success_at).toLocaleString()
                  : "尚无"}
              </p>
              {row.last_error_code && (
                <p className="text-sm text-amber-800">
                  错误代码：{row.last_error_code}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
