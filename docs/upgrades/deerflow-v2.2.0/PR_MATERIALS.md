# PR materials — merge deer-flow v2.2.0

> 状态：草稿（Wave 5-b 收口产出；协调者评审合入 develop 后按本文件开 PR）。
> 合并身份：HEAD `bf29c3be9`（develop，`origin/develop` 指针 `fbd01dd59` 未动）× MERGE_HEAD `58fc5bd5`（上游 tag `v2.2.0`），`git merge --no-commit` 进行中、未 commit。
> 证据与清单见 `DoD_CHECKLIST.md`；冲突处置全记录见 `CONFLICT_LEDGER.md`（§1–§19）。

## 用户可见变更（摘要）

吸收上游 v2.2.0（tag `58fc5bd5`，1,239 commits / 1,068 PRs，口径见 `HISTORY_BRIEF.md` §3）至企业线，保留全部离线内网特性（Extension → Adapter → registered minimal runtime patch 纪律不变）：

- **知识检索与范围契约**：`deerflow/knowledge/` 统一只读契约、每消息检索范围 + 文档级过滤（`KnowledgeDocumentFilter`）、RAGFlow 可验证引用。
- **插件与扩展生态**：统一插件 API（`PluginContribution`/`ModelTool`/`BrowserModule`）、有界模型调用（`ModelInvoker`）、扩展执行租约（迁移 `0048`）、事后只读归档证据（`0045`）、workflows/agent-teams/bookmarks 示例扩展。
- **技能系统重构**：#6935 删除 `skill_tool_policy_middleware`（allowed-tools 降为兼容元数据）、受控技能演化宿主 API + `0046_skill_mutations`、行内 @ 多技能、跨副本技能缓存失效、前端 extension-gallery/skill-diagnostics/plugin-directory。
- **运行时/调度/账号/安全**：原生 `create_or_reject` `run_id`、`list_by_user_and_thread` 原生超集、loop_detection 警告 `present_files` 收尾、运营商 `PromptOverlay`、`0039_user_disabled`（带 `_has_column()` 守卫）、`0035_login_throttle`、MCP OAuth（`0047`）、细粒度 authz 与渠道租约（`0038..0044`）、多实例调度唯一性（`uq_scheduled_task_run_active` + `deployment.multi_instance`）。
- **迁移**：上游尾部 `0026..0048`（23 件）逐字吸收进统一 Alembic 链，前向 merge revision `20261223_rejoin_upstream_v220` 恢复单 head（forward-only，无 restamp；父修订偏离规格的原因见 `MIGRATION_ACCEPTANCE_REPORT.md`）。
- **版本指标**：`config.example.yaml` `config_version: 63`（Wave 3 对齐）、extension-api 0.2.x。

## 合并治理

- 目标：上游 tag `v2.2.0`（`58fc5bd5`）；台账基线重钉 `345f08be`（v2.1.0 锁定）→ `58fc5bd5`（`UPSTREAM_PATCH_LEDGER.md` prose + JSON 同步）。
- 补丁预算：`file_budget` 63（59 代码 + 4 文档，实测）；PATCH-056 登记（Wave 1-b migration rejoin）；PATCH-048/055 stale 路径清理；21 条 `current_verification` 写入。
- `check_upstream_patches.py --base bf29c3be9… --upstream-baseline 58fc5bd5…` **PASS 63/63、0 errors**。
- 冲突与处置：全部登记 `CONFLICT_LEDGER.md`（含 §19.22 文档门禁收敛、§19.23 §19.6 决策处置、§19.24 Wave 5-b 收尾）；Wave 5-a 61 路径解决并 stage，未解 0。
- 文档治理：`check_documents.py` 入口 133 findings → **0**；`document-policy.json` 冻结（本轮升级文档按 v2.1.0 先例入指纹）。
- 红线遵守：未 commit / 未 `merge --continue` / 未推送 / develop 未改；冻结 ticket 44/56/58/59/64/65/66 未被本批触碰。

## 风险点

