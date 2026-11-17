"""Schema fault fixtures are synthetic; real workbook test uses its original bytes."""
import io
import json
import os
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import crm_parser as p


def workbook(rows=None, headers=None):
    headers = headers or p.HEADERS
    rows = rows or [['20261012', '999991', 'Test fixture', '12.34'] + ['1'] * 21]
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr('xl/workbook.xml', '<workbook xmlns="'+p.NS+'" xmlns:r="'+p.REL+'"><sheets><sheet name="'+p.SHEET+'" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        cells = []
        for rn, row in enumerate([headers] + rows, 1):
            cs = []
            for col, value in enumerate(row):
                letter = chr(65+col)
                if rn == 1 or col < 3:
                    cs.append(f'<c r="{letter}{rn}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
                else:
                    cs.append(f'<c r="{letter}{rn}"><v>{escape(value)}</v></c>')
            cells.append(f'<row r="{rn}">'+''.join(cs)+'</row>')
        z.writestr('xl/worksheets/sheet1.xml', '<worksheet xmlns="'+p.NS+'"><sheetData>'+''.join(cells)+'</sheetData></worksheet>')
    return stream.getvalue()


def test_numeric_exact_and_schema():
    result = p.parse(workbook(), '999991', 'Test fixture')
    assert len(result) == 1
    assert json.loads(result[0]['metrics'])['净G'] == 12.34
    assert '会员月活' in json.loads(result[0]['metrics'])
    with pytest.raises(p.Reject):
        p.parse(workbook(headers=p.HEADERS[:-1]+['unknown']), '999991', 'Test fixture')


@pytest.mark.parametrize('col,value', [(0,'20260230'),(1,'111'),(2,'Other'),(3,'NaN'),(4,'1.2'),(5,'-'),(22,'1.1')])
def test_invalid_rows_reject_whole_batch(col, value):
    row = ['20261012', '999991', 'Test fixture', '12.34'] + ['1']*21
    row[col] = value
    with pytest.raises(p.Reject):
        p.parse(workbook([row]), '999991', 'Test fixture')


def test_duplicate_day_rejected():
    row = ['20261012', '999991', 'Test fixture', '12.34'] + ['1']*21
    with pytest.raises(p.Reject):
        p.parse(workbook([row,row]), '999991', 'Test fixture')


