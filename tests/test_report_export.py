import sys
from pathlib import Path
import csv
import io

sys.path.insert(0, str(Path(__file__).parents[1] / "integration/report-lab"))
from presentation import csv_export


def test_csv_export_guards_formula_injection_and_preserves_zero_and_missing():
    sheet = {
        "rows": [
            {
                "cells": [
                    {"value": '=HYPERLINK("bad")'},
                    {"value": "0"},
                    {"value": None},
                    {"value": "甲,乙"},
                    {"value": "\n@cmd"},
                ]
            }
        ]
    }
    rows = list(csv.reader(io.StringIO(csv_export(sheet))))
    assert rows == [['\'=HYPERLINK("bad")', "0", "", "甲,乙", "'\n@cmd"]]
