> **V3 定稿注释**：如果本文件与 `docs/00-FINAL-ARCHITECTURE.md` 不一致，以该最终定稿为准；`schema/004_platform_control.sql` 增加平台控制面表。

# 数据库结构与 ER 设计（自动数据库同步版）

## 1. 数据存储边界

- **业务源库（外部）**：订单、会员、活动的事务数据库，平台只有受限制的读取凭据；不把 BI 查询转发给源库执行。
- **BI PostgreSQL（内部）**：全局身份与连接登记簿、租户/权限、同步元数据、水位点、标准事实、指标及看板配置。
- **Redis**：定时任务的协调与租户隔离查询缓存；真实 checkpoint 必须保存 PostgreSQL，不能只靠 Redis。
- **对象存储**：只用于平台生成的异步导出、备份/安全归档；**不是商户源文件上传入口**。
- **未来 ClickHouse**：单独建设 OLAP 时必须重新实现强制租户和品牌/门店过滤，PostgreSQL RLS 不会自动保护它。

## 2. 28 张业务基线表 + 3 张平台补充表（V3 合计 31 张）

| 表 | 领域 | 关键关系 / 唯一性 |
|---|---|---|
| `bi.tenants` | 租户目录 | 唯一 tenant id |
| `bi.user_accounts` | 身份 | 唯一 email；只由身份域访问 |
| `bi.tenant_memberships` | 成员 | `(tenant_id,user_id)` |
| `bi.brands` | 品牌 | `(tenant_id,brand_code)` |
| `bi.stores` | 门店 | `(tenant_id,brand_id,store_code)` |
| `bi.roles` | 权限 | `(tenant_id,role_key)` |
| `bi.role_permissions` | 权限 | `(tenant_id,role_id,permission_key)` |
| `bi.role_assignments` | 权限 | 角色 + tenant/brand/store scope |
| `bi.tenant_invitations` | 组织 | 单向邀请令牌哈希 |
| `bi_platform.source_connections` | 平台连接目录 | 物理数据库连接，Secret/endpoint 只存引用；非租户 API 可读 |
| `bi.data_sources` | 租户逻辑数据源 | `(tenant_id,id,connection_id)` 绑定物理源 |
| `bi_platform.source_tenant_routes` | 平台路由 | `(connection_id,external_org_key)` 全局唯一映射到租户 |
| `bi_platform.unrouted_source_events` | 平台级隔离 | 无法归属租户的源事件摘要，仅平台内部访问 |
| `bi.datasets` | 数据建模 | `(tenant_id,id,data_source_id)` |
| `bi.dataset_fields` | 字段映射 | `(tenant_id,dataset_id,canonical_column)` |
| `bi.source_store_mappings` | 门店路由 | `(tenant_id,data_source_id,external_org_key,external_store_key)` |
| `bi.sync_pipelines` | 同步定义 | `(tenant_id,pipeline_key)` |
| `bi.sync_checkpoints` | 水位点 | `(tenant_id,pipeline_id)` |
| `bi.sync_runs` | 同步运行 | `(tenant_id,pipeline_id,run_key)` |
| `bi.sync_quarantine_rows` | 异常隔离 | `(tenant_id,sync_run_id,source_row_hash,reason_code)` |
| `bi.fact_orders` | 订单事实 | `(tenant_id,data_source_id,external_org_key,external_store_key,external_order_id)` |
| `bi.fact_store_day` | 门店日事实 | `(tenant_id,data_source_id,external_org_key,external_store_key,business_date)` |
| `bi.metric_definitions` | 指标字典 | `(tenant_id,metric_key)` |
| `bi.metric_versions` | 指标版本 | `(tenant_id,metric_id,version)` |
| `bi.dashboards` | 看板 | `(tenant_id,id)` |
| `bi.dashboard_widgets` | 图表组件 | `(tenant_id,id)` |
| `bi.export_jobs` | 导出 | `(tenant_id,id)` |
| `bi.audit_events` | 审计 | 每次安全敏感操作追加记录 |

新增 `schema/004_platform_control.sql` 的 `bi_platform.platform_admins`、`bi_platform.platform_audit_events`、`bi_platform.tenant_storage_placements` 为平台高权隔离、审计和未来混合存储预留。它们**不向普通 Tenant API 授权**。

## 3. 核心 ER 图（精简逻辑）

```mermaid
erDiagram
  TENANTS ||--o{ BRANDS : owns
  BRANDS ||--o{ STORES : owns
  TENANTS ||--o{ TENANT_MEMBERSHIPS : authorizes
  USER_ACCOUNTS ||--o{ TENANT_MEMBERSHIPS : joins
  TENANT_MEMBERSHIPS ||--o{ ROLE_ASSIGNMENTS : holds
  ROLES ||--o{ ROLE_ASSIGNMENTS : grants
  SOURCE_CONNECTIONS ||--o{ DATA_SOURCES : supplies
  SOURCE_CONNECTIONS ||--o{ SOURCE_TENANT_ROUTES : directs
  SOURCE_CONNECTIONS ||--o{ UNROUTED_SOURCE_EVENTS : quarantines
  DATA_SOURCES ||--o{ DATASETS : exposes
  SOURCE_TENANT_ROUTES ||--o{ SOURCE_STORE_MAPPINGS : restricts
  DATASETS ||--o{ SYNC_PIPELINES : defines
  SYNC_PIPELINES ||--|| SYNC_CHECKPOINTS : tracks
  SYNC_PIPELINES ||--o{ SYNC_RUNS : executes
  SYNC_RUNS ||--o{ SYNC_QUARANTINE_ROWS : quarantines
  SYNC_RUNS ||--o{ FACT_ORDERS : produces
  SYNC_RUNS ||--o{ FACT_STORE_DAY : produces
  TENANTS ||--o{ METRIC_DEFINITIONS : owns
  METRIC_DEFINITIONS ||--o{ METRIC_VERSIONS : publishes
  TENANTS ||--o{ DASHBOARDS : owns
  DASHBOARDS ||--o{ DASHBOARD_WIDGETS : displays
  TENANTS ||--o{ EXPORT_JOBS : owns
```

