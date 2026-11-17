"""Explicit local-only setup. No real accounts/passwords are overwritten."""
import base64
import json
import os
from pathlib import Path
import secrets
import time

import httpx
from dotenv import dotenv_values

root = Path(__file__).resolve().parents[1]
(root / '.local').mkdir(exist_ok=True)
env = dotenv_values(os.environ.get('BI_FIXTURE_ENV_FILE', root / '.env'))
base = os.environ.get('BI_FIXTURE_OIDC_BASE', 'http://localhost:18081')
realm = 'bi-local'
client = httpx.Client(base_url=base, timeout=20, trust_env=False)
for attempt in range(int(os.environ.get('BI_FIXTURE_READY_ATTEMPTS', '60'))):
    try:
        if client.get('/realms/master/.well-known/openid-configuration', timeout=2).status_code == 200:
            break
    except httpx.HTTPError:
        pass
    time.sleep(1)
else:
    raise RuntimeError('Local Keycloak did not become ready')
token = client.post('/realms/master/protocol/openid-connect/token', data={
    'grant_type': 'password', 'client_id': 'admin-cli', 'username': 'bootstrap',
    'password': env['V3_KEYCLOAK_ADMIN_PASSWORD']})
token.raise_for_status()
client.headers['Authorization'] = 'Bearer ' + token.json()['access_token']
prefix = '/admin/realms/' + realm
if client.get(prefix).status_code == 404:
    result = client.post('/admin/realms', json={'realm': realm, 'enabled': True, 'sslRequired': 'none',
        'registrationAllowed': False, 'resetPasswordAllowed': False, 'bruteForceProtected': True,
        'accessTokenLifespan': 900, 'ssoSessionIdleTimeout': 1800})
    result.raise_for_status()


def api(method, path, **kwargs):
    response = client.request(method, prefix + path, **kwargs)
    response.raise_for_status()
    return response.json() if response.content else None


flows = api('GET', '/authentication/flows')
flow = next((f for f in flows if f['alias'] == 'platform-password-otp'), None)
if not flow:
    api('POST', '/authentication/flows', json={'alias': 'platform-password-otp', 'providerId': 'basic-flow', 'topLevel': True, 'builtIn': False})
    for name in ['auth-username-password-form', 'auth-otp-form']:
        api('POST', '/authentication/flows/platform-password-otp/executions/execution', json={'provider': name})
    for execution in api('GET', '/authentication/flows/platform-password-otp/executions'):
        execution['requirement'] = 'REQUIRED'
        api('PUT', '/authentication/flows/platform-password-otp/executions', json=execution)
        ref = 'otp' if execution['providerId'] == 'auth-otp-form' else 'pwd'
        api('POST', '/authentication/executions/' + execution['id'] + '/config', json={
            'alias': 'reference-' + ref, 'config': {'default.reference.value': ref, 'default.reference.maxAge': '900'}})
    flow = next(f for f in api('GET', '/authentication/flows') if f['alias'] == 'platform-password-otp')

for kind, origin in [('tenant', os.environ.get('BI_FIXTURE_TENANT_ORIGIN', 'https://localhost:19443')), ('platform', os.environ.get('BI_FIXTURE_PLATFORM_ORIGIN', 'https://127.0.0.1:19444'))]:
    client_id = 'bi-' + kind
    existing_clients = api('GET', '/clients', params={'clientId': client_id})
    config = {'clientId': client_id, 'enabled': True, 'protocol': 'openid-connect', 'publicClient': False,
        'secret': env['V3_OIDC_' + kind.upper() + '_SECRET'], 'standardFlowEnabled': True,
        'directAccessGrantsEnabled': False, 'serviceAccountsEnabled': False,
        'redirectUris': [origin + '/auth/oidc/callback'], 'webOrigins': [origin],
        'attributes': {'pkce.code.challenge.method': 'S256'},
        'protocolMappers': [{'name': 'amr', 'protocol': 'openid-connect', 'protocolMapper': 'oidc-amr-mapper',
                             'config': {'id.token.claim': 'true', 'access.token.claim': 'true'}},
                            {'name': 'application-audience', 'protocol': 'openid-connect', 'protocolMapper': 'oidc-audience-mapper',
                             'config': {'included.client.audience': client_id, 'id.token.claim': 'false', 'access.token.claim': 'true'}}]}
    if kind == 'platform':
        config['authenticationFlowBindingOverrides'] = {'browser': flow['id']}
    if existing_clients:
        api('PUT', '/clients/' + existing_clients[0]['id'], json=config)
    else:
        api('POST', '/clients', json=config)

accounts_path = Path(os.environ.get('BI_FIXTURE_ACCOUNTS_FILE', root / '.local/p1-accounts.json'))
accounts = json.loads(accounts_path.read_text('utf-8')) if accounts_path.exists() else {}
for name in ['owner', 'viewer', 'platform', 'invitee']:
    username = 'p1-' + name
    users = api('GET', '/users', params={'username': username, 'exact': 'true'})
    if not users:
        password = secrets.token_urlsafe(24)
        credentials = [{'type': 'password', 'value': password, 'temporary': False}]
        entry = {'username': username, 'password': password, 'email': username + '@example.invalid'}
        if name == 'platform':
            otp = base64.b32encode(secrets.token_bytes(20)).decode()
            entry['otp_secret'] = otp
            credentials.append({'type': 'otp', 'userLabel': 'local-test-otp',
                'secretData': json.dumps({'value': otp}),
                'credentialData': json.dumps({'subType': 'totp', 'digits': 6, 'counter': 0, 'period': 30, 'algorithm': 'HmacSHA1'})})
        api('POST', '/users', json={'username': username, 'email': entry['email'], 'emailVerified': True,
            'firstName': 'Local', 'lastName': name, 'enabled': True, 'credentials': credentials})
        accounts[name] = entry
        accounts_path.write_text(json.dumps(accounts, indent=2), 'utf-8')
        users = api('GET', '/users', params={'username': username, 'exact': 'true'})
    if name in accounts:
        accounts[name]['subject'] = users[0]['id']
        if name == 'platform':
            accounts[name]['authenticator_base32'] = base64.b32encode(accounts[name]['otp_secret'].encode()).decode()
accounts_path.write_text(json.dumps(accounts, indent=2), 'utf-8')
print('PASS: local realm, separate PKCE clients, required password+OTP platform flow; private accounts saved under .local (not printed)')

