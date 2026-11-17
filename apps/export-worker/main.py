"""Celery export worker entrypoint; business exports are not implemented in P0."""
from core.pipelines.celery_app import app

if __name__ == "__main__":
    app.worker_main(["worker", "--loglevel=WARNING", "--concurrency=1", "--queues=exports,export-bootstrap", "--hostname=export@%h", "--without-gossip", "--without-mingle"])
