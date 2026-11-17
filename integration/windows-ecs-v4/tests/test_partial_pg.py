"""Synthetic isolated PG acceptance: partial metadata, real rows and RLS."""
import os,json
import psycopg
import api_table_worker as store
from test_multi_brand_pg import two_brands
from test_partial_category import partial

def test_partial_pg_roundtrip_and_failed_replacement_keeps_history(two_brands):
 admin,entries,root,add=two_brands
 batch,p=add(1,partial())
 assert store.process(store.claim(),root)=='succeeded'
 with psycopg.connect(admin) as db:
  assert db.execute('SELECT sheet_count,business_rows FROM ingest.api_table_runs WHERE batch_id=%s',(batch,)).fetchone()==(36,31)
  records=db.execute("SELECT headers,row_count FROM ingest.api_table_sheets WHERE batch_id=%s AND headers->>'collection_status'='unavailable'",(batch,)).fetchall()
  assert len(records)==5 and all(n==0 and h['source_total'] is None and h['source_empty'] is False for h,n in records)
  assert db.execute('SELECT count(*) FROM ingest.api_table_rows WHERE batch_id=%s',(batch,)).fetchone()[0]==31
 bad=partial();bad['datasets'].pop()
 rejected,_=add(1,bad)
 assert store.process(store.claim(),root)=='quarantined'
 with psycopg.connect(admin) as db:
  assert db.execute('SELECT last_batch FROM ingest.api_table_routes WHERE collector_id=%s',(entries[1][1],)).fetchone()[0]==batch
  assert db.execute('SELECT count(*) FROM ingest.api_table_runs WHERE batch_id=%s',(rejected,)).fetchone()[0]==0
 with psycopg.connect(os.environ['V4_METRICS_DSN']) as db:
  assert db.execute('SELECT count(*) FROM ingest.api_table_sheets').fetchone()[0]==0
  db.execute("SELECT set_config('app.tenant_id',%s,true),set_config('app.brand_id','900002',true)",(str(entries[0][0]),))
  assert db.execute('SELECT count(*) FROM ingest.api_table_sheets').fetchone()[0]==0
  db.execute("SELECT set_config('app.tenant_id',%s,true)",(str(entries[1][0]),))
  assert db.execute("SELECT count(*) FROM ingest.api_table_sheets WHERE headers->>'collection_status'='unavailable'").fetchone()[0]==5
