-- BI 多租户平台参考迁移 001 | PostgreSQL 16+
-- 重要：由迁移/对象 owner 执行；不应作为已验证的生产迁移直接应用。
-- 密钥、角色 LOGIN 凭据在基础设施/Secret Manager 中配置。
BEGIN;

CREATE SCHEMA IF NOT EXISTS bi;
CREATE SCHEMA IF NOT EXISTS bi_platform;

-- 1) 企业：租户=独立客户的数据隔离单位
CREATE TABLE bi.tenants (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    slug text NOT NULL UNIQUE,
    display_name text NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended','closed')),
    timezone text NOT NULL DEFAULT 'Asia/Shanghai',
    plan_code text NOT NULL DEFAULT 'standard',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (length(trim(slug)) > 0),
    CHECK (length(trim(display_name)) > 0)
);

-- 2) 全局身份库（隔离出独立 identity service；不是租户业务数据表）
CREATE TABLE bi.user_accounts (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email text NOT NULL,
    password_hash text, -- 可改接 OIDC；本列必须是强密码哈希，绝不存明文
    display_name text NOT NULL,
    is_active boolean NOT NULL DEFAULT true,
    auth_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK (email = trim(email)),
    CHECK (length(trim(email)) > 3)
);
CREATE UNIQUE INDEX uq_bi_user_email_ci ON bi.user_accounts (lower(email));

-- 3) 成员资格：User 与 Tenant N:N
CREATE TABLE bi.tenant_memberships (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES bi.tenants(id),
    user_id uuid NOT NULL REFERENCES bi.user_accounts(id),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('invited','active','suspended','revoked')),
    permission_version integer NOT NULL DEFAULT 1,
    joined_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, user_id)
);
CREATE INDEX idx_bi_memberships_user_status ON bi.tenant_memberships(user_id, status);

-- 4) 品牌与门店的归属由组合外键锁定
CREATE TABLE bi.brands (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES bi.tenants(id),
    brand_code text NOT NULL,
    name text NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, brand_code)
);
CREATE TABLE bi.stores (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    brand_id uuid NOT NULL,
    store_code text NOT NULL,
    name text NOT NULL,
    timezone text NOT NULL DEFAULT 'Asia/Shanghai',
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id,brand_id) REFERENCES bi.brands(tenant_id,id),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, brand_id, id),
    UNIQUE (tenant_id, brand_id, store_code)
);
CREATE INDEX idx_bi_stores_tenant_brand ON bi.stores (tenant_id, brand_id);

-- 5) 角色 / 权限键 / 授权绑定
CREATE TABLE bi.roles (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES bi.tenants(id),
    role_key text NOT NULL,
    label text NOT NULL,
    is_system boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,role_key)
);
CREATE TABLE bi.role_permissions (
    tenant_id uuid NOT NULL,
    role_id uuid NOT NULL,
    permission_key text NOT NULL,
    PRIMARY KEY (tenant_id,role_id,permission_key),
    FOREIGN KEY (tenant_id,role_id) REFERENCES bi.roles(tenant_id,id) ON DELETE CASCADE
);
CREATE TABLE bi.role_assignments (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    membership_id uuid NOT NULL,
    role_id uuid NOT NULL,
    scope_type text NOT NULL CHECK (scope_type IN ('tenant','brand','store')),
    brand_id uuid,
    store_id uuid,
    expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id,membership_id) REFERENCES bi.tenant_memberships(tenant_id,id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id,role_id) REFERENCES bi.roles(tenant_id,id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id,brand_id) REFERENCES bi.brands(tenant_id,id),
    FOREIGN KEY (tenant_id,store_id) REFERENCES bi.stores(tenant_id,id),
    UNIQUE (tenant_id,id),
    UNIQUE NULLS NOT DISTINCT (tenant_id,membership_id,role_id,scope_type,brand_id,store_id),
    CHECK (
        (scope_type = 'tenant' AND brand_id IS NULL AND store_id IS NULL)
        OR (scope_type = 'brand' AND brand_id IS NOT NULL AND store_id IS NULL)
        OR (scope_type = 'store' AND brand_id IS NULL AND store_id IS NOT NULL)
    )
);
CREATE INDEX idx_bi_assignments_member ON bi.role_assignments(tenant_id, membership_id);

