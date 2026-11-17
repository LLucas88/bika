import os
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from test_p1_security import security as _security, sql, headers
from core.config import settings
from core.health import engine
from core.http import create_app
security = _security


@pytest.fixture
def platform(security, monkeypatch):
    s = security
    monkeypatch.setenv('DATABASE_URL', f"postgresql+psycopg://bi_platform_admin_login:platform-test-only@{os.environ['TEST_DATABASE_HOST']}/bi_v3_test")
    settings.cache_clear()
    engine.cache_clear()
    sql("INSERT INTO bi_platform.platform_admins(user_id,platform_role) VALUES(%s,'platform_owner')", (s['user'],))
    s['claims'] = {'amr': ['pwd', 'otp']}
    app = create_app('platform-api')
    app.state.oidc_transport = s['app'].state.oidc_transport
    with TestClient(app, base_url='https://testserver') as client:
        start = client.get('/auth/oidc/start', follow_redirects=False)
        params = parse_qs(urlparse(start.headers['location']).query)
        s['nonce'] = params['nonce'][0]
        assert client.get('/auth/oidc/callback', params={'code':'fixture', 'state':params['state'][0]}, follow_redirects=False).status_code == 303
        yield client, {'Origin':'https://testserver', 'X-CSRF-Token':client.get('/auth/session').json()['csrf']}, s


def connection_body(name='pg', **extra):
    return dict(connection_key=str(uuid4()), display_name='Synthetic P2 only', engine='postgresql' if name=='pg' else 'mysql',
                scope_mode='shared', endpoint_ref=name, secret_ref='reader-'+name) | extra


def test_platform_connection_approval_and_arbitrary_endpoint_rejection(platform):
    c, h, s = platform
    base = '/api/platform/v1/source-connections'
    response = c.post(base, headers=h, json=connection_body())
    assert response.status_code == 201, response.text
    item = response.json()
    assert item['status'] == 'disabled'
    assert 'secret_ref' not in item and 'endpoint_ref' not in item
    assert c.post(base, headers=h, json=connection_body(endpoint_ref='http://192.0.2.25')).status_code == 422
    assert c.post(base, headers=h, json=connection_body(host='127.0.0.1')).status_code == 422
    approved = c.post(base+'/'+item['id']+'/approve', headers=h)
    assert approved.status_code == 200, approved.text
    assert approved.json()['status'] == 'active'
    sql("UPDATE bi_platform.platform_admins SET platform_role='security_auditor' WHERE user_id=%s", (s['user'],))
    assert c.post(base, headers=h, json=connection_body()).status_code == 403


@pytest.mark.parametrize('name', ['pg', 'mysql'])
def test_routes_dataset_and_validation_never_publish_facts(platform, name):
    c, h, s = platform
    base = '/api/platform/v1/source-connections'
    item = c.post(base, headers=h, json=connection_body(name)).json()
    base += '/' + item['id']
    assert c.post(base+'/approve', headers=h).status_code == 200
    sources = {}
    for label, external_store in [('A', 'S1'), ('B', 'S2')]:
        response = c.post(base+'/routes', headers=h, json={'tenant_id':str(s[label]['tenant']), 'external_org_key':label, 'name':'Synthetic ' + label})
        assert response.status_code == 201, response.text
        sources[label] = response.json()['data_source_id']
        mapping = dict(tenant_id=str(s[label]['tenant']), data_source_id=sources[label], external_org_key=label,
                       external_store_key=external_store, brand_id=str(s[label]['brands'][0]), store_id=str(s[label]['stores'][0]))
        assert c.post(base+'/store-mappings', headers=h, json=mapping).status_code == 201
        if label=='B':
            conflict = c.post(base+'/store-mappings',headers=h,json=mapping | {'brand_id':str(s['B']['brands'][1]),'store_id':str(s['B']['stores'][1])})
            assert conflict.status_code==409
            assert c.get(base+'/quarantine').json()[0]['reason_code']=='STORE_MAPPING_CONFLICT'
    body = dict(tenant_id=str(s['A']['tenant']), data_source_id=sources['A'], name='Synthetic orders',
                entity_type='order_detail', relation='synthetic.orders', primary_key='id', organization_column='org_key',
                store_column='store_key', updated_at_column='updated_at', reliable_updated_at=True,
                fields=[dict(source_column=col, canonical_column=col, logical_type=kind, masking='omit' if col=='amount' else 'none')
                        for col, kind in [('id','integer'),('org_key','string'),('store_key','string'),('updated_at','timestamp'),('amount','decimal')]])
    response = c.post(base+'/datasets', headers=h, json=body)
    assert response.status_code == 201, response.text
    dataset = response.json()
    result = c.post(base+'/datasets/'+dataset['id']+'/validate', headers=h, json={'tenant_id':str(s['A']['tenant'])})
    assert result.status_code == 200, result.text
    assert result.json() == {'accepted':1, 'quarantined':1, 'published':0, 'bounded_preview':True}
    duplicate = c.post(base+'/routes', headers=h, json={'tenant_id':str(s['B']['tenant']), 'external_org_key':'A', 'name':'conflict'})
    assert duplicate.status_code == 409
    assert c.get(base+'/quarantine').json()[0]['reason_code'] == 'STORE_MAPPING_MISSING'
    b_body=body | {'tenant_id':str(s['B']['tenant']),'data_source_id':sources['B']}
    b_dataset=c.post(base+'/datasets',headers=h,json=b_body).json()
    b_result=c.post(base+'/datasets/'+b_dataset['id']+'/validate',headers=h,json={'tenant_id':str(s['B']['tenant'])})
    # The conflicting B mapping was disabled; its real source row stays quarantined.
    assert b_result.json()=={'accepted':0,'quarantined':1,'published':0,'bounded_preview':True}


