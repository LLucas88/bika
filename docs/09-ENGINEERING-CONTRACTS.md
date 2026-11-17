# 工程设计合同：Codex 必须实现的模块、接口和代码边界

## 1. 仓库结构（仅 P0 实施后才真正出现）

```text
bi-saas/
├── apps/
│   ├── web/                  # Next.js：商户端 + 仅平台账号可登录的管理页面
│   ├── api/                  # FastAPI Tenant API：会话、授权、指标、看板
│   ├── platform-api/         # FastAPI 高权控制面，不复用商户 DB 凭据
│   ├── scheduler/            # 基于 PostgreSQL 到期任务表的安全调度
│   ├── sync-worker/          # Celery：源库连接器、校验、增量、Checkpoint
│   └── export-worker/        # Celery：受限导出
├── packages/
│   ├── ui/                   # 共享卡片、筛选、图表、表格组件
│   └── contracts/            # OpenAPI -> TS 客户端类型
├── core/
│   ├── authz/                # 身份、RBAC、brand/store scope
│   ├── data_access/          # tenant context + RLS 事务工厂
│   ├── metrics/              # DSL、查询编译、基准计算
│   ├── sources/              # SourceReader 协议、MySQL/PG Connector
│   ├── pipelines/            # backfill、incremental、reconcile
│   └── observability/        # metrics、审计、logs
├── migrations/               # Alembic；本包 SQL 是迁移输入，不是替代
├── infra/compose/            # docker compose + .env.example
├── infra/caddy/              # HTTPS 与网关
├── docs/ schema/ tests/
├── AGENTS.md
└── .github/workflows/
```

**原则**：应用逻辑可共享 Python 核心包；运行身份、数据库凭据和外网权限应隔离。不能因为复用代码而共用高权数据库账户。

## 2. 领域接口（语言无关合同）

### `TenantContext`

```text
user_id: UUID
selected_tenant_id: UUID    # 仅在 membership 验证后可信
membership_id: UUID
permission_version: int
authorized_brand_ids: set[UUID]
authorized_store_ids: set[UUID]
actions: set[PermissionKey]
request_id: string
```

`TenantContext` 只能由服务端会话身份 + 实时 membership / 授权计算得出。请求路径 tenant_id 只用于选择工作区，不能用于生成绕过验证的访问权。

### `SourceReader`（只读，MySQL/PostgreSQL 实现相同协议）

```text
inspect_approved_schema(connection) -> AllowedSchema
read_snapshot(dataset, approved_columns, ordered_pk, batch_size, snapshot_bound)
read_changed(dataset, from_ts, from_pk, upper_ts, upper_pk, organization_scope, limit)
read_reconciliation(dataset, business_date_range, organization_scope)
```

- 数据库标识符必须是平台管理员批准且经过元数据核验的 table/column。
- SQL 用驱动正确转义标识符、值绑定参数，不接受自由文本表达式。
- 限流、超时、只读事务、连接池上限由 Connector 强制执行。

### `MetricEngine`

```text
resolve(metric_key, tenant_id, version) -> PublishedMetric
compile(metric, trusted_scopes, date_range, allowed_dimensions) -> ParameterizedQuery
execute() -> MetricResult(rows, data_as_of, source_of_truth, version, units)
```

所有 SQL 标识符与表达式只能来自后端受版本管理的白名单词典。不能将用户 JSON 中的 `field`、`operator`、`sql` 直接插入 SQL 片段。

## 3. API 编码惯例

- `GET /api/v1/me/tenants` 返回有权使用的工作区。
- Tenant API 仍使用 `/api/v1/tenants/{tenant_id}` 前缀；身份/角色拒绝使用 403；不存在或无权的敏感对象可统一返回 404 防枚举。
- 指标查询 `POST /api/v1/tenants/{tenant_id}/metrics/query` 限制指标数、维度数、日期区间、基数与超时。
- `amount` 返回十进制字符串，永远不通过 JS double 决定财务级计算结果。
- 数据更新时间同时包含 `last_sync_success_at` 和 `data_as_of`；状态字段区分 `healthy/stale/failed/unknown`。
- 导出 create 返回 `202 Accepted` + job ID，Worker 重新计算当前授权，下载时再验证 owner / scope。
- 生产 OpenAPI 每次变更自动生成前端 TypeScript 类型，避免前后端手写契约漂移。

