"""Root-only isolated identity operations. Reuse P5 journal, encryption and SQL tools."""
import hashlib
import hmac
import json
import os
import re
import shutil
import smtplib
import socket
import ssl
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import urllib.error
from email.message import EmailMessage
from pathlib import Path

sys.path.insert(0, '/opt/bi-v4-ops')
from ops_monitor import atomic, command, query, transition  # noqa: E402
from ops_backup import verify_envelope  # noqa: E402

ROOT = Path('/opt/bi-identity-ops')
SOURCE = Path('/opt/bi-identity-isolated')
PG = 'bi-identity-isolated-postgres-1'
EMAIL = 'operator1@example.invalid'
KEY = Path('/opt/bi-v4-ops/backup.key')


def validate_restore(name):
    if not re.fullmatch(r'bi-identity-drill-[0-9]{8}_[0-9]{6}', name):
        raise ValueError('Refusing non-disposable target')
    return name


def backup_bad(status, now):
    return status.get('status') not in ('verified', 'running') or not 0 <= now-status.get('verified_at', 0) < 26*3600


def smtp_config(config):
    expected = {'host': 'smtp.qq.com', 'port': '465', 'ssl': 'true', 'auth': 'true', 'user': EMAIL, 'from': EMAIL}
    if not all(config.get(k) == v for k, v in expected.items()) or not config.get('password'):
        raise ValueError('Approved SMTP configuration unavailable')
    return config


def notify(root):
    """Persistent retry ledger; SMTP acknowledgement is not proof of recipient reading."""
    state = json.loads((root/'state.json').read_text())
    ledger = root/'mail.json'
    delivered = json.loads(ledger.read_text()) if ledger.exists() else {'sent': []}
    pending = []
    for item in state.get('journal', []):
        key = hashlib.sha256(json.dumps(item, sort_keys=True).encode()).hexdigest()
        if key not in delivered['sent']:
            pending.append((key, item))
    if not pending:
        return
    # Reuse the configured SMTP secret on the same host, in memory only. Never emit it.
    raw = query("SELECT json_object_agg(s.name,s.value) FROM realm_smtp_config s JOIN realm r ON r.id=s.realm_id WHERE r.name='bi-isolated'", PG, 'keycloak')
    config = smtp_config(json.loads(raw))
    with smtplib.SMTP_SSL(config['host'], 465, timeout=15, context=ssl.create_default_context()) as mail:
        mail.login(EMAIL, config['password'])
        for key, item in pending:
            message = EmailMessage()
            message['From'] = EMAIL
            message['To'] = EMAIL
            message['Message-ID'] = '<bi-identity-' + key + '@qq.com>'
            label = '告警' if item['state'] == 'firing' else '恢复'
            message['Subject'] = '【BI 隔离验收】身份服务' + label + '：' + item['code']
            message.set_content('环境：BI 隔离测试，未发布正式经营数据。\n事件：' + item['code'] +
                                '\n状态：' + label + '\nUTC时间：' + time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(item['at'])) +
                                '\n带 drill 前缀的事件来自临时演练对象，不表示实际登录服务中断。\nStable Cloud 未参与本次演练。')
            refused = mail.send_message(message)
            if refused:
                raise RuntimeError('SMTP recipient rejected')
            delivered['sent'].append(key)
            delivered['last_ack_at'] = time.time()
            atomic(ledger, delivered)


def table_hashes(container, database):
    tables = query("SELECT schemaname||'.'||tablename FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema') ORDER BY 1", container, database).splitlines()
    parts = []
    for name in tables:
        if not re.fullmatch(r'[a-z_][a-z_0-9]*\.[a-z_][a-z_0-9]*', name):
            raise ValueError('Unexpected identifier')
        schema, table = name.split('.')
        parts.append("SELECT '"+name+"',count(*),encode(sha256(convert_to(coalesce(jsonb_agg(to_jsonb(t) ORDER BY to_jsonb(t)::text),'[]')::text,'UTF8')),'hex') FROM \""+schema+'"."'+table+'" t')
    return query(' UNION ALL '.join(parts), container, database)


