# 企业级多租户 BI SaaS｜最终实现方案 V3.0（方案冻结）

**定稿日期**：2026-10-22  
**交付性质**：面向 Codex 的可执行研发规格与参考 SQL；不是已经写好或实际部署的生产应用。  
**适用业务**：一个平台为多个品牌/商户提供持续更新的经营分析看板，企业用户登录后仅查看授权的数据。  
**信息未确定**：实际源数据库引擎、网络、数据量、订单字段、数据更新/删除机制、云服务商及预算。方案通过适配器与配置保留这些条件；不擅自造出真实字段。

## 0. 最终架构决策：以下内容视为冻结

| 决策项 | V3.0 的唯一默认选择 | 放弃/延后方案 |
|---|---|---|
| 产品形态 | 多租户 SaaS，平台统一配置源库，商户仅看板/授权管理 | 商户上传 Excel、自建 SQL、自己维护连接 |
| 应用结构 | 模块化单体 + Web/API/平台运维 API + 专用 Worker | MVP 微服务、Kubernetes |
| Web | Next.js + React + TypeScript + Tailwind + shadcn/ui | BI 展示直接依赖源数据库 |
| 图表 | Apache ECharts + TanStack Table | 每图独立计算指标 |
| 服务端 | Python 3.12+，FastAPI + SQLAlchemy 2 + Alembic + Pydantic 2 | 前端直连库/执行任意 SQL |
| BI 持久化 | PostgreSQL 17/18 受支持次版本，统一核心库；生产首选托管实例 | 第一版就引入 ClickHouse/MySQL 第二主库 |
| 多租户 | 共享库共享表，tenant_id + PostgreSQL RLS + brand/store 权限 + 最小 DB role | 根据路由参数直接决定授权 |
| 数据源 | 平台可登记一个共享源库或多个独立源库；只读连接器 MySQL、PostgreSQL | 客户侧录入密码/任意 SQL |
| 自动同步 | 首次全量回填 + 15 分钟可配置增量 + 重叠窗口 + 幂等 UPSERT + 对账 | 直接把业务库挂在用户查询接口 |
| 异步处理 | Redis 任务 Broker/缓存 + Celery Worker；DB 持久化任务状态和租约 | 浏览器触发长时间同步 |
| 认证 | 受信任 OIDC 提供者 + HTTP-only Session + API 再验租户 membership | 自制无 MFA 密码体系、把 token 放 localStorage |
| 初期云部署 | Docker Compose + Caddy，应用 VM，托管 PostgreSQL，Redis/对象存储 | 一开始多集群/容器编排 |
| 数据范围 | order_detail 与 store_day_aggregate 两种互斥来源粒度，可配置权威来源 | 不清楚粒度就把两种数据简单相加 |
| 扩展 | 触发容量/性能/实时性阈值后再接 ClickHouse、CDC、独立客户库 | 先堆新组件再验证需求 |

## 1. 谁使用、谁配置

- **平台超级管理员**：开通/停用租户；配置平台级权限；查看平台审计；高危操作需审批和 MFA。
- **平台数据集成管理员**：在受控后台建立只读源数据库连接、选择表/视图、分配外部组织 ID → tenant、门店映射，配置和回放同步任务。
- **商户 Tenant Owner**：管理自己企业的用户、品牌/门店访问范围，查看经营指标、看板与数据状态；不接触任何源库连接凭据。
- **品牌负责人/门店负责人**：仅查看受授权范围内的经营数据；门店负责人默认不能查看其他门店。
- **服务商运营**：一个账号加入多个租户，选择租户工作区，权限在每个租户独立生效；切换租户必须重新建立上下文。

## 2. 最终运行拓扑

```mermaid
flowchart TB
  SRC1[(共享业务库 MySQL)] -->|只读 TLS/私网| CONN[平台 Connector]
  SRC2[(商户独立源库 PG/MySQL)] -->|只读 TLS/私网| CONN
  CONN --> MAP[源组织与门店映射/质量校验]
  MAP --> WORK[Celery Sync Worker: 幂等增量/检查点]
  SCHED[Scheduler: 扫描到期 Pipeline] --> OUTBOX[(PostgreSQL durable sync_runs)]
  OUTBOX --> REDIS[(Redis Broker)]
  REDIS --> WORK
  WORK --> PG[(PostgreSQL BI: 控制面+事实+指标元数据)]
  PG --> API[FastAPI Tenant API: Membership + RBAC + Brand/Store + RLS]
  API --> WEB[Next.js / ECharts 商户看板]
  PG --> ADM[隔离的 Platform API]
  ADM --> OPER[平台管理员/同步监控]
  API --> OBJ[(S3 兼容对象存储: 受权导出)]
```

