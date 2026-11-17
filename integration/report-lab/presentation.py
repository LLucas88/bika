"""Bika presentation v1: source values only. No inferred rates, totals or comparisons."""

import csv
import io
import re
from typing import Literal
from pydantic import BaseModel
from analysis import catalog, source_date


class Change(BaseModel):
    status: Literal['available', 'unavailable']
    value: str | None
    display: str
    reason: str | None
    baseline_period: str
    unit: Literal['relative_change', 'percentage_point']
    version: Literal['source-monthly-change-v1']


class Observation(BaseModel):
    value: str | None
    display: str | None = None
    source: str
    period: str | None
    snapshot_id: str | None = None
    comparison: Literal["unavailable"] = "unavailable"
    comparisons: dict[str, Change] | None = None
    reason: str | None = None


class Trend(BaseModel):
    period: str
    values: dict[str, str | None]
    displays: dict[str, str] | None = None
    comparisons: dict[str, dict[str, Change]] | None = None


class TrustPoint(BaseModel):
    label: str
    value: str | None


class Source(BaseModel):
    status: str
    snapshot_id: str | None = None
    imported_at: str | None = None


class Comparison(BaseModel):
    status: Literal["available", "unavailable"]
    reason: str


class MemberStatus(BaseModel):
    reason: str | None = None
    available_periods: list[str]


class PresentationView(BaseModel):
    version: Literal["source-presentation-v1"]
    test_only: Literal[True]
    aggregation: Literal["none"]
    brand: str | None
    brands: list[str]
    period: str | None
    periods: list[str]
    overview: dict[str, Observation]
    members: dict[str, Observation]
    member_status: MemberStatus | None = None
    trends: list[Trend]
    trust: list[TrustPoint]
    trust_date: str | None
    regions: list[dict[str, str | None]]
    activities: dict[str, list[dict[str, str | None]]]
    comparison: Comparison
    comparison_version: Literal['source-monthly-change-v1'] | None = None
    warnings: list[str]
    sources: dict[str, Source]


def csv_export(sheet):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    for row in sheet["rows"]:
        values = []
        for cell in row["cells"]:
            value = cell.get("value") or ""
            if value.startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
                value = "'" + value
            values.append(value)
        writer.writerow(values)
    return output.getvalue()


VERSION = "source-presentation-v1"
MONTHLY = "经营-月度生意"
MEMBERS = "CRM运营-品牌月维度"
TRUST = "TRUST1.0诊断-人群资产占比"
REGIONS = "CRM运营-品牌X城市CRM"
GIFTS = "会员营销活动-开卡礼核销明细-月"
DISHES = "会员营销活动-会员特价菜核销明细-月"


def records(sheet):
    if not sheet or sheet["status"] != "available":
        return []
    info = catalog(sheet)
    labels = [f["label"] for f in info["fields"]]
    if len(labels) != len(set(labels)):
        return []  # Ambiguous source headers must never select an arbitrary column.
    return [
        {label: cell.get("value") for label, cell in zip(labels, r["cells"])}
        for r in sheet["rows"][info["header_rows"] :]
    ]


def period_of(row):
    raw = next((row.get(k) for k in ("统计月份", "统计日期", "月份") if row.get(k)), "")
    day = source_date(raw)
    return day.strftime('%Y%m') if day else None


def brand_of(row):
    return next((row.get(k) for k in ("品牌名", "品牌", "饿品牌名") if row.get(k)), None)


