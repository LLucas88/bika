"""Durable PostgreSQL scheduling and recoverable broker dispatch."""
import signal
import threading

from core.health import check_database, redis_client
from core.pipelines.celery_app import app
from core.observability.logging import event
from core.config import settings
from core.pipelines.scheduler import tick


def main():
    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    signal.signal(signal.SIGINT, lambda *_: stopping.set())
    while not stopping.is_set():
        try:
            check_database()
            tick(settings().database_url,settings().redis_url)
            for queue in ["sync-bootstrap", "export-bootstrap"]:
                app.send_task("bootstrap.probe", queue=queue, expires=30)
            redis_client().set("bootstrap:heartbeat:scheduler", "ready", ex=60)
            event("scheduler.tick", service="scheduler", status="ready")
        except Exception:
            event("scheduler.probe_failed", service="scheduler", code="DEPENDENCY_UNAVAILABLE")
        stopping.wait(15)


if __name__ == "__main__":
    main()
