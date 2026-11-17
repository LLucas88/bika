"""Real PG transactional tests; generated workbook revisions are labeled fault fixtures."""
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import psycopg
import pytest

import crm_parser
import worker
from test_crm_parser import workbook

pytestmark = pytest.mark.integration


@pytest.fixture
def fixture(tmp_path):
    if not os.getenv('V4_WORKER_TEST_ADMIN'):
        pytest.skip('requires isolated real PG worker test database')
    admin = os.environ['V4_WORKER_TEST_ADMIN']
    collector, tenant = uuid.uuid4(),uuid.uuid4()
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT current_database()').fetchone()[0] == 'bi_v4_worker_tests'
        db.execute("INSERT INTO ingest.collectors VALUES(%s,%s,'crm_brand_day',%s,true,true)",
                   (collector,tenant,uuid.uuid4().hex*2))
        db.execute("INSERT INTO ingest.crm_routes(collector_id,tenant_id,brand_id,brand_name,crm_brand_id) VALUES(%s,%s,'999991','Test fixture','999992')",(collector,tenant))
    def add(day=13, rows=None, captured=None):
        data=workbook(rows)
        name=uuid.uuid4().hex+'.xlsx'
        (tmp_path/name).write_bytes(data)
        with psycopg.connect(admin) as db:
            return db.execute('''INSERT INTO ingest.batches(collector_id,tenant_id,feed,test_only,client_key,digest,private_name,size_bytes,captured_at)
                               VALUES(%s,%s,'crm_brand_day',true,%s,%s,%s,%s,%s) RETURNING id''',
                              (collector,tenant,uuid.uuid4().hex*2,hashlib.sha256(data).hexdigest(),name,len(data),
                               captured or datetime(2026,10,day,tzinfo=timezone.utc))).fetchone()[0]
    yield admin,collector,tenant,tmp_path,add
    with psycopg.connect(admin) as db:
        db.execute('DELETE FROM ingest.worker_audit WHERE tenant_id=%s',(tenant,))
        db.execute('DELETE FROM ingest.crm_current WHERE tenant_id=%s',(tenant,))
        db.execute('DELETE FROM ingest.crm_history WHERE tenant_id=%s',(tenant,))
        db.execute('DELETE FROM ingest.crm_routes WHERE tenant_id=%s',(tenant,))
        db.execute('DELETE FROM ingest.batches WHERE tenant_id=%s',(tenant,))
        db.execute('DELETE FROM ingest.collectors WHERE tenant_id=%s',(tenant,))


def row(day='20261012', value='12.34'):
    return [day,'999991','Test fixture',value]+['1']*21


def test_reviewed_replay_keeps_validation_and_audit(fixture):
    from worker_admin import replay
    admin,collector,tenant,root,add=fixture
    batch=add(rows=[row(value='-')])
    assert worker.process(worker.claim(),root)=='quarantined'
    with psycopg.connect(admin) as db:
        with pytest.raises(ValueError):
            replay(db,batch,'')
        replay(db,batch,'Synthetic replay verifies validation remains enforced')
    assert worker.process(worker.claim(),root)=='quarantined'
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT count(*) FROM ingest.worker_audit WHERE tenant_id=%s',(tenant,)).fetchone()[0]==1
        assert db.execute('SELECT count(*) FROM ingest.crm_current WHERE tenant_id=%s',(tenant,)).fetchone()[0]==0


def test_revision_up_down_missing_and_history(fixture):
    admin,_,_,root,add=fixture
    add(rows=[row('20261011'),row()])
    assert worker.process(worker.claim(),root)=='succeeded'
    add(14,[row(value='30')])
    assert worker.process(worker.claim(),root)=='succeeded'
    add(15,[row(value='8')])
    assert worker.process(worker.claim(),root)=='succeeded'
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT count(*) FROM ingest.crm_current').fetchone()[0]==2
        assert db.execute("SELECT metrics->>'净G' FROM ingest.crm_current WHERE day='2026-10-12'").fetchone()[0]=='8'
        assert db.execute('SELECT count(*) FROM ingest.crm_history').fetchone()[0]==4