-- 6) 邀请：令牌只存单向哈希；实际分配角色需在接受邀请时服务端校验
CREATE TABLE bi.tenant_invitations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES bi.tenants(id),
    email text NOT NULL,
    token_hash text NOT NULL UNIQUE,
    invited_by_membership_id uuid NOT NULL,
    proposed_grants jsonb NOT NULL DEFAULT '[]'::jsonb,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','accepted','revoked','expired')),
    expires_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id,invited_by_membership_id) REFERENCES bi.tenant_memberships(tenant_id,id),
    UNIQUE (tenant_id,id),
    CHECK (jsonb_typeof(proposed_grants) = 'array')
);
CREATE UNIQUE INDEX uq_bi_pending_invitation_email
    ON bi.tenant_invitations (tenant_id,lower(email)) WHERE status = 'pending';

-- 7) 平台侧物理数据库连接；租户 API 不具备读取权限
-- 连接只保存 Secret Manager 引用，配置不得包含明文凭据。
CREATE TABLE bi_platform.source_connections (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    connection_key text NOT NULL UNIQUE,
    display_name text NOT NULL,
    engine text NOT NULL CHECK (engine IN ('postgresql','mysql')),
    scope_mode text NOT NULL CHECK (scope_mode IN ('dedicated','shared')),
    dedicated_tenant_id uuid REFERENCES bi.tenants(id),
    endpoint_ref text NOT NULL,
    secret_ref text NOT NULL,
    status text NOT NULL DEFAULT 'disabled' CHECK (status IN ('active','disabled','error')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((scope_mode = 'dedicated' AND dedicated_tenant_id IS NOT NULL)
       OR (scope_mode = 'shared' AND dedicated_tenant_id IS NULL))
);

-- 每租户一个“逻辑数据源绑定”，物理连接由平台全权管理
CREATE TABLE bi.data_sources (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES bi.tenants(id),
    connection_id uuid NOT NULL REFERENCES bi_platform.source_connections(id),
    name text NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled','error')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,id,connection_id),
    UNIQUE (tenant_id,connection_id),
    UNIQUE (tenant_id,name)
);

-- 数据源内的“外部组织键”全局只能对应一个租户（同连接内防串路由）
-- dedicated 连接使用预留键 __dedicated__；必须在受控平台服务内验证
-- dedicated_tenant_id = 当前租户；shared 连接只能使用真实外部组织键。
CREATE TABLE bi_platform.source_tenant_routes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    connection_id uuid NOT NULL REFERENCES bi_platform.source_connections(id),
    tenant_id uuid NOT NULL,
    data_source_id uuid NOT NULL,
    external_org_key text NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id,data_source_id,connection_id)
        REFERENCES bi.data_sources(tenant_id,id,connection_id),
    UNIQUE (connection_id,external_org_key),
    UNIQUE (tenant_id,data_source_id,external_org_key),
    CHECK (length(trim(external_org_key)) > 0)
);

-- 无法确认 tenant 的源组织键：只能进入平台级未分配隔离区（不属于任何租户）
CREATE TABLE bi_platform.unrouted_source_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    connection_id uuid NOT NULL REFERENCES bi_platform.source_connections(id),
    external_org_hash text, -- 不保存未经审查的原始组织标识
    source_row_hash text NOT NULL,
    reason_code text NOT NULL,
    redacted_details jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','ignored')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (connection_id,source_row_hash,reason_code),
    CHECK (jsonb_typeof(redacted_details)='object')
);

CREATE TABLE bi.datasets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    data_source_id uuid NOT NULL,
    name text NOT NULL,
    entity_type text NOT NULL CHECK (entity_type IN ('order_detail','store_day_aggregate')),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','active','disabled')),
    schema_version integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id,data_source_id) REFERENCES bi.data_sources(tenant_id,id),
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,id,data_source_id),
    UNIQUE (tenant_id,name)
);
CREATE TABLE bi.dataset_fields (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    dataset_id uuid NOT NULL,
    source_column text NOT NULL,
    canonical_column text NOT NULL,
    logical_type text NOT NULL CHECK (logical_type IN ('string','integer','decimal','timestamp','date','boolean')),
    is_required boolean NOT NULL DEFAULT false,
    transform_options jsonb NOT NULL DEFAULT '{}'::jsonb,
    FOREIGN KEY (tenant_id,dataset_id) REFERENCES bi.datasets(tenant_id,id) ON DELETE CASCADE,
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,dataset_id,canonical_column),
    CHECK (jsonb_typeof(transform_options) = 'object')
);

