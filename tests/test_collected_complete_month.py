"""Complete-month selection and source-null evidence, no invented member values."""
import sys
from pathlib import Path
sys.path[:0]=[str(Path(__file__).parents[1]/p) for p in ['integration/cloud-reader','integration/report-lab','integration/windows-ecs-v4']]
from collected_reports import adapt_document,present_collected

def doc(name, headers, values, captured='2026-11-17T01:00:00Z'):
    return adapt_document({'sheet_name':name,'headers':{'names':headers},'row_count':len(values)},
        [{'row_number':i+2,'cells':[{'v':v} for v in row]} for i,row in enumerate(values)],'batch',captured)

def sources(captured='2026-11-17T01:00:00Z'):
    return [doc('经营-生意-月度生意',['品牌名','统计月份','日均订单数'],
        [['合成甲','202510','80'],['合成甲','202609','100'],['合成甲','202610','120'],['合成甲','202611','55']],captured),
        doc('CRM-品牌月维度',['品牌名','统计月份','新会员当月下单ARPU','会员活跃率'],
        [['合成甲','202610','28.096527490698637','0.365035452749041'],['合成甲','202611',None,None]],captured)]

def test_default_is_latest_closed_source_month_and_members_use_same_month():
    r=present_collected(sources(),'合成甲',None)
    assert r['period']=='202610'
    assert r['overview']['日均订单数']['comparisons']['mom']['display']=='+20.00%'
    assert r['overview']['日均订单数']['comparisons']['yoy']['display']=='+50.00%'
    assert r['members']['新会员当月下单ARPU']['value']=='28.096527490698637'
    assert r['members']['会员活跃率']['period']=='202610'

def test_explicit_partial_month_preserves_nulls_and_explains_them():
    r=present_collected(sources(),'合成甲','202611')
    assert r['period']=='202611'
    assert r['members']['新会员当月下单ARPU']['value'] is None
    assert r['members']['新会员当月下单ARPU']['reason']=='源字段为空'
    assert r['overview']['日均订单数']['comparisons']['mom']['status']=='unavailable'

def test_unknown_capture_and_only_partial_month_never_default_to_partial():
    for docs in [sources('invalid'),[doc('经营-生意-月度生意',['品牌名','统计月份','日均订单数'],[['合成甲','202611','1']])]]:
        r=present_collected(docs,'合成甲',None)
        assert r['period'] is None and r['overview']=={}
        assert 'no_complete_month' in r['warnings']

def test_crm_missing_selected_month_does_not_silently_use_another_period():
    docs=sources();docs[1]['rows']=docs[1]['rows'][:2]
    r=present_collected(docs,'合成甲','202611')
    assert r['members']=={} and r['member_status']['reason']=='该月无会员数据'
    assert r['member_status']['available_periods']==['202610']

def test_closed_month_selection_is_scoped_to_brand_and_fixed_capture():
    docs=sources('2026-10-31T15:59:59Z')
    assert present_collected(docs,'合成甲',None)['period']=='202609'
    docs=sources('2026-10-31T16:00:00Z')
    assert present_collected(docs,'合成甲',None)['period']=='202610'
