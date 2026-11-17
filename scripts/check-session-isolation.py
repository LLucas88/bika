"""Live Docker network boundary check; never reads container environment/secrets."""
import json
import subprocess


def address(service):
    container = subprocess.check_output(['docker', 'compose', 'ps', '-q', service], text=True).strip()
    networks = json.loads(subprocess.check_output(['docker', 'inspect', '--format', '{{json .NetworkSettings.Networks}}', container], text=True))
    assert len(networks) == 1
    return next(iter(networks.values()))['IPAddress']


tenant = address('tenant-sessions')
platform = address('platform-sessions')
for service, targets in [('sync-worker', [tenant, platform]), ('export-worker', [tenant, platform]), ('api', [platform]), ('platform-api', [tenant])]:
    script = f'''import socket
for host in {targets!r}:
    try:
        connection = socket.create_connection((host, 6379), timeout=1)
    except OSError:
        continue
    connection.close()
    raise SystemExit('FAIL: forbidden session network reachable')
print('PASS: forbidden session networks unreachable')
'''
    result = subprocess.run(['docker', 'compose', 'exec', '-T', service, 'python', '-'], input=script, text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(service + ': isolation failed')
    print(service + ': PASS')
for service in ['api', 'platform-api']:
    result = subprocess.run(['docker', 'compose', 'exec', '-T', service, 'python', '-c',
        'from core.authz.oidc import session_store; assert session_store().ping(); print("PASS: own authenticated session store reachable")'], check=True, capture_output=True, text=True)
    print(service + ': own authenticated store PASS')
