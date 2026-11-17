"use client";
import { useEffect, useState } from "react";
import { useResource } from "./shared";
import type { components } from "../../../../../../packages/contracts/collected-api";
type Brand = components["schemas"]["Brand"];
type Snapshot = components["schemas"]["collected_reports__Snapshot"];
const prefix = "/api/v1/reports/collected";

/** A whole UI view uses one immutable, authorized collection batch. */
export function useCollected(refresh: number) {
  const [requested, setRequested] = useState<{
    tenant: string;
    brand: string;
    batch: string;
  } | null>(null);
  const brands = useResource<Brand[]>(prefix + "/brands", refresh);
  useEffect(() => {
    const q = new URLSearchParams(location.search);
    setRequested({
      tenant: q.get("tenant") || "",
      brand: q.get("brand") || "",
      batch: q.get("batch") || "",
    });
  }, []);
  const selected =
    requested &&
    brands.data?.find(
      (b) =>
        (!requested.tenant || b.tenant_id === requested.tenant) &&
        (!requested.brand || b.brand_id === requested.brand),
    );
  const scope = selected
    ? `${prefix}/${selected.tenant_id}/${selected.brand_id}`
    : "";
  const pin = refresh === 0 ? requested?.batch : "";
  const snapshot = useResource<Snapshot>(
    scope
      ? scope + "/snapshot" + (pin ? "?batch=" + encodeURIComponent(pin) : "")
      : "",
    refresh,
  );
  const root = snapshot.data?.batch_id
    ? `${scope}/${snapshot.data.batch_id}`
    : "";
  const query = new URLSearchParams();
  if (selected) {
    query.set("tenant", selected.tenant_id);
    query.set("brand", selected.brand_id);
  }
  if (snapshot.data?.batch_id) query.set("batch", snapshot.data.batch_id);
  const qs = query.toString();
  useEffect(() => {
    if (!root) return;
    const url = new URL(location.href);
    url.search = qs;
    history.replaceState(null, "", url);
  }, [root, qs]);
  const error =
    brands.error ||
    (brands.data && requested && !selected
      ? "当前账号未获此品牌的完整访问权限"
      : "") ||
    snapshot.error;
  return {
    brands: brands.data || [],
    selected,
    tenant: selected?.tenant_id || "",
    root,
    data: snapshot.data,
    error,
    loading: brands.loading || !requested || snapshot.loading,
    link: (page: string) => `/reports/${page}?${qs}`,
    select: (brand: string) => {
      const b = brands.data?.find((x) => x.brand_id === brand);
      if (b)
        setRequested({ tenant: b.tenant_id, brand: b.brand_id, batch: "" });
    },
  };
}
