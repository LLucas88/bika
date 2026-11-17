"""Leased, fenced, isolated-only CRM worker. Checkpoint + facts + status commit together."""
import hashlib
import json
import os
import time
from datetime import timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

from crm_parser import Reject, fingerprint, parse


class LostLease(RuntimeError):
    pass


def connect():
    dsn = Path(os.environ['V4_WORKER_DSN_FILE']).read_text().strip() if os.getenv('V4_WORKER_DSN_FILE') else os.environ['V4_WORKER_DSN']
    db = psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5)
    role = db.execute("SELECT current_user AS name,rolsuper,rolbypassrls,EXISTS(SELECT 1 FROM pg_class c WHERE c.relowner=r.oid AND c.relnamespace='ingest'::regnamespace) AS owns FROM pg_roles r WHERE rolname=current_user").fetchone()
    if role['name'] != 'bi_v4_worker' or role['rolsuper'] or role['rolbypassrls'] or role['owns']:
        db.close()
        raise RuntimeError('restricted_worker_role_required')
    return db


def scope(db, job):
    db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(job['tenant_id']),))
    db.execute("SET LOCAL lock_timeout='5s'")
    db.execute("SET LOCAL statement_timeout='30s'")


def claim():
    with connect() as db:
        return db.execute('SELECT * FROM ingest.claim_crm_batch()').fetchone()


def fenced(db, job):
    live = db.execute('''SELECT * FROM ingest.batches WHERE id=%s AND claim_id=%s
                         AND status='processing' AND lease_until>clock_timestamp() FOR UPDATE''',
                      (job['id'], job['claim_id'])).fetchone()
    if not live:
        raise LostLease()


def apply(job, rows, *, before_commit=None, expected_route=None):
    with connect() as db:
        scope(db, job)
        fenced(db, job)
        route = db.execute('SELECT * FROM ingest.crm_routes WHERE collector_id=%s FOR UPDATE', (job['collector_id'],)).fetchone()
        if not route or not job['test_only'] or job['feed'] != 'crm_brand_day':
            raise Reject('unmapped_or_production')
        if expected_route and any(route[k] != expected_route[k] for k in ('brand_id','brand_name','crm_brand_id')):
            raise Reject('route_changed_during_parse')
        signature = fingerprint(rows)
        if route['last_capture']:
            if job['captured_at'] < route['last_capture']:
                raise Reject('stale_capture')
            if job['captured_at'] == route['last_capture'] and signature != route['last_fingerprint']:
                raise Reject('same_version_conflict')
        if job['captured_at'] > job['received_at']+timedelta(minutes=5):
            raise Reject('future_capture')
        for row in rows:
            if row['day'] > job['captured_at'].astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat():
                raise Reject('day_after_capture')
            db.execute('''INSERT INTO ingest.crm_history(batch_id,tenant_id,collector_id,brand_id,day,metrics,captured_at)
                          VALUES(%s,%s,%s,%s,%s,%s::jsonb,%s)''',
                       (job['id'],job['tenant_id'],job['collector_id'],route['brand_id'],row['day'],row['metrics'],job['captured_at']))
            db.execute('''INSERT INTO ingest.crm_current(tenant_id,brand_id,day,batch_id,captured_at,metrics)
                          VALUES(%s,%s,%s,%s,%s,%s::jsonb)
                          ON CONFLICT(tenant_id,brand_id,day) DO UPDATE
                          SET batch_id=EXCLUDED.batch_id,captured_at=EXCLUDED.captured_at,metrics=EXCLUDED.metrics
                          WHERE ingest.crm_current.captured_at<EXCLUDED.captured_at''',
                       (job['tenant_id'],route['brand_id'],row['day'],job['id'],job['captured_at'],row['metrics']))
        db.execute('UPDATE ingest.crm_routes SET last_capture=%s,last_fingerprint=%s WHERE collector_id=%s',
                   (job['captured_at'],signature,job['collector_id']))
        if before_commit:
            before_commit()
        changed = db.execute('''UPDATE ingest.batches SET status='succeeded',processed_at=clock_timestamp(),
                              claim_id=NULL,lease_until=NULL,error_code=NULL
                              WHERE id=%s AND claim_id=%s AND lease_until>clock_timestamp()''',
                             (job['id'],job['claim_id'])).rowcount
        if changed != 1:
            raise LostLease()


def failure(job, code, permanent=False):
    with connect() as db:
        scope(db, job)
        status = 'quarantined' if permanent else ('failed' if job['attempts']>=3 else 'received')
        db.execute('''UPDATE ingest.batches SET status=%s,error_code=%s,claim_id=NULL,lease_until=NULL,
                      next_attempt_at=clock_timestamp()+%s*interval '1 second'
                      WHERE id=%s AND claim_id=%s AND status='processing' AND lease_until>clock_timestamp()''',
                   (status,code,min(300,2**job['attempts']*5),job['id'],job['claim_id']))


def process(job, root):
    try:
        with connect() as db:
            scope(db, job)
            route = db.execute('SELECT * FROM ingest.crm_routes WHERE collector_id=%s', (job['collector_id'],)).fetchone()
        if not route:
            raise Reject('unknown_route')
        name = job['private_name']
        if Path(name).name != name or not name.endswith('.xlsx'):
            raise Reject('unsafe_raw_path')
        blob = (Path(root)/name).read_bytes()
        if len(blob) != job['size_bytes'] or hashlib.sha256(blob).hexdigest() != job['digest']:
            raise Reject('raw_hash_mismatch')
        rows = parse(blob, route['brand_id'], route['brand_name'])
        apply(job, rows, expected_route=route)
        return 'succeeded'
    except Reject as exc:
        failure(job, str(exc), permanent=True)
        return 'quarantined'
    except LostLease:
        return 'lost_lease'
    except (OSError, psycopg.Error):
        failure(job, 'transient_io_or_database')
        return 'retry_or_failed'


def main():
    import workbook_worker
    import api_table_worker
    while True:
        try:
            job = claim()
            if not job:
                job = workbook_worker.claim()
            if not job:
                job = api_table_worker.claim()
            Path('/tmp/bi-worker-heartbeat').write_text(str(time.time()))
            if job:
                handler = workbook_worker.process if job['feed'] == 'brand_workbook' else process
                if job['feed'] in ('quark_monthly_v1', 'quark_all_v1'):
                    handler = api_table_worker.process
                result = handler(job, os.environ['V4_STAGING_DIR'])
                print(json.dumps({'batch_id':str(job['id']),'worker_result':result,'isolated':True}),flush=True)
            else:
                time.sleep(5)
        except Exception:
            # No payload/DSN in logs. Crash recovery uses DB lease and finite attempts.
            print('worker_iteration_failed',flush=True)
            time.sleep(5)


if __name__ == '__main__':
    main()
