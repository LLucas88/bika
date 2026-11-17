"""Isolated ingress schema; does not replace V3 business tables or identities."""
from alembic import op

revision = 'v4001_ingest'
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
    DO $$ BEGIN
      IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='bi_v4_ingress') THEN
        CREATE ROLE bi_v4_ingress LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
      END IF;
      IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='bi_v4_auth') THEN
        CREATE ROLE bi_v4_auth NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
      END IF;
      IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='bi_v4_reconciler') THEN
        CREATE ROLE bi_v4_reconciler LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
      END IF;
    END $$;
    CREATE SCHEMA ingest;
    REVOKE ALL ON SCHEMA ingest FROM PUBLIC;
    CREATE TABLE ingest.collectors (
      id uuid PRIMARY KEY, tenant_id uuid NOT NULL, feed text NOT NULL,
      token_hash text NOT NULL UNIQUE CHECK(token_hash ~ '^[0-9a-f]{64}$'),
      active boolean NOT NULL DEFAULT true, test_only boolean NOT NULL DEFAULT true,
      UNIQUE(id,tenant_id,feed,test_only)
    );
    CREATE TABLE ingest.batches (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
      collector_id uuid NOT NULL, tenant_id uuid NOT NULL, feed text NOT NULL,
      test_only boolean NOT NULL,
      client_key text NOT NULL CHECK(client_key ~ '^[0-9a-f]{64}$'),
      digest text NOT NULL CHECK(digest ~ '^[0-9a-f]{64}$'),
      private_name text NOT NULL UNIQUE,
      size_bytes bigint NOT NULL CHECK(size_bytes>0 AND size_bytes<=52428800),
      captured_at timestamptz NOT NULL,
      status text NOT NULL DEFAULT 'received' CHECK(status IN ('received','processing','succeeded','failed','quarantined')),
      received_at timestamptz NOT NULL DEFAULT now(),
      error_code text,
      UNIQUE(collector_id,feed,client_key),
      FOREIGN KEY(collector_id,tenant_id,feed,test_only) REFERENCES ingest.collectors(id,tenant_id,feed,test_only)
    );
    ALTER TABLE ingest.collectors ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingest.collectors FORCE ROW LEVEL SECURITY;
    ALTER TABLE ingest.batches ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingest.batches FORCE ROW LEVEL SECURITY;
    CREATE POLICY collector_auth_read ON ingest.collectors FOR SELECT TO bi_v4_auth USING (true);
    CREATE POLICY collector_batch_scope ON ingest.batches TO bi_v4_ingress
      USING (collector_id::text = nullif(current_setting('app.collector_id',true),'')
         AND tenant_id::text = nullif(current_setting('app.tenant_id',true),''))
      WITH CHECK (collector_id::text = nullif(current_setting('app.collector_id',true),'')
         AND tenant_id::text = nullif(current_setting('app.tenant_id',true),''));
    CREATE POLICY reconciliation_read ON ingest.batches FOR SELECT TO bi_v4_reconciler USING (true);
    GRANT USAGE ON SCHEMA ingest TO bi_v4_ingress,bi_v4_auth,bi_v4_reconciler;
    GRANT SELECT ON ingest.collectors TO bi_v4_auth;
    GRANT SELECT ON ingest.batches TO bi_v4_ingress;
    GRANT INSERT(collector_id,tenant_id,feed,test_only,client_key,digest,captured_at,private_name,size_bytes)
      ON ingest.batches TO bi_v4_ingress;
    GRANT SELECT ON ingest.batches TO bi_v4_reconciler;
    CREATE FUNCTION ingest.authenticate(digest text)
      RETURNS TABLE(id uuid,tenant_id uuid,feed text,test_only boolean)
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog
      AS $$ SELECT c.id,c.tenant_id,c.feed,c.test_only FROM ingest.collectors c
            WHERE c.token_hash=digest AND c.active $$;
    ALTER FUNCTION ingest.authenticate(text) OWNER TO bi_v4_auth;
    REVOKE ALL ON FUNCTION ingest.authenticate(text) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION ingest.authenticate(text) TO bi_v4_ingress;
    ''')


def downgrade():
    raise RuntimeError('Raw retention: restore reviewed backup; no destructive downgrade')
