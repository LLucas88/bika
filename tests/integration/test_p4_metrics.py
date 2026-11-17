from datetime import date, datetime, timezone
from decimal import Decimal
import os
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb
import pytest

from conftest import insert
from test_p1_security import headers, security as _security

security = _security


def metric_dataset(state, label='A', grain='order_detail'):
    tenant = state[label]['tenant']
    brand = state[label]['brands'][0]
    store = state[label]['stores'][0]
    with sql_connection() as db:
        connection = insert(db, 'bi_platform.source_connections', dict(
            connection_key=uuid4().hex, display_name='P4 synthetic', engine='postgresql',
            scope_mode='shared', endpoint_ref='test:synthetic', secret_ref='test:synthetic', status='active'))['id']
        source = insert(db, 'bi.data_sources', dict(tenant_id=tenant, connection_id=connection,
            name='P4 synthetic', status='active'))['id']
        insert(db, 'bi_platform.source_tenant_routes', dict(tenant_id=tenant, connection_id=connection,
            data_source_id=source, external_org_key='org-1'))
        insert(db, 'bi.source_store_mappings', dict(tenant_id=tenant, data_source_id=source,
            external_org_key='org-1', external_store_key='store-1', brand_id=brand, store_id=store))
        fields = [
            {'source_column': 'business_date', 'canonical_column': 'business_date', 'logical_type': 'date', 'masking': 'none'},
            {'source_column': 'org_key', 'canonical_column': 'external_org_key', 'logical_type': 'string', 'masking': 'none'},
            {'source_column': 'store_key', 'canonical_column': 'external_store_key', 'logical_type': 'string', 'masking': 'none'},
            {'source_column': 'amount', 'canonical_column': 'net_amount', 'logical_type': 'decimal', 'masking': 'none'},
            {'source_column': 'currency', 'canonical_column': 'currency', 'logical_type': 'string', 'masking': 'none'},
        ]
        dataset = insert(db, 'bi.datasets', dict(tenant_id=tenant, data_source_id=source,
            name='P4 synthetic', entity_type=grain, status='active',
            source_contract={'relation': 'synthetic.metrics', 'primary_key': 'id', 'fields': fields}))['id']
        pipeline = insert(db, 'bi.sync_pipelines', dict(tenant_id=tenant, dataset_id=dataset,
            data_source_id=source, pipeline_key='p4-' + uuid4().hex, source_relation='synthetic.metrics',
            source_org_column='org_key', cursor_column='updated_at', primary_key_column='id', status='active'))['id']
        run = insert(db, 'bi.sync_runs', dict(tenant_id=tenant, pipeline_id=pipeline,
            data_source_id=source, run_key=uuid4().hex, run_type='initial', status='succeeded'))['id']
        insert(db, 'bi.sync_checkpoints', dict(tenant_id=tenant, pipeline_id=pipeline,
            cursor_value={}, version=1, last_success_at=datetime.now(timezone.utc),
            data_as_of=datetime.now(timezone.utc)))
        amounts = (Decimal('12.34'), Decimal('5.00')) if grain == 'order_detail' else (Decimal('17.34'),)
        for index, amount in enumerate(amounts, start=1):
            fact = dict(tenant_id=tenant, brand_id=brand, store_id=store, data_source_id=source,
                external_org_key='org-1', external_store_key='store-1', last_sync_run_id=run,
                business_date=date(2026, 10, 1), currency='CNY', net_amount=amount,
                source_updated_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
                is_deleted=False, source_row_hash=f'p4-hash-{index}', source_pk=str(index),
                sync_pipeline_id=pipeline)
            if grain == 'order_detail':
                insert(db, 'bi.fact_orders', fact | dict(external_order_id=f'p4-order-{index}', status='valid'))
            else:
                insert(db, 'bi.fact_store_day', fact | dict(valid_orders=2))
    return {'tenant': tenant, 'dataset': dataset, 'pipeline': pipeline,
            'brand': brand, 'store': store, 'source': source, 'connection': connection, 'grain': grain}


def sql_connection():
    import os
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(os.environ['ADMIN_DSN'], row_factory=dict_row)


