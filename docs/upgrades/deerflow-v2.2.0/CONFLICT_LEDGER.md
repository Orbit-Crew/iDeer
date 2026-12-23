# DeerFlow v2.2.0 conflict ledger（Wave 1-a：Phase 1 盘点 + probe 普查 + 暗冲突交集）

- 集成分支：`integration/upstream-v2.2.0`（worktree `/home/neowyh/orca/workspaces/iDeer/integration-upstream-v2.2.0`），基于 `fbd01dd59`（快照 tag `deerflow-v2.2.0`）
- 锁定目标：上游 tag `v2.2.0`（`58fc5bd5b8e6ea46538e9481ba06ca2a46e14e2a`）；基线 `345f08be00c8a9495079b732a39b46aa9af1584e`（`v2.1.0`）
- 盘点日期：2026-12-23。本文件当前是 **Phase 1 普查记录**：§1 本地全量差异归类、§2 上游改动面、§3 拓扑陷阱、§4 probe 冲突普查、§5 暗冲突交集、§6 本轮正面撞车与退休预告。逐路径处置表（合并期产出）将在 Wave 2–5 合并时追加，遵循 v2.1.0 轮 ledger 的片 A–E 体例。
- 全量逐文件归类数据：`LOCAL_INVENTORY.tsv`（4,376 行，status/类别/区域/路径）；暗冲突全清单：`DARK_CONFLICTS.txt`（389 行，CONFLICT/AUTO-MERGED 标记）。

## §1 本地全量差异盘点（`git diff 345f08be..deerflow-v2.2.0`，4,376 文件）

状态构成：**A 2,919 / M 690 / R 716 / D 51**。逐文件归类（类别 = 台账行 / 所有权区域 / 已吸收 / unmapped）结果：

| 类别 | 文件数 | 说明 |
| --- | ---: | --- |
| LEDGER（台账行覆盖） | 66 | 全部在 `backend/packages/harness/deerflow/`，1:1 映射结构化注册表，见下表 |
| ZONE（所有权区域覆盖） | 4,309 | 按 `PATH_POLICY.md` 区域表归类；分布见下 |
| 已吸收（前轮已合并且内容与上游一致） | 0 | 交集 389 文件中 develop-tip blob 与 `v2.2.0` 相同者为 0——v2.1.0 轮的吸收发生在基线之前，基线后本地差异不含「再吸收」文件 |
| **unmapped** | **1** | `contracts/skill_review/waiver_manifest.v1.schema.json`，处置见下 |

区域分布（本地侧）：

| 区域 | 文件数 |
| --- | ---: |
| backend-tests（测试布局区，Decision 3） | 1,213 |
| frontend（语义合并区） | 1,043 |
| resources（本地） | 760 |
| docs（本地） | 696 |
| app-control-plane（本地；gateway/auth 语义合并子区） | 294 |
| ops-delivery（scripts/docker/deploy，语义合并） | 115 |
| backend-other（backend/docs、backend/scripts 等，本地） | 73 |
| ci-governance（.github/.gitea，本地） | 35 |
| root-file（语义合并/本地） | 28 |
| agentplatform-extension（本地） | 16 |
| scratch-docs（.scratch，本地） | 13 |
| skills-public（上游落地带） | 7 |
| architecture-docs（本地） | 5 |
| agent-governance（.agent，本地） | 3 |
| extension-api（上游拥有，语义合并；见 PATH_POLICY #3 治理观察项） | 2 |
| pr-build / vendor / workflows（本地，FLAG 小族） | 2 / 2 / 2 |

### 1.1 harness 台账对账（本轮重点核对项：Wave 0 外移后 5 文件 + 预算 66 = 62 + 4）

对照命令（2026-10-05 锁定口径）：`git diff 345f08be00c8a9495079b732a39b46aa9af1584e..deerflow-v2.2.0 --name-only -- backend/packages/harness`

**实测 66 个差异文件，与结构化注册表 66 个唯一路径（`file_budget` = 62 代码 + 4 文档）100% 双向对齐：未映射 0、注册表有而差异集无 0。** 46 行台账（45 open + 1 closed `PATCH-006`；26 current + 20 historical 验证证据）。4 个文档文件为 `config/AGENTS.md`（PATCH-003）、`agents/AGENTS.md`（PATCH-053）、`agents/middlewares/AGENTS.md`（PATCH-054）、`skills/AGENTS.md`（PATCH-055）。

Wave 0 外移的 5 个文件在当前 harness 差异集中**全部清零**（查过）：

| Wave 0 外移文件 | 台账行 | 去向 | 当前状态 |
| --- | --- | --- | --- |
| `models/dify_app_provider.py` | PATCH-045 | `backend/app/agentplatform/models/`（6ae0666e4，PR #231） | harness 差异已清零 |
| `config/workflow_runtime_config.py` | PATCH-004 | 企业配置迁出 AppConfig（a2b99a27d，PR #234） | harness 差异已清零 |
| `config/app_config.py` | PATCH-004/023 | 同上（`KnowledgeConfig`/`WorkflowRuntimeConfig` 退出） | harness 差异已清零 |
| `community/ragflow/client.py` | PATCH-001 | 写管理端点外移 `backend/app/agentplatform/knowledge/ragflow_admin_client.py`（8c8558a50，PR #233）+ 检索兼容恢复（51d78d5d0） | harness 差异已清零 |
| `backend/packages/harness/pyproject.toml` | PATCH-037 | 离线文档转换依赖迁宿主 manifest（f1d7ba017，PR #235） | harness 差异已清零 |

仍带差异、本轮（Wave 1/2）待退休/重构的关键行：`persistence/scheduled_tasks/sql.py`（PATCH-044，Wave 1 退休）、`agents/middlewares/loop_detection_middleware.py`（PATCH-049，Wave 2 退休）、`runtime/runs/manager.py`（PATCH-013/027，Wave 2 退 013）、`utils/readability.py`（PATCH-032，Wave 2 退休）、`agents/middlewares/skill_tool_policy_middleware.py` 相关面（PATCH-048/055，Decision 7 随上游 #6935 删除）。

66 文件映射表（路径省略 `backend/packages/harness/deerflow/` 前缀）：

