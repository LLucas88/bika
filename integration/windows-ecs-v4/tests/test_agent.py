import importlib.util
import json
import sqlite3
import sys
import uuid
import zipfile
from pathlib import Path

import httpx
import pytest

spec = importlib.util.spec_from_file_location('upload_agent', Path(__file__).parents[1] / 'agent.py')
agent = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = agent
spec.loader.exec_module(agent)


@pytest.fixture
def queued(tmp_path):
    report = tmp_path / 'input.xlsx'
    with zipfile.ZipFile(report, 'w') as z:
        z.writestr('[Content_Types].xml', '<Types/>')
        z.writestr('xl/workbook.xml', '<workbook/>')
    receipt = tmp_path / 'receipt.json'
    receipt.write_text(json.dumps({'passed': True, 'outputPath': str(report),
                                  'fileBytes': report.stat().st_size}), encoding='utf8')
    state = tmp_path / 'state'
    with agent.queue(state, 'https://example.test', 'collector-test') as db:
        key = agent.enqueue(db, state, receipt, 'crm_brand_day', '2026-10-13T03:02:30Z', test_only=True)
    return state, receipt, key


def cycle(state, handler, now=1000):
    with agent.queue(state, 'https://example.test', 'collector-test') as db:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            return agent.run_once(db, state, client, 'https://example.test', now=now, jitter=lambda: 0)


def row(state):
    with sqlite3.connect(state / 'queue.sqlite') as db:
        db.row_factory = sqlite3.Row
        return dict(db.execute('SELECT * FROM uploads').fetchone())


def test_offline_restart_lost_ack_and_success(queued):
    state, _, key = queued
    bodies = []
    batch = str(uuid.uuid4())
    def lost(request):
        bodies.append(request.content)
        raise httpx.ReadTimeout('simulated ACK loss', request=request)
    cycle(state, lost)
    assert row(state)['status'] == 'pending'
    assert row(state)['attempts'] == 1
    assert cycle(state, lost, now=1001) == []
    def accepted(request):
        bodies.append(request.content)
        return httpx.Response(200, json={'batch_id': batch, 'status': 'received'})
    cycle(state, accepted, now=1100)
    assert row(state)['status'] == 'received'
    for body in bodies:
        assert key.encode() in body
        assert b'2026-10-13T03:02:30+00:00' in body
    cycle(state, lambda r: httpx.Response(200, json={'id': batch, 'status': 'succeeded'}), now=1200)
    assert row(state)['status'] == 'succeeded'
    assert (state / row(state)['spool_name']).exists()


def test_same_content_duplicate_and_changed_file(queued):
    state, receipt, key = queued
    with agent.queue(state, 'https://example.test', 'collector-test') as db:
        assert agent.enqueue(db, state, receipt, 'crm_brand_day', '2026-10-14T03:00:00Z', test_only=True) == key
        assert db.execute('SELECT count(*) FROM uploads').fetchone()[0] == 1
    (state / row(state)['spool_name']).write_bytes(b'changed')
    def no_http(r):
        pytest.fail('corrupt local file must never upload')
    cycle(state, no_http)
    assert row(state)['status'] == 'blocked'


def test_lock_excludes_overlapping_scheduler(queued):
    state, _, _ = queued
    with agent.queue(state, 'https://example.test', 'collector-test'):
        with pytest.raises(agent.AlreadyRunning):
            with agent.queue(state, 'https://example.test', 'collector-test'):
                pass


@pytest.mark.parametrize('url', ['http://example.test', 'https://u:p@example.test',
                              'https://example.test/?token=x', 'https://example.test/#x'])
def test_tls_and_url_validation(url):
    with pytest.raises(ValueError):
        agent.validate_url(url)


def test_queue_identity_cannot_be_rebound(queued):
    state, _, _ = queued
    with pytest.raises(ValueError):
        with agent.queue(state, 'https://other.test', 'collector-test'):
            pass


def test_incomplete_receipt_rejected(queued):
    state, receipt, _ = queued
    receipt.write_text('{"passed":false}', encoding='utf8')
    with agent.queue(state, 'https://example.test', 'collector-test') as db:
        with pytest.raises(ValueError):
            agent.enqueue(db, state, receipt, 'crm_brand_day', '2026-10-13T03:00:00Z', test_only=True)


@pytest.mark.parametrize('code,status', [(401, 'blocked'), (403, 'blocked'), (422, 'blocked'),
                                       (429, 'pending'), (502, 'pending'), (503, 'pending')])
def test_http_failure_policy(queued, code, status):
    state, _, _ = queued
    cycle(state, lambda r: httpx.Response(code))
    assert row(state)['status'] == status


def test_wrong_status_identity_not_accepted(queued):
    state, _, _ = queued
    batch = str(uuid.uuid4())
    cycle(state, lambda r: httpx.Response(202, json={'batch_id': batch, 'status': 'received'}))
    cycle(state, lambda r: httpx.Response(200, json={'id': str(uuid.uuid4()), 'status': 'succeeded'}), now=1100)
    assert row(state)['status'] == 'blocked'