**关键隔离**：业务源库不接受来自浏览器的请求；平台侧专用 Connector 负责读取源库；目标 PostgreSQL 负责租户内的统一查询。运行时 API 不得使用数据库 owner、超级用户或 `BYPASSRLS` 角色。

## 3. 多租户与两层授权（必须同时成立）

租户是合同/安全隔离边界，品牌与门店是租户内部的数据授权边界。`user_accounts` 为全局账号、`tenant_memberships` 支持一个用户被多家企业邀请；`role_assignments` 决定用户在每家企业中是 Tenant/Brand/Store 哪个作用域的角色。

请求路径：OIDC 身份 → 当前会话与 membership 有效 → 验证 action key → 取该用户品牌/门店授权 scope → 和请求过滤器求交集或拒绝 → 事务内设置 `SET LOCAL app.tenant_id` → 由使用受限 DB role 的 SQL 受 RLS 再次约束 → 返回不超权限的数据。品牌/门店不能只在前端隐藏。

**RBAC 策略**：默认拒绝；不支持前端传任意 SQL；tenant owner 拥有租户内授权范围，跨租户身份不自动继承。权限变更立刻让敏感缓存失效；导出下载再校验当前授权。

**控制面**：源数据库密码/网络与路由在 `bi_platform` schema，仅平台受限角色和 Worker 可访问。商户 API 仅获取脱敏同步摘要。

## 4. 源库两种形态均支持

**模式 A：一个源数据库内多商户**：每批数据必须有稳定且受管理的 `external_org_key`，匹配 `source_tenant_routes` 的唯一规则后，再用外部门店键匹配 `source_store_mappings`。未知、冲突、不一致数据进入平台隔离区，不得写入任何租户事实表。

**模式 B：每个商户独立源库**：一个批准的连接器绑定一个 `dedicated_tenant_id`。即使源数据有外部组织字段，也不能由数据内容改变专用连接的租户归属。不同引擎只改适配器，最终都写统一的目标数据模型。

物理连接凭据只保留 `secret_ref`，连接地址以被审批的 `endpoint_ref` 引用；每个连接显式标记 `shared/dedicated`，不得通过字符串拼接执行用户提供的 SQL。

## 5. 数据同步：可信的“自动更新”是什么

1. **源库接入审查**：只读账号 + 最小表/视图权限、TLS、私网/VPN/白名单、语句超时和查询限速。
2. **首次回填**：建立源库一致性边界/高水位，按稳定主键分页读取历史数据；每批校验 tenant/store 映射、字段与单位。
3. **增量**：使用可靠 `updated_at` 和主键组成排序/检查点 `(updated_at, source_pk)`；按安全上界抓取，并设置可配置重叠窗口重新检查边界更新。
4. **幂等入库**：写 `fact_orders` / `fact_store_day` 时使用来源复合唯一键 UPSERT；版本更旧的源记录不得覆盖较新版本。
5. **推进水位**：事实写入和 checkpoint 推进在同一目标 DB 事务提交，失败不推进；每个 Pipeline 同时最多一个有效执行租约。
6. **任务故障**：PostgreSQL `sync_runs` 持久化调度、队列发布失败重试；Celery 采用至少一次投递，故 Worker 必须幂等，不能宣称 exactly-once。
7. **删除/漏变更**：仅靠时间戳增量不能发现无更新时间的修改和物理删除；MVP 必须对账/周期快照或来自源库的 tombstone，后期按需加入 CDC。
8. **展示新鲜度**：界面展示 `data_as_of`（可证明覆盖的业务源水位）及 `last_sync_success_at`；不能把作业完成时间假装成数据最新时间。

默认建议同步每 **15 分钟**、源数据重叠扫描 **5 分钟**、并对最近 **7 天**进行夜间业务日期对账（仅为初始配置建议，源数据修订滞后较长时必须调整）。15 分钟是调度间隔，不承诺所有商户的数据一定延迟 15 分钟以内。

## 6. 数据模型与指标口径

核心对象：`tenants`、`brands`、`stores`、`user_accounts`、`tenant_memberships`、`roles`、`role_assignments`、`source_connections`、`source_tenant_routes`、`source_store_mappings`、`datasets`、`sync_pipelines`、`sync_runs`、`sync_checkpoints`、`fact_orders`、`fact_store_day`、`metric_definitions`、`metric_versions`、`dashboards`、`dashboard_widgets`、`export_jobs`、`audit_events`。

