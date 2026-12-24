# Wave 1–5 执行建议（v2.2.0 收敛轮，Wave 1-a 盘点产出）

> 基础：评估报告 §6 路线（Decision 1 = 锚定 `v2.2.0` 已拍板；Decision 3 = 上游测试原地保留已拍板），以本轮实测数字修订（probe 378 冲突、暗冲突 147、台账 66 = 62 + 4、迁移 0026..0048 共 23 个）。风险与验证口径沿用报告；下列为执行期落位建议。

## Wave 1：冻结锁点 + 迁移与持久层合流（底座）— 本波聚焦

**前置**：Phase 0/1 已完成（本目录）；develop tip `fbd01dd59` = 快照 tag `deerflow-v2.2.0`。

**范围**（与报告 §6 Wave 1 一致，按实测细化）：

1. **吸收上游迁移 `0026..0048`（23 个，已逐一核对存在于 v2.2.0 树）**：`0026_mcp_task_lease_tokens` … `0048_extension_execution_leases`。全部经统一链 `version_locations` 暴露；forward-only。
2. **新增前向合并修订 `202612xx_rejoin_upstream_v220.py`**：`down_revision = ("20261001_rejoin_upstream_line", "0048_extension_execution_leases")` 的 no-op/最小 merge revision，恢复单 head；严禁改写 `20260908_unify_migration_chains`、`20261001_rejoin_upstream_line` 与任何 `0001..0025` 历史修订；`alembic heads` 单头断言入 CI/测试。
3. **语义合并持久层四件**：`persistence/bootstrap.py`、`persistence/migrations/env.py`、`persistence/models/__init__.py`、`persistence/engine.py`——保留 PATCH-011 `run_async` 桥（暗冲突文件，人工核对上游 pool_recycle/JSON serializer 新增）；`models/__init__.py` 取上游新模型导出 ∪ 本地 legacy 表导出（PATCH-031）。
4. **退休 PATCH-044**（`persistence/scheduled_tasks/sql.py`）：上游 `list_by_user_and_thread` 原生 `ran_in_thread` EXISTS + `origin_thread_id` + `thread_relation` 为本地超集（报告 §3.1 查过）；退休前复跑本地 `scheduled_tasks` 测试与 `test_channel_lifecycle_contracts.py` 邻接面，台账行转 retired 并记录上游等价证据。
5. **`users.disabled` 幂等路径核验**：上游 `0039_user_disabled`（自带 `_has_column()` 守卫）与本地 `f3a2b1c4d5e6_add_disabled_column_and_indexes` 共存升级矩阵——空库 / 旧库（pre-unification）/ 双记录库 / 仅控制面库，SQLite & PostgreSQL；认证拦截语义对齐**只记录差异**，实施留给 Wave 3（避免本波跨面扩大）。
6. **拓扑核对**：`0025_repair_run_change_seq`（#5517）在合流后语义保留；线程删除清理（#5535）涉及的持久记录路径在本波迁移测试中覆盖。

**风险**：**高**（数据库不可逆；forward-only 铁律；统一链采纳状态机 `_chain_meta` 对上游 23 个新修订的 restamp 路径必须零触发——新库直接前滚）。

**验证**：`alembic heads` 单头断言；`tests/unit/persistence/`；`tests/integration/persistence/test_migration_schema.py`；`tests/integration/workflows/test_v2_db_execution.py`（空库、旧库、双记录库、SQLite & PostgreSQL 矩阵）；`UV_CACHE_DIR=/tmp/deer-flow-uv-cache` 受限命令口径；标准 lane `backend-standard` 一次。

**产出记录**：本目录追加 `MIGRATION_ACCEPTANCE_REPORT.md`（参照 0f7d8709 轮体例）、`CONFLICT_LEDGER.md` 追加 Wave 1 片处置表。

## Wave 2：Harness 运行时、Extension API 与补丁退役/重构（核心引擎）

- 吸收 extension-api 升级（上游 12 文件）与 `extensions/registry.py` 重构：PATCH-024 的 `tool_contributors` 迁上游原生 `plugin()`/`ModelTool`，PATCH-038 仅留 `runtime_evidence` 单 provider 桶；PATCH-040 迁 `MiddlewareContributor(scope=AgentScope.SUBAGENT)`。
- 退休：PATCH-013（`manager.py`）、PATCH-032（`readability.py`，复跑 `test_readability.py`）、PATCH-049（配合 `config.intranet.yaml` 的 `tool_freq_overrides.bash`）、PATCH-003（文档行裁决）；随上游 #6935 **删除 `skill_tool_policy_middleware.py`** 并收窄 PATCH-048/055（Decision 7 选项 A）。
- 按上游 `knowledge_scope` 重构 PATCH-022/039（企业 RAGFlow 经 `knowledge_provider()` 注册承接脱敏+遥测）；PATCH-047 以 v2.2.0 树实测为准（不预覆盖上游 main 的 `sandbox/identity.py`）。
- 热点语义合并（44 个 harness 冲突 + 13 个暗冲突 harness 文件全量 Gate A）：`lead_agent/{agent,prompt}.py`（010/041/046/048/055）、`runs/{manager,worker}.py`（027，警惕 0045 事后快照替代论）、`subagents/executor.py`（028/040）、`sandbox/{local_sandbox,tools,search,providers}`（012/016-019/021/036/047/053，**同批集中合并**）、`summarization_middleware.py`/`models/factory.py`（051）、`token_usage_middleware.py`（050）、`journal.py`（026）、`openai_codex_provider.py`（025）。
- 验证：逐补丁聚焦测试 + `tests/contracts/test_agentplatform_extension_boundary.py` + `backend-blocking-io` + Gate A（每条保留补丁 + 147 暗冲突中 harness 13 文件逐文件 union 审计）。风险：**最高**（静默丢失面最大）。

