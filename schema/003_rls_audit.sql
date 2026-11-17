-- 行安全审查辅助 SQL（需在执行 001、002 后运行）。
-- 返回行 != 0 / 'NOT_SECURE' 表示有待人工检查的缺失；不是自动测试通过报告。
WITH scope_tables(relname) AS (VALUES
  ('tenant_memberships'),('brands'),('stores'),('roles'),('role_permissions'),
  ('role_assignments'),('tenant_invitations'),('data_sources'),('datasets'),
  ('dataset_fields'),('source_store_mappings'),('sync_pipelines'),
  ('sync_checkpoints'),('sync_runs'),('sync_quarantine_rows'),
  ('fact_orders'),('fact_store_day'),('metric_definitions'),('metric_versions'),
  ('dashboards'),('dashboard_widgets'),('export_jobs'),('audit_events')
)
SELECT t.relname AS expected_table,
       c.relrowsecurity AS rls_enabled,
       c.relforcerowsecurity AS force_rls,
       CASE WHEN c.oid IS NULL OR NOT c.relrowsecurity OR NOT c.relforcerowsecurity
            THEN 'NOT_SECURE' ELSE 'OK' END AS check_status
FROM scope_tables t
LEFT JOIN pg_namespace n ON n.nspname = 'bi'
LEFT JOIN pg_class c ON c.relnamespace=n.oid AND c.relname=t.relname AND c.relkind='r'
ORDER BY 1;

-- 普通 BI API 不能读取物理源库凭据表，也不能修改同步源定义。
SELECT
    has_table_privilege('bi_api','bi_platform.source_connections','SELECT') AS api_cannot_read_connections_should_be_false,
    has_table_privilege('bi_api','bi_platform.source_tenant_routes','SELECT') AS api_cannot_read_routes_should_be_false,
    has_table_privilege('bi_api','bi.sync_pipelines','INSERT') AS api_cannot_create_pipeline_should_be_false,
    has_table_privilege('bi_api','bi.fact_orders','UPDATE') AS api_cannot_change_fact_should_be_false;

-- 来源共享路由为平台受限对象；Worker 查看时仍需租户 RLS。
SELECT relname, relrowsecurity, relforcerowsecurity
FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
WHERE n.nspname='bi_platform' AND relname='source_tenant_routes';
