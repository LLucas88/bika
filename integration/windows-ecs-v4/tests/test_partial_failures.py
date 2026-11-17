import json,pytest
from api_all import parse_api_all
from crm_parser import Reject
from test_partial_category import partial
from partial_failures import failed_dataset

def sample():
 p=partial()
 for i,d in enumerate(p['datasets']):
  if d['tab']=='竞对运营效率':
   p['datasets'][i]=failed_dataset(d,'SOURCE_TIMEOUT','11111111-1111-4111-8111-111111111111','2026-11-06T01:00:00Z','2026-11-06T01:20:00Z')
 return p

def test_failed_table_keeps_metadata_not_zero_claim():
 s=parse_api_all(json.dumps(sample()).encode(),'900002','演示品牌乙')
 assert sum(t['headers'].get('collection_status')=='unavailable' for t in s)==6
 f=next(t for t in s if t['headers'].get('reason_code')=='SOURCE_QUERY_FAILED')
 assert not f['rows'] and f['headers']['source_total'] is None and f['headers']['source_empty'] is False
 assert f['headers']['failure_evidence']['error_code']=='SOURCE_TIMEOUT'

@pytest.mark.parametrize('case',['foreign','rows','auth','future','old','unknown_reason','extra','bad_run'])
def test_failed_evidence_rejected(case):
 p=sample();d=next(d for d in p['datasets'] if 'failure_evidence' in d)
 if case=='foreign':p['brand_name']='演示品牌丙'
 if case=='rows':d['rows']=[['fake']]
 if case=='auth':d['failure_evidence']['error_code']='LOGIN_REQUIRED'
 if case=='future':d['failure_evidence']['failed_at']='2026-11-07T01:00:00Z'
 if case=='old':d['failure_evidence']['started_at']='2026-11-01T01:00:00Z'
 if case=='unknown_reason':d['reason_code']='unknown'
 if case=='extra':d['failure_evidence']['secret']='forbidden'
 if case=='bad_run':d['failure_evidence']['run_id']='invalid'
 with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),'900002','演示品牌乙')

def test_query_partial_retries_next_slot_but_is_exportable():
 from cloud_daily_guard import exported_today,accepted_today
 from datetime import datetime,timezone
 status=dict(brand='演示品牌乙',test_only=True,status='exported',plan_version=3,completed_chunks=32,total_chunks=32,
  table_count=36,available_table_count=30,unavailable_table_count=6,collection_status='partial',
  unavailable_reasons=['SOURCE_CATEGORY_MISSING','SOURCE_QUERY_FAILED'],
  started_at='2026-11-06T01:00:00.000Z',completed_at='2026-11-06T01:30:00.000Z')
 now=datetime(2026,11,6,2,tzinfo=timezone.utc)
 assert exported_today(status,now,'演示品牌乙')
 assert not accepted_today(status,now,'演示品牌乙')
 assert not exported_today(status,now,'演示品牌丙')
 status['available_table_count']=0;status['unavailable_table_count']=36
 assert not exported_today(status,now,'演示品牌乙')

def test_missing_overview_requires_dependency_marker():
 p=sample()
 for i,d in enumerate(p['datasets']):
  if d['title']=='TRUST2.0-经营概览--品牌':
   p['datasets'][i]=failed_dataset(d,'SOURCE_TIMEOUT','11111111-1111-4111-8111-111111111111','2026-11-06T01:00:00Z','2026-11-06T01:20:00Z')
 with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),'900002','演示品牌乙')
 for i,d in enumerate(p['datasets']):
  if d.get('reason_code')=='SOURCE_CATEGORY_MISSING':
   p['datasets'][i]=failed_dataset(d,'CATEGORY_CONTEXT_UNAVAILABLE','11111111-1111-4111-8111-111111111111','2026-11-06T01:00:00Z','2026-11-06T01:20:00Z')
 result=parse_api_all(json.dumps(p).encode(),'900002','演示品牌乙')
 assert sum(s['headers'].get('reason_code')=='SOURCE_DEPENDENCY_UNAVAILABLE' for s in result)==5

def test_all_unavailable_cannot_be_successful_ingestion():
 p=sample()
 p['datasets']=[failed_dataset(d,'SOURCE_TIMEOUT','11111111-1111-4111-8111-111111111111','2026-11-06T01:00:00Z','2026-11-06T01:20:00Z') for d in p['datasets']]
 with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),'900002','演示品牌乙')
