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
    expected_sheet_count: int = 0
    unavailable_count: int = 0
    collection_status: Literal["complete", "partial"] = "complete"


class SheetCount(BaseModel):
    sheet_name: str
    row_count: int | None
    is_metadata: bool
    source_empty: bool = False
    collection_status: Literal["complete", "unavailable"] = "complete"
    reason_code: str | None = None


class CollectionRecord(BaseModel):
    batch_id: UUID
    status: Literal['received', 'processing', 'succeeded', 'failed', 'quarantined']
    captured_at: datetime
    received_at: datetime
    processed_at: datetime | None
    error_code: str | None
    collection_status: Literal["complete", "partial"] = "complete"


class InventoryResponse(BaseModel):
    test_only: Literal[True]
    storage_mode: Literal['immutable_api_table_snapshots']
    brand_count: int
    latest: LatestSnapshot | None
    snapshots: int
    stored_rows: int
    sheets: list[SheetCount]
    records: list[CollectionRecord]
    warnings: list[str]


def inventory(tenant, source, feed='quark_monthly_v1'):
    if feed not in ('quark_monthly_v1', 'quark_all_v1'):
        raise ValueError('unapproved inventory feed')
    with engine().begin() as db:
        db.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
        db.execute(text("SET LOCAL statement_timeout='5s'"))
        role = db.execute(text("SELECT current_user,rolsuper,rolbypassrls,EXISTS(SELECT 1 FROM pg_class c WHERE c.relowner=r.oid AND c.relnamespace='ingest'::regnamespace) FROM pg_roles r WHERE rolname=current_user")).one()
        if role[0] != 'bi_v4_metrics' or any(role[1:]):
            raise HTTPException(503, 'restricted_metrics_role_required')
        db.execute(text("SELECT set_config('app.tenant_id',:tenant,true),set_config('app.brand_id',:brand,true)"),
                   {'tenant': str(tenant), 'brand': source})
        latest = db.execute(text('''SELECT b.batch_id,b.captured_at,b.business_rows,b.sheet_count
          FROM ingest.api_table_runs b JOIN ingest.api_table_routes r ON r.last_batch=b.batch_id WHERE r.feed=:feed'''), {'feed': feed}).mappings().first()
        total = db.execute(text('SELECT count(*) AS snapshots,coalesce(sum(business_rows),0) AS stored_rows FROM ingest.api_table_runs b JOIN ingest.api_table_routes r ON r.collector_id=b.collector_id WHERE r.feed=:feed'), {'feed': feed}).mappings().one()
        sheets = [] if not latest else list(db.execute(text('''SELECT sheet_name,CASE WHEN headers->>'collection_status'='unavailable' THEN NULL ELSE row_count END AS row_count,is_metadata,
          coalesce(headers->>'collection_status','complete') AS collection_status,
          headers->>'reason_code' AS reason_code,
          coalesce((headers->>'source_empty')::boolean,false) AS source_empty,
          headers->'schema_provenance'->>'notice' AS schema_notice
          FROM ingest.api_table_sheets WHERE batch_id=:batch ORDER BY is_metadata DESC,sheet_name'''),
          {'batch': latest['batch_id']}).mappings())
        runs = list(db.execute(text('''SELECT id AS batch_id,status,captured_at,received_at,processed_at,error_code,
          CASE WHEN EXISTS(SELECT 1 FROM ingest.api_table_sheets s WHERE s.batch_id=ingest.batches.id AND s.headers->>'collection_status'='unavailable') THEN 'partial' ELSE 'complete' END AS collection_status
          FROM ingest.batches WHERE feed=:feed ORDER BY received_at DESC,id DESC LIMIT 100'''), {'feed': feed}).mappings())
        if latest:
            latest=dict(latest)
            unavailable=sum(s['collection_status']=='unavailable' for s in sheets)
            latest.update(expected_sheet_count=latest['sheet_count'],unavailable_count=unavailable,
                          collection_status='partial' if unavailable else 'complete')
            latest['sheet_count']-=unavailable
        return {'test_only': True, 'storage_mode': 'immutable_api_table_snapshots',
                'brand_count': int(latest is not None), 'latest': dict(latest) if latest else None,
                **dict(total), 'sheets': [{k:v for k,v in dict(s).items() if k!='schema_notice'} for s in sheets], 'records': [dict(r) for r in runs],
                'warnings': ['接口隔离数据；保留来源原始精度，采集完整性以各表状态为准。' if feed == 'quark_all_v1' else '接口隔离数据；当前仅月度生意表，保留来源原始精度。',
                  '保存行数含来源自带总计行；累计行数包含历史快照，不代表新增业务记录。',
                  '采集记录为云端收到的批次；未上传的采集失败需查看采集器任务状态。'] +
                  (['经验证的源端空表：'+ '、'.join(s['sheet_name'] for s in sheets if s['source_empty'])+'；字段和查询范围已保存，历史批次保留。'] if any(s['source_empty'] for s in sheets) else [])+
                  [s['sheet_name']+'：'+s['schema_notice'] for s in sheets if s['schema_notice']] + (['部分完成：未采集表已逐表说明原因，不代表源端0行；历史批次保留。'] if latest and latest['unavailable_count'] else [])}


def install(app):
    @app.get('/v1/data/tenants/{tenant_id}/brands/{brand_id}/api-all-inventory', response_model=InventoryResponse)
    @app.get('/v1/data/tenants/{tenant_id}/brands/{brand_id}/api-inventory', response_model=InventoryResponse)
    def query(tenant_id: UUID, brand_id: UUID, request: Request,
              identity=Depends(authenticated_identity)):
        if request.query_params or request.headers.get('authorization'):
            raise HTTPException(422, 'unexpected_query_parameters_or_bearer')
        with authorized(identity, tenant_id, 'data.query') as (_, context, scope):
            if brand_id not in scope.brands:
                raise HTTPException(403, 'full_brand_scope_required')
            return inventory(context.selected_tenant_id, source_brand(tenant_id, brand_id),
                             'quark_all_v1' if request.url.path.endswith('/api-all-inventory') else 'quark_monthly_v1')
