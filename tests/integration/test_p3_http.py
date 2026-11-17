from test_p1_security import security as _security, sql
from test_p2_http import platform as _platform
from p3_fixture import sync_case as _sync_case

security = _security
platform = _platform
sync_case = _sync_case


def test_platform_can_enqueue_only_existing_tenant_pipeline(platform, sync_case):
    c,h,s = platform
    case = sync_case
    url = '/api/platform/v1/pipelines/'+str(case['pipeline'])+'/runs'
    body = {'tenant_id':str(case['tenant']),'run_type':'backfill','full_reconcile':False}
    assert c.post(url,headers=h,json=body).status_code==202
    assert c.post(url,headers=h,json=body | {'tenant_id':str(s['B']['tenant'])}).status_code==404
    assert c.post(url,json=body).status_code==403
    assert c.get('/api/platform/v1/pipelines',params={'tenant_id':str(case['tenant'])}).status_code==200


def test_tenant_sync_status_requires_current_membership_and_permission(security):
    s = security
    client = s['client']
    # Existing security fixture's login helper supplies real session/CSRF checks.
    s['login']()
    response = client.get(f"/api/v1/tenants/{s['A']['tenant']}/sync-status")
    assert response.status_code==200, response.text
    assert client.get('/api/platform/v1/pipelines').status_code==404
    sql("UPDATE bi.tenant_memberships SET status='suspended' WHERE tenant_id=%s AND user_id=%s",(s['A']['tenant'],s['user']))
    assert client.get(f"/api/v1/tenants/{s['A']['tenant']}/sync-status").status_code==403
