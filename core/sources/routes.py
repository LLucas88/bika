from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text

from core.authz.identity import VerifiedIdentity, authenticated_identity
from core.authz.oidc import deny
from core.authz.platform import platform_identity
from core.sources.service import transaction, audit, reader_for, connection, route_rows, quarantine, pause_source
from core.sources.reader import SourceError
import json

router = APIRouter(prefix='/api/platform/v1/source-connections')


class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ConnectionInput(StrictModel):
    connection_key: str = Field(min_length=1, max_length=100, pattern=r'^[a-zA-Z0-9_-]+$')
    display_name: str = Field(min_length=1, max_length=100)
    engine: Literal['postgresql', 'mysql']
    scope_mode: Literal['shared', 'dedicated']
    dedicated_tenant_id: UUID | None = None
    endpoint_ref: str = Field(min_length=1, max_length=100)
    secret_ref: str = Field(min_length=1, max_length=100)

    @model_validator(mode='after')
    def scope(self):
        if (self.scope_mode == 'dedicated') != (self.dedicated_tenant_id is not None):
            raise ValueError('Dedicated connection requires exactly one tenant')
        return self


class ConnectionSummary(BaseModel):
    id: UUID
    connection_key: str
    display_name: str
    engine: str
    scope_mode: str
    dedicated_tenant_id: UUID | None
    status: str
    last_error_code: str | None


def integrator(identity: VerifiedIdentity = Depends(authenticated_identity)):
    actor = platform_identity(identity)
    if actor['platform_role'] not in ('platform_owner', 'data_integrator'):
        deny('ACTION_DENIED', 403)
    return actor


@router.post('', response_model=ConnectionSummary, status_code=201)
def create(body: ConnectionInput, actor=Depends(integrator)):
    values = body.model_dump()
    reader_for(values, require_approval=False)
    with transaction() as db:
        row = db.execute(text('''INSERT INTO bi_platform.source_connections
          (connection_key,display_name,engine,scope_mode,dedicated_tenant_id,endpoint_ref,secret_ref)
          VALUES (:connection_key,:display_name,:engine,:scope_mode,:dedicated_tenant_id,:endpoint_ref,:secret_ref) RETURNING *'''), values).mappings().one()
        audit(db, actor['user_id'], 'source.create', row['id'])
        return dict(row)


@router.get('', response_model=list[ConnectionSummary])
def listing(actor=Depends(integrator)):
    with transaction() as db:
        return list(db.execute(text('SELECT * FROM bi_platform.source_connections ORDER BY created_at DESC LIMIT 100')).mappings())


@router.post('/{connection_id}/approve', response_model=ConnectionSummary)
def approve(connection_id: UUID, actor=Depends(integrator)):
    if actor['platform_role'] != 'platform_owner':
        deny('APPROVER_REQUIRED', 403)
    failure=None
    with transaction() as db:
        row = connection(db, connection_id, True)
        try:
            reader, fingerprint = reader_for(row, require_approval=False)
            reader.discover()
            fingerprint += ':' + reader.schema_fingerprint()
            result = db.execute(text("""UPDATE bi_platform.source_connections SET status='active',approved_config_hash=:hash,
              approved_by=:actor,last_error_code=NULL,updated_at=now() WHERE id=:id RETURNING *"""),
              {'hash':fingerprint, 'actor':actor['user_id'], 'id':connection_id}).mappings().one()
            audit(db, actor['user_id'], 'source.approve', connection_id)
        except SourceError as exc:
            failure=exc
            pause_source(db,connection_id,exc.code)
            quarantine(db,connection_id,{'operation':'approve'},exc.code)
            audit(db,actor['user_id'],'source.approval_failed',connection_id,'error')
    if failure:
        raise failure
    return dict(result)


class ConnectionEdit(StrictModel):
    display_name: str = Field(min_length=1, max_length=100)
    endpoint_ref: str = Field(min_length=1, max_length=100)
    secret_ref: str = Field(min_length=1, max_length=100)


