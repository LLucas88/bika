"""Separate monthly and full-report snapshot feeds without changing stored history."""
from alembic import op
revision = 'v4006_api_all'
down_revision = 'v4005_api_tables'
branch_labels = None
depends_on = None

def upgrade():
    op.get_bind().exec_driver_sql("""
    ALTER TABLE ingest.api_table_routes DROP CONSTRAINT api_table_routes_feed_check;
    ALTER TABLE ingest.api_table_routes ADD CHECK(feed IN ('quark_monthly_v1','quark_all_v1'));
    ALTER TABLE ingest.api_table_routes DROP CONSTRAINT api_table_routes_brand_id_key;
    ALTER TABLE ingest.api_table_routes ADD UNIQUE(brand_id,feed);
    DROP POLICY api_table_inventory_batches ON ingest.batches;
    CREATE POLICY api_table_inventory_batches ON ingest.batches FOR SELECT TO bi_v4_metrics
      USING(test_only AND feed IN ('quark_monthly_v1','quark_all_v1')
        AND tenant_id::text=nullif(current_setting('app.tenant_id',true),'')
        AND EXISTS(SELECT 1 FROM ingest.api_table_routes r WHERE r.collector_id=ingest.batches.collector_id));
    CREATE OR REPLACE FUNCTION ingest.claim_api_table_batch() RETURNS SETOF ingest.batches
      LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
      BEGIN
        UPDATE ingest.batches SET status='failed',error_code='lease_retry_exhausted',claim_id=NULL,lease_until=NULL
          WHERE test_only AND feed IN ('quark_monthly_v1','quark_all_v1') AND status='processing'
          AND lease_until<clock_timestamp() AND attempts>=3;
        RETURN QUERY WITH candidate AS (
          SELECT id FROM ingest.batches WHERE test_only AND feed IN ('quark_monthly_v1','quark_all_v1') AND attempts<3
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

    """)

def downgrade():
    raise RuntimeError("Snapshot retention: destructive downgrade prohibited")
