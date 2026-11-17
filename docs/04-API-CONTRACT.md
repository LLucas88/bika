> **V3 定稿注释**：如果本文件与 `docs/00-FINAL-ARCHITECTURE.md` 不一致，以该最终定稿为准；`schema/004_platform_control.sql` 增加平台控制面表。

# REST API 合同｜自动同步型多租户 BI v1

## 1. 约束

OIDC 身份管理采用 Web BFF，会话安全与 API 身份验证由 P0/P1 实测确认。普通商户 API 路径前缀 `/api/v1/tenants/{tenant_id}`；`tenant_id` 为选择器并非鉴权。身份 → 租户成员 → Action 权限 → 对象和门店 scope → RLS；失败默认拒绝。浏览器使用安全会话 Cookie/短时访问令牌、防 CSRF、防 CORS 滥用；操作审计包含 request_id。金额以 decimal string、时间 ISO8601+UTC、分页受限；API JSON 不返回原始 DB 连接凭据。

**平台运维 API 位于独立 `/api/platform/v1`**，与 Tenant API 使用独立登录/强 MFA / 审计/最小权限；商户账号无权访问平台运维 API。

## 2. 身份与租户授权

| 方法 | URL | 权限 / 行为 |
|---|---|---|
| GET | `/auth/oidc/start`（Web BFF） | 重定向至已配置的 OIDC 身份提供者，禁止自制简化密码登录 |
| POST | `/auth/logout`（Web BFF） | 清除服务端会话/撤销授权，Cookie 具备 Secure、HttpOnly 等属性 |
| GET | `/api/v1/me/tenants` | 返回有效 membership |
| POST | `/api/v1/invitations/accept` | 安全校验一次性邀请 token |
| GET | `:t/brands`, `:t/stores` | 当前组织范围列表 |
| POST/PATCH | `:t/members`, `:t/role-assignments` | member/role.manage 和防高权委派 |

`:t = /api/v1/tenants/{tenant_id}`。其余已授权看板及指标 API 不变。

## 3. 商户侧数据状态：只读

| 方法 | URL | 权限 | 描述 |
|---|---|---|---|
| GET | `:t/data-status` | data_status.read | 返回本租户源数据整体健康和 data_as_of |
| GET | `:t/data-status/sources` | data_status.read | 仅逻辑名称、状态、上次同步成功时间，不返回主机/密码/secret_ref |
| GET | `:t/data-status/pipelines/{id}` | data_status.read | 本租户特定 pipeline 摘要（不含物理源对象和私密错误） |
| GET | `:t/data-status/runs` | data_status.read | 本租户脱敏运行状态、日期、行数、错误码 |

**不会提供** `/uploads/init`, `/ingestion-jobs`, 商户侧 `POST data-sources`、`POST sync`、`POST backfill`。商户无权修改连接/同步配置。

示例返回：

```json
{
  "tenant_id": "11111111-1111-4111-8111-111111111111",
  "sources": [
    {
      "data_source_id": "22222222-2222-4222-8222-222222222222",
      "display_name": "经营交易数据",
      "status": "healthy",
      "sync_interval_minutes": 15,
      "last_success_at": "2026-10-22T01:45:00Z",
      "data_as_of": "2026-10-22T01:43:30Z",
      "is_stale": false
    }
  ]
}
```

`data_as_of` 是有证据支持的源数据覆盖时间，不一定等于任务完成时间。若 checkpoint 不代表业务覆盖时间，须通过可用源水位点/数据质量信息计算，不能用当前时钟冒充。

## 4. 平台管理员 API（独立安全域）

| 方法 | URL | 行为 |
|---|---|---|
| POST | `/api/platform/v1/connections` | 建立源库登记（endpoint_ref、secret_ref）并审计 |
| GET | `/api/platform/v1/connections` | 返回受控连接摘要（无 secret 明文） |
| POST | `/api/platform/v1/connections/{id}/test` | 后台受限制的连通性检查，仅连接已审批目标 |
| POST | `/api/platform/v1/connections/{id}/routes` | 将外部组织键唯一绑定至租户/逻辑数据源 |
| POST | `/api/platform/v1/tenants/{id}/data-sources` | 租户逻辑数据源绑定（先验证连接模式） |
| PUT | `/api/platform/v1/tenants/{id}/store-mappings` | 外部门店映射和冲突预检查 |
| POST | `/api/platform/v1/tenants/{id}/datasets` | 定义数据集和字段映射版本 |
| POST | `/api/platform/v1/tenants/{id}/sync-pipelines` | 创建自动同步计划，要求表/游标/组织键 allowlist |
| PATCH | `/api/platform/v1/sync-pipelines/{id}` | 修改间隔、暂停、恢复（强审计） |
| POST | `/api/platform/v1/sync-pipelines/{id}/run` | 受控人工重跑，不是租户入口 |
| POST | `/api/platform/v1/sync-pipelines/{id}/backfill` | 授权日期/主键范围回填，受并发限额保护 |
| GET | `/api/platform/v1/sync-runs` | 跨租户受限监控与定位 |
| GET | `/api/platform/v1/sync-quarantine` | 仅返回脱敏信息；来源修复需审批 |