## 4. 商户用户身份路径

OIDC 外部身份（MFA 对平台账号必需）→ Web 的 HTTP-only、Secure Cookie Session → API 校验身份 + tenant memberships → action 与数据范围授权 → 数据库事务设置 tenant RLS Context → 指标服务响应。

- 无论采用托管 OIDC 还是自建身份服务器，都不得将长期 token 放在 localStorage。
- Cookie 模式需 CSRF 防护、SameSite 设置；跨域场景明确 CORS 允许来源而非 `*` + 凭据。
- membership 的撤销/授权变化必须反映在 API；不要让 24 小时长效 JWT 内的旧 scope 永久生效。
- 平台控制面实行独立 route / origin / server service role / 强制 MFA / 审计。

## 5. RLS 事务使用示意（必须编写集成测试）

```python
# 伪代码：强调顺序，不是已可运行的业务实现。
with session.begin():
    ctx = authz.resolve_trusted_context(user_session, route_tenant_id)
    session.execute(
        text("SELECT set_config('app.tenant_id', :tenant_id, true)"),
        {"tenant_id": str(ctx.selected_tenant_id)},
    )
    # 真实品牌/门店授权必须额外注入查询；RLS 只限定 tenant 边界。
    rows = metric_engine.query(session, authorized_scopes=ctx)
```

设置 `true` 是事务局部；下一租户在新事务内必须重设，缺 tenant 上下文默认拒绝。测试连接池复用、不同用户交替租户请求、后台任务重试。`bi_api` 等运行角色不是数据库所有者，也不能拥有 `BYPASSRLS`。

## 6. 可靠任务调度：PostgreSQL 是任务真相源

Scheduler（一个进程，后期引入租约）每分钟扫描 `next_run_at` 到期 Pipeline；目标 PostgreSQL 事务内创建唯一 `sync_run` 并推进计划时间；发布 Redis 任务失败可由 dispatcher 扫描未开始的 `queued` run 重发。Worker 在数据库中原子领取有效执行租约，重复 Redis 消息只允许一个执行。长任务要 heartbeat 和过期租约重领；注意锁定与已执行结果一致性。

**交付标准**：用故障注入测试“写完 run 但 Redis 未收到消息”“Redis 重投相同消息”“Worker 正在更新事实被 kill”“同 pipeline 多 Worker 竞争”，均保证事实与 checkpoint 一致。

## 7. 数据库事务与迁移

本包 `schema/001_core.sql`、`002_rls_grants.sql`、`004_platform_control.sql` 是数据库设计参考，Codex 应在 PostgreSQL 17/18 测试实例实测后转为 Alembic migrations，并增加集成测试。生产新表：主键/唯一性、复合外键 tenant 归属、行安全、角色 GRANT 必须同 PR 审核。

迁移流程：expand → 应用逐步升级/回填 → validate → contract；不能默认数据库 DDL 像应用镜像一样可以无损回滚。

## 8. 平台管理员高权边界

高权限动作（开通租户、修改映射、变更源库连接、历史数据纠错）单独进入平台审计。平台 Web 能展示监控，但只能通过通过强鉴权的 Platform API 调用；Platform API 不直接重用普通商户 DB 身份。系统初始化的 `bi_provisioner` 只在受控内部作业中授予，不暴露交互式 SQL 给平台用户。

## 9. 测试金字塔

- Python 单测：DSL、权限 scope、源格式转换、增量比较/重叠处理、金额精度。
- PostgreSQL 集成：实际执行迁移、RLS/GRANT、A/B 串租户、防高权冒用、并发 checkpoint 原子性。
- 数据源集成：MySQL 与 PG 测试容器、schema drift、乱序更新时间、删除、字段缺失。
- Web E2E：商户 A/B 切换、门店 scope、筛选、导出下载、数据滞后提示。
- 负载/故障演练：压测常用看板和 Worker 中断恢复，不把单次演示当成性能验证。
