"""P2 integration: real disposable PostgreSQL only, no SQLite substitute."""
import hashlib
import io
import os
import sys
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parents[1]))
import receiver

pytestmark = pytest.mark.integration


@pytest.fixture
def service(tmp_path, monkeypatch):
    if not os.environ.get('V4_TEST_ADMIN_DSN'):
        pytest.skip('requires isolated PG17/18: compose.test.yaml')
    admin = os.environ['V4_TEST_ADMIN_DSN']
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT current_database()').fetchone()[0] == 'bi_v4_disposable'
        assert 170000 <= int(db.execute('SHOW server_version_num').fetchone()[0]) < 190000
        a, b = uuid.uuid4(), uuid.uuid4()
        ta, tb = uuid.uuid4(), uuid.uuid4()
        tokens = ['disposable-test-' + uuid.uuid4().hex for _ in range(2)]
        for collector, tenant, token in zip([a, b], [ta, tb], tokens):
            db.execute('''INSERT INTO ingest.collectors(id,tenant_id,feed,token_hash,test_only)
                          VALUES (%s,%s,'crm_brand_day',%s,true)''',
                       (collector, tenant, hashlib.sha256(token.encode()).hexdigest()))
    monkeypatch.setenv('V4_INGRESS_DSN', os.environ['V4_TEST_RUNTIME_DSN'])
    monkeypatch.setenv('V4_STAGING_DIR', str(tmp_path))
    app = receiver.create_app()
    with TestClient(app) as client:
        yield client, tokens, tmp_path, a, b, ta, tb
    with psycopg.connect(admin) as db:
        db.execute('DELETE FROM ingest.batches WHERE collector_id=ANY(%s)', ([a, b],))
        db.execute('DELETE FROM ingest.collectors WHERE id=ANY(%s)', ([a, b],))


def payload():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types/>')
        z.writestr('xl/workbook.xml', '<workbook/>')
    return stream.getvalue()


def post(client, token, *, blob=None, digest=None, feed='crm_brand_day', test_only='true'):
    blob = blob if blob is not None else payload()
    digest = digest or hashlib.sha256(blob).hexdigest()
    key = hashlib.sha256(f'{feed}:{digest}'.encode()).hexdigest()
    return client.post('/v1/ingest/batches', headers={'Authorization': 'Bearer ' + token,
                       'X-File-SHA256': digest},
                       data={'feed_code': feed, 'client_batch_key': key,
                             'captured_at_utc': '2026-10-13T03:02:30Z', 'test_only': test_only},
                       files={'file': ('report.xlsx', blob)})


def test_receive_duplicate_scope_and_persistence(service):
    client, tokens, root, *_ = service
    first = post(client, tokens[0])
    assert first.status_code == 202, first.text
    assert first.json()['status'] == 'received'
    second = post(client, tokens[0])
    assert second.status_code == 200
    assert first.json()['batch_id'] == second.json()['batch_id']
    batch = first.json()['batch_id']
    assert client.get('/v1/ingest/batches/' + batch, headers={'Authorization': 'Bearer ' + tokens[1]}).status_code == 404
    assert len(list(root.glob('*.xlsx'))) == 1
    assert post(client, tokens[1]).json()['batch_id'] != batch


def test_unauthorized_feed_hash_and_test_mode_rejected(service):
    client, tokens, root, *_ = service
    assert post(client, 'invalid').status_code == 401
    assert post(client, tokens[0], feed='another_feed').status_code == 403
    assert post(client, tokens[0], digest='0'*64).status_code == 422
    assert post(client, tokens[0], test_only='false').status_code == 403
    assert not list(root.glob('*.xlsx'))


def test_real_rls_force_and_nonowner_grants(service):
    client, tokens, _, a, b, ta, tb = service
    post(client, tokens[0])
    post(client, tokens[1])
    with psycopg.connect(os.environ['V4_TEST_RUNTIME_DSN']) as db:
        role = db.execute('SELECT rolsuper,rolbypassrls FROM pg_roles WHERE rolname=current_user').fetchone()
        assert role == (False, False)
        assert db.execute("SELECT count(*) FROM pg_class WHERE relnamespace='ingest'::regnamespace AND relowner=(SELECT oid FROM pg_roles WHERE rolname=current_user)").fetchone()[0] == 0
        assert db.execute('SELECT count(*) FROM ingest.batches').fetchone()[0] == 0
        db.execute("SELECT set_config('app.collector_id',%s,true)", (str(a),))
        db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(tb),))
        assert db.execute('SELECT count(*) FROM ingest.batches').fetchone()[0] == 0
        db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(ta),))
        assert db.execute('SELECT count(*) FROM ingest.batches').fetchone()[0] == 1
        enabled = db.execute("SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class WHERE relnamespace='ingest'::regnamespace AND relkind='r'").fetchone()[0]
        assert enabled is True
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute('SELECT * FROM ingest.collectors')
    with psycopg.connect(os.environ['V4_TEST_RUNTIME_DSN']) as db:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("UPDATE ingest.batches SET status='succeeded'")


