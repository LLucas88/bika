"""Synthetic contracts only. Real-source ingestion is checked separately."""
import json, pytest
from test_api_all import payload
from api_all import parse_api_all
from partial_failures import failed_dataset
from crm_parser import Reject
from cloud_daily_guard import exported_today, accepted_today
from datetime import datetime, timezone

BRANDS=[('900001','演示品牌甲'),('900002','演示品牌乙'),('9000003','演示品牌丙'),('900004','演示品牌丁')]
def sample(bid,name):
 p=json.loads(json.dumps(payload(),ensure_ascii=False).replace('演示品牌丙',name).replace('9000003',bid))
 for i,d in enumerate(p['datasets']):
  if d['tab']=='会员等级人群消费力':
   p['datasets'][i]=failed_dataset(d,'SOURCE_QUERY_PERMISSION_DENIED','11111111-1111-4111-8111-111111111111','2026-11-06T01:00:00Z','2026-11-06T01:20:00Z')
 return p
@pytest.mark.parametrize('bid,name',BRANDS)
def test_available_tables_and_unavailable_error_are_separate(bid,name):
 rows=parse_api_all(json.dumps(sample(bid,name)).encode(),bid,name)
 assert len(rows)==36
 unavailable=[s for s in rows if s['headers'].get('collection_status')=='unavailable']
 assert len(unavailable)==1 and len([s for s in rows if s['rows']])==35
 h=unavailable[0]['headers']
 assert h['source_total'] is None and h['source_empty'] is False and h['reason_code']=='SOURCE_QUERY_FAILED'
 assert h['failure_evidence']['error_code']=='SOURCE_QUERY_PERMISSION_DENIED'
@pytest.mark.parametrize('bid,name',BRANDS)
def test_partial_export_is_not_daily_completion(bid,name):
 status=dict(brand=name,test_only=True,status='exported',plan_version=3 if name=='演示品牌乙' else 2,
 completed_chunks=32 if name=='演示品牌乙' else 17,total_chunks=32 if name=='演示品牌乙' else 17,
 table_count=36,available_table_count=35,unavailable_table_count=1,collection_status='partial',unavailable_reasons=['SOURCE_QUERY_FAILED'],
 started_at='2026-11-06T01:00:00.000Z',completed_at='2026-11-06T01:30:00.000Z')
 now=datetime(2026,11,6,2,tzinfo=timezone.utc)
 assert exported_today(status,now,name)
 assert not accepted_today(status,now,name)
@pytest.mark.parametrize('code',['LOGIN_REQUIRED','APPROVED_BRAND_NOT_AVAILABLE','EMPTY_QUERY_SCOPE_UNVERIFIED','invented'])
def test_authentication_and_scope_cannot_be_failed_business_table(code):
 p=sample('9000003','演示品牌丙')
 d=next(d for d in p['datasets'] if d['status']=='unavailable')
 d['failure_evidence']['error_code']=code
 with pytest.raises(Reject):parse_api_all(json.dumps(p).encode(),'9000003','演示品牌丙')
def test_unknown_brand_cannot_use_partial_policy():
 with pytest.raises(Reject):parse_api_all(json.dumps(sample('999','other')).encode(),'999','other')

@pytest.mark.parametrize('bid,name',BRANDS)
def test_verified_report_not_ready_is_explicit_missing_table(bid,name):
 p=sample(bid,name)
 d=next(d for d in p['datasets'] if d['status']=='unavailable')
 d['failure_evidence']['error_code']='SOURCE_REPORT_NOT_READY'
 rows=parse_api_all(json.dumps(p).encode(),bid,name)
 missing=[s for s in rows if s['headers'].get('collection_status')=='unavailable']
 assert len(missing)==1 and missing[0]['headers']['source_total'] is None
 assert missing[0]['headers']['failure_evidence']['error_code']=='SOURCE_REPORT_NOT_READY'
