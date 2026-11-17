import hashlib
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest

import worker
import workbook_worker as store
from workbook_snapshot import parse_workbook


@pytest.fixture
def fixture(tmp_path):
    admin = os.getenv('V4_WORKER_TEST_ADMIN')
    if not admin:
        pytest.skip('isolated PostgreSQL required')
    tenant, collector = uuid.uuid4(), uuid.uuid4()
    blob = Path(os.environ['V4_REAL_SAMPLE']).read_bytes()
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT current_database()').fetchone()[0] == 'bi_v4_worker_tests'
        db.execute("INSERT INTO ingest.collectors VALUES(%s,%s,'brand_workbook',%s,true,true)",
                   (collector, tenant, uuid.uuid4().hex * 2))
        db.execute('''INSERT INTO ingest.workbook_routes(collector_id,tenant_id,brand_id,brand_name)
                      VALUES(%s,%s,'9000003','演示品牌丙')''', (collector, tenant))
    def add(captured=None):
        name = uuid.uuid4().hex + '.xlsx'
        (tmp_path / name).write_bytes(blob)
        with psycopg.connect(admin) as db:
            return db.execute('''INSERT INTO ingest.batches
              (collector_id,tenant_id,feed,test_only,client_key,digest,private_name,size_bytes,captured_at)
              VALUES(%s,%s,'brand_workbook',true,%s,%s,%s,%s,%s) RETURNING id''',
              (collector, tenant, uuid.uuid4().hex * 2, hashlib.sha256(blob).hexdigest(), name, len(blob),
               captured or datetime(2026,10,13,tzinfo=timezone.utc))).fetchone()[0]
    yield admin, tenant, collector, tmp_path, blob, add
    with psycopg.connect(admin) as db:
        db.execute('UPDATE ingest.workbook_routes SET last_batch=NULL WHERE tenant_id=%s', (tenant,))
        for table in ('workbook_rows','workbook_sheets','workbook_runs','workbook_routes','batches','collectors'):
            db.execute(f'DELETE FROM ingest.{table} WHERE tenant_id=%s', (tenant,))


def test_real_every_cell_roundtrip(fixture):
    admin, tenant, _, root, blob, add = fixture
    batch = add()
    assert store.process(store.claim(), root) == 'succeeded'
    expected = parse_workbook(blob, '9000003', '演示品牌丙')
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT business_rows,sheet_count FROM ingest.workbook_runs WHERE batch_id=%s',
                          (batch,)).fetchone() == (10251, 37)
        for s in expected:
            actual = db.execute('''SELECT row_number,cells FROM ingest.workbook_rows
              WHERE batch_id=%s AND sheet_name=%s ORDER BY row_number''', (batch,s['name'])).fetchall()
            assert actual == [(r['row_number'],r['cells']) for r in s['rows']]
    assert store.claim() is None


def test_rls_and_no_write_permissions(fixture):
    _, tenant, _, root, _, add = fixture
    add()
    assert store.process(store.claim(), root) == 'succeeded'
    with worker.connect() as db:
        assert db.execute('SELECT count(*) FROM ingest.workbook_rows').fetchone()['count'] == 0
        worker.scope(db, {'tenant_id': uuid.uuid4()})
        assert db.execute('SELECT count(*) FROM ingest.workbook_rows').fetchone()['count'] == 0
    with psycopg.connect(os.environ['V4_METRICS_DSN']) as db:
        db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(tenant),))
        db.execute("SELECT set_config('app.brand_id','bad',true)")
        assert db.execute('SELECT count(*) FROM ingest.workbook_rows').fetchone()[0] == 0
        db.execute("SELECT set_config('app.brand_id','9000003',true)")
        assert db.execute('SELECT count(*) FROM ingest.workbook_runs').fetchone()[0] == 1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute('DELETE FROM ingest.workbook_rows')


def test_transaction_rollback_then_retry(fixture):
    admin, _, _, root, blob, add = fixture
    batch = add()
    job = store.claim()
    with worker.connect() as db:
        worker.scope(db, job)
        route = db.execute('SELECT * FROM ingest.workbook_routes').fetchone()
    def fail():
        raise RuntimeError('synthetic transaction failure')
    with pytest.raises(RuntimeError):
        store.apply(job, parse_workbook(blob,'9000003','演示品牌丙'), route, before_commit=fail)
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT count(*) FROM ingest.workbook_runs WHERE batch_id=%s',(batch,)).fetchone()[0] == 0
    assert store.process(job,root) == 'succeeded'


def test_late_snapshot_quarantined(fixture):
    admin, _, _, root, _, add = fixture
    add()
    assert store.process(store.claim(),root) == 'succeeded'
    batch = add(datetime(2026,10,12,tzinfo=timezone.utc))
    assert store.process(store.claim(),root) == 'quarantined'
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT error_code FROM ingest.batches WHERE id=%s',(batch,)).fetchone()[0] == 'stale_capture'


def test_fenced_expired_claim(fixture):
    admin, _, _, root, _, add = fixture
    batch = add()
    job = store.claim()
    with psycopg.connect(admin) as db:
        db.execute("UPDATE ingest.batches SET lease_until=now()-interval '1 second' WHERE id=%s",(batch,))
    assert store.process(job,root) == 'lost_lease'
    assert store.process(store.claim(),root) == 'succeeded'


def test_inventory_counts_and_tenant_brand_isolation(fixture):
    from workbook_inventory import inventory
    _, tenant, _, root, _, add = fixture
    add()
    assert store.process(store.claim(),root) == 'succeeded'
    result = inventory(tenant, '9000003')
    assert result['brand_count'] == 1
    assert result['stored_rows'] == 10251
    assert result['latest']['sheet_count'] == 37
    assert result['records'][0]['status'] == 'succeeded'
    assert inventory(uuid.uuid4(), '9000003')['snapshots'] == 0
    assert inventory(tenant, 'other')['records'] == []