def collect():
    checks = {}
    for kind in ['postgres', 'keycloak', 'api', 'sessions']:
        try:
            checks[kind+'_container_down'] = command(['docker', 'inspect', '-f', '{{.State.Running}}', 'bi-identity-isolated-'+kind+'-1']).strip() != b'true'
        except Exception:
            checks[kind+'_container_down'] = True
    try:
        checks['identity_database_down'] = query('SELECT 1', PG, 'bi_identity') != '1'
        checks['keycloak_database_down'] = query('SELECT 1', PG, 'keycloak') != '1'
    except Exception:
        checks['identity_database_down'] = True
    try:
        conf = (SOURCE/'secrets/redis.conf').read_text()
        secret = next(line.split(' ', 1)[1] for line in conf.splitlines() if line.startswith('requirepass '))
        output = command(['docker', 'exec', '-i', 'bi-identity-isolated-sessions-1', 'sh', '-c',
                          'read -r REDISCLI_AUTH; export REDISCLI_AUTH; redis-cli ping'], input=(secret+'\n').encode())
        checks['session_redis_down'] = output.strip() != b'PONG'
    except Exception:
        checks['session_redis_down'] = True
    try:
        with urllib.request.urlopen('https://192.0.2.14/identity/realms/bi-isolated/.well-known/openid-configuration', timeout=10) as response:
            discovery = json.load(response)
        checks['oidc_discovery_bad'] = discovery.get('issuer') != 'https://192.0.2.14/identity/realms/bi-isolated'
        with urllib.request.urlopen('https://192.0.2.14/identity/realms/bi-isolated/protocol/openid-connect/certs', timeout=10) as response:
            checks['oidc_keys_missing'] = not bool(json.load(response).get('keys'))
    except Exception:
        checks['oidc_discovery_bad'] = True
    try:
        urllib.request.urlopen('https://192.0.2.14/auth/session', timeout=10)
        checks['anonymous_session_boundary_bad'] = True
    except urllib.error.HTTPError as exc:
        checks['anonymous_session_boundary_bad'] = exc.code != 401
    except Exception:
        checks['anonymous_session_boundary_bad'] = True
    try:
        with socket.create_connection(('192.0.2.14', 443), timeout=5) as sock:
            with ssl.create_default_context().wrap_socket(sock, server_hostname='192.0.2.14') as tls:
                checks['identity_certificate_expiring'] = ssl.cert_time_to_seconds(tls.getpeercert()['notAfter'])-time.time() < 86400
    except Exception:
        checks['identity_certificate_expiring'] = True
    try:
        status = json.loads((ROOT/'backup-status.json').read_text()) if (ROOT/'backup-status.json').exists() else {}
    except (ValueError, OSError):
        status = {}
    checks['identity_backup_stale'] = backup_bad(status, time.time())
    disk = shutil.disk_usage('/opt')
    checks['identity_disk_low'] = disk.free/disk.total < .15
    return checks


def monitor():
    events = transition(ROOT, collect())
    try:
        notify(ROOT)
        atomic(ROOT/'delivery-status.json', {'ok': True, 'at': time.time()})
    except Exception as exc:
        atomic(ROOT/'delivery-status.json', {'ok': False, 'at': time.time(), 'error_type': type(exc).__name__})
        raise RuntimeError('Identity notification delivery failed; pending journal retained') from None
    print(json.dumps({'checks': json.loads((ROOT/'state.json').read_text())['checks'], 'transitions': len(events), 'test_only': True}))


