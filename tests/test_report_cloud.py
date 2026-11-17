"""Cloud reports retain verified sessions and require MFA before data access."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException


def guard():
    path = Path(__file__).parents[1] / 'integration/report-lab/report_security.py'
    spec = importlib.util.spec_from_file_location('report_security', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.verify_report_identity


def test_cloud_denies_verified_session_without_mfa():
    with pytest.raises(HTTPException) as exc:
        guard()(SimpleNamespace(mfa_verified=False), enforce_mfa=True)
    assert exc.value.status_code == 403


def test_cloud_preserves_verified_identity():
    identity = SimpleNamespace(mfa_verified=True)
    assert guard()(identity, enforce_mfa=True) is identity


def test_local_merchant_session_contract_is_unchanged():
    identity = SimpleNamespace(mfa_verified=False)
    assert guard()(identity, enforce_mfa=False) is identity
