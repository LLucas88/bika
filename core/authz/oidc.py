"""Authorization code + PKCE; opaque server-side sessions, never browser tokens."""
import base64
import hashlib
import json
import re
import secrets
import time
from functools import lru_cache
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from pydantic import BaseModel
from uuid import UUID
from redis import Redis
from redis.exceptions import LockError

from core.config import settings
from core.data_access.tenant import create_runtime_engine


class SessionView(BaseModel):
    user_id: UUID
    email: str
    csrf: str
    expires: float
    mfa_verified: bool


def session_store():
    if not settings().session_redis_url:
        deny('SESSION_STORE_NOT_CONFIGURED', 503)
    return Redis.from_url(settings().session_redis_url, socket_connect_timeout=2, socket_timeout=2)


def deny(code, status=401):
    raise HTTPException(status, detail={"code": code})


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def domain(request):
    return "platform" if request.app.state.service == "platform-api" else "tenant"


def cookie(request):
    return '__Host-bi_' + domain(request)


@lru_cache
def identity_engine():
    return create_runtime_engine(settings().identity_database_url, pool_size=3, max_overflow=2)


def provider(request):
    # External HTTP boundary overridden only in tests, never via user input or env bypass.
    return httpx.Client(timeout=5, follow_redirects=False, trust_env=False, transport=getattr(request.app.state, 'oidc_transport', None))


def endpoint(suffix):
    return (settings().oidc_internal_url or settings().oidc_issuer) + '/protocol/openid-connect/' + suffix


def configure_required():
    if not settings().oidc_issuer or not settings().oidc_client_id:
        deny('OIDC_NOT_CONFIGURED', 503)


def report_return_path(value, *, platform=False):
    if value is None:
        return '/access'
    if platform or not isinstance(value, str) or not re.fullmatch(
            r'/reports(?:\?tenant=[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})?', value):
        deny('INVALID_RETURN_PATH', 400)
    return value


def validate_id_token(request, encoded, nonce):
    try:
        with provider(request) as client:
            response = client.get(endpoint('certs'))
            response.raise_for_status()
        header = jwt.get_unverified_header(encoded)
        keys = [k for k in response.json()['keys'] if k.get('kid') == header.get('kid') and k.get('kty') == 'RSA' and k.get('use', 'sig') == 'sig']
        if len(keys) != 1:
            deny('INVALID_ID_TOKEN')
        claims = jwt.decode(encoded, jwt.PyJWK.from_dict(keys[0]).key, algorithms=['RS256'],
                            issuer=settings().oidc_issuer, audience=settings().oidc_client_id,
                            options={'require': ['exp', 'iat', 'iss', 'aud', 'sub', 'nonce']})
        if claims.get('azp', settings().oidc_client_id) != settings().oidc_client_id:
            deny('INVALID_ID_TOKEN')
        if isinstance(claims['aud'], list) and len(claims['aud']) > 1 and claims.get('azp') != settings().oidc_client_id:
            deny('INVALID_ID_TOKEN')
        if not secrets.compare_digest(str(claims['nonce']), nonce) or not claims['sub']:
            deny('INVALID_ID_TOKEN')
        if claims.get('email_verified') is not True or not claims.get('email'):
            deny('VERIFIED_EMAIL_REQUIRED')
        if domain(request) == 'platform' and not {'pwd', 'otp'} <= set(claims.get('amr', [])):
            deny('PLATFORM_MFA_REQUIRED', 403)
        return claims
    except (jwt.PyJWTError, httpx.HTTPError, KeyError, ValueError, TypeError):
        deny('INVALID_ID_TOKEN')


def register_identity(claims):
    # Never auto-link by matching email: issuer + subject is the identity key.
    try:
        with identity_engine().begin() as db:
            row = db.execute(text('SELECT id,is_active,auth_version,email FROM bi.user_accounts WHERE oidc_issuer=:iss AND oidc_subject=:sub'), claims).mappings().first()
            if not row:
                row = db.execute(text('INSERT INTO bi.user_accounts(email,display_name,oidc_issuer,oidc_subject) VALUES (:email,:name,:iss,:sub) RETURNING id,is_active,auth_version,email'),
                                 dict(claims, name=claims.get('name', claims['email']))).mappings().one()
            if not row['is_active']:
                deny('ACCOUNT_DISABLED')
            return dict(row)
    except IntegrityError:
        deny('IDENTITY_LINK_REQUIRES_ADMIN', 409)


