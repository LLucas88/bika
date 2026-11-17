"""Real PG/Redis, external IdP HTTP fixture with real RSA signatures; no auth overrides."""
import json
import os
import time
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import httpx
import jwt
import psycopg
from psycopg.rows import dict_row
import pytest

from conftest import insert
from core.authz.authorization import PERMISSIONS
from core.authz.oidc import identity_engine
from core.config import settings
from core.health import engine
from core.health import redis_client
from core.http import create_app


@pytest.fixture
def security(monkeypatch):
    host = os.environ['TEST_DATABASE_HOST']
    for key, value in dict(DATABASE_URL=f'postgresql+psycopg://bi_api_login:api-test-only@{host}/bi_v3_test',
                          IDENTITY_DATABASE_URL=f'postgresql+psycopg://bi_identity_login:identity-test-only@{host}/bi_v3_test',
                          OIDC_ISSUER='https://idp.invalid/realms/test', OIDC_CLIENT_ID='tenant-test',
                          SESSION_REDIS_URL=os.environ['REDIS_URL'],
                          APP_ORIGIN='https://testserver').items():
        monkeypatch.setenv(key, value)
    settings.cache_clear()
    engine.cache_clear()
    identity_engine.cache_clear()
    redis_client().flushdb()  # Isolated Compose test Redis, never the local application broker.
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())) | {'kid': 'test-key', 'use': 'sig'}
    state = dict(active=True, claims={}, subject=str(uuid4()), email=f'{uuid4()}@example.invalid')
    with psycopg.connect(os.environ['ADMIN_DSN'], row_factory=dict_row) as db:
        user = insert(db, 'bi.user_accounts', dict(email=state['email'], display_name='Synthetic', oidc_issuer=settings().oidc_issuer, oidc_subject=state['subject']))
        state['user'] = user['id']
        for label in ('A', 'B'):
            tenant = insert(db, 'bi.tenants', dict(slug=str(uuid4()), display_name=label))['id']
            member = insert(db, 'bi.tenant_memberships', dict(tenant_id=tenant, user_id=user['id']))['id']
            owner = insert(db, 'bi.roles', dict(tenant_id=tenant, role_key='owner', label='Owner', is_system=True))['id']
            viewer = insert(db, 'bi.roles', dict(tenant_id=tenant, role_key='viewer', label='Viewer'))['id']
            for action in PERMISSIONS:
                insert(db, 'bi.role_permissions', dict(tenant_id=tenant, role_id=owner, permission_key=action))
            for action in ['organization.read', 'dashboard.read']:
                insert(db, 'bi.role_permissions', dict(tenant_id=tenant, role_id=viewer, permission_key=action))
            assignment = insert(db, 'bi.role_assignments', dict(tenant_id=tenant, membership_id=member, role_id=owner, scope_type='tenant'))['id']
            brands, stores = [], []
            for index in range(2):
                brand = insert(db, 'bi.brands', dict(tenant_id=tenant, name=f'{label}{index}', brand_code=str(index)))['id']
                store = insert(db, 'bi.stores', dict(tenant_id=tenant, brand_id=brand, name=f'{label}{index}', store_code=str(index)))['id']
                brands.append(brand)
                stores.append(store)
            state[label] = dict(tenant=tenant, member=member, owner=owner, viewer=viewer, assignment=assignment, brands=brands, stores=stores)

    def transport(request):
        if request.url.path.endswith('/certs'):
            return httpx.Response(200, json={'keys': [jwk]})
        if request.url.path.endswith('/introspect'):
            return httpx.Response(200, json={'active': state['active'], 'sub': state['subject']})
        if request.url.path.endswith('/token'):
            form = parse_qs(request.content.decode())
            assert len(form['code_verifier'][0]) >= 43
            claims = dict(iss=settings().oidc_issuer, sub=state['subject'], aud=settings().oidc_client_id,
                          nonce=state['nonce'], iat=int(time.time()), exp=int(time.time())+300,
                          email=state['email'], email_verified=True, amr=['pwd']) | state['claims']
            token = jwt.encode(claims, state.get('signing_key', key), algorithm='RS256', headers={'kid': 'test-key'})
            return httpx.Response(200, json={'id_token': token, 'access_token': 'external-fixture-token', 'expires_in': 300})
        raise AssertionError(str(request.url))

    app = create_app('api')
    app.state.oidc_transport = httpx.MockTransport(transport)
    client = TestClient(app, base_url='https://testserver')

    def login():
        result = client.get('/auth/oidc/start', follow_redirects=False)
        params = parse_qs(urlparse(result.headers['location']).query)
        state['nonce'] = params['nonce'][0]
        state['state'] = params['state'][0]
        assert params['code_challenge_method'] == ['S256']
        return client.get('/auth/oidc/callback', params={'code': 'one-time-fixture', 'state': state['state']}, follow_redirects=False)

    state.update(client=client, login=login, app=app)
    yield state
    client.close()
    engine().dispose()
    identity_engine().dispose()
    engine.cache_clear()
    identity_engine.cache_clear()
    settings.cache_clear()


