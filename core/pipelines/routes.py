from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text

from core.authz.authorization import authorized
from core.authz.identity import VerifiedIdentity, authenticated_identity
from core.authz.oidc import deny
from core.sources.routes import StrictModel, integrator
from core.sources.service import transaction, audit, reader_for

router = APIRouter(prefix='/api/platform/v1/pipelines')
tenant_router = APIRouter(prefix='/api/v1/tenants/{tenant_id}/sync-status')


class PipelineInput(StrictModel):
    tenant_id: UUID
    dataset_id: UUID
    pipeline_key: str = Field(pattern=r'^[A-Za-z0-9_-]{1,100}$')
    sync_mode: Literal['incremental_ts','full_snapshot'] = 'incremental_ts'
    interval_minutes: int = Field(default=15,ge=5,le=1440)
    overlap_seconds: int = Field(default=300,ge=0,le=86400)
    batch_size: int = Field(default=1000,ge=100,le=20000)


class PipelineSummary(BaseModel):
    id: UUID
    tenant_id: UUID
    dataset_id: UUID
    pipeline_key: str
    status: str
    sync_mode: str
    interval_minutes: int
    next_run_at: datetime | None


@router.post('',response_model=PipelineSummary,status_code=201)
def create(body: PipelineInput,actor=Depends(integrator)):
    with transaction(body.tenant_id) as db:
        d = db.execute(text('''SELECT d.*,s.connection_id FROM bi.datasets d JOIN bi.data_sources s
          ON s.tenant_id=d.tenant_id AND s.id=d.data_source_id WHERE d.tenant_id=:tenant AND d.id=:id FOR UPDATE OF d'''),
          {'tenant':body.tenant_id,'id':body.dataset_id}).mappings().first()
        if not d:
            deny('RESOURCE_NOT_FOUND',404)
        if d['status']!='active':
            deny('DATASET_INACTIVE',409)
        c = d['source_contract']
        if not c.get('reliable_updated_at') or not c.get('updated_at_column'):
            deny('RELIABLE_CURSOR_REQUIRED',422)
        fields = {f['canonical_column'] for f in c['fields'] if f['masking']=='none'}
        required = {'external_org_key','external_store_key','business_date','source_updated_at','currency','net_amount','is_deleted'}
        required |= {'external_order_id','status','refund_amount'} if d['entity_type']=='order_detail' else {'valid_orders'}
        if not required <= fields:
            deny('CANONICAL_FIELDS_REQUIRED',422)
        source = db.execute(text('SELECT * FROM bi_platform.source_connections WHERE id=:id'),{'id':d['connection_id']}).mappings().one()
        reader_for(source)
        if db.execute(text('SELECT 1 FROM bi.sync_pipelines WHERE tenant_id=:tenant AND dataset_id=:id'),{'tenant':body.tenant_id,'id':body.dataset_id}).first():
            deny('DATASET_ALREADY_HAS_PIPELINE',409)
        values = body.model_dump() | dict(source=d['data_source_id'],relation=c['relation'],org=c['organization_column'],cursor=c['updated_at_column'],pk=c['primary_key'])
        row = db.execute(text('''INSERT INTO bi.sync_pipelines(tenant_id,dataset_id,data_source_id,pipeline_key,
          source_relation,source_org_column,cursor_column,primary_key_column,sync_mode,interval_minutes,overlap_seconds,batch_size,status,next_run_at)
          VALUES(:tenant_id,:dataset_id,:source,:pipeline_key,:relation,:org,:cursor,:pk,:sync_mode,:interval_minutes,:overlap_seconds,:batch_size,'active',now()) RETURNING *'''),values).mappings().one()
        audit(db,actor['user_id'],'pipeline.create',row['id'])
        return dict(row)


@router.get('',response_model=list[PipelineSummary])
def listing(tenant_id: UUID,actor=Depends(integrator)):
    with transaction(tenant_id) as db:
        return list(db.execute(text('SELECT * FROM bi.sync_pipelines WHERE tenant_id=:tenant ORDER BY created_at DESC LIMIT 100'),{'tenant':tenant_id}).mappings())


class RunInput(StrictModel):
    tenant_id: UUID
    run_type: Literal['backfill','reconcile'] = 'backfill'
    full_reconcile: bool = False


