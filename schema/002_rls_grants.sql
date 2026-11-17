-- BI 数据库自动同步版参考权限/行安全策略 | PostgreSQL 16+
-- 按顺序先执行 001_core.sql；以下仅为开发规格，仍须实际 Postgres 验证。
BEGIN;
DO $roles$
DECLARE role_name text;
BEGIN
    FOREACH role_name IN ARRAY ARRAY[
      'bi_api','bi_sync_worker','bi_export_worker','bi_connector_admin','bi_identity'
    ] LOOP
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=role_name) THEN
        EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOBYPASSRLS',role_name);
      END IF;
    END LOOP;
END;
$roles$;

REVOKE ALL ON SCHEMA bi FROM PUBLIC;
REVOKE ALL ON SCHEMA bi_platform FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA bi FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA bi_platform FROM PUBLIC;
GRANT USAGE ON SCHEMA bi TO bi_api,bi_sync_worker,bi_export_worker,bi_connector_admin,bi_identity;
GRANT USAGE ON SCHEMA bi_platform TO bi_sync_worker,bi_connector_admin;

CREATE OR REPLACE FUNCTION bi.current_tenant_uuid()
RETURNS uuid LANGUAGE sql STABLE
AS $func$
    SELECT NULLIF(current_setting('app.tenant_id', true), '')::uuid;
$func$;
REVOKE ALL ON FUNCTION bi.current_tenant_uuid() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION bi.current_tenant_uuid() TO
    bi_api,bi_sync_worker,bi_export_worker,bi_connector_admin;

ALTER TABLE bi.tenants ENABLE ROW LEVEL SECURITY;
ALTER TABLE bi.tenants FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_scope_guard ON bi.tenants FOR ALL TO
    bi_api,bi_sync_worker,bi_export_worker,bi_connector_admin
    USING (id=bi.current_tenant_uuid()) WITH CHECK (id=bi.current_tenant_uuid());
CREATE POLICY tenant_identity_lookup ON bi.tenants FOR SELECT TO bi_identity USING (true);

DO $policies$
DECLARE table_name text;
BEGIN
    FOREACH table_name IN ARRAY ARRAY[
      'tenant_memberships','brands','stores','roles','role_permissions',
      'role_assignments','tenant_invitations','data_sources','datasets',
      'dataset_fields','source_store_mappings','sync_pipelines',
      'sync_checkpoints','sync_runs','sync_quarantine_rows',
      'fact_orders','fact_store_day','metric_definitions','metric_versions',
      'dashboards','dashboard_widgets','export_jobs','audit_events'
    ] LOOP
        EXECUTE format('ALTER TABLE bi.%I ENABLE ROW LEVEL SECURITY',table_name);
        EXECUTE format('ALTER TABLE bi.%I FORCE ROW LEVEL SECURITY',table_name);
        EXECUTE format(
          'CREATE POLICY tenant_guard ON bi.%I FOR ALL TO bi_api,bi_sync_worker,bi_export_worker,bi_connector_admin USING (tenant_id = bi.current_tenant_uuid()) WITH CHECK (tenant_id = bi.current_tenant_uuid())',
          table_name);
    END LOOP;
END;
$policies$;
CREATE POLICY membership_identity_lookup ON bi.tenant_memberships FOR SELECT TO bi_identity USING (true);
CREATE POLICY invitation_identity_lookup ON bi.tenant_invitations FOR SELECT TO bi_identity USING (true);

-- 平台侧受限登记簿：普通租户 API/Identity/导出 Worker 无权读取。
-- source_connections 无 tenant_id，只有平台 Connector 管理和可信 Sync Worker 可访问。
-- source_tenant_routes 对 worker 开启 tenant-scoped RLS，平台管理员可跨租户维护路由。
ALTER TABLE bi_platform.source_tenant_routes ENABLE ROW LEVEL SECURITY;
ALTER TABLE bi_platform.source_tenant_routes FORCE ROW LEVEL SECURITY;
CREATE POLICY connector_route_admin ON bi_platform.source_tenant_routes
    FOR ALL TO bi_connector_admin USING (true) WITH CHECK (true);
CREATE POLICY connector_route_worker_read ON bi_platform.source_tenant_routes
    FOR SELECT TO bi_sync_worker USING (tenant_id = bi.current_tenant_uuid());

GRANT SELECT (id,slug,display_name,status,timezone) ON bi.tenants TO bi_api;
GRANT UPDATE (display_name,timezone) ON bi.tenants TO bi_api;
GRANT SELECT,INSERT,UPDATE ON bi.tenant_memberships TO bi_api;
GRANT SELECT,INSERT,UPDATE,DELETE ON bi.brands,bi.stores,bi.roles,bi.role_assignments,
    bi.metric_definitions,bi.metric_versions,bi.dashboards,bi.dashboard_widgets TO bi_api;