| 文件（harness/deerflow/ 前缀省略） | 状态 | PATCH 行 |
| --- | --- | --- |
| `agents/AGENTS.md` | M | PATCH-053 |
| `agents/lead_agent/agent.py` | M | PATCH-010, PATCH-041, PATCH-048 |
| `agents/lead_agent/prompt.py` | M | PATCH-010, PATCH-046, PATCH-048, PATCH-055 |
| `agents/middlewares/AGENTS.md` | M | PATCH-054 |
| `agents/middlewares/input_sanitization_middleware.py` | M | PATCH-030 |
| `agents/middlewares/loop_detection_middleware.py` | M | PATCH-049 |
| `agents/middlewares/read_before_write_middleware.py` | M | PATCH-053 |
| `agents/middlewares/skill_activation_middleware.py` | M | PATCH-048, PATCH-055 |
| `agents/middlewares/skill_tool_policy_middleware.py` | M | PATCH-048, PATCH-055 |
| `agents/middlewares/summarization_middleware.py` | M | PATCH-051 |
| `agents/middlewares/token_usage_middleware.py` | M | PATCH-050 |
| `agents/middlewares/tool_error_handling_middleware.py` | M | PATCH-020 |
| `agents/middlewares/tool_receipt_middleware.py` | M | PATCH-005 |
| `agents/thread_state.py` | M | PATCH-053 |
| `client.py` | M | PATCH-030 |
| `community/aio_sandbox/aio_sandbox.py` | M | PATCH-053 |
| `community/aio_sandbox/aio_sandbox_provider.py` | M | PATCH-021, PATCH-047 |
| `community/ragflow/tools.py` | M | PATCH-022 |
| `config/AGENTS.md` | M | PATCH-003 |
| `config/summarization_config.py` | M | PATCH-051 |
| `extensions/__init__.py` | M | PATCH-024, PATCH-038 |
| `extensions/gateway.py` | M | PATCH-030 |
| `extensions/notify.py` | M | PATCH-002 |
| `extensions/ordering.py` | M | PATCH-033 |
| `extensions/registry.py` | M | PATCH-024, PATCH-038 |
| `models/factory.py` | M | PATCH-051 |
| `models/openai_codex_provider.py` | M | PATCH-025 |
| `persistence/bootstrap.py` | M | PATCH-006 |
| `persistence/engine.py` | M | PATCH-011 |
| `persistence/migrations/_chain_meta.py` | A | PATCH-015 |
| `persistence/migrations/alembic.ini` | M | PATCH-015 |
| `persistence/migrations/env.py` | M | PATCH-006 |
| `persistence/migrations/versions/0001_baseline.py` | M | PATCH-014 |
| `persistence/migrations/versions/20260908_unify_migration_chains.py` | A | PATCH-015 |
| `persistence/migrations/versions/20261001_rejoin_upstream_line.py` | A | PATCH-015 |
| `persistence/models/__init__.py` | M | PATCH-031 |
| `persistence/models/legacy_tables.py` | A | PATCH-031 |
| `persistence/models/workflow_v2.py` | A | PATCH-009 |
| `persistence/scheduled_tasks/sql.py` | M | PATCH-044 |
| `runtime/context_compaction.py` | M | PATCH-053 |
| `runtime/journal.py` | M | PATCH-026 |
| `runtime/runs/manager.py` | M | PATCH-013, PATCH-027 |
| `runtime/runs/worker.py` | M | PATCH-027 |
| `sandbox/encoding.py` | A | PATCH-018 |
| `sandbox/identity.py` | M | PATCH-047 |
| `sandbox/local/local_sandbox.py` | M | PATCH-016 |
| `sandbox/local/local_sandbox_provider.py` | M | PATCH-012, PATCH-047 |
| `sandbox/middleware.py` | M | PATCH-047 |
| `sandbox/search.py` | M | PATCH-019 |
| `sandbox/tools.py` | M | PATCH-017, PATCH-047 |
| `skills/AGENTS.md` | M | PATCH-055 |
| `skills/frontmatter.py` | M | PATCH-030 |
| `skills/projection.py` | M | PATCH-030, PATCH-055 |
| `skills/slash.py` | M | PATCH-048, PATCH-055 |
| `skills/storage/skill_storage.py` | M | PATCH-055 |
| `subagents/batch_service.py` | M | PATCH-052 |
| `subagents/builtins/bash_agent.py` | M | PATCH-053 |
| `subagents/builtins/general_purpose.py` | M | PATCH-053 |
| `subagents/executor.py` | M | PATCH-028, PATCH-040 |
| `subagents/registry.py` | M | PATCH-029 |
| `tools/builtins/task_tool.py` | M | PATCH-005 |
| `tools/builtins/update_agent_tool.py` | M | PATCH-034 |
| `tools/tools.py` | M | PATCH-039 |
| `uploads/code_analysis.py` | A | PATCH-008 |
| `uploads/code_evidence.py` | A | PATCH-007 |
| `utils/readability.py` | M | PATCH-032 |

### 1.2 unmapped 清单（1 项）与处置

| 文件 | 状态 | 本地改动 | 上游态度 | 处置建议 |
| --- | --- | --- | --- | --- |
| `contracts/skill_review/waiver_manifest.v1.schema.json` | M | package pattern `^skills/public/` → `^resources/skills/`（cc3e5b674「point skill review and tests at resources tree」，技能树迁移配套） | `345f08be..v2.2.0` 未触碰该文件（上游沉默） | **保本地**；归入 PATH_POLICY #15 `contracts/**` 混合族（本地 skill_review waiver 子区）。零合并冲突风险（单侧修改，git 自动取本地）。待 Wave 5 台账巡检确认是否需要在注册表补一行或维持区域归属。 |

## §2 上游改动面（`git diff 345f08be..v2.2.0`，2,838 文件 / 1,239 commits）

上游区域分布（按 rename 后路径）：

