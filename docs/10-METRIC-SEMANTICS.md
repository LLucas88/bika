# 统一指标与事实模型：避免业务口径错误

## 一、强约束

1. 不根据“看板上想展示什么”伪造不存在的数据字段。数据源未提供会员身份、首购事件，就不能计算会员拉新率或复购率。
2. 事实粒度严格区分 `order_detail` 和 `store_day_aggregate`，无法从日汇总反向还原订单数、会员明细。
3. 同一指标、门店和业务日期在多个来源存在时，必须由平台选定权威数据源（优先级规则 + 时间有效期），不允许默认相加。
4. 每一指标具备唯一 `metric_key`、定义、单位、事实来源、日期口径、适用维度、版本、状态。已发布版本不原地修改。
5. 报告必须能指出 `data_as_of`、`source_of_truth`、指标版本；未提供 / 无法计算显示“无数据/不可用”，不能默认为 0。

## 二、推荐第一版标准指标（仅作为配置模板）

| 指标键 | 表达式模板 | 依赖数据 | 不可跳过的口径前提 |
|---|---|---|---|
| `net_sales` | `SUM(net_amount)` | 订单事实或门店日汇总 | 净交易额是否含退款/补贴需按数据源定义 |
| `valid_order_count` | `COUNT(valid order)` 或 `SUM(valid_orders)` | 订单状态明细或日汇总 | 有效订单判断与源库一致 |
| `aov` | `net_sales / valid_order_count` | 上述两个指标 | 先求总额/总订单再除，不能取门店客单简单平均 |
| `order_trend` | 按 business_date 的 `net_sales` | 业务日期与交易额 | 跨时区门店按约定业务日聚合 |
| `mom_growth` | `(current-prior)/prior` | 对齐可比时间窗口的同一指标 | 上期为 0 返回 N/A 而非无穷大 |
| `store_rank` | 按授权 store_id 聚合并排序 | 门店 ID | 用户未获权门店不参与结果和分母 |

**避免总额重复计算的规则例**：某租户某品牌 10 月 1 日已经有订单明细（可覆盖全部订单），则 `net_sales` 选订单明细转换值，不再把外部日汇总加一次；若无订单明细而只有该门店日汇总，则回退使用日汇总，但应标注实际来源。是否可以混用取决于两种来源的覆盖区间和口径是否一致，须有经审批的显式配置。

## 三、设计 DSL（后端受控，不接受任意 SQL）

```json
{
  "metric_key": "aov",
  "version": 1,
  "kind": "ratio",
  "numerator_metric_key": "net_sales",
  "denominator_metric_key": "valid_order_count",
  "zero_denominator": "null",
  "unit": "currency_per_order",
  "allowed_dimensions": ["business_date", "brand_id", "store_id"],
  "source_selection_policy": "approved_by_coverage",
  "status": "published"
}
```

这是一个设计示例。SQL 只能由后端根据受控指标注册表和允许的维度编译，不能信任客户端提交的 DSL 定义，更不能让普通租户上传 SQL 表达式。

## 四、时间与同比环比

- 时间戳存 `timestamptz`，业务日 `business_date` 由数据源约定 / 门店时区确定；商户选日期范围 `[from, to)` 推荐结束不含。
- 月环比必须明确：“自然月 vs 上一个完整自然月”还是“当月累计 vs 上月同期”；默认不混用，UI 可分别选择。
- 同比对比支持同口径、可比天数、跨年闰日的明确规则。
- 汇总优先采用可加性底层指标；比例、客单价、转化率由分子/分母重新计算。
- 不同币种不聚合成单一金额，除非建立有日期的汇率表与换算口径。

## 五、缓存与数据版本

授权后生成租户查询 fingerprint：`tenant_id + membership/permission_version + authorized_scope_hash + metric_version + filters + date_range + data_version`。缓存不能跨租户复用；同步批次完成后递增目标数据版本或失效相关时间分区。授权撤销时，必须使旧 scope 缓存不可继续读取。

## 六、回溯、纠错与版本

- 显式记录指标定义变更、批准人、时间、原因，旧版看板可保留版本或在告知后迁移。
- 历史数据重算必须生成 run_id 和 source lineage，支持核对变更范围。
- 退款迟到、订单状态修订优先通过增量 UPSERT 与重算窗口修复，不能只更新今日数据而遗漏历史业务日。
- 查询不能把数据缺失错误伪装成零增长；报告标识部分数据缺失和同步状态。
