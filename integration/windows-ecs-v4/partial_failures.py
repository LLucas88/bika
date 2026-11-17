"""Approved Xia partial snapshots: unavailable metadata is never an empty query."""
from datetime import datetime, timedelta
from uuid import UUID
POLICY='approved-brands-table-failures-20261116'
LEGACY_POLICY='xia-table-failures-20261110'
QUERY_ERRORS={'SOURCE_QUERY_PERMISSION_DENIED','SOURCE_REPORT_NOT_READY','SOURCE_TIMEOUT','CHUNK_TIMEOUT','CHUNK_TERMINATED','TARGET_CRASHED','BROWSER_CLOSED','SOURCE_QUERY_FAILED','SOURCE_EMPTY','EMPTY_TABLES_INCOMPLETE','EMPTY_SCHEMA_UNVERIFIED','EMPTY_CONTRACT_UNAPPROVED','SOURCE_SCHEMA_MISMATCH'}
DATE_ERRORS={'EMPTY_QUERY_DATE_UNVERIFIED','RECYCLED_DATE_CHANGED'}
DEPENDENCY_ERROR='CATEGORY_CONTEXT_UNAVAILABLE'
def reason(code):
    if code in DATE_ERRORS:return 'SOURCE_DATE_UNCONFIRMED'
    if code in QUERY_ERRORS:return 'SOURCE_QUERY_FAILED'
    if code==DEPENDENCY_ERROR:return 'SOURCE_DEPENDENCY_UNAVAILABLE'
    raise ValueError('unapproved_partial_failure')
def failed_dataset(t,code,run_id,started_at,failed_at):
    return dict(section=t['section'],tab=t['tab'],title=t['title'],headers=t.get('api_headers',t['headers']),
      status='unavailable',reason_code=reason(code),policy_id=POLICY,schema_provenance='approved_report_contract',
      failure_evidence=dict(run_id=run_id,started_at=started_at,failed_at=failed_at,error_code=code))
def failed_sheet(d,t,brand_id,brand_name,captured_at):
    from partial_category import MISSING
    from brand_scope import approved_scope
    approved_scope(brand_id,brand_name)
    evidence=d['failure_evidence']
    if set(evidence)!={'run_id','started_at','failed_at','error_code'}:raise ValueError()
    if str(UUID(evidence['run_id']))!=evidence['run_id']:raise ValueError()
    times=[datetime.fromisoformat(v.replace('Z','+00:00')) for v in (evidence['started_at'],evidence['failed_at'],captured_at)]
    if any(v.utcoffset() is None for v in times) or not times[0]<=times[1]<=times[2] or times[2]-times[0]>timedelta(hours=2):raise ValueError()
    expected=failed_dataset(t,**dict(code=evidence['error_code'],run_id=evidence['run_id'],started_at=evidence['started_at'],failed_at=evidence['failed_at']))
    if d.get('policy_id')==LEGACY_POLICY and brand_id=='900002':expected['policy_id']=LEGACY_POLICY
    if d!=expected:raise ValueError()
    if d['reason_code']=='SOURCE_DEPENDENCY_UNAVAILABLE' and t['sheet_name'] not in MISSING:raise ValueError()
    notice={'SOURCE_QUERY_FAILED':'查询失败，未采集','SOURCE_DATE_UNCONFIRMED':'日期条件未确认，未采集','SOURCE_DEPENDENCY_UNAVAILABLE':'品类依赖未能确认，未采集'}[d['reason_code']]
    if evidence['error_code']=='SOURCE_QUERY_PERMISSION_DENIED':notice='源报表查询权限被拒绝，未采集'
    return {'name':t['sheet_name'],'metadata':False,'merges':[],'rows':[],
      'headers':{'names':d['headers'],'display_names':t['headers'],'collection_status':'unavailable',
      'reason_code':d['reason_code'],'policy_id':d['policy_id'],'failure_evidence':evidence,
      'source_empty':False,'source_total':None,'source_columns':[],
      'schema_provenance':{'kind':'approved_report_contract','notice':notice+'；字段来自已批准报表结构'}}}
