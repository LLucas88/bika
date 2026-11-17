"""Synthetic handoff boundaries; never a claim of unattended live scheduling."""
import json
import time
from datetime import datetime, timezone
import pytest
from agent import queue
from daily_collection import handoff_api
from test_api_all import payload
from crm_parser import Reject


@pytest.mark.parametrize('bad', [None, 'stale', 'blocked', 'missing_table', 'outside_path'])
def test_current_complete_receipt_required(tmp_path, bad):
    started = time.time_ns() - 1_000_000_000
    artifact = tmp_path / 'api-datasets.json'
    data = payload()
    data['captured_at'] = datetime.now(timezone.utc).isoformat()
    if bad == 'stale':
        data['captured_at'] = '2020-01-01T00:00:00Z'
    if bad == 'missing_table':
        data['datasets'].pop()
    artifact.write_text(json.dumps(data), encoding='utf-8')
    (tmp_path / 'collection-status.json').write_text(json.dumps({
        'status': 'blocked' if bad == 'blocked' else 'exported', 'test_only': True,
        'output_path': str(tmp_path / 'other.json') if bad == 'outside_path' else str(artifact)}))
    sender = tmp_path / 'sender'
    with queue(sender, 'https://example.test', 'fixture') as db:
        if bad:
            with pytest.raises((ValueError, Reject)):
                handoff_api(db, sender, tmp_path, started)
            assert db.execute('SELECT count(*) FROM uploads').fetchone()[0] == 0
        else:
            handoff_api(db, sender, tmp_path, started)
            assert db.execute('SELECT feed,test_only FROM uploads').fetchone()[:] == ('quark_all_v1', 1)