| 上游区域 | 文件数 | 本轮落位波次 |
| --- | ---: | --- |
| backend/tests | 1,048 | Wave 1（persistence 相关）/ Wave 4（布局收口，Decision 3） |
| harness/deerflow | 582 | Wave 2（核心）；Wave 1（persistence/scheduled_tasks、migrations） |
| frontend/src | 396 | Wave 4 |
| frontend/tests | 297 | Wave 4 |
| examples | 109 | 代码吸收、配置关闭（Decision 8） |
| backend/other（docs/scripts/extension_test_fixtures 等） | 88 | Wave 1/5 |
| backend/app/gateway | 79 | Wave 3 |
| scripts | 33 | Wave 5 |
| backend/app/channels | 32 | Wave 3 |
| frontend/other | 29 | Wave 4 |
| skills | 26 | Wave 4/5 |
| deploy+docker | 24 | Wave 5 |
| root tests | 20 | Wave 4 |
| docs | 19 | Wave 5 |
| root/other（config.example.yaml、Makefile、.env.example 等） | 17 | Wave 3（config）/ Wave 5 |
| .github | 13 | Wave 5 |
| extension-api | 12 | Wave 2（契约升级） |
| contracts | 9 | Wave 1/3（按契约族） |
| backend/app/other | 4 | Wave 3 |
| harness/meta（pyproject.toml） | 1 | Wave 2（本地已清零，直接收上游） |

版本指标（评估报告 §2.1，查过口径）：上游 migrations `0026..0048`（23 个，本轮逐一核对存在）、`config_version` 45/47 → 63、extension-api 0.2.1 → 0.2.x。上游区间意图摘要见 `HISTORY_BRIEF.md` §3（源自评估报告 §2.2 与 v2.2.0 CHANGELOG）。

## §3 拓扑陷阱：merge-base 是 `769589e8`（v2.1.0-rc0），不是 `v2.1.0`

`v2.1.0`（`345f08be`）打在上游独立发布分支上，**不是 `v2.2.0` 的祖先**。`git merge-base deerflow-v2.2.0 v2.2.0` = `769589e8daee14c2587a634b6b43bd96471a41a1`（`v2.1.0-rc0`，早 10 个提交）。直接 `git merge v2.2.0` 时 Git 以 rc0 为基线，发布分支上 `rc0..v2.1.0` 的 10 个提交会以「双侧重复修改」形态产生假冲突（评估报告估算 48~54 个；报告口径 325 真冲突 → 自然基线约 373）。

`769589e8..345f08be` 的 10 个提交（查过）：

| SHA | 内容 | 合并核对要点 |
| --- | --- | --- |
| `345f08be0` | chroe(doc): release 2.1.0 版本号 | 文档，随文档合并处理 |
| `209a58237` / `9f2a8ec6e` / `16f148b9f` | CHANGELOG(.zh) 2.1.0 更新 | 文档；本轮 CHANGELOG 以 v2.2.0 为准 |
| `e88afc217` | docs(extensions v0.2.1)：十页扩展开发手册（#5769） | 文档吸收 |
| `7b4b1181d` | chore(ci)：workflow 检查 `*-dev` 分支（#5765） | CI；Wave 5 核对 |
| `d818a0832` | docs(subagents)：子代理文档重构为十一章手册（#5761） | 文档吸收 |
| `db93a5259` | fix(frontend)：侧边栏保留 project thread kebab（#5682） | **代码**：Wave 4 前端核对是否已被 v2.2.0 以不同 SHA 合入 |
| `26437b61d` | fix(threads)：线程删除安全清理持久记录（#5535） | **代码**：Wave 1/3 核对 persistence/gateway 线程删除路径 |
| `a2f727172` | fix(persistence)：修复 0023 插入跳过的 run-change 时钟 schema（#5517，即 `0025_repair_run_change_seq`） | **迁移**：Wave 1 必须确认 `0025` 在统一链合流后仍为单头且语义保留 |

**处理办法**（不改变自然 merge 口径）：直接以 `git merge v2.2.0` 为工作合并，不做 rebase/换基；上表 3 个代码类提交（#5682/#5535/#5517）在对应波次用「上游意图核对」清单逐项确认其变更已以不同 SHA 存在于 v2.2.0（评估报告 §2.1 拓扑说明：这 10 个提交已被上游以不同 SHA 合入 main/v2.2.0 线）；文档类提交随文档吸收。假冲突在冲突普查中按「rc0 假冲突」桶记录，不单独裁决。

## §4 Probe 冲突普查（378 个 unmerged paths，自然基线 `769589e8`）

方法：`scratch/probe-v220` 分支（基于 `deerflow-v2.2.0`）→ `git merge --no-commit --no-ff v2.2.0` → `git diff --name-only --diff-filter=U` 计数 → `git merge --abort`。合并状态已清除，集成分支未受污染。普查是工作计划与规模估计，不是裁决预览。

| 区域 | 冲突数 | 落位波次 |
| --- | ---: | --- |
| frontend/src | 102 | Wave 4 |
| backend/tests | 91 | Wave 1（persistence 子集）/ Wave 4（其余） |
| harness/deerflow | 44 | Wave 1（persistence/migrations/scheduled_tasks）/ Wave 2（其余） |
| frontend/tests | 37 | Wave 4 |
| backend/other（docs/scripts/lock 等） | 23 | Wave 1/5 |
| backend/app/gateway | 22 | Wave 3 |
| root/other | 15 | Wave 3（config）/ Wave 5 |
| deploy+docker | 9 | Wave 5 |
| scripts | 9 | Wave 5 |
| .github | 8 | Wave 5 |
| backend/app/channels | 7 | Wave 3 |
| skills | 5 | Wave 4/5 |
| frontend/other | 4 | Wave 4 |
| backend/app/other | 1 | Wave 3 |
| docs | 1 | Wave 5 |
| **合计** | **378** | — |

与评估报告预测（自然基线约 373 = 325 + 48~54）吻合；差异来自 2026-12-22 之后 develop 的新提交（Wave 0 外移触碰了上游同样修改的文件，如 `config/app_config.py` 族、ragflow client 族）。

## §5 暗冲突交集（`comm -12`，双侧都改 = 389 文件）

口径：`comm -12 <(git diff 345f08be..deerflow-v2.2.0 --name-only | sort) <(git diff 345f08be..v2.2.0 --name-only | sort)`。389 = **242 个显式冲突**（同时出现在 §4 普查）+ **147 个 git 自动合并的静默文件**。静默文件是最大的静默丢失面（上一轮实测 76 个），**每一个都必须走 Gate A 并集审计**（本地逻辑还在，或按记录决策移除；上游更新已吸收）。交集内 develop-tip 内容与 v2.2.0 完全一致的文件为 **0**——没有任何文件可以免审计「自动吸收」。

