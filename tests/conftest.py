"""Fixtures use a disposable DB. All isolation assertions use separate non-owner logins."""
import os
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
import pytest

PASSWORDS = {"api": "api", "platform_admin": "platform", "sync_worker": "sync", "export_worker": "export",
             "connector_admin": "connector", "identity": "identity", "provisioner": "provisioner", "scheduler": "scheduler",
             "monitor": "monitor"}
TABLE_ROLES = {
    "bi.tenants": "api", "bi.tenant_memberships": "api", "bi.brands": "api", "bi.stores": "api",
    "bi.roles": "api", "bi.role_permissions": "api", "bi.role_assignments": "api",
    "bi.tenant_invitations": "api", "bi.data_sources": "connector_admin", "bi.datasets": "connector_admin",
    "bi.dataset_fields": "connector_admin", "bi.source_store_mappings": "connector_admin",
    "bi.sync_pipelines": "sync_worker", "bi.sync_checkpoints": "sync_worker", "bi.sync_runs": "sync_worker",
    "bi.sync_quarantine_rows": "sync_worker", "bi.fact_orders": "api", "bi.fact_store_day": "api",
    "bi.metric_definitions": "api", "bi.metric_versions": "api", "bi.dashboards": "api", "bi.dashboard_favorites": "api",
    "bi.dashboard_widgets": "api", "bi.export_jobs": "api", "bi.audit_events": "api",
    "bi_platform.source_tenant_routes": "sync_worker",
}


def connect_as(role):
    return psycopg.connect(host=os.environ["TEST_DATABASE_HOST"], dbname="bi_v3_test",
                          user=f"bi_{role}_login", password=PASSWORDS[role] + "-test-only")


def tenant(db, tenant_id):
    db.execute("SELECT set_config('app.tenant_id', %s, true)", (str(tenant_id),))


def insert(db, table, values):
    statement = sql.SQL("INSERT INTO {} ({}) VALUES ({}) RETURNING *").format(
        sql.Identifier(*table.split('.')), sql.SQL(',').join(map(sql.Identifier, values)),
        sql.SQL(',').join(sql.Placeholder() for _ in values))
    params = [Jsonb(v) if isinstance(v, (dict, list)) else v for v in values.values()]
    return db.execute(statement, params).fetchone()


@pytest.fixture(scope="session")
def seeded():
    if "TEST_DATABASE_HOST" not in os.environ:
        pytest.fail("PostgreSQL integration tests require compose.test.yaml; no SQLite fallback")
    with psycopg.connect(os.environ["ADMIN_DSN"], row_factory=dict_row) as db:
        assert db.execute("SELECT current_database() AS name").fetchone()["name"] == "bi_v3_test"
        source = insert(db, "bi_platform.source_connections", dict(connection_key=str(uuid4()), display_name="synthetic",
            engine="postgresql", scope_mode="shared", endpoint_ref="approved:test", secret_ref="secret:test"))
        result = {}
        for label in ["A", "B"]:
            rows = {}
            def add(table_name, **kwargs):
                full = table_name if '.' in table_name else 'bi.' + table_name
                row = insert(db, full, kwargs)
                rows[full] = row
                return row.get("id")
            t = add("tenants", slug=f"test-{label}-{uuid4()}", display_name=f"Synthetic {label}")
            user = add("user_accounts", email=f"{uuid4()}@example.invalid", display_name=f"Fixture {label}")
            member = add("tenant_memberships", tenant_id=t, user_id=user)
            brand = add("brands", tenant_id=t, brand_code=label, name=label)
            store = add("stores", tenant_id=t, brand_id=brand, store_code=label, name=label)
            role = add("roles", tenant_id=t, role_key="test_owner", label="Synthetic only")
            add("role_permissions", tenant_id=t, role_id=role, permission_key="test.read")
            add("role_assignments", tenant_id=t, membership_id=member, role_id=role, scope_type="tenant")
            add("tenant_invitations", tenant_id=t, email=f"{uuid4()}@example.invalid", token_hash=str(uuid4()),
                invited_by_membership_id=member, expires_at="2099-01-01T00:00:00Z")
            data_source = add("data_sources", tenant_id=t, connection_id=source["id"], name="Synthetic source")
            add("bi_platform.source_tenant_routes", tenant_id=t, connection_id=source["id"], data_source_id=data_source, external_org_key=label)
            dataset = add("datasets", tenant_id=t, data_source_id=data_source, name="Synthetic orders", entity_type="order_detail")
            add("dataset_fields", tenant_id=t, dataset_id=dataset, source_column="id", canonical_column="external_order_id", logical_type="string")
            add("source_store_mappings", tenant_id=t, data_source_id=data_source, external_org_key=label, external_store_key=label, brand_id=brand, store_id=store)
            pipeline = add("sync_pipelines", tenant_id=t, dataset_id=dataset, data_source_id=data_source, pipeline_key="test",
                source_relation="approved_orders", cursor_column="updated_at", primary_key_column="id")
            add("sync_checkpoints", tenant_id=t, pipeline_id=pipeline)
            run = add("sync_runs", tenant_id=t, pipeline_id=pipeline, data_source_id=data_source, run_key="synthetic", run_type="initial")
            add("sync_quarantine_rows", tenant_id=t, sync_run_id=run, source_row_hash="synthetic-hash", reason_code="FIXTURE_ONLY")
            fact = dict(tenant_id=t, brand_id=brand, store_id=store, data_source_id=data_source,
                external_org_key=label, external_store_key=label, business_date="2026-01-01", last_sync_run_id=run, net_amount="12.34")
            add("fact_orders", **fact, external_order_id="synthetic-order", status="valid")
            add("fact_store_day", **fact, valid_orders=1)
            metric = add("metric_definitions", tenant_id=t, metric_key="fixture.value", label="Synthetic fixture")
            version = add("metric_versions", tenant_id=t, metric_id=metric, version=1, definition={})
            dashboard = add("dashboards", tenant_id=t, title="RLS fixture only", owner_membership_id=member)
            add("dashboard_widgets", tenant_id=t, dashboard_id=dashboard, metric_version_id=version, visualization="table", title="Synthetic")
            add("dashboard_favorites", tenant_id=t, membership_id=member, dashboard_id=dashboard)
            add("export_jobs", tenant_id=t, requested_by_membership_id=member, export_format="csv", dashboard_id=dashboard)
            add("audit_events", tenant_id=t, actor_user_id=user, action="fixture.seed", resource_type="test", outcome="allowed")
            add("bi_platform.tenant_storage_placements", tenant_id=t)
            result[label] = rows
        return result
