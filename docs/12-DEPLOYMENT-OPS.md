# 云端部署、性能、备份与运维规格

## 1. 环境和身份

- 本地：Windows 上 Codex + Docker Desktop；独立测试源库，`docker compose` 跑 api、web、worker、scheduler、Redis 和测试 PostgreSQL。
- 预发：独立应用/数据库/Redis/对象存储，合成测试数据；部署脚本与正式一致。
- 正式：一台应用 VM 起步（估算 4 核 / 8–16GB），托管 PostgreSQL 单独部署（选具备自动备份/PITR 的规格），Redis 限内网，S3 兼容存储用于导出；Caddy 管理 HTTPS。
- 测试/正式环境必须隔离密钥；Web、Tenant API、Platform API、Sync Worker、Export Worker 使用不同 DB runtime role 与 Secret 引用。

## 2. 生产网络边界

```text
公网用户 ──HTTPS:443──> Caddy ──> Web / Tenant API
平台管理员 ──MFA/ACL/VPN──> Platform API
Tenant API ──私网──> PostgreSQL、Redis
Sync Worker ──私网或批准隧道/TLS──> Read-only 源库
Sync Worker ──私网──> PostgreSQL、Redis
Export Worker ──私网──> PostgreSQL/S3
```

原则：DB、Redis、平台高权 API 不直接面向公网；生产数据库不和用户公开站点共用暴露端口。源库如果位于第三方专有网络，先商议 VPN/私网专线/固定出口白名单，绝不建议开放 DB 公网端口。

## 3. 部署命令（Codex 在 P0 实现之后使用）

本包 `infra/compose/compose.template.yaml` 是**部署输入模板**，不含可立即运行的 `web/api/worker` 镜像。Codex P0 应生成真实 Dockerfile、build/healthcheck、`compose.yaml` 与 `.env.example`。正式镜像应使用锁定版本或 digest，不能依赖浮动 `latest`。

1. CI：格式/类型/单测 → 迁移测试 PG → RLS/权限 → 真实源库容器同步测试 → E2E → 镜像安全检查。
2. CD：推送签名镜像/版本标签，预发升级并执行 Smoke；真实数据结构变更先对数据库备份及扩展式迁移做审查。
3. 正式：更新应用镜像后检查 HTTP 健康、错误率、同步健康、指标准确性，失败按前进式修复/镜像回滚策略处理。
4. `migrations` 独立执行，不让每个 Web 副本并发变更数据库表。

## 4. 可观察性：必须有的指标

| 指标 | 目的 | 告警条件初稿 |
|---|---|---|
| `pipeline_last_success_age_seconds` | 同步断档 | 超过 `max(2*interval, 30min)` |
| `source_data_lag_seconds` | 真实数据延迟 | 超过租户/数据源合同约定 |
| `pipeline_run_failures_total` | 故障/重试 | 10min 错误增长超过阈值 |
| `quarantine_rows` | 映射/字段故障 | 非零且持续增长 |
| `dashboard_query_p95` | 在线体验 | 10min p95 > 目标 3s |
| `api_5xx_rate` | 可用性 | 高于预定错误预算 |
| `db_pool_in_use` | 连接耗尽 | 达到上限持续 5min |
| `worker_backlog_age` | 任务积压 | 超过两个运行间隔 |
| `authz_denials_total` | 越权与滥用 | 异常突增审计 |
| `backup_last_verified_at` | 恢复能力 | 验证过期/无法恢复 |

## 5. 初期容量假设，而非硬阈值

建议先定义参考规模：10–50 个租户、每租户 10–100 家门店、约 50 个同时在线用户、15 分钟采集一次。该数值是 **压测负载种子**，不是数据库能支持的上限。根据真实数据量、每次同步行数、查询的 GROUP BY 基数与缓存命中率调整资源。先优化指标 SQL、覆盖索引与可能的物化预聚合，再考虑上 ClickHouse。

## 6. RPO/RTO 与备份

首轮方案可设**目标**：平台配置/指标数据 RPO ≤ 15min、RTO ≤ 4h；是否可实现取决于实际托管数据库 PITR/备份能力。源库事实历史可回放，不代表 BI 数据丢失没有影响：依旧需要 checkpoint、版本及路由映射恢复。

- 托管 PostgreSQL：启用 PITR/自动快照、加密、异地区域策略按合同选择。
- 恢复演练：在独立环境恢复、验证租户 RLS、最近 checkpoint、指标汇总与对象导出权限。
- 不可以把共享数据库备份直接覆盖生产来“恢复单个租户”，必须按租户安全提取/隔离恢复。
- 源库归属映射错误需按受影响租户/日期隔离、修复、回放并审计。

## 7. 多租户资源公平性

同步方面为 pipeline/tenant 限制并行数、读取速率、回填批量和重试退避；在线查询方面限制查询时间范围、返回行数、GROUP BY 基数、并发查询、总数据库连接数。独立 Worker 池隔离回填与页面导出。
