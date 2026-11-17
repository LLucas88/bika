"""Isolated metadata and synthetic source tables, never application/legacy data."""
import hashlib
import json
import os
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
import pymysql
import pytest

from conftest import insert, connect_as, tenant
from core.sources.reader import SourceReader


@pytest.fixture(params=['pg','mysql'])
def sync_case(request, tmp_path):
    name = request.param
    registry = json.load(open(os.environ['SOURCE_REGISTRY_PATH']))
    c = registry['endpoints'][name]
    table = 'p3_' + uuid4().hex
    relation = 'synthetic.' + table
    if name == 'pg':
        source = psycopg.connect(host=c['host'], dbname='synthetic', user='postgres',
            password='disposable-source-admin', sslmode='verify-full', sslrootcert=c['ca_file'], autocommit=True)
    else:
        source = pymysql.connect(host=c['host'], database='synthetic', user='root',
            password='disposable-source-admin', ssl_ca=c['ca_file'], ssl_verify_cert=True,
            ssl_verify_identity=True, autocommit=True)
    columns = dict(id='integer',org_key='string',store_key='string',updated_at='timestamp',
        business_date='date',net_amount='decimal',refund_amount='decimal',status='string',currency='string',deleted='integer',valid_orders='integer')
    with source.cursor() as cur:
        cur.execute(f'''CREATE TABLE {relation}(id integer PRIMARY KEY, org_key varchar(32) NOT NULL,
          store_key varchar(32) NOT NULL, updated_at timestamp(6) NOT NULL, business_date date NOT NULL,
          net_amount decimal(18,2) NOT NULL, refund_amount decimal(18,2) NOT NULL,
          status varchar(32) NOT NULL, currency varchar(3) NOT NULL, deleted integer NOT NULL,valid_orders integer NOT NULL)''')
        cur.execute(f"GRANT SELECT({','.join(columns)}) ON {relation} TO " + ('source_reader' if name=='pg' else "'source_reader'@'%'") )
        cur.execute(f'''INSERT INTO {relation} VALUES
          (1,'A','S1','2026-01-01 00:00:00','2026-01-01',12.34,0,'valid','CNY',0,1),
          (2,'A','S1','2026-01-01 00:00:00','2026-01-01',5.00,0,'valid','CNY',0,1),
          (3,'B','S2','2026-01-01 00:00:00','2026-01-01',99.00,0,'valid','CNY',0,1)''')
    c['relations'][relation] = columns
    path = tmp_path/'registry.json'
    path.write_text(json.dumps(registry))
    reader = SourceReader(str(path), name, 'reader-'+name)
    fingerprint = hashlib.sha256(json.dumps(c,sort_keys=True).encode()).hexdigest()+':'+reader.schema_fingerprint()
    canonical = {k:k for k in columns} | {'id':'external_order_id','org_key':'external_org_key',
        'store_key':'external_store_key','updated_at':'source_updated_at','deleted':'is_deleted'}
    contract = dict(relation=relation,primary_key='id',organization_column='org_key',store_column='store_key',
        updated_at_column='updated_at',reliable_updated_at=True,
        fields=[dict(source_column=k,canonical_column=canonical[k],logical_type=v,masking='none') for k,v in columns.items()])
    with psycopg.connect(os.environ['ADMIN_DSN'], row_factory=dict_row) as db:
        t = insert(db,'bi.tenants',dict(slug='p3-'+uuid4().hex,display_name='P3 synthetic'))['id']
        brand = insert(db,'bi.brands',dict(tenant_id=t,brand_code='A',name='A'))['id']
        store = insert(db,'bi.stores',dict(tenant_id=t,brand_id=brand,store_code='S1',name='S1'))['id']
        connection = insert(db,'bi_platform.source_connections',dict(connection_key=uuid4().hex,display_name='P3 synthetic',
            engine=c['engine'],scope_mode='shared',endpoint_ref=name,secret_ref='reader-'+name,
            status='active',approved_config_hash=fingerprint))['id']
        ds = insert(db,'bi.data_sources',dict(tenant_id=t,connection_id=connection,name='P3',status='active'))['id']
        insert(db,'bi_platform.source_tenant_routes',dict(tenant_id=t,connection_id=connection,data_source_id=ds,external_org_key='A'))
        insert(db,'bi.source_store_mappings',dict(tenant_id=t,data_source_id=ds,external_org_key='A',external_store_key='S1',brand_id=brand,store_id=store))
        dataset = insert(db,'bi.datasets',dict(tenant_id=t,data_source_id=ds,name='P3',entity_type='order_detail',status='active',source_contract=contract))['id']
        pipeline = insert(db,'bi.sync_pipelines',dict(tenant_id=t,dataset_id=dataset,data_source_id=ds,pipeline_key='p3',
            source_relation=relation,source_org_column='org_key',cursor_column='updated_at',primary_key_column='id',status='active',next_run_at='2000-01-01'))['id']
    case = dict(tenant=t,pipeline=pipeline,dataset=dataset,source_id=ds,connection=connection,store=store,brand=brand,
                registry=str(path),source=source,relation=relation,contract=contract,
                dsn=f"postgresql://bi_sync_worker_login:sync-test-only@{os.environ['TEST_DATABASE_HOST']}/bi_v3_test")
    yield case
    with source.cursor() as cur:
        if name == 'mysql':
            cur.execute(f"REVOKE SELECT({','.join(columns)}) ON {relation} FROM 'source_reader'@'%'")
        cur.execute(f'DROP TABLE {relation}')
    source.close()
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        db.execute("UPDATE bi.sync_pipelines SET status='disabled' WHERE id=%s",(pipeline,))


def run_for(case, kind='initial', full=False):
    with connect_as('connector_admin') as db:
        tenant(db, case['tenant'])
        return db.execute('''INSERT INTO bi.sync_runs(tenant_id,pipeline_id,data_source_id,run_key,run_type,full_reconcile)
          VALUES(%s,%s,%s,%s,%s,%s) RETURNING id''',
          (case['tenant'],case['pipeline'],case['source_id'],uuid4().hex,kind,full)).fetchone()[0]


def facts(case):
    with connect_as('api') as db:
        tenant(db,case['tenant'])
        return db.execute('SELECT external_order_id,net_amount,is_deleted FROM bi.fact_orders WHERE sync_pipeline_id=%s ORDER BY external_order_id', (case['pipeline'],)).fetchall()