def test_old_same_version_conflict_and_same_content(fixture):
    admin,_,_,root,add=fixture
    add(15)
    assert worker.process(worker.claim(),root)=='succeeded'
    add(14,[row(value='100')])
    assert worker.process(worker.claim(),root)=='quarantined'
    add(15,[row(value='100')])
    assert worker.process(worker.claim(),root)=='quarantined'
    add(15)
    assert worker.process(worker.claim(),root)=='succeeded'
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT count(*) FROM ingest.crm_current').fetchone()[0]==1
        assert db.execute("SELECT count(*) FROM ingest.batches WHERE status='quarantined'").fetchone()[0]==2


@pytest.mark.parametrize('future_capture', [False, True])
def test_clock_and_business_date_anomalies(fixture, future_capture):
    admin,_,_,root,add=fixture
    if future_capture:
        add(captured=datetime.now(timezone.utc)+timedelta(days=1))
        code='future_capture'
    else:
        add(rows=[row('20261014')])
        code='day_after_capture'
    assert worker.process(worker.claim(),root)=='quarantined'
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT error_code FROM ingest.batches').fetchone()[0]==code
        assert db.execute('SELECT count(*) FROM ingest.crm_current').fetchone()[0]==0


def test_claim_concurrent_recovery_and_fencing(fixture):
    admin,_,_,root,add=fixture
    batch=add()
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs=list(pool.map(lambda _:worker.claim(),range(2)))
    assert sum(j is not None for j in jobs)==1
    old=next(j for j in jobs if j)
    with psycopg.connect(admin) as db:
        db.execute("UPDATE ingest.batches SET lease_until=now()-interval '1 second' WHERE id=%s",(batch,))
    new=worker.claim()
    assert new['claim_id']!=old['claim_id'] and new['attempts']==2
    assert worker.process(old,root)=='lost_lease'
    assert worker.process(new,root)=='succeeded'
    assert worker.claim() is None


def test_atomic_rollback_and_retry(fixture):
    admin,_,_,root,add=fixture
    add()
    job=worker.claim()
    rows=crm_parser.parse((root/job['private_name']).read_bytes(),'999991','Test fixture')
    def crash():
        raise RuntimeError('synthetic crash before commit')
    with pytest.raises(RuntimeError):
        worker.apply(job,rows,before_commit=crash)
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT count(*) FROM ingest.crm_history').fetchone()[0]==0
        assert db.execute('SELECT count(*) FROM ingest.crm_current').fetchone()[0]==0
        assert db.execute('SELECT last_capture FROM ingest.crm_routes').fetchone()[0] is None
        assert db.execute('SELECT status FROM ingest.batches').fetchone()[0]=='processing'
    assert worker.process(job,root)=='succeeded'


def test_bad_brand_and_missing_value_whole_batch(fixture):
    admin,_,_,root,add=fixture
    bad=row()
    bad[1]='111'
    add(rows=[row('20261011'),bad])
    assert worker.process(worker.claim(),root)=='quarantined'
    bad=row()
    bad[8]='-'
    add(14,[row('20261011'),bad])
    assert worker.process(worker.claim(),root)=='quarantined'
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT count(*) FROM ingest.crm_current').fetchone()[0]==0


def test_missing_file_retry_limit_and_corruption(fixture):
    admin,_,_,root,add=fixture
    batch=add()
    first=worker.claim()
    (root/first['private_name']).unlink()
    for n in range(3):
        job=first if n==0 else worker.claim()
        assert worker.process(job,root)=='retry_or_failed'
        with psycopg.connect(admin) as db:
            db.execute("UPDATE ingest.batches SET next_attempt_at=now() WHERE id=%s",(batch,))
    assert worker.claim() is None
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT status FROM ingest.batches WHERE id=%s',(batch,)).fetchone()[0]=='failed'
    add(14)
    job=worker.claim()
    (root/job['private_name']).write_bytes(b'corrupt')
    assert worker.process(job,root)=='quarantined'


