"""P5 safety gates and alert transitions; fault inputs explicitly synthetic."""
import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from ops_monitor import transition, evaluate, release_gate
from ops_backup import validate_target, verify_envelope


def test_alert_persist_deduplicate_and_recovery(tmp_path):
    transition(tmp_path,{'database_down':True},100)
    transition(tmp_path,{'database_down':True},101)
    transition(tmp_path,{'database_down':False},102)
    records=[json.loads(x) for x in (tmp_path/'events.jsonl').read_text().splitlines()]
    assert [x['state'] for x in records]==['firing','resolved']
    assert json.loads((tmp_path/'state.json').read_text())['active']==[]


def test_metric_thresholds_and_no_false_recovery():
    result=evaluate({'source_age':200000,'upload_age':200000,'processed_age':200000,'pending':12,'oldest_pending':1200,'failed':1,'lease_expired':1,'heartbeat_age':200},10,False,False)
    assert all(result[k] for k in ('source_stale','upload_stale','processing_stale','queue_backlog','batch_failed','lease_expired','worker_missing','disk_low','raw_mismatch','backup_stale'))
    assert evaluate(None,50,True,True)=={'database_down':True}


def test_no_source_is_not_fresh():
    result=evaluate({'source_age':None,'upload_age':None,'processed_age':None,'pending':0,'oldest_pending':None,'failed':0,'lease_expired':0,'heartbeat_age':None},80,True,True)
    assert result['source_stale'] and result['worker_missing']


def test_unknown_checks_preserve_existing_alarm(tmp_path):
    transition(tmp_path,{'source_stale':True},100)
    transition(tmp_path,{'database_down':True},101)
    assert json.loads((tmp_path/'state.json').read_text())['active']==['database_down','source_stale']
    transition(tmp_path,{'database_down':False},102)
    assert json.loads((tmp_path/'state.json').read_text())['active']==['source_stale']


@pytest.mark.parametrize('target',['bi_v4_disposable','postgres','bi_v4_restore_../live','bi_v4_restore_'])
def test_restore_rejects_live_or_arbitrary_targets(target):
    with pytest.raises(ValueError):
        validate_target(target)


def test_restore_target_is_narrow():
    assert validate_target('bi_v4_restore_20261023_123456')=='bi_v4_restore_20261023_123456'


def test_encrypted_backup_tamper_is_rejected(tmp_path):
    path=tmp_path/'backup.enc'
    path.write_bytes(b'synthetic-corrupt-backup')
    with pytest.raises(ValueError):
        verify_envelope(path,b'x'*32,'00'*32)


def test_gate_fails_closed_even_if_test_passes():
    assert release_gate({'isolated_restore':True})['production_allowed'] is False
    assert release_gate({})['production_allowed'] is False
    forged={key:True for key in release_gate({})['blocking']}
    assert release_gate(forged)['production_allowed'] is False