配置输入不允许任意 SQL / host / URL。创建连接先验证允许网络地址段、TLS、服务器证书和平台有权连接的实例；`source_relation`, `cursor_column`, `primary_key_column` 必须服务端通过已批准的数据源 metadata 解析成安全标识符。

## 5. 查询与看板 API

| 方法 | URL | 权限 |
|---|---|---|
| GET/POST | `/api/v1/tenants/{tenant_id}/metrics` | metric.read / metric.manage |
| POST | `/api/v1/tenants/{tenant_id}/metrics/{metric_id}/versions` | metric.manage |
| POST | `/api/v1/tenants/{tenant_id}/metrics/{metric_id}/versions/{version}/publish` | metric.publish |
| POST | `/api/v1/tenants/{tenant_id}/metrics/{metric_id}/query` | data.query（服务端注入 brand/store） |
| GET/POST | `:t/dashboards` | dashboard.read/create |
| GET/PATCH | `:t/dashboards/{id}` | dashboard.read/edit |
| POST | `:t/dashboards/{id}/publish` | dashboard.publish |
| POST | `:t/export-jobs` | data.export + 目标数据权限 |
| GET | `:t/export-jobs/{id}/download` | 再次鉴权，受限下载 |

指标查询请求：

```json
{
  "metric_keys": ["net_sales", "valid_order_count", "avg_order_value"],
  "date_range": {"from": "2026-10-01", "to": "2026-10-22"},
  "dimensions": ["business_date", "brand_id"],
  "filters": {"brand_ids": ["33333333-3333-4333-8333-333333333333"]}
}
```

响应必须附：`metric_version`, `unit`, `timezone`, `data_as_of`, `is_stale`, `source_of_truth`, `rows`。数据范围由服务端收敛，不根据请求 JSON 决定用户能看什么。

P4 当前接口采用单指标版本：`POST /api/v1/tenants/{tenant_id}/metrics` 创建固定模板草稿，`GET` 列出当前版本，`POST /{metric_id}/versions` 基于一个同租户数据集创建新草稿，`POST /{metric_id}/versions/{version}/publish` 发布，`POST /{metric_id}/query` 受控查询。当前只开放 `source.record_count` 与 `source.net_amount_sum` 两个合成模板。查询只接受 `[date_from,date_to)`、`business_date/brand_id/store_id/currency` 维度、品牌/门店/币种过滤和最多 1000 行；日期范围上限 93 天。金额必须按 currency 分组或指定唯一 currency。响应包含固定版本、来源数据集、UTC、`data_as_of`、同步 freshness、`has_data/no_data` 与行数据。查询只扫描版本绑定数据集的 pipeline，不合并其他重叠来源。

## 6. 错误合同

```json
{
  "error": {
    "code": "SYNC_DATA_STALE",
    "message": "当前数据更新延迟，请以页面显示的数据截至时间为准",
    "request_id": "req-example"
  }
}
```

典型编码：`TENANT_ACCESS_DENIED`, `ACTION_DENIED`, `STORE_SCOPE_DENIED`, `PLATFORM_ACCESS_REQUIRED`, `CONNECTION_NOT_APPROVED`, `SOURCE_SCHEMA_CHANGED`, `SYNC_CURSOR_UNRELIABLE`, `SOURCE_TENANT_ROUTE_MISSING`, `STORE_MAPPING_MISSING`, `SYNC_DATA_STALE`, `SYNC_JOB_CONFLICT`。详细堆栈、SQL、连接地址、机密引用不返回浏览器。

## 7. 自动测试最低范围

- 普通商户账号试图访问所有 platform API 返回 403；无法从 data-status 读取主机、密码、SQL 或未经处理的异常消息。
- A/B 共享源的组织映射不可冲突；不同 tenant 的 sync-runs、dashboard、导出完全隔离。
- 任意用户 SQL、非法数据集字段、超大 date range、超界请求按白名单/配额失败。
- API OpenAPI 与前端生成类型一致；分页/超时/错误码稳定。