147 个自动合并文件区域分布：frontend/src 55、frontend/tests 26、harness/deerflow 13、backend/other 12、backend/app/gateway 12、backend/tests 5、scripts 5、.github 4、backend/app/channels 4、frontend/other 3、skills 3、deploy+docker 2、docs 2、root/other 1。

**Gate A 并集审计对象全清单（147，AUTO-MERGED）**：

```text
CONFLICT	.env.example
AUTO-MERGED	.github/copilot-instructions.md
AUTO-MERGED	.github/labels.yml
AUTO-MERGED	.github/skill-review-waivers.v1.json
CONFLICT	.github/workflows/backend-unit-tests.yml
CONFLICT	.github/workflows/chart.yaml
CONFLICT	.github/workflows/container.yaml
CONFLICT	.github/workflows/e2e-tests.yml
CONFLICT	.github/workflows/lint-check.yml
CONFLICT	.github/workflows/skill-review-ci.yml
AUTO-MERGED	.github/workflows/verify-versions.yml
AUTO-MERGED	.gitignore
CONFLICT	AGENTS.md
CONFLICT	CONTRIBUTING.md
CONFLICT	Makefile
CONFLICT	README.md
CONFLICT	README_fr.md
CONFLICT	README_ja.md
CONFLICT	README_ru.md
CONFLICT	README_zh.md
CONFLICT	backend/.test_durations
CONFLICT	backend/AGENTS.md
CONFLICT	backend/Dockerfile
CONFLICT	backend/Makefile
AUTO-MERGED	backend/README.md
CONFLICT	backend/app/channels/AGENTS.md
CONFLICT	backend/app/channels/dingtalk.py
CONFLICT	backend/app/channels/discord.py
CONFLICT	backend/app/channels/feishu.py
AUTO-MERGED	backend/app/channels/manager.py
AUTO-MERGED	backend/app/channels/service.py
CONFLICT	backend/app/channels/slack.py
CONFLICT	backend/app/channels/store.py
AUTO-MERGED	backend/app/channels/telegram.py
CONFLICT	backend/app/channels/wechat.py
AUTO-MERGED	backend/app/channels/wecom.py
CONFLICT	backend/app/gateway/AGENTS.md
CONFLICT	backend/app/gateway/app.py
CONFLICT	backend/app/gateway/auth/config.py
AUTO-MERGED	backend/app/gateway/auth/errors.py
CONFLICT	backend/app/gateway/auth/local_provider.py
CONFLICT	backend/app/gateway/auth/models.py
AUTO-MERGED	backend/app/gateway/auth/oidc.py
AUTO-MERGED	backend/app/gateway/auth/pat.py
CONFLICT	backend/app/gateway/auth/repositories/sqlite.py
AUTO-MERGED	backend/app/gateway/auth/user_provisioning.py
CONFLICT	backend/app/gateway/auth_middleware.py
CONFLICT	backend/app/gateway/authz.py
CONFLICT	backend/app/gateway/csrf_middleware.py
CONFLICT	backend/app/gateway/deps.py
AUTO-MERGED	backend/app/gateway/github/run_policy.py
CONFLICT	backend/app/gateway/internal_auth.py
AUTO-MERGED	backend/app/gateway/routers/agents.py
CONFLICT	backend/app/gateway/routers/auth.py
AUTO-MERGED	backend/app/gateway/routers/browser.py
AUTO-MERGED	backend/app/gateway/routers/channels.py
AUTO-MERGED	backend/app/gateway/routers/console.py
AUTO-MERGED	backend/app/gateway/routers/features.py
CONFLICT	backend/app/gateway/routers/memory.py
CONFLICT	backend/app/gateway/routers/models.py
AUTO-MERGED	backend/app/gateway/routers/runs.py
CONFLICT	backend/app/gateway/routers/skills.py
AUTO-MERGED	backend/app/gateway/routers/subagents.py
CONFLICT	backend/app/gateway/routers/suggestions.py
CONFLICT	backend/app/gateway/routers/thread_runs.py
CONFLICT	backend/app/gateway/routers/threads.py
CONFLICT	backend/app/gateway/routers/uploads.py
CONFLICT	backend/app/gateway/services.py
CONFLICT	backend/app/gateway/upload_ingestion.py
CONFLICT	backend/app/gateway/utils.py
CONFLICT	backend/app/mcp_tasks/service.py
AUTO-MERGED	backend/debug.py
CONFLICT	backend/docs/API.md
CONFLICT	backend/docs/APPLE_CONTAINER.md
CONFLICT	backend/docs/ARCHITECTURE.md
CONFLICT	backend/docs/AUTH_DESIGN.md
CONFLICT	backend/docs/CONFIGURATION.md
AUTO-MERGED	backend/docs/FILE_UPLOAD.md
CONFLICT	backend/docs/GUARDRAILS.md
CONFLICT	backend/docs/IM_CHANNEL_CONNECTIONS.md
CONFLICT	backend/docs/MCP_SERVER.md
AUTO-MERGED	backend/docs/MEMORY_SETTINGS_REVIEW.md
CONFLICT	backend/docs/PATH_EXAMPLES.md
CONFLICT	backend/docs/README.md
AUTO-MERGED	backend/docs/RUN_EVENT_STREAM.md
CONFLICT	backend/docs/SETUP.md
AUTO-MERGED	backend/docs/SSO.md
CONFLICT	backend/docs/STREAMING.md
AUTO-MERGED	backend/docs/TUI.md
AUTO-MERGED	backend/docs/checkpoint-retention-contract.md
CONFLICT	backend/docs/plan_mode_usage.md
CONFLICT	backend/docs/summarization.md
AUTO-MERGED	backend/packages/extension-api/deerflow_extension_api/__init__.py
AUTO-MERGED	backend/packages/extension-api/deerflow_extension_api/contracts.py
CONFLICT	backend/packages/harness/deerflow/agents/AGENTS.md
CONFLICT	backend/packages/harness/deerflow/agents/lead_agent/agent.py
CONFLICT	backend/packages/harness/deerflow/agents/lead_agent/prompt.py
CONFLICT	backend/packages/harness/deerflow/agents/middlewares/AGENTS.md
AUTO-MERGED	backend/packages/harness/deerflow/agents/middlewares/input_sanitization_middleware.py
CONFLICT	backend/packages/harness/deerflow/agents/middlewares/loop_detection_middleware.py
CONFLICT	backend/packages/harness/deerflow/agents/middlewares/read_before_write_middleware.py
CONFLICT	backend/packages/harness/deerflow/agents/middlewares/skill_activation_middleware.py
CONFLICT	backend/packages/harness/deerflow/agents/middlewares/skill_tool_policy_middleware.py
AUTO-MERGED	backend/packages/harness/deerflow/agents/middlewares/summarization_middleware.py
CONFLICT	backend/packages/harness/deerflow/agents/middlewares/token_usage_middleware.py
CONFLICT	backend/packages/harness/deerflow/agents/middlewares/tool_error_handling_middleware.py
CONFLICT	backend/packages/harness/deerflow/agents/thread_state.py
CONFLICT	backend/packages/harness/deerflow/client.py
CONFLICT	backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox.py
CONFLICT	backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py
CONFLICT	backend/packages/harness/deerflow/community/ragflow/tools.py
CONFLICT	backend/packages/harness/deerflow/config/AGENTS.md
AUTO-MERGED	backend/packages/harness/deerflow/config/summarization_config.py
AUTO-MERGED	backend/packages/harness/deerflow/extensions/gateway.py
CONFLICT	backend/packages/harness/deerflow/extensions/notify.py
CONFLICT	backend/packages/harness/deerflow/extensions/ordering.py
CONFLICT	backend/packages/harness/deerflow/extensions/registry.py
CONFLICT	backend/packages/harness/deerflow/models/factory.py
CONFLICT	backend/packages/harness/deerflow/models/openai_codex_provider.py
AUTO-MERGED	backend/packages/harness/deerflow/persistence/bootstrap.py
AUTO-MERGED	backend/packages/harness/deerflow/persistence/engine.py
CONFLICT	backend/packages/harness/deerflow/persistence/models/__init__.py
CONFLICT	backend/packages/harness/deerflow/persistence/scheduled_tasks/sql.py
AUTO-MERGED	backend/packages/harness/deerflow/runtime/context_compaction.py
CONFLICT	backend/packages/harness/deerflow/runtime/journal.py
CONFLICT	backend/packages/harness/deerflow/runtime/runs/manager.py
CONFLICT	backend/packages/harness/deerflow/runtime/runs/worker.py
CONFLICT	backend/packages/harness/deerflow/sandbox/local/local_sandbox.py
CONFLICT	backend/packages/harness/deerflow/sandbox/local/local_sandbox_provider.py
AUTO-MERGED	backend/packages/harness/deerflow/sandbox/middleware.py
CONFLICT	backend/packages/harness/deerflow/sandbox/search.py
CONFLICT	backend/packages/harness/deerflow/sandbox/tools.py
CONFLICT	backend/packages/harness/deerflow/skills/AGENTS.md
AUTO-MERGED	backend/packages/harness/deerflow/skills/frontmatter.py
CONFLICT	backend/packages/harness/deerflow/skills/projection.py
AUTO-MERGED	backend/packages/harness/deerflow/skills/slash.py
CONFLICT	backend/packages/harness/deerflow/skills/storage/skill_storage.py
AUTO-MERGED	backend/packages/harness/deerflow/subagents/batch_service.py
CONFLICT	backend/packages/harness/deerflow/subagents/executor.py
AUTO-MERGED	backend/packages/harness/deerflow/subagents/registry.py
CONFLICT	backend/packages/harness/deerflow/tools/builtins/task_tool.py
CONFLICT	backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py
AUTO-MERGED	backend/packages/harness/deerflow/tools/tools.py
CONFLICT	backend/packages/harness/deerflow/utils/readability.py
CONFLICT	backend/pyproject.toml
AUTO-MERGED	backend/scripts/benchmark/context_snapshot/README.md
AUTO-MERGED	backend/scripts/benchmark/skill_export.py
CONFLICT	backend/scripts/migrate_user_isolation.py
CONFLICT	backend/tests/AGENTS.md
CONFLICT	backend/tests/_router_auth_helpers.py
CONFLICT	backend/tests/blocking_io/test_channel_runtime_config_store.py
AUTO-MERGED	backend/tests/blocking_io/test_dynamic_context_middleware.py
AUTO-MERGED	backend/tests/blocking_io/test_skills_update_router.py
AUTO-MERGED	backend/tests/blocking_io/test_tool_assembly_offloop.py
AUTO-MERGED	backend/tests/blocking_io/test_uploads_router.py
AUTO-MERGED	backend/tests/fixtures/replay/write_read_file.ultra.events.json
CONFLICT	backend/tests/test_discord_channel.py
CONFLICT	backend/tests/test_extension_route_principal.py
CONFLICT	backend/tests/test_infoquest_client.py
CONFLICT	backend/tests/test_skills_bundled.py
CONFLICT	backend/tests/test_token_usage_middleware.py
CONFLICT	backend/tests/test_vllm_provider.py
CONFLICT	backend/tests/test_wechat_channel.py
CONFLICT	backend/uv.lock
CONFLICT	config.example.yaml
CONFLICT	deploy/helm/deer-flow/README.md
AUTO-MERGED	deploy/helm/deer-flow/templates/configmap-nginx.yaml
CONFLICT	deploy/helm/deer-flow/values.yaml
CONFLICT	docker/dev-entrypoint.sh
AUTO-MERGED	docker/docker-compose-dev.yaml
CONFLICT	docker/docker-compose.yaml
CONFLICT	docker/nginx/nginx.conf
CONFLICT	docker/nginx/nginx.local.conf
CONFLICT	docker/provisioner/README.md
CONFLICT	docker/provisioner/app.py
CONFLICT	docs/ARCHITECTURE.md
AUTO-MERGED	docs/plans/2026-07-10-pluggable-authorization-implementation-notes.md
AUTO-MERGED	docs/task-continuity.md
AUTO-MERGED	frontend/.gitignore
CONFLICT	frontend/AGENTS.md
AUTO-MERGED	frontend/README.md
CONFLICT	frontend/package.json
CONFLICT	frontend/pnpm-lock.yaml
AUTO-MERGED	frontend/public/demo/threads/c02bb4d5-4202-490e-ae8f-ff4864fc0d2e/thread.json
CONFLICT	frontend/rstest.config.ts
CONFLICT	frontend/src/AGENTS.md
AUTO-MERGED	frontend/src/app/(auth)/layout.tsx
CONFLICT	frontend/src/app/(auth)/login/page.tsx
CONFLICT	frontend/src/app/(auth)/setup/page.tsx
CONFLICT	frontend/src/app/[lang]/docs/layout.tsx
CONFLICT	frontend/src/app/api/memory/[...path]/route.ts
AUTO-MERGED	frontend/src/app/api/memory/route.ts
AUTO-MERGED	frontend/src/app/artifacts/view/page.tsx
AUTO-MERGED	frontend/src/app/layout.tsx
AUTO-MERGED	frontend/src/app/mock/api/integrations/lark/auth/complete/route.ts
AUTO-MERGED	frontend/src/app/mock/api/integrations/lark/config/complete/route.ts
AUTO-MERGED	frontend/src/app/mock/api/integrations/lark/config/credentials/route.ts
AUTO-MERGED	frontend/src/app/mock/api/integrations/lark/install/route.ts
AUTO-MERGED	frontend/src/app/mock/api/integrations/lark/status/route.ts
CONFLICT	frontend/src/app/workspace/agents/[agent_name]/chats/[thread_id]/page.tsx
CONFLICT	frontend/src/app/workspace/agents/new/page.tsx
CONFLICT	frontend/src/app/workspace/chats/page.tsx
CONFLICT	frontend/src/app/workspace/scheduled-tasks/page.tsx
CONFLICT	frontend/src/components/ai-elements/checkpoint.tsx
CONFLICT	frontend/src/components/ai-elements/context.tsx
AUTO-MERGED	frontend/src/components/ai-elements/prompt-input.tsx
CONFLICT	frontend/src/components/ai-elements/sources.tsx
AUTO-MERGED	frontend/src/components/ai-elements/web-preview.tsx
CONFLICT	frontend/src/components/landing/header.tsx
CONFLICT	frontend/src/components/landing/mobile-nav.tsx
CONFLICT	frontend/src/components/workspace/agents/agent-card.tsx
CONFLICT	frontend/src/components/workspace/agents/agent-gallery.tsx
CONFLICT	frontend/src/components/workspace/agents/agent-settings-dialog.tsx
CONFLICT	frontend/src/components/workspace/artifacts/artifact-file-detail.tsx
AUTO-MERGED	frontend/src/components/workspace/artifacts/artifact-file-preview.tsx
AUTO-MERGED	frontend/src/components/workspace/artifacts/artifact-table-preview.tsx
AUTO-MERGED	frontend/src/components/workspace/artifacts/artifact-viewer.tsx
CONFLICT	frontend/src/components/workspace/artifacts/context.tsx
AUTO-MERGED	frontend/src/components/workspace/browser-view/browser-view-panel.tsx
CONFLICT	frontend/src/components/workspace/capabilities/capability-center.tsx
CONFLICT	frontend/src/components/workspace/capabilities/mcp-plugin-manager.tsx
CONFLICT	frontend/src/components/workspace/capabilities/plugin-gallery.tsx
AUTO-MERGED	frontend/src/components/workspace/capabilities/skill-export-dialog.tsx
CONFLICT	frontend/src/components/workspace/capabilities/skill-gallery.tsx
CONFLICT	frontend/src/components/workspace/channels/channel-runtime-config-dialog.tsx
CONFLICT	frontend/src/components/workspace/channels/workspace-channels-list.tsx
AUTO-MERGED	frontend/src/components/workspace/chats/chat-box.tsx
CONFLICT	frontend/src/components/workspace/chats/chat-page.tsx
CONFLICT	frontend/src/components/workspace/citations/citation-link.tsx
AUTO-MERGED	frontend/src/components/workspace/citations/citation-sources-panel.tsx
AUTO-MERGED	frontend/src/components/workspace/conversation-references/conversation-reference-picker.tsx
CONFLICT	frontend/src/components/workspace/export-trigger.tsx
AUTO-MERGED	frontend/src/components/workspace/gateway-offline-banner.tsx
CONFLICT	frontend/src/components/workspace/goal-status.tsx
CONFLICT	frontend/src/components/workspace/input-box-helpers.ts
CONFLICT	frontend/src/components/workspace/input-box.tsx
CONFLICT	frontend/src/components/workspace/messages/human-input-card.tsx
CONFLICT	frontend/src/components/workspace/messages/markdown-link.tsx
AUTO-MERGED	frontend/src/components/workspace/messages/message-group.tsx
CONFLICT	frontend/src/components/workspace/messages/message-list-item.tsx
CONFLICT	frontend/src/components/workspace/messages/message-list.tsx
CONFLICT	frontend/src/components/workspace/messages/run-duration.tsx
CONFLICT	frontend/src/components/workspace/messages/subtask-card.tsx
AUTO-MERGED	frontend/src/components/workspace/messages/tool-call-details.tsx
AUTO-MERGED	frontend/src/components/workspace/messages/virtual-message-list.tsx
CONFLICT	frontend/src/components/workspace/projects/project-documents-section.tsx
CONFLICT	frontend/src/components/workspace/recent-chat-list.tsx
CONFLICT	frontend/src/components/workspace/scheduled-task-schedule-input.tsx
CONFLICT	frontend/src/components/workspace/settings/channels-settings-page.tsx
AUTO-MERGED	frontend/src/components/workspace/settings/memory-settings-page.tsx
AUTO-MERGED	frontend/src/components/workspace/settings/notification-settings-page.tsx
CONFLICT	frontend/src/components/workspace/settings/settings-dialog.tsx
CONFLICT	frontend/src/components/workspace/sidecar/sidecar-panel.tsx
AUTO-MERGED	frontend/src/components/workspace/slash-skill-chip.tsx
AUTO-MERGED	frontend/src/components/workspace/thread-channel-source.tsx
AUTO-MERGED	frontend/src/components/workspace/thread-delete-dialog.tsx
CONFLICT	frontend/src/components/workspace/thread-scheduled-tasks-link.tsx
AUTO-MERGED	frontend/src/components/workspace/thread-subagent-batches.tsx
CONFLICT	frontend/src/components/workspace/workspace-container.tsx
AUTO-MERGED	frontend/src/components/workspace/workspace-header.tsx
AUTO-MERGED	frontend/src/components/workspace/workspace-nav-menu.tsx
AUTO-MERGED	frontend/src/components/workspace/workspace-settings-deep-link.tsx
CONFLICT	frontend/src/components/workspace/workspace-sidebar.tsx
AUTO-MERGED	frontend/src/content/en/application/agents-and-threads.mdx
AUTO-MERGED	frontend/src/content/en/harness/middlewares.mdx
CONFLICT	frontend/src/content/en/harness/subagents/limits.mdx
AUTO-MERGED	frontend/src/content/zh/application/agents-and-threads.mdx
CONFLICT	frontend/src/content/zh/harness/middlewares.mdx
CONFLICT	frontend/src/content/zh/harness/subagents/limits.mdx
CONFLICT	frontend/src/core/agents/api.ts
AUTO-MERGED	frontend/src/core/agents/hooks.ts
AUTO-MERGED	frontend/src/core/agents/types.ts
AUTO-MERGED	frontend/src/core/api/api-client.ts
CONFLICT	frontend/src/core/api/errors.ts
CONFLICT	frontend/src/core/api/fetcher.ts
AUTO-MERGED	frontend/src/core/api/static-response.ts
AUTO-MERGED	frontend/src/core/artifacts/preview.ts
AUTO-MERGED	frontend/src/core/artifacts/utils.ts
CONFLICT	frontend/src/core/auth/AuthProvider.tsx
AUTO-MERGED	frontend/src/core/auth/auth-disabled-user.ts
AUTO-MERGED	frontend/src/core/auth/server.ts
AUTO-MERGED	frontend/src/core/auth/static-user.ts
CONFLICT	frontend/src/core/auth/types.ts
CONFLICT	frontend/src/core/channels/provider-state.ts
CONFLICT	frontend/src/core/features/api.ts
CONFLICT	frontend/src/core/features/hooks.ts
AUTO-MERGED	frontend/src/core/i18n/context.tsx
CONFLICT	frontend/src/core/i18n/locales/en-US.ts
CONFLICT	frontend/src/core/i18n/locales/types.ts
CONFLICT	frontend/src/core/i18n/locales/zh-CN.ts
CONFLICT	frontend/src/core/integrations/lark/index.ts
CONFLICT	frontend/src/core/mcp/hooks.ts
AUTO-MERGED	frontend/src/core/mcp/types.ts
CONFLICT	frontend/src/core/memory/api.ts
CONFLICT	frontend/src/core/memory/types.ts
CONFLICT	frontend/src/core/messages/usage-model.ts
AUTO-MERGED	frontend/src/core/messages/utils.ts
CONFLICT	frontend/src/core/scheduled-tasks/hooks.ts
AUTO-MERGED	frontend/src/core/settings/local.ts
AUTO-MERGED	frontend/src/core/settings/store.ts
CONFLICT	frontend/src/core/skills/api.ts
CONFLICT	frontend/src/core/skills/hooks.ts
AUTO-MERGED	frontend/src/core/skills/slash.ts
AUTO-MERGED	frontend/src/core/skills/type.ts
CONFLICT	frontend/src/core/threads/composer-draft.ts
CONFLICT	frontend/src/core/threads/hooks.ts
AUTO-MERGED	frontend/src/core/threads/utils.ts
AUTO-MERGED	frontend/src/core/uploads/api.ts
AUTO-MERGED	frontend/src/core/utils/files.tsx
AUTO-MERGED	frontend/src/styles/globals.css
CONFLICT	frontend/tests/e2e-real-backend/auth-disabled-contract.spec.ts
CONFLICT	frontend/tests/e2e/agent-chat.spec.ts
CONFLICT	frontend/tests/e2e/agent-settings-layout.spec.ts
AUTO-MERGED	frontend/tests/e2e/artifact-preview.spec.ts
AUTO-MERGED	frontend/tests/e2e/artifact-table-preview.spec.ts
CONFLICT	frontend/tests/e2e/capability-center.spec.ts
AUTO-MERGED	frontend/tests/e2e/channels.spec.ts
CONFLICT	frontend/tests/e2e/chat.spec.ts
CONFLICT	frontend/tests/e2e/integrations.spec.ts
CONFLICT	frontend/tests/e2e/mcp-settings.spec.ts
CONFLICT	frontend/tests/e2e/scheduled-tasks.spec.ts
AUTO-MERGED	frontend/tests/e2e/settings-model-sync.spec.ts
AUTO-MERGED	frontend/tests/e2e/settings-sync.spec.ts
CONFLICT	frontend/tests/e2e/sidebar.spec.ts
AUTO-MERGED	frontend/tests/e2e/sidecar-chat.spec.ts
CONFLICT	frontend/tests/e2e/thread-history.spec.ts
AUTO-MERGED	frontend/tests/e2e/thread-list-infinite-scroll.spec.ts
CONFLICT	frontend/tests/e2e/thread-ordering.spec.ts
CONFLICT	frontend/tests/e2e/utils/mock-api.ts
CONFLICT	frontend/tests/unit/components/workspace/agents/agent-display-name.dom.test.tsx
AUTO-MERGED	frontend/tests/unit/components/workspace/artifacts/artifact-file-detail.dom.test.tsx
AUTO-MERGED	frontend/tests/unit/components/workspace/artifacts/artifact-table-preview.dom.test.tsx
CONFLICT	frontend/tests/unit/components/workspace/capabilities/mcp-plugin-manager.dom.test.tsx
AUTO-MERGED	frontend/tests/unit/components/workspace/capabilities/skill-export-dialog.dom.test.tsx
AUTO-MERGED	frontend/tests/unit/components/workspace/citations/artifact-link.test.ts
AUTO-MERGED	frontend/tests/unit/components/workspace/conversation-reference-picker.dom.test.tsx
AUTO-MERGED	frontend/tests/unit/components/workspace/input-box-empty-skills.dom.test.tsx
CONFLICT	frontend/tests/unit/components/workspace/input-box-helpers.test.ts
CONFLICT	frontend/tests/unit/components/workspace/input-box-project-attachment.dom.test.tsx
CONFLICT	frontend/tests/unit/components/workspace/lazy-panels.test.ts
AUTO-MERGED	frontend/tests/unit/components/workspace/messages/markdown-link.test.ts
AUTO-MERGED	frontend/tests/unit/components/workspace/messages/message-group.test.ts
AUTO-MERGED	frontend/tests/unit/components/workspace/messages/tool-call-details.dom.test.tsx
AUTO-MERGED	frontend/tests/unit/components/workspace/projects/project-documents-section.dom.test.tsx
AUTO-MERGED	frontend/tests/unit/components/workspace/thread-subagent-batches.dom.test.tsx
CONFLICT	frontend/tests/unit/core/agents/api.test.ts
AUTO-MERGED	frontend/tests/unit/core/agents/features.test.ts
CONFLICT	frontend/tests/unit/core/api/api-client.test.ts
CONFLICT	frontend/tests/unit/core/api/errors.test.ts
CONFLICT	frontend/tests/unit/core/api/fetcher.test.ts
AUTO-MERGED	frontend/tests/unit/core/api/static-mode.test.ts
CONFLICT	frontend/tests/unit/core/artifacts/loader.test.ts
CONFLICT	frontend/tests/unit/core/artifacts/preview.test.ts
CONFLICT	frontend/tests/unit/core/artifacts/utils.test.ts
AUTO-MERGED	frontend/tests/unit/core/auth/server.test.ts
CONFLICT	frontend/tests/unit/core/i18n/translations.test.ts
CONFLICT	frontend/tests/unit/core/mcp/hooks.test.ts
AUTO-MERGED	frontend/tests/unit/core/messages/usage-model.test.ts
CONFLICT	frontend/tests/unit/core/messages/utils.test.ts
CONFLICT	frontend/tests/unit/core/models/api.test.ts
CONFLICT	frontend/tests/unit/core/skills/api.test.ts
AUTO-MERGED	frontend/tests/unit/core/skills/slash.test.ts
CONFLICT	frontend/tests/unit/core/tasks/subtask-result.test.ts
AUTO-MERGED	frontend/tests/unit/core/threads/incremental-stream-state.dom.test.tsx
AUTO-MERGED	frontend/tests/unit/core/threads/local-turn-order.dom.test.tsx
AUTO-MERGED	frontend/tests/unit/core/threads/stream-options.test.ts
CONFLICT	frontend/tests/unit/core/threads/utils.test.ts
CONFLICT	frontend/tests/unit/core/uploads/api.test.ts
CONFLICT	frontend/tests/unit/core/utils/files.test.ts
CONFLICT	frontend/tests/unit/core/utils/markdown.test.ts
CONFLICT	frontend/tests/unit/lib/ime.test.ts
CONFLICT	scripts/AGENTS.md
CONFLICT	scripts/cleanup-containers.sh
CONFLICT	scripts/config-upgrade.sh
AUTO-MERGED	scripts/configure.py
CONFLICT	scripts/deploy.sh
CONFLICT	scripts/detect_uv_extras.py
CONFLICT	scripts/docker.sh
CONFLICT	scripts/doctor.py
AUTO-MERGED	scripts/export_claude_code_oauth.py
CONFLICT	scripts/load_memory_sample.py
AUTO-MERGED	scripts/review_changed_public_skills.py
CONFLICT	scripts/serve.sh
AUTO-MERGED	scripts/setup_wizard.py
AUTO-MERGED	scripts/start-daemon.sh
AUTO-MERGED	skills/public/podcast-generation/SKILL.md
AUTO-MERGED	skills/public/skill-creator/scripts/improve_description.py
CONFLICT	skills/public/skill-creator/scripts/run_eval.py
AUTO-MERGED	skills/public/video-generation/SKILL.md
```

