"""Real PG/Redis authorization; signed external IdP fixture, NOT live SSO proof."""
import sys
from pathlib import Path
from uuid import uuid4

import pytest

from test_p1_security import headers, security as _security, sql

security = _security

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'integration/windows-ecs-v4'))
from oidc_metrics import install  # noqa: E402 -- integration module path bootstrap


@pytest.mark.parametrize('case,expected', [('allowed', 200), ('store', 403), ('other_brand', 403),
    ('unknown_tenant', 403), ('revoked', 403), ('no_action', 403), ('idp_revoked', 401), ('csrf', 403)])
def test_authorization_bridge(security, monkeypatch, tmp_path, case, expected):
    import json
    import oidc_metrics
    s = security
    a = s['A']
    mapping = tmp_path / 'approved.json'
    mapping.write_text(json.dumps({'version': 1, 'bindings': [{'tenant_id': str(a['tenant']),
        'brand_id': str(a['brands'][0]), 'source_brand_id': '9000003', 'approved_by': 'isolated-test',
        'reason': 'real sample isolation only'}]}))
    monkeypatch.setenv('V4_OIDC_BINDINGS_FILE', str(mapping))
    calls = []
    # This suite proves authorization before data access. Real-data reader has its own PG suite.
    monkeypatch.setattr(oidc_metrics, 'read_isolated', lambda tenant, body: calls.append(tenant) or dict(brand_id=body.brand_id, date_from=body.date_from, date_to_exclusive=body.date_to, units={}, data_as_of=None, freshness='unknown', data_status='no_data', missing_days=90, rows=[]))
    install(s['app'])
    assert s['login']().status_code == 303
    h = headers(s)
    tenant, brand = a['tenant'], a['brands'][0]
    if case == 'store':
        sql("UPDATE bi.role_assignments SET scope_type='store',store_id=%s WHERE id=%s", (a['stores'][0], a['assignment']))
    elif case == 'other_brand':
        brand = s['B']['brands'][0]
    elif case == 'unknown_tenant':
        tenant = uuid4()
    elif case == 'revoked':
        sql("UPDATE bi.tenant_memberships SET status='revoked' WHERE id=%s", (a['member'],))
    elif case == 'no_action':
        sql('UPDATE bi.role_assignments SET role_id=%s WHERE id=%s', (a['viewer'], a['assignment']))
    elif case == 'idp_revoked':
        s['active'] = False
    elif case == 'csrf':
        h.pop('X-CSRF-Token')
    result = s['client'].post(f'/v1/bi/tenants/{tenant}/brands/{brand}/crm-brand-day/query', headers=h,
        json={'date_from': '2026-07-15', 'date_to': '2026-10-13', 'metrics': ['订单量']})
    assert result.status_code == expected, result.text
    assert len(calls) == (1 if expected == 200 else 0)


@pytest.fixture(params=['synthetic-ci', 'real-local'])
def crm_sample(request):
    import os
    import hashlib
    if request.param == 'synthetic-ci':
        from crm_fixture import workbook
        return workbook(), '999991', 'Synthetic CI'
    path = os.getenv('V4_REAL_SAMPLE')
    if not path and not Path('/input/sample.xlsx').is_file():
        pytest.skip('Manual real business sample acceptance: supply V4_REAL_SAMPLE; CI uses synthetic-ci')
    blob = Path(path or '/input/sample.xlsx').read_bytes()
    assert hashlib.sha256(blob).hexdigest() == 'b7a348aca3ac4f0a191a422e6a85a63fb1056ecdab34e3fcfbe20b0e2e13babc'
    return blob, '9000003', '演示品牌丙'


