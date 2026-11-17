"""Container health check: actual successfully executed probe must have a live TTL."""
from core.config import settings
from core.health import redis_client

if not redis_client().exists("bootstrap:heartbeat:" + settings().service_name):
    raise SystemExit(1)
