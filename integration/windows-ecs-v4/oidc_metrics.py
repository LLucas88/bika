"""Opt-in OIDC adapter. Reuses core sessions and authorization; isolated facts only."""
import json
import os
from pathlib import Path
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.authz.authorization import authorized
from core.authz.identity import VerifiedIdentity, authenticated_identity
from metrics_api import Query, Result, read_isolated


class Binding(BaseModel):
    model_config = ConfigDict(extra='forbid')
    tenant_id: UUID
    brand_id: UUID
    source_brand_id: str = Field(pattern=r'^[0-9]{1,20}$')
    approved_by: str = Field(min_length=1)
    reason: str = Field(min_length=1)


def source_brand(tenant_id, brand_id):
    # Operator-controlled read-only file. No browser-supplied mapping or tenant alias.
    try:
        data = json.loads(Path(os.environ['V4_OIDC_BINDINGS_FILE']).read_text(encoding='utf-8'))
        if set(data) != {'version', 'bindings'} or data['version'] != 1:
            raise ValueError('version')
        rows = [Binding.model_validate(row) for row in data['bindings']]
        keys = [(r.tenant_id, r.brand_id) for r in rows]
        sources = [(r.tenant_id, r.source_brand_id) for r in rows]
        if len(set(keys)) != len(keys) or len(set(sources)) != len(sources):
            raise ValueError('ambiguous mapping')
    except (OSError, KeyError, ValueError, TypeError, ValidationError):
        raise HTTPException(503, 'approved_identity_binding_required') from None
    matches = [r for r in rows if r.tenant_id == tenant_id and r.brand_id == brand_id]
    if len(matches) != 1:
        raise HTTPException(403, 'brand_binding_denied')
    return matches[0].source_brand_id


def install(app):
    @app.post('/v1/bi/tenants/{tenant_id}/brands/{brand_id}/crm-brand-day/query', response_model=Result)
    async def query(tenant_id: UUID, brand_id: UUID, request: Request,
                    identity: VerifiedIdentity = Depends(authenticated_identity)):
        if request.query_params or request.headers.get('authorization'):
            raise HTTPException(422, 'unexpected_query_parameters_or_bearer')
        data = bytearray()
        async for part in request.stream():
            data.extend(part)
            if len(data) > 8192:
                raise HTTPException(413, 'request_too_large')
        try:
            body = json.loads(data)
            if not isinstance(body, dict) or 'brand_id' in body:
                raise ValueError('brand must come from approved mapping')
        except (ValueError, TypeError):
            raise HTTPException(422, 'invalid_controlled_query') from None
        with authorized(identity, tenant_id, 'data.query') as (_, context, scope):
            if brand_id not in scope.brands:
                raise HTTPException(403, 'full_brand_scope_required')
            external = source_brand(context.selected_tenant_id, brand_id)
            try:
                controlled = Query.model_validate(dict(body, brand_id=external))
            except ValidationError:
                raise HTTPException(422, 'invalid_controlled_query') from None
            return read_isolated(context.selected_tenant_id, controlled)


def create_app():
    from core.http import create_app as core_app
    app = core_app('api')
    install(app)
    return app
