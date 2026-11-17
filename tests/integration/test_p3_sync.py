from decimal import Decimal
import os

import psycopg

from p3_fixture import sync_case as _sync_case, run_for, facts
sync_case = _sync_case


def test_initial_snapshot_and_replay_are_idempotent(sync_case):
    from core.pipelines.sync import execute_run
    c = sync_case
    run = run_for(c)
    assert execute_run(run, c['dsn'], c['registry']) == 'succeeded'
    assert facts(c) == [('1',Decimal('12.34'),False),('2',Decimal('5.00'),False)]
    assert execute_run(run,c['dsn'],c['registry']) == 'ignored'
    assert execute_run(run_for(c,'backfill'),c['dsn'],c['registry']) == 'succeeded'
    assert facts(c) == [('1',Decimal('12.34'),False),('2',Decimal('5.00'),False)]


def test_updates_tombstones_hard_deletes_and_equal_version_conflicts(sync_case):
    from core.pipelines.sync import execute_run
    c = sync_case
    assert execute_run(run_for(c),c['dsn'],c['registry'])=='succeeded'
    with c['source'].cursor() as cur:
        cur.execute(f"UPDATE {c['relation']} SET net_amount=0,refund_amount=12.34,status='refunded',updated_at='2026-01-02' WHERE id=1")
        cur.execute(f"UPDATE {c['relation']} SET deleted=1,updated_at='2026-01-02' WHERE id=2")
    assert execute_run(run_for(c,'scheduled'),c['dsn'],c['registry'])=='succeeded'
    assert facts(c)==[('1',Decimal('0.00'),False),('2',Decimal('5.00'),True)]
    with c['source'].cursor() as cur:
        cur.execute(f"UPDATE {c['relation']} SET net_amount=999 WHERE id=1")
    conflict = run_for(c,'scheduled')
    assert execute_run(conflict,c['dsn'],c['registry'])=='failed'
    assert facts(c)[0][1]==Decimal('0.00')
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        assert db.execute('SELECT error_code FROM bi.sync_runs WHERE id=%s',(conflict,)).fetchone()==('SOURCE_VERSION_CONFLICT',)
    with c['source'].cursor() as cur:
        cur.execute(f"DELETE FROM {c['relation']} WHERE id=1")
    assert execute_run(run_for(c,'scheduled'),c['dsn'],c['registry'])=='succeeded'
    assert facts(c)[0][2] is False
    assert execute_run(run_for(c,'reconcile',True),c['dsn'],c['registry'])=='succeeded'
    assert facts(c)[0][2] is True


def test_equal_timestamps_across_pages_match_source_baseline_and_old_versions_never_win(sync_case):
    from core.pipelines.sync import execute_run
    c = sync_case
    with c['source'].cursor() as cur:
        cur.executemany(f"INSERT INTO {c['relation']} VALUES(%s,'A','S1','2026-01-01','2026-01-01',1.25,0,'valid','CNY',0,1)",[(n,) for n in range(10,220)])
        cur.execute(f"SELECT SUM(net_amount) FROM {c['relation']} WHERE org_key='A' AND deleted=0")
        baseline = cur.fetchone()[0]
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        db.execute('UPDATE bi.sync_pipelines SET batch_size=100 WHERE id=%s',(c['pipeline'],))
    assert execute_run(run_for(c),c['dsn'],c['registry'])=='succeeded'
    assert len(facts(c))==212
    assert sum(row[1] for row in facts(c))==baseline
    with c['source'].cursor() as cur:
        cur.execute(f"UPDATE {c['relation']} SET net_amount=999,updated_at='2025-12-01' WHERE id=1")
    assert execute_run(run_for(c,'backfill'),c['dsn'],c['registry'])=='succeeded'
    assert facts(c)[0][1]==Decimal('12.34')


def test_store_day_snapshot_publishes_its_own_grain_and_full_delete(sync_case):
    from core.pipelines.sync import execute_run
    c = sync_case
    with c['source'].cursor() as cur:
        cur.execute(f'DELETE FROM {c["relation"]} WHERE id=2')
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        db.execute("UPDATE bi.datasets SET entity_type='store_day_aggregate' WHERE id=%s",(c['dataset'],))
        db.execute("UPDATE bi.sync_pipelines SET sync_mode='full_snapshot' WHERE id=%s",(c['pipeline'],))
    assert execute_run(run_for(c),c['dsn'],c['registry'])=='succeeded'
    assert facts(c)==[]
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        assert db.execute('SELECT net_amount,valid_orders,is_deleted FROM bi.fact_store_day WHERE sync_pipeline_id=%s',(c['pipeline'],)).fetchall()==[(Decimal('12.34'),1,False)]
    with c['source'].cursor() as cur:
        cur.execute(f'DELETE FROM {c["relation"]} WHERE id=1')
    assert execute_run(run_for(c,'scheduled'),c['dsn'],c['registry'])=='succeeded'
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        assert db.execute('SELECT is_deleted FROM bi.fact_store_day WHERE sync_pipeline_id=%s',(c['pipeline'],)).fetchall()==[(True,)]


def test_recent_reconciliation_does_not_delete_facts_outside_its_window(sync_case):
    from core.pipelines.sync import execute_run
    c = sync_case
    with c['source'].cursor() as cur:
        cur.execute(f"UPDATE {c['relation']} SET business_date=CURRENT_DATE WHERE id=1")
    assert execute_run(run_for(c),c['dsn'],c['registry'])=='succeeded'
    with c['source'].cursor() as cur:
        cur.execute(f"DELETE FROM {c['relation']} WHERE id=1")
    assert execute_run(run_for(c,'reconcile',False),c['dsn'],c['registry'])=='succeeded'
    assert facts(c)==[('1',Decimal('12.34'),True),('2',Decimal('5.00'),False)]


def test_invalid_source_status_is_quarantined_instead_of_retried(sync_case):
    from core.pipelines.sync import execute_run
    c = sync_case
    with c['source'].cursor() as cur:
        cur.execute(f"UPDATE {c['relation']} SET status='not_a_status' WHERE id=1")
    run = run_for(c)
    assert execute_run(run,c['dsn'],c['registry'])=='failed'
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        assert db.execute('SELECT status,error_code,quarantined_rows FROM bi.sync_runs WHERE id=%s',(run,)).fetchone()==('failed','INVALID_ORDER_STATUS',1)
    assert facts(c)==[]