@router.patch('/{connection_id}', response_model=ConnectionSummary)
def edit(connection_id: UUID, body: ConnectionEdit, actor=Depends(integrator)):
    with transaction() as db:
        row = connection(db, connection_id, True)
        reader_for(dict(row) | body.model_dump(), require_approval=False)
        result = db.execute(text("""UPDATE bi_platform.source_connections SET display_name=:display_name,
          endpoint_ref=:endpoint_ref,secret_ref=:secret_ref,status='disabled',approved_config_hash=NULL,approved_by=NULL,
          updated_at=now() WHERE id=:id RETURNING *"""), body.model_dump() | {'id':connection_id}).mappings().one()
        audit(db, actor['user_id'], 'source.edit_reapproval_required', connection_id)
        return dict(result)


@router.post('/{connection_id}/disable', response_model=ConnectionSummary)
def disable(connection_id: UUID, actor=Depends(integrator)):
    with transaction() as db:
        connection(db, connection_id, True)
        result = db.execute(text("UPDATE bi_platform.source_connections SET status='disabled',approved_config_hash=NULL,approved_by=NULL WHERE id=:id RETURNING *"), {'id':connection_id}).mappings().one()
        audit(db, actor['user_id'], 'source.disable', connection_id)
        return dict(result)


@router.delete('/{connection_id}')
def remove(connection_id: UUID, actor=Depends(integrator)) -> dict[str, bool]:
    if actor['platform_role']!='platform_owner':
        deny('APPROVER_REQUIRED', 403)
    with transaction() as db:
        row = connection(db, connection_id, True)
        if row['status']!='disabled':
            deny('DISABLE_BEFORE_DELETE', 409)
        audit(db, actor['user_id'], 'source.delete', connection_id)
        db.execute(text('DELETE FROM bi_platform.source_connections WHERE id=:id'), {'id':connection_id})
        return {'deleted':True}


@router.post('/{connection_id}/discover')
def discover(connection_id: UUID, actor=Depends(integrator)) -> dict[str, dict[str, str]]:
    failure=None
    with transaction() as db:
        source = connection(db, connection_id, True)
        try:
            reader, _ = reader_for(source)
            result = reader.discover()
            audit(db, actor['user_id'], 'source.discover', connection_id)
        except SourceError as exc:
            failure=exc
            if source['status']=='active':
                pause_source(db,connection_id,exc.code)
                quarantine(db,connection_id,{'operation':'discover'},exc.code)
                audit(db,actor['user_id'],'source.discovery_failed',connection_id,'error')
    if failure:
        raise failure
    return result


class RouteInput(StrictModel):
    tenant_id: UUID
    external_org_key: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)


class RouteSummary(BaseModel):
    id: UUID
    tenant_id: UUID
    data_source_id: UUID
    external_org_key: str
    status: str


@router.post('/{connection_id}/routes', response_model=RouteSummary, status_code=201)
def add_route(connection_id: UUID, body: RouteInput, actor=Depends(integrator)):
    with transaction(body.tenant_id) as db:
        source = connection(db, connection_id, True)
        if source['scope_mode']=='dedicated' and source['dedicated_tenant_id'] != body.tenant_id:
            deny('DEDICATED_TENANT_MISMATCH', 409)
        if not db.execute(text("SELECT id FROM bi.tenants WHERE id=:id AND status='active'"), {'id':body.tenant_id}).scalar():
            deny('TENANT_UNAVAILABLE', 404)
        data_source = db.execute(text('''INSERT INTO bi.data_sources(tenant_id,connection_id,name)
          VALUES (:tenant,:connection,:name) ON CONFLICT (tenant_id,connection_id) DO UPDATE SET name=bi.data_sources.name RETURNING id'''),
          {'tenant':body.tenant_id, 'connection':connection_id, 'name':body.name}).scalar_one()
        result = db.execute(text('''INSERT INTO bi_platform.source_tenant_routes(connection_id,tenant_id,data_source_id,external_org_key)
          VALUES (:connection,:tenant,:source,:org) RETURNING *'''),
          {'connection':connection_id,'tenant':body.tenant_id,'source':data_source,'org':body.external_org_key}).mappings().one()
        audit(db, actor['user_id'], 'route.create', connection_id)
        return dict(result)


