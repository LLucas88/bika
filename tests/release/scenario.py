"""Synthetic-only fixture control. Runs in a temporary test container, never in API.

Source mutations use fixture admin; actual ingestion uses separate TLS read-only
credentials and the running Celery worker. No direct BI fact writes are allowed here.
"""
import json
import os
from pathlib import Path
import re
import sys
import time
from types import SimpleNamespace
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
import pymysql
from celery import Celery

sys.path[:0] = ['/workspace/tests', '/workspace/tests/integration']
from conftest import insert  # noqa: E402
from p3_fixture import sync_case  # noqa: E402
from core.authz.authorization import PERMISSIONS  # noqa: E402

STATE = Path('/scenario')


def admin():
    return psycopg.connect(os.environ['ADMIN_DSN'], row_factory=dict_row)


def source(engine):
    c = json.loads((STATE / 'registry.json').read_text())['endpoints'][engine]
    if engine == 'pg':
        return psycopg.connect(host=c['host'], dbname='synthetic', user='postgres', password='disposable-source-admin',
                              sslmode='verify-full', sslrootcert=c['ca_file'], autocommit=True)
    return pymysql.connect(host=c['host'], database='synthetic', user='root', password='disposable-source-admin',
                           ssl_ca=c['ca_file'], ssl_verify_cert=True, ssl_verify_identity=True, autocommit=True)


def summary(engine, case):
    relation = case['relation']
    assert re.fullmatch(r'synthetic\.p3_[0-9a-f]{32}', relation)
    with source(engine) as db, db.cursor() as cur:
        cur.execute(f"SELECT count(*),sum(net_amount) FROM {relation} WHERE org_key='A'")
        count, total = cur.fetchone()
    with admin() as db:
        checkpoint = db.execute('SELECT cursor_value,version,last_success_at,data_as_of FROM bi.sync_checkpoints WHERE pipeline_id=%s', (case['pipeline'],)).fetchone()
        actual = db.execute('SELECT count(*) AS count,sum(net_amount) AS total FROM bi.fact_orders WHERE sync_pipeline_id=%s AND NOT is_deleted', (case['pipeline'],)).fetchone()
    assert (actual['count'], actual['total']) == (count, total), 'SOURCE_AND_BI_DIFFER'
    assert checkpoint and checkpoint['data_as_of']
    return dict(case, count=count, total=str(total), checkpoint=checkpoint)


def dispatch(case, kind):
    # Exercise the connector identity and durable run, then real Redis/Celery process.
    dsn = os.environ['CONNECTOR_DATABASE_URL'].replace('postgresql+psycopg:', 'postgresql:')
    with psycopg.connect(dsn) as db:
        db.execute("SELECT set_config('app.tenant_id',%s,true)", (case['tenant'],))
        run = db.execute('''INSERT INTO bi.sync_runs(tenant_id,pipeline_id,data_source_id,run_key,run_type)
          VALUES(%s,%s,%s,%s,%s) RETURNING id''', (case['tenant'], case['pipeline'], case['source_id'], uuid4().hex, kind)).fetchone()[0]
    Celery('release-fixture', broker=os.environ['REDIS_URL']).send_task('sync.execute', args=[str(run)], queue='sync')
    until = time.monotonic() + 90
    while time.monotonic() < until:
        with admin() as db:
            row = db.execute('SELECT status,error_code FROM bi.sync_runs WHERE id=%s', (run,)).fetchone()
        if row['status'] == 'succeeded':
            return
        if row['status'] == 'failed':
            raise RuntimeError('SYNC_FAILED:' + str(row['error_code']))
        time.sleep(.3)
    raise RuntimeError('REAL_WORKER_TIMEOUT')


