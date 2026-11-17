from contextlib import contextmanager
import hashlib
import json

from sqlalchemy import text

from core.authz.oidc import deny
from core.config import settings
from core.data_access.tenant import create_runtime_engine
from core.sources.reader import SourceReader, SourceError


@contextmanager
def transaction(tenant_id=None):
    if not settings().connector_database_url:
        deny('CONNECTOR_NOT_CONFIGURED', 503)
    engine = create_runtime_engine(settings().connector_database_url, connect_args={'connect_timeout':3}, pool_size=1, max_overflow=0)
    try:
        with engine.begin() as db:
            role = db.execute(text('SELECT current_user,rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user')).one()
            if tuple(role) != ('bi_connector_admin_login', False, False):
                deny('UNSAFE_CONNECTOR_ROLE', 503)
            db.execute(text("SET LOCAL statement_timeout='5s'"))
            if tenant_id:
                db.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {'tenant':str(tenant_id)})
            yield db
    finally:
        engine.dispose()


def audit(db, actor, action, resource_id, outcome='allowed'):
    db.execute(text('''INSERT INTO bi_platform.platform_audit_events(actor_user_id,action,resource_type,resource_id,outcome)
      VALUES (:actor,:action,'source_connection',:id,:outcome)'''),
      dict(actor=actor, action=action, id=str(resource_id), outcome=outcome))


def reader_for(row, *, require_approval=True):
    reader = SourceReader(settings().source_registry_path, row['endpoint_ref'], row['secret_ref'])
    if reader.engine != row['engine']:
        raise SourceError('SOURCE_ENGINE_MISMATCH')
    fingerprint = hashlib.sha256(json.dumps(reader.config, sort_keys=True).encode()).hexdigest()
    if require_approval:
        pinned=(row['approved_config_hash'] or '').split(':')
        if row['status']!='active' or len(pinned)!=2 or pinned[0]!=fingerprint:
            raise SourceError('SOURCE_APPROVAL_REQUIRED')
        if reader.schema_fingerprint()!=pinned[1]:
            raise SourceError('SCHEMA_DRIFT')
        reader.approved_schema=pinned[1]
    return reader, fingerprint


def connection(db, connection_id, lock=False):
    row = db.execute(text('SELECT * FROM bi_platform.source_connections WHERE id=:id' + (' FOR UPDATE' if lock else '')), {'id':connection_id}).mappings().first()
    if not row:
        deny('RESOURCE_NOT_FOUND', 404)
    return row


def quarantine(db, connection_id, row, reason):
    row_hash = hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()
    db.execute(text('''INSERT INTO bi_platform.unrouted_source_events(connection_id,source_row_hash,reason_code)
      VALUES (:id,:hash,:reason) ON CONFLICT (connection_id,source_row_hash,reason_code) DO NOTHING'''),
      {'id':connection_id, 'hash':row_hash, 'reason':reason})
    return row_hash


def pause_source(db, connection_id, code):
    db.execute(text("UPDATE bi_platform.source_connections SET status='error',last_error_code=:code WHERE id=:id"), {'id':connection_id,'code':code})
    routes = db.execute(text('SELECT DISTINCT tenant_id,data_source_id FROM bi_platform.source_tenant_routes WHERE connection_id=:id'), {'id':connection_id}).mappings().all()
    for route in routes:
        db.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {'tenant':str(route['tenant_id'])})
        params={'tenant':route['tenant_id'],'source':route['data_source_id'],'code':code}
        db.execute(text("UPDATE bi.data_sources SET status='error' WHERE tenant_id=:tenant AND id=:source"),params)
        db.execute(text("UPDATE bi.datasets SET status='disabled',last_error_code=:code WHERE tenant_id=:tenant AND data_source_id=:source"),params)
        db.execute(text("UPDATE bi.sync_pipelines SET status='paused' WHERE tenant_id=:tenant AND data_source_id=:source"),params)


def route_rows(db, source, rows, organization_column, store_column):
    """Internal connector boundary: tenant comes only from approved DB routes, never payload."""
    accepted, rejected = [], 0
    for row in rows:
        org, store = row.get(organization_column), row.get(store_column)
        route = db.execute(text('''SELECT tenant_id,data_source_id FROM bi_platform.source_tenant_routes
          WHERE connection_id=:id AND external_org_key=:org AND status='active' '''),
          {'id':source['id'], 'org':str(org) if org is not None else ''}).mappings().first()
        reason = None
        if not route:
            reason = 'ORGANIZATION_ROUTE_MISSING'
        elif source['scope_mode'] == 'dedicated' and route['tenant_id'] != source['dedicated_tenant_id']:
            reason = 'DEDICATED_TENANT_MISMATCH'
        else:
            db.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {'tenant':str(route['tenant_id'])})
            mapping = db.execute(text('''SELECT m.tenant_id,m.brand_id,m.store_id FROM bi.source_store_mappings m
              JOIN bi.data_sources d ON d.tenant_id=m.tenant_id AND d.id=m.data_source_id
              JOIN bi.tenants t ON t.id=m.tenant_id
              JOIN bi.stores s ON s.tenant_id=m.tenant_id AND s.brand_id=m.brand_id AND s.id=m.store_id
              JOIN bi.brands b ON b.tenant_id=m.tenant_id AND b.id=m.brand_id
              WHERE m.tenant_id=:tenant AND m.data_source_id=:source AND m.external_org_key=:org
                AND m.external_store_key=:store AND m.status='active' AND d.status='active'
                AND t.status='active' AND s.status='active' AND b.status='active' '''),
              {'tenant':route['tenant_id'], 'source':route['data_source_id'], 'org':str(org), 'store':str(store)}).mappings().first()
            if mapping:
                accepted.append(dict(mapping) | {'row':row})
            else:
                reason = 'STORE_MAPPING_MISSING'
        if reason:
            quarantine(db, source['id'], row, reason)
            rejected += 1
    return accepted, rejected