def test_ingress_cannot_insert_succeeded_or_wrong_tenant(service):
    _, _, _, a, _, ta, tb = service
    values = (a, tb, 'crm_brand_day', True, '1'*64, '2'*64, '2026-10-13T03:00:00Z', 'forged.xlsx', 100)
    with psycopg.connect(os.environ['V4_TEST_RUNTIME_DSN']) as db:
        db.execute("SELECT set_config('app.collector_id',%s,true)", (str(a),))
        db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(ta),))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute('''INSERT INTO ingest.batches
                (collector_id,tenant_id,feed,test_only,client_key,digest,captured_at,private_name,size_bytes)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s)''', values)
    with psycopg.connect(os.environ['V4_TEST_RUNTIME_DSN']) as db:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute('''INSERT INTO ingest.batches
                (collector_id,tenant_id,feed,test_only,client_key,digest,captured_at,private_name,size_bytes,status)
                VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,'succeeded')''', values)


def test_concurrent_duplicate_and_disk_failure(service, monkeypatch):
    client, tokens, root, *_ = service
    blob = payload()
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda _: post(client, tokens[0], blob=blob), range(4)))
    assert sorted(r.status_code for r in responses) == [200, 200, 200, 202]
    assert len({r.json()['batch_id'] for r in responses}) == 1
    assert len(list(root.glob('*.xlsx'))) == 1
    def fail(*a, **kw):
        raise OSError('synthetic disk full')
    monkeypatch.setattr(receiver, 'store', fail)
    assert post(client, tokens[0]).status_code == 507


def test_db_failure_after_file_commit_replays_safely(service, monkeypatch):
    client, tokens, root, *_ = service
    original = receiver.record
    def fail(*a, **kw):
        raise psycopg.OperationalError('synthetic metadata outage')
    monkeypatch.setattr(receiver, 'record', fail)
    blob = payload()
    assert post(client, tokens[0], blob=blob).status_code == 503
    assert len(list(root.glob('*.xlsx'))) == 1  # orphan retained for reconciliation
    monkeypatch.setattr(receiver, 'record', original)
    assert post(client, tokens[0], blob=blob).status_code == 202
    assert len(list(root.glob('*.xlsx'))) == 2


def test_revoked_token_denied(service):
    client, tokens, _, a, *_ = service
    with psycopg.connect(os.environ['V4_TEST_ADMIN_DSN']) as db:
        db.execute('UPDATE ingest.collectors SET active=false WHERE id=%s', (a,))
    assert post(client, tokens[0]).status_code == 401


def test_limits_and_runtime_admin_rejected(service, monkeypatch):
    client, tokens, _, *_ = service
    headers = {'Authorization': 'Bearer ' + tokens[0], 'Content-Length': str(60 * 1024 * 1024)}
    assert client.post('/v1/ingest/batches', headers=headers, content=b'x').status_code == 413
    monkeypatch.setenv('V4_INGRESS_DSN', os.environ['V4_TEST_ADMIN_DSN'])
    assert post(client, tokens[0]).status_code == 503


def test_malformed_and_macro_workbooks_rejected(service):
    client, tokens, root, *_ = service
    assert post(client, tokens[0], blob=b'not a workbook').status_code == 415
    stream = io.BytesIO(payload())
    with zipfile.ZipFile(stream, 'a') as z:
        z.writestr('xl/vbaProject.bin', b'no actual macro')
    assert post(client, tokens[0], blob=stream.getvalue()).status_code == 415
    assert not list(root.glob('*.xlsx'))


def test_readonly_reconciliation_detects_orphan_and_missing(service):
    import reconcile
    client, tokens, root, *_ = service
    post(client, tokens[0])
    stored = next(root.glob('*.xlsx'))
    # Dedicated role is read-only with explicit platform-wide raw inventory scope.
    with psycopg.connect(os.environ['V4_TEST_ADMIN_DSN']) as db:
        db.execute('SET ROLE bi_v4_reconciler')
        before = reconcile.inventory(db, root)
        assert before['missing_count'] == 0
        (root / 'orphan.xlsx').write_bytes(b'test orphan')
        stored.unlink()
        after = reconcile.inventory(db, root)
        assert after['missing_count'] == 1 and after['orphan_count'] == 1