def test_tenant_can_create_and_list_only_supported_metric_templates(security):
    state = security
    case = metric_dataset(state)
    assert state['login']().status_code == 303
    url = f"/api/v1/tenants/{case['tenant']}/metrics"
    response = state['client'].post(url, headers=headers(state), json={
        'metric_key': 'source.net_amount_sum', 'dataset_id': str(case['dataset'])})
    assert response.status_code == 201, response.text
    assert response.json()['status'] == 'draft'
    listed = state['client'].get(url)
    assert listed.status_code == 200
    assert [item['metric_key'] for item in listed.json()] == ['source.net_amount_sum']
    unsupported = state['client'].post(url, headers=headers(state), json={
        'metric_key': 'aov', 'dataset_id': str(case['dataset'])})
    assert unsupported.status_code == 422


def test_published_metric_versions_are_immutable_and_current_version_is_listed(security):
    state = security
    case = metric_dataset(state)
    assert state['login']().status_code == 303
    root = f"/api/v1/tenants/{case['tenant']}/metrics"
    created = state['client'].post(root, headers=headers(state), json={
        'metric_key': 'source.record_count', 'dataset_id': str(case['dataset'])})
    assert created.status_code == 201, created.text
    metric_id = created.json()['id']
    published = state['client'].post(f'{root}/{metric_id}/versions/1/publish', headers=headers(state))
    assert published.status_code == 200, published.text
    assert published.json()['status'] == 'published'
    with psycopg.connect(os.environ['TEST_API_DSN']) as db:
        db.execute('SELECT set_config(\'app.tenant_id\',%s,true)', (str(case['tenant']),))
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute('UPDATE bi.metric_versions SET definition=%s WHERE tenant_id=%s AND metric_id=%s AND version=1',
                       (Jsonb({'template': 'tampered'}), case['tenant'], metric_id))
    with psycopg.connect(os.environ['TEST_API_DSN']) as db:
        db.execute('SELECT set_config(\'app.tenant_id\',%s,true)', (str(case['tenant']),))
        with pytest.raises(psycopg.errors.CheckViolation):
            db.execute("UPDATE bi.metric_versions SET status='draft' WHERE tenant_id=%s AND metric_id=%s AND version=1",
                       (case['tenant'], metric_id))
    next_version = state['client'].post(f'{root}/{metric_id}/versions', headers=headers(state), json={
        'dataset_id': str(case['dataset'])})
    assert next_version.status_code == 201, next_version.text
    assert next_version.json()['version'] == 2
    assert next_version.json()['status'] == 'draft'
    assert state['client'].get(root).json()[0]['version'] == 1
    published_v2 = state['client'].post(f'{root}/{metric_id}/versions/2/publish', headers=headers(state))
    assert published_v2.status_code == 200
    current = state['client'].get(root).json()[0]
    assert (current['version'], current['status']) == (2, 'published')


