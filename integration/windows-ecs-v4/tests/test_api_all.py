"""Synthetic structural fixtures; real full-table acceptance is separate."""
import json
from pathlib import Path
import pytest
from api_all import parse_api_all
from crm_parser import Reject

def payload():
    contract=json.loads(Path('quark-all-contract.json').read_text(encoding='utf-8'))['tables']
    ds=[]
    for t in contract:
        t={**t,'headers':t.get('api_headers',t['headers'])}
        row=['fixture' for _ in t['headers']]
        for i,h in enumerate(t['headers']):
            if h in ('品牌名','饿品牌名','饿了么品牌名称') or h.endswith('_品牌名'):row[i]='演示品牌丙'
            if h in ('品牌ID','品牌id','饿品牌ID','CRM品牌ID') or h.endswith('_品牌ID'):row[i]='9000003'
            if h=='发券日期':row[i]='2026-08-14 00:00:00'
        ds.append({**{k:t[k] for k in ('section','tab','title','headers')},'rows':[row],
            'status':'complete','total':1,'extractionMethod':'quark_api','precision':'source_unchanged',
            'rowMetadata':[{'total':False}],'sourceTotal':1,
            'sourceColumns':[{'cells':[{'props':{'label':h,'hasPermission':True}}]} for h in t['headers']]})
    for d in ds:
        if d['tab']=='精准营销':
            d.update(source_schema_version=2,source_empty=False,
                latestDateSelection={'status':'selected','presetText':'过去365天','selectedDate':'20251106~20261105','label':'精准营销发券日期','reason':''},
                source_query_proof={'version':1,'brand':'演示品牌丙','filter_header':'发券日期','date_start':'2025-11-06','date_end':'2026-11-05',
                'source_response_success':True,'source_visibility':True,'query_started_at':'2026-11-06T01:00:00Z'})
        if d['tab']=='竞对运营效率':
            d['competitorCoverage']={'available':['fixture'],'processed':['fixture'],'empty':[]}
            d['slices']=[{'dimensions':['fixture'],'total':1,'rows':1,'status':'complete'}]
    return {'schema_version':1,'test_only':True,'brand_name':'演示品牌丙','captured_at':'2026-11-06T01:30:00Z','datasets':ds}

def empty_payload():
    p=payload();d=next(d for d in p['datasets'] if d['tab']=='精准营销')
    d.update(rows=[],total=0,sourceTotal=0,rowMetadata=[],source_empty=True)
    return p,d

def test_verified_empty_precision_retains_all_fields():
    p,d=empty_payload();s=parse_api_all(json.dumps(p).encode(),'9000003','演示品牌丙')
    table=next(t for t in s if t['name']=='营销-精准营销')
    assert len(table['headers']['names'])==30 and table['rows']==[] and table['headers']['source_empty'] is True

@pytest.mark.parametrize('bad',['missing_proof','wrong_brand','old_range','stale_proof','denied','wrong_empty_flag','other_empty','legacy_duplicate','boolean_version','future_proof'])
def test_empty_does_not_weaken_completeness(bad):
    p,d=empty_payload()
    if bad=='missing_proof':d.pop('source_query_proof')
    if bad=='wrong_brand':d['source_query_proof']['brand']='other'
    if bad=='old_range':d['source_query_proof']['date_start']='2026-10-06'
    if bad=='stale_proof':d['source_query_proof']['query_started_at']='2026-11-05T01:00:00Z'
    if bad=='denied':d['sourceColumns'][0]['cells'][0]['props']['hasPermission']=False
    if bad=='wrong_empty_flag':d['source_empty']=False
    if bad=='other_empty':p['datasets'][0].update(rows=[],total=0,sourceTotal=0,rowMetadata=[])
    if bad=='legacy_duplicate':
        old=json.loads(json.dumps(d));t=next(t for t in json.loads(Path('quark-all-contract.json').read_text())['tables'] if t['tab']=='精准营销')
        old.update(headers=t['legacy_headers'],rows=[['fixture']*29],total=1,sourceTotal=1,rowMetadata=[{'total':False}])
        old['sourceColumns']=[{'cells':[{'props':{'label':h,'hasPermission':True}}]} for h in old['headers']]
        for k in ('source_schema_version','source_empty','source_query_proof'):old.pop(k)
        p['datasets'][0]=old
    if bad=='boolean_version':d['source_query_proof']['version']=True
    if bad=='future_proof':d['source_query_proof']['query_started_at']='2026-11-07T01:00:00Z'
    with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),'9000003','演示品牌丙')

def test_legacy_precision_contract_still_readable():
    p=payload();d=next(d for d in p['datasets'] if d['tab']=='精准营销')
    t=next(t for t in json.loads(Path('quark-all-contract.json').read_text())['tables'] if t['tab']=='精准营销')
    d['headers']=t.get('legacy_api_headers',t['legacy_headers'])
    d['rows']=[['fixture']*len(d['headers'])]
    d['sourceColumns']=[{'cells':[{'props':{'label':h,'hasPermission':True}}]} for h in d['headers']]
    for k in ('source_schema_version','source_empty','source_query_proof'):d.pop(k)
    assert len(parse_api_all(json.dumps(p).encode(),'9000003','演示品牌丙'))==36

def test_all_tables():
    assert len(parse_api_all(json.dumps(payload()).encode(),'9000003','演示品牌丙'))==36

@pytest.mark.parametrize('case',['known_source_name','foreign_id','foreign_name','out_of_range_date'])
def test_current_precision_source_identity_and_dates(case):
    p=payload();d=next(d for d in p['datasets'] if d['tab']=='精准营销');row=d['rows'][0]
    row[d['headers'].index('饿了么品牌名称')]='演示品牌丙门店'
    if case=='foreign_id':row[d['headers'].index('品牌id')]='999'
    if case=='foreign_name':row[d['headers'].index('饿了么品牌名称')]='其他品牌店'
    if case=='out_of_range_date':row[d['headers'].index('发券日期')]='2020-01-01 00:00:00'
    if case=='known_source_name':
        sheets=parse_api_all(json.dumps(p).encode(),'9000003','演示品牌丙')
        s=next(s for s in sheets if s['name']=='营销-精准营销')
        assert s['rows'][0]['cells'][d['headers'].index('饿了么品牌名称')]['v']=='演示品牌丙门店'
    else:
        with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),'9000003','演示品牌丙')

@pytest.mark.parametrize('bad',['missing','duplicate','headers','width','brand','method','production','foreign_row','metadata','row_kind'])
def test_fail_closed(bad):
    p=payload()
    if bad=='missing':p['datasets'].pop()
    if bad=='duplicate':p['datasets'][-1]=p['datasets'][0]
    if bad=='headers':p['datasets'][0]['headers'][0]='invented'
    if bad=='width':p['datasets'][0]['rows'][0].pop()
    if bad=='brand':p['brand_name']='other'
    if bad=='method':p['datasets'][0]['extractionMethod']='copy'
    if bad=='production':p['test_only']=False
    if bad=='foreign_row':p['datasets'][0]['rows'][0][0]='other'
    if bad=='metadata':p['datasets'][0]['sourceColumns'][0]['cells'][0]['props']['label']='other'
    if bad=='row_kind':p['datasets'][0]['rowMetadata']=[]
    with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),'9000003','演示品牌丙')
