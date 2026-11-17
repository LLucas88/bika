"""Internal aggregate telemetry; failures omit values instead of publishing stale zeros."""
from dataclasses import dataclass
from hmac import compare_digest
from time import monotonic, time

from fastapi import FastAPI, HTTPException, Request, Response
import psycopg
from prometheus_client import CollectorRegistry, CONTENT_TYPE_LATEST, generate_latest
from prometheus_client.core import GaugeMetricFamily
from redis import Redis


@dataclass(frozen=True)
class OperationsConfig:
    database_url: str
    redis_url: str
    backup_state_path: str
    token: str


def gauge(name, value, **labels):
    metric = GaugeMetricFamily(name, name.replace('_', ' '), labels=list(labels))
    metric.add_metric(list(labels.values()), value)
    return metric


def database_metrics(dsn):
    if not dsn:
        raise ValueError('not configured')
    deadline = monotonic() + 8
    counts = dict(pipelines=0, success_unknown=0, watermark_unknown=0, overdue=0,
                  quarantine=0, failed=0, invalid_time=0)
    success_times, watermarks = [], []
    jobs = {q: dict(queued=0, running=0, oldest=None) for q in ('sync', 'exports')}
    with psycopg.connect(dsn.replace('postgresql+psycopg:', 'postgresql:'),
                         connect_timeout=2, autocommit=True,
                         options='-c statement_timeout=2000 -c lock_timeout=500') as db:
        flags = db.execute('''SELECT current_user,rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,rolreplication
          FROM pg_roles WHERE rolname=current_user''').fetchone()
        if flags != ('bi_monitor_login', False, False, False, False, False):
            raise ValueError('unsafe role')
        if db.execute("""SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
          WHERE n.nspname IN ('bi','bi_platform') AND pg_has_role(current_user,c.relowner,'USAGE')""").fetchone()[0]:
            raise ValueError('owner privilege')
        tenants = db.execute('SELECT id FROM bi.tenants ORDER BY id LIMIT 10001').fetchall()
        if len(tenants) > 10000:
            raise ValueError('collection limit')
        now = db.execute('SELECT extract(epoch FROM clock_timestamp())').fetchone()[0]
        now = float(now)
        unrouted = db.execute("SELECT count(*) FROM bi_platform.unrouted_source_events WHERE status='open'").fetchone()[0]
        for (tenant_id,) in tenants:
            if monotonic() > deadline:
                raise TimeoutError('collection budget')
            with db.transaction():
                db.execute('SET TRANSACTION READ ONLY')
                db.execute("SELECT set_config('app.tenant_id',%s,true)", (str(tenant_id),))
                pipelines = db.execute('''SELECT p.interval_minutes,c.last_success_at,c.data_as_of
                  FROM bi.sync_pipelines p LEFT JOIN bi.sync_checkpoints c
                    ON c.tenant_id=p.tenant_id AND c.pipeline_id=p.id
                  WHERE p.tenant_id=%s AND p.status IN ('active','error') LIMIT 10001''', (tenant_id,)).fetchall()
                if len(pipelines) > 10000:
                    raise ValueError('pipeline limit')
                for interval, last, watermark in pipelines:
                    counts['pipelines'] += 1
                    for stamp, dest, unknown in ((last, success_times, 'success_unknown'),
                                                  (watermark, watermarks, 'watermark_unknown')):
                        if stamp is None or stamp.timestamp() > now:
                            counts[unknown] += 1
                            counts['invalid_time'] += int(stamp is not None)
                        else:
                            dest.append(stamp.timestamp())
                    if last and last.timestamp() <= now and now-last.timestamp() > max(2*interval*60, 1800):
                        counts['overdue'] += 1
                counts['quarantine'] += db.execute("SELECT count(*) FROM bi.sync_quarantine_rows WHERE tenant_id=%s AND status='open'", (tenant_id,)).fetchone()[0]
                counts['failed'] += db.execute("SELECT count(*) FROM bi.sync_runs WHERE tenant_id=%s AND status='failed'", (tenant_id,)).fetchone()[0]
                for queue, table in (('sync', 'sync_runs'), ('exports', 'export_jobs')):
                    # Identifiers are fixed literals, never client input.
                    rows = db.execute(f'''SELECT status,count(*),min(created_at) FROM bi.{table}
                      WHERE tenant_id=%s AND status IN ('queued','running') GROUP BY status''', (tenant_id,)).fetchall()
                    for status, count, created in rows:
                        jobs[queue][status] += count
                        if status == 'queued':
                            oldest = jobs[queue]['oldest']
                            jobs[queue]['oldest'] = min(oldest, created.timestamp()) if oldest else created.timestamp()
    output = [gauge('bi_pipelines_monitored', counts['pipelines']),
              gauge('bi_pipeline_success_unknown', counts['success_unknown']),
              gauge('bi_pipeline_watermark_unknown', counts['watermark_unknown']),
              gauge('bi_pipeline_success_overdue', counts['overdue']),
              gauge('bi_pipeline_invalid_timestamps', counts['invalid_time']),
              gauge('bi_quarantine_open_rows', counts['quarantine']),
              gauge('bi_unrouted_open_events', unrouted),
              gauge('bi_sync_failed_runs', counts['failed'])]
    if success_times:
        output += [gauge('bi_pipeline_last_success_oldest_timestamp_seconds', min(success_times)),
                   gauge('bi_pipeline_last_success_age_max_seconds', now-min(success_times))]
    if watermarks:
        output += [gauge('bi_source_data_lag_max_seconds', now-min(watermarks))]
    for queue, job in jobs.items():
        output += [gauge('bi_jobs_queued', job['queued'], queue=queue),
                   gauge('bi_jobs_running', job['running'], queue=queue)]
        if job['oldest'] is not None:
            output.append(gauge('bi_jobs_oldest_wait_seconds', max(0, now-job['oldest']), queue=queue))
    return output


