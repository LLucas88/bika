"""Real PostgreSQL authorization and daily metric checks; identities are isolated fixtures."""
import hashlib
import json
import os
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import crm_parser
import metrics_api as api
import worker
from test_worker import fixture  # noqa: F401


@pytest.fixture
def setup(fixture):  # noqa: F811 -- imported pytest fixture
    admin,collector,tenant,root,add=fixture
    identities={}
    other=uuid.uuid4()
    with psycopg.connect(admin) as db:
        for t in (tenant,other):
            db.execute('INSERT INTO ingest.bi_test_tenants(tenant_id) VALUES(%s)',(t,))
        for name,scope,action,brand in [('brand','brand','data.query','999991'),('tenant','tenant','data.query',None),
                                      ('store','store','data.query','999991'),('wrongbrand','brand','data.query','888881'),
                                      ('noaction','brand','metric.read','999991'),('outsider','tenant','data.query',None)]:
            user=uuid.uuid4()
            token=secrets.token_urlsafe(48)
            t=other if name=='outsider' else tenant
            db.execute("INSERT INTO ingest.bi_test_sessions(token_hash,user_id,expires_at) VALUES(%s,%s,now()+interval '1 hour')",(hashlib.sha256(token.encode()).hexdigest(),user))
            db.execute('INSERT INTO ingest.bi_test_memberships(tenant_id,user_id) VALUES(%s,%s)',(t,user))
            db.execute("INSERT INTO ingest.bi_test_grants(tenant_id,user_id,action,scope,brand_id,store_id,expires_at) VALUES(%s,%s,%s,%s,%s,%s,now()+interval '1 hour')",(t,user,action,scope,brand,'synthetic-store' if scope=='store' else None))
            identities[name]=(token,user)
    add()
    assert worker.process(worker.claim(),root)=='succeeded'
    client=TestClient(api.app,base_url='https://testserver')
    def query(name='brand',target=None,body=None,headers=None):
        h={'Cookie':api.COOKIE+'='+identities[name][0]}
        h.update(headers or {})
        return client.post(f'/v1/bi/tenants/{target or tenant}/crm-brand-day/query',
                           json=body or {'brand_id':'999991','date_from':'2026-10-12','date_to':'2026-10-13','metrics':['净G','订单量']},headers=h)
    yield admin,tenant,other,identities,query,client
    client.close()
    api.engine().dispose()
    api.engine.cache_clear()
    with psycopg.connect(admin) as db:
        for t in (tenant,other):
            db.execute('DELETE FROM ingest.bi_test_grants WHERE tenant_id=%s',(t,))
            db.execute('DELETE FROM ingest.bi_test_memberships WHERE tenant_id=%s',(t,))
            db.execute('DELETE FROM ingest.bi_test_tenants WHERE tenant_id=%s',(t,))
        for token,user in identities.values():
            db.execute('DELETE FROM ingest.bi_test_sessions WHERE user_id=%s',(user,))


def test_authorized_daily_values_and_metadata(setup):
    *_,query,client=setup
    for name in ('brand','tenant'):
        result=query(name)
        assert result.status_code==200,result.text
        data=result.json()
        assert data['rows'][0]['values']=={'净G':'12.34','订单量':'1'}
        assert data['test_only'] and data['grain']=='brand_day' and data['metric_version']==1
        assert data['source_of_truth']==crm_parser.SHEET and data['data_as_of']
        assert result.headers['cache-control']=='no-store, private'
        assert 'raw' not in data and 'tenant_id' not in data


@pytest.mark.parametrize('identity',['store','wrongbrand','noaction','outsider'])
def test_scope_and_action_denial(setup,identity):
    assert setup[4](identity).status_code==403


def test_tenant_idor_header_forgery_and_collector_tokens(setup):
    admin,tenant,other,identities,query,client=setup
    assert query(target=other).status_code==403
    assert query('outsider',headers={'X-Tenant-ID':str(tenant),'X-User-ID':str(identities['brand'][1])}).status_code==403
    path=f'/v1/bi/tenants/{tenant}/crm-brand-day/query'
    body={'brand_id':'999991','date_from':'2026-10-12','date_to':'2026-10-13','metrics':['净G']}
    assert client.post(path,json=body).status_code==401
    assert client.post(path,json=body,headers={'Authorization':'Bearer '+secrets.token_urlsafe(48)}).status_code==401
    assert query(headers={'Cookie':api.COOKIE+'='+secrets.token_urlsafe(48)}).status_code==401


