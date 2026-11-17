> **V3 定稿注释**：如果本文件与 `docs/00-FINAL-ARCHITECTURE.md` 不一致，以该最终定稿为准；`schema/004_platform_control.sql` 增加平台控制面表。

# 架构决策记录（ADR）与待确认项

| ID | 决策 | 依据/权衡 | 何时复查 |
|---|---|---|---|
| ADR-001 | Tenant = 客户企业，品牌/门店在 tenant 内 | 安全隔离和服务商授权清晰 | 客户集团跨主体授权出现时 |
| ADR-002 | 商户不上传数据；源库连接只由平台维护 | 用户要求数据库自动同步，降低商户端操作 | 未来引入其他数据源通道时 |
| ADR-003 | Source Connection 和 Data Source 分离 | 一套源库可服务多个租户，但源 org 映射必须唯一且可信 | 共享源库结构确定后 |
| ADR-004 | 初期 DB 自动同步为 `incremental_ts` + backfill + 对账 | 成本低、基础设施简单，依赖可靠 updated_at/PK | 需要硬删除捕获或低延迟时转 CDC |
| ADR-005 | 源库和 BI 数据库分离 | 避免大量聚合查询影响生产 OLTP | 性能压测结果改变时 |
| ADR-006 | 初期 PostgreSQL + RLS + Brand/Store API Scope | 可维护，降低早期分布式服务复杂性 | 合规要求租户独立物理资源时 |
| ADR-007 | 后端统一指标 DSL，不开放任意 SQL | 一致口径，约束越权与资源耗尽 | 自助 BI 产品化时 |
| ADR-008 | 托管 DB + Docker Compose，初期不用 K8s | 运维成本低；非生产高可用承诺 | 可用性和并发指标提高时 |
| ADR-009 | ClickHouse/CDC/AI 作为可插拔后期能力 | 实际性能需求和真实字段尚未证实 | 具体能力通过测量触发 |

## 与源数据库接入直接相关的待确认问题

1. 是**一套数据库包含所有商户**，还是**每个商户一套独立数据库**？可能混合。
2. 源库是 MySQL、PostgreSQL 还是别的数据库？版本？是否有只读副本？
3. 源表是否包含唯一且可信的商户/组织标识 `external_org_key` 和门店编码？是否跨业务表一致？
4. 订单表的主键、更新时间、修改时是否更新 `updated_at`、订单硬删除方式？
5. 数据需要多久更新一次？15 分钟只是建议默认；业务是否真的需要秒级？
6. 源库能否通过私网/VPN/白名单访问；谁保管凭据；是否允许 CDC 复制权限？
7. 经营指标的日期、订单状态、退款/净额等定义是否有正式口径？
8. 云服务器所在地、数据存储保留、跨地区数据访问与合规要求？

**原则**：上述信息未知时，可以建立抽象模型与合成测试源库，但不能将“数据库自动同步成功”描述为已对接真实商户数据。

## ADR-010：V3 P0 实施边界（2026-10-22）

按用户确认，以 V3 包为目标，保留 legacy/p1 和原数据。新项目 bi-saas-v3 使用独立卷和 18080 端口。旧密码登录和文件上传方向不继承到 V3。当前只交付 P0；P1–P6 需分别过门禁。

数据库采用 PostgreSQL 17、固定 Alembic SQL 快照、独立迁移/运行身份。25 张表 FORCE RLS，应用事务 SET LOCAL。执行时修复 psycopg 对 PostgreSQL format('%I') 的参数误解析：同一 Alembic 事务内用无参数原生 cursor 执行静态 SQL。历史迁移不引用 ORM。迁移向前升级，不自动降级删除数据。

OIDC 未接入时身份端点默认拒绝；只开放本地健康状态。Celery 探针不冒充同步任务。生产云、OIDC 与完整授权尚未验收。PostgreSQL 官方行为参考：https://www.postgresql.org/docs/17/ddl-rowsecurity.html 和 https://www.postgresql.org/docs/17/sql-set.html 。

## ADR-011：P1 OIDC 与会话隔离

使用用户确认的本地 Keycloak，双 Client/Origin/host-only Cookie，平台强制密码与 OTP 并检查动态 AMR。生产替换所需配置见 docs/16-P1-IDENTITY.md。旧密码登录不复用，不按邮箱自动绑定已有身份。

登录会话不与 Celery broker 共库：商户/平台各用独立密码和内部网络的 Redis，API 只能访问自己的会话库，Worker 不能访问任何会话库。会话实时检查账号、IdP 状态和当前成员/权限；业务结果缓存本轮不启用。

管理写操作按租户行加锁，保证最后 Owner、邀请单次消费和授权变更的检查处于事务内。品牌门店范围按目标动作独立计算，停用品牌也会移除旗下门店可见范围。只提供未来业务资源的授权门槛，不在 P1 实现查询、看板或导出任务。

## ADR-012：P2 只读源连接与阶段边界

按用户确认使用独立 PG/MySQL 合成测试源，不连接生产。`docs/06-SYNC-ARCHITECTURE.md` 旧的 P2 技术清单包括回填和增量，与最终架构/当前 P2 提示词存在阶段冲突；以高优先级文档为准，本轮只实现审批、只读连接、元数据、路由和隔离预检，回填/checkpoint/幂等同步留到 P3。

