from fastapi import APIRouter, Depends, Request
from sqlalchemy import text

from core.authz.identity import VerifiedIdentity, authenticated_identity
from core.authz.oidc import deny
from core.health import engine

router = APIRouter(prefix='/api/platform/v1')


def platform_identity(identity):
    if not identity.mfa_verified:
        deny('PLATFORM_MFA_REQUIRED', 403)
    with engine().begin() as db:
        row = db.execute(text("SELECT platform_role FROM bi_platform.platform_admins WHERE user_id=:id AND status='active'"), {'id': identity.user_id}).first()
        db.execute(text("""INSERT INTO bi_platform.platform_audit_events(actor_user_id,action,resource_type,outcome)
            VALUES (:id,'platform.access','identity',:outcome)"""), {'id': identity.user_id, 'outcome': 'allowed' if row else 'denied'})
    if not row:
        deny('PLATFORM_ACCESS_REQUIRED', 403)
    return {'user_id': identity.user_id, 'platform_role': row.platform_role, 'mfa_verified': True}


@router.get('/audit-events')
def audits(request: Request, identity: VerifiedIdentity = Depends(authenticated_identity)) -> list[dict]:
    account = platform_identity(identity)
    if account['platform_role'] not in ('platform_owner', 'security_auditor'):
        deny('ACTION_DENIED', 403)
    with engine().connect() as db:
        return [dict(row) for row in db.execute(text('SELECT id,action,resource_type,outcome,occurred_at FROM bi_platform.platform_audit_events ORDER BY occurred_at DESC LIMIT 100')).mappings()]
