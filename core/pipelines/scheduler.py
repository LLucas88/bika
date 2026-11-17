"""PostgreSQL is the durable queue; Redis is a disposable delivery channel."""
from celery import Celery
from redis import Redis

from core.pipelines.sync import context, runtime


def tick(dsn, broker_url):
    with runtime(dsn,'bi_scheduler_login') as db:
        tenants = db.execute("SELECT id FROM bi.tenants WHERE status='active' ORDER BY id").fetchall()
        db.commit()
        for tenant in tenants:
            t = tenant['id']
            context(db,t)
            due = db.execute('''SELECT * FROM bi.sync_pipelines p WHERE tenant_id=%s AND status='active'
              AND (next_run_at<=now() OR next_reconcile_at<=now() OR next_full_at<=now())
              AND NOT EXISTS(SELECT 1 FROM bi.sync_runs r WHERE r.tenant_id=p.tenant_id
                AND r.pipeline_id=p.id AND r.status IN ('queued','running'))
              ORDER BY next_run_at LIMIT 50 FOR UPDATE SKIP LOCKED''',(t,)).fetchall()
            for p in due:
                full = db.execute('SELECT %s::timestamptz<=now() AS due',(p['next_full_at'],)).fetchone()['due']
                recent = db.execute('SELECT %s::timestamptz<=now() AS due',(p['next_reconcile_at'],)).fetchone()['due']
                initial = not db.execute('SELECT 1 FROM bi.sync_checkpoints WHERE tenant_id=%s AND pipeline_id=%s',(t,p['id'])).fetchone()
                kind = 'initial' if initial else ('reconcile' if full or recent else 'scheduled')
                due_at = p['next_full_at'] if full else (p['next_reconcile_at'] if recent else p['next_run_at'])
                db.execute('''INSERT INTO bi.sync_runs(tenant_id,pipeline_id,data_source_id,run_key,run_type,full_reconcile)
                  VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(tenant_id,pipeline_id,run_key) DO NOTHING''',
                  (t,p['id'],p['data_source_id'],'schedule:'+str(due_at),kind,bool(full)))
                db.execute("""UPDATE bi.sync_pipelines SET next_run_at=now()+interval_minutes*interval '1 minute',
                  next_reconcile_at=CASE WHEN %s THEN now()+interval '1 day' ELSE next_reconcile_at END,
                  next_full_at=CASE WHEN %s THEN now()+interval '7 days' ELSE next_full_at END
                  WHERE tenant_id=%s AND id=%s""",(bool(recent),bool(full),t,p['id']))
            db.commit()
        # Persisting jobs never depends on successful broker connection/publish.
        try:
            Redis.from_url(broker_url,socket_connect_timeout=1,socket_timeout=1).ping()
        except Exception:
            return {'delivery':'unavailable'}
        publisher = Celery('sync-dispatch',broker=broker_url)
        publisher.conf.update(broker_connection_timeout=1,broker_transport_options={'socket_connect_timeout':1,'socket_timeout':1})
        delivered = 0
        try:
            for tenant in tenants:
                context(db,tenant['id'])
                runs = db.execute('''SELECT id FROM bi.sync_runs WHERE tenant_id=%s AND available_at<=now()
                  AND (status='queued' OR (status='running' AND lease_until<now()))
                  ORDER BY created_at LIMIT 100''',(tenant['id'],)).fetchall()
                db.commit()
                for run in runs:
                    publisher.send_task('sync.execute',args=[str(run['id'])],queue='sync',retry=False,
                                        expires=60)
                    delivered += 1
        except Exception:
            return {'delivery':'unavailable','delivered':delivered}
        finally:
            publisher.close()
        return {'delivery':'available','delivered':delivered}
