"""Real dump/restore evidence, never a caller-supplied success flag."""
import json
import os

from fastapi.testclient import TestClient
import pytest
import psycopg


def test_verified_backup_and_failed_retry_preserve_history(seeded, tmp_path):
    from core.observability.backup import run_drill
    from core.observability.operations import create_operations_app, OperationsConfig
    path = tmp_path / 'backup.json'
    assert run_drill(os.environ['ADMIN_DSN'], path) is True
    verified = json.loads(path.read_text())
    assert verified['status'] == 'verified'
    assert verified['last_verified_at'] >= verified['attempt_at']
    assert verified['tables_verified'] >= 34
    # Real pg_dump failure, not a simulated subprocess result.
    assert run_drill('postgresql://postgres:deliberately-wrong@postgres/bi_v3_test', path) is False
    failed = json.loads(path.read_text())
    assert failed['status'] == 'failed'
    assert failed['stage'] == 'dump'
    assert failed['last_verified_at'] == verified['last_verified_at']
    assert 'deliberately-wrong' not in path.read_text()
    config = OperationsConfig('', '', str(path), 'synthetic-backup-test')
    with TestClient(create_operations_app(config)) as client:
        body = client.get('/internal/metrics', headers={'Authorization': 'Bearer synthetic-backup-test'}).text
        assert 'bi_backup_drill_status{state="failed"} 1.0' in body
        assert 'bi_backup_drill_last_verified_timestamp_seconds' in body


def test_backup_refuses_non_test_database_and_concurrent_run(tmp_path):
    from core.observability.backup import run_drill
    path = tmp_path / 'backup.json'
    with pytest.raises(ValueError):
        run_drill('postgresql://postgres@postgres/production', path)
    assert not path.exists()
    path.with_suffix('.lock').write_text('occupied')
    with pytest.raises(FileExistsError):
        run_drill(os.environ['ADMIN_DSN'], path)
    assert not path.exists()


def test_restore_with_lost_column_grant_cannot_publish_success(seeded, tmp_path, monkeypatch):
    from core.observability import backup
    original_verify = backup.verify_restored

    def corrupt_then_verify(dsn, target):
        # Real permission damage in the freshly restored disposable database.
        with psycopg.connect(dsn, dbname=target) as db:
            db.execute('REVOKE SELECT(data_as_of) ON bi.sync_checkpoints FROM bi_monitor')
        return original_verify(dsn, target)

    monkeypatch.setattr(backup, 'verify_restored', corrupt_then_verify)
    path = tmp_path / 'damaged.json'
    assert backup.run_drill(os.environ['ADMIN_DSN'], path) is False
    state = json.loads(path.read_text())
    assert state['status'] == 'failed' and state['stage'] == 'verify'
    assert 'last_verified_at' not in state
