"""Synthetic scheduler proof: no one-brand completion can skip other brands."""
from datetime import datetime, timezone
from pathlib import Path
from cloud_multi_daily import run_brands, brand_root


def test_independent_brand_skip_and_failure():
    entries=[{'source_brand_id':'9000003','brand_name':'演示品牌丙'},
             {'source_brand_id':'900001','brand_name':'演示品牌甲'},
             {'source_brand_id':'900002','brand_name':'演示品牌乙'}]
    now=datetime.now(timezone.utc)
    iso=now.strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    status={'status':'exported','test_only':True,'brand':'演示品牌丙','plan_version':2,'table_count':36,
            'completed_chunks':17,'total_chunks':17,'started_at':iso,'completed_at':iso}
    states={'9000003':status};calls=[];reports=[]
    def collect(e):
        calls.append(e['source_brand_id'])
        if e['source_brand_id']=='900001':return 2
        states[e['source_brand_id']]={**status,'brand':e['brand_name']};return 0
    assert run_brands(entries,lambda e:states.get(e['source_brand_id'],{}),collect,now,lambda r:reports.append(list(r)))==2
    assert calls==['900001','900002']
    assert [r['result'] for r in reports[-1]]==['already_exported_today','failed','exported']


def test_state_paths_separate_and_traversal_rejected():
    import pytest
    root=Path('/fixture')
    assert brand_root(root,'9000003')!=brand_root(root,'900001')
    with pytest.raises(ValueError):brand_root(root,'../secrets')


def test_approved_partial_is_not_full_and_skips_only_same_day():
    now=datetime.now(timezone.utc);iso=now.strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    entry={'source_brand_id':'900002','brand_name':'演示品牌乙'}
    status={'status':'exported','test_only':True,'brand':'演示品牌乙','plan_version':2,'table_count':36,
            'completed_chunks':17,'total_chunks':17,'started_at':iso,'completed_at':iso,
            'collection_status':'partial','available_table_count':31,'unavailable_table_count':5}
    calls=[];reports=[]
    assert run_brands([entry],lambda e:status,lambda e:calls.append(e),now,lambda r:reports.append(r))==0
    assert not calls and reports[-1][0]['result']=='already_partial_today'
    states={}
    def collect(e):states.update(status);return 0
    assert run_brands([entry],lambda e:states,collect,now,lambda r:reports.append(r))==0
    assert reports[-1][0]['result']=='partial_exported'

def test_query_failure_partial_is_retried_and_reported_as_partial():
 now=datetime.now(timezone.utc);iso=now.strftime('%Y-%m-%dT%H:%M:%S.%fZ')
 entry={'source_brand_id':'900002','brand_name':'演示品牌乙'}
 status=dict(status='exported',test_only=True,brand='演示品牌乙',plan_version=3,table_count=36,
 completed_chunks=32,total_chunks=32,started_at=iso,completed_at=iso,collection_status='partial',
 available_table_count=29,unavailable_table_count=7,unavailable_reasons=['SOURCE_CATEGORY_MISSING','SOURCE_QUERY_FAILED','SOURCE_DATE_UNCONFIRMED'])
 calls=[];reports=[]
 def collect(e):calls.append(e);return 0
 assert run_brands([entry],lambda e:status,collect,now,lambda r:reports.append(r))==0
 assert len(calls)==1 and reports[-1][0]['result']=='partial_exported'
 assert reports[-1][0]['unavailable_tables']==7