-- 外部商户/品牌归属先由 org route 保证；外部门店编号必须映射到本租户门店
CREATE TABLE bi.source_store_mappings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    data_source_id uuid NOT NULL,
    external_org_key text NOT NULL,
    external_store_key text NOT NULL,
    brand_id uuid NOT NULL,
    store_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id,data_source_id) REFERENCES bi.data_sources(tenant_id,id),
    FOREIGN KEY (tenant_id,brand_id,store_id) REFERENCES bi.stores(tenant_id,brand_id,id),
    FOREIGN KEY (tenant_id,data_source_id,external_org_key)
        REFERENCES bi_platform.source_tenant_routes(tenant_id,data_source_id,external_org_key),
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,data_source_id,external_org_key,external_store_key),
    UNIQUE (tenant_id,data_source_id,external_org_key,external_store_key,brand_id,store_id)
);

-- 8) 后台定时同步：pipeline/持久水位点/任务运行/隔离区
CREATE TABLE bi.sync_pipelines (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    dataset_id uuid NOT NULL,
    data_source_id uuid NOT NULL,
    pipeline_key text NOT NULL,
    source_relation text NOT NULL, -- 严格标识符白名单，禁止自由 SQL 或远端任意 URL
    source_org_column text,         -- shared 连接强制设置且在 Connector 校验
    cursor_column text,             -- incremental_ts 必填且须是可靠更新时间列
    primary_key_column text NOT NULL,
    sync_mode text NOT NULL DEFAULT 'incremental_ts'
        CHECK (sync_mode IN ('incremental_ts','full_snapshot')),
    interval_minutes integer NOT NULL DEFAULT 15 CHECK (interval_minutes BETWEEN 5 AND 1440),
    overlap_seconds integer NOT NULL DEFAULT 300 CHECK (overlap_seconds BETWEEN 0 AND 86400),
    batch_size integer NOT NULL DEFAULT 1000 CHECK (batch_size BETWEEN 100 AND 20000),
    status text NOT NULL DEFAULT 'disabled'
        CHECK (status IN ('active','paused','disabled','error')),
    mapping_version integer NOT NULL DEFAULT 1 CHECK (mapping_version > 0),
    next_run_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id,dataset_id,data_source_id)
        REFERENCES bi.datasets(tenant_id,id,data_source_id),
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,id,data_source_id),
    UNIQUE (tenant_id,pipeline_key),
    CHECK (sync_mode <> 'incremental_ts' OR cursor_column IS NOT NULL),
    CHECK (length(trim(primary_key_column)) > 0)
);
CREATE INDEX idx_bi_sync_pipeline_due ON bi.sync_pipelines(status,next_run_at)
    WHERE status = 'active';

-- 仅在目标库事实数据事务成功提交时推进检查点
CREATE TABLE bi.sync_checkpoints (
    tenant_id uuid NOT NULL,
    pipeline_id uuid NOT NULL,
    cursor_value jsonb NOT NULL DEFAULT '{}'::jsonb,
    version bigint NOT NULL DEFAULT 0,
    last_success_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tenant_id,pipeline_id),
    FOREIGN KEY (tenant_id,pipeline_id) REFERENCES bi.sync_pipelines(tenant_id,id),
    CHECK (jsonb_typeof(cursor_value) = 'object' AND version >= 0)
);

CREATE TABLE bi.sync_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    pipeline_id uuid NOT NULL,
    data_source_id uuid NOT NULL,
    run_key text NOT NULL,
    run_type text NOT NULL CHECK (run_type IN ('initial','scheduled','retry','reconcile','backfill')),
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued','running','succeeded','failed','cancelled')),
    cursor_from jsonb NOT NULL DEFAULT '{}'::jsonb,
    cursor_to jsonb NOT NULL DEFAULT '{}'::jsonb,
    processed_rows bigint NOT NULL DEFAULT 0,
    upserted_rows bigint NOT NULL DEFAULT 0,
    unchanged_rows bigint NOT NULL DEFAULT 0,
    quarantined_rows bigint NOT NULL DEFAULT 0,
    error_code text,
    error_message_redacted text,
    created_at timestamptz NOT NULL DEFAULT now(),
    started_at timestamptz,
    finished_at timestamptz,
    FOREIGN KEY (tenant_id,pipeline_id,data_source_id)
        REFERENCES bi.sync_pipelines(tenant_id,id,data_source_id),
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,id,data_source_id),
    UNIQUE (tenant_id,pipeline_id,run_key),
    CHECK (processed_rows >= 0 AND upserted_rows >= 0 AND unchanged_rows >= 0 AND quarantined_rows >= 0),
    CHECK (jsonb_typeof(cursor_from) = 'object' AND jsonb_typeof(cursor_to) = 'object')
);
CREATE INDEX idx_bi_sync_runs_tenant_date ON bi.sync_runs(tenant_id,created_at DESC);

