"""Dedicated real Keycloak authorization-code/PKCE flow, real expiration and revocation."""
import html
import json
import os
import re
import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import psycopg
from redis import Redis
from test_p1_security import security  # noqa: F401
from core.authz.oidc import digest
from core.config import settings


def test_real_keycloak_refresh_after_expiry_and_admin_revocation(request, monkeypatch):
    s = request.getfixturevalue('security')
    base = os.environ['LIVE_KEYCLOAK_URL']
    realm = 'refresh-' + uuid4().hex
    with httpx.Client(timeout=10, trust_env=False) as admin:
        auth = admin.post(base+'/realms/master/protocol/openid-connect/token', data={
            'grant_type': 'password', 'client_id': 'admin-cli',
            'username': 'isolated-admin', 'password': 'synthetic-test-only'})
        auth.raise_for_status()
        admin.headers['Authorization'] = 'Bearer ' + auth.json()['access_token']
        prefix = base+'/admin/realms/'+realm
        response = admin.post(base+'/admin/realms', json={
            'realm': realm, 'enabled': True, 'sslRequired': 'none', 'accessTokenLifespan': 10,
            'ssoSessionIdleTimeout': 86400, 'ssoSessionMaxLifespan': 86400,
            'clientSessionIdleTimeout': 900, 'clientSessionMaxLifespan': 3600,
            'revokeRefreshToken': True, 'refreshTokenMaxReuse': 0,
            'clients': [{'clientId': 'test', 'secret': 'synthetic-client-only', 'enabled': True,
                         'standardFlowEnabled': True, 'redirectUris': ['https://testserver/auth/oidc/callback'],
                         'protocolMappers': [{'name': 'self-audience', 'protocol': 'openid-connect',
                            'protocolMapper': 'oidc-audience-mapper', 'config': {'included.client.audience': 'test',
                            'access.token.claim': 'true', 'id.token.claim': 'false', 'introspection.token.claim': 'true'}}],
                         'attributes': {'pkce.code.challenge.method': 'S256',
                                        'client.session.idle.timeout': '86400', 'client.session.max.lifespan': '86400'}}],
            'users': [{'username': 'synthetic-user', 'email': s['email'], 'emailVerified': True,
                       'firstName': 'Synthetic', 'lastName': 'Test', 'enabled': True,
                       'credentials': [{'type': 'password', 'value': 'synthetic-password-only'}]}]})
        assert response.status_code == 201
        try:
            user = admin.get(prefix+'/users', params={'username': 'synthetic-user'}).json()[0]
            issuer = base+'/realms/'+realm
            with psycopg.connect(os.environ['ADMIN_DSN']) as db:
                db.execute('UPDATE bi.user_accounts SET oidc_issuer=%s,oidc_subject=%s WHERE id=%s',
                           (issuer, user['id'], s['user']))
            for name, value in {'OIDC_ISSUER': issuer, 'OIDC_CLIENT_ID': 'test',
                                'OIDC_CLIENT_SECRET': 'synthetic-client-only',
                                'TENANT_SESSION_REFRESH_ENABLED': 'true', 'TENANT_SESSION_SECONDS': '86400'}.items():
                monkeypatch.setenv(name, value)
            settings.cache_clear()
            del s['app'].state.oidc_transport
            client = s['client']
            start = client.get('/auth/oidc/start', follow_redirects=False)
            with httpx.Client(timeout=10, trust_env=False) as browser:
                page = browser.get(start.headers['location'])
                form = html.unescape(re.search(r'<form[^>]+action="([^"]+)"', page.text).group(1))
                signed_in = browser.post(form, data={'username': 'synthetic-user', 'password': 'synthetic-password-only'})
                callback = urlsplit(signed_in.headers['location'])
                result = client.get(callback.path+'?'+callback.query, follow_redirects=False)
                assert result.status_code == 303
            r = Redis.from_url(settings().session_redis_url)
            key = 'session:tenant:'+digest(client.cookies.get('__Host-bi_tenant'))
            before = json.loads(r.get(key))
            assert 'refresh_token' in before
            assert 86390 <= r.ttl(key) <= 86400
            time.sleep(max(0, before['access_expires']-time.time())+1)
            renewed = client.get('/auth/session')
            assert renewed.status_code == 200, renewed.json()
            after = json.loads(r.get(key))
            assert after['access_token'] != before['access_token']
            assert after['refresh_token'] != before['refresh_token']
            assert after['expires'] == before['expires']
            assert 86300 <= r.ttl(key) <= 86400
            assert admin.put(prefix+'/users/'+user['id'], json={'enabled': False}).status_code == 204
            assert client.get('/auth/session').status_code == 401
        finally:
            admin.delete(prefix)
