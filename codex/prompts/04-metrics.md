# P4｜统一指标语义层与安全查询 API

阅读 `docs/10-METRIC-SEMANTICS.md`、`docs/04-API-CONTRACT.md` 与 `docs/02-PERMISSIONS.md`。

## 开发

- 版本化 metric_definitions / metric_versions；用后端白名单数据字段和 DSL 生成参数化 SQL；拒绝用户自定义 SQL。
- 标准模板：净交易额、有效订单数、客单、日趋势、同比环比、门店排名；仅在实际源字段可支撑时激活。
- 订单明细与门店日汇总来源权威选择、覆盖区间、空值/零分母、退款和有效订单状态按口径配置。
- 多维授权 brand/store 过滤由服务端施加；强制 query row limit、range limit、超时。
- 返回 metric_version、source_of_truth、timezone、unit、data_as_of、is_stale、rows。
- 统一缓存 key 要包含租户、权限版本、scope、来源数据版本和查询维度；同步后刷新相关缓存。

## 验收

- AOV = SUM(net_sales)/SUM(valid_orders)，不是各门店客单价简单算术平均。
- 同一订单明细与日汇总不会重复计数。
- 上期为零、缺失字段、跨币种和同步延迟都有明确状态。
- 用户通过维度/筛选绕过 store scope、尝试注入 SQL，均被拒绝。
- 批量查询结果和可核对基准 SQL 完全一致。
