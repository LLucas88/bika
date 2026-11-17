"""Synthetic four-brand partial ingestion in a disposable PG17 only."""
import os,json,uuid,hashlib
from datetime import datetime
from pathlib import Path
import psycopg,pytest
import api_table_worker as store
from test_all_brand_partial import sample,BRANDS
from test_api_all import payload

def test_four_brands_partial_rows_history_and_rls(tmp_path):
 admin=os.environ['V4_WORKER_TEST_ADMIN'];entries=[]
 with psycopg.connect(admin) as db:
  assert db.execute('select current_database()').fetchone()[0]=='bi_v4_worker_tests'
 try:
  for bid,name in BRANDS:
   tenant,collector=uuid.uuid4(),uuid.uuid4();entries.append((tenant,collector,bid))
   with psycopg.connect(admin) as db:
    db.execute("INSERT INTO ingest.collectors VALUES(%s,%s,'quark_all_v1',%s,true,true)",(collector,tenant,uuid.uuid4().hex*2))
    db.execute("INSERT INTO ingest.api_table_routes(collector_id,tenant_id,brand_id,brand_name,feed) VALUES(%s,%s,%s,%s,'quark_all_v1')",(collector,tenant,bid,name))
   ids=[]
   full=json.loads(json.dumps(payload(),ensure_ascii=False).replace('演示品牌丙',name).replace('9000003',bid));full['captured_at']='2026-11-06T01:29:00Z'
   for p in [full,sample(bid,name)]:
    blob=json.dumps(p).encode();digest=hashlib.sha256(blob).hexdigest();filename=uuid.uuid4().hex+'.json';(tmp_path/filename).write_bytes(blob)
    with psycopg.connect(admin) as db:
     batch=db.execute("""INSERT INTO ingest.batches(collector_id,tenant_id,feed,test_only,client_key,digest,private_name,size_bytes,captured_at)
      VALUES(%s,%s,'quark_all_v1',true,%s,%s,%s,%s,%s) RETURNING id""",(collector,tenant,uuid.uuid4().hex*2,digest,filename,len(blob),datetime.fromisoformat(p['captured_at'].replace('Z','+00:00')))).fetchone()[0]
    ids.append(batch);assert store.process(store.claim(),tmp_path)=='succeeded'
   with psycopg.connect(admin) as db:
    assert db.execute('SELECT last_batch FROM ingest.api_table_routes WHERE collector_id=%s',(collector,)).fetchone()[0]==ids[1]
    assert db.execute('SELECT business_rows FROM ingest.api_table_runs WHERE batch_id=%s',(ids[0],)).fetchone()[0]==36
    assert db.execute('SELECT business_rows FROM ingest.api_table_runs WHERE batch_id=%s',(ids[1],)).fetchone()[0]==35
   with psycopg.connect(os.environ['V4_METRICS_DSN']) as db:
    assert db.execute('SELECT count(*) FROM ingest.api_table_rows').fetchone()[0]==0
    db.execute("SELECT set_config('app.tenant_id',%s,true),set_config('app.brand_id',%s,true)",(str(tenant),bid))
    failed=db.execute("""SELECT CASE WHEN headers->>'collection_status'='unavailable' THEN NULL ELSE row_count END,
      headers->>'reason_code',headers->>'source_empty' FROM ingest.api_table_sheets WHERE batch_id=%s AND headers->>'collection_status'='unavailable'""",(ids[1],)).fetchall()
    assert failed==[(None,'SOURCE_QUERY_FAILED','false')]
    assert db.execute('SELECT count(*) FROM ingest.api_table_rows WHERE batch_id=%s',(ids[1],)).fetchone()[0]==35
    other=next(i for i,_ in BRANDS if i!=bid);db.execute("SELECT set_config('app.brand_id',%s,true)",(other,))
    assert db.execute('SELECT count(*) FROM ingest.api_table_rows').fetchone()[0]==0
    with pytest.raises(psycopg.errors.InsufficientPrivilege):db.execute('DELETE FROM ingest.api_table_rows')
 finally:
  with psycopg.connect(admin) as db:
   for tenant,collector,bid in entries:
    db.execute('UPDATE ingest.api_table_routes SET last_batch=NULL WHERE tenant_id=%s',(tenant,))
    for table in ['api_table_rows','api_table_sheets','api_table_runs','api_table_routes','batches','collectors']:
     db.execute('DELETE FROM ingest.'+table+' WHERE tenant_id=%s',(tenant,))
