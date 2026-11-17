"""Whole-workbook storage: real workbook is evidence, mutations are fault fixtures."""
import os
from pathlib import Path

import pytest

from crm_parser import Reject
from workbook_snapshot import parse_workbook


@pytest.fixture
def sample():
    path = os.getenv('V4_REAL_SAMPLE', 'D:/HuaweiMoveData/Users/ExampleUser/Desktop/自动采集-20261013-110248-演示品牌丙.xlsx')
    if not Path(path).is_file():
        pytest.skip('real workbook path required')
    return Path(path).read_bytes()


def test_real_all_sheets_and_rows(sample):
    result = parse_workbook(sample, '9000003', '演示品牌丙')
    assert len(result) == 37
    assert sum(len(x['rows']) for x in result if x['name'] != '采集总览') == 10251
    by_name = {x['name']: x for x in result}
    assert len(by_name['CRM-品牌近60天日维度']['rows']) == 90
    assert by_name['T1-人群价格带']['headers'].count('近30天下单人数') > 1
    assert any(c.get('formula') for s in result for r in s['rows'] for c in r['cells'])


def test_wrong_brand_rejected(sample):
    with pytest.raises(Reject):
        parse_workbook(sample, '9999999', 'other brand')


def test_corrupt_rejected():
    with pytest.raises(Reject):
        parse_workbook(b'not an xlsx', '9000003', '演示品牌丙')