def test_sample_through_oidc_worker_and_restricted_reader(security, monkeypatch, tmp_path, crm_sample):
    import hashlib
    import json
    import os
    import subprocess
    from decimal import Decimal
    import psycopg
    import crm_parser
    import metrics_api
    import worker

    s = security
    a = s['A']
    admin = os.environ['ADMIN_DSN']
    monkeypatch.setenv('V4_MIGRATION_URL', admin.replace('postgresql://', 'postgresql+psycopg://'))
    subprocess.run([sys.executable, 'integration/windows-ecs-v4/migrate.py'], check=True)
    host = os.environ['TEST_DATABASE_HOST']
    monkeypatch.setenv('V4_WORKER_DSN', f'postgresql://bi_v4_worker:isolated-worker@{host}/bi_v3_test')
    monkeypatch.setenv('V4_METRICS_DSN', f'postgresql://bi_v4_metrics:isolated-metrics@{host}/bi_v3_test')
    blob, source_brand, source_name = crm_sample
    digest = hashlib.sha256(blob).hexdigest()
    private_name = uuid4().hex + '.xlsx'
    (tmp_path / private_name).write_bytes(blob)
    collector = uuid4()
    with psycopg.connect(admin) as db:
        db.execute('GRANT CONNECT ON DATABASE bi_v3_test TO bi_v4_worker,bi_v4_metrics')
        db.execute("ALTER ROLE bi_v4_worker PASSWORD 'isolated-worker'")
        db.execute("ALTER ROLE bi_v4_metrics PASSWORD 'isolated-metrics'")
        db.execute("INSERT INTO ingest.collectors VALUES(%s,%s,'crm_brand_day',%s,true,true)", (collector, a['tenant'], uuid4().hex*2))
        db.execute("INSERT INTO ingest.crm_routes(collector_id,tenant_id,brand_id,brand_name,crm_brand_id) VALUES(%s,%s,%s,%s,'90000003')", (collector, a['tenant'], source_brand, source_name))
        db.execute("INSERT INTO ingest.batches(collector_id,tenant_id,feed,test_only,client_key,digest,private_name,size_bytes,captured_at) VALUES(%s,%s,'crm_brand_day',true,%s,%s,%s,%s,'2026-10-13T03:02:48Z')", (collector, a['tenant'], uuid4().hex*2, digest, private_name, len(blob)))
    assert worker.process(worker.claim(), tmp_path) == 'succeeded'
    mapping = tmp_path / 'bindings.json'
    mapping.write_text(json.dumps({'version': 1, 'bindings': [{'tenant_id': str(a['tenant']), 'brand_id': str(a['brands'][0]), 'source_brand_id': source_brand, 'approved_by': 'isolated-test', 'reason': 'explicit isolated sample fixture'}]}))
    monkeypatch.setenv('V4_OIDC_BINDINGS_FILE', str(mapping))
    metrics_api.engine.cache_clear()

    install(s['app'])
    assert s['login']().status_code == 303
    result = s['client'].post(f"/v1/bi/tenants/{a['tenant']}/brands/{a['brands'][0]}/crm-brand-day/query", headers=headers(s), json={'date_from': '2026-07-15', 'date_to': '2026-10-13', 'metrics': crm_parser.HEADERS[3:]})
    assert result.status_code == 200, result.text
    data = result.json()
    assert data['test_only'] and data['publication'] == 'isolated_only'
    source = crm_parser.parse(blob, source_brand, source_name)
    assert len(data['rows']) == len(source) == 90
    for expected, actual in zip(source, data['rows']):
        assert expected['day'] == actual['day']
        values = json.loads(expected['metrics'], parse_float=Decimal)
        assert all(Decimal(actual['values'][key]) == values[key] for key in crm_parser.HEADERS[3:])
    metrics_api.engine().dispose()
    metrics_api.engine.cache_clear()


@pytest.mark.parametrize('invalid', ['missing', 'duplicate', 'alias', 'malformed'])
def test_binding_fails_closed(monkeypatch, tmp_path, invalid):
    import json
    from fastapi import HTTPException
    from oidc_metrics import source_brand
    tenant, brand = uuid4(), uuid4()
    row = dict(tenant_id=str(tenant), brand_id=str(brand), source_brand_id='9000003', approved_by='test', reason='isolated')
    path = tmp_path / 'binding.json'
    monkeypatch.setenv('V4_OIDC_BINDINGS_FILE', str(path))
    if invalid == 'duplicate':
        path.write_text(json.dumps(dict(version=1, bindings=[row, row])))
    elif invalid == 'alias':
        path.write_text(json.dumps(dict(version=1, bindings=[row, dict(row, brand_id=str(uuid4()))])))
    elif invalid == 'malformed':
        path.write_text('[]')
    with pytest.raises(HTTPException) as error:
        source_brand(tenant, brand)
    assert error.value.status_code == 503