def backup():
    started = time.time()
    previous = json.loads((ROOT/'backup-status.json').read_text()) if (ROOT/'backup-status.json').exists() else {}
    atomic(ROOT/'backup-status.json', {'status': 'running', 'started_at': started, 'verified_at': previous.get('verified_at', 0)})
    stamp = time.strftime('%Y%m%d_%H%M%S', time.gmtime())
    target = validate_restore('bi-identity-drill-'+stamp)
    kc = target+'-keycloak'
    dest = ROOT/'backups'
    dest.mkdir(exist_ok=True)
    archive = dest/(stamp+'.tar.enc')
    created = network_created = kc_created = False
    stage = 'snapshot'
    try:
        with tempfile.TemporaryDirectory(prefix='identity-backup-', dir=str(ROOT)) as tmp:
            work = Path(tmp)
            before = {db: table_hashes(PG, db) for db in ['keycloak', 'bi_identity']}
            for db in before:
                (work/(db+'.dump')).write_bytes(command(['docker', 'exec', PG, 'pg_dump', '-U', 'postgres', '-d', db, '-Fc', '-C']))
            roles = command(['docker', 'exec', PG, 'pg_dumpall', '-U', 'postgres', '--roles-only'])
            (work/'roles.sql').write_bytes(roles)
            if before != {db: table_hashes(PG, db) for db in before}:
                raise RuntimeError('Identity data changed during backup; retry required')
            shutil.copytree(str(SOURCE/'secrets'), str(work/'secrets'))
            for name in ['compose.yaml', 'compose.api.yaml', 'bindings.json']:
                shutil.copyfile(str(SOURCE/name), str(work/name))
            manifest = {'created_at': started, 'test_only': True, 'hashes': before,
                        'sessions_restored': False, 'pitr': False, 'offsite': False}
            atomic(work/'manifest.json', manifest)
            with tarfile.open(str(work/'bundle.tar'), 'w') as tar:
                for p in work.iterdir():
                    if p.name != 'bundle.tar':
                        tar.add(str(p), arcname=p.name)
            command(['openssl', 'enc', '-aes-256-cbc', '-pbkdf2', '-iter', '200000', '-salt', '-in', str(work/'bundle.tar'), '-out', str(archive), '-pass', 'file:'+str(KEY)])
            key = bytes.fromhex(KEY.read_text().strip())
            tag = hmac.new(key, archive.read_bytes(), hashlib.sha256).hexdigest()
            archive.with_suffix('.hmac').write_text(tag)
            verify_envelope(archive, key, tag)
            command(['openssl', 'enc', '-d', '-aes-256-cbc', '-pbkdf2', '-iter', '200000', '-in', str(archive), '-out', str(work/'decrypted.tar'), '-pass', 'file:'+str(KEY)])
            restored = work/'restored'
            restored.mkdir()
            with tarfile.open(str(work/'decrypted.tar')) as tar:
                for item in tar.getmembers():
                    if not (item.isfile() or item.isdir()) or Path(item.name).is_absolute() or '..' in Path(item.name).parts:
                        raise ValueError('Unsafe archive')
                tar.extractall(str(restored))
            for original in (work/'secrets').iterdir():
                if original.is_file():
                    assert hashlib.sha256(original.read_bytes()).digest() == hashlib.sha256((restored/'secrets'/original.name).read_bytes()).digest()
            stage = 'database_restore'
            command(['docker', 'network', 'create', '--internal', target])
            network_created = True
            command(['docker', 'run', '-d', '--name', target, '--network', target, '--memory', '384m', '--cpus', '0.5',
                     '--tmpfs', '/var/lib/postgresql/data:rw,size=256m', '-e', 'POSTGRES_HOST_AUTH_METHOD=trust', 'postgres:17-alpine'])
            created = True
            for _ in range(40):
                try:
                    query('SELECT 1', target, 'postgres')
                    break
                except subprocess.SubprocessError:
                    time.sleep(1)
            role_sql = (restored/'roles.sql').read_text().replace('CREATE ROLE postgres;', '')
            query(role_sql, target, 'postgres')
            for db in ['keycloak', 'bi_identity']:
                command(['docker', 'exec', '-i', target, 'pg_restore', '--exit-on-error', '-C', '-U', 'postgres', '-d', 'postgres'], input=(restored/(db+'.dump')).read_bytes())
                assert table_hashes(target, db) == before[db], 'Restored table fingerprint mismatch'
            # Verify the restored restricted role still cannot see tenant rows without context.
            assert query('SET SESSION AUTHORIZATION bi_api; SELECT count(*) FROM bi.brands;', target, 'bi_identity') == '0'
            assert query("SELECT count(*) FROM pg_roles WHERE rolname IN ('bi_api','bi_api_login','bi_identity','bi_identity_login','keycloak_app') AND (rolsuper OR rolbypassrls OR rolcreaterole)", target, 'bi_identity') == '0'
            assert query("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='bi' AND c.relkind='r' AND EXISTS(SELECT 1 FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attname='tenant_id') AND NOT(c.relrowsecurity AND c.relforcerowsecurity)", target, 'bi_identity') == '0'
            # Prove Keycloak can boot with restored DB/credentials, on an internal network only.
            stage = 'restored_keycloak_start'
            command(['docker', 'run', '-d', '--name', kc, '--network', target, '--memory', '896m', '--cpus', '1',
                     '--env-file', str(restored/'secrets/keycloak.env'), '-e', 'JAVA_OPTS_KC_HEAP=-Xms128m -Xmx512m',
                     '-e', 'JAVA_OPTS_APPEND=-XX:ActiveProcessorCount=2',
                     'quay.io/keycloak/keycloak:26.7.5', 'start', '--http-enabled=true', '--http-relative-path=/identity',
                     '--hostname=https://192.0.2.14/identity', '--db=postgres', '--db-url=jdbc:postgresql://'+target+':5432/keycloak',
                     '--db-username=keycloak_app', '--cache=local', '--proxy-headers=xforwarded',
                     '--http-pool-max-threads=24', '--db-pool-initial-size=2', '--db-pool-min-size=2', '--db-pool-max-size=8'])
            kc_created = True
            ip = command(['docker', 'inspect', '-f', '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}', kc]).decode().strip()
            ready = False
            last_probe = 'not_started'
            for _ in range(240):
                try:
                    with urllib.request.urlopen('http://'+ip+':8080/identity/realms/bi-isolated/.well-known/openid-configuration', timeout=2) as response:
                        ready = json.load(response)['issuer'] == 'https://192.0.2.14/identity/realms/bi-isolated'
                    if ready:
                        break
                except Exception as exc:
                    last_probe = 'HTTP_'+str(exc.code) if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
                    time.sleep(1)
            if not ready:
                info = json.loads(command(['docker', 'inspect', kc]))[0]
                log = subprocess.run(['docker', 'logs', kc], stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode(errors='replace')
                for line in (restored/'secrets/keycloak.env').read_text().splitlines():
                    if '=' in line:
                        log = log.replace(line.split('=', 1)[1], '[REDACTED]')
                atomic(ROOT/'restore-diagnostic.json', {'probe': last_probe, 'running': info['State']['Running'],
                       'oom': info['State']['OOMKilled'], 'exit_code': info['State']['ExitCode'],
                       'errors': [line for line in log.splitlines() if 'ERROR' in line or 'WARN' in line][-10:]})
            assert ready, 'Restored Keycloak did not become ready'
            for name in [target, kc]:
                info = json.loads(command(['docker', 'inspect', name]))[0]
                assert not info['HostConfig']['PortBindings']
                assert list(info['NetworkSettings']['Networks']) == [target]
            atomic(ROOT/'backup-status.json', {'status': 'verified', 'verified_at': time.time(), 'started_at': started,
                   'duration_seconds': round(time.time()-started, 2), 'archive': archive.name,
                   'table_count': sum(len(v.splitlines()) for v in before.values()), 'databases': ['keycloak', 'bi_identity'],
                   'all_table_hashes_equal': True, 'rls_verified': True, 'restored_keycloak_ready': True,
                   'encrypted': True, 'ciphertext_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
                   'redis_sessions_backed_up': False, 'offsite': False, 'pitr': False, 'test_only': True})
            print((ROOT/'backup-status.json').read_text())
    except Exception as exc:
        atomic(ROOT/'backup-status.json', {'status': 'failed', 'at': time.time(), 'error_type': type(exc).__name__, 'stage': stage})
        raise
    finally:
        if kc_created:
            command(['docker', 'rm', '-f', kc])
        if created:
            command(['docker', 'rm', '-f', target])
        if network_created:
            command(['docker', 'network', 'rm', target])


def drill():
    """Real stop/start of a disposable canary only; live identity services stay up."""
    target = validate_restore('bi-identity-drill-'+time.strftime('%Y%m%d_%H%M%S', time.gmtime()))
    root = ROOT/('alert-'+target)
    command(['docker', 'run', '-d', '--name', target, '--network', 'none', '--memory', '64m', '--entrypoint', 'sh', 'postgres:17-alpine', '-c', 'sleep 300'])
    try:
        def down():
            return command(['docker', 'inspect', '-f', '{{.State.Running}}', target]).strip() != b'true'
        transition(root, {'drill_identity_canary_down': down()})
        command(['docker', 'stop', '-t', '1', target])
        assert down()
        transition(root, {'drill_identity_canary_down': down()})
        notify(root)
        assert not transition(root, {'drill_identity_canary_down': down()})
        notify(root)
        command(['docker', 'start', target])
        assert not down()
        transition(root, {'drill_identity_canary_down': down()})
        notify(root)
        state = json.loads((root/'state.json').read_text())
        sent = json.loads((root/'mail.json').read_text())
        assert not state['active'] and [v['state'] for v in state['journal']] == ['firing', 'resolved']
        assert len(sent['sent']) == 2
        atomic(ROOT/'alert-acceptance.json', {'at': time.time(), 'real_disposable_stop_start': True,
               'persisted_events': 2, 'smtp_accepted_messages': 2, 'deduplicated': True,
               'recovered': True, 'recipient': EMAIL, 'human_receipt': 'PENDING_USER', 'live_service_interrupted': False})
        print((ROOT/'alert-acceptance.json').read_text())
    finally:
        command(['docker', 'rm', '-f', target])


if __name__ == '__main__':
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        {'backup': backup, 'monitor': monitor, 'drill': drill}[sys.argv[1]]()
    except Exception as exc:
        print('IDENTITY_OPS_FAILED: '+type(exc).__name__)
        raise SystemExit(1)
