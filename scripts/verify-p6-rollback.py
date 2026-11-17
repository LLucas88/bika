"""Compatibility gate against an isolated database migrated by the current image.

PASS requires health/RLS plus real browser, writes, sync and export compatibility;
it does not prove production cutover.
No database endpoint can be supplied; the database is always newly created.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

import yaml

ROOT = Path(__file__).resolve().parents[1]
PROBE = """
from core.health import check_database, engine
from sqlalchemy import text
check_database()
with engine().begin() as db:
    assert db.scalar(text('SELECT count(*) FROM bi.tenants')) == 0
    for t in ['10000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000002']:
        db.execute(text("SELECT set_config('app.tenant_id',:t,true)"), {'t':t})
        assert [str(x) for x in db.execute(text('SELECT id FROM bi.tenants')).scalars()] == [t]
with engine().begin() as db:
    assert db.scalar(text('SELECT count(*) FROM bi.tenants')) == 0
print('HEALTH_AND_RLS_COMPATIBLE')
"""


def validate_evidence(current, previous, code, before, after):
    if not current or not previous or current == previous:
        raise RuntimeError('DISTINCT_ARTIFACTS_REQUIRED')
    if code or not before or before != after:
        raise RuntimeError('ROLLBACK_COMPATIBILITY_BLOCKED')


def main():
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser()
    parser.add_argument('--current-image', required=True)
    parser.add_argument('--previous-image', required=True)
    parser.add_argument('--report', required=True)
    parser.add_argument('--web-image', required=True)
    parser.add_argument('--test-image', required=True)
    args = parser.parse_args()
    # Clear stale PASS evidence even if image resolution or setup subsequently fails.
    Path(args.report).write_text(json.dumps({'status': 'BLOCKED', 'reason': 'NOT_VERIFIED'}))

    def run(argv, check=True):
        if argv[0] == sys.executable:
            return subprocess.run(argv, cwd=ROOT, timeout=1200)
        result = subprocess.run(argv, cwd=ROOT, text=True, encoding="utf-8", errors="replace", capture_output=True, timeout=1200 if argv[0] == sys.executable else 240)
        if check and result.returncode:
            raise RuntimeError('Isolated rollback step failed, exit ' + str(result.returncode))
        return result

    ids = [run(['docker', 'image', 'inspect', image, '--format', '{{.Id}}']).stdout.strip()
           for image in (args.current_image, args.previous_image)]
    validate_evidence(*ids, 0, 'not-started', 'not-started')
    project = 'bi-p6-rollback-' + uuid4().hex[:12]
    with tempfile.TemporaryDirectory(prefix=project) as temporary:
        config = yaml.safe_load((ROOT / 'compose.test.yaml').read_text())
        config['services'].pop('redis')
        service = config['services']['tests']
        service.pop('build')
        service['image'] = ids[0]
        service['depends_on'].pop('redis')
        service['environment'].update(DATABASE_URL='postgresql+psycopg://bi_api_login:api-test-only@postgres/bi_v3_test', EXPECTED_DB_LOGIN='bi_api_login')
        path = Path(temporary) / 'compose.yaml'
        path.write_text(yaml.safe_dump(config))
        command = ['docker', 'compose', '-p', project, '-f', str(path)]

        def sql(query):
            return run(command + ['exec', '-T', 'postgres', 'psql', '-U', 'postgres', '-d', 'bi_v3_test', '-At', '-v', 'ON_ERROR_STOP=1', '-c', query]).stdout.strip()

        try:
            run(command + ['run', '--rm', 'tests', 'python', 'scripts/migrate.py'])
            sql("INSERT INTO bi.tenants(id,slug,display_name) VALUES ('10000000-0000-0000-0000-000000000001','rollback-a','Synthetic A'),('10000000-0000-0000-0000-000000000002','rollback-b','Synthetic B')")
            before = sql('SELECT version_num FROM alembic_version')
            run(command + ['run', '--rm', 'tests', 'python', '-c', PROBE])
            service['image'] = ids[1]
            path.write_text(yaml.safe_dump(config))
            result = run(command + ['run', '--rm', 'tests', 'python', '-c', PROBE], check=False)
            after = sql('SELECT version_num FROM alembic_version')
            probe_code = result.returncode or (0 if 'HEALTH_AND_RLS_COMPATIBLE' in result.stdout else 1)
            passed = probe_code == 0 and before == after
            behavior = None
            if passed:
                run(command + ['down', '-v', '--remove-orphans'])
                behavior_path = str(Path(args.report).with_suffix('.behavior.json'))
                result_behavior = run([sys.executable, 'scripts/verify-p6-browser.py', '--python-image', ids[0],
                    '--previous-image', ids[1], '--web-image', args.web_image, '--test-image', args.test_image,
                    '--report', behavior_path], check=False)
                if Path(behavior_path).exists():
                    behavior = json.loads(Path(behavior_path).read_text())
                passed = result_behavior.returncode == 0 and bool(behavior) and behavior['status'] == 'PASS'
                if not passed:
                    probe_code = 1
            report = {'current_image_id': ids[0], 'previous_image_id': ids[1], 'schema_before': before, 'schema_after': after,
                      'status': 'PASS' if passed else 'BLOCKED', 'scope': 'health/RLS plus real OIDC, writes, PG/MySQL sync, browser and CSV/XLSX export; not production cutover',
                      'behavior': behavior,
                      'reason': 'MIGRATION_NOT_READY' if 'MIGRATION_NOT_READY' in result.stderr else ('COMPATIBLE' if passed else 'PROBE_FAILED')}
            Path(args.report).write_text(json.dumps(report, indent=2))
            print(json.dumps(report), flush=True)
            validate_evidence(*ids, probe_code, before, after)
        finally:
            run(command + ['down', '-v', '--remove-orphans'])


if __name__ == '__main__':
    main()
