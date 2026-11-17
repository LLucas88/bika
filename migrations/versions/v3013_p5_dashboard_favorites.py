"""Per-member published dashboard favorites under tenant RLS."""
from alembic import op

revision = "v3013"
down_revision = "v3012"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE bi.dashboard_favorites (
      tenant_id uuid NOT NULL REFERENCES bi.tenants(id),
      membership_id uuid NOT NULL,
      dashboard_id uuid NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id,membership_id,dashboard_id),
      FOREIGN KEY (tenant_id,membership_id) REFERENCES bi.tenant_memberships(tenant_id,id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id,dashboard_id) REFERENCES bi.dashboards(tenant_id,id) ON DELETE CASCADE
    )""")
    op.execute("ALTER TABLE bi.dashboard_favorites ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE bi.dashboard_favorites FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY dashboard_favorites_tenant ON bi.dashboard_favorites
      USING (tenant_id=bi.current_tenant_uuid()) WITH CHECK (tenant_id=bi.current_tenant_uuid())""")
    op.execute("GRANT SELECT,INSERT,DELETE ON bi.dashboard_favorites TO bi_api")
    op.execute("GRANT SELECT ON bi.datasets,bi.sync_pipelines TO bi_export_worker")


def downgrade():
    raise RuntimeError("Forward-only tenant security migration")