def install_auth(app):
    @app.get('/auth/context')
    def context(request: Request) -> dict[str, str]:
        return {'application': domain(request)}

    @app.get('/auth/oidc/start')
    def start(request: Request, return_to: str | None = None):
        configure_required()
        target = report_return_path(return_to, platform=domain(request) == 'platform')
        r = session_store()
        peer = request.client.host if request.client else 'local-socket'
        ratekey = 'login-rate:' + domain(request) + ':' + digest(peer)
        count = r.incr(ratekey)
        if count == 1:
            r.expire(ratekey, 60)
        if count > 30:
            deny('RATE_LIMITED', 429)
        state, nonce, verifier, binding = [secrets.token_urlsafe(32) for _ in range(4)]
        r.setex('oidc:' + domain(request) + ':' + digest(state), 300,
                json.dumps(dict(nonce=nonce, verifier=verifier, binding=digest(binding),
                                return_to=target if target != '/access' else None)))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        params = dict(client_id=settings().oidc_client_id, response_type='code', scope='openid email profile',
                      redirect_uri=settings().app_origin + '/auth/oidc/callback', state=state, nonce=nonce,
                      code_challenge=challenge, code_challenge_method='S256', prompt='login')
        if getattr(app.state, 'require_fresh_platform_auth', False):
            params['max_age'] = 0
        response = RedirectResponse(settings().oidc_issuer + '/protocol/openid-connect/auth?' + urlencode(params), 302)
        response.set_cookie(cookie(request) + '_flow', binding, secure=True, httponly=True, samesite='lax', max_age=300)
        return response

    @app.get('/auth/oidc/callback')
    def callback(request: Request, code: str = '', state: str = ''):
        binding = request.cookies.get(cookie(request) + '_flow')
        if not binding or not state or not code or max(len(code), len(state)) > 4096:
            deny('INVALID_OIDC_STATE', 400)
        configure_required()
        r = session_store()
        raw = r.getdel('oidc:' + domain(request) + ':' + digest(state))
        if not raw or not secrets.compare_digest(json.loads(raw)['binding'], digest(binding)):
            deny('INVALID_OIDC_STATE', 400)
        flow = json.loads(raw)
        try:
            with provider(request) as client:
                result = client.post(endpoint('token'), data=dict(grant_type='authorization_code', code=code,
                    client_id=settings().oidc_client_id, client_secret=settings().oidc_client_secret,
                    redirect_uri=settings().app_origin + '/auth/oidc/callback', code_verifier=flow['verifier']))
                result.raise_for_status()
                tokens = result.json()
            claims = validate_id_token(request, tokens['id_token'], flow['nonce'])
        except (httpx.HTTPError, KeyError, ValueError):
            deny('OIDC_EXCHANGE_FAILED', 400)
        account = register_identity(claims)
        opaque, csrf = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
        ttl = min(settings().session_seconds, int(claims['exp'] - time.time()), int(tokens.get('expires_in', 300)))
        if ttl <= 0:
            deny('SESSION_EXPIRED')
        session = dict(user_id=str(account['id']), email=account['email'], auth_version=account['auth_version'],
                       issuer=claims['iss'], subject=claims['sub'], mfa_verified={'pwd', 'otp'} <= set(claims.get('amr', [])),
                       csrf=csrf, expires=time.time() + ttl, access_token=tokens['access_token'])
        if getattr(app.state, 'require_fresh_platform_auth', False):
            session['auth_time'] = claims.get('auth_time')
        if domain(request) == 'tenant' and settings().tenant_session_refresh_enabled and tokens.get('refresh_token'):
            ttl = settings().tenant_session_seconds
            session.update(expires=time.time() + ttl, refresh_token=tokens['refresh_token'],
                           access_expires=time.time() + int(tokens['expires_in']))
        old = request.cookies.get(cookie(request))
        if old:
            r.delete('session:' + domain(request) + ':' + digest(old))
        r.setex('session:' + domain(request) + ':' + digest(opaque), ttl, json.dumps(session))
        response = RedirectResponse(report_return_path(flow.get('return_to'), platform=domain(request) == 'platform'), 303)
        response.set_cookie(cookie(request), opaque, secure=True, httponly=True, samesite='lax', max_age=ttl)
        response.delete_cookie(cookie(request) + '_flow', secure=True, httponly=True, samesite='lax')
        return response

    @app.get('/auth/session', response_model=SessionView)
    def current(request: Request):
        value = resolve_session(request)
        return {k: value[k] for k in ('user_id', 'email', 'csrf', 'expires', 'mfa_verified')}

    @app.post('/auth/logout')
    def logout(request: Request):
        resolve_session(request)
        session_store().delete('session:' + domain(request) + ':' + digest(request.cookies.get(cookie(request), '')))
        response = RedirectResponse('/', 303)
        response.delete_cookie(cookie(request), secure=True, httponly=True, samesite='lax')
        return response


