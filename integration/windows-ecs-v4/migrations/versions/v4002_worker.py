"""Isolated-only CRM snapshots and leased DB queue; no production publication."""
from alembic import op

revision = 'v4002_worker'
down_revision = 'v4001_ingest'
branch_labels = None
depends_on = None


def upgrade():
    op.get_bind().exec_driver_sql('''
    CREATE ROLE bi_v4_worker LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    CREATE ROLE bi_v4_queue NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    CREATE TABLE ingest.feed_definitions (
      code text NOT NULL, mapping_version text NOT NULL, definition jsonb NOT NULL,
      PRIMARY KEY(code,mapping_version)
    );
    INSERT INTO ingest.feed_definitions VALUES('crm_brand_day','crm-brand-day-v1',
      '{"sheet":"CRM-品牌近60天日维度","grain":["brand_id","day"],"key_namespace":"xy_brand_id","crm_brand_id_is_separate":true,"mode":"complete_row_snapshot","version":"collector_completed_at_observation","missing_days":"preserve","decimal_policy":"preserve_source_numeric_no_rounding","currency":"unconfirmed_source_units","publication":"isolated_only","non_additive":["客单价","占比","会员月活"]}');
    ALTER TABLE ingest.feed_definitions ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingest.feed_definitions FORCE ROW LEVEL SECURITY;
    ALTER TABLE ingest.batches
      ADD COLUMN attempts integer NOT NULL DEFAULT 0,
      ADD COLUMN claim_id uuid,
      ADD COLUMN lease_until timestamptz,
      ADD COLUMN next_attempt_at timestamptz NOT NULL DEFAULT now(),
      ADD COLUMN processed_at timestamptz,
      ADD UNIQUE(id,tenant_id);
    CREATE INDEX worker_pending ON ingest.batches(status,next_attempt_at,lease_until) WHERE test_only;
    CREATE TABLE ingest.crm_routes (
      collector_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      feed text NOT NULL DEFAULT 'crm_brand_day' CHECK(feed='crm_brand_day'),
      test_only boolean NOT NULL DEFAULT true CHECK(test_only),
      brand_id text NOT NULL UNIQUE,
      brand_name text NOT NULL,
      crm_brand_id text NOT NULL,
      last_capture timestamptz,
      last_fingerprint text,
      UNIQUE(collector_id,tenant_id,brand_id),
      FOREIGN KEY(collector_id,tenant_id,feed,test_only)
        REFERENCES ingest.collectors(id,tenant_id,feed,test_only)
    );
    CREATE TABLE ingest.crm_history (
      batch_id uuid NOT NULL, tenant_id uuid NOT NULL, collector_id uuid NOT NULL,
      brand_id text NOT NULL, day date NOT NULL, metrics jsonb NOT NULL CHECK(jsonb_typeof(metrics)='object'),
      captured_at timestamptz NOT NULL, test_only boolean NOT NULL DEFAULT true CHECK(test_only),
      mapping_version text NOT NULL DEFAULT 'crm-brand-day-v1' CHECK(mapping_version='crm-brand-day-v1'),
      PRIMARY KEY(batch_id,day), UNIQUE(batch_id,day,tenant_id,brand_id),
      FOREIGN KEY(batch_id,tenant_id) REFERENCES ingest.batches(id,tenant_id),
      FOREIGN KEY(collector_id,tenant_id,brand_id) REFERENCES ingest.crm_routes(collector_id,tenant_id,brand_id)
    );
    CREATE TABLE ingest.crm_current (
      tenant_id uuid NOT NULL, brand_id text NOT NULL, day date NOT NULL,
      batch_id uuid NOT NULL, captured_at timestamptz NOT NULL, metrics jsonb NOT NULL,
      test_only boolean NOT NULL DEFAULT true CHECK(test_only),
      PRIMARY KEY(tenant_id,brand_id,day),
      FOREIGN KEY(batch_id,day,tenant_id,brand_id) REFERENCES ingest.crm_history(batch_id,day,tenant_id,brand_id)
    );
    CREATE TABLE ingest.worker_audit (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),tenant_id uuid NOT NULL,
      event text NOT NULL,reason text NOT NULL,details jsonb NOT NULL,
      actor text NOT NULL DEFAULT current_user,created_at timestamptz NOT NULL DEFAULT now()
    );
    ALTER TABLE ingest.worker_audit ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingest.worker_audit FORCE ROW LEVEL SECURITY;
    ALTER TABLE ingest.crm_routes ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingest.crm_routes FORCE ROW LEVEL SECURITY;
    ALTER TABLE ingest.crm_history ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingest.crm_history FORCE ROW LEVEL SECURITY;
    ALTER TABLE ingest.crm_current ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingest.crm_current FORCE ROW LEVEL SECURITY;
    CREATE POLICY worker_routes ON ingest.crm_routes TO bi_v4_worker
      USING(tenant_id::text=nullif(current_setting('app.tenant_id',true),''))
      WITH CHECK(tenant_id::text=nullif(current_setting('app.tenant_id',true),''));
    CREATE POLICY worker_history ON ingest.crm_history TO bi_v4_worker
      USING(tenant_id::text=nullif(current_setting('app.tenant_id',true),''))
      WITH CHECK(tenant_id::text=nullif(current_setting('app.tenant_id',true),''));
    CREATE POLICY worker_current ON ingest.crm_current TO bi_v4_worker
      USING(tenant_id::text=nullif(current_setting('app.tenant_id',true),''))
      WITH CHECK(tenant_id::text=nullif(current_setting('app.tenant_id',true),''));
    CREATE POLICY worker_batches ON ingest.batches TO bi_v4_worker
      USING(test_only AND tenant_id::text=nullif(current_setting('app.tenant_id',true),''))
      WITH CHECK(test_only AND tenant_id::text=nullif(current_setting('app.tenant_id',true),''));
    CREATE POLICY queue_batches ON ingest.batches TO bi_v4_queue USING(test_only) WITH CHECK(test_only);
    GRANT USAGE ON SCHEMA ingest TO bi_v4_worker,bi_v4_queue;
    GRANT SELECT ON ingest.batches,ingest.crm_routes,ingest.crm_history,ingest.crm_current TO bi_v4_worker;
    GRANT INSERT ON ingest.crm_history,ingest.crm_current TO bi_v4_worker;
    GRANT UPDATE ON ingest.crm_current TO bi_v4_worker;
    GRANT UPDATE(last_capture,last_fingerprint) ON ingest.crm_routes TO bi_v4_worker;
    GRANT UPDATE(status,error_code,claim_id,lease_until,next_attempt_at,processed_at) ON ingest.batches TO bi_v4_worker;
    GRANT SELECT ON ingest.batches TO bi_v4_queue;
    GRANT UPDATE(status,error_code,claim_id,lease_until,attempts) ON ingest.batches TO bi_v4_queue;
    CREATE FUNCTION ingest.claim_crm_batch() RETURNS SETOF ingest.batches
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      BEGIN
        UPDATE ingest.batches SET status='failed',error_code='lease_retry_exhausted',claim_id=NULL,lease_until=NULL
          WHERE test_only AND feed='crm_brand_day' AND status='processing'
          AND lease_until<clock_timestamp() AND attempts>=3;
        RETURN QUERY
          WITH candidate AS (
            SELECT id FROM ingest.batches WHERE test_only AND feed='crm_brand_day' AND attempts<3
              AND ((status='received' AND next_attempt_at<=clock_timestamp()) OR
                   (status='processing' AND lease_until<clock_timestamp()))
            ORDER BY received_at,id FOR UPDATE SKIP LOCKED LIMIT 1
          )
          UPDATE ingest.batches b SET status='processing',attempts=b.attempts+1,
            claim_id=gen_random_uuid(),lease_until=clock_timestamp()+interval '120 seconds',error_code=NULL
          FROM candidate c WHERE b.id=c.id RETURNING b.*;
      END $$;
    ALTER FUNCTION ingest.claim_crm_batch() OWNER TO bi_v4_queue;
    REVOKE ALL ON FUNCTION ingest.claim_crm_batch() FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION ingest.claim_crm_batch() TO bi_v4_worker;
    ''')


def downgrade():
    raise RuntimeError('Snapshot history retention: no destructive downgrade')
