"""Private bi-platform origin only. OIDC cookies and sessions use the platform namespace."""
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from core.authz.oidc import install_auth
from core.authz.identity import authenticated_identity
from core.authz.platform import platform_identity
from core.config import settings
from core.health import engine
from order import ORDER_SHA, check_confirmation

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
app.state.service = 'platform-api'
app.state.require_fresh_platform_auth = True
install_auth(app)


class Confirmation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    digest: str


@app.middleware('http')
async def check_origin(request, call_next):
    if settings().oidc_client_id != 'bi-platform' or not settings().app_origin.startswith('https://'):
        return PlainTextResponse('PLATFORM_CONFIGURATION_REQUIRED', status_code=503)
    if request.method not in ('GET', 'HEAD') and request.headers.get('origin') != settings().app_origin:
        return PlainTextResponse('ORIGIN_REJECTED', status_code=403)
    response = await call_next(request)
    response.headers.update({'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY',
                             'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer'})
    return response


@app.get('/access')
def review():
    return FileResponse(Path(__file__).with_name('review.html'))


def require_approval_store():
    try:
        with engine().connect() as db:
            ready = db.scalar(text("""SELECT
                has_column_privilege(current_user, target, 'actor_id', 'INSERT') AND
                has_column_privilege(current_user, target, 'order_digest', 'INSERT')
                FROM to_regclass('bi_platform.secondary_workspace_approvals') AS target"""))
    except SQLAlchemyError as exc:
        raise HTTPException(503, {'code': 'APPROVAL_STORE_UNAVAILABLE'}) from exc
    if not ready:
        raise HTTPException(503, {'code': 'APPROVAL_STORE_PENDING'})


def confirmed_identity(request, digest):
    identity = authenticated_identity(request)
    account = platform_identity(identity)
    try:
        check_confirmation(digest, account['platform_role'], identity.mfa_verified,
                           request.state.session.get('auth_time'), time.time())
    except ValueError as exc:
        raise HTTPException(403, {'code': str(exc)}) from exc
    return identity


@app.get('/approval-status')
def approval_status(request: Request):
    require_approval_store()
    confirmed_identity(request, ORDER_SHA)
    return {'csrf': request.state.session['csrf']}


@app.post('/approve')
def approve(body: Confirmation, request: Request):
    identity = confirmed_identity(request, body.digest)
    require_approval_store()
    params = {'actor': identity.user_id, 'digest': ORDER_SHA}
    with engine().begin() as db:
        issued = db.execute(text("""INSERT INTO bi_platform.secondary_workspace_approvals(actor_id,order_digest)
            SELECT user_id,:digest FROM bi_platform.platform_admins
            WHERE user_id=:actor AND platform_role='platform_owner' AND status='active'"""), params)
        if issued.rowcount != 1:
            raise HTTPException(403, 'PLATFORM_OWNER_REQUIRED')
        db.execute(text("""INSERT INTO bi_platform.platform_audit_events
            (actor_user_id,action,resource_type,change_ticket,outcome) VALUES
            (:actor,'secondary_workspaces.approve','workspace_pair',:digest,'allowed')"""), params)
    return {'approved': True}