GRANT SELECT,INSERT,DELETE ON bi.role_permissions TO bi_api;
GRANT SELECT,INSERT,UPDATE ON bi.tenant_invitations TO bi_api;
GRANT SELECT ON bi.fact_orders,bi.fact_store_day TO bi_api;
GRANT SELECT,INSERT ON bi.export_jobs TO bi_api;
GRANT SELECT,INSERT ON bi.audit_events TO bi_api;
-- 商户侧只看逻辑数据源的健康概况，不见 connection_id/endpoint_ref/secret_ref。
GRANT SELECT (id,tenant_id,name,status,created_at,updated_at) ON bi.data_sources TO bi_api;
GRANT SELECT (id,tenant_id,data_source_id,name,entity_type,status,schema_version,created_at)
    ON bi.datasets TO bi_api;
GRANT SELECT (id,tenant_id,pipeline_key,dataset_id,data_source_id,sync_mode,interval_minutes,status,next_run_at)
    ON bi.sync_pipelines TO bi_api;
GRANT SELECT (tenant_id,pipeline_id,last_success_at,updated_at) ON bi.sync_checkpoints TO bi_api;
GRANT SELECT (id,tenant_id,pipeline_id,run_type,status,processed_rows,upserted_rows,
  quarantined_rows,error_code,created_at,started_at,finished_at)
    ON bi.sync_runs TO bi_api;

-- 受控平台配置服务的数据库凭据不得被普通 API/浏览器借用。
GRANT SELECT,INSERT,UPDATE,DELETE ON bi_platform.source_connections,
    bi_platform.source_tenant_routes,bi_platform.unrouted_source_events TO bi_connector_admin;
GRANT SELECT,INSERT,UPDATE,DELETE ON bi.data_sources,bi.datasets,bi.dataset_fields,
    bi.source_store_mappings,bi.sync_pipelines TO bi_connector_admin;
GRANT SELECT,INSERT ON bi.sync_checkpoints TO bi_connector_admin;
GRANT SELECT ON bi.tenants,bi.brands,bi.stores TO bi_connector_admin;
GRANT INSERT ON bi.audit_events TO bi_connector_admin;

-- 同步 Worker 每次必须 SET LOCAL app.tenant_id，行归属要校验 source_tenant_routes。
GRANT SELECT ON bi_platform.source_connections,bi_platform.source_tenant_routes TO bi_sync_worker;
GRANT INSERT ON bi_platform.unrouted_source_events TO bi_sync_worker;
GRANT SELECT ON bi.tenants,bi.brands,bi.stores,bi.data_sources,bi.datasets,
    bi.dataset_fields,bi.source_store_mappings,bi.sync_pipelines TO bi_sync_worker;
GRANT SELECT,INSERT,UPDATE ON bi.sync_checkpoints,bi.sync_runs TO bi_sync_worker;
GRANT SELECT,INSERT,UPDATE ON bi.sync_quarantine_rows TO bi_sync_worker;
GRANT SELECT,INSERT,UPDATE,DELETE ON bi.fact_orders,bi.fact_store_day TO bi_sync_worker;
GRANT INSERT ON bi.audit_events TO bi_sync_worker;

-- 导出 Worker 与源 DB 凭据隔离，权限撤销时必须服务端重新鉴权。
GRANT SELECT ON bi.tenants,bi.tenant_memberships,bi.brands,bi.stores,
    bi.roles,bi.role_permissions,bi.role_assignments,bi.fact_orders,bi.fact_store_day,
    bi.metric_definitions,bi.metric_versions,bi.dashboards,bi.dashboard_widgets TO bi_export_worker;
GRANT SELECT,UPDATE ON bi.export_jobs TO bi_export_worker;
GRANT INSERT ON bi.audit_events TO bi_export_worker;

GRANT SELECT,INSERT,UPDATE ON bi.user_accounts TO bi_identity;
GRANT SELECT (id,slug,display_name,status) ON bi.tenants TO bi_identity;
GRANT SELECT (id,tenant_id,user_id,status,permission_version) ON bi.tenant_memberships TO bi_identity;
GRANT SELECT (id,tenant_id,email,token_hash,status,expires_at) ON bi.tenant_invitations TO bi_identity;
-- bi_identity 不直接拥有跨租户写 membership 权限：由经过审计的邀请接受工作流实现。
COMMIT;