def path(s, label='A', resource='brands'):
    return f"/api/v1/tenants/{s[label]['tenant']}/{resource}"


def headers(s):
    csrf = s['client'].get('/auth/session').json()['csrf']
    return {'Origin': 'https://testserver', 'X-CSRF-Token': csrf}


def sql(statement, params=()):
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        db.execute(statement, params)


def test_login_secure_cookie_csrf_logout_and_replay(security):
    s = security
    response = s['login']()
    assert response.status_code == 303
    assert all(x in response.headers['set-cookie'] for x in ['HttpOnly', 'Secure', 'SameSite=lax'])
    assert s['client'].get('/api/v1/me/tenants').status_code == 200
    assert s['client'].get('/auth/oidc/callback', params={'code': 'again', 'state': s['state']}).status_code == 400
    assert s['client'].post('/auth/logout', headers={'Origin': 'https://testserver'}, follow_redirects=False).status_code == 403
    h = headers(s)
    old_cookie = s['client'].cookies.get('__Host-bi_tenant')
    assert s['client'].post('/auth/logout', headers=h, follow_redirects=False).status_code == 303
    s['client'].cookies.set('__Host-bi_tenant', old_cookie)
    assert s['client'].get('/api/v1/me/tenants').status_code == 401


def test_report_login_returns_to_server_bound_destination(security):
    s = security
    target = '/reports?tenant=' + str(s['A']['tenant'])
    result = s['client'].get('/auth/oidc/start', params={'return_to': target}, follow_redirects=False)
    params = parse_qs(urlparse(result.headers['location']).query)
    s['nonce'] = params['nonce'][0]
    result = s['client'].get('/auth/oidc/callback', params={
        'code': 'one-time-fixture', 'state': params['state'][0],
        'return_to': 'https://evil.invalid'}, follow_redirects=False)
    assert result.status_code == 303
    assert result.headers['location'] == target
    assert s['client'].get('/auth/session').json()['mfa_verified'] is False
    assert s['client'].get('/api/v1/me/tenants').status_code == 200


@pytest.mark.parametrize('destination', [
    'https://evil.invalid', '//evil.invalid', '/\\evil.invalid',
    '/reports?tenant=invalid', '/reports?tenant=' + str(uuid4()) + '&next=https://evil.invalid',
    '/reports#https://evil.invalid', '/access', '/reports\r\nLocation: evil',
])
def test_report_login_rejects_unapproved_redirects(security, destination):
    result = security['client'].get('/auth/oidc/start', params={'return_to': destination}, follow_redirects=False)
    assert result.status_code == 400


def test_platform_cannot_use_merchant_return_path(security):
    security['app'].state.service = 'platform-api'
    response = security['client'].get('/auth/oidc/start', params={'return_to': '/reports'}, follow_redirects=False)
    assert response.status_code == 400


@pytest.mark.parametrize('claims', [{'iss': 'https://evil.invalid'}, {'aud': 'other'}, {'exp': 1}, {'nonce': 'wrong'}, {'email_verified': False}, {'azp': 'platform'}])
def test_reject_invalid_signed_id_token(security, claims):
    security['claims'] = claims
    assert security['login']().status_code == 401


def test_reject_wrong_signature(security):
    security['signing_key'] = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    assert security['login']().status_code == 401


def test_switch_a_b_a_and_explicit_cross_tenant_resource(security):
    s = security
    assert s['login']().status_code == 303
    h = headers(s)
    for label in ['A', 'B', 'A']:
        assert s['client'].post(path(s, label, 'workspace'), headers=h).status_code == 200
        assert {r['id'] for r in s['client'].get(path(s, label)).json()} == set(map(str, s[label]['brands']))
    assert s['client'].get(path(s, 'A', 'stores'), params={'brand_id': str(s['B']['brands'][0])}).status_code == 403
    assert s['client'].get(f'/api/v1/tenants/{uuid4()}/brands').status_code == 403


@pytest.mark.parametrize('resource', ['brands', 'stores', 'members', 'roles', 'permissions'])
def test_revoked_membership_denies_all_resources(security, resource):
    s = security
    s['login']()
    sql("UPDATE bi.tenant_memberships SET status='revoked' WHERE id=%s", (s['A']['member'],))
    assert s['client'].get(path(s, resource=resource)).status_code == 403
    assert all(x['id'] != str(s['A']['tenant']) for x in s['client'].get('/api/v1/me/tenants').json())


