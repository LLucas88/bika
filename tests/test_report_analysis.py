import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('report_analysis', Path(__file__).parents[1] / 'integration/report-lab/analysis.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def sample():
    def row(n, vals):
        return {'row_number': n, 'cells': [{'value': v, 'type': 'n' if i > 1 else 's'} for i, v in enumerate(vals)]}
    return {'name': 'CRM运营-品牌近60天日维度', 'headers': ['统计日期', '城市', '订单量', '会员净G占比'],
            'status': 'available', 'merges': [], 'rows': [row(1, ['统计日期', '城市', '订单量', '会员净G占比']),
                row(2, ['20260701', '甲', '100.001', '0.25']), row(3, ['20260701', '乙', None, '0.75']),
                row(4, ['20260702', '甲', '150', '0.5'])]}


def test_catalog_excludes_dates_and_identifiers():
    catalog = module.catalog(sample())
    assert [x['index'] for x in catalog['metrics']] == [2, 3]
    assert catalog['version'] == 'source-observation-v1'


def test_ratios_and_duplicate_dates_are_not_aggregated():
    result = module.analyze(sample(), 0, 3)
    assert [p['value'] for p in result['points']] == ['0.25', '0.75', '0.5']
    assert result['aggregation'] == 'none'
    assert result['comparison']['status'] == 'unavailable'


def test_filter_precision_null_and_ranking():
    result = module.analyze(sample(), 1, 2, date_from='2026-07-01', date_to='2026-07-01', order='value_desc')
    assert [p['value'] for p in result['points']] == ['100.001', None]
    assert result['points'][0]['row_number'] == 2


@pytest.mark.parametrize('dimension,metric', [(0, 0), (0, 999), (-1, 2)])
def test_unapproved_fields_rejected(dimension, metric):
    with pytest.raises(ValueError):
        module.analyze(sample(), dimension, metric)


def test_invalid_range_and_row_limit():
    with pytest.raises(ValueError):
        module.analyze(sample(), 0, 2, date_from='2026-07-02', date_to='2026-07-01')
    with pytest.raises(ValueError):
        module.analyze(sample(), 0, 2, limit=1001)


def test_failed_source_never_returns_zero():
    sheet = sample()
    sheet['status'] = 'source_failed'
    result = module.analyze(sheet, 0, 2)
    assert result['points'] == []
    assert result['status'] == 'source_failed'
