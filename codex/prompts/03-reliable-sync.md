# P3｜自动同步、持久化任务、原子检查点和回补对账

阅读 `docs/06-SYNC-ARCHITECTURE.md`、`docs/09-ENGINEERING-CONTRACTS.md`、`docs/03-DATA-MODEL.md`。

## 开发

- Scheduler 根据 PG `sync_pipelines.next_run_at` 创建唯一 `sync_runs`，以数据库锁/租约避免同一 Pipeline 并发；Redis/Celery 投递失败可由 queued run 恢复。
- Worker 接收可信 `run_id`，在 PG 重新验证 pipeline/connection/route 权限，禁止直接相信消息带的 tenant ID。
- Snapshot：稳定有序分页，明确源库一致性上界或捕获追赶水位，按批验证组织门店映射。
- Incremental：可靠 `(source_updated_at, primary_key)` 水位组合、重叠扫描窗口、可控批量及限流。
- UPSERT：源业务唯一键幂等；旧数据不覆盖新数据；目标事实表和 checkpoint 在同一个 PG 事务内提交。
- 失败状态、指数退避、worker heartbeat/lease、异常隔离、源表 schema drift、夜间 reconcile/必要的完整校验。
- `data_as_of` 和 `last_success_at` 分开计算；源断连时前端明确显示 stale。
- 删除数据若无 tombstone/CDC，则运行跨源对账/全量快照，显式标明当前能力缺口。

## 验收（必须用真实测试源库）

- 新增、修改、取消、退款订单会改变 BI 汇总；相同批次重放两次不会双计。
- 同一秒两行相同更新时间不会漏行；重叠区不会双计；晚到更新可回填。
- Kill Worker 于事实写入与 checkpoint 前后，重启后能安全续跑。
- Redis 暂停/消息重投/源断链/多 Worker 争抢下没有错写 tenant。
- 无映射数据被隔离，真正修复映射后可重跑。
- 事实汇总和测试源库的批准基准 SQL 对账完全一致。

只完成 P3，并记录事务边界及不能通过 timestamp 捕获的变更类型。
