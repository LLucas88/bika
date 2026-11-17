"""Presentation contract: real source observations, never prototype figures."""

from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "integration/report-lab"))
from presentation import present  # noqa: E402


def sheet(name, headers, rows, status="available"):
    def row(n, values):
        return {
            "row_number": n,
            "cells": [
                {
                    "value": None if v is None else str(v),
                    "type": "n" if isinstance(v, (int, float)) else "s",
                    "formula": None,
                }
                for v in values
            ],
        }

    return {
        "name": name,
        "headers": headers,
        "merges": [],
        "status": status,
        "snapshot_id": "synthetic",
        "rows": [row(1, headers)] + [row(i + 2, r) for i, r in enumerate(rows)],
    }


def docs():
    return [
        sheet(
            "经营-月度生意",
            ["品牌名", "统计月份", "当月累计净GMV", "日均净GMV", "日均订单数", "p1"],
            [
                ["合成甲", "202606", 120, 4, 3, 0.2],
                ["合成甲", "202607", None, 8, 5, 0.4],
                ["合成乙", "202607", 900, 30, 7, 0.1],
            ],
        ),
        sheet(
            "CRM运营-品牌月维度",
            ["品牌名", "统计月份", "会员净G占比"],
            [["合成甲", "202606", 0.2], ["合成甲", "202607", 0.3]],
        ),
    ]


def test_approved_brand_and_latest_month_preserve_missing_and_ratios():
    d = present(docs(), "合成甲", "202607")
    assert d["brand"] == "合成甲" and d["period"] == "202607"
    assert d["overview"]["当月累计净GMV"]["value"] is None
    assert d["overview"]["p1"]["value"] == "0.4"
    assert d["members"]["会员净G占比"]["value"] == "0.3"
    assert d["comparison"]["status"] == "unavailable"
    assert d["overview"]["当月累计净GMV"]["source"] == "经营-月度生意"


def test_year_series_is_ordered_without_cross_brand_aggregation():
    d = present(docs(), "合成甲", "202607")
    assert [p["period"] for p in d["trends"]] == ["202606", "202607"]
    assert d["trends"][0]["values"]["当月累计净GMV"] == "120"
    assert d["trends"][1]["values"]["当月累计净GMV"] is None


def test_duplicate_period_is_ambiguous_not_sum_or_first_row():
    d = docs()
    d[0]["rows"].append(d[0]["rows"][2])
    result = present(d, "合成甲", "202607")
    assert result["overview"] == {} and result["trends"] == []
    assert "ambiguous_month" in result["warnings"]


def test_missing_period_does_not_fall_back_to_other_month():
    d = present(docs(), "合成甲", "202605")
    assert d["overview"] == {} and d["members"] == {}


def test_unknown_brand_rejected_and_failed_source_not_read():
    with pytest.raises(ValueError):
        present(docs(), "其他", "202607")
    d = docs()
    d[1]["status"] = "source_failed"
    assert present(d, "合成甲", "202607")["members"] == {}


@pytest.mark.parametrize("period", ["202613", "202600", "2026-07", "<script>"])
def test_invalid_month_rejected(period):
    with pytest.raises(ValueError):
        present(docs(), "合成甲", period)


def test_duplicate_source_rejected():
    with pytest.raises(ValueError):
        present(docs() + [docs()[0]], "合成甲", "202607")


def test_trust_duplicate_labels_not_summed_or_normalized():
    d = docs() + [
        sheet(
            "TRUST1.0诊断-人群资产占比",
            ["品牌名", "统计日期", "本月TRUST标签", "用户占比"],
            [["合成甲", "20260701", "R互动", 0.2], ["合成甲", "20260701", "R互动", 0.4]],
        )
    ]
    assert present(d, "合成甲", "202607")["trust"] == []
