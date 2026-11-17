import hashlib
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import psycopg
import pytest

import worker
import api_table_worker as store
from api_table import parse_api_table
from api_all import parse_api_all
import json


@pytest.fixture(params=['quark_monthly_v1','quark_all_v1'])
def fixture(tmp_path, request):
    admin = os.getenv('V4_WORKER_TEST_ADMIN')
    if not admin:
        pytest.skip('isolated PostgreSQL required')
    tenant, collector = uuid.uuid4(), uuid.uuid4()
    feed = request.param
    blob = Path('/input/api.json' if feed == 'quark_monthly_v1' else '/input/api-all.json').read_bytes()
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT current_database()').fetchone()[0] == 'bi_v4_worker_tests'
        db.execute("INSERT INTO ingest.collectors VALUES(%s,%s,%s,%s,true,true)",
                   (collector, tenant, feed, uuid.uuid4().hex * 2))
        db.execute('''INSERT INTO ingest.api_table_routes(collector_id,tenant_id,brand_id,brand_name,feed)
                      VALUES(%s,%s,'9000003','演示品牌丙',%s)''', (collector, tenant, feed))
    def add(captured=None):
        name = uuid.uuid4().hex + '.json'
        (tmp_path / name).write_bytes(blob)
        with psycopg.connect(admin) as db:
            return db.execute('''INSERT INTO ingest.batches
              (collector_id,tenant_id,feed,test_only,client_key,digest,private_name,size_bytes,captured_at)
              VALUES(%s,%s,%s,true,%s,%s,%s,%s,%s) RETURNING id''',
              (collector, tenant, feed, uuid.uuid4().hex * 2, hashlib.sha256(blob).hexdigest(), name, len(blob),
               captured or datetime(2026,10,13,tzinfo=timezone.utc))).fetchone()[0]
    yield admin, tenant, collector, tmp_path, blob, add
    with psycopg.connect(admin) as db:
        db.execute('UPDATE ingest.api_table_routes SET last_batch=NULL WHERE tenant_id=%s', (tenant,))
        for table in ('api_table_rows','api_table_sheets','api_table_runs','api_table_routes','batches','collectors'):
            db.execute(f'DELETE FROM ingest.{table} WHERE tenant_id=%s', (tenant,))


def test_real_every_cell_roundtrip(fixture):
    admin, tenant, _, root, blob, add = fixture
    batch = add()
    assert store.process(store.claim(), root) == 'succeeded'
    expected = parse_any(blob)
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT business_rows,sheet_count FROM ingest.api_table_runs WHERE batch_id=%s',
                          (batch,)).fetchone() == (sum(len(s['rows']) for s in expected), len(expected))
        for s in expected:
            assert db.execute('SELECT headers FROM ingest.api_table_sheets WHERE batch_id=%s AND sheet_name=%s',
                              (batch, s['name'])).fetchone()[0] == s['headers']
            actual = db.execute('''SELECT row_number,cells FROM ingest.api_table_rows
              WHERE batch_id=%s AND sheet_name=%s ORDER BY row_number''', (batch,s['name'])).fetchall()
            assert actual == [(r['row_number'],r['cells']) for r in s['rows']]
    assert store.claim() is None


def test_synthetic_verified_empty_database_roundtrip(fixture):
    """Synthetic zero-row transformation, solely in the disposable test DB.

    This proves empty storage behavior; it is not evidence the live source is empty.
    """
    admin, tenant, _, root, blob, add = fixture
    payload = json.loads(blob)
    if 'datasets' not in payload:
        pytest.skip('full-table contract only')
    table = next(d for d in payload['datasets'] if d['tab'] == '精准营销')
    table.update(rows=[], total=0, sourceTotal=0, rowMetadata=[], source_empty=True)
    transformed = json.dumps(payload).encode()
    batch = add()
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT current_database()').fetchone()[0] == 'bi_v4_worker_tests'
        name = db.execute('SELECT private_name FROM ingest.batches WHERE id=%s', (batch,)).fetchone()[0]
        assert Path(name).name == name
        (root / name).write_bytes(transformed)
        db.execute('UPDATE ingest.batches SET digest=%s,size_bytes=%s WHERE id=%s',
                   (hashlib.sha256(transformed).hexdigest(), len(transformed), batch))
    assert store.process(store.claim(), root) == 'succeeded'
    with psycopg.connect(admin) as db:
        saved = db.execute("SELECT headers,row_count FROM ingest.api_table_sheets WHERE batch_id=%s AND sheet_name='营销-精准营销'", (batch,)).fetchone()
        assert saved[1] == 0 and len(saved[0]['names']) == 30 and saved[0]['source_empty'] is True
        assert db.execute("SELECT count(*) FROM ingest.api_table_rows WHERE batch_id=%s AND sheet_name='营销-精准营销'", (batch,)).fetchone()[0] == 0
        assert db.execute('SELECT sheet_count FROM ingest.api_table_runs WHERE batch_id=%s', (batch,)).fetchone()[0] == 36


def test_rls_and_no_write_permissions(fixture):
    _, tenant, _, root, _, add = fixture
    add()
    assert store.process(store.claim(), root) == 'succeeded'
    with worker.connect() as db:
        assert db.execute('SELECT count(*) FROM ingest.api_table_rows').fetchone()['count'] == 0
        worker.scope(db, {'tenant_id': uuid.uuid4()})
        assert db.execute('SELECT count(*) FROM ingest.api_table_rows').fetchone()['count'] == 0
    with psycopg.connect(os.environ['V4_METRICS_DSN']) as db:
        db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(tenant),))
        db.execute("SELECT set_config('app.brand_id','bad',true)")
        assert db.execute('SELECT count(*) FROM ingest.api_table_rows').fetchone()[0] == 0
        db.execute("SELECT set_config('app.brand_id','9000003',true)")
        assert db.execute('SELECT count(*) FROM ingest.api_table_runs').fetchone()[0] == 1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute('DELETE FROM ingest.api_table_rows')


def test_transaction_rollback_then_retry(fixture):
    admin, _, _, root, blob, add = fixture
    batch = add()
    job = store.claim()
    with worker.connect() as db:
        worker.scope(db, job)
        route = db.execute('SELECT * FROM ingest.api_table_routes').fetchone()
    def fail():
        raise RuntimeError('synthetic transaction failure')
    with pytest.raises(RuntimeError):
        store.apply(job, parse_any(blob), route, before_commit=fail)
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT count(*) FROM ingest.api_table_runs WHERE batch_id=%s',(batch,)).fetchone()[0] == 0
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
    from api_table_inventory import inventory
    _, tenant, _, root, blob, add = fixture
    add()
    assert store.process(store.claim(),root) == 'succeeded'
    feed = 'quark_all_v1' if 'datasets' in json.loads(blob) else 'quark_monthly_v1'
    expected = parse_any(blob)
    result = inventory(tenant, '9000003', feed)
    assert result['brand_count'] == 1
    assert result['stored_rows'] == sum(len(s['rows']) for s in expected)
    assert result['latest']['sheet_count'] == len(expected)
    assert result['records'][0]['status'] == 'succeeded'
    other = 'quark_monthly_v1' if feed == 'quark_all_v1' else 'quark_all_v1'
    assert inventory(tenant, '9000003', other)['snapshots'] == 0
    assert inventory(tenant, '9000003', other)['records'] == []
    assert inventory(uuid.uuid4(), '9000003')['snapshots'] == 0
    assert inventory(tenant, 'other')['records'] == []


def parse_any(blob):
    parser = parse_api_all if 'datasets' in json.loads(blob) else parse_api_table
    return parser(blob, '9000003', '演示品牌丙')