平台 API 单独持有 bi_connector_admin 连接，源配置为只读挂载的本地受控登记簿/秘密文件。只接受预批准引用、固定 IP allowlist、CA/IP SAN 验证，源账户限制列级 SELECT。审批钉住配置和精确源 schema 指纹（包含精度、长度、可空性、主键）；修改需重新审批，结构异常暂停关联元数据并记录脱敏告警。

不新增假 sync_run。预检异常复用平台隔离事件表，仅摘要哈希和原因码；返回 published=0。数据源绑定、组织路由和门店映射的归属不可原位重分配，历史迁移纠错需要单独流程。masking 仅是后续处理合同，P2 不通过 HTTP 返回原始行。部署和实际验收见 docs/18-P2-SOURCE-CONNECTORS.md、docs/19-P2-VERIFICATION.md。

## ADR-013：P6 镜像漏洞修复与原件保全（2026-10-23）

真实 Trivy 报告显示 Python runtime 的阻断漏洞来自 Debian 系统包，Web 阻断项来自 npm 自带依赖。
Python 改为固定 digest 的官方 3.12 Alpine 镜像，依赖版本合同保持不变；测试层采用 PostgreSQL 17 客户端。
这涉及 glibc/musl 变化，因此必须重新执行真实 PG/MySQL、Worker、TLS、OIDC、导出和浏览器验收，
不能用依赖安装成功代替兼容性证据。官方变体说明：https://hub.docker.com/_/python 。
Web 仍使用固定 digest 的 Node 22 Alpine；构建层保留 npm，独立运行层删除 npm/yarn 的实际工具文件，
而非删除扫描元数据或忽略漏洞。运行 `node server.js` 的能力须经真实浏览器验证。

用户批准另建 v3014 安全修复候选：保留原镜像/归档/扫描和签名，修复候选有独立 digest 与来源 annotation。
在新 runtime 中复制原 `/workspace` 全目录，锁文件与 pyproject 必须一致，逐文件哈希验证应用目录未改变。
不声称旧源码可追溯，也不将修复候选冒称原件。HIGH/CRITICAL/UNKNOWN 门槛不变，无 ignore-unfixed 或忽略清单。
发布批准只评估明确标识的 current/Web/repaired 三个候选；原 v3014 仍记录其漏洞，原 v3013 仍执行拒绝反例。
全部工作仅在独立构建/测试环境中执行，不部署，不修改既有服务。具体证据见 docs/33-P6-IMAGE-REMEDIATION.md。

2026-10-26追加：官方pip26.2自带依赖仍触发真实扫描阻断，最终运行镜像不需要安装工具，
因此从runtime完整卸载pip、移除ensurepip及bootstrap wheel。runtime-tools仅用于构建和测试，
不得作为生产运行镜像。保留应用包及其元数据，镜像构建断言安装工具不存在；重新执行完整CI及扫描。
锁文件比较仅容忍CRLF/LF编码差异，原应用目录的原始字节哈希仍必须完全一致。

## ADR-014：商户品牌复盘使用密码登录（2026-11-02）

用户明确批准简化商户登录并更新云端，以看板展示为当前重点。复用现有 Keycloak 账号和密码；
不新增密码库、注册或找回密码。商户报表的部署配置改为 `REPORT_REQUIRE_MFA=0`，与已部署的
`bi-dashboard-password-only` 客户端流程一致。撤销的是商户报表额外 MFA 要求，
不是身份、成员资格、RBAC、租户 RLS、CSRF 或会话校验。平台客户端仍绑定
`bi-required-password-otp`，平台 API 仍验证 `pwd` 与 `otp`，不接受商户会话。

品牌复盘的账户入口为原页菜单，只展示账号及退出；匿名用户提供登录入口。
OIDC start 新增可选 `return_to`，仅接受 `/reports` 和单个 UUID tenant 参数。
目的地写入服务端一次性 OIDC flow；callback 不接受临时改写目的地，平台拒绝商户返回参数。
未传参数的既有采集/身份入口仍返回 `/access`，因此不改变原采集页面的导航。
本变更不迁移数据库，不修改经营字段或指标公式。实际发布与测试记录见 `44-REPORT-SIMPLE-LOGIN.md`。

## ADR-015：商户会话续期与 24 小时绝对期限（2026-11-03）

用户明确选择商户登录保持 24 小时，并确认以此时长更新云端。旧实现将应用 Cookie/Redis 会话
截断为 5 分钟 access token 的期限；现将应用会话与短期访问令牌分离。两个商户 API 显式开启
`TENANT_SESSION_REFRESH_ENABLED=true`、`TENANT_SESSION_SECONDS=86400`，默认环境仍关闭此扩展。
refresh token 仅留在服务端，按需续期，不使用 offline_access，不延长应用绝对到期时间。
跨进程 Redis 锁与原子写回保证并发轮换一致、退出后不复活；身份/成员撤销、CSRF、租户 RLS 保留。

Keycloak 父 SSO 上限和商户 client 上限同步调整为 24 小时，access token 保留 300 秒。
其他 client 的默认期限显式保留旧的 900/3600 秒，平台 client 也显式保留该期限；
平台应用不启用商户续期，继续强制 MFA。旧会话必须重新登录才能获得刷新令牌。
这不是全量 P6 发行或 24 小时墙钟验收；实际 141 项测试、云端验证与既有通用健康检查问题见 `45-SESSION-REFRESH.md`。