本图只是逻辑关系，实际跨租户约束由 SQL 中的组合外键、RLS、平台路由及业务鉴权共同承担。

## 4. 源数据归属的三层控制

1. **物理连接归属**：`source_connections.scope_mode` = `dedicated` 时必须绑定唯一 `dedicated_tenant_id`；共享连接可以对应多个租户，但不能绕过外部组织键。
2. **外部组织路由**：`source_tenant_routes` 中 `(connection_id,external_org_key)` 唯一，禁止同一个外部组织同时发往两个租户。
3. **外部门店映射**：源记录的 `external_org_key + external_store_key` 必须命中对应 `source_store_mappings`；事实表还通过包含 `brand_id/store_id` 的六列组合外键强制一致；否则 quarantine，不写事实。

**关键安全注意**：SQL 参考结构中的 `scope_mode` 与路由行跨表的一致性需要平台服务的事务级校验；Codex 应继续补数据库约束触发器或等价事务验证并添加专门测试，不能仅凭 UNIQUE 就认为完成全链路路由安全。映射发生变化应暂停受影响 pipeline 并审核回填/更正历史数据，防止旧数据残留在错误租户。

## 5. 事实粒度与指标口径

- `fact_orders`：一条源订单一行，幂等键为 `(tenant_id,data_source_id,external_org_key,external_store_key,external_order_id)`；记录 `source_updated_at`、`last_sync_run_id`，允许数据迟到和冲正。
- `fact_store_day`：外部数据库已预先汇总的门店日事实，按外部组织+外部门店+日期去重，不具备逐订单下钻能力，不能伪造成订单明细。
- `fact_orders` 与 `fact_store_day` 可能涵盖重叠经营数据，`metric_version` 必须选择权威来源/时间区间，禁止将两者叠加。
- 客单价总计 = 聚合净交易额 / 聚合有效订单数；会员复购/订单状态口径需先确认实际字段。
- 未覆盖的品牌、日期或缺字段必须返回缺失/不可用，不擅自填零。

## 6. 同步数据结构细节

**`sync_pipelines`**：定义数据集、源关系（allowlist）、组织过滤列、唯一键列、更新时间列、`sync_mode`、间隔、迟到重放窗口、batch size、状态、映射版本。MVP 仅支持 `incremental_ts`（可靠更新时间）和限定体量的 `full_snapshot`；CDC 留作独立适配器。

**`sync_checkpoints`**：保存 `(updated_at, tie_breaker_primary_key)` 或其他稳定游标的 JSON 结构，`version` 用于乐观并发；只有完成目标库事务后推进。没有安全水位点时启动首次回填。

**`sync_runs`**：记录 run key、pipeline id、源 binding id、状态、起止游标、读写/隔离数量、脱敏错误、开始/结束时间。唯一 run key 控制重试幂等，必要时新增 attempt 事件日志。

**`sync_quarantine_rows`**：保存**脱敏**的错误摘要和来源记录哈希，不保存未经审查的原始个人信息或连接密钥；未知租户组织键不能随便分配给现有租户，应写到 `bi_platform.unrouted_source_events` 的平台级未归属隔离区调查，禁止落入任何客户事实表。

**进阶数据质量表**：如有源库软删除/作废，优先映射为标准状态；需要捕获硬删除时使用 CDC 或全量快照差分对账。源记录同秒更新的排序稳定性依赖唯一键；如果原系统不维护可信 `updated_at`，必须改用另一种可靠策略，不能保证仅靠 timestamp 完整同步。

## 7. 索引、隔离与迁移

- 每张租户事实、指标和同步表包含 `tenant_id` 并启用 FORCE RLS；API/Worker 不得具备 BYPASSRLS 或表 owner 权限。
- RLS 只隔离租户；`brand_id/store_id` 授权由服务器查询规划器强制注入，不能依赖前端筛选。
- 对常用时间/门店/品牌查询建立联合索引；源库读取只在有索引的 cursor 和 PK 上执行参数化查询。
- 来源数据库时间戳需规范到 UTC，但保留业务时区的 `business_date`。
- 结构升级通过 Alembic 与测试数据回放验证；如沿用 v1 文件导入的旧库，**不能直接使用本 v2 建表 SQL 覆盖生产库**，必须制定含数据回填的独立迁移。
- 参考 DDL：`schema/001_core.sql`；安全策略：`schema/002_rls_grants.sql`；完整验证：`VALIDATION.md`。
