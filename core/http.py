from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from core.authz.identity import VerifiedIdentity, authenticated_identity
from core.config import settings
from core.health import Health, health_report
from core.observability.logging import event


def create_app(service: str) -> FastAPI:
    prefix = "/api/v1" if service == "api" else "/api/platform/v1"
    app = FastAPI(title=f"BI SaaS {service}", version="3.0.0-p5", docs_url=None, redoc_url=None,
                  openapi_url=prefix + "/openapi.json")
    app.state.service = service
    from core.authz.oidc import install_auth
    install_auth(app)
    from sqlalchemy.exc import IntegrityError
    from redis.exceptions import RedisError
    from core.sources.reader import SourceError
    from fastapi.exceptions import RequestValidationError

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        # Never echo submitted credentials or raw source configuration on validation errors.
        return JSONResponse({'detail': [{'loc': e['loc'], 'type': e['type']} for e in exc.errors()]}, status_code=422)

    @app.exception_handler(SourceError)
    async def source_error(request, exc):
        return JSONResponse({'detail': {'code': exc.code}}, status_code=422)

    @app.exception_handler(IntegrityError)
    async def conflict(request, exc):
        return JSONResponse({'detail': {'code': 'RESOURCE_CONFLICT'}}, status_code=409)

    @app.exception_handler(RedisError)
    async def unavailable(request, exc):
        return JSONResponse({'detail': {'code': 'SESSION_STORE_UNAVAILABLE'}}, status_code=503)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        request_id = str(uuid4())
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.headers.get("origin") != settings().app_origin:
            response = JSONResponse({"detail": {"code": "ORIGIN_REJECTED"}}, status_code=403)
        else:
            response = await call_next(request)
        response.headers.update({"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                                 "X-Frame-Options": "DENY", "X-Request-ID": request_id})
        route = request.scope.get("route")
        event("http.request", service=service, request_id=request_id, status=response.status_code,
              route=getattr(route, "path", "unmatched"))
        return response

    @app.get("/health/live")
    def live():
        return {"status": "alive", "stage": "P5"}

    @app.get("/health", response_model=Health)
    def ready(response: Response):
        report = health_report(service)
        if report.status != "ready":
            response.status_code = 503
        return report

    if service == "api":
        @app.get("/api/v1/system/status", response_model=Health)
        def status(response: Response):
            report = health_report(service, workers=True)
            if report.status != "ready":
                response.status_code = 503
            return report

        from core.authz.routes import tenant_router
        app.include_router(tenant_router())
        from core.sources.tenant_routes import router as source_summary_router
        app.include_router(source_summary_router)
        from core.pipelines.routes import tenant_router as sync_status_router
        app.include_router(sync_status_router)
        from core.metrics.routes import router as metrics_router
        app.include_router(metrics_router)
        from core.dashboards.routes import router as dashboards_router
        app.include_router(dashboards_router)
    else:
        @app.get("/api/platform/v1/identity")
        def platform(identity: VerifiedIdentity = Depends(authenticated_identity)):
            if not identity.mfa_verified:
                raise HTTPException(403, detail={"code": "PLATFORM_MFA_REQUIRED"})
            from core.authz.platform import platform_identity
            return platform_identity(identity)
        from core.authz.platform import router
        app.include_router(router)
        from core.sources.routes import router as source_router
        app.include_router(source_router)
        from core.pipelines.routes import router as pipeline_router
        app.include_router(pipeline_router)
    from core.observability.metrics import install_metrics
    install_metrics(app)
    return app

