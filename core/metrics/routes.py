"""Tenant APIs for fixed, reviewed metric templates."""
from datetime import date
from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

from core.authz.authorization import authorized
from core.authz.identity import VerifiedIdentity, authenticated_identity
from core.authz.oidc import deny
from core.authz.routes import audit

router = APIRouter(prefix='/api/v1/tenants/{tenant_id}/metrics')

TEMPLATES = {
    'source.record_count': {'label': '源记录数', 'unit': 'records', 'kind': 'count_rows',
                            'required': {'business_date'}},
    'source.net_amount_sum': {'label': '源 net_amount 合计', 'unit': 'source_currency', 'kind': 'sum',
                              'required': {'business_date', 'net_amount', 'currency'}},
}


class MetricInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    metric_key: Literal['source.record_count', 'source.net_amount_sum']
    dataset_id: UUID


class MetricSummary(BaseModel):
    id: UUID
    metric_key: str
    label: str
    unit: str
    version: int
    status: str
    dataset_id: UUID


class VersionInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    dataset_id: UUID


class MetricQuery(BaseModel):
    model_config = ConfigDict(extra='forbid')
    date_from: date
    date_to: date
    dimensions: list[Literal['business_date', 'brand_id', 'store_id', 'currency']] = Field(default_factory=list, max_length=4)
    brand_ids: list[UUID] = Field(default_factory=list, max_length=100)
    store_ids: list[UUID] = Field(default_factory=list, max_length=1000)
    currencies: list[str] = Field(default_factory=list, max_length=20)
    order_by: Literal['dimension', 'value_desc', 'value_asc'] = 'dimension'
    limit: int = Field(default=1000, ge=1, le=1000)

    @model_validator(mode='after')
    def valid_period(self):
        if self.date_to <= self.date_from or (self.date_to - self.date_from).days > 93:
            raise ValueError('date range must be [from,to) and at most 93 days')
        if len(set(self.dimensions)) != len(self.dimensions):
            raise ValueError('dimensions must be unique')
        if any(len(code) != 3 or not code.isascii() or not code.isalpha() or code.upper() != code for code in self.currencies):
            raise ValueError('currency must be an ISO-style three-letter code')
        if len(set(self.currencies)) != len(self.currencies):
            raise ValueError('currencies must be unique')
        return self


class MetricQueryResult(BaseModel):
    metric_id: UUID
    version: int
    data_as_of: datetime | None
    freshness: Literal['healthy', 'stale', 'failed', 'unknown']
    data_status: Literal['has_data', 'no_data']
    timezone: Literal['UTC'] = 'UTC'
    source_of_truth: dict
    rows: list[dict]


def _validate_dataset(db, tenant_id, dataset_id, template_key):
    dataset = db.execute(text('''SELECT id,data_source_id,name,entity_type,status,source_contract FROM bi.datasets
      WHERE tenant_id=:tenant AND id=:dataset'''), {'tenant': tenant_id, 'dataset': dataset_id}).mappings().first()
    if not dataset:
        deny('RESOURCE_NOT_FOUND', 404)
    if dataset['status'] != 'active':
        deny('DATASET_INACTIVE', 409)
    if dataset['entity_type'] not in ('order_detail', 'store_day_aggregate'):
        deny('DATASET_GRAIN_UNSUPPORTED', 422)
    contract = dataset['source_contract']
    fields = {field.get('canonical_column') for field in contract.get('fields', [])
              if field.get('masking') == 'none'}
    if not TEMPLATES[template_key]['required'] <= fields:
        deny('METRIC_FIELDS_UNAVAILABLE', 422)
    return dataset


@router.post('', response_model=MetricSummary, status_code=201)
def create(body: MetricInput, tenant_id: UUID, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, 'metric.manage', write=True) as (db, ctx, _):
        dataset = _validate_dataset(db, tenant_id, body.dataset_id, body.metric_key)
        template = TEMPLATES[body.metric_key]
        existing = db.execute(text('''SELECT id FROM bi.metric_definitions
          WHERE tenant_id=:tenant AND metric_key=:key'''), {'tenant': tenant_id, 'key': body.metric_key}).first()
        if existing:
            deny('METRIC_ALREADY_EXISTS', 409)
        metric_id = db.execute(text('''INSERT INTO bi.metric_definitions(tenant_id,metric_key,label,unit)
          VALUES(:tenant,:key,:label,:unit) RETURNING id'''),
          {'tenant': tenant_id, 'key': body.metric_key, 'label': template['label'], 'unit': template['unit']}).scalar_one()
        db.execute(text('''INSERT INTO bi.metric_versions(tenant_id,metric_id,version,definition)
          VALUES(:tenant,:metric,1,:definition) RETURNING id''').bindparams(
          bindparam('definition', type_=JSONB)),
          {'tenant': tenant_id, 'metric': metric_id, 'definition': {
              'template': template['kind'], 'dataset_id': str(body.dataset_id),
              'entity_type': dataset['entity_type']}}).scalar_one()
        audit(db, ctx, 'metric.create', metric_id)
        return {'id': metric_id, 'metric_key': body.metric_key, 'label': template['label'],
                'unit': template['unit'], 'version': 1, 'status': 'draft', 'dataset_id': body.dataset_id}


