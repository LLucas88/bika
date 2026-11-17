import hashlib
import json
import os
import subprocess
import sys
import time

from celery import Celery
import psycopg
from redis import Redis

from p3_fixture import sync_case as _sync_case, run_for, facts
from core.pipelines.sync import execute_run
sync_case = _sync_case


def test_actual_source_connection_failure_backoff_and_retry(sync_case):
    c = sync_case
    registry = json.load(open(c['registry']))
    key = 'pg' if c['dsn'] and registry['endpoints']['pg']['relations'].get(c['relation']) else 'mysql'
    original = json.dumps(registry)
    endpoint = registry['endpoints'][key]
    endpoint['port'] = 1
    with open(c['registry'],'w') as f:
        json.dump(registry,f)
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        old = db.execute('SELECT approved_config_hash FROM bi_platform.source_connections WHERE id=%s',(c['connection'],)).fetchone()[0]
        approved = hashlib.sha256(json.dumps(endpoint,sort_keys=True).encode()).hexdigest()+':'+old.split(':')[1]
        db.execute('UPDATE bi_platform.source_connections SET approved_config_hash=%s WHERE id=%s',(approved,c['connection']))
    run = run_for(c)
    try:
        assert execute_run(run,c['dsn'],c['registry'])=='failed'
        assert facts(c)==[]
        with psycopg.connect(os.environ['ADMIN_DSN']) as db:
            assert db.execute('SELECT status,attempt,available_at>now(),error_code FROM bi.sync_runs WHERE id=%s',(run,)).fetchone()==('queued',1,True,'SOURCE_CONNECTION_OR_QUERY_FAILED')
        assert execute_run(run,c['dsn'],c['registry'])=='ignored'
    finally:
        with open(c['registry'],'w') as f:
            f.write(original)
        with psycopg.connect(os.environ['ADMIN_DSN']) as db:
            db.execute('UPDATE bi_platform.source_connections SET approved_config_hash=%s WHERE id=%s',(old,c['connection']))
            db.execute('UPDATE bi.sync_runs SET available_at=now() WHERE id=%s',(run,))
    assert execute_run(run,c['dsn'],c['registry'])=='succeeded'
    assert len(facts(c))==2


def test_real_celery_worker_consumes_recovered_durable_job(sync_case):
    from core.pipelines.scheduler import tick
    c = sync_case
    broker = 'redis://redis:6379/6'
    Redis.from_url(broker).flushdb()  # Dedicated test broker DB, not session/application DB.
    scheduler = f"postgresql://bi_scheduler_login:scheduler-test-only@{os.environ['TEST_DATABASE_HOST']}/bi_v3_test"
    tick(scheduler,'redis://127.0.0.1:1/0')
    environment = os.environ | {'DATABASE_URL':c['dsn'],'REDIS_URL':broker,'SERVICE_NAME':'sync-worker',
                               'SOURCE_REGISTRY_PATH':c['registry'],'EXPECTED_DB_LOGIN':'bi_sync_worker_login'}
    process = subprocess.Popen([sys.executable,'-m','celery','-A','core.pipelines.celery_app','worker',
        '--pool=solo','--concurrency=1','--queues=sync','--without-gossip','--without-mingle','--loglevel=ERROR'],
        env=environment,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        tick(scheduler,broker)
        with psycopg.connect(os.environ['ADMIN_DSN']) as db:
            run = db.execute('SELECT id FROM bi.sync_runs WHERE pipeline_id=%s',(c['pipeline'],)).fetchone()[0]
        sender = Celery('test-redelivery',broker=broker)
        for _ in range(2):
            sender.send_task('sync.execute',args=[str(run)],queue='sync')
        sender.close()
        deadline = time.monotonic()+20
        while time.monotonic()<deadline:
            with psycopg.connect(os.environ['ADMIN_DSN']) as db:
                status = db.execute('SELECT status FROM bi.sync_runs WHERE id=%s',(run,)).fetchone()[0]
            if status=='succeeded':
                break
            time.sleep(.2)
        assert status=='succeeded'
        assert len(facts(c))==2
    finally:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
