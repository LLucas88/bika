-- RLS 手工验证示例。必须在仅用于测试的 PostgreSQL 实例运行。
-- 先由测试 fixture 创建两个 tenant UUID 和对应业务数据；不能用生产账号。
-- 将 <A_UUID>/<B_UUID> 替换为测试 fixtures 生成的真实 UUID。
-- 禁止仅以 DB owner/superuser 身份执行 RLS 用例来认定隔离已通过。

-- 普通 app runtime role 理应无法 BYPASSRLS：
SELECT rolname,rolsuper,rolbypassrls
FROM pg_roles WHERE rolname IN ('bi_api','bi_sync_worker','bi_export_worker','bi_provisioner');

-- 所有 tenant-owned 的 RLS 目标都必须 relrowsecurity AND relforcerowsecurity：
SELECT schemaname,tablename,rowsecurity
FROM pg_tables WHERE schemaname = 'bi' ORDER BY tablename;

-- Codex 测试代码必须作为普通 runtime role，通过真实连接建立两个事务：
-- 事务一：SET LOCAL app.tenant_id = '<A_UUID>'; 仅允许看到 A；
-- 事务二：同一连接复用为 B，只允许看到 B；
-- 未设置上下文只能返回空集/失败，不允许看到 A+B。
-- 对 fact_orders / fact_store_day / dashboards / sync_runs / export_jobs 均执行。

-- 兼容性提醒：tenant A/B 实际 ID 是 UUID，且 brand/store scope 还必须在 API 层验证。
