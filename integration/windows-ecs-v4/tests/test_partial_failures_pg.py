"""Synthetic PG integration, separate from real source acceptance."""
import os,psycopg
import api_table_worker as store
from test_multi_brand_pg import two_brands
from test_partial_failures import sample
def test_failure_metadata_and_real_rows_roundtrip(two_brands):
 admin,entries,root,add=two_brands
 batch,_=add(1,sample())
 assert store.process(store.claim(),root)=='succeeded'
 with psycopg.connect(admin) as db:
  assert db.execute('SELECT sheet_count,business_rows FROM ingest.api_table_runs WHERE batch_id=%s',(batch,)).fetchone()==(36,30)
  assert db.execute('SELECT count(*) FROM ingest.api_table_rows WHERE batch_id=%s',(batch,)).fetchone()[0]==30
  failed=db.execute("SELECT row_count,headers FROM ingest.api_table_sheets WHERE batch_id=%s AND headers->>'reason_code'='SOURCE_QUERY_FAILED'",(batch,)).fetchall()
  assert len(failed)==1 and failed[0][0]==0 and failed[0][1]['source_total'] is None and not failed[0][1]['source_empty']
 with psycopg.connect(os.environ['V4_METRICS_DSN']) as db:
  assert db.execute('SELECT count(*) FROM ingest.api_table_sheets').fetchone()[0]==0
  db.execute("SELECT set_config('app.tenant_id',%s,true),set_config('app.brand_id','900002',true)",(str(entries[0][0]),))
  assert db.execute('SELECT count(*) FROM ingest.api_table_sheets').fetchone()[0]==0