def resolve_session(request):
    configure_required()
    opaque = request.cookies.get(cookie(request), '')
    raw = session_store().get('session:' + domain(request) + ':' + digest(opaque)) if opaque else None
    if not raw:
        deny('AUTHENTICATION_REQUIRED')
    value = json.loads(raw)
    if value['expires'] <= time.time():
        deny('SESSION_EXPIRED')
    if request.method not in ('GET', 'HEAD', 'OPTIONS') and not secrets.compare_digest(request.headers.get('x-csrf-token', ''), value['csrf']):
        deny('CSRF_REJECTED', 403)
    with identity_engine().connect() as db:
        row = db.execute(text('SELECT is_active,auth_version FROM bi.user_accounts WHERE id=:id'), {'id': value['user_id']}).first()
        if not row or not row.is_active or row.auth_version != value['auth_version']:
            deny('SESSION_REVOKED')
    if domain(request) == 'tenant' and settings().tenant_session_refresh_enabled and value.get('refresh_token'):
        value = refresh_access(request, 'session:tenant:' + digest(opaque), value)
    introspect_access(request, value['access_token'], value['subject'])
    request.state.session = value
    return value


def introspect_access(request, token, subject):
    try:
        with provider(request) as client:
            response = client.post(endpoint('token/introspect'), data=dict(token=token,
                client_id=settings().oidc_client_id, client_secret=settings().oidc_client_secret))
            response.raise_for_status()
            active = response.json()
        if active.get('active') is not True or active.get('sub') != subject:
            deny('SESSION_REVOKED')
    except (httpx.HTTPError, ValueError, TypeError):
        deny('IDENTITY_UNAVAILABLE', 503)


def refresh_access(request, key, value):
    # Shared by identity and report API processes. Never extend the absolute session limit.
    if value.get('access_expires', 0) > time.time() + 30:
        return value
    r = session_store()
    try:
        with r.lock('refresh-lock:' + key, timeout=20, blocking_timeout=6):
            raw = r.get(key)
            if not raw:
                deny('SESSION_REVOKED')
            value = json.loads(raw)
            if value['expires'] <= time.time():
                deny('SESSION_EXPIRED')
            if value.get('access_expires', 0) > time.time() + 30:
                return value
            try:
                with provider(request) as client:
                    response = client.post(endpoint('token'), data=dict(grant_type='refresh_token',
                        refresh_token=value['refresh_token'], client_id=settings().oidc_client_id,
                        client_secret=settings().oidc_client_secret))
                tokens = response.json()
                if response.status_code == 400 and tokens.get('error') == 'invalid_grant':
                    r.eval("if redis.call('get',KEYS[1])==ARGV[1] then return redis.call('del',KEYS[1]) end return 0", 1, key, raw)
                    deny('SESSION_REVOKED')
                response.raise_for_status()
                lifetime = int(tokens['expires_in'])
                if lifetime <= 0 or not isinstance(tokens['access_token'], str) or not tokens['access_token']:
                    deny('IDENTITY_UNAVAILABLE', 503)
                introspect_access(request, tokens['access_token'], value['subject'])
                value.update(access_token=tokens['access_token'], access_expires=time.time() + lifetime,
                             refresh_token=tokens.get('refresh_token') or value['refresh_token'])
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                deny('IDENTITY_UNAVAILABLE', 503)
            # Logout/deletion racing with a refresh must not recreate the deleted session.
            saved = r.eval("if redis.call('get',KEYS[1])==ARGV[1] then redis.call('set',KEYS[1],ARGV[2],'KEEPTTL'); return 1 end return 0",
                           1, key, raw, json.dumps(value))
            if not saved:
                deny('SESSION_REVOKED')
            return value
    except LockError:
        deny('IDENTITY_UNAVAILABLE', 503)
