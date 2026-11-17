"""Read-only operational columns; tenant data still requires transaction-local RLS."""
from alembic import op

revision = 'v3014'
down_revision = 'v3013'
branch_labels = depends_on = None


def upgrade():
    op.execute("""DO $$ BEGIN
      IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='bi_monitor') THEN
        CREATE ROLE bi_monitor NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
      END IF;
    END $$""")
    op.execute('GRANT USAGE ON SCHEMA bi TO bi_monitor')
    op.execute('GRANT USAGE ON SCHEMA bi_platform TO bi_monitor')
    op.execute('GRANT SELECT(status) ON bi_platform.unrouted_source_events TO bi_monitor')
    op.execute('GRANT EXECUTE ON FUNCTION bi.current_tenant_uuid() TO bi_monitor')
    op.execute('GRANT SELECT(id) ON bi.tenants TO bi_monitor')
    op.execute('CREATE POLICY monitor_directory ON bi.tenants FOR SELECT TO bi_monitor USING(true)')
    columns = {
        'sync_pipelines': 'tenant_id,id,status,interval_minutes',
        'sync_checkpoints': 'tenant_id,pipeline_id,last_success_at,data_as_of',
        'sync_runs': 'tenant_id,status,created_at,lease_until',
        'sync_quarantine_rows': 'tenant_id,status',
        'export_jobs': 'tenant_id,status,created_at',
    }
    for table, fields in columns.items():
        op.execute(f'GRANT SELECT({fields}) ON bi.{table} TO bi_monitor')
        op.execute(f'''CREATE POLICY monitor_tenant ON bi.{table} FOR SELECT TO bi_monitor
          USING(tenant_id=bi.current_tenant_uuid())''')


def downgrade():
    raise RuntimeError('Forward-only migration; review role removal before rollback')
