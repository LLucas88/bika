import os

import psycopg

from p3_fixture import sync_case as _sync_case
sync_case = _sync_case


def test_scheduler_persists_unique_jobs_before_broker_delivery(sync_case):
    from core.pipelines.scheduler import tick
    c = sync_case
    dsn = f"postgresql://bi_scheduler_login:scheduler-test-only@{os.environ['TEST_DATABASE_HOST']}/bi_v3_test"
    # Real unreachable broker, not a mock: PostgreSQL must still retain queued work.
    tick(dsn, 'redis://127.0.0.1:1/0')
    tick(dsn, 'redis://127.0.0.1:1/0')
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        assert db.execute('SELECT status,count(*) FROM bi.sync_runs WHERE pipeline_id=%s GROUP BY status',(c['pipeline'],)).fetchall()==[('queued',1)]
        assert db.execute('SELECT next_run_at>now() FROM bi.sync_pipelines WHERE id=%s',(c['pipeline'],)).fetchone()==(True,)
