> **V3 定稿注释**：如果本文件与 `docs/00-FINAL-ARCHITECTURE.md` 不一致，以该最终定稿为准；`schema/004_platform_control.sql` 增加平台控制面表。

# 权限模型｜平台运维与租户业务双边界 + PostgreSQL RLS

## 1. 四级检查

任何商户 API 请求都必须通过：身份认证 → 租户有效 membership → action permission → 数据/资源 scope → 当前租户匹配；**默认拒绝**。

- 全局 User 不自动获得任何租户数据；服务商人员通过多个 membership 分别加入不同企业。
- Role 属于 tenant；scope 为 `tenant` / `brand` / `store`，按目标动作独立计算授权范围。
- 角色权限并集不允许突破目标资源的品牌/门店数据范围；无门店维度的数据须定义专用授权规则。
- 用户可见的租户 ID 仅用于选择工作空间，不是越权凭据。后端依据已认证用户查 membership。

## 2. 平台和商户的管理边界（本版核心变更）

| 能力 | 平台运维管理员 | 数据集成管理员 | Tenant Owner | 品牌/门店人员 |
|---|---|---|---|---|
| 登记物理源数据库连接及 Secret 引用 | ✓ | ✓（授权源） | ✕ | ✕ |
| 配置外部组织路由和门店映射 | ✓ | ✓ | ✕ | ✕ |
| 创建/修改同步 pipeline、启停/回填 | ✓ | ✓ | ✕ | ✕ |
| 查看平台级跨租户同步异常 | ✓ | ✓（管辖连接） | ✕ | ✕ |
| 查看本租户精简同步状态及刷新时间 | ✓ | ✓ | ✓ | ✓（有 data_status.read） |
| 查看/分析本租户数据 | 仅经单独受审计租户访问授权 | 仅经单独受审计租户访问授权 | ✓ | ✓（按门店/品牌） |
| 修改品牌门店、人员及数据权限 | 单独平台开通流程 | ✕ | ✓ | 按授予权限 |
| 查询原始数据库账号密码 | 不提供明文回显 | 不提供明文回显 | ✕ | ✕ |

平台侧分离三类技术身份：`bi_connector_admin`（维护连接/路由与 pipeline）、`bi_sync_worker`（只读源库并写租户事实）、`bi_api`（只查询已入库 BI 数据）；导出和身份服务另设受限角色。平台管理员不是能够调用普通 Tenant API 任意越权查询的“万能用户”。

## 3. 权限键

| 类型 | 权限键 | 谁可以获得 |
|---|---|---|
| 企业 | `tenant.read`, `tenant.update` | tenant owner/admin |
| 组织 | `organization.read`, `organization.manage` | tenant 角色，scope 受控 |
| 成员 | `member.read`, `member.manage` | tenant owner/admin |
| 角色 | `role.read`, `role.manage` | tenant owner/admin；禁止越权委派 |
| 数据状态 | `data_status.read` | tenant owner/manager/analyst/viewer（可配） |
| 指标 | `metric.read`, `metric.manage`, `metric.publish` | tenant 分析师/管理员按授权 |
| 查询 | `data.query`, `data.drilldown` | 依品牌/门店 scope 生效 |
| 看板 | `dashboard.read`, `dashboard.create`, `dashboard.edit`, `dashboard.publish`, `dashboard.delete` | tenant 角色 |
| 导出 | `data.export` | 明确授权，不随 read 自动取得 |
| 安全审计 | `audit.read` | tenant owner/admin |
| 平台连接配置 | `platform.connection.manage` | **独立平台管理员身份**，不在 tenant roles 中分配 |
| 平台同步配置 | `platform.pipeline.manage`, `platform.sync.trigger`, `platform.sync.reconcile` | **独立平台管理员身份** |

**v1 版本废弃**：`ingestion.create`, `ingestion.retry`, `datasource.manage` 面向租户的接口。商户不创建/上传/执行同步任务。

## 4. 角色模板

| 操作 | Owner | Tenant Admin | Brand Manager | Store Manager | Analyst | Viewer |
|---|---:|---:|---:|---:|---:|---:|
| 所授权范围经营查询 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 看板查看 | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| 看板编辑/发布 | ✓ | ✓ | 可配 | — | 可配 | — |
| 导出 | ✓ | ✓ | 可配 | 可配 | 可配 | — |
| 数据同步状态只读 | ✓ | ✓ | ✓ | ✓ | ✓ | 可配 |
| 品牌/门店/成员/角色管理 | ✓ | 按委派 | — | — | — | — |
| 物理 DB 连接/自动同步配置 | — | — | — | — | — | — |

Owner 只允许 tenant scope；保留至少一位有效 Owner，管理员不能超权授予角色。Service Provider 不拥有隐式跨租户超级权限。

