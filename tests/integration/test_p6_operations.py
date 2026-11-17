"""Real PostgreSQL RLS, Redis transport, and authenticated monitoring seam."""
import os
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from celery import Celery
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families
from redis import Redis

from conftest import tenant, insert
from p3_fixture import sync_case as _sync_case, run_for

sync_case = _sync_case
TOKEN = 'synthetic-operations-scrape-token'


def monitor_dsn():
    return f"postgresql://bi_monitor_login:monitor-test-only@{os.environ['TEST_DATABASE_HOST']}/bi_v3_test"


def client_for(tmp_path, *, dsn=None, redis_url=None):
    from core.observability.operations import create_operations_app, OperationsConfig
    return TestClient(create_operations_app(OperationsConfig(
        dsn or monitor_dsn(), redis_url or os.environ['REDIS_URL'],
        str(tmp_path / 'backup.json'), TOKEN)))


def values(client):
    response = client.get('/internal/metrics', headers={'Authorization': f'Bearer {TOKEN}'})
    assert response.status_code == 200
    result = {(s.name, tuple(sorted(s.labels.items()))): s.value
              for family in text_string_to_metric_families(response.text) for s in family.samples}
    return result, response.text


def val(data, name, **labels):
    return data[(name, tuple(sorted(labels.items())))]


def test_monitor_role_is_readonly_and_tenant_context_is_local(seeded):
    with psycopg.connect(monitor_dsn()) as db:
        assert db.execute('SELECT rolsuper,rolbypassrls,rolcreaterole,rolcreatedb FROM pg_roles WHERE rolname=current_user').fetchone() == (False,) * 4
        assert db.execute('SELECT count(*) FROM bi.sync_runs').fetchone() == (0,)
        tenant(db, seeded['A']['bi.tenants']['id'])
        assert db.execute('SELECT count(*) FROM bi.sync_runs WHERE tenant_id=%s',
                          (seeded['B']['bi.tenants']['id'],)).fetchone() == (0,)
        assert db.execute('SELECT count(*) FROM bi.sync_runs WHERE tenant_id=%s',
                          (seeded['A']['bi.tenants']['id'],)).fetchone()[0] >= 1
        db.commit()
        assert db.execute('SELECT count(*) FROM bi.sync_runs').fetchone() == (0,)
        for query in ['SELECT cursor_value FROM bi.sync_checkpoints', 'SELECT * FROM bi.fact_orders',
                      'SELECT * FROM bi_platform.source_connections', 'SELECT * FROM bi.user_accounts',
                      "UPDATE bi.sync_runs SET status='failed'", 'SET ROLE bi_migrator']:
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute(query)
            db.rollback()


def test_real_sync_and_quarantine_are_observed_without_private_labels(sync_case, tmp_path):
    from core.pipelines.sync import execute_run
    c = sync_case
    with client_for(tmp_path) as client:
        before, _ = values(client)
        assert execute_run(run_for(c), c['dsn'], c['registry']) == 'succeeded'
        after, body = values(client)
        assert val(after, 'bi_pipeline_success_unknown') == val(before, 'bi_pipeline_success_unknown') - 1
        assert val(after, 'bi_pipeline_watermark_unknown') == val(before, 'bi_pipeline_watermark_unknown') - 1
        assert val(after, 'bi_pipeline_last_success_oldest_timestamp_seconds') > 0
        assert val(after, 'bi_source_data_lag_max_seconds') >= 0
        with c['source'].cursor() as cur:
            cur.execute(f"UPDATE {c['relation']} SET status='invalid',updated_at=CURRENT_TIMESTAMP WHERE id=1")
        assert execute_run(run_for(c, 'scheduled'), c['dsn'], c['registry']) == 'failed'
        failed, body = values(client)
        assert val(failed, 'bi_quarantine_open_rows') == val(after, 'bi_quarantine_open_rows') + 1
        assert val(failed, 'bi_sync_failed_runs') == val(after, 'bi_sync_failed_runs') + 1
        for private in [str(c['tenant']), str(c['pipeline']), c['relation'], 'secret_ref', 'source_row_hash']:
            assert private not in body