@pytest.mark.parametrize('mutation', ['revoked','expired_session','inactive_member','inactive_tenant','expired_grant'])
def test_revoke_and_expiry_are_live_not_cached(setup,mutation):
    admin,tenant,_,identities,query,_=setup
    assert query().status_code==200
    user=identities['brand'][1]
    statements={
        'revoked':('UPDATE ingest.bi_test_sessions SET revoked=true WHERE user_id=%s',(user,)),
        'expired_session':("UPDATE ingest.bi_test_sessions SET expires_at=now()-interval '1s' WHERE user_id=%s",(user,)),
        'inactive_member':('UPDATE ingest.bi_test_memberships SET active=false WHERE user_id=%s',(user,)),
        'inactive_tenant':('UPDATE ingest.bi_test_tenants SET active=false WHERE tenant_id=%s',(tenant,)),
        'expired_grant':("UPDATE ingest.bi_test_grants SET expires_at=now()-interval '1s' WHERE user_id=%s",(user,))}
    with psycopg.connect(admin) as db:
        db.execute(*statements[mutation])
    assert query().status_code==(401 if mutation in ('revoked','expired_session') else 403)


@pytest.mark.parametrize('change', [
    {'metrics':['SUM(净G)']},{'table':'ingest.crm_history'}, {'sql':'SELECT * FROM ingest.crm_current'},
    {'store_ids':['synthetic-store']},{'date_to':'2027-10-13'}, {'date_to':'2026-10-12'},
    {'metrics':['净G','净G']}, {'version':2}, {'brand_id':"1' OR 1=1--"}, {'metrics':[]},
    {'aggregate':'sum'}, {'filters':{'tenant_id':'*'}}])
def test_query_allowlist(setup,change):
    body={'brand_id':'999991','date_from':'2026-10-12','date_to':'2026-10-13','metrics':['净G']}
    body.update(change)
    response=setup[4](body=body)
    assert response.status_code==422
    assert response.json()=={'detail':'invalid_controlled_query'}


def test_empty_is_not_zero_and_exclusive_end(setup):
    query=setup[4]
    result=query(body={'brand_id':'999991','date_from':'2026-10-11','date_to':'2026-10-12','metrics':['净G']}).json()
    assert result['rows']==[] and result['data_status']=='no_data' and result['data_as_of'] is None
    assert result['missing_days']==1


def test_pool_reuse_and_rls_no_write(setup):
    admin,tenant,_,_,query,_=setup
    assert query().status_code==200
    with api.engine().begin() as db:
        assert db.execute(text('SELECT count(*) FROM ingest.crm_current')).scalar()==0
        assert db.execute(text("SELECT nullif(current_setting('app.tenant_id',true),'')")).scalar() is None
        db.execute(text("SELECT set_config('app.tenant_id',:t,true),set_config('app.brand_id','888881',true)"),{'t':str(tenant)})
        assert db.execute(text('SELECT count(*) FROM ingest.crm_current')).scalar()==0
    for statement in ['UPDATE ingest.crm_current SET metrics=metrics','SELECT * FROM ingest.bi_test_sessions',
                      'SELECT * FROM ingest.batches','SELECT * FROM ingest.crm_history']:
        with pytest.raises(Exception):
            with api.engine().begin() as db:
                db.execute(text(statement))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda name:query(name).status_code,['brand','outsider','tenant','store']*3))
    assert results==[200,403,200,403]*3


def test_no_export_cache_cross_origin_or_large_body(setup):
    *_,query,client=setup
    assert query(headers={'Origin':'https://evil.example'}).status_code==403
    assert query(headers={'Sec-Fetch-Site':'cross-site'}).status_code==403
    assert client.post('/v1/bi/exports',json={}).status_code==404
    assert client.get('/v1/bi/exports/'+str(uuid.uuid4())).status_code==404
    assert client.post('/v1/bi/anything',content=b'x'*8193).status_code==413
    assert client.get('/openapi.json').status_code==404


