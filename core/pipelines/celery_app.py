from celery import Celery

from core.config import settings
from core.health import check_database, redis_client
from core.observability.logging import event

app = Celery("bi-bootstrap", broker=settings().redis_url)
app.conf.update(accept_content=["json"], task_serializer="json", result_serializer="json",
                task_ignore_result=True, worker_prefetch_multiplier=1,
                broker_connection_retry_on_startup=True, task_time_limit=15)


@app.task(name='sync.execute', acks_late=True, reject_on_worker_lost=True, time_limit=600)
def execute(run_id):
    if settings().service_name!='sync-worker':
        raise RuntimeError('SYNC_WRONG_PROCESS')
    from core.pipelines.sync import execute_run
    return execute_run(run_id,settings().database_url,settings().source_registry_path)


@app.task(name='export.render', acks_late=True, reject_on_worker_lost=True, time_limit=600)
def render_export(tenant_id, job_id):
    if settings().service_name != 'export-worker':
        raise RuntimeError('EXPORT_WRONG_PROCESS')
    from core.dashboards.export_worker import execute_export
    return execute_export(tenant_id, job_id, settings().database_url, settings().export_storage_path)


@app.task(name="bootstrap.probe")
def probe():
    # Service identity is the process configuration, never taken from a queue message.
    service = settings().service_name
    if service not in {"sync-worker", "export-worker"}:
        raise RuntimeError("PROBE_WRONG_PROCESS")
    check_database()
    redis_client().set("bootstrap:heartbeat:" + service, "ready", ex=60)
    event("worker.probe", service=service, status="ready")
