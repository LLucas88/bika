from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import text

from core.authz.authorization import authorized
from core.authz.identity import VerifiedIdentity, authenticated_identity

router = APIRouter(prefix='/api/v1/tenants/{tenant_id}/data-sources')


class SourceSummary(BaseModel):
    id: UUID
    name: str
    status: str


@router.get('', response_model=list[SourceSummary])
def sources(tenant_id: UUID, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, 'data_status.read') as (db, ctx, scope):
        return list(db.execute(text('SELECT id,name,status FROM bi.data_sources WHERE tenant_id=:tenant ORDER BY name LIMIT 100'), {'tenant':tenant_id}).mappings())