def test_connection_crud_and_disabling_blocks_reads(platform):
    c, h, _ = platform
    base = '/api/platform/v1/source-connections'
    item = c.post(base, headers=h, json=connection_body()).json()
    url = base+'/'+item['id']
    assert c.post(url+'/approve', headers=h).status_code == 200
    response = c.patch(url, headers=h, json={'display_name':'Changed synthetic', 'endpoint_ref':'pg','secret_ref':'reader-pg'})
    assert response.status_code == 200, response.text
    assert response.json()['status']=='disabled'
    assert c.post(url+'/discover', headers=h).status_code == 422
    assert c.post(url+'/approve', headers=h).status_code == 200
    assert 'synthetic.orders' in c.post(url+'/discover', headers=h).json()
    assert c.post(url+'/disable', headers=h).status_code == 200
    assert c.delete(url, headers=h).status_code == 200


def test_rejected_source_secret_not_echoed(platform, caplog):
    c, h, _ = platform
    response = c.post('/api/platform/v1/source-connections', headers=h, json=connection_body(password='DO_NOT_ECHO_SECRET'))
    assert response.status_code==422
    assert 'DO_NOT_ECHO_SECRET' not in response.text
    assert 'DO_NOT_ECHO_SECRET' not in caplog.text


def test_tenant_source_summary_and_cross_tenant_denial(security):
    s = security
    s['login']()
    base = f"/api/v1/tenants/{s['A']['tenant']}/data-sources"
    source_id=uuid4()
    sql("""INSERT INTO bi_platform.source_connections(id,connection_key,display_name,engine,scope_mode,endpoint_ref,secret_ref)
        VALUES(%s,%s,'Synthetic','postgresql','shared','DO_NOT_EXPOSE_ENDPOINT','DO_NOT_EXPOSE_SECRET')""",(source_id,str(uuid4())))
    for label in ['A','B']:
        sql('INSERT INTO bi.data_sources(tenant_id,connection_id,name) VALUES(%s,%s,%s)',(s[label]['tenant'],source_id,'Only '+label))
    response = s['client'].get(base)
    assert response.status_code==200
    assert [r['name'] for r in response.json()]==['Only A']
    assert all(set(r)=={'id','name','status'} for r in response.json())
    assert 'DO_NOT_EXPOSE' not in response.text
    assert s['client'].post(base, headers=headers(s), json=connection_body()).status_code==405
    sql("UPDATE bi.tenant_memberships SET status='revoked' WHERE id=%s", (s['A']['member'],))
    assert s['client'].get(base).status_code==403
    assert s['client'].get('/api/platform/v1/source-connections').status_code==404


def test_data_integrator_cannot_approve_and_revocation_is_live(platform):
    c,h,s=platform
    base='/api/platform/v1/source-connections'
    sql("UPDATE bi_platform.platform_admins SET platform_role='data_integrator' WHERE user_id=%s", (s['user'],))
    created=c.post(base,headers=h,json=connection_body())
    assert created.status_code==201
    assert c.post(base+'/'+created.json()['id']+'/approve',headers=h).status_code==403
    sql("UPDATE bi_platform.platform_admins SET status='revoked' WHERE user_id=%s",(s['user'],))
    assert c.get(base).status_code==403


def make_dataset(platform, name='pg'):
    c,h,s = platform
    item = c.post('/api/platform/v1/source-connections', headers=h, json=connection_body(name)).json()
    base = '/api/platform/v1/source-connections/'+item['id']
    assert c.post(base+'/approve', headers=h).status_code==200
    source = c.post(base+'/routes', headers=h, json={'tenant_id':str(s['A']['tenant']),'external_org_key':'A','name':'Synthetic'}).json()['data_source_id']
    body = dict(tenant_id=str(s['A']['tenant']),data_source_id=source,name='Synthetic schema',entity_type='order_detail',
                relation='synthetic.orders',primary_key='id',organization_column='org_key',store_column='store_key',
                updated_at_column='updated_at',reliable_updated_at=True,
                fields=[dict(source_column=col,canonical_column=col,logical_type=kind,masking='none') for col,kind in
                        [('id','integer'),('org_key','string'),('store_key','string'),('updated_at','timestamp'),('amount','decimal')]])
    response=c.post(base+'/datasets',headers=h,json=body)
    assert response.status_code==201, response.text
    return base,body,response.json()['id']


