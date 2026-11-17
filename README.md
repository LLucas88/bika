# Bika BI

多租户 BI 平台源码快照：Next.js / React / TypeScript 前端，FastAPI / PostgreSQL / Redis / Celery 后端。

## 隐私说明

这是脱敏后的独立快照，使用新的 Git 历史。真实经营数据、数据库备份、账号凭据、浏览器登录态、截图、导出文件、云端部署记录和本地环境均不在仓库中。客户标识和环境地址已替换为示例，现有云服务未因上传而修改配置。详细边界见 [源码快照说明](docs/SOURCE-SNAPSHOT.md)。

## 前端开发

需要 Node.js 22+。

```sh
npm ci
npm run dev
# 或验证生产构建
npm run build
```

默认前端地址为 http://localhost:3000；新版页面为 `/reports/business` 和 `/reports/screen`。页面通过受控 API 读取获权数据，仓库不含可直接登录生产的账号或真实数据。部分 Playwright 脚本默认指定 Windows Chrome 路径，其他系统请改为自己的浏览器配置。

## 独立本地完整环境

需要 Python 3.12+、Docker Compose。请从全新目录使用独立 Compose 项目名，避免连接既有数据卷。

```sh
python scripts/init-env.py
docker compose -p bika-dev up --build -d
```

生产部署、OIDC、源库审批与权限初始化请先阅读 `docs/00-FINAL-ARCHITECTURE.md`、`docs/07-DEPLOYMENT.md`、`docs/09-ENGINEERING-CONTRACTS.md` 和 `docs/11-SECURITY-RELEASE-GATES.md`。本快照的生产地址/身份/采集配置是占位示例，需要独立配置和验证，不能直接替换现有生产环境。

## 目录

- `apps/web`：经营页、分析抽屉、数据大屏及身份界面。
- `core`：权限、指标、同步、导出、任务与可观测性。
- `integration/cloud-reader`：采集库到报表的受控读取与 Excel 导出。
- `integration/windows-ecs-v4`：受控采集、接收、校验、同步与身份桥接组件；源绑定为示例。
- `migrations` / `schema`：迁移和参考数据模型。
- `tests` / `scripts`：单元、集成与浏览器测试；真实样本与线上运维验收脚本留在本地。
- `ci/workflow-templates`：历史 CI 模板，未自动启用，不触发部署。

## 验证边界

见 `docs/SNAPSHOT-VALIDATION.md`。测试数据为合成样本，源码和构建检查不代表此新仓库已经完成云端运行或生产安全验收。