def test_published_metric_query_uses_fixed_grain_currency_and_authorized_scope(security):
    state = security
    case = metric_dataset(state)
    assert state['login']().status_code == 303
    root = f"/api/v1/tenants/{case['tenant']}/metrics"
    metric = state['client'].post(root, headers=headers(state), json={
        'metric_key': 'source.net_amount_sum', 'dataset_id': str(case['dataset'])}).json()
    published = state['client'].post(f"{root}/{metric['id']}/versions/1/publish", headers=headers(state))
    assert published.status_code == 200
    query = state['client'].post(f"{root}/{metric['id']}/query", headers=headers(state), json={
        'date_from': '2026-10-01', 'date_to': '2026-10-02',
        'dimensions': ['business_date', 'brand_id', 'store_id', 'currency']})
    assert query.status_code == 200, query.text
    result = query.json()
    assert result['freshness'] == 'healthy'
    assert result['data_status'] == 'has_data'
    assert result['timezone'] == 'UTC'
    assert result['source_of_truth'] == {'dataset_id': str(case['dataset']),
                                         'dataset_name': 'P4 synthetic', 'entity_type': 'order_detail'}
    assert len(result['rows']) == 1
    with sql_connection() as db:
        baseline = db.execute('''SELECT sum(net_amount) AS total FROM bi.fact_orders
          WHERE tenant_id=%s AND data_source_id=%s AND sync_pipeline_id=%s AND store_id=%s
            AND business_date >= %s AND business_date < %s AND is_deleted=false''',
          (case['tenant'], case['source'], case['pipeline'], case['store'],
           date(2026, 10, 1), date(2026, 10, 2))).fetchone()['total']
    assert result['rows'][0]['value'] == str(baseline)
    assert result['rows'][0] == {'business_date': '2026-10-01', 'brand_id': str(case['brand']),
                                 'store_id': str(case['store']), 'currency': 'CNY', 'value': '17.34'}
    missing_currency = state['client'].post(f"{root}/{metric['id']}/query", headers=headers(state), json={
        'date_from': '2026-10-01', 'date_to': '2026-10-02', 'dimensions': ['business_date']})
    assert missing_currency.status_code == 422
    injection = state['client'].post(f"{root}/{metric['id']}/query", headers=headers(state), json={
        'date_from': '2026-10-01', 'date_to': '2026-10-02', 'dimensions': ['business_date;drop table bi.fact_orders']})
    assert injection.status_code == 422
    oversized = state['client'].post(f"{root}/{metric['id']}/query", headers=headers(state), json={
        'date_from': '2026-01-01', 'date_to': '2026-04-05', 'dimensions': ['business_date'], 'currencies': ['CNY']})
    assert oversized.status_code == 422
    oversized_limit = state['client'].post(f"{root}/{metric['id']}/query", headers=headers(state), json={
        'date_from': '2026-10-01', 'date_to': '2026-10-02', 'dimensions': ['business_date'],
        'currencies': ['CNY'], 'limit': 1001})
    assert oversized_limit.status_code == 422
    no_data = state['client'].post(f"{root}/{metric['id']}/query", headers=headers(state), json={
        'date_from': '2026-10-02', 'date_to': '2026-10-03', 'dimensions': ['business_date'],
        'currencies': ['CNY']})
    assert no_data.status_code == 200
    assert no_data.json()['data_status'] == 'no_data'
    assert no_data.json()['rows'] == []
    cross_brand = state['client'].post(f"{root}/{metric['id']}/query", headers=headers(state), json={
        'date_from': '2026-10-01', 'date_to': '2026-10-02', 'dimensions': ['business_date'],
        'currencies': ['CNY'], 'brand_ids': [str(state['B']['brands'][0])]})
    assert cross_brand.status_code == 403


def test_query_denies_another_tenant_and_user_without_query_permission(security):
    state = security
    case = metric_dataset(state)
    assert state['login']().status_code == 303
    root = f"/api/v1/tenants/{case['tenant']}/metrics"
    metric = state['client'].post(root, headers=headers(state), json={
        'metric_key': 'source.record_count', 'dataset_id': str(case['dataset'])}).json()
    assert state['client'].post(f"{root}/{metric['id']}/versions/1/publish", headers=headers(state)).status_code == 200
    wrong_tenant = f"/api/v1/tenants/{state['B']['tenant']}/metrics/{metric['id']}/query"
    assert state['client'].post(wrong_tenant, headers=headers(state), json={
        'date_from': '2026-10-01', 'date_to': '2026-10-02'}).status_code == 404
    sql_update = '''UPDATE bi.role_assignments SET role_id=%s,scope_type='brand',brand_id=%s WHERE id=%s'''
    import psycopg
    import os
    with psycopg.connect(os.environ['ADMIN_DSN']) as db:
        db.execute(sql_update, (state['A']['viewer'], state['A']['brands'][0], state['A']['assignment']))
    denied = state['client'].post(f"{root}/{metric['id']}/query", headers=headers(state), json={
        'date_from': '2026-10-01', 'date_to': '2026-10-02'})
    assert denied.status_code == 403


def test_metric_manage_and_publish_are_separate_permissions(security):
    state = security
    case = metric_dataset(state)
    assert state['login']().status_code == 303
    root = f"/api/v1/tenants/{case['tenant']}/metrics"
    metric = state['client'].post(root, headers=headers(state), json={
        'metric_key': 'source.record_count', 'dataset_id': str(case['dataset'])}).json()
    manager_role = uuid4()
    with sql_connection() as db:
        insert(db, 'bi.roles', dict(id=manager_role, tenant_id=case['tenant'], role_key='p4-manager', label='P4 manager'))
        insert(db, 'bi.role_permissions', dict(tenant_id=case['tenant'], role_id=manager_role, permission_key='metric.manage'))
        db.execute('UPDATE bi.role_assignments SET role_id=%s WHERE id=%s', (manager_role, state['A']['assignment']))
    next_version = state['client'].post(f"{root}/{metric['id']}/versions", headers=headers(state), json={
        'dataset_id': str(case['dataset'])})
    assert next_version.status_code == 201
    assert state['client'].get(root).status_code == 403
    assert state['client'].post(f"{root}/{metric['id']}/versions/1/publish", headers=headers(state)).status_code == 403


