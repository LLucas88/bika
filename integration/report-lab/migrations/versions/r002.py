"""Tenant-scoped analysis boards; original snapshots remain read-only."""
from alembic import op

revision = 'report_r002'
down_revision = 'report_r001'
branch_labels = depends_on = None


def upgrade():
    op.execute('''CREATE TABLE bi_report.boards (
      id uuid PRIMARY KEY, tenant_id uuid NOT NULL REFERENCES bi.tenants(id),
      title varchar(120) NOT NULL, config jsonb NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now())''')
    op.execute('ALTER TABLE bi_report.boards ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE bi_report.boards FORCE ROW LEVEL SECURITY')
    op.execute('GRANT SELECT,INSERT,DELETE ON bi_report.boards TO bi_api')
    op.execute('''CREATE POLICY tenant_board ON bi_report.boards TO bi_api
      USING (tenant_id=bi.current_tenant_uuid()) WITH CHECK (tenant_id=bi.current_tenant_uuid())''')


def downgrade():
    raise RuntimeError('Forward-only; preserve saved boards')