@router.get('/{connection_id}/routes', response_model=list[RouteSummary])
def routes(connection_id: UUID, actor=Depends(integrator)):
    with transaction() as db:
        connection(db, connection_id)
        return list(db.execute(text('SELECT * FROM bi_platform.source_tenant_routes WHERE connection_id=:id ORDER BY created_at LIMIT 100'), {'id':connection_id}).mappings())


class MappingInput(StrictModel):
    tenant_id: UUID
    data_source_id: UUID
    external_org_key: str = Field(min_length=1, max_length=128)
    external_store_key: str = Field(min_length=1, max_length=128)
    brand_id: UUID
    store_id: UUID


@router.get('/{connection_id}/store-mappings')
def mappings(connection_id: UUID, tenant_id: UUID, actor=Depends(integrator)):
    with transaction(tenant_id) as db:
        connection(db, connection_id)
        return list(db.execute(text('''SELECT id,tenant_id,data_source_id,external_org_key,external_store_key,
          brand_id,store_id,status FROM bi.source_store_mappings WHERE tenant_id=:tenant AND data_source_id IN
          (SELECT id FROM bi.data_sources WHERE tenant_id=:tenant AND connection_id=:connection)
          ORDER BY external_org_key,external_store_key LIMIT 500'''),
          {'tenant': tenant_id, 'connection': connection_id}).mappings())


def binding(db, connection_id, tenant_id, data_source_id):
    if not db.execute(text('SELECT id FROM bi.data_sources WHERE tenant_id=:tenant AND id=:source AND connection_id=:connection'),
                      {'tenant':tenant_id,'source':data_source_id,'connection':connection_id}).scalar():
        deny('SOURCE_BINDING_NOT_FOUND', 404)


@router.post('/{connection_id}/store-mappings', status_code=201)
def add_mapping(connection_id: UUID, body: MappingInput, actor=Depends(integrator)) -> dict[str, UUID]:
    conflict = False
    with transaction(body.tenant_id) as db:
        connection(db, connection_id, True)
        binding(db, connection_id, body.tenant_id, body.data_source_id)
        existing = db.execute(text('''SELECT id,brand_id,store_id FROM bi.source_store_mappings WHERE tenant_id=:tenant_id
          AND data_source_id=:data_source_id AND external_org_key=:external_org_key AND external_store_key=:external_store_key'''), body.model_dump()).first()
        if existing and (existing.brand_id,existing.store_id)!=(body.brand_id,body.store_id):
            quarantine(db,connection_id,body.model_dump(mode='json'),'STORE_MAPPING_CONFLICT')
            db.execute(text("UPDATE bi.source_store_mappings SET status='disabled' WHERE tenant_id=:tenant AND id=:id"), {'tenant':body.tenant_id,'id':existing.id})
            audit(db,actor['user_id'],'store_mapping.conflict',connection_id,'denied')
            conflict=True
        elif existing:
            result=existing.id
        else:
            result = db.execute(text('''INSERT INTO bi.source_store_mappings
              (tenant_id,data_source_id,external_org_key,external_store_key,brand_id,store_id)
              VALUES (:tenant_id,:data_source_id,:external_org_key,:external_store_key,:brand_id,:store_id) RETURNING id'''), body.model_dump()).scalar_one()
            audit(db, actor['user_id'], 'store_mapping.create', connection_id)
    if conflict:
        deny('STORE_MAPPING_CONFLICT',409)
    return {'id':result}


class FieldInput(StrictModel):
    source_column: str = Field(pattern=r'^[A-Za-z_][A-Za-z0-9_]{0,62}$')
    canonical_column: str = Field(pattern=r'^[A-Za-z_][A-Za-z0-9_]{0,62}$')
    logical_type: Literal['string','integer','decimal','timestamp','date','boolean']
    masking: Literal['none','omit','sha256']


class DatasetInput(StrictModel):
    tenant_id: UUID
    data_source_id: UUID
    name: str = Field(min_length=1, max_length=100)
    entity_type: Literal['order_detail','store_day_aggregate']
    relation: str = Field(max_length=127)
    primary_key: str
    organization_column: str
    store_column: str
    updated_at_column: str | None = None
    reliable_updated_at: bool = False
    fields: list[FieldInput] = Field(min_length=3, max_length=100)


