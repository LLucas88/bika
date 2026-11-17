"""P5 dashboard and export HTTP contracts against the real identity/PG fixture."""
from uuid import uuid4
import os
import subprocess
import sys
import time

from conftest import insert
from test_p1_security import headers, security as _security
from test_p4_metrics import metric_dataset, sql_connection
from p3_fixture import sync_case as _sync_case, run_for
from core.config import settings
from core.authz.authorization import PERMISSIONS

security = _security
sync_case = _sync_case


def published_metric(state, case):
    root = f"/api/v1/tenants/{case['tenant']}/metrics"
    created = state['client'].post(root, headers=headers(state), json={
        'metric_key': 'source.record_count', 'dataset_id': str(case['dataset'])})
    assert created.status_code == 201, created.text
    metric = created.json()
    published = state['client'].post(f"{root}/{metric['id']}/versions/1/publish", headers=headers(state))
    assert published.status_code == 200, published.text
    return metric


def dashboard_payload(metric):
    return {
        'title': '合成门店趋势',
        'layout': {'columns': 12},
        'widgets': [{
            'metric_id': metric['id'], 'visualization': 'line', 'title': '源记录数',
            'query': {'date_from': '2026-10-01', 'date_to': '2026-10-08',
                      'dimensions': ['business_date']},
            'display': {'unit': 'records'},
        }],
    }


def test_dashboard_lifecycle_is_persisted_and_tenant_scoped(security):
    state = security
    case = metric_dataset(state)
    assert state['login']().status_code == 303
    metric = published_metric(state, case)
    root = f"/api/v1/tenants/{case['tenant']}/dashboards"
    created = state['client'].post(root, headers=headers(state), json=dashboard_payload(metric))
    assert created.status_code == 201, created.text
    dashboard = created.json()
    assert dashboard['status'] == 'draft'
    assert dashboard['widgets'][0]['metric_id'] == metric['id']
    metric_result = state['client'].post(f"/api/v1/tenants/{case['tenant']}/metrics/{metric['id']}/query",
        headers=headers(state), json=dashboard['widgets'][0]['query'])
    assert metric_result.status_code == 200
    assert metric_result.json()['rows'] == [{'business_date': '2026-10-01', 'value': 2}]
    assert state['client'].get(root).json()[0]['id'] == dashboard['id']
    changed = state['client'].patch(f"{root}/{dashboard['id']}", headers=headers(state), json={
        'title': '已调整看板', 'layout': {'columns': 6}, 'widgets': dashboard_payload(metric)['widgets']})
    assert changed.status_code == 200, changed.text
    assert changed.json()['revision'] == 2
    published = state['client'].post(f"{root}/{dashboard['id']}/publish", headers=headers(state))
    assert published.status_code == 200, published.text
    assert published.json()['status'] == 'published'
    favorite_url = f"{root}/{dashboard['id']}/favorite"
    assert state['client'].post(favorite_url, headers=headers(state)).status_code == 204
    assert state['client'].get(root).json()[0]['is_favorite'] is True
    assert state['client'].delete(favorite_url, headers=headers(state)).status_code == 204
    assert state['client'].get(f"/api/v1/tenants/{state['B']['tenant']}/dashboards/{dashboard['id']}").status_code == 404