@router.post('/{pipeline_id}/runs',status_code=202)
def enqueue(pipeline_id: UUID,body: RunInput,actor=Depends(integrator)) -> dict[str, UUID]:
    with transaction(body.tenant_id) as db:
        p = db.execute(text('SELECT * FROM bi.sync_pipelines WHERE tenant_id=:tenant AND id=:id FOR UPDATE'),{'tenant':body.tenant_id,'id':pipeline_id}).mappings().first()
        if not p:
            deny('RESOURCE_NOT_FOUND',404)
        if p['status']!='active':
            deny('PIPELINE_NOT_ACTIVE',409)
        existing = db.execute(text("SELECT id FROM bi.sync_runs WHERE tenant_id=:tenant AND pipeline_id=:id AND status IN ('queued','running') ORDER BY created_at LIMIT 1"),{'tenant':body.tenant_id,'id':pipeline_id}).scalar()
        if existing:
            return {'id':existing}
        run = db.execute(text('''INSERT INTO bi.sync_runs(tenant_id,pipeline_id,data_source_id,run_key,run_type,full_reconcile)
          VALUES(:tenant,:pipeline,:source,:key,:kind,:full) RETURNING id'''),
          dict(tenant=body.tenant_id,pipeline=pipeline_id,source=p['data_source_id'],key=str(uuid4()),kind=body.run_type,full=body.full_reconcile)).scalar_one()
        audit(db,actor['user_id'],'pipeline.enqueue',run)
        return {'id':run}


@router.get('/{pipeline_id}/runs')
def run_history(pipeline_id: UUID, tenant_id: UUID, actor=Depends(integrator)) -> list[dict]:
    with transaction(tenant_id) as db:
        if not db.execute(text('SELECT id FROM bi.sync_pipelines WHERE tenant_id=:tenant AND id=:id'),
                          {'tenant':tenant_id,'id':pipeline_id}).first():
            deny('RESOURCE_NOT_FOUND',404)
        return list(db.execute(text('''SELECT id,status,run_type,processed_rows,upserted_rows,
          quarantined_rows,error_code,created_at,started_at,finished_at FROM bi.sync_runs
          WHERE tenant_id=:tenant AND pipeline_id=:id ORDER BY created_at DESC LIMIT 50'''),
          {'tenant':tenant_id,'id':pipeline_id}).mappings())


class PipelineEdit(StrictModel):
    tenant_id: UUID
    status: Literal['active','paused']


@router.patch('/{pipeline_id}',response_model=PipelineSummary)
def edit(pipeline_id: UUID,body: PipelineEdit,actor=Depends(integrator)):
    with transaction(body.tenant_id) as db:
        row = db.execute(text('UPDATE bi.sync_pipelines SET status=:status WHERE tenant_id=:tenant_id AND id=:id RETURNING *'),body.model_dump() | {'id':pipeline_id}).mappings().first()
        if not row:
            deny('RESOURCE_NOT_FOUND',404)
        audit(db,actor['user_id'],'pipeline.status',pipeline_id)
        return dict(row)


class SyncStatus(BaseModel):
    id: UUID
    pipeline_key: str
    status: str
    data_as_of: datetime | None
    last_success_at: datetime | None
    last_error_code: str | None
    freshness: Literal['healthy','stale','failed','unknown']


@tenant_router.get('',response_model=list[SyncStatus])
def status(tenant_id: UUID,identity: VerifiedIdentity=Depends(authenticated_identity)):
    with authorized(identity,tenant_id,'data_status.read') as (db,ctx,scope):
        return list(db.execute(text('''SELECT p.id,p.pipeline_key,p.status,c.data_as_of,c.last_success_at,
          r.error_code AS last_error_code,
          CASE WHEN r.error_code IS NOT NULL OR r.status='failed' THEN 'failed'
            WHEN c.last_success_at IS NULL THEN 'unknown'
            WHEN p.status<>'active' OR c.last_success_at<now()-p.interval_minutes*interval '2 minutes' THEN 'stale'
            ELSE 'healthy' END AS freshness
          FROM bi.sync_pipelines p LEFT JOIN bi.sync_checkpoints c ON c.tenant_id=p.tenant_id AND c.pipeline_id=p.id
          LEFT JOIN LATERAL(SELECT status,error_code FROM bi.sync_runs WHERE tenant_id=p.tenant_id AND pipeline_id=p.id
            ORDER BY created_at DESC LIMIT 1) r ON true WHERE p.tenant_id=:tenant ORDER BY p.pipeline_key LIMIT 100'''),{'tenant':tenant_id}).mappings())
