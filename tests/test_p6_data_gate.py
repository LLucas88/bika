"""Fail closed unless both real source engines completed every behavioral gate."""
from pathlib import Path
import runpy

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('evidence', [{}, {'pg': {}}, {'pg': {'browser_value': True}, 'mysql': {}}])
def test_incomplete_data_evidence_is_rejected(evidence):
    gate = runpy.run_path(str(ROOT / 'scripts/release_evidence.py'))
    with pytest.raises(RuntimeError):
        gate['validate_data_evidence'](evidence)


def test_complete_data_evidence_is_accepted():
    gate = runpy.run_path(str(ROOT / 'scripts/release_evidence.py'))
    good = {engine: dict.fromkeys(gate['REQUIRED'], True) for engine in ('pg', 'mysql')}
    gate['validate_data_evidence'](good)
    good['mysql']['export_revoked'] = False
    with pytest.raises(RuntimeError):
        gate['validate_data_evidence'](good)


def test_browser_runner_requires_data_scenario():
    source = (ROOT / 'scripts/verify-p6-browser.py').read_text()
    assert 'p6-data-browser.cjs' in source
    assert 'validate_data_evidence' in source


def test_rollback_requires_behavioral_gate_not_only_read_probe():
    source = (ROOT / 'scripts/verify-p6-rollback.py').read_text()
    assert 'verify-p6-browser.py' in source
    assert '--previous-image' in source


def test_both_export_formats_are_required():
    gate = runpy.run_path(str(ROOT / 'scripts/release_evidence.py'))
    assert 'xlsx_download' in gate['REQUIRED']


def test_export_bytes_reject_wrong_amount_or_extra_rows():
    gate = runpy.run_path(str(ROOT / 'scripts/release_evidence.py'))
    verify = gate['validate_export_payload']
    for data in [b'bad csv', '图表,维度,值\nSynthetic source sum,currency=CNY,99.00\n'.encode(),
                 '图表,维度,值\nSynthetic source sum,currency=CNY,34.34\nOther,currency=CNY,99\n'.encode()]:
        with pytest.raises(ValueError):
            verify('csv', data, '34.34')