@router.get('', response_model=list[MetricSummary])
def listing(tenant_id: UUID, identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, 'metric.read') as (db, _, _):
        rows = db.execute(text('''SELECT m.id,m.metric_key,m.label,m.unit,v.version,v.status,
          (v.definition->>'dataset_id')::uuid AS dataset_id
          FROM bi.metric_definitions m JOIN LATERAL (
            SELECT version,status,definition FROM bi.metric_versions
            WHERE tenant_id=m.tenant_id AND metric_id=m.id
            ORDER BY is_current DESC,version DESC LIMIT 1
          ) v ON true WHERE m.tenant_id=:tenant ORDER BY m.metric_key'''), {'tenant': tenant_id}).mappings()
        return list(rows)


def _metric_version(db, tenant_id, metric_id, version=None, *, current=False):
    where_version = 'AND v.is_current=true' if current else 'AND v.version=:version'
    params = {'tenant': tenant_id, 'metric': metric_id}
    if not current:
        params['version'] = version
    row = db.execute(text(f'''SELECT m.id,m.metric_key,m.label,m.unit,v.version,v.status,v.is_current,v.definition
      FROM bi.metric_definitions m JOIN bi.metric_versions v
        ON v.tenant_id=m.tenant_id AND v.metric_id=m.id
      WHERE m.tenant_id=:tenant AND m.id=:metric {where_version}'''), params).mappings().first()
    if not row:
        deny('RESOURCE_NOT_FOUND', 404)
    return row


@router.post('/{metric_id}/versions', status_code=201)
def create_version(metric_id: UUID, body: VersionInput, tenant_id: UUID,
                   identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, 'metric.manage', write=True) as (db, ctx, _):
        metric = db.execute(text('SELECT metric_key FROM bi.metric_definitions WHERE tenant_id=:tenant AND id=:id'),
                            {'tenant': tenant_id, 'id': metric_id}).first()
        if not metric:
            deny('RESOURCE_NOT_FOUND', 404)
        dataset = _validate_dataset(db, tenant_id, body.dataset_id, metric.metric_key)
        latest = db.scalar(text('SELECT COALESCE(max(version),0) FROM bi.metric_versions WHERE tenant_id=:tenant AND metric_id=:id'),
                           {'tenant': tenant_id, 'id': metric_id})
        version = latest + 1
        db.execute(text('''INSERT INTO bi.metric_versions(tenant_id,metric_id,version,definition)
          VALUES(:tenant,:metric,:version,:definition)''').bindparams(bindparam('definition', type_=JSONB)),
          {'tenant': tenant_id, 'metric': metric_id, 'version': version, 'definition': {
              'template': TEMPLATES[metric.metric_key]['kind'], 'dataset_id': str(body.dataset_id),
              'entity_type': dataset['entity_type']}})
        audit(db, ctx, 'metric.version.create', metric_id)
        return {'metric_id': metric_id, 'version': version, 'status': 'draft', 'dataset_id': body.dataset_id}


@router.post('/{metric_id}/versions/{version}/publish')
def publish_version(metric_id: UUID, version: int, tenant_id: UUID,
                    identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, 'metric.publish', write=True) as (db, ctx, _):
        row = _metric_version(db, tenant_id, metric_id, version)
        if row['status'] != 'draft':
            deny('METRIC_VERSION_IMMUTABLE', 409)
        dataset_id = UUID(row['definition']['dataset_id'])
        _validate_dataset(db, tenant_id, dataset_id, row['metric_key'])
        db.execute(text('''UPDATE bi.metric_versions SET is_current=false
          WHERE tenant_id=:tenant AND metric_id=:metric AND is_current=true'''),
          {'tenant': tenant_id, 'metric': metric_id})
        db.execute(text('''UPDATE bi.metric_versions SET status='published',is_current=true,published_at=now()
          WHERE tenant_id=:tenant AND metric_id=:metric AND version=:version'''),
          {'tenant': tenant_id, 'metric': metric_id, 'version': version})
        audit(db, ctx, 'metric.version.publish', metric_id)
        return {'metric_id': metric_id, 'version': version, 'status': 'published', 'dataset_id': dataset_id}


