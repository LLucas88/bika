from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import time

import psycopg
import pytest

from p3_fixture import sync_case as _sync_case, run_for, facts
from core.pipelines.sync import execute_run
sync_case = _sync_case


def test_quarantine_rolls_back_entire_publication_and_can_replay_after_mapping_repair(sync_case):
    c = sync_case
    with c['source'].cursor() as cur:
        cur.execute(f"UPDATE {c['relation']} SET store_key='UNKNOWN' WHERE id=2")
    run = run_for(c)
    assert execute_run(run,c['dsn'],c['registry'])=='failed'
    assert facts(c)==[]
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        assert db.execute('SELECT 1 FROM bi.sync_checkpoints WHERE pipeline_id=%s',(c['pipeline'],)).fetchone() is None
        assert db.execute('SELECT quarantined_rows FROM bi.sync_runs WHERE id=%s',(run,)).fetchone()==(1,)
        db.execute('''INSERT INTO bi.source_store_mappings(tenant_id,data_source_id,external_org_key,external_store_key,brand_id,store_id)
          VALUES(%s,%s,'A','UNKNOWN',%s,%s)''',(c['tenant'],c['source_id'],c['brand'],c['store']))
    assert execute_run(run_for(c),c['dsn'],c['registry'])=='succeeded'
    assert len(facts(c))==2


@pytest.mark.parametrize('point',['BEFORE','AFTER'])
def test_kill_worker_around_checkpoint_keeps_facts_and_checkpoint_atomic(sync_case,point):
    c = sync_case
    run = run_for(c)
    name = 'p3_pause_'+c['pipeline'].hex
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        db.execute(f'''CREATE FUNCTION bi.{name}() RETURNS trigger LANGUAGE plpgsql AS $$
          BEGIN PERFORM pg_sleep(12); RETURN NEW; END $$''')
        db.execute(f'''CREATE TRIGGER {name} {point} INSERT ON bi.sync_checkpoints
          FOR EACH ROW WHEN(NEW.pipeline_id='{c['pipeline']}') EXECUTE FUNCTION bi.{name}()''')
    process = subprocess.Popen([sys.executable,'-c',
        'import sys; from core.pipelines.sync import execute_run; execute_run(*sys.argv[1:])',str(run),c['dsn'],c['registry']],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic()+15
        sleeping = False
        while time.monotonic()<deadline:
            with psycopg.connect(os.environ['ADMIN_DSN']) as db:
                sleeping = bool(db.execute("SELECT 1 FROM pg_stat_activity WHERE usename='bi_sync_worker_login' AND wait_event='PgSleep'").fetchone())
            if sleeping:
                break
            time.sleep(.1)
        assert sleeping, 'Worker did not reach real checkpoint transaction barrier'
        process.kill()
        process.wait(timeout=5)
        # Server notices the terminated client when its trigger returns; no fake
        # exception substitutes for killing the actual worker process.
        time.sleep(13)
        assert facts(c)==[]
        with psycopg.connect(os.environ['ADMIN_DSN']) as db:
            assert db.execute('SELECT 1 FROM bi.sync_checkpoints WHERE pipeline_id=%s',(c['pipeline'],)).fetchone() is None
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        with psycopg.connect(os.environ['ADMIN_DSN']) as db:
            db.execute(f'DROP TRIGGER {name} ON bi.sync_checkpoints')
            db.execute(f'DROP FUNCTION bi.{name}()')
            # Advance only the disposable lease clock instead of waiting 120s.
            db.execute("UPDATE bi.sync_runs SET lease_until=now()-interval '1 second' WHERE id=%s",(run,))
    assert execute_run(run,c['dsn'],c['registry'])=='succeeded'
    assert len(facts(c))==2


def test_duplicate_delivery_and_distinct_runs_cannot_publish_concurrently(sync_case):
    c = sync_case
    runs = [run_for(c),run_for(c)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda run: execute_run(run,c['dsn'],c['registry']),runs*2))
    assert 'succeeded' in results
    assert set(results)<={'succeeded','busy','ignored'}
    for run in runs:
        assert execute_run(run,c['dsn'],c['registry']) in ('succeeded','ignored')
    assert len(facts(c))==2


def test_kill_after_commit_does_not_republish(sync_case,tmp_path):
    c = sync_case
    run = run_for(c)
    signal = tmp_path/'committed'
    process = subprocess.Popen([sys.executable,'-c',
      'import sys,time; from pathlib import Path; from core.pipelines.sync import execute_run; '
      'assert execute_run(*sys.argv[1:4])=="succeeded"; Path(sys.argv[4]).write_text("committed"); time.sleep(60)',
      str(run),c['dsn'],c['registry'],str(signal)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        deadline=time.monotonic()+15
        while not Path(signal).exists() and time.monotonic()<deadline:
            time.sleep(.1)
        assert signal.exists()
    finally:
        process.kill()
        process.wait(timeout=5)
    assert execute_run(run,c['dsn'],c['registry'])=='ignored'
    assert len(facts(c))==2