def test_redis_celery_priority_queues_and_db_wait_age(seeded, tmp_path):
    # A distinct Redis logical database in the disposable stack, never app/session Redis.
    url = os.environ['REDIS_URL'].rsplit('/', 1)[0] + '/14'
    redis = Redis.from_url(url)
    keys = [q + (f'\x06\x16{p}' if p else '') for q in ('sync', 'exports') for p in (0, 3, 6, 9)]
    assert not any(redis.exists(k) for k in keys)
    app = Celery('p6-monitor-test', broker=url)
    try:
        for queue in ('sync', 'exports'):
            for priority in (0, 3, 6, 9):
                app.send_task('synthetic.unconsumed', args=[uuid4().hex], queue=queue, priority=priority, retry=False)
        with client_for(tmp_path, redis_url=url) as client:
            data, _ = values(client)
            assert val(data, 'bi_redis_queue_messages', queue='sync') == 4
            assert val(data, 'bi_redis_queue_messages', queue='exports') == 4
            assert val(data, 'bi_jobs_queued', queue='sync') >= 2
            assert val(data, 'bi_jobs_oldest_wait_seconds', queue='sync') >= 0
            redis.rpop('sync')
            data, _ = values(client)
            assert val(data, 'bi_redis_queue_messages', queue='sync') == 3
            redis.delete('sync')
            redis.set('sync', 'wrong-type-private-payload')
            data, body = values(client)
            assert val(data, 'bi_monitor_source_up', source='redis') == 0
            assert 'bi_redis_queue_messages' not in body
            assert 'wrong-type-private-payload' not in body
    finally:
        app.close()
        redis.delete(*keys, '_kombu.binding.sync', '_kombu.binding.exports')
        redis.close()


def test_scrape_failures_are_unknown_not_zero_or_old_data(tmp_path):
    with client_for(tmp_path, dsn='postgresql://invalid@127.0.0.1:1/missing',
                    redis_url='redis://127.0.0.1:1/0') as client:
        assert client.get('/internal/metrics').status_code == 401
        assert client.get('/internal/metrics', headers={'Authorization': 'Bearer wrong'}).status_code == 401
        data, body = values(client)
        for source in ('postgresql', 'redis', 'backup'):
            assert val(data, 'bi_monitor_source_up', source=source) == 0
        assert 'bi_redis_queue_messages' not in body
        assert 'bi_pipeline_success_unknown' not in body
        assert 'bi_backup_drill_last_verified_timestamp_seconds' not in body
        assert 'invalid@' not in body


def test_monitor_refuses_privileged_database_credentials(tmp_path):
    with client_for(tmp_path, dsn=os.environ['ADMIN_DSN']) as client:
        data, body = values(client)
        assert val(data, 'bi_monitor_source_up', source='postgresql') == 0
        assert 'bi_sync_failed_runs' not in body


def test_missing_corrupt_and_future_backup_state(tmp_path):
    with client_for(tmp_path) as client:
        for content in ['not-json', '{"version":1,"status":"verified","attempt_at":99999999999}']:
            Path(tmp_path / 'backup.json').write_text(content)
            data, body = values(client)
            assert val(data, 'bi_monitor_source_up', source='backup') == 0
            assert 'bi_backup_drill_last_verified_timestamp_seconds' not in body


def test_unrouted_quarantine_is_counted_without_payload_access(seeded, tmp_path):
    with client_for(tmp_path) as client:
        before, _ = values(client)
        with psycopg.connect(os.environ['ADMIN_DSN']) as db:
            insert(db, 'bi_platform.unrouted_source_events', dict(
                connection_id=seeded['A']['bi.data_sources']['connection_id'],
                source_row_hash=uuid4().hex, reason_code='PRIVATE_UNKNOWN_ORG'))
        after, body = values(client)
        assert val(after, 'bi_unrouted_open_events') == val(before, 'bi_unrouted_open_events') + 1
        assert 'PRIVATE_UNKNOWN_ORG' not in body
    with psycopg.connect(monitor_dsn()) as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute('SELECT redacted_details FROM bi_platform.unrouted_source_events')