- **订单明细**：每一行一个订单来源主键；取消/退款/有效订单状态依实际源字段定义。
- **门店日汇总**：每行来源×组织×门店×业务日；没有订单明细时也能展示销售趋势与订单量，但不能推出用户复购、会员购买频次等无法从该粒度支持的指标。
- **同一门店/日期可能存在多来源**：指标查询服务必须绑定权威来源规则，绝不能把明细汇总和原始日汇总相加。
- **精度**：金额 `numeric`，API decimal 字符串；时间存 UTC 时间戳与按租户/门店时区计算的 `business_date`；不同币种没有汇率规则不能直接加总。
- **指标最小集**：净交易额（已确认业务定义）、有效订单数、客单价=净交易额/有效订单数、门店销售趋势、环比/同比；先以可实际获得的字段落地，不存在的会员字段不得强行建立真实计算。

## 7. API 安全边界

- 商户接口 `/api/v1/tenants/{tenant_id}/...` 的 tenant_id 只是工作区选择器，不作为身份凭据。查询、看板、导出都严格校验当前 membership 与对象所属 tenant。
- 平台管理 `/api/platform/v1/...` 独立认证策略，必须 MFA、网络访问控制、高权限审计；商户 token 不能访问。
- 重要 API：`GET /me/tenants`、`GET /brands`、`GET /stores`、`GET /data-status`、`POST /metrics/query`、`GET /dashboards`、`POST /export-jobs`、`GET /export-jobs/{id}/download`。
- 后端指标 API 接受已发布 metric key / 时间范围 / 有限制的维度与过滤器，服务端编译参数化 SQL，不接受来自看板的 SQL 字符串。
- 所有缓存键必须包含 tenant_id、授权范围/权限版本、指标版本、过滤器 hash、数据版本/水位；权限变更时必须失效或短 TTL 重新验证。

## 8. 第一版页面范围（MVP）

**平台侧**：租户/品牌/门店管理；服务商人员授权；物理源连接登记与审批；组织/门店映射；数据集与字段映射；Pipeline 状态与重试；同步异常隔离；平台审计。

**商户侧**：登录后租户切换；经营总览（KPI、最近趋势、同比/环比）；品牌经营分析；门店经营分析/排名；授权范围内查询与钻取；看板收藏/发布（基础版）；数据最近更新和异常状态；受权异步 CSV/XLSX 导出；成员管理。

**MVP 不做**：商户上传、在线连接源库、任意 SQL IDE、通用拖拽 SQL 数据建模器、复杂可视化编辑器、AI 自动归因、全行业模板市场、近实时 CDC、ClickHouse、Kubernetes。上述能力必须在第一条 E2E 链路稳定之后评估。

## 9. 云上生产部署边界

- 正式环境：4 vCPU/8–16GB 应用 VM 的初始容量假设；托管 PostgreSQL 独立私有网络；Redis Broker/缓存；S3 兼容对象存储；Caddy 代理 HTTPS；独立备份和密钥托管。
- 公开仅 443（80 按证书/跳转策略开放）；数据库、Redis、Worker 不暴露公网；源库只读访问经私网或受控网络通道。
- 生产/预发/开发采用不同数据库、密钥和源库权限；生产源库不可用于常规 E2E 测试。
- 数据库 PITR、每日备份核验、备份恢复演练、API/同步指标告警、上线回滚；单台应用服务器并非高可用。
- 业务数据合规：数据最小化、脱敏、保留期限与删除请求流程，特别是含手机号、会员身份时必须额外保护。

## 10. 初期非功能验收目标（须以实际负载确认）

| 指标 | 验收目标 | 测试条件 |
|---|---|---|
| 租户隔离 | A 无法获得 B 任何行/图/文件，0 越权 | RLS + API + 缓存 + 导出 E2E 负向测试 |
| 同步稳定性 | Worker 中断、Redis 丢消息可恢复，重复执行不重复计数 | PostgreSQL + 源库容器集成测试 |
| 数据准确性 | 样本账目/源聚合 SQL 完全一致 | 已经确认的业务口径与双向对账 |
| 查询体验 | 常用经营看板 p95 ≤ 3 秒（初始目标） | 预期数据规模和约 50 并发混合查询的压测 |
| 同步可见性 | 每个 Pipeline 显示 last success、可证实的 data_as_of、错误码 | 人为断链/数据滞后演练 |
| 部署恢复 | 单组件故障可自动恢复，恢复后有数据一致性校验 | 定义 RPO/RTO 后的恢复演练 |

