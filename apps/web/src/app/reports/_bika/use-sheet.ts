"use client";
import { useEffect, useState } from "react";
import { reportError } from "../account-menu";
import type { Row, Sheet } from "./shared";

// The API caps each response at 500 rows. Publish a complete sheet only after
// every page succeeds; cancellation/revocation must never leave partial records.
export function useSheet(url: string, refresh: number) {
  const key = `${url}|${refresh}`;
  const [state, setState] = useState<{
    key: string;
    data: Sheet | null;
    error: string;
    loading: boolean;
  }>({ key: "", data: null, error: "", loading: true });
  useEffect(() => {
    if (!url) return;
    const ctl = new AbortController();
    setState({ key, data: null, error: "", loading: true });
    (async () => {
      const rows: Row[] = [];
      let first: Sheet | null = null;
      while (!ctl.signal.aborted) {
        const response = await fetch(`${url}?offset=${rows.length}&limit=500`, {
          signal: ctl.signal,
          cache: "no-store",
        });
        if (!response.ok) throw Error(await reportError(response));
        const part: Sheet = await response.json();
        if (ctl.signal.aborted) return;
        if (
          !Number.isSafeInteger(part.total_rows) ||
          part.total_rows < 0 ||
          !Array.isArray(part.rows) ||
          part.rows.length > 500 ||
          (first &&
            (part.total_rows !== first.total_rows ||
              part.name !== first.name ||
              part.status !== first.status))
        ) {
          throw Error("原表在读取期间发生变化，请刷新重试");
        }
        first ??= part;
        if (!part.rows.length && rows.length < part.total_rows) {
          throw Error("原表分页记录不完整，请刷新重试");
        }
        rows.push(...part.rows);
        if (rows.length > part.total_rows)
          throw Error("原表分页记录不完整，请刷新重试");
        if (rows.length === part.total_rows) {
          if (new Set(rows.map((row) => row.row_number)).size !== rows.length) {
            throw Error("原表分页记录重复，请刷新重试");
          }
          setState({
            key,
            data: { ...first, rows },
            error: "",
            loading: false,
          });
          return;
        }
      }
    })().catch((error) => {
      if (!ctl.signal.aborted)
        setState({ key, data: null, error: error.message, loading: false });
    });
    return () => ctl.abort();
  }, [url, key]);
  return state.key === key ? state : { data: null, error: "", loading: !!url };
}
