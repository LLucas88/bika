"""Fail closed on untrusted image refs, incomplete scans and false provenance."""
from pathlib import Path
import runpy

import pytest

ROOT = Path(__file__).resolve().parents[1]


def gate():
    return runpy.run_path(str(ROOT / 'scripts/supply_chain.py'))


@pytest.mark.parametrize('ref', ['alpine:latest', 'ghcr.io/other/image@sha256:' + 'a'*64,
                               'ghcr.io/OWNER/bika-runtime:latest'])
def test_reject_unapproved_or_mutable_image(ref):
    with pytest.raises(ValueError):
        gate()['validate_ref'](ref)


def test_accept_approved_digest():
    gate()['validate_ref']('ghcr.io/OWNER/bika-runtime@sha256:' + 'a'*64)


@pytest.mark.parametrize('scan', [{}, {'Results': []}, {'Results': [{}]}])
def test_incomplete_scan_is_not_clean(scan):
    with pytest.raises(ValueError):
        gate()['scan_gate'](scan, 'sha256:' + 'b'*64)


def test_high_unfixed_and_wrong_image_block():
    scan = {'Metadata': {'ImageID': 'sha256:'+'b'*64}, 'Results': [
        {'Target': 'OS', 'Class': 'os-pkgs', 'Vulnerabilities': [
            {'VulnerabilityID': 'CVE-fixture', 'Severity': 'HIGH', 'FixedVersion': ''}]}]}
    assert gate()['scan_gate'](scan, scan['Metadata']['ImageID']) is False
    with pytest.raises(ValueError):
        gate()['scan_gate'](scan, 'sha256:'+'c'*64)
    scan['Results'][0]['Vulnerabilities'] = []
    assert gate()['scan_gate'](scan, scan['Metadata']['ImageID']) is True


def test_signer_identity_is_not_supplied_by_caller():
    module = gate()
    assert module['ISSUER'] == 'https://token.actions.githubusercontent.com'
    assert module['IDENTITY'].endswith('/.github/workflows/image-candidates.yml@refs/heads/codex/p6-ci-validation')


def test_negative_rollback_requires_specific_reason_and_unchanged_schema():
    fn = gate()['validate_negative']
    good = {'status': 'BLOCKED', 'reason': 'MIGRATION_NOT_READY',
            'schema_before': 'v3014', 'schema_after': 'v3014'}
    fn(1, good)
    for code, report in [(0, good), (1, {}), (1, {**good, 'reason': 'PROBE_FAILED'}),
                         (1, {**good, 'schema_after': 'v3013'})]:
        with pytest.raises(ValueError):
            fn(code, report)


def test_repair_requires_identical_original_application_tree():
    fn = gate()['validate_repair']
    fn('a'*64, 'a'*64)
    for a, b in [('', ''), ('a'*64, 'b'*64), ('short', 'short')]:
        with pytest.raises(ValueError):
            fn(a, b)


def test_release_gate_requires_all_repaired_artifacts_and_signatures():
    fn = gate()['release_eligible']
    images = {r: {'scan_clean': True, 'signature_verified': True} for r in ('current', 'web', 'repaired')}
    assert fn(images)
    for role in images:
        assert not fn({r: e for r, e in images.items() if r != role})
        assert not fn({**images, role: {'scan_clean': False, 'signature_verified': True}})
    assert not fn({**images, 'repaired': {'scan_clean': True}})


def test_dependency_contract_allows_only_line_ending_normalization(tmp_path):
    module = runpy.run_path(str(ROOT / 'scripts/verify_dependency_contract.py'))
    left, right = tmp_path / 'left', tmp_path / 'right'
    left.mkdir()
    right.mkdir()
    for name in ('requirements.lock', 'pyproject.toml'):
        (left / name).write_bytes(b'package==1.2\nother==3.4\n')
        (right / name).write_bytes(b'package==1.2\r\nother==3.4\r\n')
    module['verify'](left, right)
    (right / 'requirements.lock').write_bytes(b'package==1.3\r\nother==3.4\r\n')
    with pytest.raises(ValueError):
        module['verify'](left, right)