def redis_metrics(url):
    if not url:
        raise ValueError('not configured')
    # Matches the pinned Kombu Redis transport defaults; counts include all priority lists.
    with Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2) as client:
        with client.pipeline(transaction=False) as pipe:
            for queue in ('sync', 'exports'):
                for priority in (0, 3, 6, 9):
                    pipe.llen(queue + (f'\x06\x16{priority}' if priority else ''))
            sizes = pipe.execute()
    return [gauge('bi_redis_queue_messages', sum(sizes[:4]), queue='sync'),
            gauge('bi_redis_queue_messages', sum(sizes[4:]), queue='exports')]


def backup_metrics(path):
    from core.observability.backup import read_state
    state = read_state(path)
    now = time()
    output = [gauge('bi_backup_drill_status', int(state['status'] == status), state=status)
              for status in ('running', 'failed', 'verified')]
    output += [gauge('bi_backup_drill_attempt_timestamp_seconds', state['attempt_at']),
               gauge('bi_backup_drill_attempt_age_seconds', now-state['attempt_at'])]
    if state.get('last_verified_at') is not None:
        output += [gauge('bi_backup_drill_last_verified_timestamp_seconds', state['last_verified_at']),
                   gauge('bi_backup_drill_verification_age_seconds', now-state['last_verified_at'])]
    return output


class OperationsCollector:
    def __init__(self, config):
        self.config = config

    def collect(self):
        output = []
        for source, collect, argument in (
            ('postgresql', database_metrics, self.config.database_url),
            ('redis', redis_metrics, self.config.redis_url),
            ('backup', backup_metrics, self.config.backup_state_path),
        ):
            try:
                metrics = collect(argument)
            except Exception:
                # No exception strings, URLs, credentials or partial/stale metrics escape.
                output.append(gauge('bi_monitor_source_up', 0, source=source))
            else:
                output.append(gauge('bi_monitor_source_up', 1, source=source))
                output.append(gauge('bi_monitor_collected_timestamp_seconds', time(), source=source))
                output.extend(metrics)
        families = {}
        for metric in output:
            if metric.name in families:
                families[metric.name].samples.extend(metric.samples)
            else:
                families[metric.name] = metric
        yield from families.values()


def create_operations_app(config):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    registry = CollectorRegistry(auto_describe=False)
    registry.register(OperationsCollector(config))

    @app.get('/health/live')
    def live():
        return {'status': 'alive'}

    @app.get('/internal/metrics')
    def metrics(request: Request):
        if not config.token:
            raise HTTPException(404)
        if not compare_digest(request.headers.get('authorization', '').encode(),
                              ('Bearer ' + config.token).encode()):
            raise HTTPException(401)
        return Response(generate_latest(registry), headers={'Content-Type': CONTENT_TYPE_LATEST,
                                                            'Cache-Control': 'no-store'})
    return app
