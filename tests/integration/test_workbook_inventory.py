"""Real identity DB authorization; inventory stub proves denial before data access."""
import json
import sys
from pathlib import Path

import pytest
from test_p1_security import security as _security, sql

security = _security
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'integration/windows-ecs-v4'))
import workbook_inventory  # noqa: E402
import api_table_inventory  # noqa: E402


@pytest.mark.parametrize('api_source', [False, True, 'all'])
@pytest.mark.parametrize('mfa', [False, True])
@pytest.mark.parametrize('case', ['allow', 'anonymous', 'store', 'revoked', 'foreign_brand', 'foreign_tenant'])
def test_inventory_authorization(security, monkeypatch, tmp_path, case, api_source, mfa):
    module = api_table_inventory if api_source else workbook_inventory
    endpoint = "api-all-inventory" if api_source == "all" else "api-inventory" if api_source else "inventory"
    s = security
    t, b = s['A']['tenant'], s['A']['brands'][0]
    path = tmp_path / 'bindings.json'
    path.write_text(json.dumps({'version': 1, 'bindings': [{'tenant_id': str(t), 'brand_id': str(b),
      'source_brand_id': '9000003', 'approved_by': 'test', 'reason': 'isolated fixture'}]}))
    monkeypatch.setenv('V4_OIDC_BINDINGS_FILE', str(path))
    calls = []
    def read(tenant, source, feed=None):
        if api_source:
            assert feed == ('quark_all_v1' if api_source == 'all' else 'quark_monthly_v1')
        calls.append((tenant, source))
        return {'test_only': True, 'storage_mode': 'immutable_api_table_snapshots' if api_source else 'immutable_workbook_snapshots', 'brand_count': 0,
                'latest': None, 'snapshots': 0, 'stored_rows': 0, 'sheets': [], 'records': [], 'warnings': []}
    monkeypatch.setattr(module, 'inventory', read)
    module.install(s['app'])
    s['claims']['amr'] = ['pwd', 'otp'] if mfa else ['pwd']
    if case != 'anonymous':
        assert s['login']().status_code == 303
    if case == 'store':
        sql("UPDATE bi.role_assignments SET scope_type='store',store_id=%s WHERE id=%s",
            (s['A']['stores'][0], s['A']['assignment']))
    if case == 'revoked':
        sql("UPDATE bi.tenant_memberships SET status='revoked' WHERE id=%s", (s['A']['member'],))
    if case == 'foreign_brand':
        b = s['B']['brands'][0]
    if case == 'foreign_tenant':
        t, b = s['B']['tenant'], s['B']['brands'][0]
        sql("UPDATE bi.tenant_memberships SET status='revoked' WHERE id=%s", (s['B']['member'],))
    response = s['client'].get(f'/v1/data/tenants/{t}/brands/{b}/{endpoint}')
    assert response.status_code == (200 if case == 'allow' else 401 if case == 'anonymous' else 403)
    assert len(calls) == (1 if case == 'allow' else 0)
