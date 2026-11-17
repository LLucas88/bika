"""Routing identity changes require a future explicit historical correction workflow."""
from alembic import op

revision = 'v3008'
down_revision = 'v3007'
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE FUNCTION bi.reject_route_reassignment() RETURNS trigger
      LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$
      DECLARE field text;
      BEGIN
        FOREACH field IN ARRAY TG_ARGV LOOP
          IF (to_jsonb(OLD)->field) IS DISTINCT FROM (to_jsonb(NEW)->field) THEN
            RAISE EXCEPTION 'ROUTING_IDENTITY_IMMUTABLE' USING ERRCODE='23514';
          END IF;
        END LOOP;
        RETURN NEW;
      END $$""")
    op.execute('REVOKE ALL ON FUNCTION bi.reject_route_reassignment() FROM PUBLIC')
    for table, fields in {
        'bi_platform.source_connections': ['scope_mode','dedicated_tenant_id','engine'],
        'bi_platform.source_tenant_routes': ['connection_id','tenant_id','data_source_id','external_org_key'],
        'bi.data_sources': ['tenant_id','connection_id'],
        'bi.source_store_mappings': ['tenant_id','data_source_id','external_org_key','external_store_key','brand_id','store_id'],
    }.items():
        args = ','.join("'"+f+"'" for f in fields)
        op.execute(f'CREATE TRIGGER immutable_routing BEFORE UPDATE ON {table} FOR EACH ROW EXECUTE FUNCTION bi.reject_route_reassignment({args})')


def downgrade():
    raise RuntimeError('Forward-only security migration')