class DatasetSummary(BaseModel):
    id: UUID
    tenant_id: UUID
    name: str
    entity_type: str
    schema_version: int
    status: str
    last_error_code: str | None


def dataset_contract(body, reader):
    schema = reader.discover().get(body.relation, {})
    fields = {f.source_column:f.logical_type for f in body.fields}
    if len(fields)!=len(body.fields) or len({f.canonical_column for f in body.fields})!=len(body.fields):
        deny('DUPLICATE_FIELD', 422)
    required = {body.primary_key, body.organization_column, body.store_column}
    if body.updated_at_column:
        required.add(body.updated_at_column)
    if not required <= fields.keys() or any(schema.get(col)!=kind for col,kind in fields.items()):
        deny('DATASET_FIELDS_NOT_APPROVED', 422)
    if body.reliable_updated_at and (not body.updated_at_column or fields.get(body.updated_at_column)!='timestamp'):
        deny('RELIABLE_CURSOR_REQUIRED', 422)
    reader.verify_primary_key(body.relation, body.primary_key)
    return body.model_dump(mode='json', exclude={'tenant_id','data_source_id','name','entity_type'})


@router.post('/{connection_id}/datasets', response_model=DatasetSummary, status_code=201)
def add_dataset(connection_id: UUID, body: DatasetInput, actor=Depends(integrator)):
    with transaction(body.tenant_id) as db:
        source = connection(db, connection_id, True)
        binding(db, connection_id, body.tenant_id, body.data_source_id)
        reader, _ = reader_for(source)
        contract = dataset_contract(body, reader)
        result = db.execute(text('''INSERT INTO bi.datasets(tenant_id,data_source_id,name,entity_type,source_contract,status)
          VALUES (:tenant,:source,:name,:grain,CAST(:contract AS jsonb),'active') RETURNING *'''),
          {'tenant':body.tenant_id,'source':body.data_source_id,'name':body.name,'grain':body.entity_type,'contract':json.dumps(contract)}).mappings().one()
        for field in body.fields:
            db.execute(text('''INSERT INTO bi.dataset_fields(tenant_id,dataset_id,source_column,canonical_column,logical_type,transform_options)
              VALUES (:tenant,:dataset,:source,:canonical,:kind,CAST(:options AS jsonb))'''),
              {'tenant':body.tenant_id,'dataset':result['id'],'source':field.source_column,'canonical':field.canonical_column,
               'kind':field.logical_type,'options':json.dumps({'masking':field.masking})})
        audit(db, actor['user_id'], 'dataset.create', connection_id)
        return dict(result)


@router.get('/{connection_id}/datasets', response_model=list[DatasetSummary])
def datasets(connection_id: UUID, tenant_id: UUID, actor=Depends(integrator)):
    with transaction(tenant_id) as db:
        connection(db,connection_id)
        return list(db.execute(text('''SELECT d.* FROM bi.datasets d JOIN bi.data_sources s
          ON s.tenant_id=d.tenant_id AND s.id=d.data_source_id WHERE d.tenant_id=:tenant AND s.connection_id=:id ORDER BY d.name LIMIT 100'''),
          {'tenant':tenant_id,'id':connection_id}).mappings())