以上性能数字是**项目验收目标**而非已经验证或云服务器必然达到的指标；RPO/RTO 必须结合云产品的 PITR/备份能力和客户合同最终确定。

## 11. 分阶段进入 Codex

| 阶段 | 内容 | 交付门槛 |
|---|---|---|
| P0 工程底座 | Monorepo、容器、API/Web、迁移、测试、CI | 本地服务正常、数据库迁移/RLS 实测 |
| P1 权限 | OIDC、租户成员、角色、品牌/门店范围、平台高权边界 | A/B 越权、令牌撤销和切租户全部通过 |
| P2 数据连接 | 平台只读数据库连接器、路由/映射、安全审批 | 共享/独立源库都能正确分流，无法配置任意目标 |
| P3 自动同步 | 可靠全量回填、增量游标、幂等、checkpoint、调度 | 更新/退款/失败/重跑/对账真实通过 |
| P4 语义层 | 版本指标、可信源选择、时间/币种/环比、指标 API | 与基准 SQL 一致，无越权统计 |
| P5 看板 | 经营总览、品牌门店分析、筛选、导出、数据状态 | 源库更新 → 看板变化完整 E2E |
| P6 上线 | 预发、生产、HTTPS、备份/PITR、监控、安全/压测 | 故障恢复和生产发布检查完成 |
| P7 按需扩容 | ClickHouse/CDC/大客户独立数据库 | 压测与业务约束触发，而非预先建设 |

**阶段依赖**：必须先做 P1 数据隔离，才能让用户接触真实数据；P3 同步完成前，不得将模拟经营数据呈现为真实商户经营结果。每阶段 Codex 必须记录执行命令、真正通过的测试、剩余风险及后续最小任务。

## 12. 后续扩展策略

1. **PostgreSQL 性能不足**：先分析慢 SQL、索引、连接池和预聚合；事实表规模变大再采用范围分区；若 OLAP 工作负载仍成为瓶颈，增加 ClickHouse 作为分析读取存储，保持 PostgreSQL 为权限、配置和任务记录的权威源。
2. **源数据实时性不足**：如果需要捕获硬删除、无更新时间字段变更或分钟级/秒级时效，引入 CDC（如 Debezium）；保留统一事实/指标 API，不直接改变商户交互模式。
3. **大客户专有存储**：以 tenant_id 为租户路由键；引入 `tenant_storage_placements` 配置后按迁移状态切换到独立库；迁移需双写/快照验证/切换和回滚，而不是修改 tenant_id 就算隔离完成。
4. **会员 CRM/活动域**：只有拥有可验证的会员、活动数据字段与稳定身份键时才新增事实表/维度。避免依据日聚合编造复购或用户画像。
5. **AI 经营归因**：未来只允许 AI 通过受控指标 API、允许的维度和分析规则访问授权数据，不让模型任意查询生产库。

## 13. 首个上线 E2E 验收故事

平台管理员在测试源库创建共享连接，映射组织 A 和 B。源库 A 有订单和退款变更，调度器自动读取、写入 tenant A 事实表、计算净交易额。tenant A 的门店负责人登录后仅看到其门店数据，并见到 `data_as_of`。同一账号切到获邀 tenant B 时只能看到 B 的指标，禁止通过修改 API 路径、导出任务 ID、缓存等读取 A。同步 Worker 被杀死并重试仍不发生重复计数，源库断联后看板明确显示滞后而不是当前值。

这一条完成前，不以“界面已经漂亮”作为平台交付完成的证据。

## 14. 官方技术参考

- PostgreSQL 行级安全：https://www.postgresql.org/docs/current/ddl-rowsecurity.html
- PostgreSQL 版本支持：https://www.postgresql.org/support/versioning/
- PostgreSQL 分区：https://www.postgresql.org/docs/current/ddl-partitioning.html
- OWASP 多租户安全：https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html
- AWS SaaS 租户隔离：https://docs.aws.amazon.com/whitepapers/latest/saas-tenant-isolation-strategies/
- Docker Compose：https://docs.docker.com/compose/
- FastAPI Docker：https://fastapi.tiangolo.com/deployment/docker/
- ClickHouse 更新方式：https://clickhouse.com/docs/managing-data/updating-data/overview