@router.post('/{metric_id}/query', response_model=MetricQueryResult)
def query_metric(metric_id: UUID, body: MetricQuery, tenant_id: UUID,
                 identity: VerifiedIdentity = Depends(authenticated_identity)):
    with authorized(identity, tenant_id, 'data.query') as (db, _, scope):
        metric = _metric_version(db, tenant_id, metric_id, current=True)
        if metric['status'] != 'published':
            deny('METRIC_NOT_PUBLISHED', 409)
        definition = metric['definition']
        dataset = _validate_dataset(db, tenant_id, UUID(definition['dataset_id']), metric['metric_key'])
        if metric['metric_key'] == 'source.net_amount_sum' and 'currency' not in body.dimensions and len(body.currencies) != 1:
            deny('CURRENCY_SCOPE_REQUIRED', 422)
        available_brands = set(scope.brands)
        if scope.stores:
            available_brands |= set(db.execute(text('SELECT brand_id FROM bi.stores WHERE id=ANY(:stores)'),
                                              {'stores': list(scope.stores)}).scalars())
        if not set(body.store_ids) <= scope.stores or not set(body.brand_ids) <= available_brands:
            deny('STORE_SCOPE_DENIED', 403)
        stores = set(scope.stores)
        if body.store_ids:
            stores &= set(body.store_ids)
        if body.brand_ids:
            stores &= set(db.execute(text('SELECT id FROM bi.stores WHERE brand_id=ANY(:brands)'),
                                     {'brands': list(body.brand_ids)}).scalars())
        if not stores:
            return {'metric_id': metric_id, 'version': metric['version'], 'data_as_of': None,
                    'freshness': 'unknown', 'data_status': 'no_data', 'timezone': 'UTC',
                    'source_of_truth': {'dataset_id': dataset['id'],
                    'dataset_name': dataset['name'], 'entity_type': dataset['entity_type']}, 'rows': []}
        currencies = body.currencies
        table = {'order_detail': 'bi.fact_orders', 'store_day_aggregate': 'bi.fact_store_day'}[dataset['entity_type']]
        expressions = {'business_date': 'f.business_date', 'brand_id': 'f.brand_id',
                       'store_id': 'f.store_id', 'currency': 'f.currency'}
        group = [expressions[dimension] for dimension in body.dimensions]
        select = ([f'{expressions[dimension]} AS {dimension}' for dimension in body.dimensions])
        select.append("count(*)::bigint AS value" if metric['metric_key'] == 'source.record_count'
                      else 'sum(f.net_amount)::numeric(30,2) AS value')
        groups = ' GROUP BY ' + ','.join(group) if group else ''
        ordering = (' ORDER BY value DESC' if body.order_by == 'value_desc' else
                    ' ORDER BY value ASC' if body.order_by == 'value_asc' else
                    ' ORDER BY ' + ','.join(group)) if group else ''
        rows = db.execute(text(f'''SELECT {','.join(select)} FROM {table} f
          WHERE f.tenant_id=:tenant AND f.data_source_id=:data_source
            AND f.sync_pipeline_id IN (SELECT id FROM bi.sync_pipelines
              WHERE tenant_id=:tenant AND dataset_id=:dataset AND data_source_id=:data_source)
            AND f.store_id=ANY(:stores) AND f.business_date>=:date_from
            AND f.business_date<:date_to AND f.is_deleted IS NOT TRUE
            AND (cardinality(CAST(:brands AS uuid[]))=0 OR f.brand_id=ANY(:brands))
            AND (cardinality(CAST(:currencies AS text[]))=0 OR f.currency=ANY(:currencies))
          {groups}{ordering} LIMIT :limit'''), {'tenant': tenant_id, 'data_source': dataset['data_source_id'],
          'dataset': UUID(definition['dataset_id']), 'stores': list(stores),
          'date_from': body.date_from, 'date_to': body.date_to, 'brands': list(body.brand_ids),
          'currencies': currencies, 'limit': body.limit}).mappings().all()
        pipeline = db.execute(text('''SELECT c.data_as_of,
          CASE WHEN r.status='failed' OR r.error_code IS NOT NULL THEN 'failed'
            WHEN c.last_success_at IS NULL THEN 'unknown'
            WHEN p.status<>'active' OR c.last_success_at<now()-p.interval_minutes*interval '2 minutes' THEN 'stale'
            ELSE 'healthy' END AS freshness
          FROM bi.sync_pipelines p LEFT JOIN bi.sync_checkpoints c
            ON c.tenant_id=p.tenant_id AND c.pipeline_id=p.id
          LEFT JOIN LATERAL(SELECT status,error_code FROM bi.sync_runs WHERE tenant_id=p.tenant_id AND pipeline_id=p.id
            ORDER BY created_at DESC LIMIT 1) r ON true
          WHERE p.tenant_id=:tenant AND p.dataset_id=:dataset ORDER BY c.last_success_at DESC NULLS LAST LIMIT 1'''),
          {'tenant': tenant_id, 'dataset': UUID(definition['dataset_id'])}).mappings().first()
        result_rows = []
        for row in rows:
            item = {key: (value.isoformat() if isinstance(value, date) else str(value) if isinstance(value, Decimal) else str(value) if isinstance(value, UUID) else value)
                    for key, value in row.items()}
            result_rows.append(item)
        return {'metric_id': metric_id, 'version': metric['version'],
                'data_as_of': pipeline['data_as_of'] if pipeline else None,
                'freshness': pipeline['freshness'] if pipeline else 'unknown',
                'data_status': 'has_data' if result_rows else 'no_data', 'timezone': 'UTC',
                'source_of_truth': {'dataset_id': dataset['id'], 'dataset_name': dataset['name'],
                                    'entity_type': dataset['entity_type']}, 'rows': result_rows}