-- 缺少或冲突的组织、门店映射必须隔离，不能猜测归属并发布
CREATE TABLE bi.sync_quarantine_rows (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    sync_run_id uuid NOT NULL,
    source_row_hash text NOT NULL,
    reason_code text NOT NULL,
    redacted_details jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','resolved','ignored')),
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    FOREIGN KEY (tenant_id,sync_run_id) REFERENCES bi.sync_runs(tenant_id,id),
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,sync_run_id,source_row_hash,reason_code),
    CHECK (jsonb_typeof(redacted_details) = 'object')
);

-- 9a) 订单明细事实：一条 (source+org+store+外部订单 ID) 一行
CREATE TABLE bi.fact_orders (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    brand_id uuid NOT NULL,
    store_id uuid NOT NULL,
    data_source_id uuid NOT NULL,
    external_org_key text NOT NULL,
    external_store_key text NOT NULL,
    last_sync_run_id uuid,
    external_order_id text NOT NULL,
    placed_at timestamptz,
    business_date date NOT NULL,
    status text NOT NULL CHECK (status IN ('valid','cancelled','refunded','partially_refunded','unknown')),
    currency char(3) NOT NULL DEFAULT 'CNY',
    gross_amount numeric(18,2),
    net_amount numeric(18,2),
    refund_amount numeric(18,2),
    item_units numeric(18,3),
    source_updated_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id,brand_id,store_id) REFERENCES bi.stores(tenant_id,brand_id,id),
    FOREIGN KEY (tenant_id,data_source_id,external_org_key,external_store_key,brand_id,store_id)
      REFERENCES bi.source_store_mappings(tenant_id,data_source_id,external_org_key,external_store_key,brand_id,store_id),
    FOREIGN KEY (tenant_id,data_source_id) REFERENCES bi.data_sources(tenant_id,id),
    FOREIGN KEY (tenant_id,last_sync_run_id,data_source_id) REFERENCES bi.sync_runs(tenant_id,id,data_source_id),
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,data_source_id,external_org_key,external_store_key,external_order_id),
    CHECK (item_units IS NULL OR item_units >= 0)
);
CREATE INDEX idx_bi_fact_order_store_day ON bi.fact_orders(tenant_id,store_id,business_date);
CREATE INDEX idx_bi_fact_order_brand_day ON bi.fact_orders(tenant_id,brand_id,business_date);
CREATE INDEX idx_bi_fact_order_day ON bi.fact_orders(tenant_id,business_date);

-- 9b) 仅有门店日汇总的数据库来源不能伪造成“订单明细”；单独存储
CREATE TABLE bi.fact_store_day (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    brand_id uuid NOT NULL,
    store_id uuid NOT NULL,
    data_source_id uuid NOT NULL,
    external_org_key text NOT NULL,
    external_store_key text NOT NULL,
    last_sync_run_id uuid,
    business_date date NOT NULL,
    currency char(3) NOT NULL DEFAULT 'CNY',
    net_amount numeric(18,2),
    valid_orders bigint,
    item_units numeric(18,3),
    source_updated_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id,brand_id,store_id) REFERENCES bi.stores(tenant_id,brand_id,id),
    FOREIGN KEY (tenant_id,data_source_id,external_org_key,external_store_key,brand_id,store_id)
      REFERENCES bi.source_store_mappings(tenant_id,data_source_id,external_org_key,external_store_key,brand_id,store_id),
    FOREIGN KEY (tenant_id,data_source_id) REFERENCES bi.data_sources(tenant_id,id),
    FOREIGN KEY (tenant_id,last_sync_run_id,data_source_id) REFERENCES bi.sync_runs(tenant_id,id,data_source_id),
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,data_source_id,external_org_key,external_store_key,business_date),
    CHECK (valid_orders IS NULL OR valid_orders >= 0),
    CHECK (item_units IS NULL OR item_units >= 0)
);
CREATE INDEX idx_bi_fact_store_day_scope ON bi.fact_store_day(tenant_id,store_id,business_date);
CREATE INDEX idx_bi_fact_store_day_brand ON bi.fact_store_day(tenant_id,brand_id,business_date);

