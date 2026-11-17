"""Durable dispatch, fenced leases and explicit logical deletion. No definer bypass."""
from alembic import op

revision = 'v3009'
down_revision = 'v3008'
branch_labels = depends_on = None


def upgrade():
    op.execute("""DO $$ BEGIN
      IF NOT EXISTS(SELECT 1 FROM pg_roles WHERE rolname='bi_scheduler') THEN
        CREATE ROLE bi_scheduler NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
      END IF;
    END $$""")
    op.execute('GRANT USAGE ON SCHEMA bi,bi_platform TO bi_scheduler')
    op.execute('GRANT EXECUTE ON FUNCTION bi.current_tenant_uuid() TO bi_scheduler')
    op.execute('GRANT SELECT(id,status) ON bi.tenants TO bi_scheduler')
    op.execute('CREATE POLICY scheduler_directory ON bi.tenants FOR SELECT TO bi_scheduler USING(true)')
    for table in ('sync_pipelines','sync_runs','sync_checkpoints'):
        op.execute(f'GRANT SELECT,INSERT,UPDATE ON bi.{table} TO bi_scheduler')
        op.execute(f'''CREATE POLICY scheduler_tenant ON bi.{table} FOR ALL TO bi_scheduler
          USING(tenant_id=bi.current_tenant_uuid()) WITH CHECK(tenant_id=bi.current_tenant_uuid())''')
    op.execute('GRANT SELECT,INSERT ON bi.sync_runs TO bi_connector_admin')
    op.execute('GRANT UPDATE(status) ON bi.sync_pipelines TO bi_sync_worker')
    op.execute("""ALTER TABLE bi.sync_pipelines
      ADD COLUMN next_reconcile_at timestamptz DEFAULT (now()+interval '1 day'),
      ADD COLUMN next_full_at timestamptz DEFAULT (now()+interval '7 days')""")
    op.execute("""ALTER TABLE bi.sync_runs
      ADD COLUMN lease_token uuid,
      ADD COLUMN lease_until timestamptz,
      ADD COLUMN heartbeat_at timestamptz,
      ADD COLUMN attempt integer NOT NULL DEFAULT 0 CHECK(attempt>=0),
      ADD COLUMN available_at timestamptz NOT NULL DEFAULT now(),
      ADD COLUMN full_reconcile boolean NOT NULL DEFAULT false""")
    op.execute('ALTER TABLE bi.sync_checkpoints ADD COLUMN data_as_of timestamptz')
    op.execute('GRANT SELECT(data_as_of) ON bi.sync_checkpoints TO bi_api')
    # Global control-plane index contains no source payload or credentials. Actual
    # job reads/writes still require tenant-scoped RLS, even for the worker.
    op.execute('''CREATE TABLE bi_platform.sync_dispatch(
      run_id uuid PRIMARY KEY, tenant_id uuid NOT NULL,
      FOREIGN KEY(tenant_id,run_id) REFERENCES bi.sync_runs(tenant_id,id))''')
    op.execute('REVOKE ALL ON bi_platform.sync_dispatch FROM PUBLIC')
    op.execute('GRANT SELECT,INSERT ON bi_platform.sync_dispatch TO bi_scheduler,bi_sync_worker,bi_connector_admin')
    op.execute('''CREATE FUNCTION bi.index_sync_run() RETURNS trigger
      LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $$ BEGIN
      INSERT INTO bi_platform.sync_dispatch(run_id,tenant_id) VALUES(NEW.id,NEW.tenant_id);
      RETURN NEW; END $$''')
    op.execute('REVOKE ALL ON FUNCTION bi.index_sync_run() FROM PUBLIC')
    op.execute('CREATE TRIGGER index_sync_run AFTER INSERT ON bi.sync_runs FOR EACH ROW EXECUTE FUNCTION bi.index_sync_run()')
    # Existing jobs cannot be adopted implicitly; operators may explicitly retry
    # them after migration. New jobs alone enter the durable dispatch index.
    for table in ('fact_orders','fact_store_day'):
        op.execute(f'''ALTER TABLE bi.{table}
          ADD COLUMN is_deleted boolean NOT NULL DEFAULT false,
          ADD COLUMN source_row_hash text,
          ADD COLUMN source_pk text,
          ADD COLUMN sync_pipeline_id uuid,
          ADD FOREIGN KEY(tenant_id,sync_pipeline_id) REFERENCES bi.sync_pipelines(tenant_id,id)''')
        op.execute(f'CREATE UNIQUE INDEX {table}_pipeline_pk ON bi.{table}(tenant_id,sync_pipeline_id,source_pk)')


def downgrade():
    raise RuntimeError('Forward-only migration; preserve synchronization history')