（完整 389 交集含 242 显式冲突标记版见 `DARK_CONFLICTS.txt`。）

## §6 本轮正面撞车与退休预告（供各 Wave 执行）

1. **上游已提供等价/超集，可退休**（评估报告 §3.1，待合并期复证）：PATCH-013（`manager.py` `create_or_reject` 原生 `run_id`）、PATCH-032（`readability.py` bs4 崩溃已修）、PATCH-044（`scheduled_tasks/sql.py` `list_by_user_and_thread` 原生 `ran_in_thread` 超集，**Wave 1 退休**）、PATCH-049（`loop_detection_middleware.py` #7588 警告文案覆盖核心诉求）、PATCH-003（`config/AGENTS.md` 文档行）。
2. **上游已删除文件**：`skill_tool_policy_middleware.py`（#6935）。本地 PATCH-048/055 仍引用该文件——Decision 7 选项 A：随上游删除，不复活已死中间件；Wave 2 执行，`PATCH-055` 行相应收窄。
3. **同名撞车**：上游 `main`（2.3.0-dev）新增 `sandbox/identity.py` + `SkillSandboxScope` 与本地 PATCH-047 同名同概念；本轮锚定 `v2.2.0` 尚不含该文件，Wave 2 处理 PATCH-047 时**不得**覆盖上游未来同名文件（以 v2.2.0 实测为准，见报告 Decision 1 缺点项）。
4. **迁移碰撞**：上游 `0039_user_disabled` 自带 `_has_column()` 守卫，与本地 `f3a2b1c4d5e6_add_disabled_column_and_indexes` 的 `users.disabled` 列可安全共存（报告已核实）；`0035_login_throttle` 与本地 `20261018_desktop_login` 需语义对齐（Wave 3）。
5. **渠道生命周期残差**（票 61 五项）：上游已大幅重构修复大部分，以上游新版为基底逐条核对残差，`test_channel_lifecycle_contracts.py` 兜底（Wave 3）。
6. **前端安全修复不可覆盖**：`frontend/src/app/api/memory/[...path]/route.ts` 路径穿越修复上游仍无（Wave 4 死守）；`github-stars` 外呼路由继续 drop。