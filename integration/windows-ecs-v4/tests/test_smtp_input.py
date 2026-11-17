"""Offline transport tests; all credentials here are synthetic and never sent."""
import hashlib
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

@pytest.fixture
def helper(tmp_path, monkeypatch):
    path = Path(__file__).parents[1] / 'deploy/identity/input_smtp.py'
    spec = importlib.util.spec_from_file_location('smtp_input_test', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    public = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    (tmp_path/'smtp-transfer-public.pem').write_bytes(public)
    (tmp_path/'smtp-public.sha256').write_text(hashlib.sha256(public).hexdigest())
    monkeypatch.setattr(module, 'STATE', tmp_path)
    monkeypatch.setattr('builtins.input', lambda _: 'YES')
    monkeypatch.setattr(module.getpass, 'getpass', lambda _: 'abcdefghijklmnop')
    calls = []
    def run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(stdout=b'{"exit_code":0}')
    monkeypatch.setattr(module.subprocess, 'run', run)
    return module, key, calls

def test_encrypt_only_transport_no_secret_output(helper, capsys):
    module, key, calls = helper
    module.main()
    blob = (module.STATE/'smtp-input.enc').read_bytes()
    data = json.loads(key.decrypt(blob, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None)))
    assert data['authorization_code'] == 'abcdefghijklmnop'
    assert len(calls) == 2
    assert 'abcdefghijklmnop' not in str(calls) + capsys.readouterr().out
    assert all(b'abcdefghijklmnop' not in p.read_bytes() for p in module.STATE.iterdir())

def test_requires_explicit_terminal_consent(helper, monkeypatch):
    module, _, calls = helper
    monkeypatch.setattr('builtins.input', lambda _: 'NO')
    module.main()
    assert calls == []

def test_rejects_changed_public_key(helper):
    module, _, calls = helper
    (module.STATE/'smtp-public.sha256').write_text('invalid')
    with pytest.raises(ValueError):
        module.main()
    assert calls == []

def test_rejects_invalid_authorization_code(helper, monkeypatch):
    module, _, calls = helper
    monkeypatch.setattr(module.getpass, 'getpass', lambda _: '123456')
    with pytest.raises(ValueError):
        module.main()
    assert calls == []
