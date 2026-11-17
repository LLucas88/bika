"""Synthetic zero-row contracts, not evidence the real source has no activity."""
import json
import pytest
from api_all import parse_api_all
from crm_parser import Reject
from test_multi_brand import other_brand


def empty():
    p=other_brand();d=next(d for d in p['datasets'] if d['tab']=='流失竞对')
    d.update(rows=[],total=0,sourceTotal=0,rowMetadata=[],source_empty=True,latestDateSelection=None,
             empty_query_proof={'version':1,'brand':'演示品牌甲','source_response_success':True,'source_visibility':True,
                                'source_count':0,'query_started_at':'2026-11-06T01:00:00Z',
                                'date_mode':'source_report_default','selected_date':None})
    return p,d


def test_verified_zero_retains_fields_and_proof():
    p,d=empty();s=parse_api_all(json.dumps(p).encode(),'900001','演示品牌甲')
    table=next(t for t in s if t['name']=='经营-流失竞对-点击后流向竞对明细')
    assert table['rows']==[] and table['headers']['source_empty'] is True
    assert table['headers']['names']==d['headers'] and table['headers']['empty_query_proof']==d['empty_query_proof']


def test_already_latest_exact_date_proof():
    p,d=empty()
    d['latestDateSelection']={'status':'already_latest','selectedDate':'202611'}
    d['empty_query_proof'].update(date_mode='explicit_selection',selected_date='202611')
    assert len(parse_api_all(json.dumps(p).encode(),'900001','演示品牌甲'))==36
    d['empty_query_proof']['selected_date']='202610'
    with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),'900001','演示品牌甲')


@pytest.mark.parametrize('case',['foreign','denied','failed','stale','future','count','columns','date','flag'])
def test_unproven_empty_rejected(case):
    p,d=empty();proof=d['empty_query_proof']
    if case=='foreign':proof['brand']='演示品牌丙'
    if case=='denied':proof['source_visibility']=False
    if case=='failed':proof['source_response_success']=False
    if case=='stale':proof['query_started_at']='2026-11-05T01:00:00Z'
    if case=='future':proof['query_started_at']='2026-11-07T01:00:00Z'
    if case=='count':proof['source_count']=1
    if case=='columns':d['sourceColumns']=[]
    if case=='date':d['latestDateSelection']={'status':'failed'}
    if case=='flag':d['source_empty']=False
    with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),'900001','演示品牌甲')


def headerless_wind():
    """Synthetic exception fixture; no previous business rows or source permissions."""
    p=other_brand();p['brand_name']='演示品牌乙'
    for table in p['datasets']:
        for row in table['rows']:
            for index,value in enumerate(row):
                if value=='演示品牌甲':row[index]='演示品牌乙'
                elif value=='900001':row[index]='900002'
        if table.get('source_query_proof'):table['source_query_proof']['brand']='演示品牌乙'
    d=next(table for table in p['datasets'] if table['tab']=='货品风向标')
    d.update(rows=[],total=0,sourceTotal=0,rowMetadata=[],sourceColumns=[],source_empty=True,
        cardId='mmrixdp46_3hllcb',latestDateSelection={'status':'already_latest','selectedDate':'202611'},
        schema_provenance={'kind':'verified_report_contract','contract_id':'wind-14-20261106',
                           'source_headers_returned':False,'notice':'字段来自已核验报表结构，本次源响应未返回表头'},
        empty_query_proof={'version':1,'brand':'演示品牌乙','source_response_success':True,'source_visibility':True,
                          'source_count':0,'query_started_at':'2026-11-06T01:00:00Z',
                          'date_mode':'explicit_selection','selected_date':'202611',
                          'widget_id':'mmrixdp46_3hllcb','dataset_id':90000004,
                          'field_guids':['mmrixefme_eo0m6n','mmrixej3g_8fz6xw','mmrixdx8q_tsnsfy','__pivotsigma__',
                                         'mmrixe1ue_o5g8en','mmrixui49_sin05l','mmrixfr97_nbgnr6','mmrixf0km_h8kvqw']})
    return p,d


