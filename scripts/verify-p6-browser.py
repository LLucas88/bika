"""Mandatory real OIDC browser gate in a disposable, uniquely named Compose project.

Never consumes the developer .env/accounts or starts an existing service.
"""
import argparse
from contextlib import nullcontext
import json
import ipaddress
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
from uuid import uuid4

import yaml
from release_evidence import validate_data_evidence

ROOT = Path(__file__).resolve().parents[1]
WORKER_DIAGNOSTIC = """import json,traceback
from pathlib import Path
from core.health import check_database,redis_client
from core.config import settings
from core.pipelines.scheduler import tick
from core.pipelines.celery_app import app
for name,fn in [('database',check_database),('redis',lambda:redis_client().ping()),
                ('tick',lambda:tick(settings().database_url,settings().redis_url)),
                ('publish',lambda:app.send_task('bootstrap.probe',queue='sync-bootstrap',expires=30))]:
 try:
  fn(); print(json.dumps({'probe':name,'status':'ok'}))
 except Exception as exc:
  print(json.dumps({'probe':name,'error_type':type(exc).__name__,'sqlstate':getattr(exc,'sqlstate',None),
   'frames':[(Path(f.filename).name,f.lineno,f.name) for f in traceback.extract_tb(exc.__traceback__)]}))
"""


def free_ports():
    sockets = [socket.socket() for _ in range(3)]
    try:
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        return [sock.getsockname()[1] for sock in sockets]
    finally:
        for sock in sockets:
            sock.close()


def walkthrough_workspace(parent, prefix, keep):
    if keep:
        return nullcontext(tempfile.mkdtemp(prefix=prefix, dir=parent))
    return tempfile.TemporaryDirectory(prefix=prefix, dir=parent)


def finish_environment(run, command, keep, status):
    if not keep or status != 'PASS':
        run(command + ['down', '-v', '--remove-orphans'])


def configure_source_storage(compose, keep):
    """Retained walkthroughs need source facts as durable as their BI checkpoints."""
    if not keep:
        return
    for name, target in [('source-pg', '/var/lib/postgresql/data'), ('source-mysql', '/var/lib/mysql')]:
        service = compose['services'][name]
        service['tmpfs'] = [p for p in service.get('tmpfs', []) if p != target]
        if not service['tmpfs']:
            service.pop('tmpfs')
        mount = f'{name}-data:{target}'
        if mount not in service.setdefault('volumes', []):
            service['volumes'].append(mount)
        compose.setdefault('volumes', {})[f'{name}-data'] = {}