- **DooD Docker socket（root-equivalent，opt-in）**：上游 v2.2.0 aio 模式 Docker socket overlay 使容器获得宿主 root 等价访问；其文档节 `## Security Notes`（DooD + CLI Credential Mounts，80 行）在合并中丢失，已按上游原文逐字恢复入 `backend/docs/CONFIGURATION.md`（§19.22）。该特性为 opt-in；内网部署启用前须评估宿主面暴露。
- **凭据加密密钥**：`DEER_FLOW_CREDENTIALS_KEY`（Fernet）加密渠道凭据，`deploy.sh` 生成并持久化（`.credentials_key`，noclobber 竞争读回）。密钥丢失即渠道凭据不可解；部署须随 runtime home 一并备份。相关文档锚点已修（§19.22）。
- **多 worker / Postgres 前置**：多实例部署依赖 Postgres（`uq_scheduled_task_run_active` 调度唯一性 + `deployment.multi_instance`）；browser 会话要求 `GATEWAY_WORKERS=1`（进程-local 约束）。**PostgreSQL 矩阵本环境未执行**（无 PG env 变量，如实记录阻塞；关联延期项 11）。
- **Redis 服务去除（prod compose）**：develop 有意从 `docker/docker-compose.yaml` 去除 redis 服务（stream_bridge 默认 memory，`DEER_FLOW_STREAM_BRIDGE_REDIS_URL` 保留为惰性 env 旋钮；上游 `depends_on: redis` 同批去掉，依赖不存在的服务 compose 会直接报错）。是否补回上游 redis 服务定义 = 延期决策（§19.6 项 6）；企业若需 redis stream bridge 须自备 Redis 并设该 URL，或按决策补回服务定义。
- **格式/环境固有项（非缺陷，§19.21）**：9 件 `deploy/helm/deer-flow/templates/*.yaml` 含 Go 模板指令（raw-YAML 解析失败属预期，由 Helm 渲染）；`nginx_expose_api_docs` 变量由容器启动 envsubst 渲染（08-M10，默认 "false"）。

## 回滚

- **当前状态（合并未 commit）**：`git merge --abort`（或等效 worktree/index 重置）完整恢复 `bf29c3be9`；develop 指针未动（`origin/develop` = `fbd01dd59`），无远端副作用。
- **commit 后**：`git revert -m 1 <merge-commit>` 整体回退合并提交（补丁台账与文档策略随同一 revert 回退）；单补丁粒度回滚依据 `UPSTREAM_PATCH_LEDGER.md` 的逐 PATCH keep/removed 记录。
- **文档策略**：`document-policy.json` 指纹为时点注册记录，随合并 revert 一并回退，无需单独清理。

## 评审重点

- `backend/docs/CONFIGURATION.md`：上游 `## Security Notes` 节恢复（MERGE_HEAD:2135–2214 逐字，插入 `## Configuration Priority` 与 `## Best Practices` 之间，与上游节序一致；不做品牌置换，与 §19 h7 先例一致）——合并丢失修复，重点核对节位置与内容忠实度。
- `resources/skills/vercel-deploy-claimable/SKILL.md`：4 处容器路径修复（`/mnt/skills/public/vercel-deploy*` → `-claimable` 派生路径，PATH_POLICY #9/#10 迁移后规范树残留）+ `backend/tests/test_skills_bundled.py` 改从 `resources/skills` 注册表加载（§19.23 项 1）。
- skill-creator 规范脚本吸收上游 v2.2.0：`run_eval.py` stdout EOF drain 修复 + `improve_description.py` ValueError 包装（`resources/skills/skill-creator/scripts/`；diff 核实无 iDeer 特有内容，纯上游演进）；skill 测试 3 文件 re-point 至 `resources/skills/skill-creator`（iDeer 规范树，与 waiver schema `^resources/skills/` 口径一致；§19.23 项 3）。
- `scripts/AGENTS.md` + `scripts/CLAUDE.md` 镜像：两处过时文案修正（docker.sh resolver 职责边界、deploy.sh `.env` seeding 行为），与脚本实测行为对齐（§19.23 项 4）。
- `backend/docs/development-reference.md`：新增「Upstream v2.2.0 runtime contract summary」节——四组契约符号核实（`subagents/executor.py:2256` execution_id、`persistence/scheduled_tasks/sql.py:906/976` 唯一约束 + `config/deployment_config.py:34` multi_instance、`app/mcp_tasks/service.py:102` McpTaskService、`config/extensions_config.py:713/951/955` 双锁）+ frontmatter last-verified（§19.23 项 13）。
- `document-policy.json` 冻结：`protected_files.fingerprints` 全量刷新 + 9 件 v2.2.0 升级文档入指纹（含 DoD/PR_MATERIALS，v2.1.0 先例）；inventory 行 sha/lines 更新至终态 + 2 行新增；`guidance.bytes`/`baseline_delta` 重算；176 件 supplements 时点记录刷新。
- **gemini 锚点缺口（已记录）**：`README.md:164` 上游锚点指向粗体 Gemini 标题（`**Gemini ...**:`，不产生锚点）；依 §19 h1 粗体标题本地规则裁决，链接改指父节 `#configuration-sections`。如需精确锚点，后续票须推翻裁决将粗体标题升为 `####`（Gemini/MiMo 同步处理以保平行），本批不改（§19.22）。
- 13 处 broken-anchor 修复全表（含 `chat.md` 随合并树 STREAMING.md 标题更名「消息 id set 为什么不能合并」跟进链接文本）：§19.22（二）。

## 延期决策（协调者决策，不阻塞本合并）