def test_dashboard_metric_refreshes_after_real_sync_worker_update(security, sync_case):
    """A source change reaches the published dashboard through the real worker and metric API."""
    import subprocess

    state = security
    assert state['login']().status_code == 303
    source_case = sync_case
    tenant_id = source_case['tenant']
    with sql_connection() as db:
        member = insert(db, 'bi.tenant_memberships', dict(tenant_id=tenant_id, user_id=state['user']))['id']
        role = insert(db, 'bi.roles', dict(tenant_id=tenant_id, role_key='p5-dashboard-reader', label='P5 dashboard reader'))['id']
        for permission in PERMISSIONS:
            insert(db, 'bi.role_permissions', dict(tenant_id=tenant_id, role_id=role, permission_key=permission))
        insert(db, 'bi.role_assignments', dict(tenant_id=tenant_id, membership_id=member, role_id=role, scope_type='tenant'))

    root = f"/api/v1/tenants/{tenant_id}/metrics"
    created = state['client'].post(root, headers=headers(state), json={
        'metric_key': 'source.record_count', 'dataset_id': str(source_case['dataset'])})
    assert created.status_code == 201, created.text
    metric_id = created.json()['id']
    assert state['client'].post(f"{root}/{metric_id}/versions/1/publish", headers=headers(state)).status_code == 200
    query = {'date_from': '2026-01-01', 'date_to': '2026-01-02', 'dimensions': ['business_date']}
    dashboard_root = f"/api/v1/tenants/{tenant_id}/dashboards"
    dashboard = state['client'].post(dashboard_root, headers=headers(state), json={
        'title': 'Worker refresh verification', 'layout': {'columns': 12},
        'widgets': [{'metric_id': metric_id, 'visualization': 'line', 'title': 'Source rows',
                     'query': query, 'display': {'unit': 'records'}}]})
    assert dashboard.status_code == 201, dashboard.text
    dashboard_id = dashboard.json()['id']
    assert state['client'].post(f"{dashboard_root}/{dashboard_id}/publish", headers=headers(state)).status_code == 200
    metric_url = f"{root}/{metric_id}/query"

    worker_env = os.environ | {
        'SERVICE_NAME': 'sync-worker',
        'DATABASE_URL': source_case['dsn'],
        'EXPECTED_DB_LOGIN': 'bi_sync_worker_login',
        'SOURCE_REGISTRY_PATH': source_case['registry'],
    }
    process = subprocess.Popen([sys.executable, '-m', 'celery', '-A', 'core.pipelines.celery_app', 'worker',
        '--pool=solo', '--concurrency=1', '--queues=sync', '--without-gossip', '--without-mingle', '--loglevel=ERROR'],
        env=worker_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def dispatch_and_wait(run_id):
        from celery import Celery
        Celery('p5-sync-test-publisher', broker=os.environ['REDIS_URL']).send_task(
            'sync.execute', args=[str(run_id)], queue='sync', retry=False)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            with sql_connection() as db:
                run = db.execute('SELECT status,error_code FROM bi.sync_runs WHERE id=%s', (run_id,)).fetchone()
            if run['status'] in ('succeeded', 'failed'):
                assert run['status'] == 'succeeded', run
                return
            time.sleep(.2)
        raise AssertionError(f'sync worker did not finish run {run_id}')

    try:
        dispatch_and_wait(run_for(source_case))
        first = state['client'].post(metric_url, headers=headers(state), json=query)
        assert first.status_code == 200, first.text
        assert first.json()['rows'] == [{'business_date': '2026-01-01', 'value': 2}]

        with source_case['source'].cursor() as cursor:
            cursor.execute(f"INSERT INTO {source_case['relation']} VALUES (4,'A','S1','2026-01-02 00:00:00','2026-01-01',7.00,0,'valid','CNY',0,1)")
        dispatch_and_wait(run_for(source_case, 'scheduled'))
        refreshed = state['client'].post(metric_url, headers=headers(state), json=query)
        assert refreshed.status_code == 200, refreshed.text
        assert refreshed.json()['rows'] == [{'business_date': '2026-01-01', 'value': 3}]
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def test_dashboard_requires_publish_permission_and_rejects_unscoped_store(security):
    state = security
    case = metric_dataset(state)
    assert state['login']().status_code == 303
    metric = published_metric(state, case)
    with sql_connection() as db:
        db.execute('DELETE FROM bi.role_permissions WHERE tenant_id=%s AND role_id=%s',
                   (case['tenant'], state['A']['owner']))
        for action in ('dashboard.read', 'dashboard.create', 'data.export'):
            db.execute('INSERT INTO bi.role_permissions(tenant_id,role_id,permission_key) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING',
                       (case['tenant'], state['A']['viewer'], action))
        db.execute('UPDATE bi.role_assignments SET role_id=%s,scope_type=\'brand\',brand_id=%s WHERE id=%s',
                   (state['A']['viewer'], case['brand'], state['A']['assignment']))
    root = f"/api/v1/tenants/{case['tenant']}/dashboards"
    payload = dashboard_payload(metric)
    payload['widgets'][0]['query']['store_ids'] = [str(state['A']['stores'][1])]
    denied_store = state['client'].post(root, headers=headers(state), json=payload)
    assert denied_store.status_code == 403
    payload['widgets'][0]['query'].pop('store_ids')
    created = state['client'].post(root, headers=headers(state), json=payload)
    assert created.status_code == 201, created.text
    assert state['client'].post(f"{root}/{created.json()['id']}/publish", headers=headers(state)).status_code == 403


def test_export_creation_and_download_recheck_permission_and_owner(security, monkeypatch, tmp_path):
    state = security
    case = metric_dataset(state)
    assert state['login']().status_code == 303
    monkeypatch.setenv('EXPORT_STORAGE_PATH', str(tmp_path))
    settings.cache_clear()
    metric = published_metric(state, case)
    root = f"/api/v1/tenants/{case['tenant']}/dashboards"
    dashboard = state['client'].post(root, headers=headers(state), json=dashboard_payload(metric)).json()
    assert dashboard['status'] == 'draft'
    dashboard = state['client'].post(f"{root}/{dashboard['id']}/publish", headers=headers(state)).json()
    export_url = f"/api/v1/tenants/{case['tenant']}/exports"
    queued = state['client'].post(export_url, headers=headers(state), json={
        'dashboard_id': dashboard['id'], 'format': 'csv'})
    assert queued.status_code == 202, queued.text
    export_id = queued.json()['id']
    assert state['client'].get(f"{export_url}/{export_id}/download").status_code == 404
    assert state['client'].get(f"/api/v1/tenants/{state['B']['tenant']}/exports/{export_id}/download").status_code == 404
    # A second authenticated user cannot download another member's job in the same tenant.
    with sql_connection() as db:
        other_subject = str(uuid4())
        other_email = f'{uuid4()}@example.invalid'
        insert(db, 'bi.user_accounts', dict(email=other_email, display_name='Other',
            oidc_issuer='https://idp.invalid/realms/test', oidc_subject=other_subject))
        other_user = db.execute('SELECT id FROM bi.user_accounts WHERE email=%s', (other_email,)).fetchone()['id']
        other_member = insert(db, 'bi.tenant_memberships', dict(tenant_id=case['tenant'], user_id=other_user))['id']
        other_role = insert(db, 'bi.roles', dict(tenant_id=case['tenant'], role_key='export-reader', label='Export reader'))['id']
        insert(db, 'bi.role_permissions', dict(tenant_id=case['tenant'], role_id=other_role, permission_key='data.export'))
        insert(db, 'bi.role_assignments', dict(tenant_id=case['tenant'], membership_id=other_member, role_id=other_role, scope_type='tenant'))
    original = (state['subject'], state['email'])
    state['subject'], state['email'] = other_subject, other_email
    assert state['login']().status_code == 303
    assert state['client'].get(f"{export_url}/{export_id}/download").status_code == 404
    state['subject'], state['email'] = original
    assert state['login']().status_code == 303
    worker_env = os.environ | {
        'SERVICE_NAME': 'export-worker',
        'DATABASE_URL': f"postgresql+psycopg://bi_export_worker_login:export-test-only@{os.environ['TEST_DATABASE_HOST']}/bi_v3_test",
        'EXPECTED_DB_LOGIN': 'bi_export_worker_login',
        'EXPORT_STORAGE_PATH': str(tmp_path),
    }
    process = subprocess.Popen([sys.executable, '-m', 'celery', '-A', 'core.pipelines.celery_app', 'worker',
        '--pool=solo', '--concurrency=1', '--queues=exports', '--without-gossip', '--without-mingle', '--loglevel=ERROR'],
        env=worker_env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 20
        result = None
        while time.monotonic() < deadline:
            result = state['client'].get(f"{export_url}/{export_id}")
            assert result.status_code == 200, result.text
            if result.json()['status'] in ('succeeded', 'failed'):
                break
            time.sleep(.2)
        assert result.json()['status'] == 'succeeded'
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    downloaded = state['client'].get(f"{export_url}/{export_id}/download")
    assert downloaded.status_code == 200
    assert '图表' in downloaded.content.decode('utf-8-sig')