@pytest.mark.parametrize('name', ['pg','mysql'])
@pytest.mark.parametrize('change', ['type','missing','precision'])
def test_real_schema_drift_pauses_dataset_and_requires_versioned_recovery(platform, name, change):
    import json
    import psycopg
    from psycopg.rows import dict_row
    import pymysql
    c,h,s = platform
    base,body,dataset_id = make_dataset(platform,name)
    config=json.load(open(os.environ['SOURCE_REGISTRY_PATH']))['endpoints'][name]
    if name=='pg':
        source=psycopg.connect(host=config['host'],dbname='synthetic',user='postgres',password='disposable-source-admin',
                              sslmode='verify-full',sslrootcert=config['ca_file'],autocommit=True)
    else:
        source=pymysql.connect(host=config['host'],database='synthetic',user='root',password='disposable-source-admin',
                               ssl_ca=config['ca_file'],ssl_verify_cert=True,ssl_verify_identity=True,autocommit=True)
    with source:
        try:
            with source.cursor() as cursor:
                if change=='precision':
                    cursor.execute('ALTER TABLE synthetic.orders ALTER COLUMN amount TYPE numeric(12,4)' if name=='pg' else 'ALTER TABLE synthetic.orders MODIFY amount decimal(12,4)')
                else:
                    cursor.execute('ALTER TABLE synthetic.orders RENAME COLUMN amount TO missing_amount' if change=='missing' else
                                   ('ALTER TABLE synthetic.orders ALTER COLUMN amount TYPE varchar(30)' if name=='pg' else 'ALTER TABLE synthetic.orders MODIFY amount varchar(30)'))
            response=c.post(base+'/datasets/'+dataset_id+'/validate',headers=h,json={'tenant_id':body['tenant_id']})
            assert response.status_code==422 and response.json()['detail']['code']=='SCHEMA_DRIFT'
            assert c.post(base+'/datasets/'+dataset_id+'/validate',headers=h,json={'tenant_id':body['tenant_id']}).status_code==409
            with psycopg.connect(os.environ['ADMIN_DSN'],row_factory=dict_row) as db:
                assert db.execute('SELECT status,last_error_code FROM bi.datasets WHERE id=%s',(dataset_id,)).fetchone()=={'status':'disabled','last_error_code':'SCHEMA_DRIFT'}
                assert db.execute('SELECT count(*) AS n FROM bi.fact_orders WHERE tenant_id=%s',(body['tenant_id'],)).fetchone()['n']==0
            assert c.get(base+'/quarantine').json()[0]['reason_code']=='SCHEMA_DRIFT'
        finally:
            with source.cursor() as cursor:
                cursor.execute('ALTER TABLE synthetic.orders RENAME COLUMN missing_amount TO amount' if change=='missing' else
                               ('ALTER TABLE synthetic.orders ALTER COLUMN amount TYPE numeric(12,2) USING amount::numeric' if name=='pg' else 'ALTER TABLE synthetic.orders MODIFY amount decimal(12,2)'))
    assert c.post(base+'/approve',headers=h).status_code==200
    response=c.patch(base+'/datasets/'+dataset_id,headers=h,json=body)
    assert response.status_code==200, response.text
    assert response.json()['schema_version']==2
    assert c.get(base+'/datasets',params={'tenant_id':body['tenant_id']}).status_code==200


def test_dataset_requires_actual_primary_key(platform):
    c,h,_=platform
    base,body,_=make_dataset(platform)
    response=c.post(base+'/datasets',headers=h,json=body | {'name':'Invalid PK','primary_key':'store_key'})
    assert response.status_code==422


def test_discovery_drift_also_disables_connection(platform):
    import json
    import psycopg
    c,h,_=platform
    base,_,_=make_dataset(platform)
    config=json.load(open(os.environ['SOURCE_REGISTRY_PATH']))['endpoints']['pg']
    with psycopg.connect(host=config['host'],dbname='synthetic',user='postgres',password='disposable-source-admin',
                          sslmode='verify-full',sslrootcert=config['ca_file'],autocommit=True) as source:
        try:
            source.execute('ALTER TABLE synthetic.orders ALTER COLUMN amount TYPE varchar(30)')
            assert c.post(base+'/discover',headers=h).status_code==422
            item=next(row for row in c.get('/api/platform/v1/source-connections').json() if base.endswith(row['id']))
            assert item['status']=='error'
        finally:
            source.execute('ALTER TABLE synthetic.orders ALTER COLUMN amount TYPE numeric(12,2) USING amount::numeric')

