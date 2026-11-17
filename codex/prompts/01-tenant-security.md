# P1｜OIDC、多租户、RBAC、门店授权和 RLS

阅读 `AGENTS.md`、`docs/02-PERMISSIONS.md`、`docs/09-ENGINEERING-CONTRACTS.md`、`docs/11-SECURITY-RELEASE-GATES.md`。先运行 P0 已有测试。

## 实施

- 实现 OIDC 身份会话校验、`/me/tenants`、Tenant Workspace 切换、tenant memberships 与邀请流程。
- 完成租户、品牌、门店、角色、权限键和作用域授权（tenant/brand/store）管理；禁止用户自授更高权限。
- 将 tenant-scoped DB 访问收口到统一事务工厂：验证身份+成员→服务端 set_config(...,true)→RLS；brand/store scope 必须由后端授权器计算。
- 隔离 platform 管理登录（强制 MFA）、高权管理 API、运行时凭据；完成平台管理员的审计记录。
- 受限用户导出/看板配置/成员访问时都做资源 tenant_id 归属验证；缓存的授权内容以 permission_version 区分。

## 测试必须通过

1. Tenant A 修改 URL 成 B，所有资源拒绝。
2. 同一账号加入 A/B，切换后重新授权，复用同一连接池连接不串数据。
3. 品牌经理不能获取无权品牌的门店、排行总量、趋势、导出。
4. membership 被撤销、租户停用、session 过期后不能继续读取缓存。
5. 通过 tenant app role 直接访问 PG 缺上下文为 0；runtime 账号无 RLS 绕过权。
6. 普通商户 token 请求 platform API 全部 403/404。

只完成 P1，输出真实测试与下一步。