def test_test_sample_must_never_use_production_queue(queued):
    state, receipt, _ = queued
    with agent.queue(state, 'https://example.test', 'collector-test') as db:
        with pytest.raises(ValueError):
            agent.enqueue(db, state, receipt, 'crm_brand_day', '2026-10-13T03:00:00Z', test_only=False)


@pytest.mark.skipif(sys.platform != 'win32', reason='real Windows DPAPI required')
def test_real_dpapi_round_trip(tmp_path):
    token = 'disposable-unit-test-token-' + uuid.uuid4().hex
    path = tmp_path / 'token.bin'
    agent.save_token(path, token)
    assert token.encode() not in path.read_bytes()
    assert agent.read_token(path) == token


def test_revised_content_queues_new_batch(queued):
    state, receipt, first = queued
    info = json.loads(receipt.read_text())
    with zipfile.ZipFile(info['outputPath'], 'a') as z:
        z.writestr('xl/new-part.xml', '<revision/>')
    info['fileBytes'] = Path(info['outputPath']).stat().st_size
    receipt.write_text(json.dumps(info), encoding='utf8')
    with agent.queue(state, 'https://example.test', 'collector-test') as db:
        second = agent.enqueue(db, state, receipt, 'crm_brand_day', '2026-10-14T03:00:00Z', test_only=True)
        assert second != first
        assert db.execute('SELECT count(*) FROM uploads').fetchone()[0] == 2


@pytest.mark.parametrize('status', ['failed', 'quarantined'])
def test_remote_failure_keeps_files_and_stops_polling(queued, status):
    state, _, _ = queued
    batch = str(uuid.uuid4())
    cycle(state, lambda r: httpx.Response(202, json={'batch_id': batch, 'status': 'received'}))
    cycle(state, lambda r: httpx.Response(200, json={'id': batch, 'status': status}), now=1100)
    assert cycle(state, lambda r: pytest.fail('do not replay quarantined data'), now=10000) == []
    assert (state / row(state)['spool_name']).exists()


def test_missing_remote_batch_replays_same_key(queued):
    state, _, key = queued
    cycle(state, lambda r: httpx.Response(202, json={'batch_id': str(uuid.uuid4()), 'status': 'received'}))
    cycle(state, lambda r: httpx.Response(404), now=1100)
    assert row(state)['batch_id'] is None
    def replay(r):
        assert key.encode() in r.content
        return httpx.Response(202, json={'batch_id': str(uuid.uuid4()), 'status': 'received'})
    cycle(state, replay, now=1200)
    assert row(state)['status'] == 'received'


def test_upload_uses_frozen_bytes_even_when_spool_changes(queued):
    state, _, _ = queued
    original = (state / row(state)['spool_name']).read_bytes()
    def changed(request):
        (state / row(state)['spool_name']).write_bytes(b'different during transfer')
        assert original in request.content
        assert request.headers['x-file-sha256'] == row(state)['digest']
        return httpx.Response(202, json={'batch_id': str(uuid.uuid4()), 'status': 'received'})
    cycle(state, changed)
    assert row(state)['status'] == 'received'
    cycle(state, lambda r: pytest.fail('corruption must block status progression'), now=1200)
    assert row(state)['status'] == 'blocked'


def test_handoff_rejects_stale_and_accepts_current_validated_output(queued):
    state, receipt, _ = queued
    sys.path.insert(0, str(Path(__file__).parents[1]))
    import handoff
    info = json.loads(receipt.read_text())
    info.update(formulaErrorFound=False, errorTabs=[])
    receipt.write_text(json.dumps(info), encoding='utf8')
    with agent.queue(state, 'https://example.test', 'collector-test') as db:
        with pytest.raises(ValueError):
            handoff.receive_completed_export(db, state, receipt, 9999999999999999999,
                                             feed='crm_brand_day', test_only=True)
        key = handoff.receive_completed_export(db, state, receipt, 0, feed='crm_brand_day', test_only=True)
        assert key == row(state)['key']
    assert len(list((state / 'receipts').glob('*.json'))) == 1


def test_process_crash_releases_queue_lock(queued):
    import os
    import signal
    import subprocess
    state, _, _ = queued
    code = """import sys,time,os
from pathlib import Path
from agent import queue
with queue(Path(sys.argv[1]), 'https://example.test', 'collector-test'):
    print(os.getpid(), flush=True)
    time.sleep(30)
"""
    child = subprocess.Popen([sys.executable, '-c', code, str(state)],
                             cwd=Path(__file__).parents[1], stdout=subprocess.PIPE, text=True)
    actual_pid = int(child.stdout.readline().strip())
    try:
        with pytest.raises(agent.AlreadyRunning):
            with agent.queue(state, 'https://example.test', 'collector-test'):
                pass
    finally:
        # Windows venv launcher may have a distinct PID: kill the process owning the lock.
        os.kill(actual_pid, signal.SIGTERM)
        child.wait(timeout=5)
    with agent.queue(state, 'https://example.test', 'collector-test') as db:
        assert db.execute('SELECT count(*) FROM uploads').fetchone()[0] == 1
