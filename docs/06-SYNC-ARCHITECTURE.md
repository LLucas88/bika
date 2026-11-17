> **V3 定稿注释**：如果本文件与 `docs/00-FINAL-ARCHITECTURE.md` 不一致，以该最终定稿为准；`schema/004_platform_control.sql` 增加平台控制面表。

# 自动数据库同步架构与一致性设计

## 1. 两种源库部署形态

**情形 A：每企业独立源数据库**：一条 `source_connections` 被绑定为 `dedicated`，并锁定 `dedicated_tenant_id`；该源的数据不会被配置到第二个租户。仍需明确外部门店编号、业务日、订单主键。

**情形 B：多个商户共享一套业务数据库**：物理连接标记为 `shared`；必须能从每条源记录（或可信、唯一的上游映射关系）识别 `external_org_key`。`source_tenant_routes` 对 `(connection_id,external_org_key)` 设置唯一约束，Worker SQL 强制过滤允许的组织键，并逐行复核；找不到组织键的源表不得直接用于多租户同步。源库 ID 重用或组织迁移需历史区间版本化，不可简单修改映射覆盖历史事实。

## 2. 推荐架构

```text
[外部业务数据库 PostgreSQL / MySQL]
             ↑ 受控只读查询（首选私网/隧道；TLS + IP allowlist）
[Connector Worker / DB read-only]
             ↓
[租户组织路由校验 / Store 映射 / Schema 验证 / 数据清洗]
             ↓                     └→ [异常隔离队列]
[目标库 staging / UPSERT]   ← [定时 Scheduler / 可信队列]
             ↓
[BI PostgreSQL fact_orders / fact_store_day]
             ↓
[Metric Query API + RLS + Brand/Store scope]
             ↓
[Next.js SaaS BI 看板：显示 data_as_of + 新鲜度提示]
```

**不要把跨数据库读写理解为真正原子事务**。源库读取与 BI 写入无法靠一个常规 PostgreSQL 事务覆盖；采用 at-least-once 拉取 + 目标幂等 UPSERT + checkpoint 在目标库成功提交后推进，实现可恢复的最终一致性。

## 3. 首轮回填与增量算法

### 首轮（Initial Snapshot / Backfill）

- 审批固定 schema、表或视图、字段白名单、外部组织键、主键、业务日期、时区、来源数据体量。
- 为避免长事务和源库压力，使用有限大小的 keyset/page 逐批读取，支持断点恢复；对大表优先只读副本、限定离线窗口。
- 首轮回填与持续增量的切换需保存一致性切换点。仅凭长时间分页扫描可能在更新期间漏数据；必须验证源游标语义，或使用一致性快照/先捕获高水位再重放覆盖窗口的可靠方案。
- 原始金额、交易状态、租户与门店映射经过验收后才能发布到 KPI 看板。

### 增量（每 5/15/30/60 分钟等可配置）

1. Scheduler 查询到期 Pipeline（每个 tenant context 处理，可信内部身份），用租户及 pipeline ID 建立租约/锁，防止同一个 pipeline 并行跑两次。
2. 从目标库取 checkpoint（高水位 cursor + tie breaker PK）。源端读取起点向前回退 `overlap_seconds`，对迟到更新重放。SQL 为受控模板，**客户端不得提供 SQL、表名或任意过滤表达式**。
3. 源查询只读取已批准字段，固定组织隔离条件、上限时间与排序 `(updated_at, primary_key)`，使用参数化查询和 keyset 分页。
4. 每条数据再次核验外部组织键和门店映射；无法确认归属者进入隔离队列，不得默默跨租户落库。
5. 对清洗后的记录以 (tenant, source, external_org_key, external_store_key, source_pk) 为业务键 UPSERT 到事实表；保留来源更新时间、同步 run id、状态。需选择可验证的冲突策略，避免迟到旧快照覆盖较新行。
6. 在**同一个目标库事务**中持久化事实及 checkpoint/任务进度；发生数据库回滚不得推进 checkpoint。Worker 崩溃后重新抓取同一窗口无重复计数。
7. 更新成功时间、记录耗时、读写/隔离行数、滞后时长，清除相关指标缓存或提高数据版本。

**伪 SQL（不是直接执行的连接器查询）：**

