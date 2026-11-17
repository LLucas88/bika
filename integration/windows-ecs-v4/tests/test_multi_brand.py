"""Synthetic cross-brand contracts. Real source acceptance is separate."""
import json
import pytest
from api_all import parse_api_all
from crm_parser import Reject
from test_api_all import payload


def other_brand():
    p=payload()
    p['brand_name']='演示品牌甲'
    for d in p['datasets']:
        for row in d['rows']:
            for i,v in enumerate(row):
                if v=='演示品牌丙':row[i]='演示品牌甲'
                if v=='9000003':row[i]='900001'
        if d.get('source_query_proof'):d['source_query_proof']['brand']='演示品牌甲'
    return p


def test_new_brand_full_contract():
    assert len(parse_api_all(json.dumps(other_brand()).encode(),'900001','演示品牌甲'))==36


@pytest.mark.parametrize('change',['route','row','proof','unknown','eleme_column','crm_column'])
def test_brand_mixing_rejected(change):
    p=other_brand();bid,name='900001','演示品牌甲'
    if change=='route':bid,name='9000003','演示品牌丙'
    if change=='row':p['datasets'][0]['rows'][0][0]='演示品牌丙'
    if change=='proof':next(d for d in p['datasets'] if d['tab']=='精准营销')['source_query_proof']['brand']='演示品牌丙'
    if change=='unknown':bid='999'
    if change in ('eleme_column','crm_column'):
        h='饿品牌ID' if change=='eleme_column' else 'CRM品牌ID'
        d=next(d for d in p['datasets'] if h in d['headers'])
        d['rows'][0][d['headers'].index(h)]='9000003'
    with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),bid,name)


def test_observed_demographics_variant_retains_own_fields():
    from pathlib import Path
    p=other_brand();d=next(d for d in p['datasets'] if d['tab']=='性别年龄段')
    t=next(t for t in json.loads(Path('quark-all-contract.json').read_text(encoding='utf8'))['tables'] if t['tab']=='性别年龄段')
    v=t['source_variants'][0]
    d.update(title=v['title'],headers=v['headers'],rows=[['fixture']*len(v['headers'])],
             sourceColumns=[{'cells':[{'props':{'label':h,'hasPermission':True}}]} for h in v['headers']])
    d['rows'][0][1:3]=['900001','演示品牌甲']
    saved=next(s for s in parse_api_all(json.dumps(p).encode(),'900001','演示品牌甲') if s['name']=='经营-性别年龄段')
    assert saved['headers']['names']==v['headers'] and saved['headers']['source_title']=='近30天统计'
    assert saved['headers']['contract_variant']==v['contract_variant']