def present(documents, brand=None, period=None, *, complete_month=False):
    names = [d["name"].strip() for d in documents]
    if len(names) != len(set(names)):
        raise ValueError("ambiguous_snapshot")
    sources = dict(zip(names, documents))
    month_rows = records(sources.get(MONTHLY))
    brands = sorted({brand_of(r) for r in month_rows if brand_of(r)})
    if brand is not None and brand not in brands:
        raise ValueError("unknown_brand")
    brand = brand or next(iter(brands), None)
    scoped = [r for r in month_rows if brand_of(r) == brand]
    periods = sorted({period_of(r) for r in scoped if period_of(r)}, reverse=True)
    if period is not None and not re.fullmatch(r"\d{4}(0[1-9]|1[0-2])", period):
        raise ValueError("invalid_month")
    warnings = []
    if period is None:
        if complete_month:
            from monthly_comparisons import cutoff
            capture_month = cutoff(sources.get(MONTHLY, {}).get('imported_at'))
            period = next((p for p in periods if capture_month and p < capture_month), None)
            if period is None:
                warnings.append('no_complete_month')
        else:
            period = next(iter(periods), None)

    def chosen(name):
        if period is None:
            return []
        return [r for r in records(sources.get(name)) if brand_of(r) == brand and period_of(r) == period]

    def single(name):
        rows = chosen(name)
        if len(rows) != 1:
            if len(rows) > 1:
                warnings.append("ambiguous_month" if name == MONTHLY else "ambiguous_source:" + name)
            return {}
        sheet = sources[name]
        metrics = {f["label"] for f in catalog(sheet)["metrics"]}
        return {
            k: {
                "value": v,
                "source": name,
                "period": period,
                "snapshot_id": sheet.get("snapshot_id"),
                "comparison": "unavailable",
                "reason": "源字段为空" if v in (None, '') else None,
            }
            for k, v in rows[0].items()
            if k in metrics
        }

    overview, members = single(MONTHLY), single(MEMBERS)
    year_rows = [r for r in scoped if period and (period_of(r) or "").startswith(period[:4])]
    keys = [period_of(r) for r in year_rows]
    trends = []
    if len(keys) == len(set(keys)):
        metric_labels = (
            {f["label"] for f in catalog(sources[MONTHLY])["metrics"]} if MONTHLY in sources else set()
        )
        trends = [
            {"period": period_of(r), "values": {k: v for k, v in r.items() if k in metric_labels}}
            for r in sorted(year_rows, key=period_of)
        ]
    elif "ambiguous_month" not in warnings:
        warnings.append("ambiguous_month")

    trust_rows = chosen(TRUST)
    latest = max((r.get("统计日期") or "" for r in trust_rows), default="")
    trust_rows = [r for r in trust_rows if r.get("统计日期") == latest]
    labels = [r.get("本月TRUST标签") for r in trust_rows]
    trust = []
    if len(labels) == len(set(labels)):
        trust = [{"label": r["本月TRUST标签"], "value": r.get("用户占比")} for r in trust_rows]
    else:
        warnings.append("ambiguous_trust")

    regions = chosen(REGIONS)
    if len({r.get("城市") for r in regions}) != len(regions):
        regions = []
        warnings.append("ambiguous_regions")

    def activities(name):
        return chosen(name)[:100]  # No cross-grain aggregation; table explicitly bounded.

    return {
        "version": VERSION,
        "test_only": True,
        "aggregation": "none",
        "brand": brand,
        "brands": brands,
        "period": period,
        "periods": periods,
        "overview": overview,
        "members": members,
        "member_status": {
            "reason": None if members else ('会员源表不可用' if sources.get(MEMBERS, {}).get('status') != 'available' else '该月无会员数据'),
            "available_periods": sorted({period_of(r) for r in records(sources.get(MEMBERS)) if brand_of(r) == brand and period_of(r)}, reverse=True),
        },
        "trends": trends,
        "trust": trust,
        "trust_date": latest or None,
        "regions": regions,
        "activities": {"gifts": activities(GIFTS), "dishes": activities(DISHES)},
        "comparison": {"status": "unavailable", "reason": "尚未确认完整可比周期，不自动计算同比环比"},
        "warnings": warnings,
        "sources": {
            name: {
                "status": s["status"],
                "snapshot_id": s.get("snapshot_id"),
                "imported_at": s.get("imported_at"),
            }
            for name, s in sources.items()
        },
    }
