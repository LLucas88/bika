"""Real PG/Redis permission checks; signed IdP fixture, not human browser proof."""
import sys
import json
from pathlib import Path
import pytest
from test_p1_security import security as _security, sql

security = _security
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'integration/windows-ecs-v4'))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'integration/windows-ecs-v4/deploy/identity'))
from dashboard import install  # noqa: E402 -- isolated deployment module bootstrap


@pytest.mark.parametrize('case', ['allowed', 'store', 'revoked', 'anonymous'])
@pytest.mark.parametrize('mfa', [False, True])
def test_dashboard_filters_authorized_brands(security, monkeypatch, tmp_path, case, mfa):
    s = security
    sql("UPDATE bi.tenant_memberships SET status='revoked' WHERE id=%s", (s['B']['member'],))
    rows = [{'tenant_id': str(s[k]['tenant']), 'brand_id': str(s[k]['brands'][0]),
             'source_brand_id': '9000003', 'approved_by': 'test', 'reason': 'isolation test'} for k in ['A', 'B']]
    path = tmp_path / 'bindings.json'
    path.write_text(json.dumps({'version': 1, 'bindings': rows}))
    monkeypatch.setenv('V4_OIDC_BINDINGS_FILE', str(path))
    install(s['app'])
    s['claims']['amr'] = ['pwd', 'otp'] if mfa else ['pwd']
    if case != 'anonymous':
        assert s['login']().status_code == 303
    if case == 'store':
        sql("UPDATE bi.role_assignments SET scope_type='store',store_id=%s WHERE id=%s", (s['A']['stores'][0], s['A']['assignment']))
    if case == 'revoked':
        sql("UPDATE bi.tenant_memberships SET status='revoked' WHERE id=%s", (s['A']['member'],))
    response = s['client'].get('/access')
    if case == 'anonymous':
        assert response.status_code == 401
        return
    assert response.status_code == 200
    assert str(s['B']['tenant']) not in response.text
    assert str(s['B']['brands'][0]) not in response.text
    assert (str(s['A']['brands'][0]) in response.text) == (case == 'allowed')
    assert '隔离测试' in response.text
    assert response.headers['Cache-Control'] == 'no-store'
