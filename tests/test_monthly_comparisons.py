from pathlib import Path
import sys
from decimal import Decimal
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / 'integration/report-lab'))
from test_report_presentation import sheet
from presentation import present
from monthly_comparisons import attach_comparisons


def build(rows, period='202601', captured='2026-03-02T00:00:00Z'):
    d = sheet('经营-月度生意', ['品牌名', '统计月份', '日均订单数', 'p1'], rows)
    for row in d['rows'][1:]:
        for cell in row['cells'][2:]:
            cell['type']='n' if cell['value'] is not None else 's'
    d['imported_at'] = captured
    result = present([d], '合成甲', period)
    attach_comparisons(result, [d])
    return result


def test_server_compares_cross_year_and_percent_points_without_rounding_inputs():
    r = build([['合成甲','202501','80','0.2'], ['合成甲','202512','100','0.1'], ['合成甲','202601','120.25','0.1234'], ['合成乙','202512','999','0.9']])
    c = r['overview']['日均订单数']['comparisons']
    assert c['mom']['value'] == '0.2025' and c['mom']['display'] == '+20.25%'
    assert c['yoy']['display'] == '+50.31%'
    assert r['overview']['p1']['comparisons']['mom']['display'] == '+2.34 个百分点'
    assert r['overview']['p1']['value'] == '0.1234'
    assert r['comparison_version'] == 'source-monthly-change-v1'
    assert r['trends'][0]['comparisons']['日均订单数'] == c


@pytest.mark.parametrize('base,reason', [('0','基期为零'), (None,'基期缺失'), ('NaN','基期非数值')])
def test_unavailable_baselines_never_become_zero_growth(base, reason):
    r=build([['合成甲','202512',base,'.1'],['合成甲','202601','12','.2']])
    c=r['overview']['日均订单数']['comparisons']['mom']
    assert c['status']=='unavailable' and c['value'] is None and c['reason']==reason


def test_partial_month_blocks_all_comparisons_but_closed_history_has_rates():
    r=build([['合成甲','202601','10','.1'],['合成甲','202602','20','.2'],['合成甲','202603','5','.15']], '202603')
    assert r['overview']['日均订单数']['comparisons']['mom']['reason']=='未完整月，缺少同进度基期'
    assert r['trends'][1]['comparisons']['日均订单数']['mom']['display']=='+100.00%'


def test_missing_and_duplicate_months_do_not_select_nearest_or_first():
    r=build([['合成甲','202510','10','.1'],['合成甲','202601','20','.2']])
    assert r['overview']['日均订单数']['comparisons']['mom']['reason']=='缺少基期月份'
    r=build([['合成甲','202512','10','.1'],['合成甲','202512','11','.1'],['合成甲','202601','20','.2']])
    assert r['overview']['日均订单数']['comparisons']['mom']['reason']=='基期月份存在重复记录'


def test_capture_cutoff_is_fixed_batch_local_calendar_not_wall_clock():
    rows=[['合成甲','202512','10','.1'],['合成甲','202601','20','.2']]
    r=build(rows,captured='2026-01-31T15:59:59Z')
    assert r['overview']['日均订单数']['comparisons']['mom']['status']=='unavailable'
    r=build(rows,captured='2026-01-31T16:00:00Z')
    assert r['overview']['日均订单数']['comparisons']['mom']['display']=='+100.00%'


def test_unknown_capture_and_missing_source_never_fabricate_rates():
    r=build([['合成甲','202512','10','.1'],['合成甲','202601','20','.2']],captured='')
    assert r['overview']['日均订单数']['comparisons']['mom']['reason']=='未知采集时间'
    r=build([['合成甲','202512','10','.1']],period='202601')
    assert r['overview']=={}


def test_decimal_computation_preserves_small_changes_and_negative_base_formula():
    r=build([['合成甲','202512','-100','.1'],['合成甲','202601','-80','.2']])
    assert Decimal(r['overview']['日均订单数']['comparisons']['mom']['value'])==Decimal('-.2')
