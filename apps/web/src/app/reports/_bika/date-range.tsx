"use client";
import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const parse = (s: string) => {
  const v = s.replaceAll("-", "");
  if (!/^\d{8}$/.test(v)) return null;
  const d = new Date(
    Number(v.slice(0, 4)),
    Number(v.slice(4, 6)) - 1,
    Number(v.slice(6, 8)),
    12,
  );
  return iso(d).replaceAll("-", "") === v &&
    d.getFullYear() >= 1900 &&
    d.getFullYear() <= 2200
    ? d
    : null;
};
const month = (d: Date, offset = 0) =>
  new Date(d.getFullYear(), d.getMonth() + offset, 1, 12);
export function DateRange({
  from,
  to,
  onChange,
}: {
  from: string;
  to: string;
  onChange: (from: string, to: string) => void;
}) {
  const [open, setOpen] = useState(false),
    [start, setStart] = useState(from),
    [end, setEnd] = useState(to),
    [error, setError] = useState("");
  const [months, setMonths] = useState(() => [
    month(new Date(), -1),
    month(new Date()),
  ]);
  const [position, setPosition] = useState({ left: 12, top: 60 });
  const trigger = useRef<HTMLButtonElement>(null),
    popup = useRef<HTMLDivElement>(null),
    id = useId();
  const close = () => {
    setOpen(false);
    trigger.current?.focus();
  };
  function show() {
    setStart(from);
    setEnd(to);
    setError("");
    const a = parse(from),
      b = parse(to);
    setMonths([month(a || new Date(), a ? 0 : -1), month(b || new Date())]);
    setOpen(true);
  }
  useEffect(() => {
    if (!open) return;
    const place = () => {
      const r = trigger.current?.getBoundingClientRect();
      if (!r) return;
      const w = Math.min(684, window.innerWidth - 24),
        h = Math.min(
          popup.current?.offsetHeight || 430,
          window.innerHeight - 24,
        );
      setPosition({
        left: Math.max(12, Math.min(r.right - w, window.innerWidth - w - 12)),
        top: Math.max(
          12,
          r.bottom + 6 + h <= window.innerHeight ? r.bottom + 6 : r.top - h - 6,
        ),
      });
    };
    place();
    popup.current?.querySelector<HTMLInputElement>("input")?.focus();
    const outside = (e: PointerEvent) => {
      if (
        !popup.current?.contains(e.target as Node) &&
        !trigger.current?.contains(e.target as Node)
      )
        setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setOpen(false);
        trigger.current?.focus();
      }
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", esc);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", esc);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open]);
  function apply(a: string, b: string) {
    const x = parse(a),
      y = parse(b);
    if (!x || !y || x > y) {
      setError("请输入有效日期，开始日期不能晚于结束日期");
      return;
    }
    onChange(iso(x), iso(y));
    close();
  }
  function choose(d: Date) {
    const s = iso(d);
    if (!start || end) {
      setStart(s);
      setEnd("");
    } else {
      apply(s < start ? s : start, s < start ? start : s);
    }
  }
  const days =
    parse(start) && parse(end)
      ? Math.round(
          (parse(end)!.getTime() - parse(start)!.getTime()) / 86400000,
        ) + 1
      : null;
  return (
    <>
      <button
        type="button"
        ref={trigger}
        className="bk-range-trigger"
        aria-label="选择统计日期"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={id}
        onClick={() => (open ? close() : show())}
      >
        <span className="bk-range-value">
          {from ? from.replaceAll("-", "") : "年 /月/日"}
        </span>
        <span aria-hidden="true">～</span>
        <span className="bk-range-value">
          {to ? to.replaceAll("-", "") : "年 /月/日"}
        </span>
        <svg aria-hidden="true" width="14" height="14" viewBox="0 0 16 16">
          <rect
            x="2"
            y="3"
            width="12"
            height="11"
            rx="1"
            fill="none"
            stroke="currentColor"
          />
          <path d="M2 6h12M5 1v4m6-4v4" stroke="currentColor" />
        </svg>
      </button>
      {open &&
        createPortal(
          <div
            ref={popup}
            id={id}
            role="dialog"
            aria-label="统计日期范围"
            className="bk-range-popup"
            style={position}
          >
            <div className="bk-range-inputs">
              <input
                aria-label="范围开始日期"
                placeholder="YYYYMMDD"
                value={start}
                onChange={(e) => {
                  setStart(e.target.value);
                  setError("");
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    apply(start, end);
                  }
                }}
              />
              <span>～</span>
              <input
                aria-label="范围结束日期"
                placeholder="YYYYMMDD"
                value={end}
                onChange={(e) => {
                  setEnd(e.target.value);
                  setError("");
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    apply(start, end);
                  }
                }}
              />
            </div>
            <div className="bk-calendars">
              {months.map((m, p) => {
                const first = month(m),
                  offset = (first.getDay() + 6) % 7;
                return (
                  <div className="bk-calendar" key={p}>
                    <div className="bk-calendar-head">
                      {[-12, -1].map((n) => (
                        <button
                          type="button"
                          key={n}
                          aria-label={`${p ? "右" : "左"}日历上${n === -12 ? "一年" : "个月"}`}
                          onClick={() =>
                            setMonths((old) =>
                              old.map((d, i) => (i === p ? month(d, n) : d)),
                            )
                          }
                        >
                          {n === -12 ? "«" : "‹"}
                        </button>
                      ))}
                      <strong>
                        {m.getFullYear()}年 {m.getMonth() + 1}月
                      </strong>
                      {[1, 12].map((n) => (
                        <button
                          type="button"
                          key={n}
                          aria-label={`${p ? "右" : "左"}日历下${n === 12 ? "一年" : "个月"}`}
                          onClick={() =>
                            setMonths((old) =>
                              old.map((d, i) => (i === p ? month(d, n) : d)),
                            )
                          }
                        >
                          {n === 12 ? "»" : "›"}
                        </button>
                      ))}
                    </div>
                    <div className="bk-calendar-grid">
                      {["一", "二", "三", "四", "五", "六", "日"].map((d) => (
                        <span className="bk-weekday" key={d}>
                          {d}
                        </span>
                      ))}
                      {Array.from({ length: 42 }, (_, i) => {
                        const d = new Date(
                            m.getFullYear(),
                            m.getMonth(),
                            1 - offset + i,
                            12,
                          ),
                          v = iso(d),
                          a = parse(start),
                          b = parse(end),
                          edge =
                            v === (a ? iso(a) : "") || v === (b ? iso(b) : "");
                        return (
                          <button
                            type="button"
                            key={v}
                            aria-label={v}
                            aria-pressed={edge}
                            className={[
                              d.getMonth() !== m.getMonth() ? "outside" : "",
                              edge ? "endpoint" : "",
                              a && b && d >= a && d <= b ? "in-range" : "",
                              v === iso(new Date()) ? "today" : "",
                            ].join(" ")}
                            onClick={() => choose(d)}
                            onKeyDown={(e) => {
                              const shift: Record<string, number> = {
                                ArrowLeft: -1,
                                ArrowRight: 1,
                                ArrowUp: -7,
                                ArrowDown: 7,
                              };
                              if (e.key in shift) {
                                e.preventDefault();
                                const cells =
                                  e.currentTarget.parentElement?.querySelectorAll<HTMLButtonElement>(
                                    "button",
                                  );
                                cells?.[i + shift[e.key]]?.focus();
                              }
                            }}
                          >
                            {d.getDate()}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
            {error && (
              <div role="alert" className="bk-range-error">
                {error}
              </div>
            )}
            <footer>
              {[7, 14, 30, 90, 365].map((n) => (
                <button
                  key={n}
                  type="button"
                  onClick={() => {
                    const b = new Date(),
                      a = new Date(b);
                    a.setDate(b.getDate() - n + 1);
                    apply(iso(a), iso(b));
                  }}
                >
                  过去{n}天
                </button>
              ))}
              <span>
                {days && days > 0 ? `已选择${days}天` : "请选择起止日期"}
              </span>
              <button
                type="button"
                onClick={() => {
                  onChange("", "");
                  close();
                }}
              >
                清除日期
              </button>
            </footer>
          </div>,
          document.body,
        )}
    </>
  );
}