def test_brand_scope_action_separation_and_no_self_elevation(security):
    s = security
    sql("UPDATE bi.role_assignments SET role_id=%s,scope_type='brand',brand_id=%s WHERE id=%s", (s['A']['viewer'], s['A']['brands'][0], s['A']['assignment']))
    s['login']()
    assert [r['id'] for r in s['client'].get(path(s, resource='stores')).json()] == [str(s['A']['stores'][0])]
    assert s['client'].get(path(s, resource='stores'), params={'brand_id': str(s['A']['brands'][1])}).status_code == 403
    assert s['client'].get(path(s, resource='members')).status_code == 403
    assert s['client'].post(path(s, resource='role-assignments'), headers=headers(s), json={'membership_id': str(s['A']['member']), 'role_id': str(s['A']['owner']), 'scope_type': 'tenant'}).status_code == 403


@pytest.mark.parametrize('change', ['tenant', 'account', 'version', 'idp'])
def test_live_revocation_rejects_existing_session(security, change):
    s = security
    s['login']()
    assert s['client'].get(path(s)).status_code == 200
    if change == 'tenant':
        sql("UPDATE bi.tenants SET status='suspended' WHERE id=%s", (s['A']['tenant'],))
    elif change == 'account':
        sql('UPDATE bi.user_accounts SET is_active=false WHERE id=%s', (s['user'],))
    elif change == 'version':
        sql('UPDATE bi.user_accounts SET auth_version=auth_version+1 WHERE id=%s', (s['user'],))
    else:
        s['active'] = False
    assert s['client'].get(path(s)).status_code in (401, 403)


def test_last_owner_and_cross_tenant_membership_change(security):
    s = security
    s['login']()
    h = headers(s)
    assert s['client'].patch(path(s, resource='members/' + str(s['A']['member'])), headers=h, json={'status': 'revoked'}).status_code == 409
    assert s['client'].delete(path(s, resource='role-assignments/' + str(s['A']['assignment'])), headers=h).status_code == 409
    assert s['client'].patch(path(s, resource='members/' + str(s['B']['member'])), headers=h, json={'status': 'revoked'}).status_code == 404
    assert s['client'].get(path(s)).status_code == 200


def test_invitation_accept_is_one_time_and_revalidates_grant(security):
    s = security
    s['login']()
    h = headers(s)
    response = s['client'].post(path(s, resource='invitations'), headers=h, json={'email': s['email'], 'grants': [{'role_id': str(s['A']['viewer']), 'scope_type': 'brand', 'brand_id': str(s['A']['brands'][0])}]})
    assert response.status_code == 201, response.text
    body = {'token': response.json()['token']}
    assert s['client'].post('/api/v1/invitations/accept', headers=h, json=body).status_code == 200
    assert s['client'].post('/api/v1/invitations/accept', headers=h, json=body).status_code == 404


def test_platform_requires_mfa_and_separate_session(security):
    s = security
    s['login']()
    platform = create_app('platform-api')
    platform.state.oidc_transport = s['app'].state.oidc_transport
    with TestClient(platform, base_url='https://testserver') as client:
        client.cookies.set('__Host-bi_tenant', s['client'].cookies.get('__Host-bi_tenant'))
        assert client.get('/api/platform/v1/identity').status_code == 401
        start = client.get('/auth/oidc/start', follow_redirects=False)
        params = parse_qs(urlparse(start.headers['location']).query)
        s['nonce'] = params['nonce'][0]
        assert client.get('/auth/oidc/callback', params={'state': params['state'][0], 'code': 'fixture'}, follow_redirects=False).status_code == 403


def test_action_scope_checks_do_not_allow_brand_read_to_imply_export(security):
    s = security
    sql("UPDATE bi.role_assignments SET role_id=%s,scope_type='brand',brand_id=%s WHERE id=%s", (s['A']['viewer'], s['A']['brands'][0], s['A']['assignment']))
    s['login']()
    h = headers(s)
    target = path(s, resource='authorization/check')
    response = s['client'].post(target, headers=h, json={'action': 'dashboard.read', 'brand_ids': [], 'store_ids': []})
    assert response.status_code == 200
    assert response.json()['store_ids'] == [str(s['A']['stores'][0])]
    assert s['client'].post(target, headers=h, json={'action': 'data.export'}).status_code == 403
    assert s['client'].post(target, headers=h, json={'action': 'dashboard.read', 'store_ids': [str(s['A']['stores'][1])]}).status_code == 403


def test_organization_edit_and_cross_tenant_edit(security):
    s = security
    s['login']()
    h = headers(s)
    response = s['client'].patch(path(s, resource='brands/' + str(s['A']['brands'][0])), headers=h, json={'name': 'Renamed fixture', 'status': 'active'})
    assert response.status_code == 200
    assert s['client'].patch(path(s, resource='brands/' + str(s['B']['brands'][0])), headers=h, json={'name': 'Forbidden', 'status': 'active'}).status_code in (403, 404)


