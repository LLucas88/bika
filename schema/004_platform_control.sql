-- BI SaaS V3.0：平台管理与未来租户存储路由参考 SQL
-- 依赖 001_core.sql 和 002_rls_grants.sql；仍需在 PG 17/18 测试实例验证。
-- 本文件只有控制面元数据，不代表已经实现动态切库、平台审批工作流。
BEGIN;

-- 平台身份只由可信平台入口/内部服务读取，不允许 tenant API 直接查询。
CREATE TABLE bi_platform.platform_admins (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL UNIQUE REFERENCES bi.user_accounts(id),
    platform_role text NOT NULL CHECK (platform_role IN ('platform_owner','data_integrator','security_auditor')),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended','revoked')),
    mfa_required boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- 平台高风险操作审计：只追加，不给普通服务 UPDATE/DELETE。
CREATE TABLE bi_platform.platform_audit_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_user_id uuid REFERENCES bi.user_accounts(id),
    tenant_id uuid REFERENCES bi.tenants(id),
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id uuid,
    outcome text NOT NULL CHECK (outcome IN ('allowed','denied','error')),
    request_id text,
    change_ticket text,
    details_redacted jsonb NOT NULL DEFAULT '{}'::jsonb,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    CHECK (jsonb_typeof(details_redacted) = 'object')
);
CREATE INDEX idx_platform_audit_occurred_at ON bi_platform.platform_audit_events(occurred_at DESC);
CREATE INDEX idx_platform_audit_tenant_time ON bi_platform.platform_audit_events(tenant_id,occurred_at DESC);

-- 未来混合租户形态的元数据；MVP 模式只允许 shared。
-- 仅在经过双库对账/权限审计/切换演练之后，才真正使用 dedicated 路由。
CREATE TABLE bi_platform.tenant_storage_placements (
    tenant_id uuid PRIMARY KEY REFERENCES bi.tenants(id),
    storage_mode text NOT NULL DEFAULT 'shared' CHECK (storage_mode IN ('shared','dedicated')),
    database_ref text,
    migration_state text NOT NULL DEFAULT 'stable'
        CHECK (migration_state IN ('stable','preparing','copying','validating','cutting_over','rollback')),
    placement_version integer NOT NULL DEFAULT 1 CHECK (placement_version > 0),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (
        (storage_mode='shared' AND database_ref IS NULL)
        OR (storage_mode='dedicated' AND database_ref IS NOT NULL AND length(trim(database_ref)) > 0)
    )
);

-- 内部进程的 runtime role 应由部署系统颁发独立 LOGIN 凭据并限制成员继承。
DO $roles$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='bi_platform_admin') THEN
    CREATE ROLE bi_platform_admin NOLOGIN NOSUPERUSER NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='bi_provisioner') THEN
    CREATE ROLE bi_provisioner NOLOGIN NOSUPERUSER NOBYPASSRLS;
  END IF;
END;
$roles$;

REVOKE ALL ON bi_platform.platform_admins FROM PUBLIC;
REVOKE ALL ON bi_platform.platform_audit_events FROM PUBLIC;
REVOKE ALL ON bi_platform.tenant_storage_placements FROM PUBLIC;
GRANT USAGE ON SCHEMA bi_platform TO bi_platform_admin,bi_provisioner;
GRANT USAGE ON SCHEMA bi TO bi_provisioner;
GRANT EXECUTE ON FUNCTION bi.current_tenant_uuid() TO bi_provisioner;

-- 只读平台身份的服务角色，本身不允许访问租户业务事实。
GRANT SELECT ON bi_platform.platform_admins TO bi_platform_admin;
GRANT INSERT ON bi_platform.platform_audit_events TO bi_platform_admin;
-- 数据集成过程也必须落审计。
GRANT INSERT ON bi_platform.platform_audit_events TO bi_connector_admin,bi_sync_worker;
GRANT SELECT ON bi_platform.tenant_storage_placements TO bi_platform_admin;

-- 受控租户开通作业，服务端先签发 UUID 并 SET LOCAL app.tenant_id 后创建。
-- 不要将 bi_provisioner 权限复用到商户 API / 同步 Worker / Web。
CREATE POLICY provisioner_tenants_scope ON bi.tenants FOR ALL TO bi_provisioner
    USING (id = bi.current_tenant_uuid())
    WITH CHECK (id = bi.current_tenant_uuid());
GRANT SELECT,INSERT,UPDATE ON bi.tenants TO bi_provisioner;

DO $provisioner_policy$
DECLARE obj text;
BEGIN
  FOREACH obj IN ARRAY ARRAY['tenant_memberships','brands','stores','roles','role_permissions','role_assignments'] LOOP
    EXECUTE format('CREATE POLICY provisioner_scope ON bi.%I FOR ALL TO bi_provisioner USING (tenant_id=bi.current_tenant_uuid()) WITH CHECK (tenant_id=bi.current_tenant_uuid())',obj);
  END LOOP;
END;
$provisioner_policy$;
GRANT SELECT,INSERT,UPDATE ON bi.tenant_memberships,bi.brands,bi.stores,bi.roles,bi.role_assignments TO bi_provisioner;
GRANT SELECT,INSERT,DELETE ON bi.role_permissions TO bi_provisioner;
GRANT SELECT ON bi.user_accounts TO bi_provisioner;
GRANT SELECT,INSERT,UPDATE ON bi_platform.platform_admins TO bi_provisioner;
GRANT SELECT,INSERT,UPDATE ON bi_platform.tenant_storage_placements TO bi_provisioner;
GRANT INSERT ON bi_platform.platform_audit_events TO bi_provisioner;

COMMIT;
