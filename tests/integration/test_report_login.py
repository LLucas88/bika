"""Real PG/Redis report authorization with signed IdP HTTP fixture, no auth override."""
import importlib.util
import os
from pathlib import Path
import sys
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import psycopg
from psycopg.types.json import Jsonb
import pytest
from test_p1_security import security  # noqa: F401


@pytest.fixture(scope='module')
def report_app():
    folder = Path(__file__).parents[2] / 'integration/report-lab'
    config = Config()
    config.set_main_option('script_location', str(folder / 'migrations'))
    command.upgrade(config, 'head')
    sys.path.insert(0, str(folder))
    spec = importlib.util.spec_from_file_location('isolated_report_app', folder / 'app.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    yield module.app
    sys.path.remove(str(folder))


@pytest.mark.usefixtures('security')
def test_password_report_login_read_write_logout_and_tenant_boundary(request, report_app):
    s = request.getfixturevalue('security')
    tenant = s['A']['tenant']
    def cell(value, kind='s'):
        return {'value': value, 'type': kind, 'formula': None}
    document = {'name': '经营-合成测试', 'headers': ['日期', '源值'], 'merges': [], 'status': 'available',
                'rows': [{'row_number': 1, 'cells': [cell('日期'), cell('源值')]},
                         {'row_number': 2, 'cells': [cell('20260101'), cell('12.34', 'n')]}]}
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        db.execute('INSERT INTO bi_report.sheets(tenant_id,batch_hash,sheet_index,document) VALUES(%s,%s,1,%s)',
                   (tenant, str(uuid4()), Jsonb(document)))
    assert s['login']().status_code == 303
    session = s['client'].get('/auth/session').json()
    assert session['mfa_verified'] is False
    report_app.state.oidc_transport = s['app'].state.oidc_transport
    with TestClient(report_app, base_url='https://testserver') as client:
        client.cookies.update(s['client'].cookies)
        path = '/api/v1/reports/' + str(tenant)
        assert client.get(path+'/sheets').status_code == 200
        assert client.get('/api/v1/reports/'+str(uuid4())+'/sheets').status_code == 403
        widget = {'sheet': 1, 'dimension': 0, 'metric': 1, 'chart': 'bar', 'order': 'source'}
        body = {'title': 'Synthetic password-only acceptance', 'widgets': [widget]}
        headers = {'Origin': 'https://testserver', 'X-CSRF-Token': session['csrf']}
        assert client.post(path+'/boards', json=body, headers={'Origin': 'https://testserver'}).status_code == 403
        created = client.post(path+'/boards', json=body, headers=headers)
        assert created.status_code == 201
        assert client.delete(path+'/boards/'+created.json()['id'], headers=headers).status_code == 204
        assert client.post('/auth/logout', headers=headers, follow_redirects=False).status_code == 303
        assert client.get(path+'/sheets').status_code == 401