def test_invitation_cannot_survive_inviter_permission_revocation(security):
    s = security
    s['login']()
    h = headers(s)
    invitation = s['client'].post(path(s, resource='invitations'), headers=h, json={'email': s['email'], 'grants': [{'role_id': str(s['A']['viewer']), 'scope_type': 'tenant'}]}).json()
    sql("UPDATE bi.role_assignments SET role_id=%s WHERE id=%s", (s['A']['viewer'], s['A']['assignment']))
    assert s['client'].post('/api/v1/invitations/accept', headers=h, json={'token': invitation['token']}).status_code == 403


def test_session_expiration_and_flow_browser_binding(security):
    from core.authz.oidc import digest
    s = security
    start = s['client'].get('/auth/oidc/start', follow_redirects=False)
    state = parse_qs(urlparse(start.headers['location']).query)['state'][0]
    other = TestClient(s['app'], base_url='https://testserver')
    assert other.get('/auth/oidc/callback', params={'code': 'stolen', 'state': state}).status_code == 400
    s['login']()
    key = 'session:tenant:' + digest(s['client'].cookies.get('__Host-bi_tenant'))
    r = redis_client()
    value = json.loads(r.get(key))
    value['expires'] = 1
    r.setex(key, 30, json.dumps(value))
    assert s['client'].get(path(s)).status_code == 401


def test_disabled_brand_revokes_store_scope_immediately(security):
    s = security
    sql("UPDATE bi.role_assignments SET role_id=%s,scope_type='brand',brand_id=%s WHERE id=%s", (s['A']['viewer'], s['A']['brands'][0], s['A']['assignment']))
    s['login']()
    assert len(s['client'].get(path(s, resource='stores')).json()) == 1
    sql("UPDATE bi.brands SET status='disabled' WHERE id=%s", (s['A']['brands'][0],))
    assert s['client'].get(path(s, resource='stores')).json() == []


def test_role_crud_never_changes_system_owner_or_platform_permissions(security):
    s = security
    s['login']()
    h = headers(s)
    response = s['client'].post(path(s, resource='roles'), headers=h, json={'role_key':'custom','label':'Custom','permissions':['organization.read']})
    assert response.status_code == 201
    role_id = response.json()['id']
    assert s['client'].patch(path(s, resource='roles/'+role_id), headers=h, json={'label':'Edited','permissions':['organization.read','dashboard.read']}).status_code == 200
    assert s['client'].patch(path(s, resource='roles/'+str(s['A']['owner'])), headers=h, json={'label':'Hijacked','permissions':['organization.read']}).status_code == 403
    assert s['client'].post(path(s, resource='roles'), headers=h, json={'role_key':'evil','label':'Evil','permissions':['platform.connection.manage']}).status_code == 403
    assert s['client'].delete(path(s, resource='roles/'+role_id), headers=h).status_code == 200


@pytest.mark.parametrize('resource_type', ['dashboard', 'export', 'member'])
def test_object_authorization_checks_resource_tenant(security, resource_type):
    s = security
    with psycopg.connect(os.environ['ADMIN_DSN'], row_factory=dict_row) as db:
        if resource_type == 'dashboard':
            obj = insert(db, 'bi.dashboards', dict(tenant_id=s['B']['tenant'], title='private B', owner_membership_id=s['B']['member']))['id']
            action = 'dashboard.read'
        elif resource_type == 'export':
            obj = insert(db, 'bi.export_jobs', dict(tenant_id=s['B']['tenant'], requested_by_membership_id=s['B']['member'], export_format='csv'))['id']
            action = 'data.export'
        else:
            obj, action = s['B']['member'], 'member.read'
    s['login']()
    h = headers(s)
    body = {'action': action, 'resource_type': resource_type, 'resource_id': str(obj)}
    assert s['client'].post(path(s, resource='authorization/check'), headers=h, json=body).status_code == 404


def test_multi_audience_id_token_requires_authorized_party(security):
    security['claims'] = {'aud': ['tenant-test', 'unrelated-client']}
    assert security['login']().status_code == 401


def test_admin_can_revoke_pending_invitation(security):
    s = security
    s['login']()
    h = headers(s)
    result = s['client'].post(path(s, resource='invitations'), headers=h, json={'email': s['email'], 'grants': [{'role_id': str(s['A']['viewer']), 'scope_type': 'tenant'}]}).json()
    assert s['client'].delete(path(s, resource='invitations/'+result['id']), headers=h).status_code == 200
    assert s['client'].post('/api/v1/invitations/accept', headers=h, json={'token': result['token']}).status_code == 404
