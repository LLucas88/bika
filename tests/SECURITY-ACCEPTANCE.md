# 验收矩阵｜数据库自动同步、多租户安全与数据正确性

这是一份**待执行测试规格**，不代表已经运行通过。最少准备 A/B 两租户，分别有品牌和门店；共享一套源库含两个 external_org_key，另有独享源库；源库中设计新增、修改、删除/作废、迟到行、非法归属行、相同更新时间的不同行。

## 1. 登录与 RBAC/RLS

| ID | 操作 | 预期 |
|---|---|---|
| SEC-01 | A 用户请求 B 的看板、成员、门店、指标 | 403/404，不能泄露结果 |
| SEC-02 | 更改 URL/header/body tenant_id | 服务端验证 membership，失败 |
| SEC-03 | A 的品牌负责人指定未授权品牌或 store | 403，不返回统计结果 |
| SEC-04 | 缺失 tenant 上下文，使用应用 DB 用户 SELECT 事实 | RLS 默认拒绝/零行 |
| SEC-05 | 同 DB 连接 A→B→A 三次 | 仅返回各自 tenant 数据，无 session 状态残留 |
| SEC-06 | 非 owner 尝试为自己添加高权角色 | 拒绝并审计 |
| SEC-07 | 停用成员后读取缓存、执行旧导出下载 | 被拒绝，缓存失效 |

## 2. 平台连接和源库归属

| ID | 操作 | 预期 |
|---|---|---|
| SRC-01 | Tenant Owner 请求平台连接登记/测试/回填 API | 403；不可读取 endpoint_ref/secret_ref |
| SRC-02 | 对同一 `(connection_id,external_org_key)` 配置两个 tenant | 唯一约束拒绝 |
| SRC-03 | dedicated 源连接绑定 A，却创建指向 B 的映射 | 平台验证拒绝，留审计 |
| SRC-04 | 共享源的一行含 A 组织键 + B 门店编号 | 严格要求匹配 A 范围，否则 quarantine |
| SRC-05 | 修改 pipeline source_relation 为未批准系统表 | 拒绝；不发起查询 |
| SRC-06 | 填写内网 IP/Metadata endpoint/任意 URL 作为源 | 管理端 allowlist 拒绝、无 SSRF |
| SRC-07 | 平台 API 或日志返回源数据库密码、连接字符串 | 阻断测试失败（敏感信息不得泄露） |
| SRC-08 | 权限只读源账号尝试 INSERT/UPDATE/DDL | 源库拒绝，最小权限 |
| SRC-09 | 修改 source_tenant_routes 的外部组织键，未审批和历史影响处理 | 受控平台流程拒绝 |

## 3. 增量/水位点/中断可靠性

| ID | 操作 | 预期 |
|---|---|---|
| SYN-01 | 首轮同步所有合法来源行 | 目标事实覆盖正确，品牌/门店/tenant 对应 |
| SYN-02 | 源库新增订单，等待一个调度周期 | 数据正确写入，dashboard `data_as_of` 更新 |
| SYN-03 | 源订单金额或状态修改，更新时间可靠更新 | UPSERT 同一主键，不重复订单 |
| SYN-04 | 同一批次重放、重复 enqueue | 不制造重复事实，不产生重复指标 |
| SYN-05 | 目标库写入期间强杀 Worker | checkpoint 不超前，恢复重跑最终正确 |
| SYN-06 | 两个 Worker 抢同 pipeline | 仅一个租约有效，不发生同批次竞争覆盖 |
| SYN-07 | 源断连、超时、重启 | 退避重试；页面显示 stale，恢复后追赶 |
| SYN-08 | 同秒多条更新；updated_at + PK 游标 | 分页无漏数，覆盖重放窗口 |
| SYN-09 | 时间戳回拨、updated_at 不更新 | 测试明确识别同步策略无法保证完整，停用/转对账或 CDC |
| SYN-10 | 源物理删除订单 | incremental_ts 不得声称已捕获；CDC/全量对账专项验证 |
| SYN-11 | 组织或门店 ID 未映射 | 隔离错误摘要，不错误写入事实 |
| SYN-12 | 源 Schema 被改动或增添意外列 | Pipeline 暂停/错误记录，指标不静默变零 |
| SYN-13 | 小数据 full_snapshot 读取中失败 | 正式事实不先被清空，旧结果可用并标 stale |
| SYN-14 | 租户 A 同步队列拥塞 | 有配额；租户 B 不持续饥饿 |
| SYN-15 | 源查询出现慢 SQL/缺 cursor 索引 | 触发查询超时、同步监控告警，不拖垮源库 |
| SYN-16 | 切换路由后需要重算历史事实 | 先停用、审计、原错误租户清理、目标回填、缓存失效 |

## 4. 指标、看板和导出

| ID | 操作 | 预期 |
|---|---|---|
| BI-01 | 订单明细与门店日汇总覆盖相同日期/门店 | 按 source-of-truth 互斥，不重复求和 |
| BI-02 | 客单价汇总 | 使用 sum(net_sales)/sum(valid_orders)，不是门店客单均值 |
| BI-03 | 断连后用户看板加载 | 显示 data_as_of 和 stale/失败状态，不标注实时 |
| BI-04 | 用户修改 widget JSON 携带 SQL | 拒绝，指标 DSL 只接受白名单 |
| BI-05 | 仅授权 A 店的用户请求导出 B 店 | 拒绝；下载再次做实时授权校验 |
| BI-06 | 改变租户工作空间后仍使用旧缓存 key | 不命中跨租户缓存 |
| BI-07 | 可见租户同步状态查询 | 只含本租户源名称、时间、状态，不含 secret/endpoint |

## 5. 执行门槛

- `schema/001_core.sql`、`002_rls_grants.sql` 在真实 PostgreSQL 16+ 测试实例执行，保留 SQL exit code 和测试报告。
- 模拟 MySQL 或 PostgreSQL **源库实例** 执行新增/修改/映射错误场景；不可仅用 Mock DB 断言自动同步完成。
- 运行 003 的 RLS 覆盖检查，不允许新 tenant 表无 RLS；平台源注册表角色越权检查必须为否。
- E2E 测试覆盖源数据库更新→调度→Worker→目标事实→看板→其他租户拒绝全过程。
- 明确记录尚未验证/不支持的硬删除、源端时钟乱序、权限、真实网络接入限制。

---

## V3.0 追加验收

- [ ] OIDC 强认证 + 服务端 Session 已建立；`platform_admins` 授权与 MFA 检查严禁 Tenant API 冒用。
- [ ] `bi_platform.platform_admins`、`platform_audit_events`、`tenant_storage_placements` 不向普通 `bi_api` 角色暴露。
- [ ] Provisioner 只有内部作业专用身份；创建 Tenant 前 server-side 生成 UUID 并在单事务设定 tenant context，日志留审计。
- [ ] Scheduler 在 PG commit 后 Redis 投递失败时可以恢复 queued run，不漏调度；重复消息/竞争租约幂等。
- [ ] `data_as_of` 能显示源数据覆盖水位，失联时 stale；不能以作业完成时间冒充业务时间。
- [ ] 指标存在订单明细与门店日汇总时不叠加重复；只凭日汇总时会员复购字段不计算。
- [ ] Storage Placement 表仅作为未来路由元数据，MVP 不允许未实现的 dedicated 自动切库。