-- 10) 指标与版本：只存白名单 DSL，不执行用户注入的 SQL
CREATE TABLE bi.metric_definitions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES bi.tenants(id),
    metric_key text NOT NULL,
    label text NOT NULL,
    description text,
    unit text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,metric_key)
);
CREATE TABLE bi.metric_versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    metric_id uuid NOT NULL,
    version integer NOT NULL,
    definition jsonb NOT NULL,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published','retired')),
    is_current boolean NOT NULL DEFAULT false,
    published_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id,metric_id) REFERENCES bi.metric_definitions(tenant_id,id) ON DELETE CASCADE,
    UNIQUE (tenant_id,id),
    UNIQUE (tenant_id,metric_id,version),
    CHECK (version > 0 AND jsonb_typeof(definition) = 'object'),
    CHECK (NOT is_current OR status = 'published')
);
CREATE UNIQUE INDEX uq_bi_current_metric_version
    ON bi.metric_versions (tenant_id,metric_id) WHERE is_current;

-- 11) 看板与图表
CREATE TABLE bi.dashboards (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES bi.tenants(id),
    title text NOT NULL,
    owner_membership_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published','archived')),
    layout_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    revision integer NOT NULL DEFAULT 1,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id,owner_membership_id) REFERENCES bi.tenant_memberships(tenant_id,id),
    UNIQUE (tenant_id,id),
    CHECK (jsonb_typeof(layout_json) = 'object' AND revision > 0)
);
CREATE TABLE bi.dashboard_widgets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    dashboard_id uuid NOT NULL,
    metric_version_id uuid NOT NULL,
    visualization text NOT NULL CHECK (visualization IN ('kpi','line','bar','pie','table')),
    title text NOT NULL,
    query_config jsonb NOT NULL DEFAULT '{}'::jsonb,
    display_config jsonb NOT NULL DEFAULT '{}'::jsonb,
    order_index integer NOT NULL DEFAULT 0,
    FOREIGN KEY (tenant_id,dashboard_id) REFERENCES bi.dashboards(tenant_id,id) ON DELETE CASCADE,
    FOREIGN KEY (tenant_id,metric_version_id) REFERENCES bi.metric_versions(tenant_id,id),
    UNIQUE (tenant_id,id),
    CHECK (jsonb_typeof(query_config) = 'object' AND jsonb_typeof(display_config) = 'object')
);
CREATE INDEX idx_bi_widgets_dashboard ON bi.dashboard_widgets(tenant_id,dashboard_id,order_index);

-- 12) 导出与审计
CREATE TABLE bi.export_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL,
    requested_by_membership_id uuid NOT NULL,
    dashboard_id uuid,
    export_format text NOT NULL CHECK (export_format IN ('csv','xlsx')),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','succeeded','failed','expired')),
    storage_object_key text,
    request_payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    access_scope_snapshot jsonb NOT NULL DEFAULT '{}'::jsonb,
    expires_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    FOREIGN KEY (tenant_id,requested_by_membership_id) REFERENCES bi.tenant_memberships(tenant_id,id),
    FOREIGN KEY (tenant_id,dashboard_id) REFERENCES bi.dashboards(tenant_id,id),
    UNIQUE (tenant_id,id),
    CHECK (jsonb_typeof(request_payload) = 'object' AND jsonb_typeof(access_scope_snapshot) = 'object')
);
CREATE INDEX idx_bi_exports_tenant_created ON bi.export_jobs(tenant_id,created_at DESC);

CREATE TABLE bi.audit_events (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES bi.tenants(id),
    actor_user_id uuid REFERENCES bi.user_accounts(id),
    action text NOT NULL,
    resource_type text NOT NULL,
    resource_id uuid,
    outcome text NOT NULL CHECK (outcome IN ('allowed','denied','error')),
    request_id text,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    CHECK (jsonb_typeof(metadata) = 'object')
);
CREATE INDEX idx_bi_audit_tenant_date ON bi.audit_events(tenant_id,occurred_at DESC);

COMMIT;
