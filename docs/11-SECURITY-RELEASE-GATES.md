# 安全威胁模型、上线红线与验收门槛

## 1. 主要风险与技术控制

| 风险 | 必须具备的控制 | 必须有的失败测试 |
|---|---|---|
| 改 tenant_id 路径访问别家商户 | 身份 + membership + RLS + 资源所属校验 | A 请求 B 的每类对象返回拒绝 |
| 品牌/门店横向越权 | RBAC action + brand/store scope，服务端过滤 | Store A 试图筛 Store B 或获取聚合分母 |
| SQL 注入或任意源库连接 | 安全标识符白名单、参数绑定、审批网络出口 | 恶意字段、SQL 片段与任意 IP 无法执行 |
| RLS 失效 | DB runtime role NOBYPASSRLS、非 owner、每事务 SET LOCAL、FORCE RLS | 无上下文零行、换连接租户不串、超级账号不上请求通道 |
| 缓存泄露 | key 带租户/权限版本/scope/数据版本、先鉴权后读 | A/B 相同过滤器不能共享结果 |
| 导出文件越权 | 租户对象 key、下载重新鉴权、短时签名链接 | 更改导出 ID/撤销权限后文件不可下载 |
| 后台任务跨租户污染 | 从已审批源路线映射 tenant；可信任务上下文 | 伪造 Queue payload 不能改变归属 |
| 源数据错误路由 | 组织 + 门店双层映射、跨租户外键、未知进隔离区 | 两租户组织键冲突时拒绝发布 |
| 平台账号被盗 | OIDC MFA、独立平台入口、限速/审计/审批 | 商户 token 调用 platform API 全拒绝 |
| noisy neighbor | 租户级配额、Query timeout、队列并发限制 | 大客户查询不会持续饿死其他租户 |
| PII 泄漏 | 数据最小化、敏感字段脱敏、日志脱敏、导出水印策略 | API/日志/报错不泄露明文凭据和 PII |

## 2. 重要隔离细节

- PostgreSQL RLS 只有表与 role 正确配置才有效；表 owner 通常绕过，`FORCE ROW LEVEL SECURITY` 可令普通 owner 遵守，但 superuser 和 `BYPASSRLS` 仍绕过。
- PostgreSQL RLS 主要限制 tenant 行级边界，品牌和门店仍须在业务授权查询器中验证。
- RLS 函数 `current_setting('app.tenant_id', true)` 缺失时默认 NULL，不意外回退为全球权限。
- 所有租户业务表的 FK 指向 tenant 对应对象（组合 FK），不能靠逻辑约定判断 `brand_id` 是否属于 tenant。
- `SECURITY DEFINER`、普通 Views、数据库函数都可能引入绕过，生产前逐一审计权限与 owner 上下文。若使用视图，考虑支持的 `security_invoker` 语义并实测。
- Redis、搜索索引、对象存储、日志和异步任务同样包含租户数据，因此需要各自隔离策略，不能将 RLS 等同于全平台的租户安全。

## 3. 平台侧运营权限

- 源库连接创建/变更、租户归属映射修改、运行全量回填、跨租户诊断都记录 `platform_audit_events`。
- 平台操作员权限最少化：`platform_owner`、`data_integrator`、`security_auditor`。
- 密钥仅以 Secret Manager 引用保存，生产人员尽量不能读明文；需要强鉴权、审计和轮换。
- 源库只读账号不具备 DDL/DML；对数据量/频率设置限速，防止源库生产业务受影响。

## 4. 上线阻断项（任意一项 FAIL，不允许对外开放）

- [ ] 真实 PostgreSQL 版本的全部 Alembic migration 执行通过；RLS 对普通应用角色真实生效。
- [ ] A/B 所有 tenant-owned 表越权测试；品牌/门店级 scope 负向测试。
- [ ] 源库专用账号被限制为允许表的 SELECT；传输加密和网络入口审批通过。
- [ ] 缓存/导出/后台队列/跨租户权限变化测试通过。
- [ ] 两种源库模式（shared/dedicated）的租户路由测试通过；未知映射只进隔离区。
- [ ] Worker kill、数据库事务回滚、重复消息、Redis 不可用、源库断开等故障验证通过。
- [ ] 数据准确性用真实样本或批准的源 SQL 对账，通过业务人员签字的指标定义。
- [ ] OIDC、平台 MFA、CSRF、CORS、会话过期、密钥轮换和审计检查通过。
- [ ] 数据库可恢复的备份/PITR演练及部署回滚预案通过。

## 5. 官方依据

- https://www.postgresql.org/docs/current/ddl-rowsecurity.html
- https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html