def test_approved_headerless_empty_preserves_provenance_without_fabricating_columns():
    p,d=headerless_wind()
    result=parse_api_all(json.dumps(p).encode(),'900002','演示品牌乙')
    saved=next(s for s in result if s['name']=='货品-货品风向标-TOP50货品经营MTD')
    assert len(result)==36 and len(saved['headers']['names'])==14 and saved['rows']==[]
    assert saved['headers']['source_columns']==[]
    assert saved['headers']['schema_provenance']==d['schema_provenance']
    assert saved['headers']['source_empty'] is True


@pytest.mark.parametrize('case',['missing_provenance','kind','contract','notice','returned_headers','numeric_false',
                               'extra_provenance','widget','card','dataset','fields','reordered_fields','month','invalid_month',
                               'non_ascii_month','implicit_date','selection','foreign_brand','other_table','row','fake_columns',
                               'missing_proof','denied','query_failed','headers','header_order','extra_dimension','source_count_bool'])
def test_headerless_empty_exception_does_not_expand(case):
    p,d=headerless_wind();proof=d['empty_query_proof'];brand_id='900002';brand_name='演示品牌乙'
    if case=='missing_provenance':d.pop('schema_provenance')
    if case=='kind':d['schema_provenance']['kind']='inferred'
    if case=='contract':d['schema_provenance']['contract_id']='other'
    if case=='notice':d['schema_provenance']['notice']='source headers received'
    if case=='returned_headers':d['schema_provenance']['source_headers_returned']=True
    if case=='numeric_false':d['schema_provenance']['source_headers_returned']=0
    if case=='extra_provenance':d['schema_provenance']['extra']='unapproved'
    if case=='widget':proof['widget_id']='other'
    if case=='card':d['cardId']='other'
    if case=='dataset':proof['dataset_id']=0
    if case=='fields':proof['field_guids'][0]='other'
    if case=='reordered_fields':proof['field_guids'].reverse()
    if case in ('month','invalid_month','non_ascii_month'):
        value={'month':'2026-11','invalid_month':'202613','non_ascii_month':'２０２６１１'}[case]
        proof['selected_date']=value;d['latestDateSelection']['selectedDate']=value
    if case=='implicit_date':proof.update(date_mode='source_report_default',selected_date=None);d['latestDateSelection']=None
    if case=='selection':d['latestDateSelection']['selectedDate']='202610'
    if case=='foreign_brand':
        p=other_brand();brand_name='演示品牌甲';brand_id='900001';proof['brand']='演示品牌甲'
        p['datasets'][next(i for i,t in enumerate(p['datasets']) if t['tab']=='货品风向标')]=d
    if case=='other_table':
        other=next(t for t in p['datasets'] if t['tab']=='流失竞对')
        other.update(rows=[],total=0,sourceTotal=0,rowMetadata=[],sourceColumns=[],source_empty=True,
                     cardId=d['cardId'],latestDateSelection=d['latestDateSelection'],
                     schema_provenance=d['schema_provenance'],empty_query_proof=proof)
    if case=='row':d['rows']=[['fixture']*14];d['total']=d['sourceTotal']=1;d['rowMetadata']=[{'total':False}]
    if case=='fake_columns':d['sourceColumns']=[{'cells':[{'props':{'label':h,'hasPermission':True}}]} for h in d['headers']]
    if case=='missing_proof':d.pop('empty_query_proof')
    if case=='denied':proof['source_visibility']=False
    if case=='query_failed':proof['source_response_success']=False
    if case=='headers':d['headers'][0]='unapproved field'
    if case=='header_order':d['headers'].reverse()
    if case=='extra_dimension':d['dimensionColumnCount']=1
    if case=='source_count_bool':d['sourceTotal']=False
    with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),brand_id,brand_name)