def test_rls_force_and_no_production_or_route_write(fixture):
    admin,_,tenant,root,add=fixture
    add()
    worker.process(worker.claim(),root)
    with worker.connect() as db:
        assert db.execute('SELECT count(*) AS n FROM ingest.crm_current').fetchone()['n']==0
        db.execute("SELECT set_config('app.tenant_id',%s,true)",(str(uuid.uuid4()),))
        assert db.execute('SELECT count(*) AS n FROM ingest.crm_current').fetchone()['n']==0
        db.execute("SELECT set_config('app.tenant_id',%s,true)",(str(tenant),))
        assert db.execute('SELECT count(*) AS n FROM ingest.crm_current').fetchone()['n']==1
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("UPDATE ingest.crm_routes SET brand_id='forged'")
    with psycopg.connect(admin) as db:
        assert db.execute("SELECT bool_and(relrowsecurity AND relforcerowsecurity) FROM pg_class WHERE relnamespace='ingest'::regnamespace AND relkind='r'").fetchone()[0]
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute('UPDATE ingest.crm_current SET test_only=false')


def test_parallel_versions_cannot_regress(fixture):
    admin,_,_,root,add=fixture
    add(13,[row(value='100')])
    add(14,[row(value='1')])
    jobs=[worker.claim(),worker.claim()]
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda j:worker.process(j,root),reversed(jobs)))
    with psycopg.connect(admin) as db:
        assert json.loads(db.execute('SELECT metrics::text FROM ingest.crm_current').fetchone()[0])['净G']==1


def test_real_process_kill_rolls_back_and_lease_recovers(fixture):
    admin,_,_,root,add=fixture
    batch=add()
    marker=root/'inside_transaction'
    script='''import sys,time
from pathlib import Path
import worker,crm_parser
job=worker.claim()
rows=crm_parser.parse((Path(sys.argv[1])/job['private_name']).read_bytes(),'999991','Test fixture')
def hold():
 Path(sys.argv[2]).write_text('uncommitted')
 time.sleep(120)
worker.apply(job,rows,before_commit=hold)
'''
    child=subprocess.Popen([sys.executable,'-c',script,str(root),str(marker)])
    try:
        deadline=time.monotonic()+15
        while not marker.exists() and time.monotonic()<deadline:
            time.sleep(.05)
        assert marker.exists()
        child.kill()
        child.wait(timeout=5)
        with psycopg.connect(admin) as db:
            assert db.execute('SELECT count(*) FROM ingest.crm_current').fetchone()[0]==0
            assert db.execute('SELECT count(*) FROM ingest.crm_history').fetchone()[0]==0
            assert db.execute('SELECT last_capture FROM ingest.crm_routes').fetchone()[0] is None
            # Advance the lease for a bounded test; production lease is 120 seconds.
            db.execute("UPDATE ingest.batches SET lease_until=now()-interval '1s' WHERE id=%s",(batch,))
        assert worker.process(worker.claim(),root)=='succeeded'
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)


def test_unmapped_conflicting_route_and_lease_exhaustion(fixture):
    admin,collector,tenant,root,add=fixture
    with psycopg.connect(admin) as db:
        with pytest.raises(psycopg.errors.UniqueViolation):
            other_collector, other_tenant = uuid.uuid4(), uuid.uuid4()
            db.execute("INSERT INTO ingest.collectors VALUES(%s,%s,'crm_brand_day',%s,true,true)",
                       (other_collector,other_tenant,uuid.uuid4().hex*2))
            db.execute("INSERT INTO ingest.crm_routes(collector_id,tenant_id,brand_id,brand_name,crm_brand_id) VALUES(%s,%s,'999991','Test fixture','999992')",(other_collector,other_tenant))
    add()
    with psycopg.connect(admin) as db:
        db.execute('DELETE FROM ingest.crm_routes WHERE collector_id=%s',(collector,))
    assert worker.process(worker.claim(),root)=='quarantined'
    batch=add(14)
    job=worker.claim()
    assert job
    with psycopg.connect(admin) as db:
        db.execute("UPDATE ingest.batches SET attempts=3,lease_until=now()-interval '1s' WHERE id=%s",(batch,))
    assert worker.claim() is None
    with psycopg.connect(admin) as db:
        assert db.execute('SELECT status FROM ingest.batches WHERE id=%s',(batch,)).fetchone()[0]=='failed'