- **项 6（redis 补回）**：企业若需 redis stream bridge，补回上游 v2.2.0 redis 服务定义 + `depends_on`（上游有完整定义；§19.5-6 / §19.23）。
- **项 11（postgres lane）**：`backend-unit-tests` job 跑 dedupe 集成测试（上游 #4120）需 postgres:17 service + `uv sync --extra postgres` + `TEST_POSTGRES_URI`/`DEDUPE_TEST_POSTGRES_URL`/`DEERFLOW_TEST_WORKFLOW_POSTGRES` env——涉及 lane runner 行为（§19.10）。PG 迁移矩阵同待有 PG 环境补跑。
- **项 12（CI auth 覆盖）**：frontend-auth lane 存在但未接任何 workflow；上游 v2.2.0 e2e-tests 有 `playwright.auth.config.ts` auth-recovery 步（§19.11）——接 lane 或适配吸收上游步，二选一交协调者。

## 验证命令与结果

| 检查 | 结果 |
| --- | --- |
| `check_upstream_patches.py --base bf29c3be9… --upstream-baseline 58fc5bd5…` | ✅ PASS 63/63，0 errors |
| `python3 scripts/check_documents.py` | ✅ 0 findings，rc=0（入口 133 → 0，§19.22；冻结后复跑见 §19.24） |
| `python3 scripts/sync_agent_guidance.py --check` | ✅ pass（21 pairs） |
| 技能批（`test_skills_bundled` + `test_skills_authorization` + skill-creator 4 文件） | ✅ 322 passed，rc=0（`dev-log/wave5b-audit/evidence/skill-tests-wave5b.log`） |
| 合并损伤测试修复 ×2 | ✅ `test_tool_error_handling_middleware.py` 43 passed（缺失导入）；`test_ragflow_tools.py` 80 passed（§51 endpoint masking 措辞） |
| entry-parity layer 4（权威重跑） | ✅ `create_app()` 真实路由 dump 302 条 /api 路由 × 前端 7 调用族交叉核对，0 孤儿 |
| 迁移单 head（Wave 1-b） | ✅ `alembic heads` → `20261223_rejoin_upstream_v220 (head)` |
| PostgreSQL 矩阵 | ⏳ 未执行（本环境无 `DEERFLOW_TEST_POSTGRES_URL`/`TEST_POSTGRES_URI`/`DEDUPE_TEST_POSTGRES_URL`/`DEERFLOW_TEST_WORKFLOW_POSTGRES`，实测 env 空；如实记录，关联延期项 11） |
| 全量 lane（pr-standard / core-full 等） | ⏳ 本环境未跑；CI 按仓库纪律选 lane，见下节 |

## 测试失败分桶（非阻塞，记录在案）

- **PATCH-047 相关**：全量 423 passed / 10 failed——6× canonical-mode legacy-name 测试 stub 非 async `TypeError`、3× sandbox middleware 既有 lease stub、1× local-sandbox read-only mount 源保护断言通过项；已归类非生产回归。
- **PATCH-031 相关**：`test_migrate_skill_applications.py` 单独 20 setup errors——`Table 'workflow_runs' is already defined` 重复注册 artifact（仅合并/双导入场景出现，分文件运行全过）。
- **PATCH-016 相关**：sniffing-only 32 passed（GB18030 严格嗅探契约保留依据仍成立，`HISTORY_BRIEF.md` 沙箱族）。

## High-risk lane 选择（CI 注记）

本合并触及 auth / RBAC / persistence / migrations / memory / Agent / Skill / Workflow / channels 全部高危路径。按仓库纪律（AGENTS.md Test Lane Selection），GitHub Actions 将为这些路径选择 **Real E2E**；本环境已执行上表聚焦套件与文档/补丁门禁，全量 lane 与 PG 矩阵待 CI 或有 PG 的环境执行。Smoke 为 mock E2E 子集，缺凭据项按未执行计。

## 关联

- 升级档案：`docs/upgrades/deerflow-v2.2.0/`（WORKING_POINTER / CONFLICT_LEDGER / DoD_CHECKLIST / PR_MATERIALS / WAVE_PLAN / PATH_POLICY / UPSTREAM_LOCK / HISTORY_BRIEF / MIGRATION_ACCEPTANCE_REPORT）
- 补丁台账：`UPSTREAM_PATCH_LEDGER.md`（基线重钉 + PATCH-056 登记 + 21 条 current_verification）
- 文档治理：`docs/governance/document-policy.json`（冻结）+ `docs/governance/document-governance.md`
- 历史背景：`HISTORY_BRIEF.md`（补丁族意图与脆弱点索引）；评估报告 `/home/neowyh/orca/handoffs/upstream-sync-assessment/report.md`（51 条补丁逐项裁决、Decision 1–8、Wave 0–5 路线）