## 5. Brand/Store Scope 计算

`role_assignments = tenant + membership + role + scope_type + brand_id/store_id + expires_at`。

- tenant：当前租户所有品牌与门店。
- brand：指定品牌下门店集，包括未来合法新增门店；只能在本租户范围。
- store：指定门店。
- 按**目标 action**计算授权 assignment 的并集；`dashboard.read` 不能代替 `data.query`。
- 未传 store filter 时按授权集合默认收敛；显式请求未授权 store/brand 返回 403；非门店级指标需另行授权。
- 每次通过 dashboard_id/dataset_id/export_id 查询对象必须查 tenant 和对象 owner/scope，随机 UUID 不是鉴权。

**伪代码**：

```python
async def metrics_query(user, tenant_id, req):
    member = await identity.require_active_membership(user.id, tenant_id)
    scope = await authz.require_scope(member, action="data.query")
    stores = await authz.resolve_stores(scope, req.brand_ids, req.store_ids)
    async with db.transaction() as tx:
        await tx.execute("SELECT set_config('app.tenant_id', :tenant, true)", {"tenant": str(tenant_id)})
        return await metric_query_engine.query(tx, stores, req.metric_keys, req.dates)
```

## 6. 数据同步领域的单独安全边界

1. `bi_platform.source_connections` 是平台资源，普通 Tenant API **不能查询**其 endpoint/secret_ref；商户状态 API 只返回逻辑名称、运行状态、更新时间。
2. `source_tenant_routes` 由平台管理，`(connection_id, external_org_key)` 唯一；Worker 查询前验证 `scope_mode`、源归属及外部组织键，读取后再验证实际返回行。
3. `source_store_mappings` 必须链接当前租户/品牌/门店组合外键；未匹配的源行隔离。共享数据源不允许 `SELECT *` 后不经审核就按名称归属商户。
4. 源库连接只读，连接串不能由 HTTP 请求或报表 DSL 直接构造；端点走允许清单/私网/VPN，防 SSRF/端口扫描。
5. 自动调度仅可信 Scheduler 可投递；Worker 从数据库加载合法 pipeline 和源配置，不信任队列载荷声称的组织键与品牌/门店。
6. 自动任务采用独立 DB 用户，`SET LOCAL app.tenant_id` 在事务中生效；API 连接池复用必须验证 tenant 不串。
7. 映射变更和触发回填必须经平台权限与审计；不得让 Tenant Owner 隐式成为 source admin。

## 7. RLS / GRANT / 数据泄露控制

- 所有 tenant-scoped 表启用 `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`；应用/worker/connector admin 均不拥有表，不用 superuser、不用 BYPASSRLS。
- PostgreSQL 表 owner、`TRUNCATE` 等操作有不同权限边界；迁移账户绝不用于正常 API 或 Worker。
- `bi.user_accounts` 为全局身份表，跨租户读取仅允许身份服务受限列。
- 平台连接登记簿由 `bi_connector_admin` 管理；Worker 最小必要只读；`bi_api`/导出 Worker 没有读权。
- `bi_platform.source_tenant_routes` 对 Worker 实现按 tenant 的 RLS；connector admin 跨租户配置需专用登录、审计和强身份认证。
- 缓存键包含 tenant、授权 store-scope 哈希、permission_version、metric_version、data_version；撤权后缓存作废。
- 源库行与隔离错误日志只保留脱敏摘要；导出下载每次重新校验当前成员、租户与 scope，权限撤销立即失效。
- CORS/CSRF/速率限制、日志脱敏、密钥轮换及跨租户审计必须覆盖平台与商户两个入口。

## 8. 必需负向测试

- A 用户尝试 B 的 workspace/dashboard/store/export_id → 403/404；B 内容不出现。
- A 用户修改 URL、Header、JSON 中的 tenant_id、brand_id、store_id → 403/404。
- 源连接 shared 时将同一个 external_org_key 配置给 A、B → 唯一约束失败。
- dedicated 物理连接绑定 A，尝试通过路由或逻辑绑定写入 B → 受控平台服务拒绝、记录审计。
- 伪造源记录 external_store_key，未知门店不得被猜成名称近似门店。
- Tenant Owner 访问 `platform/connections`, `platform/sync-pipelines/{id}/backfill` → 403。
- Tenant 数据状态 API 不出现 secret_ref、用户名、真实 endpoint，SQL 或底层报错不回显。
- 缺失 `app.tenant_id` 或复用连接 → 数据不可见；不同租户无缓存串用。
- 发起导出后撤销权限，下载拒绝；伪造 Worker job tenant 与真实 pipeline 不一致时拒绝。

## 9. 官方参考

- PostgreSQL RLS：https://www.postgresql.org/docs/current/ddl-rowsecurity.html
- OWASP Multi Tenant Security：https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html