## Wave 3：Gateway 控制面、Auth/RBAC 与 Channels

- 语义合并 `backend/app/gateway/{app,services,authz,auth/*,deps,*_middleware,routers/*}.py`（22 冲突 + 12 暗冲突）：保护 RBAC/部门、Issue #98 桌面登录错误码白名单、canonical run 准备链、`/api/resources`；`users.disabled` 认证拦截语义统一（接 Wave 1 差异记录）；`0035_login_throttle` vs 本地 `20261018_desktop_login` 对齐。
- `backend/app/channels/*`（7 冲突 + 4 暗冲突）：以上游新版为基底，票 61 五项逐条核对残差（预计 3–4 项已可退场），`test_channel_lifecycle_contracts.py` 兜底。
- `config.example.yaml`（`config_version` 47 → 63）与 `config.intranet.yaml`（Decision 8：Computer Use/云沙箱/外网 OAuth/MCP/示例扩展显式关闭，注释态落地）、Helm values 两处版本同步、`scripts/config-upgrade.sh` 核对。
- 验证：`tests/unit/gateway/`、渠道/authz/桌面登录/内网配置契约测试、`backend-standard`。风险：高（"tolerant wrapper" 陷阱——安全门禁只可被路由穿过，不可被绕过）。

## Wave 4：Frontend + item 61 收口 + 测试基建对齐

- `frontend/src` 102 冲突 + 55 暗冲突、`frontend/tests` 37 + 26：按 P1–P6 与四层 entry-parity 门禁；**死守 memory proxy 路径穿越修复**（上游仍无，报告 §4.4）；`github-stars` 继续 drop。
- item 61 能力中心双挂载收口（Decision 4 选项 A：`/api/resources` 唯一权威数据源，吸收上游 `skill-diagnostics`/`skill-export-dialog` 组件，移除 `SkillGallery`/`PluginGallery` 叠挂）；item 60 离线过滤统一策略点（Decision 5 选项 A）复核落地（Wave 0 已部分收敛：b64582f7c/11fba1784）。
- i18n 三件套合并；`pnpm-lock.yaml` 由合并后 manifest 重生成（严禁手拼）；Rstest/Vitest 双轨收口。
- Decision 3 测试布局收口：被移动的上游测试归位 `backend/tests/test_*.py`，更新 `scripts/test_inventory.py`、`docs/testing/test-migration-ledger.md`、`scripts/test_preflight.py` 相关 lane 选择。
- 验证：前端四层 entry-parity、`pnpm check`、`pnpm test`、Mock E2E（能力中心/斜杠技能/记忆代理穿越回归）。

## Wave 5：部署/脚本/文档、双防审计与落地

- `deploy/helm/`、`docker/`、`scripts/`（保留 WSL2 `ss` 端口清理与离线打包链路）、`.github/workflows/`（9 + 8 冲突、8 CI 文件）；`contracts/**` 9 个上游契约文件按族吸收（本地 waiver schema 保本地）。
- **Gate A 全量**（147 暗冲突 + 全部台账行）与 **Gate B 全量**（上游 2,838 文件区间逐项 present/adapted/dispositioned）；先删生成缓存再信门禁。
- 台账更新：`UPSTREAM_PATCH_LEDGER.md` 刷新 `upstream_baseline` → `58fc5bd5`、预算重估、全部 `current_verification` 复验；`check_upstream_patches.py --base <develop tip> --upstream-baseline <new>` 全量对账；extension-api scope 治理观察项处置（PATH_POLICY #3）。
- 本目录补齐 `DoD_CHECKLIST.md`、`PR_MATERIALS.md`；`--no-ff` 合入 develop（合并提交 = 轮次边界）；PR 交接口径：受保护高风险路径 Real E2E 选择报告、`pr-standard` 子 lane 摘要与 `TEST_LANE_DURATION`、离线内网包构建 + 容器冒烟、`check_documents.py`/`sync_agent_guidance.py --check`。
- 收尾：删集成分支/worktree（保留快照 tag）；下一轮基线指针 = `v2.2.0`（`58fc5bd5`）。

## 跨波纪律（每波适用）

1. 不改 develop、不推送，直到 Wave 5 落地授权；集成分支只经评审合并。
2. 每个「ours」必须引用依据；台账/指导文档 union-merge 后重数行数。
3. 编辑本目录文档时同步刷新 `docs/governance/document-policy.json` 指纹（同提交）。
4. 失败分桶记录（上游新行为需适配 / 基线预存在 / 顺序依赖 / 真损坏），不「修到绿为止」。
5. 范围纪律：待定项记录为待定项（本报告 §Wave 3 的 disabled 语义对齐即此类），不自行扩大。
