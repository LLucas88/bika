"""All-sheet immutable snapshots and tenant/brand scoped collection inventory."""
from alembic import op

revision = 'v4005_api_tables'
down_revision = 'v4004_workbooks'
branch_labels = None
depends_on = None


def upgrade():
    op.get_bind().exec_driver_sql('''
    CREATE TABLE ingest.api_table_routes (
      collector_id uuid PRIMARY KEY, tenant_id uuid NOT NULL,
      feed text NOT NULL DEFAULT 'quark_monthly_v1' CHECK(feed='quark_monthly_v1'),
      test_only boolean NOT NULL DEFAULT true CHECK(test_only),
      brand_id text NOT NULL UNIQUE, brand_name text NOT NULL,
      last_capture timestamptz, last_digest text, last_batch uuid,
      UNIQUE(collector_id,tenant_id,brand_id),
      FOREIGN KEY(collector_id,tenant_id,feed,test_only)
        REFERENCES ingest.collectors(id,tenant_id,feed,test_only)
    );
    CREATE TABLE ingest.api_table_runs (
      batch_id uuid PRIMARY KEY, tenant_id uuid NOT NULL, collector_id uuid NOT NULL,
      brand_id text NOT NULL, captured_at timestamptz NOT NULL,
      business_rows integer NOT NULL CHECK(business_rows>=0), sheet_count integer NOT NULL,
      test_only boolean NOT NULL DEFAULT true CHECK(test_only),
      UNIQUE(batch_id,tenant_id,brand_id),
      FOREIGN KEY(batch_id,tenant_id) REFERENCES ingest.batches(id,tenant_id),
      FOREIGN KEY(collector_id,tenant_id,brand_id) REFERENCES ingest.api_table_routes(collector_id,tenant_id,brand_id)
    );
    CREATE TABLE ingest.api_table_sheets (
      batch_id uuid NOT NULL, tenant_id uuid NOT NULL, brand_id text NOT NULL,
      sheet_name text NOT NULL, headers jsonb NOT NULL, merges jsonb NOT NULL,
      row_count integer NOT NULL CHECK(row_count>=0), is_metadata boolean NOT NULL,
      PRIMARY KEY(batch_id,sheet_name), UNIQUE(batch_id,sheet_name,tenant_id,brand_id),
      FOREIGN KEY(batch_id,tenant_id,brand_id) REFERENCES ingest.api_table_runs(batch_id,tenant_id,brand_id)
    );
    CREATE TABLE ingest.api_table_rows (
      batch_id uuid NOT NULL, tenant_id uuid NOT NULL, brand_id text NOT NULL,
      sheet_name text NOT NULL, row_number integer NOT NULL CHECK(row_number>=2),
      cells jsonb NOT NULL CHECK(jsonb_typeof(cells)='array'),
      PRIMARY KEY(batch_id,sheet_name,row_number),
      FOREIGN KEY(batch_id,sheet_name,tenant_id,brand_id)
        REFERENCES ingest.api_table_sheets(batch_id,sheet_name,tenant_id,brand_id)
    );
    ALTER TABLE ingest.api_table_routes ADD FOREIGN KEY(last_batch,tenant_id,brand_id)
      REFERENCES ingest.api_table_runs(batch_id,tenant_id,brand_id);
    CREATE INDEX api_table_runs_scope ON ingest.api_table_runs(tenant_id,brand_id,captured_at DESC);
    CREATE INDEX api_table_rows_scope ON ingest.api_table_rows(tenant_id,brand_id);
    ''')
    for table in ('api_table_routes', 'api_table_runs', 'api_table_sheets', 'api_table_rows'):
        op.get_bind().exec_driver_sql(f'''
        ALTER TABLE ingest.{table} ENABLE ROW LEVEL SECURITY;
        ALTER TABLE ingest.{table} FORCE ROW LEVEL SECURITY;
        CREATE POLICY worker_scope ON ingest.{table} TO bi_v4_worker
          USING(tenant_id::text=nullif(current_setting('app.tenant_id',true),''))
          WITH CHECK(tenant_id::text=nullif(current_setting('app.tenant_id',true),''));
        CREATE POLICY metrics_scope ON ingest.{table} FOR SELECT TO bi_v4_metrics
          USING(tenant_id::text=nullif(current_setting('app.tenant_id',true),'')
            AND brand_id=nullif(current_setting('app.brand_id',true),''));
        GRANT SELECT ON ingest.{table} TO bi_v4_worker,bi_v4_metrics;
        ''')
    op.get_bind().exec_driver_sql('''
    GRANT SELECT(id,tenant_id,collector_id,feed,status,captured_at,received_at,processed_at,error_code)
      ON ingest.batches TO bi_v4_metrics;
    CREATE POLICY api_table_inventory_batches ON ingest.batches FOR SELECT TO bi_v4_metrics
      USING(test_only AND feed='quark_monthly_v1' AND tenant_id::text=nullif(current_setting('app.tenant_id',true),'')
        AND EXISTS(SELECT 1 FROM ingest.api_table_routes r WHERE r.collector_id=ingest.batches.collector_id));
    GRANT INSERT ON ingest.api_table_runs,ingest.api_table_sheets,ingest.api_table_rows TO bi_v4_worker;
    GRANT UPDATE(last_capture,last_digest,last_batch) ON ingest.api_table_routes TO bi_v4_worker;
    CREATE FUNCTION ingest.claim_api_table_batch() RETURNS SETOF ingest.batches
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      BEGIN
        UPDATE ingest.batches SET status='failed',error_code='lease_retry_exhausted',claim_id=NULL,lease_until=NULL
          WHERE test_only AND feed='quark_monthly_v1' AND status='processing'
          AND lease_until<clock_timestamp() AND attempts>=3;
        RETURN QUERY WITH candidate AS (
          SELECT id FROM ingest.batches WHERE test_only AND feed='quark_monthly_v1' AND attempts<3
            AND ((status='received' AND next_attempt_at<=clock_timestamp()) OR
              (status='processing' AND lease_until<clock_timestamp()))
          ORDER BY received_at,id FOR UPDATE SKIP LOCKED LIMIT 1
        ) UPDATE ingest.batches b SET status='processing',attempts=b.attempts+1,
          claim_id=gen_random_uuid(),lease_until=clock_timestamp()+interval '120 seconds',error_code=NULL
          FROM candidate c WHERE b.id=c.id RETURNING b.*;
      END $$;
    ALTER FUNCTION ingest.claim_api_table_batch() OWNER TO bi_v4_queue;
    REVOKE ALL ON FUNCTION ingest.claim_api_table_batch() FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION ingest.claim_api_table_batch() TO bi_v4_worker;
    ''')


def downgrade():
    raise RuntimeError('Snapshot retention: destructive downgrade prohibited')