def test_store_day_grain_is_queried_without_mixing_order_detail(security):
    state = security
    case = metric_dataset(state, grain='store_day_aggregate')
    assert state['login']().status_code == 303
    root = f"/api/v1/tenants/{case['tenant']}/metrics"
    metric = state['client'].post(root, headers=headers(state), json={
        'metric_key': 'source.record_count', 'dataset_id': str(case['dataset'])}).json()
    assert state['client'].post(f"{root}/{metric['id']}/versions/1/publish", headers=headers(state)).status_code == 200
    result = state['client'].post(f"{root}/{metric['id']}/query", headers=headers(state), json={
        'date_from': '2026-10-01', 'date_to': '2026-10-02', 'dimensions': ['business_date']})
    assert result.status_code == 200, result.text
    assert result.json()['rows'] == [{'business_date': '2026-10-01', 'value': 1}]


def test_query_excludes_other_pipeline_from_overlapping_same_tenant_source(security):
    state = security
    case = metric_dataset(state)
    with sql_connection() as db:
        other_dataset = insert(db, 'bi.datasets', dict(tenant_id=case['tenant'], data_source_id=case['source'],
            name='P4 overlapping synthetic', entity_type='order_detail', status='active',
            source_contract={'relation': 'synthetic.other', 'primary_key': 'id', 'fields': [
                {'source_column': 'business_date', 'canonical_column': 'business_date', 'logical_type': 'date', 'masking': 'none'},
                {'source_column': 'amount', 'canonical_column': 'net_amount', 'logical_type': 'decimal', 'masking': 'none'},
                {'source_column': 'currency', 'canonical_column': 'currency', 'logical_type': 'string', 'masking': 'none'}]}))['id']
        other_pipeline = insert(db, 'bi.sync_pipelines', dict(tenant_id=case['tenant'], dataset_id=other_dataset,
            data_source_id=case['source'], pipeline_key='p4-overlap-' + uuid4().hex,
            source_relation='synthetic.other', source_org_column='org_key', cursor_column='updated_at',
            primary_key_column='id', status='active'))['id']
        insert(db, 'bi.sync_runs', dict(tenant_id=case['tenant'], pipeline_id=other_pipeline,
            data_source_id=case['source'], run_key=uuid4().hex, run_type='initial', status='succeeded'))
        fact = dict(tenant_id=case['tenant'], brand_id=case['brand'], store_id=case['store'],
            data_source_id=case['source'], external_org_key='org-1', external_store_key='store-1',
            business_date=date(2026, 10, 1), currency='CNY', net_amount=Decimal('100.00'),
            source_updated_at=datetime(2026, 10, 1, tzinfo=timezone.utc), is_deleted=False,
            source_row_hash='p4-overlap-hash', source_pk='overlap-1', sync_pipeline_id=other_pipeline)
        insert(db, 'bi.fact_orders', fact | dict(external_order_id='p4-overlap-order', status='valid'))
    assert state['login']().status_code == 303
    root = f"/api/v1/tenants/{case['tenant']}/metrics"
    metric = state['client'].post(root, headers=headers(state), json={
        'metric_key': 'source.net_amount_sum', 'dataset_id': str(case['dataset'])}).json()
    assert state['client'].post(f"{root}/{metric['id']}/versions/1/publish", headers=headers(state)).status_code == 200
    query = state['client'].post(f"{root}/{metric['id']}/query", headers=headers(state), json={
        'date_from': '2026-10-01', 'date_to': '2026-10-02', 'dimensions': ['currency']})
    assert query.status_code == 200, query.text
    assert query.json()['rows'] == [{'currency': 'CNY', 'value': '17.34'}]
