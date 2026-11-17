-- Apply through Alembic revision v3013, not as an ad-hoc production change.
CREATE TABLE bi.dashboard_favorites (
    tenant_id uuid NOT NULL REFERENCES bi.tenants(id),
    membership_id uuid NOT NULL,
    dashboard_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id,membership_id,dashboard_id),
    FOREIGN KEY (tenant_id,membership_id) REFERENCES bi.tenant_memberships(tenant_id,id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id,dashboard_id) REFERENCES bi.dashboards(tenant_id,id) ON DELETE CASCADE
);
ALTER TABLE bi.dashboard_favorites ENABLE ROW LEVEL SECURITY;
ALTER TABLE bi.dashboard_favorites FORCE ROW LEVEL SECURITY;
CREATE POLICY dashboard_favorites_tenant ON bi.dashboard_favorites
    USING (tenant_id=bi.current_tenant_uuid())
    WITH CHECK (tenant_id=bi.current_tenant_uuid());
GRANT SELECT,INSERT,DELETE ON bi.dashboard_favorites TO bi_api;
GRANT SELECT ON bi.datasets,bi.sync_pipelines TO bi_export_worker;
