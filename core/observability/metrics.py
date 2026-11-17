"""Process-local HTTP telemetry; no business identifiers or default collectors."""
from hmac import compare_digest
from time import perf_counter

from fastapi import HTTPException, Request, Response
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

from core.config import settings


class HTTPMetrics:
    def __init__(self, app, registry):
        self.app = app
        self.requests = Counter("bi_http_requests_total", "Completed HTTP requests",
                                ["method", "route", "status"], registry=registry)
        self.duration = Histogram("bi_http_duration_seconds", "HTTP ASGI request duration",
                                  ["method", "route"], registry=registry,
                                  buckets=(.01, .05, .1, .25, .5, 1, 2, 5, 10, 30))
        self.rejections = Counter("bi_http_rejections_total", "HTTP 401 and 403 responses",
                                  ["status"], registry=registry)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] == "/internal/metrics":
            return await self.app(scope, receive, send)
        start = perf_counter()
        status = 500

        async def capture(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, capture)
        finally:
            method = scope["method"]
            if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}:
                method = "OTHER"
            route = getattr(scope.get("route"), "path", "unmatched")
            self.requests.labels(method, route, str(status)).inc()
            self.duration.labels(method, route).observe(perf_counter() - start)
            if status in (401, 403):
                self.rejections.labels(str(status)).inc()


def install_metrics(app):
    registry = CollectorRegistry()
    app.add_middleware(HTTPMetrics, registry=registry)

    @app.get("/internal/metrics", include_in_schema=False)
    def metrics(request: Request):
        token = settings().metrics_token
        if not token:
            raise HTTPException(404)
        expected = ("Bearer " + token).encode()
        actual = request.headers.get("authorization", "").encode()
        if not compare_digest(actual, expected):
            raise HTTPException(401)
        return Response(generate_latest(registry), headers={"Content-Type": CONTENT_TYPE_LATEST})
