"""Local-only complete report snapshots, separate from order facts and v3 migrations."""
from alembic import op
revision = 'report_r001'
down_revision = None
branch_labels = depends_on = None


def upgrade():
    op.execute('CREATE SCHEMA bi_report')
    op.execute('''CREATE TABLE bi_report.sheets (
      tenant_id uuid NOT NULL REFERENCES bi.tenants(id), batch_hash text NOT NULL,
      sheet_index integer NOT NULL, document jsonb NOT NULL,
      imported_at timestamptz NOT NULL DEFAULT now(), test_only boolean NOT NULL DEFAULT true CHECK(test_only),
      PRIMARY KEY(tenant_id,batch_hash,sheet_index))''')
    op.execute('ALTER TABLE bi_report.sheets ENABLE ROW LEVEL SECURITY')
    op.execute('ALTER TABLE bi_report.sheets FORCE ROW LEVEL SECURITY')
    op.execute('GRANT USAGE ON SCHEMA bi_report TO bi_api')
    op.execute('GRANT SELECT ON bi_report.sheets TO bi_api')
    op.execute('''CREATE POLICY tenant_read ON bi_report.sheets FOR SELECT TO bi_api
      USING (tenant_id=bi.current_tenant_uuid())''')


def downgrade():
    raise RuntimeError('Preserve imported evidence; forward-only')
