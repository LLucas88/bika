# P7｜仅当条件成立才进入的扩容任务

阅读 `docs/13-EXTENSION-DECISIONS.md`。先提交可复现的性能/业务数据证明。不要预先增加 ClickHouse、CDC、Kubernetes、独立租户实例，防止无收益地扩大复杂度。

可选分支：1）ClickHouse 只承担分析副本，Postgres 是平台权威控制面；2）Debezium CDC 捕捉硬删除/无更新时间字段更新；3）大客户 dedicated 数据库，由 Placement 配置决定存储路由，受控迁移与跨库核对；4）有可靠会员/活动身份事实时再新增 CRM 数据域；5）受控 Metric API 供未来 AI 使用，不授模型生产 SQL 执行权。

任何扩容都必须具备：真实需求和现状基准、成本与风险、双向对账、安全与回滚测试、API 行为不回归。
