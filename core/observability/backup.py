"""Local test-only logical backup drill. Never grants backup powers to the exporter."""
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
from time import time
from uuid import uuid4

from psycopg.conninfo import conninfo_to_dict

from core.observability.restore import verify_restored


def read_state(path):
    with Path(path).open('rb') as file:
        raw = file.read(8193)
    if len(raw) > 8192:
        raise ValueError('oversize state')
    state = json.loads(raw)
    if state.get('version') != 1 or state.get('scope') != 'local_restore_drill':
        raise ValueError('invalid state schema')
    if state.get('status') not in ('running', 'failed', 'verified'):
        raise ValueError('invalid status')
    for field in ('attempt_at', 'last_verified_at'):
        stamp = state.get(field)
        if stamp is None and field == 'last_verified_at' and state['status'] != 'verified':
            continue
        if type(stamp) not in (int, float) or not math.isfinite(stamp) or not 0 < stamp <= time():
            raise ValueError('invalid timestamp')
    if state['status'] == 'verified' and (
        state.get('stage') != 'complete' or state['last_verified_at'] < state['attempt_at']
    ):
        raise ValueError('unverified evidence')
    return state


def write_state(path, state):
    temporary = path.with_name(path.name + '.' + uuid4().hex + '.tmp')
    try:
        with temporary.open('x', encoding='utf-8') as file:
            json.dump(state, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def run_drill(dsn, state_path):
    connection = conninfo_to_dict(dsn)
    if connection.get('dbname') != 'bi_v3_test':
        raise ValueError('Only disposable bi_v3_test is allowed')
    # Explicit allowlist: no arbitrary libpq options or command-line credentials.
    env = {k: v for k, v in os.environ.items() if not k.startswith('PG')}
    for key in ('host', 'port', 'user', 'password', 'dbname', 'sslmode', 'sslrootcert'):
        if key in connection:
            env['PGDATABASE' if key == 'dbname' else 'PG' + key.upper()] = connection[key]
    env['PGCONNECT_TIMEOUT'] = '3'
    path = Path(state_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_suffix('.lock')
    # Concurrent or crash-left lock fails closed; operators inspect before removing it.
    with lock.open('x', encoding='utf-8') as file:
        file.write(str(os.getpid()))
    restored = 'bi_p6_restore_' + uuid4().hex
    created = False
    state = dict(version=1, scope='local_restore_drill', status='running', stage='dump', attempt_at=time())

    def run(*args, database=None):
        subprocess.run(args, env=env | ({'PGDATABASE': database} if database else {}),
                       check=True, capture_output=True, timeout=120)

    try:
        if path.exists():
            previous = read_state(path)
            if previous.get('last_verified_at'):
                state['last_verified_at'] = previous['last_verified_at']
        write_state(path, state)
        with tempfile.TemporaryDirectory(prefix='bi-p6-backup-') as directory:
            archive = str(Path(directory) / 'database.dump')
            run('pg_dump', '--no-password', '-Fc', '-f', archive)
            state['stage'] = 'restore'
            write_state(path, state)
            run('createdb', '--no-password', restored)
            created = True
            run('pg_restore', '--no-password', '--exit-on-error', '-d', restored, archive)
            state['stage'] = 'verify'
            write_state(path, state)
            result = verify_restored(dsn, restored)
            # A restore target must also be cleaned successfully before reporting completion.
            run('dropdb', '--no-password', restored)
            created = False
            state.update(result, status='verified', stage='complete', last_verified_at=time())
            write_state(path, state)
            return True
    except Exception:
        state.update(status='failed')
        write_state(path, state)
        return False
    finally:
        if created:
            try:
                run('dropdb', '--no-password', restored)
            except Exception:
                state.update(status='failed', stage='cleanup')
                write_state(path, state)
        lock.unlink(missing_ok=True)