def main():
    command = sys.argv[1]
    if command == 'seed':
        assert re.fullmatch(r'bi-p6-browser-[0-9a-f]{12}', os.environ.get('BI_RELEASE_PROJECT', ''))
        assert Path('/exports').is_dir(), 'TEMPORARY_EXPORT_VOLUME_REQUIRED'
        os.chown('/exports', 10001, 10001)
        os.chmod('/exports', 0o700)
        accounts = json.load(sys.stdin)
        cases = {}
        for engine in ('pg', 'mysql'):
            tmp = STATE / engine
            tmp.mkdir(exist_ok=True)
            generated = sync_case.__wrapped__(SimpleNamespace(param=engine), tmp)
            case = next(generated)
            (STATE / 'registry.json').write_text(Path(case['registry']).read_text())
            os.environ['SOURCE_REGISTRY_PATH'] = str(STATE / 'registry.json')
            public = {k: str(case[k]) for k in ('tenant', 'pipeline', 'dataset', 'source_id', 'brand', 'store', 'relation')}
            with admin() as db:
                db.execute("UPDATE bi.sync_pipelines SET next_run_at='2100-01-01' WHERE id=%s", (case['pipeline'],))
                db.execute('UPDATE bi.tenants SET display_name=%s WHERE id=%s', ('Synthetic '+engine+' browser', case['tenant']))
                for account in ('owner', 'viewer') if engine == 'pg' else ('owner',):
                    user = db.execute('SELECT id FROM bi.user_accounts WHERE oidc_subject=%s', (accounts[account]['subject'],)).fetchone()['id']
                    member = insert(db, 'bi.tenant_memberships', dict(tenant_id=case['tenant'], user_id=user))['id']
                    role = insert(db, 'bi.roles', dict(tenant_id=case['tenant'], role_key='release-'+account, label='Synthetic '+account))['id']
                    for action in PERMISSIONS if account == 'owner' else ['organization.read', 'dashboard.read', 'metric.read']:
                        insert(db, 'bi.role_permissions', dict(tenant_id=case['tenant'], role_id=role, permission_key=action))
                    insert(db, 'bi.role_assignments', dict(tenant_id=case['tenant'], membership_id=member, role_id=role, scope_type='tenant'))
                    if account == 'owner':
                        public['owner_role'] = str(role)
            cases[engine] = public
            case['source'].close()
        (STATE / 'cases.json').write_text(json.dumps(cases))
        print(json.dumps(cases))
        return
    cases = json.loads((STATE / 'cases.json').read_text())
    if command == 'initial':
        for case in cases.values():
            dispatch(case, 'initial')
    if command == 'restore-export':
        with admin() as db:
            for case in cases.values():
                db.execute("INSERT INTO bi.role_permissions VALUES(%s,%s,'data.export') ON CONFLICT DO NOTHING", (case['tenant'], case['owner_role']))
    if command in ('snapshot', 'initial', 'restore-export'):
        print(json.dumps({k: summary(k, v) for k, v in cases.items()}, default=str))
        return
    engine = sys.argv[2]
    case = cases[engine]
    if command == 'revoke-export':
        with admin() as db:
            db.execute("DELETE FROM bi.role_permissions WHERE tenant_id=%s AND role_id=%s AND permission_key='data.export'", (case['tenant'], case['owner_role']))
        print('{}')
        return
    assert command == 'update'
    before = summary(engine, case)
    with source(engine) as db, db.cursor() as cur:
        cur.execute(f"SELECT max(id) FROM {case['relation']}")
        new_id = cur.fetchone()[0] + 1
        stamp = f'2026-01-{new_id-2:02d} 00:00:00'
        cur.execute(f"UPDATE {case['relation']} SET net_amount=net_amount+10,updated_at=%s WHERE id=1", (stamp,))
        cur.execute(f"INSERT INTO {case['relation']} VALUES (%s,'A','S1',%s,'2026-01-01',7.00,0,'valid','CNY',0,1)", (new_id, stamp))
    dispatch(case, 'scheduled')
    after = summary(engine, case)
    assert after['count'] == before['count'] + 1
    assert after['checkpoint']['version'] > before['checkpoint']['version']
    assert after['checkpoint']['cursor_value'] != before['checkpoint']['cursor_value']
    assert after['checkpoint']['data_as_of'] > before['checkpoint']['data_as_of']
    dispatch(case, 'scheduled')
    replay = summary(engine, case)
    assert (replay['count'], replay['total'], replay['checkpoint']['cursor_value']) == (after['count'], after['total'], after['checkpoint']['cursor_value'])
    print(json.dumps(dict(after, checkpoint_advanced=True, idempotent=True), default=str))


if __name__ == '__main__':
    main()