```sql
SELECT approved_columns
FROM approved_schema.approved_relation
WHERE external_org_key = :bound_org_key
  AND updated_at >= :overlap_start
  AND updated_at <= :bounded_upper
  AND (updated_at, source_pk) > (:page_cursor_ts, :page_cursor_pk)
ORDER BY updated_at, source_pk
LIMIT :batch_size;
```

注意：在重放窗口的第一页，分页游标应从 overlap 起始而非旧 checkpoint 主键开始；源端 `updated_at` + PK 必须为稳定可比较键。如相同 timestamp 大量重排、时钟回拨、更新字段不可靠、缺乏稳定源 PK，此模式可能漏数，应调整同步策略，不能硬套此 SQL。

## 4. 全量快照 / 对账 / 删除

- `full_snapshot` 仅用于小型维表或低频聚合数据。需 staging 整批构建→完整性验证→按租户/数据域原子替换，不得边拉取边清空正式表。
- `incremental_ts` 无法可靠检测**硬删除**和**未更新游标列的修改**；必须配套定期全量差分（数据量允许时）、来源软删除标志或 CDC。
- 发生 schema drift 时将受影响 Pipeline 标记 error/paused，禁止将未知列当作零。
- 组织/门店映射变更后必须执行历史影响分析和归属纠错（例如租户误归属需要安全删除原错误事实后回填正确租户，并清理衍生缓存），同时保留审计。
- 定期对账可比对源总行数、每日订单数/净额、删除标志、样本 hash；结果按 tenant、source、partition 存储。

## 5. 同步频率与监控

| 指标 | 解释 | 建议动作 |
|---|---|---|
| `last_success_at` | 最近一次成功写入并提交检查点 | 商户工作台显示 |
| `data_as_of` | 已验证数据覆盖的源业务时间/水位点 | 看板显示，不以“当前时间”假装刷新 |
| `sync_lag_seconds` | 当前源/目标差异或目标水位点滞后 | 大于约定阈值告警 |
| `run_duration`, `processed_rows`, `upserted_rows` | 运行表现 | 趋势监控与容量预估 |
| `quarantined_rows`, `route_error_count` | 映射/质量异常 | 平台告警，阻断不可信发布 |
| `retry_count`, `connection_errors` | 连接稳定性 | 退避重试，连接恢复后追赶 |

初期建议 15 分钟周期作为**配置默认示例**，但必须先核验源库容量、索引和实际业务刷新需求；更新延迟目标不是即时实时性承诺。

## 6. 安全最小权限

- 平台专用只读源库账号：授权明确的 schema/table/view 的 SELECT；不要直接给 SUPERUSER、DDL、INSERT、UPDATE、DELETE。
- 连接地址来自平台受控登记簿，禁止通过公开 API 提交任意 host/port/URL（SSRF、内网探测风险）。数据库网络走私网/VPN/受控代理，TLS 校验，限额/超时。
- 凭据和网络端点敏感信息只存独立 Secret Manager/私密网络配置引用；商户 API 仅可见精简的来源名称、状态和同步时间。
- 对共享源库，查询必须有服务端强制组织过滤，并逐行验证 `source_tenant_routes`；敏感原始列不落日志/隔离事件。
- Scheduler/Worker 与 API/导出 Worker 分开 DB 角色及运行身份；每个目标库 tenant 事务设置 `SET LOCAL app.tenant_id`，不使用 owner/BYPASSRLS 权限。

## 7. 未来 CDC 的引入条件

只有业务要求分钟以下延迟、必须捕获物理删除/可靠更新事件、且源库允许开启 WAL/binlog 与相应权限时，再考虑 Debezium/托管 CDC。CDC 并不是开关即用，需评估首次快照一致性、位点保存、DDL 兼容、磁盘/WAL 压力和 Kafka/消息平台运维成本。详见官方 Debezium PostgreSQL connector 文档 https://debezium.io/documentation/reference/stable/connectors/postgresql.html 。

## 8. P2 阶段必须有的技术测试

- 首次全量回填 + 增量 upsert。
- 相同数据重试 N 次不产生重复订单；旧数据不覆盖新版本。
- 双 worker 抢同 pipeline、进程崩溃、源断连、目标事务回滚，checkpoint 不超前。
- 源行包含 A/B 两租户组织键、无效门店/错误组织键，只有合法行进入对应租户。
- 源端硬删除时明确出现“不支持”或依赖对账/CDC，不得悄悄断言实时删除生效。
- 迁移后的平台 A 只读数据源状态 API 不暴露 host、port、用户名、secret_ref。
