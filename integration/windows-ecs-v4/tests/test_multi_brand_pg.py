"""Synthetic data in disposable PostgreSQL 17 only; never live business acceptance."""
import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
import psycopg
import pytest
import api_table_worker as store
import worker
from api_all import parse_api_all
from test_multi_brand import other_brand


@pytest.fixture
def two_brands(tmp_path):
    admin=os.environ['V4_WORKER_TEST_ADMIN']
    entries=[]
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT current_database()').fetchone()[0]=='bi_v4_worker_tests'
        for bid,name in [('900001','演示品牌甲'),('900002','演示品牌乙')]:
            tenant,collector=uuid.uuid4(),uuid.uuid4()
            db.execute("INSERT INTO ingest.collectors VALUES(%s,%s,'quark_all_v1',%s,true,true)",(collector,tenant,uuid.uuid4().hex*2))
            db.execute("INSERT INTO ingest.api_table_routes(collector_id,tenant_id,brand_id,brand_name,feed) VALUES(%s,%s,%s,%s,'quark_all_v1')",(collector,tenant,bid,name))
            entries.append((tenant,collector,bid,name))
    def add(index,payload=None):
        tenant,collector,bid,name=entries[index]
        p=json.loads(json.dumps(other_brand(),ensure_ascii=False).replace('演示品牌甲',name).replace('900001',bid)) if payload is None else payload
        blob=json.dumps(p).encode();digest=hashlib.sha256(blob).hexdigest();filename=uuid.uuid4().hex+'.json'
        (tmp_path/filename).write_bytes(blob)
        with psycopg.connect(admin) as db:
            batch=db.execute('''INSERT INTO ingest.batches(collector_id,tenant_id,feed,test_only,client_key,digest,private_name,size_bytes,captured_at)
              VALUES(%s,%s,'quark_all_v1',true,%s,%s,%s,%s,%s) RETURNING id''',
              (collector,tenant,uuid.uuid4().hex*2,digest,filename,len(blob),datetime(2026,11,6,1,30,tzinfo=timezone.utc))).fetchone()[0]
        return batch,p
    yield admin,entries,tmp_path,add
    with psycopg.connect(admin) as db:
        for tenant,_,_,_ in entries:
            db.execute('UPDATE ingest.api_table_routes SET last_batch=NULL WHERE tenant_id=%s',(tenant,))
            for table in ['api_table_rows','api_table_sheets','api_table_runs','api_table_routes','batches','collectors']:
                db.execute('DELETE FROM ingest.'+table+' WHERE tenant_id=%s',(tenant,))


def test_two_brand_roundtrip_and_rls(two_brands):
    admin,entries,root,add=two_brands
    batches=[]
    for index in range(2):
        batch,p=add(index);batches.append(batch)
        assert store.process(store.claim(),root)=='succeeded'
        expected=parse_api_all(json.dumps(p).encode(),entries[index][2],entries[index][3])
        with psycopg.connect(admin) as db:
            assert db.execute('SELECT sheet_count,business_rows FROM ingest.api_table_runs WHERE batch_id=%s',(batch,)).fetchone()==(36,36)
            for sheet in expected:
                assert db.execute('SELECT headers FROM ingest.api_table_sheets WHERE batch_id=%s AND sheet_name=%s',(batch,sheet['name'])).fetchone()[0]==sheet['headers']
                assert db.execute('SELECT cells FROM ingest.api_table_rows WHERE batch_id=%s AND sheet_name=%s',(batch,sheet['name'])).fetchone()[0]==sheet['rows'][0]['cells']
    with worker.connect() as db:
        assert db.execute('SELECT count(*) AS n FROM ingest.api_table_rows').fetchone()['n']==0
        worker.scope(db,{'tenant_id':entries[0][0]})
        assert db.execute('SELECT DISTINCT brand_id FROM ingest.api_table_rows').fetchall()==[{'brand_id':'900001'}]
    with psycopg.connect(os.environ['V4_METRICS_DSN']) as db:
        assert db.execute('SELECT count(*) FROM ingest.api_table_rows').fetchone()[0]==0
        db.execute("SELECT set_config('app.tenant_id',%s,true),set_config('app.brand_id','900002',true)",(str(entries[0][0]),))
        assert db.execute('SELECT count(*) FROM ingest.api_table_rows').fetchone()[0]==0
        db.execute("SELECT set_config('app.brand_id','900001',true)")
        assert db.execute('SELECT count(*) FROM ingest.api_table_rows').fetchone()[0]==36
        with pytest.raises(psycopg.errors.InsufficientPrivilege):db.execute('DELETE FROM ingest.api_table_rows')
    assert store.claim() is None


def test_cross_brand_snapshot_quarantined_without_facts(two_brands):
    admin,entries,root,add=two_brands
    batch,_=add(1,other_brand())
    assert store.process(store.claim(),root)=='quarantined'
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT status FROM ingest.batches WHERE id=%s',(batch,)).fetchone()[0]=='quarantined'
        assert db.execute('SELECT count(*) FROM ingest.api_table_runs WHERE batch_id=%s',(batch,)).fetchone()[0]==0


def test_failure_does_not_block_another_brand(two_brands):
    _,_,root,add=two_brands
    bad=other_brand();bad['datasets'].pop()
    add(0,bad);add(1)
    assert store.process(store.claim(),root)=='quarantined'
    assert store.process(store.claim(),root)=='succeeded'


def test_verified_empty_roundtrip(two_brands):
    from test_verified_empty import empty
    admin,_,root,add=two_brands
    payload,d=empty();batch,_=add(0,payload)
    assert store.process(store.claim(),root)=='succeeded'
    with psycopg.connect(admin) as db:
        saved=db.execute("SELECT headers,row_count FROM ingest.api_table_sheets WHERE batch_id=%s AND sheet_name='经营-流失竞对-点击后流向竞对明细'",(batch,)).fetchone()
        assert saved[1]==0 and saved[0]['source_empty'] is True
        assert saved[0]['empty_query_proof']==d['empty_query_proof']
        assert db.execute('SELECT sheet_count,business_rows FROM ingest.api_table_runs WHERE batch_id=%s',(batch,)).fetchone()==(36,35)


def test_headerless_provenance_roundtrip(two_brands):
    from test_verified_empty import headerless_wind
    admin,_,root,add=two_brands
    payload,d=headerless_wind();batch,_=add(1,payload)
    assert store.process(store.claim(),root)=='succeeded'
    with psycopg.connect(admin) as db:
        h,n=db.execute("SELECT headers,row_count FROM ingest.api_table_sheets WHERE batch_id=%s AND sheet_name='货品-货品风向标-TOP50货品经营MTD'",(batch,)).fetchone()
        assert n==0 and h['source_columns']==[] and h['schema_provenance']==d['schema_provenance']
        assert h['empty_query_proof']==d['empty_query_proof']
        assert db.execute('SELECT sheet_count,business_rows FROM ingest.api_table_runs WHERE batch_id=%s',(batch,)).fetchone()==(36,35)
