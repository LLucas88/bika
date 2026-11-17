"""Serialize rare configuration writes against atomic publication, without UPDATE grants to workers."""
from alembic import op

revision = 'v3010'
down_revision = 'v3009'
branch_labels = depends_on = None


def upgrade():
    op.execute('''CREATE FUNCTION bi.fence_sync_configuration() RETURNS trigger
      LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$ BEGIN
        PERFORM pg_advisory_xact_lock(7309001);
        RETURN NULL;
      END $$''')
    op.execute('REVOKE ALL ON FUNCTION bi.fence_sync_configuration() FROM PUBLIC')
    for table in ('bi_platform.source_connections','bi_platform.source_tenant_routes',
                  'bi.tenants','bi.brands','bi.stores','bi.data_sources','bi.datasets',
                  'bi.source_store_mappings','bi.sync_pipelines'):
        op.execute(f'''CREATE TRIGGER sync_configuration_fence BEFORE INSERT OR UPDATE OR DELETE ON {table}
          FOR EACH STATEMENT EXECUTE FUNCTION bi.fence_sync_configuration()''')


def downgrade():
    raise RuntimeError('Forward-only security migration')
