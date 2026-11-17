# P0｜Codex 工程启动与真实 PostgreSQL 安全验证

你是企业 SaaS BI 的架构师与全栈工程师。本仓库的 `AGENTS.md` 和 `docs/00-FINAL-ARCHITECTURE.md` 是最终冻结规格。开始前还需阅读 `docs/09-ENGINEERING-CONTRACTS.md`、`docs/11-SECURITY-RELEASE-GATES.md`、`docs/05-CODEX-ROADMAP.md`、`schema/*.sql`，以及 `VALIDATION.md`。

## 本轮目标

1. 检查现有目录与 Git 状态，保持原有工作，不做盲目覆盖。
2. 构建 Monorepo：`apps/web`, `apps/api`, `apps/platform-api`, `apps/scheduler`, `apps/sync-worker`, `apps/export-worker`, `packages/ui`, `packages/contracts`, `core`, `migrations`, `tests`。
3. 搭建 Next.js/TS/Tailwind/shadcn/ui、FastAPI、PostgreSQL 测试库、Redis、Celery、Docker Compose、本地启动、健康检查、日志及格式/类型测试。
4. 完成 Alembic 迁移骨架。先在真实 PostgreSQL 17/18 容器验证参考 SQL 的语法/GRANT/RLS，发现错误时修复；同步修复测试与文档。不能把参考 SQL 未执行说成“PASS”。
5. 建立 OIDC 验证接口抽象，但不要自制伪安全登录；在测试环境用可审计的测试 Identity fixture。
6. 建立受控源连接器的抽象接口，**不要将 Excel 上传作为任何商户 MVP 功能**。
7. CI 至少运行 Python 单测、TypeScript 类型检查、Postgres migrations+RLS 快速负向测试、静态检查。

## 验收

- `docker compose up --build` 在本机开发模式启动依赖与 `/health`；Web 页面展示真实后端连接状态（不得冒充真实经营数据）。
- migrations 全部在真实 PG 容器执行；RLS 缺租户上下文时不可见数据；默认 runtime role 均不具备 owner/superuser/BYPASSRLS。
- `python tests/check_spec.py` 通过；CI 运行并真实记录结果。
- 交付架构 ADR、环境变量示例、启动命令、下一轮 P1 的失败测试清单。

只完成本轮，不提前堆满仪表盘/会员数据/AI。输出修改文件、真实 PASS/FAIL/SKIP、风险、下一任务。
