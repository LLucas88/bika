"""Trusted run-id entry point. Source reads are not a distributed transaction.

Each bounded run stages an entire consistent source scan in a private temporary
file, then atomically publishes facts, checkpoint and success in PostgreSQL.
Crashes before commit restart the scan; committed runs ignore duplicate delivery.
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
import pickle
import tempfile
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from core.sources.reader import SourceReader, SourceError


class SyncError(Exception):
    def __init__(self, code, row_hash=None):
        self.code, self.row_hash = code, row_hash
        super().__init__(code)


def context(db, tenant):
    db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(tenant),))
    db.execute("SET LOCAL statement_timeout='15s'")
    db.execute("SET LOCAL lock_timeout='5s'")


def runtime(dsn, role):
    db = psycopg.connect(dsn.replace('postgresql+psycopg:', 'postgresql:'),
                          connect_timeout=3, row_factory=dict_row)
    flags = db.execute('SELECT current_user,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user').fetchone()
    if tuple(flags.values()) != (role,False,False,False,False):
        db.close()
        raise SyncError('UNSAFE_SYNC_ROLE')
    db.commit()
    return db


def load_job(db, run):
    row = db.execute('''SELECT p.*, d.source_contract,d.entity_type,d.status AS dataset_status,
      s.connection_id,s.status AS source_status,t.status AS tenant_status,
      c.engine,c.endpoint_ref,c.secret_ref,c.approved_config_hash,c.status AS connection_status,
      c.scope_mode,c.dedicated_tenant_id
      FROM bi.sync_pipelines p JOIN bi.datasets d ON d.tenant_id=p.tenant_id AND d.id=p.dataset_id
      JOIN bi.data_sources s ON s.tenant_id=p.tenant_id AND s.id=p.data_source_id
      JOIN bi.tenants t ON t.id=p.tenant_id
      JOIN bi_platform.source_connections c ON c.id=s.connection_id
      WHERE p.tenant_id=%s AND p.id=%s''',
      (run['tenant_id'],run['pipeline_id'])).fetchone()
    if not row or any(row[k]!='active' for k in ('status','dataset_status','source_status','tenant_status','connection_status')):
        raise SyncError('SYNC_CONFIGURATION_INACTIVE')
    if row['scope_mode']=='dedicated' and row['dedicated_tenant_id']!=run['tenant_id']:
        raise SyncError('DEDICATED_TENANT_MISMATCH')
    return row


def approved_reader(job, registry):
    reader = SourceReader(registry, job['endpoint_ref'],job['secret_ref'])
    pinned = (job['approved_config_hash'] or '').split(':')
    fingerprint = hashlib.sha256(json.dumps(reader.config,sort_keys=True).encode()).hexdigest()
    if reader.engine!=job['engine'] or len(pinned)!=2 or pinned[0]!=fingerprint:
        raise SyncError('SOURCE_APPROVAL_REQUIRED')
    reader.approved_schema = pinned[1]
    return reader


def row_hash(row):
    return hashlib.sha256(json.dumps(row,sort_keys=True,default=str).encode()).hexdigest()


def canonical_row(row, contract, grain):
    values = {f['canonical_column']:row[f['source_column']] for f in contract['fields'] if f['masking']=='none'}
    required = {'external_org_key','external_store_key','business_date','source_updated_at','currency','net_amount','is_deleted'}
    required |= {'external_order_id','status','refund_amount'} if grain=='order_detail' else {'valid_orders'}
    if not required <= values.keys() or any(values[k] is None for k in required):
        raise SyncError('CANONICAL_FIELDS_REQUIRED',row_hash(row))
    allowed = required | {'gross_amount','item_units','placed_at'}
    values = {k:v for k,v in values.items() if k in allowed}
    if grain=='order_detail' and values['status'] not in ('valid','cancelled','refunded','partially_refunded','unknown'):
        raise SyncError('INVALID_ORDER_STATUS',row_hash(row))
    if not isinstance(values['business_date'],date) or not isinstance(values['source_updated_at'],datetime):
        raise SyncError('INVALID_SOURCE_DATE',row_hash(row))
    if grain=='store_day_aggregate' and (not isinstance(values['valid_orders'],int) or values['valid_orders']<0):
        raise SyncError('INVALID_ORDER_COUNT',row_hash(row))
    for k in ('external_org_key','external_store_key','external_order_id'):
        if k in values:
            values[k] = str(values[k])
    if values['is_deleted'] not in (0,1,False,True):
        raise SyncError('INVALID_TOMBSTONE',row_hash(row))
    values['is_deleted'] = bool(values['is_deleted'])
    values['source_updated_at'] = values['source_updated_at'].replace(tzinfo=timezone.utc)
    if len(values['currency'])!=3 or not values['currency'].isupper():
        raise SyncError('INVALID_CURRENCY',row_hash(row))
    for key in ('net_amount','refund_amount','gross_amount'):
        if key in values and values[key] is not None:
            value = Decimal(values[key])
            if not value.is_finite() or value!=value.quantize(Decimal('.01')):
                raise SyncError('INVALID_AMOUNT',row_hash(row))
    return values


def publish_row(db, job, run, row):
    contract = job['source_contract']
    values = canonical_row(row,contract,job['entity_type'])
    mapping = db.execute('''SELECT m.brand_id,m.store_id FROM bi.source_store_mappings m
      JOIN bi_platform.source_tenant_routes r ON r.tenant_id=m.tenant_id AND r.data_source_id=m.data_source_id
        AND r.external_org_key=m.external_org_key
      JOIN bi.brands b ON b.tenant_id=m.tenant_id AND b.id=m.brand_id
      JOIN bi.stores s ON s.tenant_id=m.tenant_id AND s.brand_id=m.brand_id AND s.id=m.store_id
      WHERE m.tenant_id=%s AND m.data_source_id=%s AND r.connection_id=%s
        AND m.external_org_key=%s AND m.external_store_key=%s
        AND m.status='active' AND r.status='active' AND b.status='active' AND s.status='active'
      ''', (run['tenant_id'],job['data_source_id'],job['connection_id'],
      values['external_org_key'],values['external_store_key'])).fetchone()
    if not mapping:
        raise SyncError('STORE_MAPPING_MISSING',row_hash(row))
    values.update(mapping)
    values.update(tenant_id=run['tenant_id'],data_source_id=job['data_source_id'],
                  sync_pipeline_id=job['id'],source_pk=str(row[contract['primary_key']]),
                  source_row_hash=row_hash(row),last_sync_run_id=run['id'])
    table = 'fact_orders' if job['entity_type']=='order_detail' else 'fact_store_day'
    old = db.execute(sql.SQL('SELECT * FROM bi.{} WHERE tenant_id=%s AND sync_pipeline_id=%s AND source_pk=%s FOR UPDATE').format(sql.Identifier(table)),
                     (run['tenant_id'],job['id'],values['source_pk'])).fetchone()
    if old:
        identity = ['external_org_key','external_store_key','brand_id','store_id']
        identity += ['business_date'] if table=='fact_store_day' else ['external_order_id']
        if any(old[k]!=values[k] for k in identity):
            raise SyncError('SOURCE_IDENTITY_CHANGED',values['source_row_hash'])
        if old['source_updated_at']==values['source_updated_at'] and old['source_row_hash']!=values['source_row_hash']:
            raise SyncError('SOURCE_VERSION_CONFLICT',values['source_row_hash'])
        if old['source_updated_at']>=values['source_updated_at']:
            db.execute(sql.SQL('UPDATE bi.{} SET last_sync_run_id=%s WHERE id=%s AND tenant_id=%s').format(sql.Identifier(table)),
                       (run['id'],old['id'],run['tenant_id']))
            return False
    columns = list(values)
    db.execute(sql.SQL('INSERT INTO bi.{} ({}) VALUES ({}) ON CONFLICT(tenant_id,sync_pipeline_id,source_pk) DO UPDATE SET {}').format(
        sql.Identifier(table),sql.SQL(',').join(map(sql.Identifier,columns)),
        sql.SQL(',').join(sql.Placeholder() for _ in columns),
        sql.SQL(',').join(sql.SQL('{}=EXCLUDED.{}').format(sql.Identifier(k),sql.Identifier(k)) for k in columns)),list(values.values()))
    return True


def execute_run(run_id, dsn, registry):
    """No tenant_id accepted from a queue. Non-owner role reads a trusted DB locator."""
    run_id = UUID(str(run_id))
    with runtime(dsn,'bi_sync_worker_login') as db:
        locator = db.execute('SELECT tenant_id FROM bi_platform.sync_dispatch WHERE run_id=%s',(run_id,)).fetchone()
        if not locator:
            return 'ignored'
        t = locator['tenant_id']
        context(db,t)
        run = db.execute('SELECT * FROM bi.sync_runs WHERE id=%s AND tenant_id=%s FOR UPDATE',(run_id,t)).fetchone()
        if not run or run['status'] not in ('queued','running') or run['available_at']>datetime.now(timezone.utc):
            return 'ignored'
        if run['status']=='running' and run['lease_until'] and run['lease_until']>datetime.now(timezone.utc):
            return 'busy'
        lock_key = int.from_bytes(hashlib.sha256(str(run['pipeline_id']).encode()).digest()[:8],signed=True)
        if not db.execute('SELECT pg_try_advisory_lock(%s) AS acquired',(lock_key,)).fetchone()['acquired']:
            return 'busy'
        token = uuid4()
        db.execute("""UPDATE bi.sync_runs SET status='running',lease_token=%s,lease_until=now()+interval '120 seconds',
          heartbeat_at=now(),started_at=coalesce(started_at,now()),attempt=attempt+1 WHERE id=%s""",(token,run_id))
        db.commit()
        try:
            context(db,t)
            job = load_job(db,run)
            contract = job['source_contract']
            checkpoint = db.execute('SELECT cursor_value FROM bi.sync_checkpoints WHERE tenant_id=%s AND pipeline_id=%s',(t,job['id'])).fetchone()
            previous = checkpoint['cursor_value'] if checkpoint else {}
            since = None
            if run['run_type']=='scheduled' and job['sync_mode']=='incremental_ts' and previous.get('timestamp'):
                since = datetime.fromisoformat(previous['timestamp'])-timedelta(seconds=job['overlap_seconds'])
            from_date = None
            if run['run_type']=='reconcile' and not run['full_reconcile']:
                from_date = (datetime.now(timezone.utc)-timedelta(days=7)).date()
            date_column = next((f['source_column'] for f in contract['fields'] if f['canonical_column']=='business_date'),None)
            if from_date and not date_column:
                raise SyncError('BUSINESS_DATE_REQUIRED')
            orgs = tuple(r['external_org_key'] for r in db.execute('''SELECT external_org_key FROM bi_platform.source_tenant_routes
              WHERE tenant_id=%s AND connection_id=%s AND data_source_id=%s AND status='active' ''',
              (t,job['connection_id'],job['data_source_id'])))
            db.commit()
            reader = approved_reader(job,registry)
            reader.verify_primary_key(contract['relation'],contract['primary_key'])
            count, high = 0, None
            with tempfile.TemporaryFile() as staged:
                with reader.scan(contract['relation'],tuple(f['source_column'] for f in contract['fields']),
                    contract['organization_column'],orgs,contract['primary_key'],contract['updated_at_column'],
                    batch_size=job['batch_size'],since=since,business_date=date_column,from_date=from_date) as scan:
                    for page in scan.pages():
                        count += len(page)
                        if count>100000:
                            raise SyncError('RUN_ROW_LIMIT_EXCEEDED')
                        pickle.dump(page,staged)
                        high = page[-1]
                        context(db,t)
                        db.execute("UPDATE bi.sync_runs SET heartbeat_at=now(),lease_until=now()+interval '120 seconds' WHERE id=%s AND lease_token=%s",(run_id,token))
                        db.commit()
                context(db,t)
                # Config writes take the exclusive counterpart through DB triggers.
                # Revalidate only after acquiring this shared publication fence.
                db.execute('SELECT pg_advisory_xact_lock_shared(7309001)')
                locked = db.execute('SELECT * FROM bi.sync_runs WHERE id=%s FOR UPDATE',(run_id,)).fetchone()
                if locked['lease_token']!=token or locked['lease_until']<datetime.now(timezone.utc):
                    raise SyncError('LEASE_LOST')
                current = load_job(db,run)
                if current!=job:
                    raise SyncError('SYNC_CONFIGURATION_CHANGED')
                staged.seek(0)
                upserted = 0
                while True:
                    try:
                        page = pickle.load(staged)
                    except EOFError:
                        break
                    for row in page:
                        upserted += int(publish_row(db,job,run,row))
                if run['full_reconcile'] or job['sync_mode']=='full_snapshot':
                    table = 'fact_orders' if job['entity_type']=='order_detail' else 'fact_store_day'
                    db.execute(sql.SQL('UPDATE bi.{} SET is_deleted=true,last_sync_run_id=%s,updated_at=now() WHERE tenant_id=%s AND sync_pipeline_id=%s AND last_sync_run_id IS DISTINCT FROM %s').format(sql.Identifier(table)),
                               (run_id,t,job['id'],run_id))
                elif run['run_type']=='reconcile' and from_date:
                    # The source scan covered only the recent business-date window.
                    # Apply hard-delete inference to that exact target window; older
                    # facts remain untouched until a complete reconciliation.
                    table = 'fact_orders' if job['entity_type']=='order_detail' else 'fact_store_day'
                    db.execute(sql.SQL('''UPDATE bi.{} SET is_deleted=true,last_sync_run_id=%s,updated_at=now()
                      WHERE tenant_id=%s AND sync_pipeline_id=%s AND business_date >= %s
                        AND last_sync_run_id IS DISTINCT FROM %s''').format(sql.Identifier(table)),
                      (run_id,t,job['id'],from_date,run_id))
                cursor = previous if high is None else {'timestamp':high[contract['updated_at_column']].replace(tzinfo=timezone.utc).isoformat(),
                                                   'pk':high[contract['primary_key']]}
                if previous.get('timestamp') and (not cursor or (previous['timestamp'],previous['pk'])>(cursor['timestamp'],cursor['pk'])):
                    cursor = previous
                db.execute('''INSERT INTO bi.sync_checkpoints(tenant_id,pipeline_id,cursor_value,version,last_success_at,data_as_of)
                  VALUES(%s,%s,%s,1,now(),%s) ON CONFLICT(tenant_id,pipeline_id) DO UPDATE SET
                  cursor_value=EXCLUDED.cursor_value,version=bi.sync_checkpoints.version+1,last_success_at=now(),
                  data_as_of=EXCLUDED.data_as_of,updated_at=now()''',
                  (t,job['id'],Jsonb(cursor),cursor.get('timestamp')))
                db.execute("""UPDATE bi.sync_runs SET status='succeeded',finished_at=now(),lease_until=NULL,
                  processed_rows=%s,upserted_rows=%s,unchanged_rows=%s,cursor_to=%s,error_code=NULL WHERE id=%s AND lease_token=%s""",
                  (count,upserted,count-upserted,Jsonb(cursor),run_id,token))
                db.commit()
            return 'succeeded'
        except Exception as exc:
            db.rollback()
            code = exc.code if isinstance(exc,(SyncError,SourceError)) else 'SYNC_FAILED'
            context(db,t)
            retryable = code in ('SOURCE_CONNECTION_OR_QUERY_FAILED','SOURCE_BUSY','SYNC_FAILED')
            db.execute("""UPDATE bi.sync_runs SET status=CASE WHEN %s AND attempt<5 THEN 'queued' ELSE 'failed' END,
              available_at=now()+least(300,power(2,attempt)::integer)*interval '1 second',
              error_code=%s,finished_at=now(),lease_until=NULL WHERE id=%s AND lease_token=%s""",(retryable,code,run_id,token))
            if code=='SCHEMA_DRIFT':
                db.execute("UPDATE bi.sync_pipelines SET status='error' WHERE tenant_id=%s AND id=%s",(t,run['pipeline_id']))
            if isinstance(exc,SyncError) and exc.row_hash:
                db.execute('UPDATE bi.sync_runs SET quarantined_rows=quarantined_rows+1 WHERE id=%s AND lease_token=%s',(run_id,token))
                db.execute('''INSERT INTO bi.sync_quarantine_rows(tenant_id,sync_run_id,source_row_hash,reason_code)
                  VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING''',(t,run_id,exc.row_hash,code))
            db.commit()
            return 'failed'
