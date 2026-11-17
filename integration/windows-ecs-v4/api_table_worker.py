"""Immutable whole-api_table import, never infer logical row update keys."""
import hashlib
from datetime import timedelta
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

import worker
from crm_parser import Reject
from api_table import parse_api_table
from api_all import parse_api_all


def claim():
    with worker.connect() as db:
        return db.execute('SELECT * FROM ingest.claim_api_table_batch()').fetchone()


def apply(job, sheets, expected_route, before_commit=None):
    with worker.connect() as db:
        worker.scope(db, job)
        worker.fenced(db, job)
        route = db.execute('SELECT * FROM ingest.api_table_routes WHERE collector_id=%s FOR UPDATE',
                           (job['collector_id'],)).fetchone()
        if not route or not job['test_only'] or job['feed'] not in ('quark_monthly_v1', 'quark_all_v1') or route['feed'] != job['feed']:
            raise Reject('unmapped_or_production')
        if any(route[k] != expected_route[k] for k in ('brand_id', 'brand_name', 'tenant_id')):
            raise Reject('route_changed_during_parse')
        if job['captured_at'] > job['received_at'] + timedelta(minutes=5):
            raise Reject('future_capture')
        if route['last_capture'] and job['captured_at'] < route['last_capture']:
            raise Reject('stale_capture')
        if route['last_capture'] == job['captured_at'] and route['last_digest'] != job['digest']:
            raise Reject('same_version_conflict')
        context = (job['id'], job['tenant_id'], route['brand_id'])
        db.execute('''INSERT INTO ingest.api_table_runs
          (batch_id,tenant_id,brand_id,collector_id,captured_at,business_rows,sheet_count)
          VALUES(%s,%s,%s,%s,%s,%s,%s)''',
          context + (job['collector_id'], job['captured_at'],
                     sum(len(s['rows']) for s in sheets if not s['metadata']), len(sheets)))
        with db.cursor() as cur:
            for s in sheets:
                db.execute('''INSERT INTO ingest.api_table_sheets
                  (batch_id,tenant_id,brand_id,sheet_name,headers,merges,row_count,is_metadata)
                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s)''',
                  context + (s['name'], Jsonb(s['headers']), Jsonb(s['merges']), len(s['rows']), s['metadata']))
                cur.executemany('''INSERT INTO ingest.api_table_rows
                  (batch_id,tenant_id,brand_id,sheet_name,row_number,cells) VALUES(%s,%s,%s,%s,%s,%s)''',
                  [context + (s['name'], r['row_number'], Jsonb(r['cells'])) for r in s['rows']])
        db.execute('''UPDATE ingest.api_table_routes SET last_capture=%s,last_digest=%s,last_batch=%s
                      WHERE collector_id=%s''', (job['captured_at'], job['digest'], job['id'], job['collector_id']))
        if before_commit:
            before_commit()
        if db.execute('''UPDATE ingest.batches SET status='succeeded',processed_at=clock_timestamp(),
          claim_id=NULL,lease_until=NULL,error_code=NULL WHERE id=%s AND claim_id=%s
          AND lease_until>clock_timestamp()''', (job['id'], job['claim_id'])).rowcount != 1:
            raise worker.LostLease()


def process(job, root):
    try:
        with worker.connect() as db:
            worker.scope(db, job)
            route = db.execute('SELECT * FROM ingest.api_table_routes WHERE collector_id=%s',
                               (job['collector_id'],)).fetchone()
        if not route:
            raise Reject('unknown_route')
        name = job['private_name']
        if Path(name).name != name or not name.endswith('.json'):
            raise Reject('unsafe_raw_path')
        blob = (Path(root) / name).read_bytes()
        if len(blob) != job['size_bytes'] or hashlib.sha256(blob).hexdigest() != job['digest']:
            raise Reject('raw_hash_mismatch')
        parser = parse_api_all if job['feed'] == 'quark_all_v1' else parse_api_table
        apply(job, parser(blob, route['brand_id'], route['brand_name']), route)
        return 'succeeded'
    except Reject as exc:
        worker.failure(job, str(exc), permanent=True)
        return 'quarantined'
    except worker.LostLease:
        return 'lost_lease'
    except (OSError, psycopg.Error):
        worker.failure(job, 'transient_io_or_database')
        return 'retry_or_failed'