@router.patch('/{connection_id}/datasets/{dataset_id}', response_model=DatasetSummary)
def edit_dataset(connection_id: UUID, dataset_id: UUID, body: DatasetInput, actor=Depends(integrator)):
    with transaction(body.tenant_id) as db:
        source = connection(db,connection_id,True)
        binding(db,connection_id,body.tenant_id,body.data_source_id)
        old = db.execute(text('SELECT data_source_id,entity_type FROM bi.datasets WHERE tenant_id=:tenant AND id=:id FOR UPDATE'),
                         {'tenant':body.tenant_id,'id':dataset_id}).first()
        if not old or old.data_source_id!=body.data_source_id:
            deny('RESOURCE_NOT_FOUND',404)
        if old.entity_type!=body.entity_type:
            deny('GRAIN_CHANGE_REQUIRES_NEW_DATASET',409)
        reader,_=reader_for(source)
        contract=dataset_contract(body,reader)
        result=db.execute(text("""UPDATE bi.datasets SET name=:name,source_contract=CAST(:contract AS jsonb),
          schema_version=schema_version+1,status='active',last_error_code=NULL WHERE id=:id AND tenant_id=:tenant RETURNING *"""),
          {'name':body.name,'contract':json.dumps(contract),'id':dataset_id,'tenant':body.tenant_id}).mappings().one()
        db.execute(text('DELETE FROM bi.dataset_fields WHERE tenant_id=:tenant AND dataset_id=:id'), {'tenant':body.tenant_id,'id':dataset_id})
        for field in body.fields:
            db.execute(text('''INSERT INTO bi.dataset_fields(tenant_id,dataset_id,source_column,canonical_column,logical_type,transform_options)
              VALUES (:tenant,:dataset,:source,:canonical,:kind,CAST(:options AS jsonb))'''),
              {'tenant':body.tenant_id,'dataset':dataset_id,'source':field.source_column,'canonical':field.canonical_column,
               'kind':field.logical_type,'options':json.dumps({'masking':field.masking})})
        db.execute(text("UPDATE bi.sync_pipelines SET status='paused' WHERE tenant_id=:tenant AND dataset_id=:id"), {'tenant':body.tenant_id,'id':dataset_id})
        db.execute(text("UPDATE bi.data_sources SET status='active' WHERE tenant_id=:tenant AND id=:id"), {'tenant':body.tenant_id,'id':body.data_source_id})
        audit(db,actor['user_id'],'dataset.version_changed',connection_id)
        return dict(result)


class TenantInput(StrictModel):
    tenant_id: UUID


class ValidationSummary(BaseModel):
    accepted: int
    quarantined: int
    published: Literal[0] = 0
    bounded_preview: Literal[True] = True


@router.post('/{connection_id}/datasets/{dataset_id}/validate', response_model=ValidationSummary)
def validate(connection_id: UUID, dataset_id: UUID, body: TenantInput, actor=Depends(integrator)):
    failure = None
    with transaction(body.tenant_id) as db:
        source = connection(db, connection_id, True)
        dataset = db.execute(text('SELECT * FROM bi.datasets WHERE tenant_id=:tenant AND id=:id FOR UPDATE'), {'tenant':body.tenant_id, 'id':dataset_id}).mappings().first()
        if not dataset:
            deny('RESOURCE_NOT_FOUND', 404)
        binding(db, connection_id, body.tenant_id, dataset['data_source_id'])
        if dataset['status'] != 'active':
            deny('DATASET_PAUSED', 409)
        contract = dataset['source_contract']
        orgs = tuple(db.execute(text("SELECT external_org_key FROM bi_platform.source_tenant_routes WHERE connection_id=:id AND tenant_id=:tenant AND data_source_id=:source AND status='active'"),
                     {'id':connection_id, 'tenant':body.tenant_id,'source':dataset['data_source_id']}).scalars())
        try:
            reader, _ = reader_for(source)
            rows = reader.preview(contract['relation'], tuple(f['source_column'] for f in contract['fields']),
                                  contract['organization_column'], orgs, 100, contract['primary_key'])
            accepted, rejected = route_rows(db, source, rows, contract['organization_column'], contract['store_column'])
            result = {'accepted':len(accepted), 'quarantined':rejected}
            audit(db, actor['user_id'], 'dataset.validate', connection_id)
        except SourceError as exc:
            failure = exc
            pause_source(db,connection_id,exc.code)
            quarantine(db, connection_id, {'dataset_id':str(dataset_id)}, exc.code)
            audit(db, actor['user_id'], 'dataset.validation_failed', connection_id, 'error')
    if failure:
        raise failure
    return result


class QuarantineSummary(BaseModel):
    id: UUID
    reason_code: str
    status: str


@router.get('/{connection_id}/quarantine', response_model=list[QuarantineSummary])
def quarantine_events(connection_id: UUID, actor=Depends(integrator)):
    with transaction() as db:
        connection(db, connection_id)
        return list(db.execute(text('SELECT id,reason_code,status FROM bi_platform.unrouted_source_events WHERE connection_id=:id ORDER BY created_at DESC LIMIT 100'), {'id':connection_id}).mappings())