def main():
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['PYTHONIOENCODING'] = 'utf-8'
    parser = argparse.ArgumentParser()
    parser.add_argument('--python-image', required=True)
    parser.add_argument('--web-image', required=True)
    parser.add_argument('--test-image', required=True)
    parser.add_argument('--previous-image')
    parser.add_argument('--report', default='.local/p6-data-browser-report.json')
    parser.add_argument('--keep-for-manual', action='store_true', help='Keep a successful isolated local walkthrough; CI still cleans up by default')
    args = parser.parse_args()
    if args.keep_for_manual and args.previous_image:
        parser.error('Manual walkthrough cannot retain a rollback candidate')
    project = 'bi-p6-browser-' + uuid4().hex[:12]
    (ROOT / '.local').mkdir(exist_ok=True)
    report = {'status': 'BLOCKED', 'phases': {}}
    Path(args.report).write_text(json.dumps(report))
    # Resolve immutable local artifacts; never mount current application code into an old image.
    def image_id(name):
        return subprocess.check_output(['docker', 'image', 'inspect', name, '--format', '{{.Id}}'], text=True).strip()
    args.python_image = image_id(args.python_image)
    args.web_image = image_id(args.web_image)
    args.test_image = image_id(args.test_image)
    if args.previous_image:
        args.previous_image = image_id(args.previous_image)
        if args.previous_image == args.python_image:
            raise RuntimeError('DISTINCT_ARTIFACTS_REQUIRED')
    report.update(current_image=args.python_image, previous_image=args.previous_image, web_image=args.web_image)
    with walkthrough_workspace(ROOT / '.local', project, args.keep_for_manual) as temporary:
        state = Path(temporary)
        tenant_port, platform_port, oidc_port = free_ports()
        tenant = f'https://localhost:{tenant_port}'
        platform = f'https://127.0.0.1:{platform_port}'
        oidc = f'http://localhost:{oidc_port}'
        source = (ROOT / 'compose.yaml').read_text()
        env = {**os.environ, **{key: secrets.token_hex(24) for key in set(re.findall(r'\$\{(V3_\w+)', source))}}
        env['BI_BROWSER_ARTIFACT_DIR'] = str(state / 'screenshots')
        env['BI_PYTHON_EXECUTABLE'] = sys.executable
        envfile = state / 'fixture.env'
        envfile.write_text('\n'.join(f'{k}={v}' for k, v in env.items() if k.startswith('V3_')))
        compose = yaml.safe_load(source)
        keep = {'postgres', 'redis', 'migrate', 'api', 'platform-api', 'web', 'caddy', 'keycloak', 'provision', 'tenant-sessions', 'platform-sessions', 'scheduler', 'sync-worker', 'export-worker'}
        compose['services'] = {k: v for k, v in compose['services'].items() if k in keep}
        for name, service in compose['services'].items():
            service.pop('build', None)
            service['restart'] = 'no'
            if service.get('image') == 'bi-v3-python:local':
                service['image'] = args.python_image
            if name == 'web':
                service['image'] = args.web_image
            values = service.get('environment', {})
            if name in {'api', 'platform-api'}:
                values['APP_ORIGIN'] = tenant if name == 'api' else platform
                values['OIDC_ISSUER'] = oidc + '/realms/bi-local'
            if name in {'platform-api', 'sync-worker'}:
                service.pop('volumes', None)
            if name == 'provision':
                values['OIDC_ISSUER'] = oidc + '/realms/bi-local'
            if name == 'keycloak':
                service['command'] = ['start-dev', '--hostname=' + oidc]
                service['ports'] = [f'127.0.0.1:{oidc_port}:8080']
        # Choose a non-overlapping subnet without changing any existing network.
        ids = subprocess.check_output(['docker', 'network', 'ls', '-q'], text=True).split()
        networks = json.loads(subprocess.check_output(['docker', 'network', 'inspect', *ids], text=True))
        used = [ipaddress.ip_network(c['Subnet']) for n in networks for c in (n.get('IPAM', {}).get('Config') or []) if c.get('Subnet')]
        # Avoid Docker's automatic 172.x bridge pool: this project's own default
        # bridge is allocated concurrently with sources during compose up.
        subnet = next(ipaddress.ip_network(f'10.253.{i}.0/24') for i in range(1, 255)
                      if not any(ipaddress.ip_network(f'10.253.{i}.0/24').overlaps(n) for n in used if n.version == 4))
        source_config = yaml.safe_load((ROOT / 'compose.sources-test.yaml').read_text())
        for name in ('source-init', 'source-pg', 'source-mysql'):
            compose['services'][name] = source_config['services'][name]
        init = compose['services']['source-init']
        init['image'] = args.test_image
        init['volumes'][1] = str(ROOT / 'tests/sources') + ':/workspace/tests/sources:ro'
        init['environment'] = {'SOURCE_PG_ADDRESS': str(subnet[10]), 'SOURCE_MYSQL_ADDRESS': str(subnet[11])}
        for name, index in [('source-pg', 10), ('source-mysql', 11)]:
            compose['services'][name]['networks']['sources']['ipv4_address'] = str(subnet[index])
        compose['networks']['sources'] = {'internal': True, 'ipam': {'config': [{'subnet': str(subnet)}]}}
        compose['volumes'].update(source_fixture={}, scenario={})
        configure_source_storage(compose, args.keep_for_manual)
        # A fresh, explicit name plus verified ownership prevents reuse of development exports.
        compose['volumes'].pop('v3_exports')
        compose['volumes']['release_exports'] = {'name': project + '_exports', 'labels': {'bi.release_project': project}}
        compose['services']['api']['volumes'] = ['release_exports:/var/lib/bi-exports:ro']
        compose['services']['export-worker']['volumes'] = ['release_exports:/var/lib/bi-exports']
        sync = compose['services']['sync-worker']
        sync['networks'] = ['default', 'sources']
        sync['volumes'] = ['source_fixture:/source-fixture:ro', 'scenario:/scenario:ro']
        sync['environment']['SOURCE_REGISTRY_PATH'] = '/scenario/registry.json'
        migrate_env = compose['services']['migrate']['environment']
        compose['services']['fixture'] = {
            'image': args.test_image, 'user': '0:0', 'profiles': ['tools'], 'networks': ['default', 'sources'],
            'volumes': ['source_fixture:/source-fixture:ro', 'scenario:/scenario', 'release_exports:/exports', str(ROOT / 'tests') + ':/workspace/tests:ro'],
            'environment': {'BI_RELEASE_PROJECT': project, 'ADMIN_DSN': migrate_env['ADMIN_DSN'], 'TEST_DATABASE_HOST': 'postgres',
                'SOURCE_REGISTRY_PATH': '/source-fixture/registry.json', 'REDIS_URL': 'redis://redis:6379/0',
                'CONNECTOR_DATABASE_URL': compose['services']['platform-api']['environment']['CONNECTOR_DATABASE_URL']}}
        caddy = (ROOT / 'infra/caddy/Caddyfile').read_text().replace('19443', str(tenant_port)).replace('19444', str(platform_port))
        (state / 'Caddyfile').write_text(caddy)
        compose['services']['caddy']['ports'] = [f'127.0.0.1:{port}:{port}' for port in (tenant_port, platform_port)]
        compose['services']['caddy']['volumes'][0] = str(state / 'Caddyfile') + ':/etc/caddy/Caddyfile:ro'
        config = state / 'compose.yaml'
        config.write_text(yaml.safe_dump(compose))
        command = ['docker', 'compose', '--env-file', str(envfile), '-p', project, '-f', str(config)]

        def run(argv, **kwargs):
            result = subprocess.run(argv, cwd=ROOT, env=env, text=True, encoding="utf-8", errors="replace", capture_output=True, timeout=360, **kwargs)
            if result.returncode:
                # Do not dump Compose environment, passwords, session state or OIDC URLs.
                if result.stderr:
                    diagnostic = result.stdout[-2000:] + '\n' + result.stderr
                    for key, value in env.items():
                        if value and any(word in key for word in ('PASSWORD', 'SECRET', 'TOKEN', 'EMAIL')):
                            diagnostic = diagnostic.replace(value, '[REDACTED]')
                    diagnostic = re.sub(r'https?://\S+', '[URL]', diagnostic)
                    print(diagnostic[-4000:], flush=True)
                raise RuntimeError('Isolated browser step failed: ' + Path(argv[0]).name + ' exit ' + str(result.returncode))
            return result.stdout

        try:
            print('Starting isolated browser project ' + project, flush=True)
            run(command + ['up', '-d', '--wait', '--wait-timeout', '240', 'api', 'platform-api', 'web', 'caddy', 'keycloak', 'source-pg', 'source-mysql'])
            print('Isolated services ready; provisioning real OIDC fixtures', flush=True)
            env.update(BI_FIXTURE_ENV_FILE=str(envfile), BI_FIXTURE_ACCOUNTS_FILE=str(state / 'accounts.json'),
                       BI_FIXTURE_READY_ATTEMPTS='180',
                       BI_FIXTURE_OIDC_BASE=oidc.replace('localhost', '127.0.0.1'), BI_FIXTURE_TENANT_ORIGIN=tenant, BI_FIXTURE_PLATFORM_ORIGIN=platform)
            run([sys.executable, 'scripts/setup-keycloak.py'])
            print('OIDC fixtures ready; provisioning A/B tenants', flush=True)
            accounts = json.loads((state / 'accounts.json').read_text())
            public = {k: {'email': v['email'], 'subject': v['subject']} for k, v in accounts.items()}
            run(command + ['run', '--rm', '-T', 'provision', 'python', 'scripts/provision.py', 'local-fixtures'], input=json.dumps(public))
            export_volume = json.loads(run(['docker', 'volume', 'inspect', project + '_exports']))[0]
            if export_volume['Name'] != project + '_exports' or export_volume['Labels'].get('bi.release_project') != project or export_volume['Labels'].get('com.docker.compose.project') != project:
                raise RuntimeError('TEMPORARY_EXPORT_VOLUME_OWNERSHIP_REQUIRED')
            fixture = command + ['run', '--rm', '--no-deps', '-T', 'fixture', 'python', 'tests/release/scenario.py']
            run(fixture + ['seed'], input=json.dumps(public))
            run(command + ['up', '-d', '--wait', '--wait-timeout', '240'])
            run(fixture + ['initial'])
            control = state / 'control.json'
            control.write_text(json.dumps(fixture))
            env.update(BI_SCENARIO_CONTROL=str(control), BI_SCENARIO_REPORT=str(state / 'evidence.json'))
            env.update(BI_P5_EMAIL=accounts['owner']['email'], BI_P5_PASSWORD=accounts['owner']['password'], BI_P5_BASE_URL=tenant, BI_BASE_URL=tenant)
            env.update(BI_VIEWER_EMAIL=accounts['viewer']['email'], BI_VIEWER_PASSWORD=accounts['viewer']['password'])
            print(run([shutil.which('node'), 'scripts/smoke-browser.cjs']).strip(), flush=True)
            for phase in (['current', 'previous'] if args.previous_image else ['current']):
                if phase == 'previous':
                    # Replace only this disposable project's API and workers; DB/fixtures stay intact.
                    for name in ['api', 'platform-api', 'scheduler', 'sync-worker', 'export-worker']:
                        compose['services'][name]['image'] = args.previous_image
                    config.write_text(yaml.safe_dump(compose))
                    run(command + ['up', '-d', '--no-deps', '--wait', '--wait-timeout', '180', 'api', 'platform-api', 'scheduler', 'sync-worker', 'export-worker'])
                    run(fixture + ['restore-export'])
                env['BI_SCENARIO_PHASE'] = phase
                print('Running real data browser phase: ' + phase, flush=True)
                run_output = run([shutil.which('node'), 'scripts/p6-data-browser.cjs'])
                evidence = json.loads((state / 'evidence.json').read_text())
                validate_data_evidence(evidence)
                report['phases'][phase] = evidence
                print(run_output.strip(), flush=True)
            before_after = run(command + ['exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d', 'bi_v3', '-At', '-c', 'SELECT version_num FROM alembic_version']).strip()
            if before_after != 'v3014':
                raise RuntimeError('MIGRATION_CHANGED')
            report.update(status='PASS', schema=before_after)
            if args.keep_for_manual:
                report.update(project=project, state_directory=str(state), tenant_origin=tenant, platform_origin=platform)
                (state / 'walkthrough.json').write_text(json.dumps({
                    'project': project, 'tenant': tenant, 'platform': platform, 'oidc': oidc,
                    'compose_command': command, 'accounts_file': str(state / 'accounts.json'),
                    'synthetic_only': True}, indent=2))
                print('Manual walkthrough retained: ' + str(state), flush=True)
            print('PASS: both real source engines, writes, browser refresh, checkpoint, replay, exports; no deployment', flush=True)
        except Exception:
            # Only this project's service states; no environments, tokens or account files.
            print(run(command + ['ps', '--all', '--format', '{{.Service}} {{.State}} {{.Health}}']).strip(), flush=True)
            for service in ('scheduler', 'sync-worker', 'export-worker'):
                cid = run(command + ['ps', '-q', service]).strip()
                if cid:
                    logs = json.loads(run(['docker', 'inspect', cid]))[0]['State'].get('Health', {}).get('Log', [])
                    for item in logs[-2:]:
                        detail = item.get('Output', '')
                        for key, value in env.items():
                            if value and any(word in key for word in ('PASSWORD', 'SECRET', 'TOKEN', 'EMAIL')):
                                detail = detail.replace(value, '[REDACTED]')
                        detail = re.sub(r'https?://\S+|redis://\S+|postgresql[^\s]*', '[URL]', detail)
                        print(json.dumps({'service': service, 'health_exit': item['ExitCode'], 'detail': detail[-600:]}), flush=True)
            # Exception type / SQLSTATE / code locations only; never exception text,
            # environment, local variables or credentials. Runs only in this disposable project.
            diagnostic = subprocess.run(command + ['exec', '-T', 'scheduler', 'python', '-c', WORKER_DIAGNOSTIC],
                cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
            if diagnostic.returncode == 0:
                print(diagnostic.stdout, flush=True)
            raise
        finally:
            Path(args.report).write_text(json.dumps(report, indent=2))
            finish_environment(run, command, args.keep_for_manual, report['status'])


if __name__ == '__main__':
    main()
