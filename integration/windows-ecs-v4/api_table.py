"""Versioned, isolated monthly API table contract. Values remain source strings."""

import json
from pathlib import Path
from datetime import datetime
from crm_parser import Reject


def parse_api_table(blob, brand_id, brand_name):
    try:

        def unique(pairs):
            result = {}
            for k, v in pairs:
                if k in result:
                    raise ValueError("duplicate")
                result[k] = v
            return result

        x = json.loads(
            blob, object_pairs_hook=unique, parse_constant=lambda _: (_ for _ in ()).throw(ValueError())
        )
        if set(x) != {
            "schema_version",
            "test_only",
            "source_kind",
            "brand_name",
            "captured_at",
            "columns",
            "rows",
            "row_count",
            "precision",
        }:
            raise ValueError()
        if (
            type(x["schema_version"]) is not int
            or x["schema_version"] != 1
            or x["test_only"] is not True
            or x["source_kind"] != "quark_observed_widget"
            or x["precision"] != "source_unchanged"
            or brand_id != "9000003"
            or brand_name != "演示品牌丙"
            or x["brand_name"] != brand_name
        ):
            raise ValueError()
        if datetime.fromisoformat(x["captured_at"].replace("Z", "+00:00")).utcoffset() is None:
            raise ValueError()
        title = "经营-生意-月度生意"
        expected = json.loads(Path(__file__).with_name("workbook-contract.json").read_text(encoding="utf-8"))[
            "sheets"
        ][title]
        columns = x["columns"]
        if len(columns) != len(expected):
            raise ValueError()
        for c, label in zip(columns, expected):
            if (
                len(c["cells"]) != 1
                or c["cells"][0]["props"]["label"] != label
                or c["cells"][0]["props"].get("hasPermission") is not True
            ):
                raise ValueError()
        rows = x["rows"]
        if type(x["row_count"]) is not int or x["row_count"] != len(rows) or not 1 <= len(rows) <= 10000:
            raise ValueError()
        for row in rows:
            if len(row) != len(columns) or row[0].get("v") != brand_name:
                raise ValueError()
            for c in row:
                if (
                    set(c) != {"v"}
                    or c["v"] is not None
                    and (not isinstance(c["v"], str) or len(c["v"]) > 10000)
                ):
                    raise ValueError()
        return [
            {
                "name": title,
                "headers": columns,
                "merges": [],
                "metadata": False,
                "rows": [{"row_number": i + 2, "cells": r} for i, r in enumerate(rows)],
            }
        ]
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError):
        raise Reject("invalid_api_table_contract") from None
