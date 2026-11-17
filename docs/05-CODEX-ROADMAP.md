# Codex 开发路线（V3.0：最终阶段顺序）

每个阶段必须实际运行测试并记录证据。下一个阶段只能在前阶段达成验收后实施；不得用 UI Mock 代替真实租户安全或数据同步。

| 阶段 | 分支建议 | 研发任务 | 关键完成标准 |
|---|---|---|---|
| P0 基础工程 | `chore/bootstrap` | Monorepo、Next.js、FastAPI、Compose、PostgreSQL 迁移、CI、测试工具 | 本地真实 PG migrations + RLS/GRANT 可执行、健康检查通过 |
| P1 授权与隔离 | `feat/tenant-security` | OIDC、tenant/member、RBAC+品牌门店范围、平台高权边界 | A/B 跨租户、缓存、连接池切租户测试通过 |
| P2 源数据库 | `feat/approved-sources` | 平台源连接登记、shared/dedicated 路由、字段/门店映射、MySQL/PG Connector | 路由约束和原生只读源库测试通过 |
| P3 自动同步 | `feat/reliable-sync` | 持久任务调度、快照回填、增量、UPSERT、checkpoint、恢复/对账 | 更新/退款/杀进程/重复消息不发生错误金额/串租户 |
| P4 指标引擎 | `feat/metric-semantic-layer` | 指标版本、source-of-truth、受控 DSL、统计和同比环比 API | 与被确认源 SQL/基准计算完全一致 |
| P5 商户看板 | `feat/dashboard-web` | 经营总览、品牌门店、多维筛选、数据新鲜度、导出 | 源库更新→看板变化→异步导出 E2E通过 |
| P6 云端上线 | `ops/production-release` | HTTPS、Secret、PITR、部署、告警、压测、灾备、审计 | 上线红线全部通过，可恢复、可回滚 |
| P7 按需扩展 | `feat/scale-on-evidence` | CDC、ClickHouse、独立客户库、CRM、AI | 真实负载/数据条件触发，否则不做 |

## 阶段交付格式（Codex 每轮都必须使用）

```text
1. 本轮提交/修改的文件与变更摘要
2. 运行的命令及实际输出（PASS/FAIL/SKIP）
3. 数据库迁移、RLS、同步、业务指标、API 验收证据
4. 未完成/有风险部分及阻塞原因
5. 下一阶段最小可执行任务
```

详细规格分别见 `docs/00-FINAL-ARCHITECTURE.md`、`docs/09-ENGINEERING-CONTRACTS.md`、`docs/10-METRIC-SEMANTICS.md`、`docs/11-SECURITY-RELEASE-GATES.md`、`docs/12-DEPLOYMENT-OPS.md`；给 Codex 的阶段指令位于 `codex/prompts/`。
