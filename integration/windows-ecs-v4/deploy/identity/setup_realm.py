"""Create isolated realm and explicitly requested account. No local fixtures or OTP secrets."""
import json
import os
from pathlib import Path
import urllib.request
import urllib.parse
import urllib.error

ROOT = Path('/opt/bi-identity-isolated')
BASE = os.environ['IDENTITY_INTERNAL_BASE'].rstrip('/')
ORIGIN = 'https://192.0.2.14'
REALM = 'bi-isolated'
EMAIL = 'operator1@example.invalid'

def request(method, path, data=None, token=None, form=False):
    headers = {}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    if data is not None:
        headers['Content-Type'] = 'application/x-www-form-urlencoded' if form else 'application/json'
        data = (urllib.parse.urlencode(data) if form else json.dumps(data)).encode()
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as result:
            raw = result.read()
            return result.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return 404, None
        raise RuntimeError('Identity API returned HTTP ' + str(exc.code)) from None

def main():
    _, auth = request('POST', '/realms/master/protocol/openid-connect/token', {
        'grant_type': 'password', 'client_id': 'admin-cli', 'username': 'bi-bootstrap',
        'password': (ROOT / 'secrets/bootstrap_password').read_text().strip()}, form=True)
    token = auth['access_token']
    prefix = '/admin/realms/' + REALM
    def api(method, path='', data=None):
        return request(method, prefix + path, data, token)[1]
    status, _ = request('GET', prefix, token=token)
    if status == 404:
        request('POST', '/admin/realms', dict(realm=REALM, enabled=True, sslRequired='external',
            registrationAllowed=False, resetPasswordAllowed=False, rememberMe=False,
            bruteForceProtected=True, failureFactor=5, waitIncrementSeconds=60,
            maxFailureWaitSeconds=900, accessTokenLifespan=300, ssoSessionIdleTimeout=900,
            ssoSessionMaxLifespan=3600, internationalizationEnabled=True,
            supportedLocales=['zh-CN', 'en'], defaultLocale='zh-CN',
            passwordPolicy='length(14) and notUsername and notEmail',
            eventsEnabled=True, eventsExpiration=604800, adminEventsEnabled=True,
            adminEventsDetailsEnabled=False), token)
    alias = 'bi-required-password-otp'
    flows = api('GET', '/authentication/flows')
    if not any(f['alias'] == alias for f in flows):
        api('POST', '/authentication/flows', dict(alias=alias, providerId='basic-flow', topLevel=True, builtIn=False))
        for provider in ['auth-username-password-form', 'auth-otp-form']:
            api('POST', '/authentication/flows/' + alias + '/executions/execution', {'provider': provider})
        for execution in api('GET', '/authentication/flows/' + alias + '/executions'):
            execution['requirement'] = 'REQUIRED'
            api('PUT', '/authentication/flows/' + alias + '/executions', execution)
            ref = 'otp' if execution['providerId'] == 'auth-otp-form' else 'pwd'
            api('POST', '/authentication/executions/' + execution['id'] + '/config',
                {'alias': 'bi-reference-' + ref, 'config': {'default.reference.value': ref, 'default.reference.maxAge': '300'}})
    flow = next(f for f in api('GET', '/authentication/flows') if f['alias'] == alias)
    # All realm browser logins, including the account console, require password and OTP.
    api('PUT', '', {'browserFlow': alias})
    for kind in ['tenant', 'platform']:
        client_id = 'bi-' + kind
        # Platform client is configured but disabled until a separate approved origin exists.
        config = dict(clientId=client_id, enabled=kind == 'tenant', protocol='openid-connect',
            publicClient=False, secret=(ROOT / ('secrets/' + kind + '_client_secret')).read_text().strip(),
            standardFlowEnabled=True, directAccessGrantsEnabled=False, serviceAccountsEnabled=False,
            redirectUris=[ORIGIN + '/auth/oidc/callback'] if kind == 'tenant' else [],
            webOrigins=[ORIGIN] if kind == 'tenant' else [],
            attributes={'pkce.code.challenge.method': 'S256'},
            authenticationFlowBindingOverrides={'browser': flow['id']},
            protocolMappers=[{'name': 'amr', 'protocol': 'openid-connect', 'protocolMapper': 'oidc-amr-mapper',
                             'config': {'id.token.claim': 'true', 'access.token.claim': 'true'}},
                            {'name': 'bi-access-audience', 'protocol': 'openid-connect',
                             'protocolMapper': 'oidc-audience-mapper',
                             'config': {'included.client.audience': client_id,
                                        'id.token.claim': 'false', 'access.token.claim': 'true',
                                        'introspection.token.claim': 'true'}}])
        existing = api('GET', '/clients?clientId=' + client_id)
        api('PUT' if existing else 'POST', '/clients/' + existing[0]['id'] if existing else '/clients', config)
    users = api('GET', '/users?username=' + urllib.parse.quote(EMAIL) + '&exact=true')
    if not users:
        api('POST', '/users', dict(username=EMAIL, email=EMAIL, emailVerified=False,
            firstName='BI', lastName='管理员', enabled=True,
            requiredActions=['UPDATE_PASSWORD', 'CONFIGURE_TOTP'],
            credentials=[{'type': 'password', 'value': (ROOT / 'secrets/initial_user_password').read_text().strip(), 'temporary': True}]))
        users = api('GET', '/users?username=' + urllib.parse.quote(EMAIL) + '&exact=true')
    result = {'issuer': ORIGIN + '/identity/realms/' + REALM, 'subject': users[0]['id'],
              'email': EMAIL, 'email_verified': users[0].get('emailVerified', False),
              'required_actions': users[0].get('requiredActions', []),
              'platform_client_enabled': False, 'test_only': True}
    (ROOT / 'identity-status.json').write_text(json.dumps(result, ensure_ascii=False))
    print(json.dumps(result, ensure_ascii=False))

if __name__ == '__main__':
    main()
