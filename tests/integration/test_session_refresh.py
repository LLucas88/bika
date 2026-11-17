"""Real PG/Redis and signed IdP fixture; lifecycle and distributed concurrency."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient
from redis import Redis
from test_p1_security import security  # noqa: F401
from core.authz.oidc import digest
from core.config import settings


@pytest.fixture(params=[28800, 86400], ids=['8h', '24h'])
def renewal(request, monkeypatch):
    s = request.getfixturevalue('security')
    monkeypatch.setenv('TENANT_SESSION_REFRESH_ENABLED', 'true')
    monkeypatch.setenv('TENANT_SESSION_SECONDS', str(request.param))
    settings.cache_clear()
    original = s['app'].state.oidc_transport
    s.update(refresh_count=0, refresh_error=None, session_seconds=request.param)
    def transport(req):
        if req.url.path.endswith('/token'):
            form = parse_qs(req.content.decode())
            if form.get('grant_type') == ['refresh_token']:
                s['refresh_count'] += 1
                if 'entered' in s:
                    s['entered'].set()
                    assert s['release'].wait(5)
                if s['refresh_error']:
                    return httpx.Response(s['refresh_error'], json={'error': 'invalid_grant'})
                return httpx.Response(200, json={'access_token': 'renewed', 'refresh_token': 'rotated',
                                               'expires_in': 300, 'refresh_expires_in': request.param})
            response = original.handle_request(req)
            return httpx.Response(200, json=response.json() | {'refresh_token': 'original', 'refresh_expires_in': request.param})
        return original.handle_request(req)
    s['app'].state.oidc_transport = httpx.MockTransport(transport)
    assert s['login']().status_code == 303
    s['cookie'] = s['client'].cookies.get('__Host-bi_tenant')
    s['key'] = 'session:tenant:' + digest(s['cookie'])
    s['redis'] = Redis.from_url(settings().session_redis_url)
    return s


def expire_token(s):
    value = json.loads(s['redis'].get(s['key']))
    value['access_expires'] = time.time() - 1
    s['redis'].set(s['key'], json.dumps(value), keepttl=True)
    return value


def test_cookie_and_server_session_outlive_short_access_token(renewal):
    s = renewal
    assert s['session_seconds'] - 10 <= s['redis'].ttl(s['key']) <= s['session_seconds']
    cookie = next(c for c in s['client'].cookies.jar if c.name == '__Host-bi_tenant')
    assert s['session_seconds'] - 10 <= cookie.expires - time.time() <= s['session_seconds']
    body = s['client'].get('/auth/session').json()
    assert 'access_token' not in body and 'refresh_token' not in body


def test_expired_access_rotates_without_extending_absolute_session(renewal):
    s = renewal
    old = expire_token(s)
    assert s['client'].get('/auth/session').status_code == 200
    new = json.loads(s['redis'].get(s['key']))
    assert s['refresh_count'] == 1 and new['refresh_token'] == 'rotated'
    assert new['expires'] == old['expires'] and new['access_expires'] > time.time()


def test_parallel_workers_only_refresh_once(renewal):
    s = renewal
    expire_token(s)
    def get(_):
        with TestClient(s['app'], base_url='https://testserver') as client:
            client.cookies.set('__Host-bi_tenant', s['cookie'])
            return client.get('/auth/session').status_code
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert list(pool.map(get, range(5))) == [200] * 5
    assert s['refresh_count'] == 1


@pytest.mark.parametrize('error,status,kept', [(400, 401, False), (503, 503, True)])
def test_refresh_failure_distinguishes_revocation_from_outage(renewal, error, status, kept):
    s = renewal
    expire_token(s)
    s['refresh_error'] = error
    assert s['client'].get('/auth/session').status_code == status
    assert bool(s['redis'].exists(s['key'])) is kept


def test_revocation_during_refresh_cannot_resurrect_session(renewal):
    s = renewal
    expire_token(s)
    s.update(entered=threading.Event(), release=threading.Event())
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(s['client'].get, '/auth/session')
        assert s['entered'].wait(5)
        s['redis'].delete(s['key'])
        s['release'].set()
        assert pending.result().status_code == 401
    assert not s['redis'].exists(s['key'])


def test_absolute_expiry_is_not_refreshed(renewal):
    s = renewal
    value = expire_token(s)
    value['expires'] = time.time() - 1
    s['redis'].set(s['key'], json.dumps(value), keepttl=True)
    assert s['client'].get('/auth/session').status_code == 401
    assert s['refresh_count'] == 0


def test_platform_does_not_inherit_merchant_refresh_policy(renewal):
    s = renewal
    s['app'].state.service = 'platform-api'
    s['claims']['amr'] = ['pwd', 'otp']
    assert s['login']().status_code == 303
    key = 'session:platform:' + digest(s['client'].cookies.get('__Host-bi_platform'))
    value = json.loads(s['redis'].get(key))
    assert 'refresh_token' not in value and s['redis'].ttl(key) <= 300


def test_revoked_identity_stays_denied_during_refresh(renewal):
    s = renewal
    original = expire_token(s)
    s['active'] = False
    assert s['client'].get('/auth/session').status_code == 401
    assert json.loads(s['redis'].get(s['key']))['access_token'] == original['access_token']


def test_logout_after_refresh_revokes_cookie_replay(renewal):
    s = renewal
    expire_token(s)
    session = s['client'].get('/auth/session').json()
    response = s['client'].post('/auth/logout', headers={'Origin': 'https://testserver',
        'X-CSRF-Token': session['csrf']}, follow_redirects=False)
    assert response.status_code == 303
    s['client'].cookies.set('__Host-bi_tenant', s['cookie'])
    assert s['client'].get('/auth/session').status_code == 401


def test_legacy_session_without_refresh_token_is_not_extended(renewal):
    s = renewal
    value = json.loads(s['redis'].get(s['key']))
    del value['refresh_token']
    del value['access_expires']
    value['expires'] = time.time() + 100
    s['redis'].setex(s['key'], 100, json.dumps(value))
    assert s['client'].get('/auth/session').status_code == 200
    assert s['redis'].ttl(s['key']) <= 100 and s['refresh_count'] == 0
