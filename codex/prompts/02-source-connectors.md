# P2｜平台源库连接器、shared/dedicated 模式和数据路由

阅读 `docs/06-SYNC-ARCHITECTURE.md`、`docs/03-DATA-MODEL.md`、`docs/11-SECURITY-RELEASE-GATES.md`。

## 开发

- 平台专用 `source_connections` 增删改/审批，支持 MySQL 与 PostgreSQL 的只读 Connector；拒绝租户配置/上传，普通 API 不返回任何 endpoint/secret。
- 配置连接 scope_mode：shared（多个源外部组织）或 dedicated（仅绑定一个 tenant），物理 DB 连接和逻辑 dataset 单独管理。
- 连接仅通过预先审批的 endpoint_ref/secret_ref 访问，验证网络许可、证书、连接状态；schema discovery 只返回批准的表/视图和字段。
- 构建 `source_tenant_routes` 的 `(connection_id,external_org_key)` 唯一约束，`source_store_mappings` 的复合外键，未知归属进入 quarantine。
- 管理数据集：源字段、规范字段、事实粒度（订单明细/门店日汇总）、主键、可靠更新时间、字段类型、脱敏策略和版本。
- 网络受控；源库账号只可对受批准表/视图 SELECT。绝不可使用用户任意 SQL 或向任意 IP/域名发起连接。

## 验收

- 测试库 shared 一个连接路由至 A/B，混合订单互不污染。
- dedicated B 的源行企图通过组织字段转为 A 被拒绝。
- 无门店映射或冲突进入隔离区，不出现在任何用户指标中。
- 连接器仅有只读权限；在测试源库上 INSERT/UPDATE/DDL 失败；不把连接凭据泄露在 API/日志中。
- schema drift、源字段缺失、类型变化会暂停危险同步并告警。

没有真实源库的条件时以 PG+MySQL 受控测试容器验证。本轮不声称生产源库接入成功。
