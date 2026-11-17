"""Isolated read API, separately issued revocable test sessions and scoped grants."""
from alembic import op

revision = 'v4003_metrics'
down_revision = 'v4002_worker'
branch_labels = None
depends_on = None


def upgrade():
    op.get_bind().exec_driver_sql('''
    CREATE ROLE bi_v4_metrics LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    CREATE ROLE bi_v4_metrics_auth NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
    CREATE TABLE ingest.bi_test_sessions (
      token_hash text PRIMARY KEY CHECK(token_hash ~ '^[0-9a-f]{64}$'),
      user_id uuid NOT NULL,expires_at timestamptz NOT NULL,revoked boolean NOT NULL DEFAULT false,
      test_only boolean NOT NULL DEFAULT true CHECK(test_only)
    );
    CREATE TABLE ingest.bi_test_tenants (
      tenant_id uuid PRIMARY KEY,active boolean NOT NULL DEFAULT true,
      test_only boolean NOT NULL DEFAULT true CHECK(test_only)
    );
    CREATE TABLE ingest.bi_test_memberships (
      tenant_id uuid NOT NULL REFERENCES ingest.bi_test_tenants(tenant_id),user_id uuid NOT NULL,
      active boolean NOT NULL DEFAULT true,PRIMARY KEY(tenant_id,user_id)
    );
    CREATE TABLE ingest.bi_test_grants (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(),tenant_id uuid NOT NULL,user_id uuid NOT NULL,
      action text NOT NULL CHECK(action IN ('data.query','metric.read')),
      scope text NOT NULL CHECK(scope IN ('tenant','brand','store')),
      brand_id text,store_id text,expires_at timestamptz NOT NULL,
      FOREIGN KEY(tenant_id,user_id) REFERENCES ingest.bi_test_memberships(tenant_id,user_id),
      CHECK((scope='tenant' AND brand_id IS NULL AND store_id IS NULL) OR
            (scope='brand' AND brand_id IS NOT NULL AND store_id IS NULL) OR
            (scope='store' AND brand_id IS NOT NULL AND store_id IS NOT NULL))
    );
    ALTER TABLE ingest.bi_test_sessions ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingest.bi_test_sessions FORCE ROW LEVEL SECURITY;
    ALTER TABLE ingest.bi_test_tenants ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingest.bi_test_tenants FORCE ROW LEVEL SECURITY;
    ALTER TABLE ingest.bi_test_memberships ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingest.bi_test_memberships FORCE ROW LEVEL SECURITY;
    ALTER TABLE ingest.bi_test_grants ENABLE ROW LEVEL SECURITY;
    ALTER TABLE ingest.bi_test_grants FORCE ROW LEVEL SECURITY;
    CREATE POLICY session_resolver ON ingest.bi_test_sessions TO bi_v4_metrics_auth USING(test_only);
    CREATE POLICY tenant_resolver ON ingest.bi_test_tenants TO bi_v4_metrics_auth USING(test_only);
    CREATE POLICY membership_resolver ON ingest.bi_test_memberships TO bi_v4_metrics_auth USING(true);
    CREATE POLICY grant_resolver ON ingest.bi_test_grants TO bi_v4_metrics_auth USING(true);
    CREATE POLICY route_resolver ON ingest.crm_routes TO bi_v4_metrics_auth USING(test_only);
    GRANT USAGE ON SCHEMA ingest TO bi_v4_metrics,bi_v4_metrics_auth;
    GRANT SELECT ON ingest.bi_test_sessions,ingest.bi_test_tenants,ingest.bi_test_memberships,
      ingest.bi_test_grants,ingest.crm_routes TO bi_v4_metrics_auth;
    CREATE FUNCTION ingest.resolve_bi_test_session(digest text) RETURNS uuid
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT user_id FROM ingest.bi_test_sessions WHERE token_hash=digest
        AND NOT revoked AND expires_at>statement_timestamp() AND test_only
    $$;
    CREATE FUNCTION ingest.authorize_bi_test(digest text,tenant uuid,brand text) RETURNS boolean
      LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
      SELECT EXISTS(
        SELECT 1 FROM ingest.bi_test_sessions s
        JOIN ingest.bi_test_memberships m ON m.user_id=s.user_id AND m.tenant_id=tenant AND m.active
        JOIN ingest.bi_test_tenants t ON t.tenant_id=m.tenant_id AND t.active AND t.test_only
        JOIN ingest.bi_test_grants g ON g.user_id=m.user_id AND g.tenant_id=m.tenant_id
        JOIN ingest.crm_routes r ON r.tenant_id=m.tenant_id AND r.brand_id=brand AND r.test_only
        WHERE s.token_hash=digest AND NOT s.revoked AND s.expires_at>statement_timestamp() AND s.test_only
          AND g.action='data.query' AND g.expires_at>statement_timestamp()
          AND (g.scope='tenant' OR (g.scope='brand' AND g.brand_id=brand))
      )
    $$;
    ALTER FUNCTION ingest.resolve_bi_test_session(text) OWNER TO bi_v4_metrics_auth;
    ALTER FUNCTION ingest.authorize_bi_test(text,uuid,text) OWNER TO bi_v4_metrics_auth;
    REVOKE ALL ON FUNCTION ingest.resolve_bi_test_session(text),ingest.authorize_bi_test(text,uuid,text) FROM PUBLIC;
    GRANT EXECUTE ON FUNCTION ingest.resolve_bi_test_session(text),ingest.authorize_bi_test(text,uuid,text) TO bi_v4_metrics;
    GRANT SELECT ON ingest.crm_current TO bi_v4_metrics;
    CREATE POLICY metrics_current ON ingest.crm_current TO bi_v4_metrics
      USING(test_only AND tenant_id::text=nullif(current_setting('app.tenant_id',true),'')
        AND brand_id=nullif(current_setting('app.brand_id',true),''));
    ''')


def downgrade():
    raise RuntimeError('Explicit audited retention/revocation procedure required')
