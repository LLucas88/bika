"""Enforce dedicated binding and immutable routing identities without bypassing RLS."""
from alembic import op

revision = 'v3005'
down_revision = 'v3004'
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE FUNCTION bi.check_source_binding() RETURNS trigger
      LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog,bi_platform AS $$
      DECLARE c record;
      BEGIN
        SELECT scope_mode,dedicated_tenant_id INTO STRICT c
          FROM bi_platform.source_connections WHERE id=NEW.connection_id FOR SHARE;
        IF c.scope_mode='dedicated' AND c.dedicated_tenant_id <> NEW.tenant_id THEN
          RAISE EXCEPTION 'DEDICATED_TENANT_MISMATCH' USING ERRCODE='23514';
        END IF;
        RETURN NEW;
      END $$""")
    op.execute('REVOKE ALL ON FUNCTION bi.check_source_binding() FROM PUBLIC')
    for table in ['bi.data_sources', 'bi_platform.source_tenant_routes']:
        op.execute(f'CREATE TRIGGER source_binding BEFORE INSERT OR UPDATE ON {table} FOR EACH ROW EXECUTE FUNCTION bi.check_source_binding()')


def downgrade():
    raise RuntimeError('Forward-only security migration; restore reviewed backup instead')
