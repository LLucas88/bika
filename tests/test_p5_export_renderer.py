from decimal import Decimal
from zipfile import ZipFile

from core.dashboards.export_worker import _safe_cell, _write_xlsx


def test_export_cells_escape_formulas_without_corrupting_numeric_values():
    assert _safe_cell("=1+2") == "'=1+2"
    assert _safe_cell("@SUM(A1:A2)") == "'@SUM(A1:A2)"
    assert _safe_cell(Decimal("-12.30")) == "-12.30"


def test_xlsx_is_a_valid_workbook_with_escaped_source_text(tmp_path):
    path = tmp_path / "report.xlsx"
    _write_xlsx(path, [{"widget": "=cmd()", "dimension": "store_id=店铺", "value": Decimal("12.30")}])
    with ZipFile(path) as archive:
        assert archive.testzip() is None
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
    assert "&#x27;=cmd()" in sheet or "'=cmd()" in sheet
    assert "store_id=店铺" in sheet
    assert "12.30" in sheet
