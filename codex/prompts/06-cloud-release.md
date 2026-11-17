# P6｜云端正式上线：安全、部署与灾备

阅读 `docs/12-DEPLOYMENT-OPS.md`、`docs/11-SECURITY-RELEASE-GATES.md`、`docs/07-DEPLOYMENT.md`。

## 开发/运维交付

- 根据实际云环境完成 Dockerfile、固定镜像版本、真实生产 compose、Caddy、OIDC 和 DNS/HTTPS。参考模板 `infra/compose/compose.template.yaml` 不能未经完善直接部署。
- 使用托管 PostgreSQL 和受控 Redis；所有数据库角色、源库密码/Secret 引用独立。仅 Web HTTPS 暴露公网；平台端按 MFA/网络 ACL 高权保护。
- 各 Worker 分离队列、超时、内存与并发限额；同步回填不会拖垮在线查询。
- GitHub Actions CI：Lint/Type/Unit/PG 实际 migration + RLS/Source connector tests + API E2E，按审计流程触发预发/正式发布。
- Metrics/Alerts：同步 last_success/data_lag、map quarantine、queue backlog、API p95/5xx、Postgres connections、权限拒绝、备份状态。
- 启用备份/PITR，编写并实际演练数据恢复；保证回放 checkpoint 和用户权限不会从旧快照失真。

## 进入正式环境前必须 PASS

- 详细安全清单 `docs/11-SECURITY-RELEASE-GATES.md` 全部通过。
- 测试数据库 RLS 无越权；源码与镜像未包含生产密钥；导出存储不公开。
- CI/CD、发布回滚、数据库恢复的命令和实际日志留档。
- 指标准确性由提供业务口径的一方验证；压测给出实际容量、p95 与瓶颈，不声称理论性能为实测。

不满足条件时保持预发环境，不以“能够打开网页”认定生产已上线。
