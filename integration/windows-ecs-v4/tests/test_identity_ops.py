"""Offline failure boundaries; cloud restore/mail results are reported separately."""
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deploy/identity'))
from identity_ops import validate_restore, backup_bad, smtp_config  # noqa: E402


@pytest.mark.parametrize('name', ['bi-identity-isolated-postgres-1', 'postgres', '', 'bi-identity-drill-../live'])
def test_restore_cannot_target_live(name):
    with pytest.raises(ValueError):
        validate_restore(name)


def test_restore_target_narrow():
    assert validate_restore('bi-identity-drill-20261023_123456')


def test_stale_failed_future_backup_rejected():
    assert backup_bad({}, 100000)
    assert backup_bad({'status': 'failed', 'verified_at': 99999}, 100000)
    assert backup_bad({'status': 'verified', 'verified_at': 1}, 100000)
    assert backup_bad({'status': 'verified', 'verified_at': 100001}, 100000)
    assert not backup_bad({'status': 'verified', 'verified_at': 99999}, 100000)


def test_smtp_fixed_recipient_and_tls():
    valid = dict(host='smtp.qq.com', port='465', ssl='true', auth='true', user='operator1@example.invalid',
                 password='unit-test-placeholder', **{'from': 'operator1@example.invalid'})
    assert smtp_config(valid)['host'] == 'smtp.qq.com'
    for field, wrong in [('host', 'attacker.invalid'), ('port', '25'), ('ssl', 'false'), ('from', 'other@example.invalid'), ('password', '')]:
        with pytest.raises(ValueError):
            smtp_config(dict(valid, **{field: wrong}))


def test_mail_failure_retains_event_and_retry_deduplicates(tmp_path, monkeypatch):
    import json
    import identity_ops as ops
    ops.transition(tmp_path, {'drill_identity_canary_down': True}, 100)
    config = dict(host='smtp.qq.com', port='465', ssl='true', auth='true', user=ops.EMAIL,
                  password='unit-test-placeholder', **{'from': ops.EMAIL})
    monkeypatch.setattr(ops, 'query', lambda *args: json.dumps(config))
    state = {'fail': True, 'sent': 0}

    class Mail:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def login(self, *args):
            if state['fail']:
                raise OSError('synthetic SMTP outage')

        def send_message(self, message):
            assert message['To'] == ops.EMAIL
            state['sent'] += 1
            return {}

    monkeypatch.setattr(ops.smtplib, 'SMTP_SSL', Mail)
    with pytest.raises(OSError):
        ops.notify(tmp_path)
    assert not (tmp_path/'mail.json').exists()
    assert len(json.loads((tmp_path/'state.json').read_text())['journal']) == 1
    state['fail'] = False
    ops.notify(tmp_path)
    ops.notify(tmp_path)
    assert state['sent'] == 1
