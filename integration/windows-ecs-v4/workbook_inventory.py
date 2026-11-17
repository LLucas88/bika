"""Authorized collection inventory. No competitor-derived brands or business metrics."""
from uuid import UUID
from datetime import datetime
from typing import Literal

from fastapi import Depends, HTTPException, Request
from sqlalchemy import text
from pydantic import BaseModel

from core.authz.authorization import authorized
from core.authz.identity import authenticated_identity
from metrics_api import engine
from oidc_metrics import source_brand


class LatestSnapshot(BaseModel):
    batch_id: UUID
    captured_at: datetime
    business_rows: int
    sheet_count: int


class SheetCount(BaseModel):
    sheet_name: str
    row_count: int
    is_metadata: bool


class CollectionRecord(BaseModel):
    batch_id: UUID
    status: Literal['received', 'processing', 'succeeded', 'failed', 'quarantined']
    captured_at: datetime
    received_at: datetime
    processed_at: datetime | None
    error_code: str | None


class InventoryResponse(BaseModel):
    test_only: Literal[True]
    storage_mode: Literal['immutable_workbook_snapshots']
    brand_count: int
    latest: LatestSnapshot | None
    snapshots: int
    stored_rows: int
    sheets: list[SheetCount]
    records: list[CollectionRecord]
    warnings: list[str]


def inventory(tenant, source):
    with engine().begin() as db:
        db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        db.execute(text("SET LOCAL statement_timeout='5s'"))
        role = db.execute(text("SELECT current_user,rolsuper,rolbypassrls,EXISTS(SELECT 1 FROM pg_class c WHERE c.relowner=r.oid AND c.relnamespace='ingest'::regnamespace) FROM pg_roles r WHERE rolname=current_user")).one()
        if role[0] != 'bi_v4_metrics' or any(role[1:]):
            raise HTTPException(503, 'restricted_metrics_role_required')
        db.execute(text("SELECT set_config('app.tenant_id',:tenant,true),set_config('app.brand_id',:brand,true)"),
                   {'tenant': str(tenant), 'brand': source})
        latest = db.execute(text('''SELECT b.batch_id,b.captured_at,b.business_rows,b.sheet_count
          FROM ingest.workbook_runs b JOIN ingest.workbook_routes r ON r.last_batch=b.batch_id''')).mappings().first()
        total = db.execute(text('SELECT count(*) AS snapshots,coalesce(sum(business_rows),0) AS stored_rows FROM ingest.workbook_runs')).mappings().one()
        sheets = [] if not latest else list(db.execute(text('''SELECT sheet_name,row_count,is_metadata
          FROM ingest.workbook_sheets WHERE batch_id=:batch ORDER BY is_metadata DESC,sheet_name'''),
          {'batch': latest['batch_id']}).mappings())
        runs = list(db.execute(text('''SELECT id AS batch_id,status,captured_at,received_at,processed_at,error_code
          FROM ingest.batches ORDER BY received_at DESC,id DESC LIMIT 100''')).mappings())
        return {'test_only': True, 'storage_mode': 'immutable_workbook_snapshots',
                'brand_count': int(latest is not None), 'latest': dict(latest) if latest else None,
                **dict(total), 'sheets': [dict(s) for s in sheets], 'records': [dict(r) for r in runs],
                'warnings': ['隔离数据；原样本筛选刷新未确认。',
                  '累计行数包含重复采集快照，不代表新增业务记录。',
                  '采集记录为云端收到的批次；本机未上传的采集失败需查看本机状态。']}


def install(app):
    @app.get('/v1/data/tenants/{tenant_id}/brands/{brand_id}/inventory', response_model=InventoryResponse)
    def query(tenant_id: UUID, brand_id: UUID, request: Request,
              identity=Depends(authenticated_identity)):
        if request.query_params or request.headers.get('authorization'):
            raise HTTPException(422, 'unexpected_query_parameters_or_bearer')
        with authorized(identity, tenant_id, 'data.query') as (_, context, scope):
            if brand_id not in scope.brands:
                raise HTTPException(403, 'full_brand_scope_required')
            return inventory(context.selected_tenant_id, source_brand(tenant_id, brand_id))
