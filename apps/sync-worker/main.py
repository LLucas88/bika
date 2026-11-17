"""Dedicated sync queue; no API or platform session credentials."""
from core.pipelines.celery_app import app

if __name__ == "__main__":
    app.worker_main(["worker", "--loglevel=WARNING", "--concurrency=1", "--queues=sync-bootstrap,sync", "--hostname=sync@%h", "--without-gossip", "--without-mingle"])
