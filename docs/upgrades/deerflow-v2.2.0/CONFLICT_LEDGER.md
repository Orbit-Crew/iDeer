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
## §7 Wave 1-b 执行记录（2026-12-23，合并进行中态，未提交）

合并状态：HEAD `bf29c3be9`（develop）× MERGE_HEAD `58fc5bd5b`（tag `v2.2.0`），`git merge --no-commit` 进行中；本节为 Wave 1（迁移 + 持久层合流 + 协调者追加的用户隔离迁移面）逐路径处置表，体例沿 v2.1.0 轮 §1。处置枚举：收上游 / 保本地 / 语义合并 / 机械合并 / 新增（本波）/ 归并他波（记录不处置）。

### 7.1 迁移链（`packages/harness/deerflow/persistence/migrations/`）

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `versions/0026_mcp_task_lease_tokens.py` … `versions/0048_extension_execution_leases.py`（23 件） | 收上游 | 原样吸收（staged，status A）；经统一链 `version_locations`（harness + control-plane 两目录）暴露；forward-only |
| `versions/20261223_rejoin_upstream_v220.py` | 新增（本波） | no-op 前向合并修订，恢复单 head。**父规格偏离（显著）**：WAVE_PLAN/handoff 写定 `("20261001_rejoin_upstream_line", "0048_extension_execution_leases")`，但本地实际头为 `20261027_connectors`（控制面链在 rejoin 之后继续推进：20261018_desktop_login → 20261021_receipt_outbox → 20261024_task_history → 20261027×4 → connectors）；按字面父修订不会恢复单 head。已按实测头落修订，docstring 记录全过程 |
| `versions/0001..0025`、`20260908_unify_migration_chains`、`20261001_rejoin_upstream_line`、control-plane `2026*` 各修订 | 保本地（零改动） | 实测两 versions 目录无任何 M/UU/D（仅上游新增文件的 A）；历史修订未改写 |
| `migrations/env.py`、`migrations/_chain_meta.py` | 保本地（0 diff） | `_chain_meta`（MERGE_REVISION/CONTROL_PLANE_HEAD/RUNTIME_HEAD、`version_locations()` 两目录）无需适配上游新修订 |
| `migrations/AGENTS.md` | 语义合并 | ① 链枚举：收上游 `0026..0048` 展开，追加本地统一链经 control-plane 目录推进至 `20261027_connectors`、由 `20261223_rejoin_upstream_v220` 合回单 head（current head）的说明；② 修订清单：收上游超集（0025 新文案 + 0026..0048 条目 + bootstrap/loader/Tests 条目 + 0041/0045..0048 段落），追加 `20261223` 合并修订条目 |
| `alembic heads` 单头断言 | 通过 | 本波收尾后复测：`20261223_rejoin_upstream_v220 (head)` 单头（fresh cwd + 主 venv alembic 1.18.4） |

### 7.2 持久层语义合并

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `persistence/bootstrap.py`、`persistence/engine.py` | 自动合并，人工审计通过 | bootstrap：上游轮询式 advisory lock + `await_drained` 吸收 ∪ 本地统一链逻辑（空分支 create_all+stamp-head、head 短路、`_chain_meta` version_locations 保留）；engine：上游 SQLSTATE 3D000/42P04 检测 + `await_drained` dispose 吸收 ∪ PATCH-011 `run_async` 桥保留 |
| `persistence/models/__init__.py` | 语义合并（staged） | 上游新模型导出 ∪ 本地 legacy_tables（PATCH-031）；`__all__` 40 项 |
| `persistence/scheduled_tasks/sql.py` | 收上游（逐字） | `git checkout v2.2.0 --` 原样吸收；PATCH-044 退休（7.4） |
| `persistence/feedback/sql.py` | 语义合并（本波收尾） | 唯一冲突 = 上游 `IntegrityError` 导入；合并体 upsert 重试（select-then-write + 回滚重试，`persistence/AGENTS.md` 登记模式）依赖该导入 → 收上游导入。#5535 拓扑：上游独立吸收等价线程清理 API（`delete_by_thread` + `_acquire_thread_mutation_fence`） |
| `persistence/run/sql.py` | 语义合并（本波收尾） | ① 导入行取并集（`literal` 与 `text` 合并体均在用：SQLite `BEGIN IMMEDIATE` 的 `text()`、lease 谓词的 `literal()`）；② `delete_by_thread` 收上游围栏块（SQLite `BEGIN IMMEDIATE` + PG `with_for_update` 行锁 + `CompletedRunSnapshotRow` 快照清理先于 run 行删除）——本地 #5535 版（26437b61d）为其严格子集，且与自动合并的单行 `delete()` 围栏模式一致；`CompletedRunSnapshotRow` 已在导入中 |
| `users.disabled` 幂等（`0039_user_disabled` vs 本地 `f3a2b1c4d5e6`） | 幂等核验通过 | 0039 自带 `_has_column()` 守卫，与本地控制面深祖先列共存；`test_migration_versions.py::test_users_ext_disabled_*` 通过；**PostgreSQL 矩阵未执行**（无 `DEERFLOW_TEST_POSTGRES_URL`，记为未执行）；认证拦截语义对齐只记录、留 Wave 3（WAVE_PLAN 既定） |
| `0025_repair_run_change_seq` 拓扑（#5516/#5517） | 核验通过 | 0025 修订零改动；#5535 本地修复在 develop 侧、上游独立吸收等价 API；覆盖测试自动合并干净；冲突 runtime 文件留 UU（Wave 2/3） |

### 7.3 用户隔离迁移脚本 + 契约测试（协调者追加范围）

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `backend/scripts/migrate_user_isolation.py` | 语义合并 | 基底 = v2.2.0 侧：`c15ecb688`（#6450）config-aware owner map（`DatabaseConfig` + fail-closed `OwnerMapUnavailable` + `--allow-missing-thread-owners`）取代本地 `8ddd754c2` 候选探测（过渡手段，合并后 Gateway 配置即权威）；`1b2898c36`（#4989）`migrate_user_profile`（USER.md 按用户隔离，新增）；`cde960263` uv-run 用法文档。**保留**本地 `807ce376d` 编号式 memory 备份循环（POSIX rename 静默替换的去重 bugfix，上游无）。`migrate_skills` 收上游完整版（含 `.history` 迁移与点目录跳过）：base==theirs（上游自 merge-base 未改），本地 `e1e810143` 简化版的「双运行时桥」过渡理由在合并后单运行时树中已失效，且合并后的契约测试 `test_migrates_history_dir` 钉住 `.history` 迁移 |
| `backend/tests/contracts/test_migration_user_isolation.py` | 语义合并 | 改名冲突（本地 `contracts/` vs 上游根布局）：保本地 `contracts/` 路径（布局归一 = Wave 4，见 7.5）；导入块取并集（`logging/os/sys/uuid`）；移除被取代的 `TestBuildOwnerMapFromDb`（paths 签名 5 测）——由上游 `TestThreadOwnersFromDatabase`（DatabaseConfig 签名 10 测，含 fail-closed 各分支、`--allow-missing-thread-owners`、误迁恢复场景）取代；移除随之死代码 `_seed_threads_db`。**验证**：/tmp 副本运行（UU→THEIRS 策略）34 passed / 1 skipped（live PG 未执行） |

### 7.4 PATCH-044 退休（`UPSTREAM_PATCH_LEDGER.md`，仓库根）

- Prose 段 → `### PATCH-044（已退役 2026-12-23，Wave 1-b）`：上游 `list_by_user_and_thread` 原生 `ran_in_thread` EXISTS + `origin_thread_id` + `thread_relation` 为本地超集（评估报告 §3.1 复证），`sql.py` 逐字收上游；原登记内容转历史存档。
- 结构化注册表 JSON 条目已删除；amendment 句已追加（锚点：Wave 0 治理再锚定句后）。
- `file_budget` 维持 66（62 code + 4 doc）：`sql.py` 仍与钉住基线 `345f08be` 有差异，`check_upstream_patches.py` 现算 65（61+4）；仅当 Wave 5 将 `upstream_baseline` 重钉 `58fc5bd5` 后才回落 65 口径对齐。本波不动 pin。

### 7.5 `test_scheduled_task_router_behavior.py` → 归 Wave 4（记录，不作 Wave 1 处置）

- **冲突性质**：改名/布局冲突——本地把 scheduler 测试重组入 `backend/tests/unit/scheduler/`（Decision 3 测试布局区；base 与上游均为 `backend/tests/` 根布局），上游保留根布局；同族冲突覆盖数十文件（其余 scheduler 测试已自动合并进 unit/scheduler 副本 = M，且其中已混入上游 flat 导入改动）。
- **内容裁决依据**：上游 v2.2.0 重写（1879 行 vs 本地 1311 行）测新 scheduler API（`outcome/existing/thread_id` 响应形状、`active_run_status_for`/`automatic_runs_used_for` 配额助手、authed app fixture），与已自动合并的 runtime 一致（`app/gateway/routers/scheduled_tasks.py` 触发端点返回新形状）；本地版断言旧响应形状，对合并后 runtime 已陈旧。
- **处置**：收上游内容、置于本地 `unit/scheduler/` 路径（内容正确性优先，与同目录已合并兄弟文件一致）。**布局归一**（根 vs unit/scheduler、flat vs package 帮助导入、pytest 路径机制——含 UU `backend/pyproject.toml` 的 pytest 配置）= Wave 4（WAVE_PLAN「测试基建对齐」）。**可收集性**当前被 gateway 导入链阻断（`local_sandbox_provider.RUN_SKILL_VIEW_RESOLVER` 缺失，PATCH-047/048 harness 接缝，Wave 2/3），与 run-5 同类。上游版本完整保留于 `MERGE_HEAD:backend/tests/test_scheduled_task_router_behavior.py`；邻接 `_router_auth_helpers.py`（UU）属同一布局簇，一并留 Wave 4。

### 7.6 测试电池（run-5，收尾前基线）与三分类

- run-5：**577 passed / 28 failed / 31 skipped / 20 errors**（213s；日志 `dev-log/wave1b-test/pytest-run-5-full.log`；/tmp 副本 + 决策表解析：pyproject/uv.lock→OURS、`backend/app/**` UU→OURS（`gateway/utils.py` 特例并集）、其余→THEIRS if in v2.2.0 else OURS）。
- 三分类（均记录、不再追改）：
  - `sql_injection_safety` ×17 → **Wave 3**：`base.py` 自动合并（上游抽象 `set_disabled` 等）vs `sqlite.py` UU→OURS → 抽象类 TypeError。
  - gateway-import-blocked（project_trash ×5、migration_schema ×2、user_preferences ×16 errors、PAT/thread_scheduled_tasks/router_behavior 收集错误）→ **Wave 2/3**：`import app.gateway.app` 失败于 `local_sandbox_provider.RUN_SKILL_VIEW_RESOLVER` 缺失（PATCH-047/048 接缝）。
  - 0027 claim tokens ×1 + 0025 downgrade（run-4 失败、run-5 通过，**非确定**）→ 记录、延后：合并头单目标 downgrade 落在控制面分支还是 runtime 分支取决于遍历顺序（多分支链固有）。
  - repair_history ×2 → 记录、延后：历史双根图重建与统一链不兼容，需重设计。
  - governance `test_harness_pyproject_is_byte_identical_to_upstream_baseline` ×1 → 合并中期预期（harness pyproject 现为 v2.2.0 内容 ≠ 钉住基线 blob）；Wave 5 重钉后通过。
- 收尾复测（本波）：用户隔离契约测试 34p/1s（副本运行）；`alembic heads` 单头；历史迁移零改动；`env.py`/`_chain_meta` 零改动。

### 7.7 待定 / 延后（跨波移交）

1. checkpoint-commit 决策 → 协调者；merge 保持 `--no-commit` 进行中。
2. `backend/pyproject.toml` + `uv.lock` UU → pytest/lint 配置归一（Wave 4）。
3. PostgreSQL 矩阵（users.disabled、迁移测试、用户隔离 live PG）未执行（无 `DEERFLOW_TEST_POSTGRES_URL`）。
4. `protected_files.fingerprints` 本目录文档 Wave 5 冻结时补入（v2.1.0 轮先例）；本轮仅 `inventory.files` 指纹同批刷新（#91 规则）。
5. 7.5 布局簇（router_behavior、`_router_auth_helpers.py`、unit/ vs 根布局）→ Wave 4。
6. 门禁（合并中期预期态，2026-12-23 实测）：`check_upstream_patches.py` fail（599 > 66；code 557 / doc 42；534 条 unregistered——树含 v2.2.0 内容而台账钉 `345f08be`，Wave 5 重钉后归位；日志 `dev-log/wave1b-test/check_upstream_patches-wave1b.log`）；`check_documents.py` fail（142 findings：inventory-coverage 78 = 上游新增 .md 待 Wave 5 基线捕获；protected-fingerprint-mismatch 25 含本波已解的 `persistence/migrations/AGENTS.md`——任何冲突解决都会偏离冻结指纹，再锚定留 Wave 5；broken-anchor 24、guidance-bytes-mismatch 8、baseline-delta-mismatch 5、broken-link 2；日志 `dev-log/wave1b-test/check_documents-wave1b.log`）。**无 finding 指向本波记录文档**（本目录三件 + 根台账 + document-policy，grep 核实）。

## §8 Wave 2-a 执行记录（2026-12-23，合并进行中态，未提交）

范围（handoff `wave2a-finish.md`）：前一 worker 因 API 报错中断的 harness extension 注册面批次收尾——复核并补全已解未 add 的 `extensions/notify.py`、`extensions/ordering.py`、`extensions/registry.py`（PATCH-024/038/040 契约）、解 `test_extension_ordering.py` 冲突、聚焦验证、`git add`、台账/记录更新。其它未解冲突一律未动。前一 worker 已 staged 的 loop_detection/readability/config AGENTS/skill_tool_policy 删除项在本批复核（8.1 各行）。

### 8.1 逐路径处置表

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `backend/packages/harness/deerflow/extensions/registry.py` | 语义合并 | 基底 = 上游 v2.2.0 原生注册面：`plugin(PluginContribution)`/`ModelTool` 校验（`extensions/plugin_tools.py` schema 校验、`browser_assets.py`、`config/plugin_settings.py` 贡献校验）、`knowledge_provider()`、`plugins`/`knowledge_providers` 桶并入 `mark`/`rollback_to` 位置回滚、`attributed_to(..., model_access=...)` + `ModelInvocationService` 服务包装。**保留**本地单 provider 缝：`runtime_evidence`（PATCH-038）与 02-M6 过渡缝 `tool_scopes`/`subagent_middlewares`/`builtin_tool_overrides`（PATCH-039/040/041）全部经 `_register_single`（重复注册抛 ValueError 并命名既有/被拒 source）。**删除** `tool_contributors`/`tools()` 桶（PATCH-024 rework → 上游原生 plugin()/ModelTool；extension-api 协议残留见 8.4 第 2 条）。**验证**：`test_extension_registry.py` 21 passed（8.3）。 |
| `backend/packages/harness/deerflow/extensions/notify.py` | 语义合并 | 取上游 v2.2.0：#6453 预算闩修复（`budget_spent` latch + `asyncio.timeout` 取代手写 wait/timer，粗时钟下预算耗尽的跳过与日志分类不再竞态）、`_dispatch_state_lock` 串行化 detached-dispatch 准入与 shutdown 挂起、`drain_extension_notify_dispatches` 有界排空（`await_drained` + `concurrent.futures.Future` 快照）。**保留**本地 PATCH-002 RunEvidenceEnvelope：`notify_task_start` 播种 envelope、`notify_task_stop` 经 `replace(envelope, outcome=...)` 落 outcome——envelope 区段对 HEAD 零 delta（复核确认）。PATCH-002 行保持 open（移除条件未变）。 |
| `backend/packages/harness/deerflow/extensions/ordering.py` | 语义合并 | 取上游 v2.2.0 `ArtifactResolutionMiddleware` 约束（入 short_circuiter 列表 + 显式 outer=ArtifactResolution 约束块）。**保留**本地 PATCH-033：上游 v2.2.0 带 `@cache`，合并文件维持去缓存（no-cache + docstring），契约测试 `test_core_constraints_resolve_fresh_after_sys_modules_stub` 保留；**保留** PATCH-053 `ReadBeforeWriteMiddleware`→`DeerFlowSummarizationMiddleware` 约束。**删除** `(DeferredToolPromotionAuditMiddleware, SkillToolPolicyMiddleware)` 约束（随 policy middleware 删除，见下行）。PATCH-033 行保持 open（上游仍有 cache）。 |
| `backend/tests/unit/extensions/test_extension_ordering.py` | 解冲突（改名冲突） | 本地 `tests/unit/extensions/` vs 上游 `backend/tests/` 根布局：保本地路径（布局归一 = Wave 4，7.5 同例；上游 flat 路径文件不引入）；`parents[3]` backend_root 对本地路径正确。`test_core_constraints_are_declared` 取并集：上游 ArtifactResolution×4 policy / ToolReceipt×ArtifactResolution 断言 + 本地 ReadBeforeWrite×Summarization 断言；删 SkillToolPolicy/DeferredToolPromotionAudit 断言（middleware 已删）；删全部 `cache_clear()` 调用（本地 ordering.py 无缓存，PATCH-033）。本地特有 `test_core_constraints_resolve_fresh_after_sys_modules_stub`（PATCH-033 契约）保留。**验证**：12 passed（8.3）。 |
| `backend/packages/harness/deerflow/agents/middlewares/skill_tool_policy_middleware.py`（删除，前批已 staged） | 复核：维持删除 | 上游 v2.2.0 整体删除该文件（skill tool policy 迁往 authz activation-decisions 路径——v2.2.0 `skill_activation_middleware.py` + `deerflow.authz`）；ordering.py 对应约束与测试断言已同步删除。PATCH-048 另一组件 `skill_activation_middleware.py` 保留（本地 diff 未动）。**残余本地引用（后续批，本批未动）**：`agents/lead_agent/agent.py`（UU——HEAD 侧冲突块含 `SkillToolPolicyMiddleware` 接线，解决时须删除或按上游 authz 路径适配）；`tests/unit/agentplatform/test_frozen_skill_wiring.py`（import `SkillToolPolicyMiddleware`，非 UU，需后续跟进修正）；`tests/unit/agentplatform/test_frozen_agent_inputs.py::test_assemble_lead_agent_freezes_skill_tool_policy`；`agents/middlewares/AGENTS.md`、`skills/AGENTS.md`（UU 文档）。 |
| `backend/packages/harness/deerflow/agents/middlewares/loop_detection_middleware.py`（前批已 staged） | 复核：收上游 | 对 v2.2.0 零差异；上游原生承载交付收尾警告指引（见 PATCH-049 退役记录）。PATCH-049 retired。`tests/unit/gateway/test_loop_detection_middleware.py` 仍 UU（后续批）。 |
| `backend/packages/harness/deerflow/utils/readability.py` + `tests/unit/utils/test_readability.py`（前批已 staged） | 复核：收上游 | readability.py 对 v2.2.0 零差异；测试改钉上游契约（Readability.js 失败→[True, False] 双调用回退；非预期异常重抛），8 passed（8.3）。PATCH-032 retired。测试文件保留本地分层路径（布局归一 = Wave 4）。 |
| `backend/packages/harness/deerflow/config/AGENTS.md`（前批已 staged） | 复核：收上游 | 对 v2.2.0 零差异；上游 `config/memory_config.py`（合并结果对 v2.2.0 零差异）原生吸收 host-shared Memory 契约，模块 docstring + `_LEGACY_DEERMEM_FIELDS` 迁移注释承载等价指引（共享字段清单、backend_config 拆分、legacy 自动迁移边界）。PATCH-003 retired。文档内测试路径引用回到上游 flat 布局（本地分层布局差异归 Wave 4）。 |

### 8.2 补丁台账处置（详见 `UPSTREAM_PATCH_LEDGER.md`）

- **retired**：PATCH-003（config/AGENTS.md 收上游，等价指引迁至 `memory_config.py`）、PATCH-032（readability 上游原生回退链）、PATCH-049（loop_detection 上游原生交付收尾指引）。结构化注册表条目已删除（45→42），正文节按 PATCH-001/PATCH-044 先例保留为存档并附退役记录。
- **reworked**：PATCH-024——`tool_contributors`/`tools()` 桶删除，迁上游原生 `plugin()`/`ModelTool`。
- **保留**：PATCH-038（runtime_evidence 单 provider ValueError 契约）、PATCH-039/040/041（02-M6 过渡缝，向原生上游缝的重构随 Wave 2 hotspot 批）、PATCH-002（notify.py RunEvidenceEnvelope）、PATCH-033（ordering 去缓存）、PATCH-053（ReadBeforeWrite×Summarization 约束）。
- `upstream_baseline` pin（`345f08be`）与 `file_budget`（66 = 62 代码 + 4 文档）未动：三个退役文件对钉住基线仍有差异（上游 v2.2.0 自身改写），Wave 5 重锚 `58fc5bd5` 后重算分配；amendment 句未追加（分配无变化，Wave 1-b PATCH-044 同例）。

### 8.3 验证方法与证据

- **真树测试基建阻断（合并中期预期态，WORKING_POINTER「gateway-import-blocked」同类）**：`tests/conftest.py` 的 autouse fixture（`_reset_frozen_checkpoint_channel_mode`、`_reset_auth_throttle_state`、`_auto_user_context`）import runtime/app 模块，而 `agents/thread_state.py`、`app/gateway/app.py`、`sandbox/search.py` 等 UU 带冲突标记（SyntaxError）——三个聚焦测试文件在真树全部 setup 阶段 error（41 errors，先于本批处置已如此）。
- **验证副本**（gitignored `dev-log/wave2a-verify/`；真树 UU 文件零改动）：① 导入链上 31 个 harness UU .py 去冲突标记作验证（其中 12 个冲突非不相交、去标记后 py_compile 不过，按文件择侧：lead_agent/agent.py、prompt.py、aio_sandbox*.py、ragflow/tools.py、sandbox/local/local_sandbox.py、sandbox/tools.py、subagents/executor.py 取 OURS 侧；runs 簇 4 文件因 `runs/__init__.py` 符号需求改取 THEIRS 侧）；② 副本 `tests/conftest.py` 以最小版替换（仅保留真实 conftest 的 sys.path 建立，去 autouse fixture——其导入的 UU 代码超出本批范围）。解释器 = 主仓 venv `/home/neowyh/iDeer/backend/.venv/bin/python`（3.12.3），PYTHONPATH 指向副本 backend + packages/harness + packages/extension-api + packages/agentplatform-extension；pytest 配置用临时 `pytest-wave2a.ini`（空 markers 版；真树 `backend/pyproject.toml` UU 不可解析，Wave 4 归一）。
- **结果**：**41 passed** —— `test_extension_registry.py` 21 + `test_readability.py` 8 + `test_extension_ordering.py` 12（日志 `dev-log/wave2a-test/focused-run.log`）。`python3 -m py_compile` 真树通过：notify.py、ordering.py、registry.py、test_extension_ordering.py、readability.py、loop_detection_middleware.py、loop_detection_config.py。
- **披露**：副本修复仅为验证条件（导入链 UU 文件未获语义解决），不构成本批文件之外的验收证据；相关文件的最终解决归 Wave 2/3。

### 8.4 待定 / 跨批移交

1. **PATCH-040/039/041 缝消费位置（仅记录，未处置）**：`subagents/executor.py:1166`（`resolve_subagent_middlewares`）、`:1716`/`:1780`（`resolve_runtime_evidence_hooks`）；`tools/tools.py:358`（`resolve_tool_scopes`）；`agents/lead_agent/agent.py:1032`（`resolve_builtin_tool_overrides`）。executor.py/agent.py 均 UU——解决时须保留本地缝调用或按上游新 API 适配；向原生上游缝的重构随 Wave 2 hotspot 批（registry 注释）。executor 套件（`test_subagent_executor.py`）待 executor.py 解决后复验。
2. **extension-api 协议残留**：`contracts.py` 保留 `ToolContributor`/`tools()` 协议默认声明（v2.2.0 已删除二者），树内零消费者（harness registry 不再实现 `tools()`，经协议继承默认 no-op）。是否随 PATCH-024 退役移除 → 协调者/Wave 2 hotspot 批决策。
3. **skill_tool_policy 残余引用**（8.1 第 5 行）：agent.py UU 冲突块、`test_frozen_skill_wiring.py`、`test_frozen_agent_inputs.py`、`agents/middlewares/AGENTS.md`、`skills/AGENTS.md`。
4. **extension-api 12 文件已全部 staged**（handoff 问询答复）：`__init__.py`、`agent_runs.py`、`auth.py`、`completed_run_evidence.py`、`contracts.py`、`host_capabilities.py`、`model_invocation.py`、`plugins.py`、`run_evidence.py`、`settings.py`、`skill_mutations.py`、`pyproject.toml`。
5. **loop detection 测试电池**：`tests/unit/gateway/test_loop_detection_middleware.py` UU（后续批）；`test_loop_detection_config.py` 已合并态（M）。
6. 剩余未解冲突：365 → **361**（本批解 4：extensions ×3 + test_extension_ordering）。

## §9 Wave 2-b 执行记录（2026-12-23，合并进行中态，未提交）

任务面：Knowledge scope/RAGFlow 接缝 + 技能冻结/离线策略 + 邻接文档冲突（handoff `wave2b-knowledge-skills.md`；评估报告 §3 PATCH-022/030/034/039/048/053/054/055 相关行）。

**前批中断说明**：本批前置 worker 因 API 报错在探索阶段中断、自述未改动文件；但实测 worktree 中 6 个 UU .py 与 3 个 UU 文档已含**无冲突标记的解决态内容**（mtime 2026-12-23 14:32–14:41，晚于其自述中断点；worktree 内容同时不同于 stage 2/3，`git diff --stat` 可证）。本 worker 未改写任何文件内容，仅逐文件对照 stage 2（ours）/stage 3（theirs）/MERGE_HEAD 与台账决策做**语义复核**，确认解决态正确后 `git add` 入 index。复核证据见 9.3。

### 9.1 逐路径处置表（10 文件，全部已 staged）

| 路径 | 处置 | 依据与要点 |
| --- | --- | --- |
| `backend/packages/harness/deerflow/community/ragflow/client.py`（前批已 staged，M） | 复核：收上游 | 与 MERGE_HEAD（v2.2.0）**逐字节一致**（sha256 核对）——PATCH-001 退役态维持（只读 client，写/管理端点在 app 侧 `ragflow_admin_client.py`）。 |
| `backend/packages/harness/deerflow/community/ragflow/tools.py` | 语义合并（复核确认） | 上游 v2.2.0 基底：知识域收窄走原生 `KNOWLEDGE_SCOPE_RUNTIME_KEY`/`canonicalize_knowledge_scope`/`execution_scope`（fail-closed：ValidationError/disabled mode 均回错误文案）。**保留**本地 PATCH-022：低基数遥测 `_record_retrieval_metric`、§51 连接错误脱敏、legacy `(embedding_model, dataset_ids)` + `document_ids_by_dataset` 兼容路径（`_group_searchable_datasets`/双形态 `_retrieve_dataset_groups`/`_redact_api_key`）——唯一生产消费方 `agentplatform_extension/knowledge/runtime_adapter.py::_search_legacy_ragflow` 调用形状逐参核对一致（PATCH-022 keep）。 |
| `backend/packages/harness/deerflow/tools/builtins/task_tool.py` | 语义合并（复核确认） | 上游 v2.2.0 基底 + **保留**本地证据缝：`resolve_runtime_evidence_hooks` 委派绑定（`bind_delegation_evidence` 上下文管理器包裹 `execute_async`）、终态 `_record_delegated_retrieval_evidence`/`_record_run_evidence_verification`（PATCH-005/038 消费点，对上游仅增量函数与调用点插入，无上游条款丢失——diff 126 行全核）。 |
| `backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py` | 语义合并（复核确认） | 上游 v2.2.0 基底；代码逻辑两侧一致，仅保留 PATCH-034 提示文案差异（`backend/scripts/migrate_user_isolation.py`）与 memory-only 守卫成因注释（PATCH-034 keep）。 |
| `backend/packages/harness/deerflow/skills/projection.py` | 语义合并（复核确认） | 上游 v2.2.0 基底（public 源扫描 `storage` 注入形态 + 策略版本 2 注释吸收）+ **保留**本地 PATCH-030/055：重建重试 2→5、签名加 `network_offline` 与扁平目录树、`_load_public_skills` 扁平发现（`flat_public_skill_files`）+ `apply_offline_skill_policy` 过滤（与上游 legacy `public/` 扫描并存，flat 为最低优先级源）。 |
| `backend/packages/harness/deerflow/skills/storage/skill_storage.py` | 语义合并（复核确认） | 上游 v2.2.0 基底 + **保留**本地 PATCH-055：`skill_network_is_offline`/`skill_requires_internet`/`apply_offline_skill_policy`/`flat_public_skill_files` 及 `load_skills` 调用点（扁平 PUBLIC 最低优先级、统一离线过滤）。 |
| `backend/packages/harness/deerflow/agents/middlewares/skill_activation_middleware.py` | 语义合并（复核确认） | 上游 v2.2.0 基底 + **保留**本地 PATCH-048/055：`skills_override` 冻结闭包参数（非空时直接走冻结列表、`build_snapshot_skill_registry` slash 索引、不回退 legacy `SkillStorage`）、`apply_offline_skill_policy` 在 legacy 与冻结两路径统一过滤、`enabled` 读取容错（`getattr(skill, "enabled", True)`）。上游 #6935 删除 `skill_tool_policy_middleware.py`：本文件零再引入；10 个本批文件 grep `skill_tool_policy\|SkillToolPolicy` 零命中（§8.4.3 中文档侧残余随本批清零）。 |
| `backend/packages/harness/deerflow/agents/middlewares/AGENTS.md` | 并集（复核确认） | 上游 v2.2.0 新版文档正文 + PATCH-050/053 两条文档行并入上游新表述（TokenUsage `llm_response_timing` 行吸收上游 subagent 归属文本；ReadBeforeWrite `read_marks` 行吸收上游 mark 新描述）；文件与上游差异恰为两行——PATCH-054 残余口径继续有效（keep）。 |
| `backend/packages/harness/deerflow/agents/AGENTS.md` | 并集（复核确认） | 上游 v2.2.0 新版（含 `tool_artifacts` 通道文档）+ PATCH-053 `read_marks`/`merge_read_marks` 通道文档行；文件与上游差异恰为该行（keep）。 |
| `backend/packages/harness/deerflow/skills/AGENTS.md` | 并集（复核确认） | 上游 v2.2.0 新版 + PATCH-055 Loading 文档行（扁平 `resources/skills` 发现 + `IDEER_NETWORK_MODE=offline` 过滤；keep）。 |

### 9.2 补丁台账处置（详见 `UPSTREAM_PATCH_LEDGER.md`）

- **本批零退役**：上游 v2.2.0 未提供任何本批补丁移除条件的等价能力（无遥测/脱敏、无 `tool_scopes` 等价装配缝、无 per-run 冻结技能快照输入、无网络模式技能过滤/扁平发现、无等价文档行）。
- **keep（台账行已附 Wave 2-b merge/复验注记）**：PATCH-022、030、034、039（复验：`tools/tools.py` 本 merge 自动合并 M、`:358` 缝引用完整，ragflow 知识域收窄迁上游机制但通用缝无上游等价）、048、053、054、055；PATCH-005 结构化注册表 `current_verification` 追加 Wave 2-b 合并注记（task_tool.py 证据缝保留）。
- **client.py 对上游零差异**：PATCH-001 退役态维持，无台账变化。
- `upstream_baseline` pin（`345f08be`）与 `file_budget`（66）未动：本批文件对钉住基线差异仍存续（上游 v2.2.0 自身改写 + 本地条款并存），Wave 5 重锚 `58fc5bd5` 后重算。

### 9.3 验证方法与证据

- **真树静态检查全过**：7 个 .py（含 client.py）`python3 -m py_compile` 通过；`ruff check` 与 `ruff format --check` 7/7 通过（主仓 venv ruff）。
- **真树窄测试阻断（合并中期预期态，与 §8.3 同类）**：`backend/pyproject.toml` UU 含冲突标记 → pytest 无法解析配置（Wave 4 归一）；`tests/conftest.py` autouse fixture 导入 `app/gateway/app.py`、`agents/thread_state.py` 等 UU 模块。两个相关干净测试 `tests/unit/knowledge/test_ragflow_document_scope_compat.py`、`tests/unit/skills/test_skill_storage.py` 均无法在真树执行——**记录为待定项**（9.4.1），非本批文件问题。
- **隔离副本尝试（gitignored `dev-log/wave2b-verify/copy/`，真树零改动）**：以副本树 + 主仓 venv + 临时空 pytest.ini 运行两测试；对导入链上 2 个批外 UU 文件做**披露性最小修复**——`models/factory.py`（冲突仅 import 行：`Mapping`×`os` 并集）、`agents/thread_state.py`（两冲突块均为加性通道：`read_marks`×`tool_artifacts` 并集，与 PATCH-053/上游 #4676 终态口径一致）——随后导入链继续命中 `sandbox/search.py` 等批外 UU 标记文件，按批纪律（不动其它未解文件）停止，改以静态证据收口。副本与日志在 `dev-log/wave2b-verify/`（不入库）。
- **符号/消费方核对**：`runtime_adapter._search_legacy_ragflow` 对 `_group_searchable_datasets`/`_retrieve_dataset_groups(document_ids_by_dataset=...)` 的调用形状与合并后签名一致；`resolve_runtime_evidence_hooks`（extensions）、`resolve_tool_scopes`（tools/tools.py:358）、`build_snapshot_skill_registry`（skills/slash.py:83）、`DEFAULT_SKILLS_CONTAINER_PATH`（constants）、`split_skill_markdown`（frontmatter）全部存在且签名匹配。
- **语义复核方法**：每文件 `git show :2/:3` 三方对照 + 逐 hunk diff 审读（tools.py 126 行、task_tool.py、projection.py 76 行、skill_storage.py、skill_activation_middleware.py 67 行、update_agent_tool.py 全量；三文档对上游差异行数核对：middlewares/AGENTS.md 2 行、agents/AGENTS.md 6 行、skills/AGENTS.md 4 行，均为预期本地条款）。

### 9.4 待定 / 跨批移交

1. **窄测试复验（本批未能实跑）**：`test_ragflow_document_scope_compat.py`、`test_skill_storage.py`、PATCH-005 聚焦电池（`test_tool_receipt_middleware.py` 等）待导入链 UU（`thread_state.py`、`sandbox/*`、`models/factory.py`、`backend/pyproject.toml` 等，Wave 2/3/4 范围）解决后复跑。
2. **skill_tool_policy 残余引用收敛**：本批已清零文档侧（middlewares/AGENTS.md、skills/AGENTS.md）；剩余——`agents/lead_agent/agent.py` UU 冲突块、`tests/unit/agentplatform/test_frozen_skill_wiring.py` 与 `test_frozen_agent_inputs.py`（均干净态但引用已删除的 `SkillToolPolicyMiddleware`，§8.4.3 路径更正为 `tests/unit/agentplatform/` 下）归后续批。
3. **PATCH-039/040/041 过渡缝**：向原生上游缝的重构/退役仍归 Wave 2 hotspot 批（本批复验缝引用完整，见 9.2）。
4. **extension-api `ToolContributor`/`tools()` 协议残留**：处置不变（§8.4.2），归协调者/Wave 2 hotspot 批。
5. 剩余未解冲突：361 → **352**（本批解 9：ragflow/tools.py、task_tool.py、update_agent_tool.py、projection.py、skill_storage.py、skill_activation_middleware.py、AGENTS.md ×3；client.py 前批已 staged）。

## §10 Wave 2-c 执行记录（2026-12-23，合并进行中态，未提交）

任务面：handoff `wave2c-finish.md` / `wave2c-sandbox.md`——前一 worker 因 API 报错中断的 sandbox 套件 + harness client 批次收尾（7 文件语义合并复核、`aio_sandbox_provider.py` 解冲突、Gate A 暗冲突并集核对、聚焦验证、git add 与台账/记录更新）。其余未解冲突未动。

### 10.1 逐路径处置表（7 个冲突文件 + 1 个同批适配测试，全部已 staged）

| 路径 | 处置 | 依据与要点 |
| --- | --- | --- |
| `backend/packages/harness/deerflow/sandbox/local/local_sandbox.py` | 语义合并 + 修正 | 上游 v2.2.0 基底吸收（`download_limit`/字节原子写/`_content_path_translation_applies`/glob/搜索虚拟挂载等）；**保留** PATCH-016/019：`sniff_decode` 严格解码（UTF-8 → BOM → GB18030）、`DecodedText` 标签元数据、`grep` 结果 `encoding` 透传。**修正中断态缺漏**：中断态把全量 `read_file` 经 `universal_newlines` 归一化 CRLF→LF，违背上游 v2.2.0 新行为（`newline="\n"` 保留存储行尾；新增 `test_sandbox_line_endings.py`，并保护 str_replace 字节往返与 read-before-write 行尾哈希门禁）。现改为：全量读保留存储行尾；行切片仅按 `\n` 断行、每行 `rstrip("\r\n")` 后以 `\n` 拼接。本地原 CRLF 归一化副作用移除，本地测试 `test_encoding_sniffing.py::test_read_file_preserves_crlf_line_endings` 同批改钉。上游无 GB18030 嗅探等价能力 → PATCH-016 keep（行尾语义收窄至上游契约）。 |
| `backend/packages/harness/deerflow/sandbox/local/local_sandbox_provider.py` | 复核确认（零改写） | 上游 v2.2.0 基底（`sandbox.environment` passthrough、`supports_agent_skill_isolation` 判断等）自动吸收；**保留** PATCH-012/047：`RUN_SKILL_VIEW_RESOLVER` 钩子、`_build_thread_path_mappings` 强制冻结视图只读映射/缺失 fail-closed、`sandbox_matches_identity`、`is_thread_bound`/`is_run_bound`、`_without_managed_skill_mappings`。旧本批文件无标记、内容正确。 |
| `backend/packages/harness/deerflow/sandbox/search.py` | 语义合并 + 修正 | 上游 v2.2.0 基底吸收（`_make_literal_matcher` KMP、`_GREP_RACE_ERRNOS`/walk/search race 处理、`relative_prefix`、`stat.S_ISREG`、仅 regex 应用长行阈值等）；**保留** PATCH-019：`sniff_decode`、不可解码文件跳过（NUL 守卫）、`GrepMatch.encoding`。**修正中断态缺漏**：grep 行迭代原用 `universal_newline_lines` 归一化 CRLF→LF，与上游 `newline="\n"` 行号契约（bare `\r` 为内容、CRLF 行去 `\r`）冲突；现改为按 `\n` 断行 + CRLF 行去 `\r` + 无尾部 phantom 行，按 upstream 文本模式迭代语义逐行为之。上游无严格解码/编码标注等价能力 → PATCH-019 keep。 |
| `backend/packages/harness/deerflow/sandbox/tools.py` | 语义合并 + 修正 | 上游 v2.2.0 基底吸收（read_file 截断契约 `line_offset`/`joined_lines`/`ends_at_eof`、候选路径解析、`_resolve_max_results` 等）。**保留** PATCH-017（`_format_grep_results` 按 GB 文件组插 `[encoding: ...]`、`read_file_tool`/`read_current_file_content` `with_encoding_prefix`、二进制错误文案含 GB18030）、PATCH-036（`_resolve_local_read_path` 的 `code-evidence` 前缀解析 + 逃逸校验）、PATCH-047（`_resolve_runtime_sandbox_identity*`、`_sandbox_matches_runtime_identity`、sync/async `ensure_sandbox_initialized` 合并上游新 scope 门：`allow_unscoped_borrow` 与 ownerless `get_scoped` 复核；复核确认语义完整）。**修正中断态缺漏**：`ls_tool` 中 `user_data_dirs` 被恒置 `None`，导致上游 v2.2.0 新增 `_user_data_root_dirs`/`_list_user_data_root` 聚合根列举分支死代码（`test_ls_tool_lists_aggregate_user_data_root` 将失败且会暴露 user-data 根下其它文件）。现按并集恢复：先 `validate_local_tool_path(read_only=True)`；非 skills/ACP/custom mount 时取 `_user_data_root_dirs`，若命中聚合根则逐目录列举，否则回落 `_resolve_local_read_path`（保留 evidence 与用户数据路径解析）。 |
| `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox.py` | 复核确认（零改写） | 上游 v2.2.0 基底吸收；**保留** PATCH-053 收窄版缺文件日志降噪：`_MISSING_FILE_MESSAGE_HINTS` 常量与 `_is_missing_file_error`（仅 `FileNotFoundError`/`OSError(errno=ENOENT)`/404 body 含缺文件提示降级 debug，其余 404 与 PermissionError 保持 ERROR）、`read_file` 返回值语义不变。 |
| `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py` | 解冲突（语义合并） | 中断态残留 8 处冲突标记；本批三方语义合并：上游 v2.2.0 新功能全部保留（quarantine/reuse policy、`_lark_broker_active(observed_mode=...)`、monotonic idle/lease renewal 严格停止检查、shutdown drain、`backend.create` 失败回滚/策略替换延迟）；**保留** PATCH-021/047：`RUN_SKILL_VIEW_RESOLVER` 中立钩子、`supports_canonical_run_skill_view`（仅 LocalContainerBackend）、`_run_skill_view_scope`/`_data_thread_id_for`、`_host_mount_source`（host base 路径转换）、冻结技能视图只读挂载与缺失/symlink fail-closed（`_require_run_skill_view`）、`_get_extra_mounts` 抑制 user/integration 覆盖、user-data/锁目录/backend.create 的 data_thread_id 映射、`sandbox_matches_identity`、`is_thread_bound`/`is_run_bound`（T3/T4）、`_local_config_mount_exclusion_root` 的 run scope 判断。 |
| `backend/packages/harness/deerflow/client.py` | 复核确认（零改写） | 以上游 v2.2.0 为基底；本地 PATCH-030 全部保留：`_close_stream_generator`（关闭被委托 `agent_items` 迭代器）与 `contextvars.copy_context().run(...)` 包裹 `inner.close()`，另留测试路径 docstring 重指。工作树与 `MERGE_HEAD` 仅此本地差异，上游全部新 API 吸收。 |
| `backend/tests/unit/sandbox/test_encoding_sniffing.py` | 同批测试适配 | 干净本地测试（非冲突文件）：`test_read_file_normalizes_crlf_line_endings` 改为 `test_read_file_preserves_crlf_line_endings`（GBK 解码保留存储 CRLF），与 PATCH-016 行尾语义收窄及上游 `test_sandbox_line_endings.py` 一致。 |

### 10.2 补丁台账处置（详见 `UPSTREAM_PATCH_LEDGER.md`）

- **零退役**：上游 v2.2.0 未提供本批任何本地补丁的等价替代能力（GB18030 严格嗅探与编码标记、run 级沙箱身份/冻结技能视图钩子与只读查询、`code-evidence` 只读访问、aio 缺文件日志降噪、client 流关闭上下文修复均仍为本地独有）。
- **keep（已附 Wave 2-c merge 注记）**：PATCH-012、016、017、018、019、021、030、036、047、053。语义收窄/合并记录：PATCH-016/019 行尾契约改随上游 v2.2.0 `newline="\n"`（本地 CRLF 归一化侧效移除），PATCH-036 `ls_tool` 恢复上游聚合根列举并集，PATCH-021 解决 8 处冲突，PATCH-047 Gate A `sandbox/middleware.py` 并集核对通过。
- `upstream_baseline` pin（`345f08be00c8a9495079b732a39b46aa9af1584e`）与 `file_budget`（66 = 62 代码 + 4 文档）未动。

### 10.3 Gate A 暗冲突并集核对（sandbox 族）

- `DARK_CONFLICTS.txt` 中 sandbox 族条目：7 个 `CONFLICT`（即本批 7 个 .py）与 1 个 `AUTO-MERGED`：`backend/packages/harness/deerflow/sandbox/middleware.py`（无其它 AUTO-MERGED sandbox 族路径）。
- `sandbox/middleware.py`（已 staged M，自动合并）：三方核对 `HEAD` × `MERGE_HEAD` × 工作树——本地 PATCH-047 条款完整保留：`_resolve_sandbox_identity`、`RUN_SANDBOX_IDENTITY_RESOLVER`、`frozen_scope`/`owns_frozen_scope` 分支、`_acquire_sandbox`/`_retain_existing_sandbox` 身份传递、既有 checkpoint 替换为 run scope 等；上游 v2.2.0 更新同步保留：`authorize_sandbox_execution`/async、`SandboxMiddleware` state schema、prewarm 清理接入、network policy 人工确认、lease 拥有者绑定与 `run_sync_lifecycle_operation` 等。工作树 = HEAD 的本地条款 + upstream 的新增条款并集，**无本地逻辑丢失**。
- 其它 sandbox 族自动合并文件（`sandbox/lease.py`、`sandbox/sandbox_provider.py` 等 `M`，不在 DARK 交集）维持既有 staged 状态未改动；其与上游 v2.2.0 的 `_bind_live_client` 严格 live-client 校验对既有本地 stub 测试的影响见 §10.5 第 2 条。

### 10.4 验证方法与证据

- **真树静态验证**：本批 7 个 .py + `test_encoding_sniffing.py` `python3 -m py_compile` 通过；`ruff check` 8/8 通过；`ruff format --check` 8/8 通过（`tools.py` 两处合并残留的多行布尔式已 ruff 格式化）。
- **真树窄测试阻断（合并中期预期态）**：`backend/pyproject.toml` UU 冲突标记使 pytest 配置不可解析；`backend/tests/conftest.py` autouse fixture 导入 `app.gateway` 触发 `backend/app/gateway/app.py` UU `SyntaxError`；相关测试文件仍有 UU 标记（`test_aio_sandbox_provider.py`、`test_local_sandbox_encoding.py`、`test_read_before_write_middleware.py` 等）与 UU 导入链（`agents/middlewares/read_before_write_middleware.py`、`tool_error_handling_middleware.py`）。
- **隔离副本验证**（gitignored `dev-log/wave2c-verify/isolated/`，7 个批文件 + 相关干净测试同步入副本；真树未改动）：
  - 命令：`PATH=/home/neowyh/iDeer/backend/.venv/bin:$PATH PYTHONPATH=$PWD/harness:$PWD/extension-api:$PWD/tests /home/neowyh/iDeer/backend/.venv/bin/python -m pytest -c pytest.ini ... -q`。
  - 运行 A（日志 `dev-log/wave2c-verify/logs/run-a-line-ending-encoding.log`）：`tests/test_sandbox_line_endings.py`（15）+ `tests/unit/sandbox/test_encoding_sniffing.py`（32）= **47 passed**（含修正后的 CRLF 保留契约与 GB18030 嗅探/标记回归）。
  - 运行 B：`test_local_sandbox_virtual_path_contract.py`（含 `test_ls_tool_lists_aggregate_user_data_root`）、`test_sandbox_search_contract.py`、`test_sandbox_search_tools.py`、`test_read_file_line_range.py`、`test_local_sandbox_provider_mounts.py`、`test_sandbox_identity.py`、`test_ensure_sandbox_initialized.py`、`test_three_way_skills_mount_e2e.py`、`test_edge_cases_local_sandbox.py`、`test_edge_cases_local_sandbox_provider.py` = **503 passed**（初跑 1 项因 PATH 无 `python` 失败，补 venv PATH 后通过；非代码缺陷）。
  - 运行 C（额外 staged 测试：`test_local_sandbox_atomic_writes`/`content_path_translation`/`pipe_fd_lifecycle`/`skill_search`、`test_sandbox_glob_patterns`/`environment_passthrough`/`colon_joined_path_lists`/`quarantine`、`test_sandbox_tools_security`、`test_read_file_tool_binary`、`test_read_file_truncation_continuation` 等）：**659 passed / 9 skipped / 18 failed**；18 失败全部为 `tests/test_sandbox_prewarm.py` 经 `agents.factory` 导入 UU `agents/middlewares/tool_error_handling_middleware.py` 的 SyntaxError 阻断（批外导入链，预期态）。
  - 运行 D（`tests/unit/sandbox/test_sandbox_middleware.py`，日志 `run-d-sandbox-middleware.log`）：**67 passed / 3 failed**——3 条 canonical-run 用例使用 `provider.get() -> None` 的本地测试 stub，而上游 v2.2.0 `lease.py::_bind_live_client` 在 `allow_unscoped_borrow` 时要求 live client，抛 `SandboxClientUnavailableError`；属批外 stub/lease 适配待定项（生产 provider 返回 live sandbox），非本批 7 文件缺陷。
  - 未被本批实跑（UU 测试/导入链阻断）：`test_aio_sandbox_provider.py`、`test_local_sandbox_encoding.py`、`test_read_before_write_middleware.py`、`test_aio_sandbox_edge_cases.py`、`test_client.py` 等待后续 Wave 解决。

### 10.5 待定 / 跨批移交

1. **真树窄测试复验**：上述 A–D 聚焦电池待 `backend/pyproject.toml`、conftest/app.gateway 导入链、`read_before_write_middleware.py`、`tool_error_handling_middleware.py`、`test_aio_sandbox_provider.py` 等 UU 解决（Wave 2/3/4）后复跑。
2. **`test_sandbox_middleware.py` 3 条 canonical 用例**：上游 v2.2.0 `SandboxLeaseManager._bind_live_client` 的 live-client 校验与本地测试 `_SyncProvider.get() -> None` stub 不兼容；需后续批调整测试 stub（返回 `_SandboxStub`）或评估 adapter 兼容策略；不影响生产 provider（均实现 `get()` 返回 live sandbox）。
3. **`sandbox/encoding.py` 共享 helper**：`universal_newlines`/`universal_newline_lines` 仍保留导出（PATCH-018 登记面）但合并后的 `read_file`/`grep` 已不使用；是否删除/收窄或复用于存储行尾语义，留待后续清理批。
4. **PATCH-047 未来同名冲突**：上游 `main`（2.3.0-dev）的 `sandbox/identity.py` 同名碰撞仍以未来同步实测为准（v2.2.0 无此文件，本批未预造）。
5. 剩余未解冲突：352 → **345**（本批解 7：`local_sandbox.py`、`local_sandbox_provider.py`、`search.py`、`tools.py`、`aio_sandbox.py`、`aio_sandbox_provider.py`、`client.py`；`test_encoding_sniffing.py` 为干净本地测试适配随批 staged）。

## §11 Wave 2-d 执行记录（2026-12-23，合并进行中态，未提交）

任务面：handoff `wave2d-lead-agent-subagents.md`——Lead Agent、Thread State、中间件与 Subagent 执行器 7 个 harness 冲突文件语义合并（PATCH-010/028/040/041/046/048/050/052/053/055 + PATCH-020 邻接面）、Decision 7 选项 A 清理 #6935 已删 `skill_tool_policy_middleware` 残留引用、Gate A 暗冲突并集核对、直接测试适配、台账/记录/document-policy 同批更新。其余未解冲突一律未动。

### 11.1 逐路径处置表（7 个冲突文件 + 3 个直接测试动作）

| 路径 | 处置 | 依据与要点 |
| --- | --- | --- |
| `backend/packages/harness/deerflow/agents/lead_agent/agent.py` | 语义合并（9 处冲突） | 基底 = 上游 v2.2.0 装配重构（bootstrap/main 双路径、`RunInteractionPolicy` + `resolve_run_interaction_policy`、`scheduler_capability`、`skill_authorization` Layer-1 过滤、`chat_model` 单次构造、`subagent_model_name`、`mcp_plugins` 与 authz 新参数）。**保留**本地 PATCH-010/041/048/052/053 语义：`FrozenAgentInputs`/`assemble_lead_agent(frozen=...)`/`_intersect_tool_groups` + `effective_tool_groups`、bootstrap 禁用 frozen 校验、冻结 `update_agent` 扣留、`resolve_builtin_tool_overrides(None)` + `setup_agent` 覆盖、metadata `tool_groups=effective_tool_groups`（PATCH-052）+ 上游 `mcp_plugins` 并集、`soul_override=render_agent_soul_block(...)`、`requested_skill_name`、`skills_override=frozen_skills`（`SkillActivationMiddleware` 参数并集 `skill_authorization` + `skills_override`）。**Decision 7 选项 A（#6935）**：删除 `SkillToolPolicyMiddleware` 接线与 `filter_tools_by_skill_allowed_tools(raw_tools, frozen.skills)`（`deerflow.skills.tool_policy` 已被上游删除；allowed-tools 降为兼容元数据，工具权限由 Agent/Workflow `tool_groups` 与 authz 管控）。7 个本批文件 grep `skill_tool_policy_middleware\|SkillToolPolicyMiddleware\|skills.tool_policy` 零命中。 |
| `backend/packages/harness/deerflow/agents/lead_agent/prompt.py` | 语义合并（2 处冲突 + 自动区复核） | `apply_prompt_template` 签名并集：保留 `product_identity`/`soul_override`/`requested_skill_name`/`skills_override`，吸收 `interaction_policy`/`bash_available`；返回区取上游 `rendered_prompt = SYSTEM_PROMPT_TEMPLATE.format(...)` + `lead_prompt_overlay.apply` 尾链，同时保留本地 `role_identity=agent_name or product_identity`（PATCH-046，模板 `<role>` 行 `{role_identity}` 保持 `AI agent platform assistant`）与 `soul=soul_override if ... else get_agent_soul(...)`；上游三处 `interaction_policy` 占位符（`interaction_thinking_guidance`/`clarification_system`/`clarification_reminder`）已由合并模板消费。自动合并区复核：PATCH-055 `apply_offline_skill_policy`（`get_cached_enabled_skills`/`get_enabled_skills_for_config`/冻结与 legacy `get_skills_prompt_section`）、PATCH-048 `skills_override` 冻结渲染与 `requested_skill_name` HTML 转义提示、PATCH-053 Read Before Write prompt 指引、`render_agent_soul_block` 均保留；上游 `owner_is_managed` user-scoped 直取、`SKILLS_CACHE_RESET_MARKER` 跨副本失效与 `get_enabled_skills_for_config` 缓存体积吸收。冻结策略中间件相关段（`get_skills_prompt_section` 无 policy 引用）无残留。 |
| `backend/packages/harness/deerflow/agents/thread_state.py` | 语义并集（2 处冲突） | 保留 PATCH-053 `_READ_MARKS_MAX_ENTRIES = 256`、`ReadMark`、`merge_read_marks`、`ThreadState.read_marks` 通道与 `THREAD_STATE_REDUCER_FIELDS` 登记；吸收上游 v2.2.0 `_ARTIFACT_MAX_ENTRIES_CEILING=1000`、`ArtifactEntry`、`merge_tool_artifacts`（`trim_to` 滑窗）、`tool_artifacts`/`tool_artifact_processed` 通道（`THREAD_STATE_REDUCER_FIELDS` 已由自动区并集）。两个 reducer 各自的 `return merged` 独立保留（无 identical-block 去重丢失）。 |
| `backend/packages/harness/deerflow/agents/middlewares/read_before_write_middleware.py` | 语义合并（1 处导入冲突 + 自动区复核） | 导入并集：`TOOL_META_KEY, normalize_tool_result, stamp_exception_meta`（上游 v2.2.0 新 `TOOL_META_KEY` 幂等守卫/结果归一）与 `_READ_MARKS_MAX_ENTRIES`（PATCH-053）；本地 `collect_read_marks`/`release_policy_parameters`（`read_marks_max_entries`）/`before_model`+`abefore_model` `_capture_read_marks`/`_latest_mark_hash` 消息优先+通道兜底、`READ_MARK_KEY` 标记与文档不变量全部保留；上游 v2.2.0 `read_file_contract`（`READ_FILE_EMPTY`/`READ_FILE_NO_CONTENT_RESULTS`/`count_file_lines`）与其余行为吸收。 |
| `backend/packages/harness/deerflow/agents/middlewares/token_usage_middleware.py` | 语义并集（1 处冲突） | 保留 PATCH-050 `_stamp_message_timing`/`_stamp_model_response_timing`/`_stamp_response_timing` 与 `wrap_model_call`/`awrap_model_call` 单次调用耗时标注（`LLM_RESPONSE_TIMING_KEY`）；吸收上游 v2.2.0 `_attribute_completed_subagent_usage` 与 `CompletedSubagentUsageMiddleware`（`_apply` 已改用共享 helper）；两侧函数与类成员均在，`_apply` 中上游子代理归属逻辑与本地 timing 独立不冲突。 |
| `backend/packages/harness/deerflow/agents/middlewares/tool_error_handling_middleware.py` | 语义合并（1 处导入冲突 + 自动区复核） | 导入并集：`Awaitable, Callable, Iterable` + `ContextVar`。保留 PATCH-020 `_WORKFLOW_SUBAGENT_RUNTIME`/`workflow_subagent_runtime`/`reset_workflow_subagent_runtime` 与 `_filter_workflow_subagent_middlewares`（`compose_with_extensions` 两分支后过滤）；吸收上游 v2.2.0 #6935 改写：移除子代理链 `SkillToolPolicyMiddleware` 接线，skill-read metadata 收敛到 `skill:activate` authz 决策（`skill_authorization`/`user_id` 参数、`TOOL_META_KEY`/`Iterable` 参数）。 |
| `backend/packages/harness/deerflow/subagents/executor.py` | 语义合并（3 处冲突 + 自动区复核） | ① `SubagentResult` 方法并集：保留 PATCH-028 `snapshot_retrieval_receipts`（及 `retrieval_receipts` 字段/`update_retrieval_receipts`），吸收上游 `update_knowledge_sources`（`sources_from_messages` 增量累积）。② `_create_agent`：保留 PATCH-040 `resolve_subagent_middlewares(extensions)` 缝（pending append）并置于上游 authorization Layer-1 middleware-declared tools 决策（`collect_declared_tools`/`decide_declared_tools`/`apply_declared_tool_view`/`verify_declared_tool_view`）之前，保证扩展贡献中间件的声明工具进入同一授权 pass；上游 async `_create_agent` 吸收。③ `_aexecute_admitted` finally：取上游 `cleanup_execution()` + `await_drained(...)` + `release_sandbox_execution_lease_async(execution_context)` 重构（含新增 `CancelledError` 处理）；本地 PATCH-028 `result.update_retrieval_receipts(current_retrieval_receipts())` 移入 `cleanup_execution()`（在 `notify_task_stop` 之前），并为上游新测试使用的轻量 `extensions=SimpleNamespace(...)` 桩加 `hasattr(..., "runtime_evidence_hooks")` 守卫（否则清理尾段 AttributeError）。PATCH-028 `snapshot_retrieval_receipts` 保留。 |
| `backend/tests/unit/agentplatform/test_frozen_skill_wiring.py` | 直接测试适配 | 移除已删除 `skill_tool_policy_middleware` 的 import、`test_slash_policy_middleware_uses_frozen_skills_and_keeps_allowed_tools` 用例与组装断言（`SkillToolPolicyMiddleware` 查找）；保留冻结技能 prompt 渲染、requested skill、deferred describe、slash 激活/拒绝与组装 wiring 回归（组装测试仍断言 `SkillActivationMiddleware._skills_override == [report]`）。 |
| `backend/tests/unit/agentplatform/test_frozen_agent_inputs.py` | 直接测试适配 | `test_assemble_lead_agent_freezes_skill_tool_policy` 改为 `test_assemble_lead_agent_keeps_skill_allowed_tools_as_metadata`：冻结技能声明 `allowed-tools=("read_file",)` 时 `write_file` 仍保留在装配工具中（allowed-tools 是兼容元数据，不再缩窄工具；Decision 7 A / #6935）；其余 frozen 断言保持。 |
| `backend/tests/unit/tools/test_tool_policy.py` | 删除（`git rm`） | 该测试直接 import 上游 #6935 已删除的 `deerflow.skills.tool_policy`（`allowed_tool_names_for_skills`/`filter_tools_by_skill_allowed_tools`）；随 Decision 7 选项 A 删除，避免收集期 ImportError；上游等价 authority 回归位于 `backend/tests/test_skill_tool_authority.py`（布局归一 Wave 4）。 |

### 11.2 补丁台账处置（详见 `UPSTREAM_PATCH_LEDGER.md`）

- **本批零退役**：上游 v2.2.0 未提供本批保留补丁的等价能力（frozen inputs、product identity、read_marks、llm_response_timing、registry 接缝、有效 tool_groups metadata、retrieval_receipts 收割均无上游替代）；上游 #6935 删除 `skill_tool_policy_middleware.py`/`skills/tool_policy.py` 已按 Decision 7 选项 A 执行，不复活文件。
- **keep（已附 Wave 2-d merge/复验注记）**：PATCH-010、020（邻接面）、028、040、041、046、048、050、052、053、055。
- **收窄**：PATCH-048 / PATCH-055——`skill_tool_policy_middleware` 与 `skills/tool_policy.py` 消费移除，allowed-tools 仅保留兼容元数据（不再过滤模型可见 schema/工具执行）；冻结 `skills_override` 闭包、slash 激活、requested_skill、离线技能过滤与扁平发现继续保留。结构化注册表 `paths` 暂保留已删路径（对钉住基线 `345f08be` 仍表现为删除差异），Wave 5 重锚 `58fc5bd5` 后重算；`upstream_baseline` pin 与 `file_budget`（66）未动。
- **PATCH-010** 仅存于 PATCH-002..015 表格，Wave 2-d 注记以引用块追加在该表之后；结构化注册表 `current_verification.result` 同批追加 Wave 2-d 注记。PATCH-020 结构化条目维持 `historical`（仅 prose 注记）。

### 11.3 Gate A 暗冲突并集核对

- `DARK_CONFLICTS.txt` 中本批 7 个文件均为 `CONFLICT`（无 `AUTO-MERGED` 条目；直接测试 `backend/tests/test_token_usage_middleware.py` 同为 `CONFLICT`）；本批无自动合并的暗冲突文件需要额外并集审计。仍按 Gate A 逐文件对 `:2`（本地）/`:3`（上游）/合并态做三方并集核对（§11.1 各行）：
  - `agent.py`：本地 frozen 分支、`effective_tool_groups`、metadata 有效求交、`update_agent` 扣留、`resolve_builtin_tool_overrides`、`soul_override`/`requested_skill_name`/`skills_override` 全部在；上游 bootstrap/main 双路径、interaction policy、skill authorization、scheduler capability、`chat_model`、`mcp_plugins`、`subagent_model_name` 全部在；仅按决策删 `SkillToolPolicyMiddleware` 与 frozen allowed-tools 过滤。
  - `prompt.py`：本地 `role_identity`/`product_identity`、`soul_override`、`requested_skill_name`、`skills_override`、离线过滤、Read Before Write 指引全部在；本地 `render_agent_soul_block` 抽取、上游 `interaction_policy` 占位符/`bash_available` 与 overlay 尾链全部在。
  - `thread_state.py`：`read_marks` + `merge_read_marks` 与 `tool_artifacts`/`tool_artifact_processed` + `merge_tool_artifacts` 两套 reducer 及字段均存在，`THREAD_STATE_REDUCER_FIELDS` 并集含 `read_marks`/`tool_artifacts`/`tool_artifact_processed`。
  - `read_before_write_middleware.py`：本地 `collect_read_marks`/`_capture_read_marks`/`_latest_mark_hash` 通道兜底/`release_policy_parameters` 在；上游 `TOOL_META_KEY` 幂等守卫/`read_file_contract` 在。
  - `token_usage_middleware.py`：本地 timing 三函数 + wrap 方法在；上游 `_attribute_completed_subagent_usage` + `CompletedSubagentUsageMiddleware` 在，`_apply` 使用共享 helper。
  - `tool_error_handling_middleware.py`：本地 PATCH-020 ContextVar 与过滤函数/两处 `compose_with_extensions` 后置过滤在；上游 #6935 移除子代理 policy 中间件、`skill_authorization`/`user_id`、`TOOL_META_KEY` 等新行为在。
  - `executor.py`：本地 PATCH-028/040 缝与收割在；上游 `update_knowledge_sources`、Layer-1 declared tool 授权、`cleanup_execution`/lease 新 API、`CancelledError` 处理在；无重复/漏块（`snapshot_retrieval_receipts` 与 `update_knowledge_sources` 分列；`cleanup_execution` 唯一）。
- identical-block 复核：`thread_state.py` 两个 reducer 共享尾行 `return merged` 已分别归属两个函数；`executor.py` cleanup 尾段仅保留上游 `cleanup_execution` 一份并嵌入本地收割；未出现去重丢块。

### 11.4 验证方法与证据

- **真树静态验证全过**：本批 7 个 harness .py + 2 个直接测试 .py `python3 -m py_compile` 通过（9/9）；主仓 venv `ruff check` 与 `ruff format --check` 9/9 通过；`python3 scripts/test_inventory.py` 运行 rc=0（删除 `test_tool_policy.py` 后无 tracked 变更）。
- **真树窄测试阻断（合并中期预期态）**：`backend/pyproject.toml` UU 使 pytest 配置不可解析；`tests/conftest.py` autouse fixture 导入 UU 模块；直接以 PYTHONPATH 导入本批模块触发剩余 harness UU `deerflow/runtime/runs/manager.py` 冲突标记 SyntaxError。真树 UU 文件全部未改动。
- **隔离副本**（gitignored `dev-log/wave2d-verify/isolated/`，45M；真树零改动）：复制当前 worktree 的 `harness`/`extension-api`/`agentplatform-extension`/`app`/`tests`；对导入链上 8 个批外 harness UU .py 以 `:3`（上游）侧替代作验证条件（`models/factory.py`、`models/openai_codex_provider.py`、`runtime/events/store/{db,memory}.py`、`runtime/journal.py`、`runtime/runs/{manager,store/memory,worker}.py`）；`--noconftest` + 独立 `pytest.ini` + 由 HEAD `config.example.yaml` 生成的有效 `config.yaml`（真树 `config.example.yaml` 为 UU 含冲突标记，不能作为 YAML 源）；解释器 = 主仓 venv `/home/neowyh/iDeer/backend/.venv/bin/python`。副本测试侧适配（仅验证条件，不写入真树）：`test_thread_state_reducers.py` 冲突并集（read_marks + tool_artifacts 两个测试方法）；`test_subagent_executor.py` 取 HEAD 侧并补上游异步化所需的 `time`/`Context` 导入、`_create_agent` 改 `asyncio.run`、fake agent 带 `get_graph`、fixture 预加载 `tool_error_handling_middleware`；`test_tool_policy.py` 副本删除。
- **运行结果**（均为隔离副本，`--noconftest`）：
  - `tests/unit/agentplatform/test_frozen_agent_inputs.py` + `test_frozen_skill_wiring.py`：**18 passed**（含改写的 allowed-tools metadata 回归、冻结 prompt/slash/flat-layout 回归）。
  - 批面洁净电池（`test_token_usage_middleware.py`、`test_lead_agent_prompt.py`、`test_lead_agent_edge_cases.py`、`test_lead_agent_prompt_additional_edge_cases.py`、`test_agent_bootstrap_seam.py`、`test_runtime_adapter.py`、`test_read_before_write_middleware.py`）：**318 passed / 2 failed**。失败分桶：
    1. `test_agent_bootstrap_seam.py::test_gateway_import_leaves_the_builtin_stock_and_registers_the_override`：子进程探针导入 `app.gateway.services` 命中批外孤立副本 `app/gateway/app.py` UU 冲突标记 SyntaxError（Wave 3 范围；非本批代码）。
    2. `test_runtime_adapter.py::test_canonical_factory_adds_executable_local_tools`：上游 v2.2.0 `get_available_tools` 新增无条件 `inspect_run_status` 工具，本地测试期望精确 `["write_file", "local.files.read"]` 未含之（上游新行为 × 本地测试适配，批外，待测试对齐批）。
  - 额外洁净电池（`test_middleware_release_policy.py`、`test_retrieval_receipts.py`、`test_agent_assembly_descriptor.py`、`test_tool_assembler.py`）：**173 passed**（`test_retrieval_receipts.py` 含 PATCH-028 委托谱系回归）。
  - `tests/unit/runtime/test_thread_state_reducers.py`（副本并集冲突）：**59 passed**。
  - `tests/unit/gateway/test_subagent_executor.py`（副本 HEAD 侧 + 披露性 async/fixture 适配）：**301 passed**（含 `TestCreateAgent::test_registry_seam_appends_pending_middlewares_after_upstream_chain` 1 passed；`test_execute_async_timeout_terminalizes_before_slow_stream_cleanup` 在 `current_retrieval_receipts` 守卫修复后通过）。
  - `test_lead_agent_skills.py`：关键用例 `test_make_lead_agent_custom_skill_allowlist_does_not_activate_tool_policy` 单独运行 1 passed；另一用例因 `--noconftest` 缺失 `freeze_checkpoint_channel_mode` autouse 重置（MagicMock 模式比较）为环境性失败；`test_canonical_agent_run.py`/`test_canonical_prep_single_pass.py`/`test_context_compaction.py` 收集被批外 UU 阻断（`app/gateway/app.py`、`test_context_compaction.py` UU）。
- **证据/日志**：`dev-log/wave2d-verify/`（隔离副本、`config.yaml`；日志 `dev-log/wave2d-verify/logs/{frozen-tests,thread-state-reducers,subagent-executor,batch-clean-battery,extra-clean-battery}.log`）。

### 11.5 待定 / 跨批移交

1. **真树窄测试复验**：待 `backend/pyproject.toml`、`tests/conftest.py`/`app.gateway` UU、剩余 harness UU（`models/factory.py`、`openai_codex_provider.py`、`runtime/journal.py`、`runtime/runs/*`、`runtime/events/store/*`）及邻接 UU 测试解决（Wave 2/3/4）后复跑。
2. **UU 测试文件未处置（范围纪律）**：`backend/tests/unit/runtime/test_thread_state_reducers.py`（1 处加性测试冲突）、`backend/tests/unit/runtime/test_context_compaction.py`、`backend/tests/unit/gateway/test_subagent_executor.py`（2 处：导入并集 + 本地/上游测试大块布局冲突；本地 seam 测试需适配上游 async `_create_agent` 与 fake agent `get_graph`，fixture 需预加载 `tool_error_handling_middleware`）保留 UU 未动；`test_token_usage_middleware.py` 根布局 UU 维持 Wave 4 布局簇。
3. **上游新行为 × 本地测试适配（批外）**：`test_runtime_adapter.py::test_canonical_factory_adds_executable_local_tools` 需纳入上游新 `inspect_run_status` 工具断言；`test_agent_bootstrap_seam.py` gateway-import 子进程探针待 `app/gateway/app.py` 解决后复跑。
4. **#6935 残留引用**：本批 7 文件 grep `skill_tool_policy_middleware\|SkillToolPolicyMiddleware\|skills.tool_policy` 零命中；直接测试侧已清理 `test_frozen_skill_wiring.py`/`test_frozen_agent_inputs.py` 并删除 `test_tool_policy.py`；树内仅余 `runtime/secret_context.py::SKILL_TOOL_POLICY_DECISION_CONTEXT_KEY` 及其断言（上游 v2.2.0 仍保留该清理键/测试，非死引用），以及 Wave 2-a 文件 `tests/unit/extensions/test_extension_ordering.py:108` 中一处历史注释提及（非导入/非行为，本批未动）。`skill_tool_policy_middleware.py`/`skills/tool_policy.py` 已由上游 staged 删除（Decision 7 A，不复活）。
5. **冻结 allowed-tools 语义变更**：`agent.py` frozen 分支不再按技能 allowed-tools 过滤已装配工具（Decision 7 A）；冻结工具权限继续由 `effective_tool_groups`（agent config ∩ runner groups）+ authz 承担；`test_frozen_agent_inputs.py` 已改钉元数据语义，`test_frozen_skill_wiring.py` 保留 slash/prompt 冻结回归。若后续业务要求保留 frozen allowed-tools 限制，需要重新裁决（记录为待定，不自行恢复）。
6. **台账/记录**：`UPSTREAM_PATCH_LEDGER.md` 已附 Wave 2-d 注记（PATCH-010/020/028/040/041/046/048/050/052/053/055），`upstream_baseline` pin 与 `file_budget` 未动；PATCH-048/055 JSON `paths` 中已删路径待 Wave 5 重锚 `58fc5bd5` 后清理。
7. **剩余未解冲突**：345 → **338**（本批解 7 个 UU .py；直接测试均为非 UU 洁净文件，`test_tool_policy.py` 删除不改变 UU 计数）。

## §12 Wave 2-e 执行记录（2026-12-23，合并进行中态，未提交）

任务面：handoff `wave2e-runtime-models.md`——Runtime 与 Models 收尾 9 文件语义合并（PATCH-009/013/025/026/027/051；PATCH-013 按上游 v2.2.0 等价退休；PATCH-025/026/027/051 保留；4 文件零本地差异逐字收上游）、Gate A 暗冲突核对、窄测试隔离副本验证、`git add` 与台账/记录/document-policy 更新。其余未解冲突未动。

### 12.1 逐路径处置表（9 文件，全部已 staged）

| 路径 | 处置 | 依据与要点 |
| --- | --- | --- |
| `backend/packages/harness/deerflow/runtime/AGENTS.md` | 逐字取上游 v2.2.0（1 冲突） | `git diff 345f08be..HEAD -- <path>` 为空（本地对钉住基线零差异，仅 v2.1.0 共同演进）；保留上游新增 Run-event read identity / In-memory RunEvent snapshot ownership 段与既有 Event-store mutation fence 段。 |
| `backend/packages/harness/deerflow/runtime/events/store/db.py` | 逐字取上游 v2.2.0（5 冲突） | 本地对 `345f08be` 零差异；吸收上游 v2.2.0 新事件账本语义：线程 mutation fence、`RunRepository._next_change_seq` + `_invalidate_evidence`、`RunEventThreadSeqRow` 水位线（`_raise_seq_watermark`/`_max_seq_for_thread`）、`evidence_receipt`、`content_sha256`、`put_if_absent` lifecycle guard、owner-scoped 删除/失效、`after_seq`/`event_types is not None` 过滤；无本地逻辑可保留。 |
| `backend/packages/harness/deerflow/runtime/events/store/memory.py` | 逐字取上游 v2.2.0（1 冲突） | 本地对 `345f08be` 零差异；吸收上游快照隔离（admission `deepcopy(content/metadata)`、读写 detached snapshot）、每线程 `_get_mutation_lock` 与 `put_if_absent` lifecycle guard、`user_id` parity、`delete_by_*` 加锁、`after_seq` 分页。 |
| `backend/packages/harness/deerflow/runtime/runs/store/memory.py` | 逐字取上游 v2.2.0（1 冲突） | 本地对 `345f08be` 零差异；吸收上游 `update_run_completion(require_terminal, owner_worker_id, goal_verdict)`、`update_status(goal_verdict/owner_worker_id)` 护栏、`list_by_thread_created_at`/`canonical_run_created_at`、change_seq/evidence 字段与深拷贝。 |
| `backend/packages/harness/deerflow/runtime/journal.py` | 语义并集（4 冲突） | 基底 = 上游 v2.2.0（P0 per-call telemetry `_capture_start_telemetry`/`_end_telemetry`/`_error_telemetry`、`_llm_start_telemetry`、skill usage snapshot/reconcile、owned writes/quarantine、`finish_evidence` 前置管线等）。**保留 PATCH-026**：`ensure_trace_id` 导入与 `self._trace_id`、`_llm_first_token_run_ids`、`on_llm_new_token` 首非空 token `first_token_timing` 日志（不缓存 token 块）、`on_llm_error` discard；`on_llm_error` 合并为 `rid` 维度 pop start time + discard first-token + 上游 `_error_telemetry`；docstring 合并两侧语义。 |
| `backend/packages/harness/deerflow/runtime/runs/manager.py` | 上游基底 + 保留 PATCH-027 `persist_current_record`（5 冲突） | **PATCH-013 退休**：上游 v2.2.0 `create_or_reject` / `_admit_thread_operation` 原生声明 `run_id: str | None = None`（并新增 `evidence_origin`/`evidence_agent_id`/`idempotency_request`/`execution_fence`），body `run_id = run_id or str(uuid.uuid4())` 原样落库，本地 3 处 `run_id` 差异全被原生参数吸收（见 §12.2）。本地未登记 `renewal_timeout` 晚到成功护栏亦被上游新 `_renew_one_lease` 超集吸收（`asyncio.wait(timeout=deadline)` + `not done` cancel/fence + `loop.time() >= deadline` fence）。保留 PATCH-027 `persist_current_record`（紧跟上游 `persist_current_status`，调用 `_persist_to_store(record)`）；其余 4 冲突取上游。 |
| `backend/packages/harness/deerflow/runtime/runs/worker.py` | 上游 `finalize()` 重构基底 + 重放 PATCH-027 证据归档缝（1 大冲突） | 上游 v2.2.0 将收尾整体重构为 `finally: async def finalize()`（含终态证据 `journal.finish_evidence` / `run_manager.seal_completed_evidence` / 终态流授权发布），整块取上游。**保留 PATCH-027**：扩展导入并集 `resolve_runtime_evidence_hooks`；在 `finalize()` 内 `ctx.on_run_completed` 之后、`task_info` task-stop 之前插回 `resolve_runtime_evidence_hooks(extensions)` → `record.metadata["run_evidence"]`（`archive_status=archived`，`persist_current_record` 失败改 `failed`）。上游新终态证据封账与本地 `RuntimeEvidenceHooks` 归档正交，移除条件未满足 → keep。 |
| `backend/packages/harness/deerflow/models/factory.py` | 上游基底 + 保留 PATCH-051（1 冲突仅 import） | 基底取上游 v2.2.0（reasoning contract / `_MODEL_METADATA_FIELDS` / `_merge_thinking_payload` / `_apply_legacy_thinking_settings` / contract settings / `request_admission` / `use_responses_api` / `stream_chunk_timeout` 等）。**保留 PATCH-051**：`from collections.abc import Mapping`、`_DEFAULT_MAX_TOKENS=16384`、`_MIN_CONTEXT_WINDOW_FOR_DEFAULT_MAX_TOKENS`、`_should_apply_default_max_tokens`、`_profile_positive_int`、`_default_max_tokens_for_model`、`_apply_context_window_profile`、`_apply_default_max_tokens`（构造后 profile 感知钳位/保留原生/小窗口跳过），并在 `_apply_context_window_profile` 之后调用 `_apply_default_max_tokens(...)`。 |
| `backend/packages/harness/deerflow/models/openai_codex_provider.py` | 上游基底 + 保留 PATCH-025（2 冲突） | 基底取上游 v2.2.0（retry-after/`_calc_backoff_ms`、`_convert_tool_choice`/`_validate_tool_choice`、tool `strict` 透传、空 `call_id` 丢弃、`response.failed`/`response.incomplete`/`error` 事件、`response.completed` 后 break、`RequestAdmission` 禁重试、`bind_tools` 新语义等）。**保留 PATCH-025**：`_safe_error_detail`（drain 流式 error response、键白名单、500 字符截断去换行）与 `_call_codex_api` `HTTPStatusError` 分支 `status/request_id/detail` 拒绝告警日志（位于重试判断之前，不改变上游 backoff）。 |

### 12.2 补丁台账处置（详见 `UPSTREAM_PATCH_LEDGER.md`）

- **PATCH-013 retired（closed 2026-12-23，Wave 2-e）**：上游 v2.2.0 原生 `create_or_reject(..., run_id=None)` 与 `_admit_thread_operation(..., run_id=None)` 接受调用方提供 id（且新增 `evidence_origin`/`evidence_agent_id`/`idempotency_request`/`execution_fence`），本地 `run_id` 参数 3 处差异全部被吸收；合并结果 manager 仅余 PATCH-027 `persist_current_record` 一处本地差异。结构化注册表条目删除、prose 行记录上游等价证据；`upstream_baseline` pin（`345f08be...`）与 `file_budget`（66）未动。同时记录本地未登记 `renewal_timeout` 晚到成功护栏被上游 `_renew_one_lease` deadline 超集吸收。
- **PATCH-025 / PATCH-026 / PATCH-027 / PATCH-051**：移除条件均未满足（上游无等价有界错误详情+拒绝日志 / 首 token TTFT / `RuntimeEvidenceHooks` 归档缝 / profile 感知 `min_tokens` 保底与 `max_tokens=16384` 默认）→ **keep**，台账 prose 与 `current_verification` 注记已随批更新（PATCH-025/026/027 为 historical 仅 prose；PATCH-051 结构化 `result` 附 Wave 2-e 注记）。
- **PATCH-009**：本补丁文件 `persistence/models/workflow_v2.py` 不在本批 9 文件范围（未改动，未重新复评）；本批 `runtime/events/store/{db,memory}.py`、`runtime/runs/store/memory.py`、`runtime/journal.py`、`runtime/AGENTS.md` 对钉住基线本地差异为零，事件账本/快照隔离/序列水位线等语义随上游 v2.2.0 全收。台账 PATCH-009 行附注记，移除条件状态不变（keep）。
- **台账/记录**：`UPSTREAM_PATCH_LEDGER.md`（PATCH-013 JSON 条目删除 + 行 closed；PATCH-009/025/026/027/051 附 Wave 2-e 注记）；本目录 `CONFLICT_LEDGER.md` §12；`WORKING_POINTER.md`（Wave 2 完成/Wave 3 入口）；`document-policy.json` 指纹同批刷新。

### 12.3 Gate A 暗冲突并集核对

- `DARK_CONFLICTS.txt` 中本批 5 文件为 `CONFLICT`：`models/factory.py:118`、`models/openai_codex_provider.py:119`、`runtime/journal.py:125`、`runtime/runs/manager.py:126`、`runtime/runs/worker.py:127`；无 `AUTO-MERGED` 条目。其余 4 文件（`runtime/AGENTS.md`、`runtime/events/store/{db,memory}.py`、`runtime/runs/store/memory.py`）不在暗冲突列表且对 `345f08be` 本地零差异，逐字取上游即无本地条款可丢失。仍逐文件做三方核验（`stage1` 合并基/`stage2` HEAD/`stage3` v2.2.0 与解析结果）：
  - 5 个保留补丁文件解析后 `diff -u stage3 resolved` 只含预期本地差异：factory = import `Mapping` + PATCH-051 函数块/调用；codex = `_safe_error_detail` + 拒绝告警；journal = docstring/`ensure_trace_id`/`_trace_id`/`_llm_first_token_run_ids`/`on_llm_new_token`/`on_llm_error.discard`；manager = `persist_current_record`；worker = `resolve_runtime_evidence_hooks` 导入 + evidence hook。无上游新增丢失。
  - 本地新增行逐行复核：`baseline(345f08be) → stage2(HEAD)` 新增语义行均保留，仅 4 处有意差异：codex import 采用上游单行格式（名称全保留）、journal `discard(str(run_id))`→`discard(rid)`（同义）、manager PATCH-013 `run_id` 3 处（退休吸收）、manager `renewal_timeout` 护栏（上游超集吸收）。无 identical-block 去重丢失（每处本地新增与上游新增分列/并集保留）。
  - 4 个零差异文件解析结果与 `stage3` 逐字节一致；`runtime/AGENTS.md` 含 fence + read identity + snapshot ownership 三段。

### 12.4 验证方法与证据

- **真树静态验证**：9 文件零冲突标记（`<<<<<<<`/`=======`/`>>>>>>>` grep 无）；8 个 .py `python3 -m py_compile` 全过；主仓 venv `/home/neowyh/iDeer/backend/.venv/bin/ruff check` 与 `ruff format --check` 8/8 通过；`git diff` 确认 9 文件均为本批预期改动。
- **隔离副本**：`dev-log/wave2e-verify/isolated/`（gitignored，复制前序 Wave 2-d 隔离副本后以当前 worktree 的完整 `harness` 覆盖，harness 内已零冲突）；`--noconftest` + `pytest.ini` + `DEER_FLOW_PROJECT_ROOT`/`DEER_FLOW_CONFIG_PATH`；副本验证 disclosures（仅隔离副本，不入真树）：(a) `dev-log/wave2e-verify/app -> isolated/app` 符号链接恢复 `alembic.ini` 相对 `version_locations` 深度；(b) `tests/_user_ctx_plugin.py` 复刻 conftest autouse `_auto_user_context`（`--noconftest` 环境缺口）；(c) 上游根布局测试由 `git show 58fc5bd5:backend/tests/<file>` 提取至 `tests/upstream_root/`；(d) 本地 UU 直接测试在副本内做并集解析仅用于验证；(e) wizard 测试将仓库 `scripts/` 加入 PYTHONPATH。解释器 `/home/neowyh/iDeer/backend/.venv/bin/python`。
- **隔离副本结果**（日志 `dev-log/wave2e-verify/logs-*.log`）：
  - 事件账本（上游根布局）：`test_run_event_store.py` + `_by_run_index` + `_cursor_window` + `_filter` + `_pagination` + `test_db_event_store_lock_lifecycle.py` **171 passed**；旧分层 `test_run_event_store_filter.py` 10 passed（含 plugin）；`test_event_store_db_edge_cases.py` 19 passed、`test_run_event_store_pagination.py` 6 passed；上游 `test_memory_run_event_snapshot_isolation.py` 12 passed。
  - journal：`tests/unit/runtime/test_run_journal.py` **162 passed**（含本地 `test_on_llm_new_token_logs_only_first_non_empty_token` 单独验证 1 passed）。
  - manager/worker：`test_run_manager.py` **130 passed**；`test_run_worker.py` **56 passed**；`test_run_worker_finalization_cancellation.py` **15 passed**；`test_run_worker_sync_checkpointer_cancellation.py` **2 passed**；`test_run_worker_delivery.py` 并集 **30 passed**（含本地 `test_retrieval_evidence_is_persisted_with_terminal_run`）、上游根 **29 passed**。
  - models：`test_model_factory.py` 并集 **206 passed**（204 + wizard 2 条在 scripts PYTHONPATH 下补跑通过）；`test_codex_provider.py` 本地并集 **47 passed**、上游根 **45 passed**；codex 聚焦套件（`test_openai_codex_provider.py` + `test_codex_retry_after.py` + `test_codex_stream_terminal_events.py` + `test_codex_tool_choice.py` + `test_codex_tool_strict.py`）**324 passed / 3 failed**。
- **失败分桶（均非本批 9 文件代码缺陷）**：
  1. **上游新行为 × 本地旧布局测试过期**：`tests/unit/models/test_openai_codex_provider.py` 3 failed——2 条断言旧 `_call_codex_api(...tools=...)` 不含上游新 `tool_choice=None` 参数；1 条 `MagicMock` response headers 被上游 `_retry_after_ms` 读成 1ms（旧测试未适配新 retry-after 逻辑）。上游根 `test_codex_provider.py` 45 passed 覆盖新行为。
  2. **上游新行为 × 本地旧布局 FakeSession 缺少 `bind`**：旧分层 `test_run_event_store.py` 2 failed（`TestDbRunEventStore.test_delete_by_*_takes_postgres_advisory_lock` 的 `FakeSession` 无 `.bind`，上游 `_next_change_seq` 需要 `session.bind.dialect`）；旧分层 `test_db_event_store_lock_lifecycle.py` 同因挂起（等待 `scalar_started` 永不触发）；上游根布局同名文件 FakeSession 带 `bind` 且 **171 passed**（含 lock lifecycle 3 passed）。
  3. **隔离副本环境缺口**：`--noconftest` 下无 `_auto_user_context` 导致首次 `test_run_event_store_filter.py` 3 failed；加 plugin 后 10 passed；上条已分桶。`wizard` 模块位于仓库 `scripts/wizard`，加 path 后 2 passed。
- **未改动真树 UU 直接测试**（范围纪律）：`backend/tests/unit/models/test_codex_provider.py`、`backend/tests/unit/models/test_model_factory.py`、`backend/tests/unit/agentplatform/test_run_worker_delivery.py`、`backend/tests/unit/runtime/test_run_event_store.py` 仍保留 UU 未 staged；验证仅在隔离副本进行。

### 12.5 待定 / 跨批移交

1. **剩余未解冲突**：338 → **329**（本批解 9 个 harness UU 文件并 staged；harness 内 UU 清零）。剩余集中 gateway/channels/agents/frontend/scripts/docs 与 `backend/pyproject.toml`/`uv.lock` 等。
2. **UU 直接测试待后续批/Wave 4**：上述 4 个 UU 测试文件（codex provider / model factory / run worker delivery / run event store）未动；Wave 4 布局归一（Decision 3）时按其上游根布局合并并适配。
3. **上游新行为 × 旧本地干净测试适配**：`backend/tests/unit/models/test_openai_codex_provider.py` 3 条（`tool_choice=None` 断言 ×2、MagicMock retry-after ×1）；旧分层 `backend/tests/unit/runtime/test_db_event_store_lock_lifecycle.py`（FakeSession 缺 `bind`，运行会挂起）与 `test_run_event_store.py` 2 条 postgres fake session 缺 `bind`。上游根布局等价测试均通过；留待测试适配批，不修改本批 9 文件语义。
4. **真树窄测试复验**：仍受 `backend/pyproject.toml` UU、`tests/conftest.py` autouse 导入链（`app/gateway/*` 等 Wave 3 UU）阻断；待 Wave 3/4 后复跑本批 Node 面。
5. **台账/记录**：PATCH-013 已退休并删 JSON 条目；`upstream_baseline` pin 与 `file_budget` 未动；Wave 5 重锚 `58fc5bd5` 后重算。`document-policy.json` 已同批刷新 `CONFLICT_LEDGER.md`/`WORKING_POINTER.md`（inventory.files）与 `UPSTREAM_PATCH_LEDGER.md`（supplements.files）指纹。

## §13 Wave 3-a 执行记录（2026-12-23，合并进行中态，未提交）

任务面：handoff `wave3a-gateway-auth.md`——Gateway 控制面 Auth/RBAC 与核心 15 文件语义合并（安全/授权门禁只可被上游功能穿过不可绕过）、Gate A 12 个 gateway 暗冲突逐文件核对、`git add`、台账/记录/document-policy 指纹更新。其余未解冲突未动；未 commit / 未 `merge --continue` / 未推送。

### 13.1 逐路径处置表（15 文件，全部已 staged）

| 路径 | 处置 | 依据与要点 |
| --- | --- | --- |
| `backend/app/gateway/AGENTS.md` | 并集（本地基底 + 上游 v2.2.0 新事实） | 本地 406 行版式/规则为准（本地所有区 guidance、精简路由清单），合入上游 v2.2.0 新段：外部输入拒绝 `sandbox/thread_data/viewed_images/goal_outcome`、Studio 创建元数据、Capability Center `business` 适配器、Memory shutdown `await_drained`、`persistent_writes.run_drained_write`、`hold_sandbox_shutdown_ownership`/MCP/sandbox 关闭顺序、checkpoint retention 边界、OIDC query/502、Managed Models / Thread Activity / Knowledge 条目、`Route and skill authorization` 与 `Web model provider presets` 两节，并把 readiness 与 `BusyThreadConflict` 描述更新为上游 v2.2.0 语义。`CLAUDE.md` 镜像刷新留给 guidance 同步（批外，本批仅列 15 文件）。 |
| `backend/app/gateway/app.py` | 语义合并（11 冲突） | 保留本地 `_extension_principal`/`_configure_extensions`（含 `skills.router` 已由 v2.1.0 挂载、`integrations.router`/`scheduled_tasks.router` 本地挂载）、D4 决定（**不挂载** `agents.router`/`subagents.router`，`browser`/`console` 维持未挂载）、企业路由与资源种子/对账、desktop/device 中间件、T1/T2 时序、`close_oidc_service`、`run_skill_view_gc_loop`、本地 readiness 配置。吸收上游：`_configure_extensions` 的 plugin authz resolvers、`_resolve_extension_run_evidence_reader`（修正为调用本地 `_extension_principal`）、`/health/ready` + `readiness_payload`、`thread_activity` 与 `skill_mutations` 路由单次挂载（去重 `skills`/`integrations`/`scheduled_tasks`）、OIDC/notification-delivery/MCP task/trash/credentials cipher 启动面、`_shutdown_scheduled_task_service`/`_shutdown_subagent_batch_service`/browser-session bounded close、`_shutdown_memory_backend`（`retrieval_warm_finished=True`，本地无 warm task）、`hold_sandbox_shutdown_ownership`。修正 `_resolve_extension_principal` 未定义引用。 |
| `backend/app/gateway/auth/config.py` | 语义合并（1 冲突） | 保留本地 P2-AUTH-02 生产环境必须显式 `AUTH_JWT_SECRET`（`is_explicit_production_environment`）与本地 env/告警语义；吸收上游 `read_or_create_secret_file` 原子独占创建（多 worker 冷启动一致），保留本地错误提示范围。 |
| `backend/app/gateway/auth/local_provider.py` | 并集（1 冲突） | 同时保留本地 `create_oauth_user` 与上游 `create_first_admin`（原子首管理员）；`authenticate` 保留本地 disabled 拒绝（`users.disabled` 语义）。 |
| `backend/app/gateway/auth/models.py` | 并集（2 冲突） | `User.system_role` 取上游 `str`（RFC #4063 gap 2 自定义角色/配置角色可写）并兼容本地 RBAC 角色值（`viewer/department_admin/super_admin/admin`）；`UserResponse` 保留本地 `department_id` + 上游 `disabled` 与 `system_role: str`；保留 `permissions`/`needs_setup`。 |
| `backend/app/gateway/auth/repositories/sqlite.py` | 语义合并（1 冲突 + 兼容修正） | 基底取上游 v2.2.0：`create_first_admin` 原子 claim（SQLite `BEGIN IMMEDIATE`/PG advisory xact lock）、`update_system_role`/`set_disabled` 串行化与 last-admin 守卫、`update_user` 字段 scoped（角色/disabled 不被密码写覆盖）、`list_user_ids`/`list_users`/`disabled` 映射。保留本地兼容：`existing_id` 非字符串/空驱动的轻量 double 兼容、email 查询 `scalars().first()` 回退、并扩展 `_raise_user_integrity_conflict` 同时覆盖 flush 与 commit（测试替身）。`_row_to_user` `disabled=bool(...)` 兼容旧测试行。 |
| `backend/app/gateway/auth_middleware.py` | 语义合并（2 冲突） | 保留本地 T1 auth 计时日志、设备凭据路由豁免、public path 段边界（01-L1）、`resolve_platform_identity` fail-closed + auth-disabled session 兼容、PAT scope 交集、`AuthContext` 断言；吸收上游内部 token 的 owner header 解析（`get_internal_user(owner_user_id=...)`）与 owner `disabled` 401 `ACCOUNT_DISABLED` 拦截（#3462 gap 3），保留本地 `time` 导入。 |
| `backend/app/gateway/authz.py` | 语义合并（8 冲突） | 保留本地 RBAC/平台身份：`resolve_route_permissions` 的 `platform_role` 参数与 users_ext 语义、`_route_authz_context(platform_role)`、`resolve_platform_identity`、`resolve_route_permissions_for_request`（适配本地 platform 身份解析与 auth-disabled session 豁免）、本地 `_get_cached_route_provider` 签名缓存（保留 01-L3 不使用 `id(config)` 快路径）、PAT/部门/角色 helper、本地 `Permissions.ASSISTANTS_READ`/`MODELS_READ`。吸收上游：`MEMORY_READ/WRITE`、`AGENTS_READ/WRITE`、`assignable_role_names`、`_route_authorization_config_async`、`resolve_model_authorization`/`authorize_model_use`/`resolve_skill_authorization`、插件授权解析面（`resolve_plugin_authorization`/`aresolve_plugin_authorization`/`authorize_plugin_action_for_request`）与 `require_permission` wrapper 的 `bound` 位置参数恢复；消除重复 `_route_authz_context`。 |
| `backend/app/gateway/csrf_middleware.py` | 语义合并（1 冲突） | 保留本地 CSRF/设备凭据豁免/Origin/secure-cookie 逻辑；吸收上游 #6076 `constant_time_equals` 替换 `secrets.compare_digest`（非 ASCII token 不再 500）。 |
| `backend/app/gateway/deps.py` | 语义合并（2 冲突） | 保留本地 `_compose_on_run_completed`（scheduled task handler + run-skill-view 清理，异常隔离）作为 `RunContext.on_run_completed`；吸收上游 `on_run_admitted=_run_admission_hook(checkpointer)`（checkpoint retention fence）与 `_selected_checkpoint_ids` / `_run_completion_hook`（后两者供上游测试/其它调用），保留上游/本地其余多实例/leader lease/credentials 检查。 |
| `backend/app/gateway/internal_auth.py` | 语义合并（1 冲突） | 保留本地 `_get_internal_token` 优先级（`DEER_FLOW_INTERNAL_AUTH_TOKEN`/`IDEER_INTERNAL_AUTH_TOKEN` → JWT 派生 → 随机）、本地 header 兼容与 owner 解析；吸收上游 #6076 `constant_time_equals` 校验（非 ASCII 不抛错）。 |
| `backend/app/gateway/utils.py` | 并集（2 冲突） | 保留本地 `ResourceMetadataStore` + `sanitize_log_param`；加入上游 `constant_time_equals`（hmac compare UTF-8 surrogatepass）。 |
| `backend/app/gateway/services.py` | 语义合并（21 冲突，最大面） | 以本地 canonical run 准备链为基底：`_install_canonical_agent_bootstrap()`/`_install_run_skill_view_resolver()`、`prepare_run`（canonical resource/factory/run_id、evidence binding、memory preload）、evidence 栈（`bind_run_evidence`/`bind_receipt_archiver`/`bind_canonical_run_subagent_scope`）、`_ensure_thread_metadata`（code_package 元数据 + 上游 incarnation/title）、本地知识/审批/上下文注入链、`cancel` permission 门禁、idempotency、scheduler/内部 owner 归因、local `run_preparation` 与 `first_token_timing` 保留。适配并吸收上游 v2.2.0：`normalize_input` 强校验（server-owned channels/goal/system-dev 拒绝）、`_assign_missing_run_input_message_ids`、`_run_idempotency_request`/`_legacy_stored_idempotency_request`、`RunIdempotency*`/`BusyThreadConflict`、`evidence_origin`/`evidence_agent_id`/`execution_fence`、`start_producer_lease`/`transfer_producer_lease`/`abort_producer_lease`、knowledge_scope 恢复/admission/thread binding（`_recover_run_knowledge_scope`/`admit_message_knowledge_scope`）、`config.client`/locale/model-selection context 净化、`_admit_scheduler_metadata`/scheduler capability、`thread_access_allowed` 线程所有权门禁、`disabled` owner 401、incarnation 传递、`launch_scheduled_thread_run` 新签名/稳定 message id/`SCHEDULED_ORIGIN_KEY`/`scheduled_task_runtime`/`evidence_origin="scheduled"` 与遗留 `auth_token` 拒绝、`sse_consumer` 上游新 stream-recovery/lease 协议、`serialize_wait_run_status`；清理重复 helper/冲突残留。 |
| `backend/app/gateway/upload_ingestion.py` | 语义合并（3 冲突） | 基底取上游 v2.2.0 取消安全 FD 所有权/companion 注册/`await_drained`/abort 链；保留本地两项：`virtual_path = uploads.upload_virtual_path(safe_filename)` 置于 unsafe-path 异常包络内（失败记 skipped 而非整请求失败），并发 sandbox sync（`SANDBOX_SYNC_CONCURRENCY` semaphore + gather 抛首个 `BaseException`）；`_written_paths` 归 publish 单一所有权、companion register 保持在 sync 之后。 |
| `backend/app/mcp_tasks/service.py` | 语义合并（1 冲突） | 基于上游 v2.2.0 重写（`_stopping_task`/deadline drain、`wait_for_task_until`、`_ClaimOwner`/batch/control lease 上下文、claim/cancel 安全）；保留本地 03-L8 `stop()` 取消并 await 补偿任务 + 清空集合（且 poller 为 None 时也执行）。 |

**安全/授权保留清单（Gate A）**：本地 RBAC/部门与 `users_ext` fail-closed、viewer 只读集、PAT 允许路由/scope 交集与 non-admin 投影、Issue #98 桌面登录错误码白名单（`error_codes.py` 与 `app.py` `_http_exception_payload` 未回归）、`users.disabled` 拦截（D1/owner header/PAT/认证中间件/平台身份）、内部认证 owner 解析、CSRF/Origin/设备凭据豁免、canonical run 准备链与 evidence 栈、`/api/resources` 路由、D4 agents/subagents 不挂载均保留。

### 13.2 Gate A 暗冲突（12 个 gateway AUTO-MERGED 文件）逐文件核对

`DARK_CONFLICTS.txt` gateway 区 12 个 `AUTO-MERGED`：`auth/errors.py`、`auth/oidc.py`、`auth/pat.py`、`auth/user_provisioning.py`、`github/run_policy.py`、`routers/{agents,browser,channels,console,features,runs,subagents}.py`（`extensions/gateway.py` 属 harness 上游区，不属本批）；逐文件对照 `HEAD`(develop)×`MERGE_HEAD`(v2.2.0)×合并结果，确认无本地语义丢失且上游 v2.2.0 增量已吸收：

| 文件 | 本地保留（示例） | 上游 v2.2.0 吸收（示例） | 结果 |
| --- | --- | --- | --- |
| `auth/errors.py` | `USER_DISABLED="user_disabled"` | `ACCOUNT_DISABLED="account_disabled"` | 并集保留 |
| `auth/oidc.py` | `discover(..., force_refresh=)` 缓存绕过 | `_json_object` 校验/`OIDCError`、query 参数保留、`urlsplit/urlunsplit`、`constant_time_equals` | 并集保留 |
| `auth/pat.py` | 本地 PAT scopes `assistants:read`/`models:read`（+白名单） | disabled 用户 401、上游新增 routes/scopes 说明与 default-deny、常量时间 | 并集保留 |
| `auth/user_provisioning.py` | RBAC `create_auth_user_with_rbac`/`UserRole`/`super_admin` 分支、`get_session_factory` | disabled 账号 403 拦截、上游 OAuth 流程更新 | 并集保留 |
| `github/run_policy.py` | 本地测试路径文档更新 | `interaction_mode="webhook"`、上游策略语义 | 并集保留 |
| `routers/agents.py` | 本地 D4 挂载说明（不挂载）、`backend/scripts/migrate_user_isolation.py` 路径修正 | knowledge_scope、permission 导入、`persistent_writes`、上游 agent CRUD 演进 | 并集保留 |
| `routers/browser.py` | `run_route_permissions`/设备/内部 caller 安全性、未挂载说明 | 上游 WebSocket auth disabled 校验、`Permissions`、`await_drained` | 并集保留 |
| `routers/channels.py` | 本地 `require_admin_user` 调用（合并为直接 detail） | leader lease 重启拒绝、上游渠道状态更新 | 并集保留 |
| `routers/console.py` | 未挂载说明 | 上游 usage-missing 计费语义（`_usage_is_missing`/`total_cost` null） | 并集保留 |
| `routers/features.py` | 本地 `knowledge` feature/`ConversationReferencesFeature`、`knowledge_tests` 等 | 上游 `KnowledgeBaseFeature`/`ScheduledTasksFeature`、`thread_activity_available`、`scheduler_tools_enabled` | 并集保留 |
| `routers/runs.py` | 本地 knowledge-base receipt 访问控制/RBAC 逻辑、`_restricted_receipt` | 上游 `serialize_wait_run_status`/`sse_headers`/`RunStatus` | 并集保留 |
| `routers/subagents.py` | 本地 D4 挂载说明、目录路径 | `persistent_writes` 包装（create/update/delete） | 并集保留 |

未对上述 12 文件做额外改写或删除；`git status` 无冲突标记（0 markers），自动合并结果保持双方内容。

### 13.3 验证方法与证据

- **静态**：本批 14 个 `.py` `python3 -m py_compile` 全过；主仓 venv `/home/neowyh/iDeer/backend/.venv/bin/ruff check` + `ruff format --check` 14 文件全过（`services.py` 等已格式化）。15 文件 grep 无冲突标记（`<<<<<<<`/`=======`/`>>>>>>>` 0）。
- **隔离窄测试（披露，仅在 `/tmp` 插件；不改真树 UU）**：因 `backend/pyproject.toml` UU 不可解析、`app/gateway/__init__.py`→`routers/auth.py` UU SyntaxError，使用 `-c /tmp/pytest_w3a.ini --noconftest` 及临时 plugin `gw_w3a_plugin.py`（注入 `app.gateway` package path 以避免 import 解析 UU 路由；补充 import `app.agentplatform.rbac_models`/`resource_models` 以注册 auth_middleware 测试的 DB 元数据）。命令：`cd backend && PYTHONPATH=.:packages/extension-api:packages/harness:packages/agentplatform-extension:.:/tmp /home/neowyh/iDeer/backend/.venv/bin/python -m pytest -c /tmp/pytest_w3a.ini --rootdir=. -p gw_w3a_plugin <files> -q --no-header --noconftest`。结果：
  - `tests/unit/gateway/test_authz.py` + `test_authz_context_projection.py`: **95 passed, 8 skipped**
  - `tests/unit/gateway/test_auth_repository_sqlite.py`: **17 passed**（修 bool disabled + commit-phase IntegrityError 兼容后）
  - `tests/unit/gateway/test_internal_auth.py` + `test_auth_errors.py`: **17 passed**
  - `tests/unit/gateway/test_csrf_middleware.py`: **19 passed**
  - `tests/unit/gateway/test_csrf_extended.py` + `test_internal_auth_edge_cases.py` + `test_deps_internal_auth_edge_cases.py`: **24 passed**
  - `tests/unit/gateway/test_auth_middleware.py`: **80 passed**（含 owner disabled 401 用例）
  - `tests/unit/gateway/test_first_token_timing.py`: **3 passed**
  - `tests/unit/gateway/test_conversation_references_context_channel.py`: **33 passed, 1 failed**——失败为动态加载 UU `tests/unit/gateway/test_gateway_services.py`（SyntaxError: conflict markers），非本批代码失败。
  - 合计 **288 passed / 8 skipped / 1 blocked-failure**。
  - 额外 services/context 邻近：`tests/test_model_selection.py` **33 passed**、`tests/test_ui_language_preference.py` **18 passed**、`tests/test_skill_usage.py` **40 passed**、`tests/test_run_origin.py` **29 passed / 7 failed**——7 失败均因 UU 导入链（`app.channels.store` SyntaxError、`app.gateway.routers.threads`/`router package` UU）；其中 `test_session_caller_cannot_forge_an_origin_in_body_metadata`、`test_scheduled_launch_stamps_run_and_fresh_thread`、`test_mcp_notification_launch_stamps_run_but_not_the_existing_thread` 经修复 `_execute_run` thread seed metadata 与 `RunCreateRequest` 共享导入后通过。
- **被 UU 阻断的窄测试（记录，不绕过）**：`tests/unit/gateway/test_auth_config.py`（UU SyntaxError）、`tests/unit/mcp_tasks/test_mcp_task_service.py`（UU SyntaxError）、`tests/test_upload_ingestion_cancellation.py` 与 `tests/unit/gateway/test_run_request_validation.py`（`app.gateway.routers.auth` UU SyntaxError；`routers/uploads.py` 亦 UU）、`tests/unit/gateway/test_gateway_services.py`、`test_evidence_mode.py`、`test_gateway_lifespan_shutdown.py`、`test_thread_runs_internal_scope.py` 等均保留 UU 未动（范围纪律）。待后续 Wave 3 路由冲突解决后复跑。

### 13.4 补丁台账

- `UPSTREAM_PATCH_LEDGER.md`：gateway 文件属 `PATH_POLICY` 区域 5（本地拥有 `backend/app/**` 网关语义合并子区），无 harness PATCH 行覆盖；本批仅对引用 gateway 组合点的 PATCH-041/047 行追加 Wave 3-a 注记（确认 `services.py` 顶部 `_install_canonical_agent_bootstrap()` / `_install_run_skill_view_resolver()` 调用点与 canonical run stack 保留）；`upstream_baseline` pin `345f08be...` 与 `file_budget` 66 未动。

### 13.5 待定 / 跨批移交

1. **剩余未解冲突**：329 → **314**（本批解 15 个 gateway/mcp_tasks UU 并 staged；未 commit / 未 `merge --continue`）。剩余集中在 gateway routers（`auth.py`、`uploads.py`、`threads.py`、`thread_runs.py`、`models.py`、`skills.py`、`suggestions.py`、`memory.py`）、channels、frontend、scripts/docs、`backend/pyproject.toml`/`uv.lock` 等。
2. **直接 UU 测试与测试基建**：`test_auth_config.py`、`test_mcp_task_service.py`、`test_gateway_services.py`、`test_evidence_mode.py`、`test_gateway_lifespan_shutdown.py`、`test_upload_ingestion_cancellation.py`、`test_run_request_validation.py` 等仍 UU/被 routers/auth.py UU 阻断；待路由冲突批与 Wave 4 布局归一后复跑并核对本批行为。
3. **`gateway/CLAUDE.md` 镜像**：仅本批 15 文件范围，不写不在范围的 AGENTS/CLAUDE 镜像；`sync_agent_guidance.py --write/--check` 待 guidance 文档批（当前工作树另有多组 UU AGENTS/CLAUDE 不在本批）统一刷新。`docs/governance/document-policy.json` 已同步本批 `CONFLICT_LEDGER.md`/`WORKING_POINTER.md`/`UPSTREAM_PATCH_LEDGER.md` 与 `backend/app/gateway/AGENTS.md`（inventory + guidance.bytes）指纹。
4. **需注意的合并取舍**：`authz.py` 保留本地 01-L3 签名缓存而非上游 `id(config)` 快路径；`auth_middleware.py` owner disabled 拦截采用上游新增并保留本地 auth-disabled 豁免；`services.py` 以上游 v2.2.0 `start_run` 新参数/幂等/知识范围/owner 门禁适配本地 `prepare_run` canonical 准备链（无显式 `run_after_metadata` 闭包，metadata 等待/incarnation 逻辑内嵌 `_execute_run`）；`app.py` D4 继续不挂载 agents/subagents，browser/console 维持未挂载；`skills`/`integrations`/`scheduled_tasks` 路由去重单次挂载。
5. **PostgreSQL 矩阵、全量 lane**：本批未执行（合并中 UU 阻断、仅窄测试隔离验证）；最终 `backend-standard`/`pr-standard` 待 Wave 3/4 收口后按路由执行。

## §14 Wave 3-b 执行记录（2026-12-23，合并进行中态，未提交）

任务面：handoff `wave3b-routers-channels-config.md`——Gateway routers 8 冲突文件、Channels 7 冲突文件（上游 v2.2.0 基底 + 票 61 五项核对）、config/helm/upgrade 三件套（Decision 8）、Gate A 暗冲突（gateway routers 7 + channels 4）、台账/记录/document-policy 同批更新。其余未解冲突未动；**未 commit / 未 `merge --continue` / 未推送 / 未改 develop**。本批共解 **21 个未解路径**（8 routers + 7 channels + config.example + scripts/config-upgrade + helm values/Chart/README + `backend/tests/unit/skills/test_skills_router_authz.py`），未解冲突 **314 → 293**。

### 14.1 Gateway routers 逐路径处置表（8 文件，全部 staged）

| 路径 | 处置 | 依据与要点 |
| --- | --- | --- |
| `backend/app/gateway/routers/auth.py` | 语义合并（4 冲突） | 保留本地 RBAC 首管理员初始化：`create_auth_user_with_rbac` + `users_ext` `super_admin` 原子计数（`BEGIN IMMEDIATE`/PG advisory lock；保留 `IntegrityError` 冲突归类）+ `_count_active_super_admin_users`（本地 RBAC 有效管理员优先，provider 计数 0 时回查 `users_ext`）+ `_seed_bundled_resources()`；`setup-status` 用本地计数并吸收上游 `asyncio.to_thread(_local_registration_enabled)`。吸收上游 `constant_time_equals`/`OIDCAuthConfig`/`LoginThrottleStore` 导入、`already_initialized` 409 快路径（复用本地计数）与 `raise ... from exc`。 |
| `backend/app/gateway/routers/memory.py` | 语义合并（14 冲突，上游 v2.2.0 基底） | 采用上游 `get_memory_manager`/agent-scope/`run_drained_write`/`_resolve_memory_user_id`（受信任内部 owner header + `make_safe_user_id`）/新 Fact/Manifest 字段/记忆配置 schema/`@require_permission("memory","read"/"write")` 统一门禁（本地 `require_role` 的否认集合等价：viewer 无 memory 权限）；保留本地 `_memory_config_response` legacy 顶层投影与 `MemoryConfigResponse` 兼容字段（本地契约测试 + 旧前端字段），`/config`、`/status` 均走该投影。**票 59 memory proxy 路径穿越修复不在本文件**：实际在 `frontend/src/app/api/memory/[...path]/route.ts`（上游仍无，留 Wave 4 死守；backend `routers/memory.py` 无文件代理路径）。**`/api/resources` 权威接口未动**。 |
| `backend/app/gateway/routers/models.py` | 语义合并（4 冲突） | 以上游 v2.2.0 新 API 为基底：`_resolve_bound_owner_for_model_list`、Reasoning capability contract/`_model_response`、`POST /models/resolve`、`resolve_model_authorization`/`authorize_model_use`、`@require_permission("models","read")`（本地保留，防无中间件直连）与内部 owner 过滤。新增传 `platform_role=platform_role_for_request(...)` 至 `resolve_model_authorization`/`authorize_model_use`（含 resolve 路径的 owner），保持本地 `users_ext` RBAC 语义。|
| `backend/app/gateway/routers/skills.py` | 语义合并（7 冲突） | 以上游 v2.2.0 基底：`_drain_skill_mutation`/`_publish_skills_cache_reset`、worker 线程加载 `_load_response_parts`/`_load_storage_and_skills`、`_filter_visible_skills`（list/list_custom/get_skill 全过滤 + 404 防存在性 oracle）、per-user toggle 状态与跨进程快照发布。保留本地 `apply_offline_skill_policy`（`_load_user_skills`、`_read_custom_skill_response` worker 加载、`update_skill` 加载路径）与 `_filter_visible_skills` 的 `platform_role` 传参。 |
| `backend/app/gateway/routers/suggestions.py` | 语义合并（1 冲突） | 保留本地 `_strip_think_blocks`/`create_chat_model`/`oneshot_llm`/`inject_langfuse_metadata` 与 `@require_permission("threads","read",owner_check=True)`；吸收上游 `authorize_model_use(... _is_internal_caller ...)` 模型使用门禁，并传 `platform_role_for_request`。 |
| `backend/app/gateway/routers/thread_runs.py` | 语义合并（15 冲突，最大面） | 保留本地：`RunCreateRequest(SharedRunCreateRequest)` + `code_package_id`、`first_user_message`/`last_assistant_message` + `_response_with_message_summary`（list_runs 摘要）、`list_thread_messages` 的 subagent-AI 隐藏 `message_filter`/legacy `ai_message` 反馈兼容、`RunResponse.stop_reason`、`_scope_http_run_idempotency_key`（本地 `internal-run:` 语义已由上游同构吸收）。吸收上游 v2.2.0：`_run_scope_user_id(request, thread_id)` 线程所有权/owner 隔离、`_thread_ownership_established`、`_require_run_visible_to_scope`（cancel/join/stream/messages/events/archive/workspace-changes 全门禁）、`history_parent_index`/版本化 duration-only checkpoint 判定、card-answer regenerate 保留、`trim_run_message_page`、resume 旧幂等行脱敏、`stop_reason` 响应、事件类型上限 100/脱敏、events + workspace-changes 路由去重。去除本地 auth-disabled 绕过（由上游 owner 隔离收口）。 |
| `backend/app/gateway/routers/threads.py` | 语义合并（3 冲突） | 保留本地：`_SERVER_RESERVED_METADATA_KEYS` 含 `deerflow_code_package_id`（并集上游 `DEERFLOW_ORIGIN_KEY`）、`_run_skill_view_lifecycle()`/删除线程前终端 run-skill-view 回收；吸收上游 `await_drained(run_file_io(_delete_thread_data, ...))`（保留回收顺序）、scheduled task/read marker 清理等自动合并增量。 |
| `backend/app/gateway/routers/uploads.py` | 语义合并（2 冲突） | 采用上游 `suppress` 清理日志；保留本地 code-evidence 扩展全量：`accept_package`/`delete_package` 回滚、`.zip` 包摄取、`code_packages`/`trace_id` 响应、`file_info["path"]` sandbox-relative 契约、500 错误明细。 |
| `backend/app/gateway/authz.py`（邻接适配） | 小改（非冲突文件） | 为保留本地 RBAC 平台身份，新增 `platform_role_for_request(request,user)`（请求缓存 `users_ext` 身份优先；直连/契约测试回落 `system_role`；`INTERNAL_SYSTEM_ROLE` 投影 `None`→`default_role`），并给 `resolve_model_authorization`/`authorize_model_use`/`resolve_skill_authorization` 增加可选 `platform_role` 参数（向后兼容上游签名）。 |

**安全/授权门禁保留（Gate A，routers）**：本地 RBAC/部门/users_ext 身份、viewer 只读、`users.disabled`（认证/owner header/PAT/平台身份，Wave 3-a 已并）、PAT/CSRF（未退）、canonical run 准备链与 evidence 栈（Wave 3-a 已并）、`/api/resources` 权威口径（未改）、`github-stars` 继续 drop（本批未引入；前端 Wave 4）、`run_scope`/线程所有权/run 可见性门禁、memory owner-header 归一化与路径安全（无路径代理）。无 tolerant wrapper 绕过。

### 14.2 Channels 逐路径处置表 + 票 61 五项核对（7 文件，全部 staged）

| 路径 | 处置 | 依据与要点 |
| --- | --- | --- |
| `backend/app/channels/store.py` | 以上游 v2.2.0 全文为基底 | 上游重构为 async `ChannelStore` Protocol + `JsonChannelStore` + `SqlChannelStore`（跨副本共享绑定、legacy `store.json` 原子导入/迁移 `ON CONFLICT DO NOTHING` + `.migrated`）。本地 HEAD 相对基线仅 3 处文档措辞 rebrand（无逻辑差异），上游新版完整取代；无本地语义丢失。 |
| `backend/app/channels/dingtalk.py` | 1 冲突取上游 | 保留本地/上游共同 `is_running`（线程存活）+ `_run_stream` 异常清 `_running`；冲突处保留上游 `else: logger.debug(stream loop exited after stop)` 并紧随 `_running = False`。上游 `_serve_stream` 自管连接循环，可由 `stop()` 取消/停私有 loop（`shutdown_private_loop`）。 |
| `backend/app/channels/slack.py` | 3 冲突并集 | 采用上游 `_parse_allowed_users`（共享 fail-closed allowlist，取代本地 `_normalize_allowed_users`）/`_connect_socket_mode`/`_socket_connect_future`/`_close_socket_client`+`SLACK_STOP_TIMEOUT_SECONDS` 关闭等待；保留本地 03-M4 残差：`_connect_future` 保留 + `add_done_callback(_on_socket_connect_done)` + `_connect_socket_mode` 失败清 `_running`（上游仅记日志），`_close_socket_client` 兼容同步/非 awaitable future 并清引用（`suppress` 导入）。 |
| `backend/app/channels/discord.py` | 6 冲突取上游（+本地测试适配） | 上游 v2.2.0 等价实现 03-H1/M5：`_publish_reserved(... guild_id)` 返回 handoff Future、`_commit_reserved_inbound_with_identity` 在主循环 attach+commit、dedupe claim 主循环化（`_claim_inbound`/`_unsettled_claims`）、`_acknowledge_after_handoff` 打字/表情回执、`/connect` 走 `_submit_threadsafe_coroutine` + `_bind_connection_from_connect_code_on_main` + `_run_on_discord_loop` 本地化回复（`_connect_reply_text`）。移除本地旧 `_publish_inbound_with_identity`/`_reply_on_discord_loop`（已被上游取代）。 |
| `backend/app/channels/feishu.py` | 6 冲突并集 | 采用上游 v2.2.0 03-M3：`_ws_lock` 发布 `_ws_loop`/`_ws_client`、`_request_ws_shutdown`/`_begin_ws_shutdown`/`_shutdown_ws`（先 `_auto_reconnect=False` → 有界 `_disconnect` → abort transport → `loop.stop()`）、`stop()` 有界 `to_thread(thread.join)` + `ChannelStopTimeout`、`shutdown_private_loop`；保留本地 `_stopped` 旧实例屏蔽（init/start/stop 与 `_on_message` 顶部 guard）、03-L5 caps（`MAX_TRACKED_RUNNING_CARDS`/`MAX_PENDING_CLARIFICATION_KEYS`/`_pending_is_fresh`、running card/pending sweep）、clarification 匹配与上游基线同步（`_settled_ws_connection` 对非 async lock 测试替身降级保护）。移除本地 `_shutdown_ws_client`（被上游取代）。 |
| `backend/app/channels/wechat.py` | 1 冲突并集 | 保留本地 03-L5 context-token 双 map 上限 512（刷新先 pop）+ 03-L1 QR 日志脱敏 `_redact_qrcode`（上游 `_bind_via_qrcode` 日志已并合）；其余采用上游 iLink 认证/凭据 staging/QR login/`await_drained`/media gating。 |
| `backend/app/channels/AGENTS.md` | 以上游 v2.2.0 为基底 + 本地首段 | 保留本地产品首句（Bridges external messaging platforms… via Gateway LangGraph-compatible API），其余采用上游 v2.2.0 新版（含 store Protocol/SQL 迁移、WeChat/WeCom/QQ/Buzz 新契约、service drain/retain、channel_connections 安全/顺序、GitHub follow-up buffering）。`channels/CLAUDE.md` 镜像待 guidance 同步批（本轮按 Wave 3-a 先例不在本批写镜像）。 |

**票 61 五项核对（03-H1/H2/M3/M4/M6+M5，参 `docs/upgrades/upstream-pr-candidates/channel-lifecycle-loop-affinity.md`）**

| 票 61 项 | 缺陷模式 | 上游 v2.2.0 等价修复 | 本地残差/处置 |
| --- | --- | --- | --- |
| 03-H1 Telegram 轮询线程死亡收敛 | 线程退出仍 `_running=True`、`is_running` 假活 | **已等价并超集**：`telegram.py` 新增 `is_running`（`_thread.is_alive()`）+ `_run_polling` 异常/finally 清 `_running`，并加 bootstrap/cleanup 共享 generation（`test_telegram_polling_thread_death_converges_is_running`/`service rebuild` 过） | 退场（保留本地 iDeer 提示文案；无需本地 `is_running` 补丁） |
| 03-H2 DingTalk 流线程死亡收敛 | 同上 | **已等价并超集**：`dingtalk.py` 同型 `is_running` + `_run_stream` except 后 `_running=False`；`_serve_stream` 自管可取消连接循环 | 退场（本地 `is_running` 与上游自然合并，冲突取上游 else 日志） |
| 03-M3 Feishu stop 断开 WS + 旧实例屏蔽 | `stop()` join 不断开 lark WS（无限自动重连）/旧实例继续处理事件 | **已等价并超集**：`_request_ws_shutdown`/`_shutdown_ws` 清 `_auto_reconnect`、有界 `_disconnect`、abort transport、停 loop、join+timeout | 保留本地 `_stopped` 旧实例事件屏蔽安全门（上游无显式字段，作为防御性并集保留） |
| 03-M4 Slack connect 失败可见 | fire-and-forget connect 失败静默、`is_running` 假活 | **部分等价**：上游 `_connect_socket_mode` 记录 `Socket Mode connection failed` 且 stop 等待 in-flight connect；但失败**不清 `_running`** | 残差保留：本地 `_connect_future` 引用 + `_on_socket_connect_done` done callback 清 `_running`（与上游 close-task 并集）；`test_slack_connect_failure_is_visible_and_clears_running` 过 |
| 03-M5 Discord 仓储调用主循环亲和 | 私有 Discord loop 直 await 异步仓储（asyncpg 池错循环/工作队列错绑） | **已等价并超集**：`_publish_reserved` handoff Future → 主循环 `_commit_reserved_inbound_with_identity`（attach+commit+drain claim）；`/connect` 主循环绑定+`_run_on_discord_loop` 回复；dedupe claim 主循环化 | 退场（本地旧 helper 移除；契约测试补 `channel._discord_loop = discord_loop` 以匹配上游 fail-fast 约定） |
| 03-M6+M5 Manager 默认 URL reader 白名单 | 未注册渠道 URL 附件任意抓取（SSRF） | **已等价并超集**：`manager.py` `INBOUND_FILE_READERS` 注册表（`register_inbound_file_reader`；`wecom`/`wechat` 显式注册），无注册渠道丢弃 URL 附件并告警 warning，inline 内容仍可摄取 | 退场（`test_unregistered_channel_does_not_fetch_url_attachments`/`registered`/`inline` 过） |

**Gate A 暗冲突（channels AUTO-MERGED 4 文件）**：`manager.py`/`service.py`/`telegram.py`/`wecom.py` 逐文件对照 HEAD × MERGE_HEAD × 合并结果，本地语义全部保留 + 上游 v2.2.0 增量吸收：
- `manager.py`：本地 `_format_uploaded_files_block`（防 host path 泄露模型上下文）、inbound 文件白名单 `INBOUND_FILE_READERS`/`register_inbound_file_reader` 保留；上游大量新特性（dedupe/lock/stream allowlist/群聊/buffer/QQ 等）吸收。
- `service.py`：本地禁用渠道提示（credentials configured but disabled）保留；上游 shutdown drain/retain generation/ensure_channel_ready 等吸收。
- `telegram.py`：本地 `is_running` + `_running=False` 与 iDeer 欢迎文案保留；上游线程清理/shutdown/命令/connection flows 吸收。
- `wecom.py`：本地 `_WECOM_MAX_TRACKED_FRAMES=256` 帧/流 id 上限（先 pop 刷新）保留；上游 `_lifecycle_lock` serialization/`_ws_send_locks`/20480 字节上限/`ChannelUnavailable`/proactive push 吸收。
4 文件无冲突标记，三方并集核对无本地丢失（`git diff` 逐项 grep 验证）。

**Gate A 暗冲突（gateway routers AUTO-MERGED 7 文件）**：`agents.py`/`browser.py`/`channels.py`/`console.py`/`features.py`/`runs.py`/`subagents.py` 逐文件三方核对：
| 文件 | 本地保留（已验证存在） | 上游 v2.2.0 吸收（示例） | 结果 |
| --- | --- | --- | --- |
| `agents.py` | D4 不挂载说明、`migrate_user_isolation.py` 迁移提示 | knowledge_scope/permission/persistent_writes/CRUD 演进 | 并集保留 |
| `browser.py` | 未挂载说明、run_route_permissions/设备/内部 caller | WebSocket auth-disabled 校验、`Permissions`、`await_drained` | 并集保留 |
| `channels.py` | `require_admin_user`（`restart_channel` 等） | leader lease 重启拒绝、渠道状态演进 | 并集保留 |
| `console.py` | 未挂载说明 | usage-missing 计费语义 | 并集保留 |
| `features.py` | `KnowledgeFeature`/`ConversationReferencesFeature`/knowledge_tests 等 | `KnowledgeBaseFeature`/`ScheduledTasksFeature`/thread_activity/scheduler_tools | 并集保留 |
| `runs.py` | `_restricted_receipt`/`_readable_knowledge_base_ids`/`check_resource_access` RBAC 回执过滤 | `serialize_wait_run_status`/`sse_headers`/RunStatus 演进 | 并集保留 |
| `subagents.py` | D4 不挂载说明 | `persistent_writes.run_drained_write` 包装 | 并集保留 |
7 文件无冲突标记，本地逻辑均在工作树命中。

### 14.3 Config / Helm / 升级脚本（Decision 8 落地）

| 路径 | 处置 | 依据与要点 |
| --- | --- | --- |
| `config.example.yaml` | 语义合并（3 冲突，`config_version` 47→**63**） | 版本取 63 并保留本地 `config-upgrade` 手动列表迁移提示 + 上游 prompt overlay 文档；模型 `max_tokens` 示例取本地 16384（PATCH-051 默认语义，示例附加 thinking+answer 说明）/保留本地 max_tokens 详细契约与 thinking-disable 注记；skills 节保留本地 offline `requires-internet`/`EnterpriseSkillStorage` 弃用提示 + 上游 POSIX `/mnt/skills` 注释。本地企业扩展（`knowledge`/`extensions` 中间件/`plugins` agentplatform/`workflow_runtime`/`run_skill_views`/`tool_groups`+`tools` fault-zeroing/code/telemetry/dify 示例）保留；上游 48–63 新 section（`blob_storage`/`deployment`/`knowledge_base`/`pii_redaction`/`tool_artifacts`/`projects` 新键/`sandbox.prewarm`/`scheduler` 新键/memory 新键）已并合。YAML+`AppConfig.model_validate` 通过。 |
| `config.intranet.yaml` | 按 Decision 8 更新（版本 **63**） | 显式落地「代码吸收、内网关闭」：`sandbox` 保持本地 AIO + `ideer-sandbox` image、`network: isolated/[]/deny`、`prewarm: false`；`plugins` 仅保留企业 `agentplatform`，注释注明不安装 `deerflow-extension-workflows`/`knowledge-platform`；`extensions` 仅本地 code-evidence middleware；注释态声明禁用 Computer Use / desktop-bridge、云沙箱（veFaaS/Boxd/OpenSandbox/Tenki/E2B）、外部星标/公网代理、外网 IM OAuth/`channels`/`channel_connections`/`auth.oidc`、MCP（`mcp_tasks.enabled:false` + `extensions_config.json` mcpServers 全 false）；`knowledge_base.enabled:false`、`pii_redaction.enabled:false`（启用需 token_secret）、`blob_storage.enabled:false`、`tool_artifacts.enabled:false`、`deployment.multi_instance:false`；补齐本地 47 schema 缺项（`knowledge`/`recursion_limit`/`read_before_write` elide/`tool_output` elide/`projects`/`task_continuity`）与上游新默认子键。保留本地企业线（Workflow V2 `workflow_runtime` 独立落库、`local-runtime/` 独立、`github-stars` drop、offline skill policy、50%/64K summarization + bash 45/65 loop overrides + 16384 模型 cap）。`AppConfig.model_validate` 通过；`test_intranet_config_contract.py` 4 passed。 |
| `scripts/config-upgrade.sh` | 语义合并（1 冲突，并集） | 采用上游 `cygpath`/`AppConfig.resolve_config_path()` 解析器（.env/Gateway 一致）并加入本地 `IDEER_CONFIG_PATH`→`DEER_FLOW_CONFIG_PATH` 兼容（仅显式存在文件时）；保留本地 `RUNTIME_PATH_MIGRATIONS`（`ideer.*`→`deerflow.*`/app doc-reader 映射）、结构性 Memory 迁移（legacy 顶层→`backend_config`）、`code`/`analyze_code_evidence` 列表按名补齐、`08-L10` 仅版本升级时打印 banner/无变化早退；并合上游 46/47 `data_transform`（knowledge provider→tool、pii token_secret 生成）。`bash -n` 通过。 |
| `deploy/helm/deer-flow/values.yaml` | 冲突解为上游（`config_version: 63`） | `config` 与 `config.example.yaml` 版本同步（test 断言）。 |
| `deploy/helm/deer-flow/Chart.yaml` | 冲突解为上游 2.2.0 | `version: 2.2.0` / `appVersion: "2.2.0"`（同根因版本同步，handoff 允许一并处理）。 |
| `deploy/helm/deer-flow/README.md` | 冲突解为上游（`config_version: 63`） | 仅版本冲突；文档同步留 Wave 5。 |

### 14.4 验证方法与证据

- **静态**：本批 15 个 `.py`（8 routers + `authz.py` + 6 channels）`python3 -m py_compile` 全过，`ruff check`/`ruff format --check` 全过（`memory.py` 清 unused Literal 后）；`scripts/config-upgrade.sh` `bash -n` 过；`config.example.yaml`/`config.intranet.yaml`/helm YAML 可解析；`AppConfig.model_validate` 两份 config 通过；21 个解冲突文件 grep `<<<<<<<`/`=======`/`>>>>>>>` 均 0（YAML `=======` 分隔注释除外）。
- **隔离窄测试（披露：`/tmp/pytest_w3b.ini --noconftest` + `/tmp/w3b_plugin.py` 注入合并版 `_router_auth_helpers` 补足本地 `AUTH_SOURCE_AUTH_DISABLED` 与 `ASSISTANTS_READ`/`MODELS_READ` 权限并集；真树 `backend/pyproject.toml` 与 `tests/_router_auth_helpers.py` 仍 UU 未动）**：
  - `tests/unit/scripts/test_intranet_config_contract.py` + `tests/unit/channels/test_channel_lifecycle_contracts.py`：**14 passed**。
  - `tests/contracts/test_models_authorization.py` + `tests/test_models_router_reasoning.py` + `tests/unit/skills/test_skills_router_authz.py` + `tests/test_channel_thread_binding_store.py`：**88 passed, 1 skipped**。
  - `tests/unit/gateway/test_auth.py` + `tests/test_upload_ingestion_cancellation.py` + `tests/integration/api/test_suggestions_router.py` + `tests/integration/api/test_thread_runs_router.py` + `tests/unit/gateway/test_memory_config_response.py`：**205 passed**。
  - `tests/unit/gateway/test_authz.py` + `test_authz_context_projection.py` + `test_auth_middleware.py`：**175 passed, 8 skipped**。
  - 合计 **482 passed / 9 skipped**（隔离副本/插件口径）。
- **直接测试适配（披露，随本批 staged）**：
  - `tests/unit/channels/test_channel_lifecycle_contracts.py`：DingTalk 注入点改为上游 `_serve_stream` 线程致命路径 `pre_start.side_effect`（原 `start_forever` 已不被上游调用）；Discord bind 测试设 `channel._discord_loop = discord_loop`（上游 `_run_on_discord_loop` fail-fast 约定）。
  - `tests/test_models_router_reasoning.py`（上游新增）：fixture 改用 `make_authed_test_app()` 适配本地 `@require_permission("models","read")`。
  - `tests/contracts/test_models_authorization.py`：`_internal_caller_app` 改为 `make_authed_test_app(user_factory=...)`，避免本地 helper 外/内中间件覆盖 `state.user`；owner/admin 权限断言不变。
  - `tests/unit/skills/test_skills_router_authz.py`（UU）解 import 并集（`AuthorizationConfig` + 本地 helper）并 staged。
  - `tests/integration/api/test_thread_runs_router.py`：`_make_run_record` 补 `stop_reason=None`（上游新增字段在 `MagicMock(spec=RunRecord)` 上的 ValidationError）；events 断言补上游新 `task_id=None/after_seq=None/user_id=ANY`。
- **被 UU/旧测试阻断或待适配（记录，不绕过）**：
  - `tests/unit/gateway/test_auth_config.py`、`test_initialize_admin.py`、`test_thread_runs_internal_scope.py`、`test_thread_runs_page.py`、`test_oidc_auth.py`、`tests/integration/api/test_memory_router.py`、`test_threads_router.py` 等仍 UU（Wave 4 布局归一后复跑）。
  - 旧本地干净测试与新上游行为不兼容（待测试适配批，已在隔离运行确认非本批代码缺陷）：`tests/integration/api/test_auth_router_missing_paths.py`（断言旧 `_login_attempts` 全局表；上游 0035 LoginThrottleStore 取代）、`test_auth_router_edge_cases.py`/`test_auth_router_session_and_setup_edges.py` 中旧 throttle/me-profile 断言、`tests/unit/channels/test_channel_store.py`（断言旧同步 `ChannelStore` API；上游改为 async `JsonChannelStore`/`SqlChannelStore`，新 `test_channel_thread_binding_store.py` 已过）、`tests/integration/api/test_memory_router_e2e.py`/`test_memory_router_edge_cases.py`（patch 旧 `memory_adapter` 符号；上游 router 改为直接 `get_memory_manager` + `run_drained_write`/`_resolve_memory_user_id`）。
- **PostgreSQL 矩阵**：未执行（需 PG 环境）；`test_channel_thread_binding_store` PG 用例 skipped。

### 14.5 台账与记录

- `UPSTREAM_PATCH_LEDGER.md`：新增 2026-12-23 Wave 3-b 巡检行（票 59/61 复评）；PATCH-041（模型/技能路由 platform_role 传参）、PATCH-047（threads 删除 run-skill-view 回收）、PATCH-055（skills router 离线过滤全路径）附 Wave 3-b 注记（prose + 结构化 `current_verification.result` 追加）；`upstream_baseline` pin `345f08be...` 与 `file_budget` 66 未动；JSON 注册表 41 patch 条目解析通过。
- `docs/governance/document-policy.json`：同批刷新 `inventory.files`（`CONFLICT_LEDGER.md`/`WORKING_POINTER.md`/`backend/app/channels/AGENTS.md` sha256+lines）、`guidance.bytes`（channels AGENTS bytes）与 `supplements.files`（`UPSTREAM_PATCH_LEDGER.md`、`deploy/helm/deer-flow/README.md` sha256+lines）。

### 14.6 待定 / 跨批移交

1. **剩余未解冲突 314 → 293**（21 路径解并 staged：8 routers + 7 channels + config.example + scripts/config-upgrade + helm values/Chart/README + `test_skills_router_authz.py`；`authz.py`/`config.intranet.yaml`/测试适配为邻接修改）。未 commit/未 merge --continue/未推送。
2. **Wave 4 入口**：frontend 143+ 冲突（含 memory proxy 路径穿越 `frontend/src/app/api/memory/[...path]/route.ts` 死守、`github-stars` 继续 drop、item 61 能力中心 `/api/resources` 单权威双挂载收口、i18n、lockfile 重生成）；测试基建对齐（`backend/pyproject.toml`/`tests/_router_auth_helpers.py` UU + Decision 3 根布局归位 + 上述旧测试适配/删除 + `channels/CLAUDE.md` 镜像与 `gateway/CLAUDE.md` guidance 同步批）；`@require_permission("models","read")` 与上游移除 decorator 的契约测试已按本地 RBAC 适配（需在 helper 归位时保留 `MODELS_READ`/`ASSISTANTS_READ` 权限并集）。
3. **残留候选**：Slack 03-M4 残差（上游只记日志不清 `_running`）仍可回提上游 PR；`channel-lifecycle-loop-affinity.md` 候选文档待 Wave 5 reassess/清理（当前上游已吸收 5 类中的 4 类+Discord 超集，仅 Slack clear-running 残差）。
4. **待定**：`test_channel_lifecycle_contracts.py` 修改为上游新实现适配（非删断言）；`test_models_authorization` 内部 owner 测试改走 `user_factory`（本地 helper 终态可同步简化）；`config.intranet.yaml` 的 `tool_artifacts.enabled:false` 为保守默认，如内网需要工具产物句柄可开启（无外呼）；`uploads.docx_converter` 本地键保留待上游/配置清理确认。

## §15 Wave 4-a 执行记录（2026-12-23，合并进行中态，未提交）

任务面：handoff `wave4a-frontend-infra-core-content.md`——frontend 基础设施 4 件 + `pnpm-lock.yaml` 重生成；`frontend/src/app` 8 个冲突 + app 暗冲突；`frontend/src/core` 21 个冲突 + core 暗冲突（含 i18n 三件套）；`frontend/src/content` 35 个冲突 + content 暗冲突。其余冲突（components、frontend tests、backend tests、scripts/docs/deploy 等）未动；**未 commit / 未 `merge --continue` / 未推送 / 未改 develop**。本批解 **69 个未解路径**（4 基础设施 + `pnpm-lock.yaml` + 8 app + 21 core + 35 content），未解冲突 **293 → 224**。

### 15.1 基础设施（5 路径，全部 staged）

| 路径 | 处置 | 依据与要点 |
| --- | --- | --- |
| `frontend/package.json` | 语义并集（3 冲突） | `version` 取上游 `2.2.0`；scripts 保留本地双轨测试（`test`/`test:coverage`/`test:full` = rstest+vitest）与本地 `check`（含 `prettier --check .`，commit c76beeecd）、`test:e2e:{visual,a11y,stagehand,smoke}`；吸收上游 `catalog:sync`、`search:index`、`build`（`next build && pnpm run search:index`）、`preview`。deps 吸收上游新依赖 `@headlessui/react`、`qrcode.react` 与升级 `next ^16.4.1`/`zod ^4.6.6`；保留本地仍被业务组件/测试使用的 `@xyflow/react`（workflow/fault-tree 图，rstest bundleDependencies 同留）、`hast`（rehype/streamdown 插件）、`tokenlens`（context.tsx）；维持本地已移除的零消费 `canvas-confetti`/`embla-carousel-react`/`ogl`（d92478130）。devDeps 取上游 `@playwright/test ^1.62.1`/`happy-dom ^21.0.4`/`pagefind 1.5.2`、采纳上游移除 `@types/gsap`（上游 f2c2490d2）；保留本地 vitest/coverage/jest-dom/user-event/jsdom/stagehand/axe/lhci/dagre 与 `@codemirror/lang-yaml`。 |
| `frontend/rstest.config.ts` | 并集（1 冲突） | `bundleDependencies: ["streamdown", "katex", "@xyflow/react", "nextra"]`（本地 @xyflow/react 图组件 + 上游 Nextra 无扩展名图标导入并集）。 |
| `frontend/pnpm-lock.yaml` | **由合并后 package.json 以 pnpm 重生成**（`pnpm install --lockfile-only --ignore-scripts`，pnpm 10.26.2；退出 0，resolved 1589）；**无手拼/手改冲突块** | 仅提示 peer 警告（vitest/@types/node、@rstest/core/happy-dom、@t3-oss/env-nextjs/zod，属版本组合既有告警）；生成成功，未留阻碍。 |
| `frontend/AGENTS.md` / `frontend/CLAUDE.md` | 上游 v2.2.0 全文为基底 + 本地独特约定段（`## Ownership` 线程页 hook/turn-submit 架构、`## Environment & dependencies` nginx 默认代理与 xmldom override、`## Tests & conventions` Rstest/Vitest 分配与 `pnpm check` prettier、`@/*`/import/Query 约定）；镜像由 `--write` 等价复制（同字节） | P1 并集；保留本地两处纯上游差异（品牌/标题改写不涉本地功能）。 |
| `frontend/src/AGENTS.md` / `frontend/src/CLAUDE.md` | worktree 三方自动合并为基底，仅解 3 个冲突：制品编辑段取上游（保留本地“运行中禁止保存/SHA 冲突保草稿”句）；Key Patterns 取上游新增 REST fetcher 保留 Request/CSRF 与导出分页；Interaction Ownership 取上游指向 `frontend/docs/conversation-ui-ownership.md`（已核对本地两条 bullet 已迁入该文档并在上游升级，无本地丢失）；镜像同字节复制 | 273 行，零本地规则丢失（对比 local HEAD 提取的 175 行关键句均命中上游新表述或本地段）。 |

### 15.2 App 路由（8 文件，全部 staged）

| 路径 | 处置 | 依据与要点 |
| --- | --- | --- |
| `frontend/src/app/api/memory/[...path]/route.ts` | 语义合并（2 冲突），**死守安全修复** | 完整保留本地票 59 路径穿越修复：`MEMORY_PROXY_PREFIX="/api/memory/"`、`isSafeMemoryPathSegment`（拒绝空段/`.`/`..`/含 `/ \ % ? #`）、逐段 `encodeURIComponent` 重编码拼接、构造后 `url.pathname.startsWith(MEMORY_PROXY_PREFIX)` 断言（否则 404 且不代理）、`IDEER_INTERNAL_GATEWAY_BASE_URL` 回退链、删除 `x-forwarded-{for,host,proto}` 伪造头与压缩传输头清理（07-M3）。吸收上游 v2.2.0 变化：`url.search = request.nextUrl.search` 透传查询参数（本地上游对比：base/theirs 仅有 `url.search` 修复与未加固 `new URL`；OURS 无 query 透传，故在本地 `buildBackendUrl(request, pathSegments)` 中并集加入，路径前缀校验仍只作用于 pathname）。THEIRS 的 `buildBackendUrl(request, pathname)` 原始拼路径实现**未采用**（穿越漏洞上游仍无修复，评估报告 §4.4）。 |
| `frontend/src/app/(auth)/login/page.tsx` | 本地基底 + 吸收上游 #7488 宽松邮箱校验（trim + `isValidEmail`，错误走本地 `toast.error(..., {duration: 8000})` 且用 `t.auth.errors.invalid_email ?? "Please enter a valid email address"`）；保留本地 iDeer 品牌、`t.auth.*` 命名空间、企业 SSO 登录链接、remember-me 默认未勾选、403/429 分端点语义（`errorLoginBlocked`/`errorRegistrationDisabled`/`errorTooManyAttempts`/`errorInvalidCredentials`）、`window.location.assign` 全页跳转与 5s/15s Abort 超时 | 本地直接测试 `frontend/tests/unit/app/(auth)/login/page.test.tsx`（1032 行，98e6c704c/3a61d05dc/d1e698d24/f3ddea801）钉死上述本地语义；上游 `t.login` 新 key（account_disabled/invalid_email/SSO hint/unavailable）保留在 i18n 并集。待定：上游登录页的 SSR `AuthDisabledContext` 直读与 setup-status “unavailable” 重试 UI 未接入（会破坏本地 mock 契约），转 4-b 随登录测试适配决定。 |
| `frontend/src/app/(auth)/setup/page.tsx` | 本地基底 + 吸收上游 #7488 `isValidEmail`（init_admin 必填校验；change_password 仅在 email 非空时校验，保持 `new_email` 可选以匹配本地测试“empty → undefined”）、`noValidate`、上游 `isSystemAlreadyInitializedError` 409 → `router.push("/login")`；保留本地 iDeer 品牌、硬编码英文文案（本地测试无 i18n provider mock）、`router.push`、change-password CSRF/currentPassword 校验、不发送 `remember_me`（本地测试精确断言 body） | 上游 `unavailable` 模式/`router.replace`/`RememberSessionOption` 与本地 setup 测试（`router.push`、body 形状）冲突，未采纳并记录待定。 |
| `frontend/src/app/[lang]/docs/layout.tsx` | 并集（1 冲突）：吸收上游 Pagefind `Search` 组件（`t.home.searchDocs*`、`searchOptions.filters.lang`）、`DocsHtmlLang`、`data-pagefind-filter` 与 Layout `search={null}` 注释；保留本地 `docsRepositoryBase`（`Neowyh/AgentPlatform/tree/product/offline-1.x/frontend`） | 上游 Pagefind 搜索与本地仓库链接并存；`Header` 透传 `search` 需 4-b 合并 header 组件配合。 |
| `frontend/src/app/workspace/chats/page.tsx` | 取上游（1 冲突） | 上游新增 `ThreadOriginIcon`/`ThreadUnreadDot`/`unreadLabelOfThread`/`threadOriginOf`、`titleOfThread(thread, t.pages.untitled)` 本地化；仅本地旧 `ThreadChannelIcon` 导入被取代（该组件仍保留供其他调用者）。 |
| `frontend/src/app/workspace/scheduled-tasks/page.tsx` | 取上游新版（4 冲突；上游组件化页 407 行替代本地旧 862 行） | 上游重构为 `components/workspace/scheduled-tasks/*`（TaskList/TaskDetail/TaskFormDialog/EmptyState/SchedulerStateNotice、goal outcome、run history、搜索/分页/Task 选择深链）；本地旧页相对 base 仅排版角色（`type-*`）与 `useAgentsApiEnabled` 门禁，后者已存在于上游 `task-form-dialog.tsx`（自动合并，agent 列表 `enabled: !agentsApiLoading && agentsApiEnabled`）与本地 `useAgentsApiEnabled` hook（本批补回，见 §15.4）。旧页的 `st.create.*` 等本地 key 未删（i18n 并集保留，兼容 4-b 组件）。 |
| `frontend/src/app/workspace/agents/new/page.tsx` | 语义并集（4 冲突） | 保留本地：`SubtasksProvider` 包裹（#93 SSR）、`useAuth` 可见性申请（private/department/public + `createVisibilityApplication`）、本地 `ideer.agent-create.save-hint-seen` 键、`createHumanInputSubmitter` 澄清卡提交器、canonical retry 读回 `completeAgentCreation`；吸收上游：`getToolResultStatus(state.messages, "setup_agent")` 终态判定（取代 onToolEnd）、`saveAttempt` 世代防旧读回（成功/失败/卸载）、`agentSaveFailed` 错误提示、`safeLocalStorage`、`AgentsApiDisabledError` 分支与 `nameStepCheckErrorWithDetail` 嵌套 detail 逻辑；`completeAgentCreation(fetched)` 与 `setSetupAgentStatus("completed")` 并集保留。 |
| `frontend/src/app/workspace/agents/[agent_name]/chats/[thread_id]/page.tsx` | **保留本地重构架构**（本地 39d3ce3fa 将 stream/welcome/redirect/stop/regenerate/turn-submit 收敛到 `useThreadPage`，页面为视图；直接测试 1030 行以 `useThreadPage` 端口 + `presentAgent`/`presentSkill` 欢迎文案钉死） | 空间上取本地 ours 全文，避免回归本地 chunk/entry 行为；上游 v2.2.0 本路由新增的 **未接入项**（`useModelControl` 提交卡、`useKnowledgeBaseEnabled`/`KnowledgeScopeSelector`、`useMarkOpenThreadRead`、`useThreadScheduledTaskEvents`、`ThreadExtensionActions`、`AgentWelcome` extraHeader、`canStopStreaming`/`canCreateRuns` 权限门、goal outcome/editLockedByGoal）与本地 `useThreadPage`/turn-submit/HumanInput 架构需要协同改 hook 与测试 mock，已列为 4-b 前置待定（见 §15.6）。本批不改测试断言；本地面无冲突丢失。 |

### 15.3 Core（21 文件，全部 staged）

| 路径 | 处置 | 依据与要点 |
| --- | --- | --- |
| `core/agents/api.ts` | 语义并集（2 冲突） | 保留本地 canonical `/api/resources` 实现（`listAgents`/`getAgent(id)`/`createAgent`/`updateAgent`/`deleteAgent`/`toggleAgentFavorite`/`checkAgentName` alias/`exportAgent`/`importAgent` + `AgentNameCheckError.detail`，item 61 权威口径）；吸收上游 `AgentsApiDisabledError`/`isAgentsApiDisabledDetail`、`listAgentToolGroups`、`exportAgentPackage`/`importAgentPackage`（agent-card/agent-gallery/hooks/新测试引用）、`fetchAgentsApiEnabled` re-export；`checkAgentName` 增补 `AgentsApiDisabledError` 识别。 |
| `core/api/errors.ts` | 语义并集（1 冲突） | 保留本地 `formatVisibilityClosureViolations`/`formatWorkflowRootViolations`/`parseErrorDetail`/`formatDetail`/`formatErrorMessage`/`extractError`（中文可视化闭合/文件根错误）；吸收上游 `GatewayApiError`/`parseGatewayApiError`，`throwGatewayApiError` 改用上游解析器（coded errors 暴露 code/params/rawMessage）。 |
| `core/api/fetcher.ts` | 语义并集（1 冲突） | 保留本地 `redirectOn401` 选项、SSR `UnauthorizedError` 无 `ReferenceError`（06-L4）、登录回跳含 path+search（升级为 `currentReturnPath()` 含 hash）、`credentials:"include"`、CSRF 头注入与 `Request` 方法/头保留（上游）；吸收上游 401 `account_disabled` 分支（消费 JSON 取 code → `ACCOUNT_DISABLED_LOGIN_URL`，先于通用登录跳转；注释保留 body 一次性消费契约）。 |
| `core/auth/AuthProvider.tsx` | 语义并集（6 冲突） | 保留本地：`userSchema.safeParse` 校验 `/api/auth/me`（06-L7 畸形响应按 gateway_unavailable 处理且不注入）、`fetch(...redirectOn401:false)`、本地 `applyUser` 稳定接口；吸收上游：`authKnown` 重连态、`authQueryScope` + `useArtifactDraftOwner`、`AuthQueryScopeContext`、`account_disabled` 跳转、logout 先清本地面防闪烁 + 失败硬跳 `/`（保留 logout 请求的 `redirectOn401:false`）、`applyUser` 清理 in-flight refs。 |
| `core/auth/types.ts` | 语义并集（1 冲突） | 采纳上游邮箱 `z.string().min(1)`（后端权威校验，避免 Unicode/特殊邮箱被判 gateway_unavailable）与 `disabled` 字段（已自动合并）；**保留本地 RBAC** `system_role` `admin→super_admin` 归一 + 四角色 enum 与 `department_id`；`AUTH_ERROR_CODES` 含 `account_disabled`/`user_disabled`（本地 users.disabled 语义）。 |
| `core/channels/provider-state.ts` | 并集（1 冲突） | 本地 `isUsableChannelProvider`/`hasUsableChannelProvider`（offline 可用性过滤，settings/channels 页引用）与上游 `channelProviderName`（i18n 本地化渠道名，binding/runtime/list 引用）并存。 |
| `core/features/api.ts` | 并集（1 冲突） | 本地 `KnowledgeCapability` + 上游 `ScheduledTasksFeature`/`ThreadActivityFeature` 及默认值常量并存；补入上游 `fetchAgentsApiEnabled`（原本地注释称无消费者但上游 layout/task-form-dialog 引用，并修正 `agents_api?.enabled ?? false`）。 |
| `core/features/hooks.ts` | 并集（1 冲突） | 导入 `fetchKnowledgeCapability` + `fetchScheduledTasksFeature` 并存；保留本地 `useKnowledgeCapability`，上游 `useKnowledgeBaseEnabled`/`useScheduledTasksFeature`/`useThreadActivityFeature` 已在位。 |
| `core/i18n/locales/en-US.ts`、`zh-CN.ts`、`types.ts` | **三件套并集**（21/18/1 冲突）：使用 Node TS 装载双侧对象做递归深度并集（对象 union、同名冲突保留本地文案/品牌，缺失键从上游补入；统一 `DeerFlow`→`iDeer` 品牌 pass），再序列化回 TS；`types.ts` 保留本地 `typeof enUS` 单一映射点 | 结果：en/zh 各 **2,713 leaf keys 完全对等**（missing 0 / extra 0）；保留本地 `auth`/`workbench`/`resources`/`admin`/`channels` 等命名空间与 `iDeer` 文案，吸收上游 `login`（含 `errors.account_disabled`/`invalid_email`/`password_too_short` 等）、`extensions`、`knowledge.scope`、`threads.origin`（含 qq）、`scheduledTasks` 新结构、`settings.models`、诊断/模型/插件提及等全部新增 key；在 `auth.errors` 补 `account_disabled`（本地登录页 `?error=account_disabled` 语义）。确认 `pnpm` 无 node_modules 情形下以 Node 22 原生 TS 装载验证可解析。 |
| `core/integrations/lark/index.ts` | 并集（1 冲突） | 导出 `./cache`（上游）与 `./capability`（本地企业）并存。 |
| `core/mcp/hooks.ts` | 语义并集（1 冲突） | 保留本地 `getMCPErrorMessage`（403/管理员提示）；`getEnableMCPServerMutationOptions(queryClient, scope)` 吸收上游 scope 透传与双 query 失效（mcpConfig + capabilities），`getMCPServerMutationOptions` 同上（自动合并已含）。 |
| `core/memory/api.ts` | 保留本地 `extractError` 契约（1 冲突） | 丢弃上游新增但未使用的 `readMemoryResponse` 副本（本地统一走 `extractError`/`extractError` 中文/结构化 detail 解析）；`loadMemory`/`clearMemory`/fact CRUD 保留本地错误处理。 |
| `core/memory/types.ts` | 并集（1 冲突） | `MemoryFact.sourceError?: string | null`（本地）+ `[key:string]: unknown`（上游扩展字段）并存。 |
| `core/messages/usage-model.ts` | 并集（1 冲突） | 保留本地 `getLlmResponseTiming`/`tokensPerSecond`（tok/s，PATCH-050 前端展示）导入与 `TokenDebugStep.tokensPerSecond`；吸收上游 `extractContentFromMessage`（替代 hasContent）。 |
| `core/scheduled-tasks/hooks.ts` | 取上游（1 冲突） | `useThreadScheduledTasks` 支持 `enabled` 参数与 `scheduledTasksRefetchInterval`（基于 `hasActiveRun` 活跃轮询 ACTIVE/IDLE），取代本地固定 15000ms。 |
| `core/skills/api.ts` | 语义并集（1 冲突） | 保留本地 canonical `/api/resources` 技能 API（`loadSkills`/`getSkill`/`updateSkill`/import/archive/export/favorite/visibility-applications）；吸收上游 `MAX_SKILL_ARCHIVE_UPLOAD_BYTES`（100 MiB）、`SkillSecurityFinding`/`parseSecurityFindings`/`formatSkillSecurityFindings`、`SkillRequestError`（skillName/findings/isAdminRequired 超集）、`loadSkillDiagnostics`、`reloadSkills`、`uploadSkillArchive`。 |
| `core/skills/hooks.ts` | 并集（2 冲突） | `useSkills` 返回加入 `isFetching`（上游），保留 `useSkill`/`useUpdateSkill`（本地 canonical 资源编辑）。 |
| `core/threads/composer-draft.ts` | 取上游（1 冲突） | 保留本地草稿读取/清理主体，追加 `retireSentComposerDraft`（按发送文本条件清理，防覆盖新草稿）与 `resolveComposerDraft`（禁用技能回退为可编辑 slash 文本）。 |
| `core/threads/hooks.ts` | 语义并集（7 冲突） | 保留本地核心扩展：`turnSubmitGate`/`turnSubmit`（`createTurnSubmitGate` + `beginSend/markDispatched/failTurn/completeTurn/endSend`）、`onToolEnd`/`prepareSubmit`/`onThreadCreated`、`CodeEvidencePackage`/`UploadedFileInfo`/`preuploadedFiles`/`preuploadedCodePackages` 复用、`traceId`/`activeTraceIdRef`/`firstDisplayedTraceIdRef`/`deerflow:send:*` performance mark、`code_package_id` 注入、`context` 本地扩展；吸收上游：`locale` 来自 `useI18n` 并进入 `buildRunContext`、活跃 run 恢复（`scheduleActiveRunRejoinRetry(run)`/`settleActiveRunRejoin`/`completedRunIdsRef`/`submittedRunIdRef`）、`onError(error, run)`/`onFinish(state, run)` 回调签名、上传结果映射为 `uploadedFiles` 并走 `buildHumanMessageAdditionalKwargs(options?.additionalKwargs, uploadedFiles)`（保留 hide_from_ui/引用等额外 kwargs），`buildRunContext` 保留 `threadId: submitThreadId` 与 `locale`。 |

### 15.4 Content / i18n 文档（35 文件，全部 staged）

- 33 个扩展/子代理/中间件 MDX/`_meta` 冲突（en 17 + zh 16 + `zh/harness/middlewares.mdx`）：全部以上游 v2.2.0 文档为基底吸收（extension-api 0.2.4 新 API、`plugins` 导航项、BrowserAssets/PluginContribution/plugin_management/request-scoped run evidence、`model_length_capped` 停止原因与四道子代理防护、batch review item 路由、sandbox `DEERFLOW_USER_ID` 环境变量、中间件链 #6935 移除 `SkillToolPolicyMiddleware` 等）；`zh/harness/middlewares.mdx` 唯一冲突行改为上游英文锚点 `#runaway-guards`，本地 50%/64K `min_tokens` 摘要策略段落经自动合并保留（`en-US`/`zh` 双方均已核对存在 `50%`/`64000`/`min_tokens`；本地 commit 89c63ccd2）。
- `_meta.ts` 导航条目并集：保留本地已有导航 + 上游新增 `plugins`（en `"Full-Stack Plugins"` / zh `"全栈插件"`）；P1/P2 入口三元组 = 路由（`extensions/plugins.mdx` 等文件已在树）+ 导航（`_meta.ts`）+ i18n/doc 标签齐备。

### 15.5 Gate A（本地保留）与暗冲突核对

- **暗冲突文件逐项三方核对**（`DARK_CONFLICTS.txt` 中 `frontend/src/{app,core,content}/**` AUTO-MERGED 全部 31 项）：无本地已导出符号丢失（脚本抽取 HEAD 与合并结果 `export` 集合差集均为空）；逐文件关键语义：
  - `app/(auth)/layout.tsx`：本地 `Toaster`（98e6c704c）保留 + 上游 `AuthDisabledContext`/`authenticated` 不再整页 redirect（保留 `next`）/`gateway_unavailable` fallback 吸收。
  - `app/api/memory/route.ts`：上游 query 透传；本地上游 `BACKEND_BASE_URL` 保持。`app/layout.tsx` 本地 ThemeProvider + 上游 `ArtifactDraftsProvider`；`app/artifacts/view/page.tsx` 上游 `account_disabled` redirect 吸收；5 个 mock lark 路由 `sandbox_runtime_probed:true` 吸收。
  - `core/agents/{hooks,types}.ts`：本地 canonical 导出保留；补回上游 `useAgentsApiEnabled`（本地 HEAD 缺失、上游消费方 layout/task-form-dialog 需要）+ `useAgentToolGroups`/`useImportAgentPackage`；types 吸收 `mcp_plugins`/`knowledge_scope`/`AgentPackage`/`knowledge_dependencies`。
  - `core/api/{api-client,static-response}.ts`：上游 run metadata/active-run recovery 与静态能力目录快照；本地静态 demo/错误契约保留。`core/artifacts/{preview,utils}.ts`：本地 `parseWriteFileArtifact` 导出、`resolveMessageImageURL`/`resolveRelativeArtifactURL` 保留；上游 `encodeArtifactPath` 改为原生段编码（保留字面 `%20`，与本地规则一致，取代旧 decode-then-encode）、`<base>` 模板惰性解析（安全增强）、present_files 回收与 `resolveArtifactImageURL` 沙箱边界校验吸收。`core/auth/{server,auth-disabled-user,static-user}.ts`：本地 SSR `userSchema` 校验（06-L7）保留 + 上游 `account_disabled` 标签/`disabled:false` 吸收。`core/i18n/context.tsx`：上游初始化/回退透传，保持本地 provider。`core/mcp/types.ts`：上游 scope 字段吸收。`core/messages/utils.ts`：上游 `<think>`/Markdown 围栏安全解析（等价并取代本地旧 backtick guard）、scheduled-task group/model-control/present_files 抽取吸收，本地 `findCurrentTurnStartIndex`/`isHiddenFromUIMessage` 保留。`core/settings/{local,store}.ts`：上游 `ReasoningEffortValue`/project/model 选择吸收。`core/skills/{slash,type}.ts`：上游 `/context`/`/model` 保留名与 contract 对齐。`core/threads/utils.ts`：上游 `titleOfThread(thread, untitledLabel)`/本地化 provider label/`modelControlDisplayText` 吸收，本地 `pathOfThread` 保留。`core/uploads/api.ts`：上游 `success:false` 拒绝（失败即报错）吸收。`core/utils/files.tsx`：上游扩展名修复（`julia`/`jl`、含路径 basename、`Object.hasOwn` 防原型、apng/avif/webm）吸收。content 暗冲突 `application/agents-and-threads.mdx`（en/zh）新增 checkpoints 说明、`en/harness/middlewares.mdx` 中间件列表（保留 50%/64K 策略）吸收。
- **安全修复保留证据**：memory proxy 行号见 §15.2；`grep` 核对 `isSafeMemoryPathSegment`/`MEMORY_PROXY_PREFIX`/`url.pathname.startsWith`/`x-forwarded-*` 全部存在；路径穿越修复测试文件保持树内（4-b 跑）。`github-stars` 继续 drop：`grep -rn 'github-stars\|github/stars\|api.github.com' frontend/src frontend/package.json` 零命中；`frontend/src/app/api` 仅 `memory` 路由。users.disabled 前端语义（`account_disabled`/`user_disabled` code、AuthProvider/server/layout/fetcher 跳转与 `auth.errors.account_disabled`）保留并吸收上游 `login.errors.account_disabled`。`/api/resources` 能力中心单权威数据源口径：`core/agents/api.ts`/`core/skills/api.ts` canonical 实现原样保留，上游 diagnostics/plugins 仅增补辅助 API。
- **上游吸收（Gate B 本批子集）**：package 依赖/脚本、rstest nextra bundle、docs Pagefind、chats unread/origin、scheduled-tasks 新版组件化页、agent 创建 saveAttempt 竞态修复与 409 重定向、MCP scope、skills 诊断/安全扫描/上传限制、threads 活跃 run 恢复与 locale context、auth account_disabled/宽松邮箱、fetcher body-once 与 currentReturnPath、i18n 2,713 键并集、上游 35 篇 extension/subagent/middleware 文档新版本。

### 15.6 验证与记录

- **静态核对**：本批 69 路径 + 镜像 `grep '^<<<<<<<\\|^>>>>>>>'` 全部 0；`python3 -c json.load(frontend/package.json)` 通过；en-US/zh-CN 合并结果经 Node 22 (`--experimental-strip-types`) 装载解析成功，叶键 2713/2713 完全对等；`frontend/pnpm-lock.yaml` 由 pnpm 10.26.2 从合并 manifest 生成（退出 0，lockfileVersion 9.0，含 nextra zod override）。
- **entry-parity 初步（P6，全集奖给 4-b）**：Layer 1 路由文件对比 HEAD 66 个 route/page 全部存在（0 缺失）+ 上游新增 1 个路由文件（`frontend/src/app/api/memory/route.ts` 等）；本批未删除任何页面/导航入口。Layer 2 导航：`content/**/_meta.ts` 并集补 `plugins`，现有侧栏/工作台入口未删除；Layer 3 i18n：en/zh 2713 键对等、`auth`/`login` 双命名空间保留、`threads.origin.providers` 含全部渠道；Layer 4 API 孤儿：本批仅改动 `api/memory/[...path]`（已挂载前端代理，上游新增 query 透传）与 `/api/resources` canonical 客户端（对应后端 canonical 路由），未新增其他 `/api` 调用；全量 `/api` 调用×后端挂载核对留 4-b（需 components/tests 归位后跑）。
- **未运行/受阻（记录，不绕过）**：`pnpm check`/`pnpm test` 未运行——本 worktree 无 `frontend/node_modules`（`pnpm install --lockfile-only` 仅生成 lock，未安装依赖；完整安装需网络且不应在合并中卡整仓依赖）；TypeScript/ESLint/Prettier 校验留 4-b 依赖就绪后统一跑（本批静态用 Node 装载/JSON/grep 替代，`frontend/src/AGENTS.md` 与 `frontend/AGENTS.md` 镜像同字节）。`python3 scripts/check_documents.py` 本批改动后存在合并中期既有 findings（root/backend AGENTS baseline-delta、既有 anchors/links、上游新增 .md 未登记、README_ko/pt inventory 等，非本批引入）；本批仅刷新自身指纹（见 §15.7），未修批外文档。`python3 scripts/sync_agent_guidance.py --check` 仍因批外 `AGENTS.md`/CLAUDE 镜像与上游新增 `AGENTS.md` 缺镜像报错，本批只保证 frontend pair 与 frontend/src pair 内容一致。

### 15.7 记录更新与待定

- `UPSTREAM_PATCH_LEDGER.md`：追加 2026-12-23 Wave 4-a 巡检行（票 59 memory proxy 安全修复完整保留、上游 v2.2.0 仍无修复；先吸收 query 透传不降低校验；`github-stars` 继续 drop；`upstream_baseline` pin 与 `file_budget` 66 未动）。
- `docs/governance/document-policy.json`：同批刷新 `CONFLICT_LEDGER.md`/`WORKING_POINTER.md` inventory sha256+lines、`frontend/{AGENTS,CLAUDE}.md` 与 `frontend/src/{AGENTS,CLAUDE}.md` inventory sha256+lines + guidance.bytes、`frontend/src/{AGENTS,CLAUDE}.md` baseline_delta head sha/lines、`UPSTREAM_PATCH_LEDGER.md` supplements sha256+lines。
- **剩余未解冲突 293 → 224**（69 路径已解并 staged）；未 commit/未 merge --continue/未推送/未改 develop。
- **4-b 入口/待定**：① `frontend/src/components/**` 与 `frontend/tests/**` 全部未动（含 `components/workspace/chats/chat-page.tsx`、`input-box.tsx`、goal-status、recent-chat-list 等 46+ components UU；tests 大批 UU/DU）；② agent chat 路由上游 v2.2.0 新特性（model control 提交卡、knowledge scope 选择器、已读标记/通知 body、schedule 生命周期行、ThreadExtensionActions、AgentWelcome、权限门控）需在 `useThreadPage`/turn-submit 与 agent page tests mock 中协同接入；③ login SSR `AuthDisabledContext`/setup unavailable 模式与对应本地测试 mock 适配；④ `frontend/CLAUDE.md`/`src/CLAUDE.md` 之外 guidance 批（其他 AGENTS 镜像/上游新增 AGENTS）留 guidance 批；⑤ 能力中心双挂载收口（item 61，Decision 4 A：移除 SkillGallery/PluginGallery 叠挂）与离线过滤策略（item 60）在前端组件层的落位留 4-b；⑥ `pnpm check`/Vitest+Rstest/Mock E2E 与四层 entry-parity 全量验收待依赖安装与 components/tests 合并后执行；⑦ `frontend/src/app/workspace/scheduled-tasks/page.tsx` 取上游新版后，旧本地 i18n key 可清理（现保并集）；⑧ `frontend/package.json` 上游新增 `pagefind`/`@headlessui/react`/`qrcode.react` 与本地 `@xyflow/react`/`hast`/`tokenlens` 并集后 lock 已重生成，后续若 4-b 删除对应组件需复跑 lockfile-only。

## §16 Wave 4-b 执行记录（2026-12-23，合并进行中态，未提交）

任务面：handoff `wave4b-components-item61.md`——`frontend/src/components` 剩余 37 个未解路径全部语义合并并 git add；item 61 能力中心双挂载收口（Decision 4 选项 A）；item 60 离线过滤策略复核（Decision 5 选项 A）；上游 v2.2.0 agent chat 新特性接入 `useThreadPage`/`turn-submit` 与三个聊天视图；components Gate A 暗冲突核对；**未 commit / 未 `merge --continue` / 未推送 / 未改 develop**。本批解 **37 个未解路径**，全局未解唯一路径 **224 → 187**（剩余：backend tests 86、frontend tests 37、backend docs 16、workflows 8、scripts/docs/docker/uv.lock 等 40）。

### 16.1 Frontend Components 逐路径处置表（37 路径，全部 staged）

| 路径（`frontend/src/components/` 前缀省略） | 处置 | 依据与要点 |
| --- | --- | --- |
| `landing/header.tsx` | 语义并集 | 保留本地 iDeer 品牌、`/${lang}/docs/manual` 文档链接、无 blog（本地 header.test 契约）；吸收上游 `search` prop（供已合并 docs layout 的 Pagefind 搜索）与 `MobileNav`；**未采纳**上游 GitHub star 按钮/`bytedance/deer-flow` 外链（D3/github-stars drop、P5）。 |
| `landing/mobile-nav.tsx`（DU，本地删/上游新增） | 取上游 v2.2.0 | 本地 #68 曾按“零消费”删除；上游 v2.2.0 为 docs 移动搜索复活并新增 `Portal.Group`/hash 关闭行为。恢复文件并将 Sheet 标题改为 iDeer（P5）；本地 `header` 不使用上游 blog 链接。 |
| `ai-elements/checkpoint.tsx`（UD，上游删） | 取上游删除 | 上游 #7543 删除未使用 ai-elements；本地仅有 typography 微调且生产零引用（本地单测仍引用，见 16.5）。 |
| `ai-elements/context.tsx`（UD） | 取上游删除 | 同上（#7543，生产零引用）。 |
| `ai-elements/sources.tsx`（UD） | 取上游删除 | 同上（#7543，生产零引用）。 |
| `workspace/agents/agent-gallery.tsx`（DU，本地删） | 维持删除 | 本地 84220974a/ADR-0007：专家管理统一进能力中心；合并后 `/workspace/agents` 为本地重定向页，无消费者。上游新增 gallery 用例转 4-c 适配。 |
| `workspace/agents/agent-settings-dialog.tsx`（DU，本地删） | 维持删除 | 本地将设置编辑迁至 `/workspace/agents/[agent_name]/edit` 页（display_name/模型/reasoning/subagents/skills/工具组/知识依赖）。上游 v2.2.0 对话框的 `mcp_plugins`/`knowledge_scope` 默认编辑未并入本地页（核心类型/API 已在位），`agent-capability-selection.tsx` 保留树内；缺口登记待定（16.4）。 |
| `workspace/agents/agent-card.tsx` | 语义并集（保留本地基底） | 保留本地 canonical 资源卡（favorite、read_only、resolveAgentBadges 本地化标签、`exportAgent` zip 导出、删除确认）；吸收上游 `exporting` 禁用态。未采用上游 `exportAgentPackage` JSON 导出与 `AgentSettingsDialog` 设置按钮（dialog 本地已删；`core/agents/api.ts` 的 `exportAgentPackage` 仍在）。 |
| `workspace/artifacts/artifact-file-detail.tsx` | 导入并集 | 同时保留本地 `isFaultTreeArtifact` 与上游 `parseWriteFileArtifact`（两处调用均在合并体）。 |
| `workspace/artifacts/context.tsx` | 语义并集 | 采用上游 v2.2.0 `useArtifactDrafts`（owner/generation 围栏 + `App/ layout` 的 `ArtifactDraftsProvider`，4-a 已接）、`autoOpen`/`autoSelect`/`select(autoSelect)`；**保留**本地“普通聊天重访默认关闭面板、static 保留持久 open”修复（a82258848）。beforeUnload 提示由 draft-context 承担。 |
| `workspace/capabilities/capability-center.tsx` | 语义并集 | 上游 v2.2.0 版（extensions tab、hydration gate、WorkspaceSidebarTrigger）为基底，保留本地 `type-compact`/`type-supporting` 排版；合并后无路由挂载（资源中心由 `ResourceGallery` 承担），组件保留。 |
| `workspace/capabilities/mcp-plugin-manager.tsx` | 取上游 v2.2.0 重写（含排版） | 上游将旧 CapabilityCard 版改为 `PluginDirectory`/`PluginIconPicker`/`useMCPConfig(scope)`/icon 上传/错误提示；本地旧版被完整取代，自动合并尾部已带本地 typography；补回 `Trash2Icon` 引用。 |
| `workspace/capabilities/plugin-gallery.tsx` | 取上游 v2.2.0 重写 | 上游能力目录/安装态/分类/个人与平台分区/`pluginSettingsAdapters` 替换本地旧 Lark 卡片版；RBAC 判断从上游 `admin` 适配为本地 `super_admin`。 |
| `workspace/capabilities/skill-gallery.tsx` | 语义并集 | 本地 presentation/SkillList/导出对话框主体保留，补入上游 `SkillDiagnostics`（admin 且非 static）；RBAC 适配 `super_admin`；按 item 61 不再挂载于能力中心（`ResourceGallery` 移除叠挂）。 |
| `workspace/channels/channel-runtime-config-dialog.tsx` | 语义并集 | 采用上游 v2.2.0 WeChat QR 登录/扫码完成/binding 续跑/step 生命周期；本地 `type-supporting` 标签与 secret input 防自动填充属性保留。 |
| `workspace/channels/workspace-channels-list.tsx` | 语义并集 | 采用上游 v2.2.0 列布局（`channelProviderName` 本地化名称、`ChannelScheduledUpdates`、wechat binding-code/QR 流程）；保留本地 typography 与 `startConnect` 行为。 |
| `workspace/chats/chat-page.tsx` | 语义并集（本地 `useThreadPage` 视图 + 上游新特性） | 保留本地 `useThreadPage`/`turnSubmit` 架构与 Welcome/ProjectAffiliationBadge/`ThreadScheduledTasksLink`；接入上游 model control 提交卡/摘要、knowledge scope 选择器与 snapshot、`useThreadPage` 内已读标记/通知 body/schedule 事件行、`ThreadExtensionActions`、`WorkspaceSidebarTrigger`、`GoalStatus` outcome/props、`editLockedByGoal`、human-input scope、`canStopStreaming`/`canCreateRuns`、`projectId`/`onReferenceFileAttached`/`onSubmit`。 |
| `workspace/citations/citation-link.tsx` | 并集 | 保留本地 `EvidenceCitationLink`/`runId` 证据弹层与 `isSafeHref` 防线；吸收上游 `KnowledgeCitationLink`（`#knowledge-*`）。 |
| `workspace/export-trigger.tsx` | 并集 | 保留本地 `data-testid="export-trigger-button"`；吸收上游 `disabled={exporting \\|\\| thread.isLoading}`。 |
| `workspace/goal-status.tsx` | 取上游 v2.2.0 + 本地排版 | 上游 goal bar 2.0（outcome/met/stopped/paused/details/assumption）完整吸收；本地 `type-supporting`/`type-compact` 保留；本地 continuation 计数展示由上游 `continuing` chip/tooltip 覆盖。 |
| `workspace/input-box-helpers.ts` | 并集 | 吸收上游 `SlashCommandSuggestion`、`getLeadingSlashCommandQuery`、`filterSkillsForAgent`、`getMatchingSlashCommands`；保留本地 `getResolvedMode` 与 `buildHiddenConversationQuoteMessage`（本地 hooks 兼容导出）。 |
| `workspace/input-box.tsx` | 以**上游 v2.2.0 实现为基底** + 本地企业扩展 graft | 采用上游 v2.2.0 composer（inline `@` references/mention picker/extension mentions、conversation capability reconcile、reasoning contract、project document references、composer draft `retireSentComposerDraft`/accepted 生命周期、`canCreateRuns`/`submit` 权限门、模型/命令建议）；graft 本地扩展：`allowedSkillNames`（`offerableSkills` 名称/slug/resource-id 闭包）、`skillInvocationEnabled`（禁用技能 mention）、`selectedTags`/`onRemoveTag`、`pendingTemplate`/`clearInjectedTemplateKey`/`onPendingTemplateConsumed`、`showDisclaimer`、`turnSubmit` 控制器接入（`onSubmit` 优先，其次 `turnSubmit.submit` + 草稿 ports）、`data-testid="input-box"`、本地 typography。移除 `ConfettiButton` 引用（本地已删 canvas-confetti 依赖，用已导入 `Button` 等价呈现 surprise-me 入口）；警告 i18n 键全部存在。 |
| `workspace/messages/human-input-card.tsx` | 并集 | 本地 `type-supporting` + 上游 `components={markdownComponents}`。 |
| `workspace/messages/markdown-link.tsx` | 并集 | `createMarkdownLinkComponent(threadId?, knowledgeSources = [], runId?)`：上游知识来源/artifact-path context/UnsafeLink/相对 artifact 解析 + 本地 `citation:` evidence `runId` 传递与安全校验并集。 |
| `workspace/messages/message-list-item.tsx` | 并集 | 上游 `knowledgeSources`/`durationSeconds`/`editLockedByGoal`/focus-within/MessageReasoning/KnowledgeScopeSummary/附件增长；本地 evidence `runId` 透传（调用改 `(threadId, knowledgeSources, runId)`）、typography 保留。 |
| `workspace/messages/message-list.tsx` | 导入并集 | 本地 `DropdownMenu`/branch More 菜单/run duration 与上游 `KnowledgeSourcesProvider`/`collectThreadArtifactPaths`/`createKnowledgeSourceReader`/`placeTaskEvents`/`scheduledTaskEvents`/skill usage/`editLockedByGoal` 共存（正文已自动合并，补齐导入）。 |
| `workspace/messages/run-duration.tsx` | 并集 | 采用上游 `RunDurationLabel`(span)+`RunDuration` 结构；保留本地 `type-supporting` 排版与 `data-testid="run-duration"`。 |
| `workspace/messages/subtask-card.tsx` | 并集 | 本地 `type-supporting` + 上游 `components={reportComponents}`。 |
| `workspace/projects/project-documents-section.tsx` | 并集 | 本地 typography + 上游 `threadTitle(group.display_name, t.projects.untitled)`。 |
| `workspace/recent-chat-list.tsx` | 并集 | 上游未读点 `ThreadUnreadDot` + 本地化 channel title + 本地 typography；保留本地分支/固定/title 逻辑。 |
| `workspace/scheduled-task-schedule-input.tsx` | 并集 | 上游 `minIntervalAmount` 分钟换算提示逻辑 + 本地 typography。 |
| `workspace/settings/channels-settings-page.tsx` | 上游 v2.2.0 基底 + 本地能力过滤 | 吸收上游 wechat/binding-code/ChannelScheduledUpdates/runtimeAvailable/canConnect 逻辑与 channelProviderName；保留本地 `visibleProviders = providers.filter(isUsableChannelProvider)` 企业可见性门与 typography。 |
| `workspace/settings/settings-dialog.tsx` | 语义并集 | 上游动态 import（10 页，含模型/用户）、models/users 分区、admin-only users、深链回退 + 本地 sections（integrations/skills/tools 入口与 legacy 重定向）、`sectionAvailability` 能力门、workbench class/testid/`type-body`；RBAC 适配 `super_admin`。 |
| `workspace/sidecar/sidecar-panel.tsx` | 并集 | 上游 `thinkingRequired` 包裹 + 本地 typography（flash/thinking 描述 `type-compact`）。 |
| `workspace/thread-scheduled-tasks-link.tsx`（UD，上游删） | 保留本地实现 | 本地 63c1ee045 的会话关联任务 Sheet（含 run 摘要/历史）为本地页面/测试使用；上游以 `thread-scheduled-tasks-button.tsx`（链接至重构后的任务页）替代，二者同一位置互斥，保留本地超集；上游 button 文件留树未挂载（记录）。 |
| `workspace/workspace-container.tsx` | 并集 | 本地 workbench class/`capabilities` LINKABLE 保留；吸收上游 `WorkspaceSidebarTrigger` 与 `scheduled-tasks`/`agents` 面包屑标签；**未采纳**上游 GitHub 外链 footer（P5/D3）并清理未用导入。 |
| `workspace/workspace-sidebar.tsx` | 取上游 v2.2.0 + 本地属性 | 上游 `WorkspaceSidebarFrame`/`WorkspaceSidebarContents`/`useThreadActivity`/`PluginNavigation`/移动端 rail + 本地 `workbench-sidebar` class、`data-testid="sidebar"`。 |

### 16.2 item 61：能力中心双挂载收口（Decision 4 选项 A）

- **收口前（本地 HEAD）**：`ResourceGallery`（`/workspace/capabilities/[tab]` 实际渲染面）在 `skills` tab 竖排 `<SkillList/> + <SkillGallery/>`，在 `connectors` tab 竖排 `<ConnectorList/> + <PluginGallery/>`——双接口、双搜索、SkillGallery 走旧 `/api/skills`；`capability-center.tsx` 另有 plugins/skills/extensions 旧挂载且无路由。
- **收口后**：
  - `frontend/src/components/workspace/resources/resource-gallery.tsx`：5 tab `agents | skills | connectors | plugins | extensions`。`agents`→`AgentList`（canonical `/api/resources`）；`skills`→`SkillList`（canonical `/api/resources`，移除 `SkillGallery` 叠挂）+ admin 且非 static 时挂载上游 `SkillDiagnostics`；`connectors`→仅 `ConnectorList`（业务连接器，移除 `PluginGallery` 叠挂）；`plugins`→上游 `PluginGallery`（MCP/OAuth/能力目录）；`extensions`→上游 `ExtensionGallery`。`PluginGallery`/`ExtensionGallery` 走 `dynamic()` 保持分包边界（P4）。
  - `frontend/src/app/workspace/capabilities/[tab]/page.tsx`：TABS 扩至 5 项；`frontend/src/app/workspace/capabilities/page.tsx`：保留 `?tab=` → `/workspace/capabilities/{tab}` 并透传其它 query（如 `?plugin=lark`、`?tab=extensions` 上游链接不再丢失）；`resources/page.tsx` 旧路径仍重定向 agents。
  - `PluginGallery` 的 Lark 设置经 `plugin-adapters.tsx` 动态导入：上游 `./lark-plugin-settings` 在本地已被 #68 去重删除，改指本地唯一属主 `@/components/workspace/settings/integrations-settings-page`（`IntegrationsSettingsPage`），维持同一分包缝。
  - `skill-export-dialog.tsx`（暗冲突并集版，含上游 null/空列表区分）保留在树内，但 canonical `SkillList` 维持 `/api/resources/{id}/export` 导出（Decision 4 A + Decision 5 A 单一权威，不重新引入旧 `/api/skills/custom/*` 导出路径）；`skill-gallery.tsx` 虽不再挂载，其 `SkillExportDialog` 挂载逻辑保留供后续重指（待定，16.4）。
  - 依赖/引用清理：`resource-gallery.tsx` 不再引用 `SkillGallery`；`plugin-adapters.tsx` 修复唯一悬空引用；无新增依赖，`pnpm-lock.yaml` 未变（无需重生成）。

### 16.3 item 60：离线过滤前端落位复核（Decision 5 选项 A）——结论

- **单一策略点（后端）**：`backend/app/agentplatform/skills/storage.py::is_skill_blocked_offline`（`requires_internet and is_offline()`，`is_offline()` 来自 `config/network_mode.py`）与 `apply_offline_skill_policy`（转调 harness `deerflow.skills.storage.skill_storage` 共享实现）。canonical 全链路一致执行：`ResourceService.list`（`resources/service.py:298-312`，离线时在分页前过滤联网技能，`total` 精确）；`routers/resources.py`（detail/legacy alias/update/export 等入口 `_offline_skill_blocked` → `_raise_skill_unavailable_offline`）；run 准备 `canonical_agent_run_preparation.py:303` 过滤冻结技能定义；`resources/runtime.py:204/260` 过滤选择；旧 `/api/skills` router（`routers/skills.py:352/749/1121`）与 harness slash/prompt（`skills/slash.py`、`lead_agent/prompt.py`）同样走 `apply_offline_skill_policy`。
- **前端复核结果**：前端 **没有** 第二处离线过滤/禁用逻辑；`requires_internet` 仅在 `core/skills/type.ts` 与 `core/skills/api.ts` 类型/映射中保留，无组件消费；所有技能列表（`SkillList`/能力中心、composer `useSkills`、agent 编辑页、详情页）走 canonical `core/skills/api.ts`（`/api/resources?type=skill` 与 `/api/resources/{id}`），离线技能在服务端即被过滤/404，因此不存在“一处过滤一处可点”。`composer` 的 `offerableSkills`/`agentSkillNames` 只做企业闭包过滤（名称/slug/resource-id），不承担 offline 判断；`resolveComposerDraft` 对不可用技能回退为可编辑文本。`SkillDiagnostics` 读取的 custom skills 文件诊断不是可执行入口，不构成可点面。
- **仍存缺口（记录，归 Wave 5/后续）**：① 旧 `/api/skills*` 路由仍保留且仅部分路径（export-manifest/diagnostics 等）未逐一复查离线分支；本轮 canonical UI 不调用它们（`SkillExportDialog` 未挂载）。② `requires_internet` 字段仍从 canonical detail 映射但无独立“离线不可用”UI 标签——因离线时列表/详情已由服务端拦截，仅影响缓存过期窗口（`IDEER_NETWORK_MODE` 为进程级启动配置，无运行时切换，窗口可忽略）。③ 前端无离线技能过滤单测（依赖服务端语义），建议 Wave 5 增加契约/集成回归。

### 16.4 上游 agent chat 新特性协同接入点

- **`frontend/src/core/threads/use-thread-page.ts`**（三个聊天路由共享 seam）：新增 `useThreadMetadata` 前置；`useMarkOpenThreadRead`（标记已读，`onFinish` 调用）；`useThreadScheduledTaskEvents`（返回 `scheduledTaskEvents`）；`onFinish` 通知 body 改用 `notificationBody`（按码点截断）；`useScheduleToolResultRefresh`；`useModelControl`（owner 按 `userId[:scale]:threadId`）+ `modelChoiceSummary`；`prepareModelSubmission`（模型提交命令解析 `modelTaskInput`、scope=task/conversation/turn、`selectThreadModel`、knowledge scope snapshot 注入 `KNOWLEDGE_SCOPE_KEY`、静默/错误 toast、epoch 围栏）；`handleEditAndRegenerate` 透传 `additionalKwargs`；`useThreadPage` 接受 `userId`/`modelControlScope`。权限（`canStopStreaming`/`canCreateRuns`）在路由用本地 RBAC 计算后传 InputBox。
- **`frontend/src/app/workspace/chats/[thread_id]/page.tsx`**（工作区聊天）：接 model control 卡/摘要、`prepareModelSubmission`→`turnSubmit.submit`、`scheduledTaskEvents`、`ThreadExtensionActions`、`GoalStatus` outcome/isRunning/hasOpenHumanInputCard、`editLockedByGoal`、`canStopStreaming`/`canCreateRuns`、`projectId`/`onReferenceFileAttached`、`WorkspaceSidebarTrigger`；保留本地 scenario binding、`AgentKnowledgeScope` 选择器与 `runtime_knowledge_scope` 收窄（与上游通用 `KnowledgeScopeSelection` 选择器不重复挂载，企业路径保持本地能力中心口径）。
- **`frontend/src/app/workspace/agents/[agent_name]/chats/[thread_id]/page.tsx`**（Agent 聊天，4-a 保留本地架构的待定项）：接 model control 卡/摘要、上游 `KnowledgeScopeSelector`（`knowledgeScopeControl`，由 `agent.knowledge_scope` 初始化 + 会话内 override + `scopeSelectionEnabled` 门控 + `agentUnavailable` 提示）、`knowledge_scope` snapshot 进入提交/human-input/编辑重跑；接 `scheduledTaskEvents`/`ThreadExtensionActions`/`GoalStatus` outcome/`editLockedByGoal`/`canStopStreaming`/`canCreateRuns`/`projectId`；恢复上游 `agent-welcome.tsx` 并在欢迎区保留本地 `skilledAt` 技能标题；`createHumanInputSubmitter` 增加可选 `additionalKwargs` 以携带 scope。
- **`frontend/src/components/workspace/chats/chat-page.tsx`**（默认/showcase 视图）：同上默认 `lead_agent` 通用 knowledge scope（`ALL_KNOWLEDGE_SCOPE` 初值 + 会话切换重置）、model control、已读通知、schedule 事件行、extension actions、goal outcome、权限门控。
- 邻近已解文件小改：`core/messages/human-input.ts`（submitter `additionalKwargs`）；`core/channels/provider-state.ts`（修复 4-a 合并遗留的多余 `}` 语法缺陷）；`core/skills/api.ts`（补 `SkillLoadDiagnostic` 类型导入）；`core/threads/hooks.ts`（补回本地 TTFT 展示标记所需 `hasContent` 导入）；`core/mcp/hooks.ts`、`settings/model-settings-page.tsx`、`settings/user-settings-page.tsx`（上游 `admin`→本地 RBAC `super_admin`）；`workspace-settings-deep-link.tsx`（`SettingsSection` 增补 integrations/skills/tools 键）；`workspace/resources/resource-gallery.tsx`（item 61）。

### 16.5 Gate A（components 暗冲突）与验证

- **Gate A（23 个 `AUTO-MERGED` components 暗冲突）**：逐文件比对 merge-base→HEAD 的本地新增行均在合并结果中逐字保留（脚本核对 23/23 全 OK，含 `prompt-input`、`artifact-*prev*`、`skill-export-dialog`、`chat-box`、`message-group`、`memory/notification settings`、`thread-delete-dialog`、`workspace-nav-menu` 等）；人工复核本地安全/权限口径：`chat-box` 右侧面板布局本地注释与逻辑保留、`gateway-offline-banner` 离线探测保留、`skill-export-dialog` 本地校验与上游 null/空区分并集、`workspace-nav-menu` 本地超级/部门管理员 RBAC、`thread-delete-dialog` 本地删除语义。`DARK_CONFLICTS` 中 components `CONFLICT` 项即本批 30 UU 表（16.1）。
- **静态核对**：`frontend/src` 冲突标记 0；`git ls-files -u frontend/src/components` 0（37 路径全部 staged）；以 TS 5.9.3 解析全部 723 个 `frontend/src` 文件 **0 语法错误**；本地/别名 import 解析 0 缺失、命名导出 0 缺失、package.json 依赖 0 缺失；语义扫描 TS2304/2552（Cannot find name）**0**（修复上述 4 处历史合并遗留后）；新用 i18n 键（`surpriseMe*`/`mention*`/`startTurnUnavailable`/`goalBar`/`knowledge.scope.agentUnavailable`/`settings.sections.{models,users}`/`capabilities.plugins`/`extensions.title`）en/zh 均在位；`capabilities/[tab]` 5 项与侧栏入口核对（本地 capabilities 入口指向 `/workspace/capabilities/agents`，旧 `/workspace/capabilities?tab=*` 保留重定向）。
- **未运行（记录）**：`pnpm check` / `pnpm test` 未运行——`frontend/node_modules` 不存在；尝试 `pnpm install --offline --ignore-scripts --frozen-lockfile`（pnpm 10.26.2，共享 store）在 1392 包复用后因缺离线 tarball `@lezer/highlight@1.2.5`（registry.npmmirror.com）失败退出，未联网重试，未改动 lock/manifest。静态替代见上；需 4-c 依赖就绪后跑 `pnpm check`/双轨测试。
- **4-c 测试影响（未改任何 tests）**：① `ai-elements/{checkpoint,context,sources}.test.tsx` 引用已删除组件需移除/改测；`resource-gallery.test.tsx` 需改 5 tab/`WorkspaceSidebarTrigger`/Admin diagnostics/SkillList-only；`lazy-panels.test.ts` 设置对话框 dynamic 计数（本地 integrations 页使 9→10）；② composer：`input-box-helpers.test.ts`（`getLeadingSlashCommandQuery`/`filterSkillsForAgent`/`getMatchingSlashCommands` 取代 `getLeadingSlashSkillQuery`）、`input-box-skill-hydration`（chip→inline `@` 引用）、`input-box-project-attachment`（local/upstream 两版合并，`onSubmit`/`turnSubmit` 均支持）、`input-box-empty-skills`/`send-gating`/`stop-gating`/`failed-upload`/`mentions`/`command-suggestion-ime`/`pending-template`/`input-box.test` 的 props/mocks/选择器；③ `use-thread-page.test.tsx` 需 mock `useMarkOpenThreadRead`/`useThreadScheduledTaskEvents`/`useScheduleToolResultRefresh`/`useModelControl` 与通知 body 断言；三个聊天页测试需补 `useAuth`（权限门控）、`useThreadPage` mock 返回新字段（`modelControl`/`modelChoiceSummary`/`prepareModelSubmission`/`scheduledTaskEvents`）；④ `settings/model-settings-page.dom.test` 等 admin mock 角色由 `admin` 改 `super_admin`；`agent-reasoning-settings`/`agent-tool-groups-knowledge`/`agent-display-name`/`agent-capability-selection` 上游测试与被删 `AgentSettingsDialog` 的适配（含 `agent-capability-selection` 单测保留）；`mobile-nav`/`docs-search-mobile` 上游新增用例可直接跑（品牌 iDeer 断言按需更新）；⑤ E2E `mcp-settings.spec.ts`/`integrations.spec.ts`/`capability-center.spec.ts`/`bookmark-plugin.spec.ts` 按新 tab 路由（`/workspace/capabilities/plugins`、`?tab=plugins|extensions` 重定向）更新；`chat.spec.ts`/`workflows/slash-skill.spec.ts` 的 `/skill` chip 交互改 `@` 引用或保留兼容路径；`sidebar.spec.ts` 采纳上游 WorkspaceSidebarFrame 行为。

### 16.6 待定 / 跨批移交

- **4-c 入口**：frontend tests 37 个 UU + 上述非 UU 测试适配；`pnpm install`（需网络补 `@lezer/highlight@1.2.5` 等）后跑 `pnpm check`/`pnpm test`/Mock E2E 与四层 entry-parity 全量核对；`frontend/tests/unit/components/workspace/resources/resource-gallery.test.tsx` 与 `lazy-panels.test.ts` 当前必然不一致（本批已列原因）。
- **本地 `use-input-box-*`/`input-box-model-menus`/`input-box-skill-suggestions`/`input-box-tool-buttons`/`slash-overlay` 等 refactor 模块**：上游 v2.2.0 composer 内联实现取代其职责，本批保留未删（避免超范围删除；它们仍可解析）+ `input-box-helpers` 本地辅助函数保留；是否回收/迁移到新 composer 结构待后续清理决策。
- **上游 AgentSettingsDialog 能力缺口**：`mcp_plugins`/`knowledge_scope` 默认值编辑与 `agent-capability-selection.tsx` 接线未进入本地 agent 编辑页（本地 dialog 已删）；待产品/4-c 决定是在本地编辑页补字段还是恢复 dialog。
- **`SkillExportDialog`**：未挂载（canonical export 保留）；若后续要求管理员清单预览需先将 `core/skills/export.ts` 指向 canonical `/api/resources` 后端端点。
- **Workspace 聊天通用 `KnowledgeScopeSelector`**：本地工作区路由保留 `AgentKnowledgeScope` 选择器与 `runtime_knowledge_scope`，未叠挂上游通用选择器（避免双选择器）；agent/showcase 路由已接上游选择器。
- **上游 `workspace 激活`**：`frontend/src/components/workspace/plugin-page.tsx` 链接 `/workspace/capabilities?tab=extensions` 已由重定向处理；上游 `thread-scheduled-tasks-button.tsx` 与 `agent-capability-selection.tsx` 组件留树未挂载。
- **上下文其他**：`backend/tests` 86、backend docs 16、workflows 8、scripts/docs/docker/uv.lock 等 187 未解路径留后续 Wave；`upstream_baseline` pin `345f08be` 与 `file_budget` 66 未动；`document-policy.json` 本批仅刷新本目录文档 `inventory.files` sha256/lines 与 `UPSTREAM_PATCH_LEDGER.md` supplements 指纹。

## §17 Wave 4-c 执行记录（2026-12-23，合并进行中态，未提交）

任务面：handoff `wave4c-frontend-tests-ep.md`——`frontend/tests` 37 路径冲突全部解决并 `git add`；§16.5 测试影响清单适配；memory proxy 路径穿越回归保留并补强；能力中心/斜杠技能 Mock E2E 对齐新行为；26 个 `AUTO-MERGED` frontend tests Gate A 并集审计；依赖安装与 `pnpm check`、双轨单测、Mock E2E；四层 entry-parity；台账/指针/document-policy 更新。本批**未 commit / 未 `merge --continue` / 未推送 / 未改 develop**；未触碰 backend/scripts/docs 的 UU。**剩余唯一未解路径 187 → 150**（`frontend/tests` 未解 0；150 = backend/tests 86、backend/docs 16、scripts 8、.github 8、docker 6、skills 5、resources 3、根/治理/其他 18）。

### 17.1 Frontend tests 37 路径处置表（全部 staged）

| 路径（`frontend/tests/` 前缀省略） | 处置 | 依据与要点 |
| --- | --- | --- |
| `e2e/agent-chat.spec.ts` | 取本地 | 保留本地编辑页/路由适配（AgentSettingsDialog 已删）。 |
| `e2e/agent-settings-layout.spec.ts` | 取本地删除 | 被测 AgentSettingsDialog 已删除。 |
| `e2e/capability-center.spec.ts` | 重建合并 | 5 tab（agents/skills/connectors/plugins/extensions）；skills 用 canonical `SkillList` cards（`[data-slot="card"]`）+ admin `SkillDiagnostics`；plugins=`PluginGallery`；保留 zh/en curated copy、搜索、移动端、MCP 错误、插件过滤/分类/manifest；插件路由统一 `/workspace/capabilities/plugins`；`mockCatalog` 同时 mock `/api/resources` 与 `/api/mcp/personal/config`。 |
| `e2e/chat.spec.ts` | 上游 + 本地回归并集 | 上游 v2.2.0 套件为基底；追加本地回归：edit-rerun、scenario 快速入口、disclaimer、失败上传草稿保留、隔离断言改用 `@dat` inline reference；imports `MOCK_RUN_ID`/`MOCK_THREAD_ID_2`/`MockThread`。 |
| `e2e/integrations.spec.ts` | 上游适配 | Lark 全部路由 `/workspace/capabilities/plugins?plugin=lark`，dialog `Lark / Feishu`。 |
| `e2e/mcp-settings.spec.ts` | 上游适配 | 路由 `/workspace/capabilities/plugins`；远程 MCP 入口 `My plugins`，dialog `Edit Server`。 |
| `e2e/scheduled-tasks.spec.ts` | 并集 | 收上游新套件；thread header 用例适配本地 `ThreadScheduledTasksLink` 的 href/click。 |
| `e2e/sidebar.spec.ts` | 本地 + 上游并集 | 保留本地断言；吸收上游 collapsed/mobile nav 行为，`/workspace/agents` 改 `/workspace/capabilities/agents`。 |
| `e2e/thread-history.spec.ts` | 并集 | 上游 poll 稳定化 + 本地断言并集。 |
| `e2e/thread-ordering.spec.ts` | 并集 | 保留本地 poll 实现，吸收上游注释。 |
| `e2e/utils/mock-api.ts` | 上游基底 + 本地路由并集 | 以上游 stage3 重建，graft 本地 canonical `/api/resources`、admin、memory、tools、workflows、skills、mcp config、artifact mock、auth/me override 等路由与类型；`handleRunStream` 扩展 `streamedMessages`/`runId` 选项；保留 `canonicalResourceOf` 等 canonical 映射。 |
| `e2e-real-backend/auth-disabled-contract.spec.ts` | 并集 | 权限清单取 15 项并集（threads/runs、assistants:read、models:read、memory:read/write、agents:read/write、projects:*），保留本地 `system_role:"user"` 身份。 |
| `unit/components/workspace/agents/agent-display-name.dom.test.tsx` | 取本地删除 | 被测 AgentSettingsDialog 已删除。 |
| `unit/components/workspace/capabilities/mcp-plugin-manager.dom.test.tsx` | 取上游 | 上游 19 用例通过。 |
| `unit/components/workspace/input-box-helpers.test.ts` | 取上游 | 上游 helpers（`getLeadingSlashCommandQuery`/`filterSkillsForAgent`/`getMatchingSlashCommands`）42 用例通过。 |
| `unit/components/workspace/input-box-project-attachment.dom.test.tsx` | 并集 | 本地 turnSubmit 路径 + 上游 onSubmit 生命周期并集；12 用例通过。 |
| `unit/components/workspace/input-box-skill-hydration.dom.test.tsx` | 本地 + 上游并集 | chip→inline `@` 引用适配；吸收上游 agentSkillNames 用例；旧 slug/id 断言改 graceful degradation；9 用例通过。 |
| `unit/components/workspace/lazy-panels.test.ts` | 适配 | 动态分区计数 9→10（含 integrations/models/users）。 |
| `unit/components/workspace/projects-section-nested-menu.dom.test.tsx` | 取上游 | 上游用例通过。 |
| `unit/core/agents/api.test.ts` | 并集 | 保留本地 canonical `/api/resources` agents API，吸收上游新增错误/包接口。 |
| `unit/core/api/api-client.test.ts` | 本地 | 保留本地拆分文件；补 `RunsClient` mock（`asyncCaller`/`stream`/`joinStream`/`cancel`）。 |
| `unit/core/api/errors.test.ts` | AA 并集转 Vitest | 本地 + 上游错误解析断言并集。 |
| `unit/core/api/fetcher.test.ts` | AA 并集转 Vitest | 保留 Request/CSRF 语义；auth/types mock 用 importOriginal。 |
| `unit/core/artifacts/loader.test.ts` | 并集 | 上游 preview/revision 用例并入；保留本地 `loadArtifactContentFromToolCall`。 |
| `unit/core/artifacts/preview.test.ts` | 并集 | 本地断言 + 上游 `parseWriteFileArtifact`。 |
| `unit/core/artifacts/utils.test.ts` | 取上游增量 | 上游新增断言保留。 |
| `unit/core/i18n/translations.test.ts` | 并集 | 保留本地 iDeer copy；吸收上游 `loadTranslations`。 |
| `unit/core/mcp/hooks.test.ts` | 重写合并 | 真实 api + mock fetcher/sonner/AuthProvider；覆盖本地 hook 用例与上游 option-builder。 |
| `unit/core/messages/utils.test.ts` | 本地 + 上游并集 | 保留本地完整套件 + 上游顶层新增用例。 |
| `unit/core/models/api.test.ts` | 并集 + 源修复 | 采用上游 `throwGatewayApiError` 错误文案；测试用动态 UnauthorizedError。 |
| `unit/core/skills/api.test.ts` | 并集 | 保留本地 canonical `/api/resources` 技能 API + 上游 `SkillRequestError`/diagnostics/reload/archive/export 增量。 |
| `unit/core/tasks/subtask-result.test.ts` | 并集 | 本地 legacy + 上游 structured/hasSubtask/derivePending/contract fixture（经 `process.cwd()` 解析路径）。 |
| `unit/core/threads/utils.test.ts` | 并集 + 源修复 | 保留本地断言；`textOfMessage` 收上游 flat array join。 |
| `unit/core/uploads/api.test.ts` | 并集 + 源修复 | 保留本地 `code_packages`/`traceId`/`encodeURIComponent`；吸收上游 rich error detail 格式化。 |
| `unit/core/utils/files.test.ts` | AA 并集转 Vitest | 本地 + 上游断言并集。 |
| `unit/core/utils/markdown.test.ts` | AA 并集转 Vitest | 本地 + 上游断言并集。 |
| `unit/lib/ime.test.ts` | AA 并集转 Vitest | 保留本地 IME 断言，类型改 `ReactKeyboardEvent<HTMLElement>`。 |

### 17.2 §16.5 测试影响清单适配完成度

- **已移除组件用例**：删除 `agent-reasoning-settings.dom.test.tsx`、`agent-tool-groups-knowledge.dom.test.tsx`（AgentSettingsDialog 已删；编辑页套件覆盖基础行为；`knowledge_scope` 默认编辑缺口留待产品决策）及 `ai-elements/{canvas,checkpoint,connection,context,controls,edge,edge-helpers,image,node,open-in-chat,panel,plan,sources,toolbar,xyflow-wrappers}.test.tsx`（上游 #7543 删除组件）；`agent-display-name`/`agent-settings-layout` 随组件删除。
- **能力中心**：`resource-gallery.test.tsx` 改 5 tab（agents/skills/connectors/plugins/extensions）、canonical `SkillList` + admin `SkillDiagnostics`、`PluginGallery`/`ExtensionGallery`、`WorkspaceSidebarTrigger`，断言 `SkillGallery` 不再挂载；`lazy-panels.test.ts` 适配 10 个 dynamic 分区。`capability-center.spec.ts` 按 5 tab/SkillList card/新插件路由重建（见 17.1）。
- **Composer 改版**：`input-box-helpers.test.ts` 取上游；`input-box-skill-hydration` chip→inline `@`；`input-box-project-attachment` 本地/上游并集；`input-box.test.tsx` 适配 mention-button/model-selector-trigger、移除静态欢迎建议、附件菜单、voice disabled、deep-merge i18n；`pending-template`/`failed-upload`/`sidecar-submit-failure` 补 SubtasksProvider/i18n mocks（80/8/12 等用例通过）；`send-gating`/`stop-gating`/`mentions`/`command-suggestion-ime` 等由全量 Vitest 通过验证；`chat.spec.ts` 已改用 `@` inline reference 并保留本地回归。
- **useThreadPage / 三个聊天页**：`use-thread-page.test.tsx` mock `useMarkOpenThreadRead`/`useThreadScheduledTaskEvents`/`useScheduleToolResultRefresh`/`useModelControl` 与 locale；三个聊天页测试补 `useAuth`（super_admin/权限）、`SubtasksProvider`、`useSidebar`、`useThread` context、`getToolResultStatus`/`AgentsApiDisabledError`/features hooks mock，并补 `modelControl`/`modelChoiceSummary`/`prepareModelSubmission`/`scheduledTaskEvents`/`markThreadRead` fixture 字段；`AgentWelcome` 改走 `presentAgent` 标题/描述（回退 agentName）。
- **设置/管理**：admin mock 角色统一 `admin`→`super_admin`（`showcase-layout-drafts`/`settings-dialog`/`user-settings-page`/`draft-context`/`AuthProvider`/`model-settings-page`/`mcp ownership` 等）；`oauth_provider` 补入 fixtures；`memory-settings-page` 补 `cognitiveStyle`/`unknown` 文案与上游 additive import normalization 断言（5 个旧拒绝用例改验证归一化后确认对话框）；`notification-settings` 隔离新 ChannelNotificationSettings；`channels-settings-page` 补 provider 名称/binding dialog copy；`user-settings-page` 期望 `Role: super_admin`；`settings-dialog` defaultSection 用例改 async `findByTestId` 适配 dynamic 分区。
- **E2E 路由/技能引用**：`mcp-settings`/`integrations`/`capability-center` 适配 `/workspace/capabilities/plugins`；`slash-skill.spec.ts` 全量改写为新 composer 行为：`@` 打开 `mention-picker`、Enter/点击插入 `inline-skill-reference`、`mention-button` 打开同一 picker、提交文本 `@deep-research ...` 与键盘/鼠标路径一致、composer 尺寸稳定（旧 slash-overlay/chip/skill-selector-trigger 断言移除）。
- **安全回归**：`tests/unit/app/api/memory/[...path]/route.test.ts` 保留原有 6 条路径穿越用例（多段 `..`、解码 `../../`、`%2e%2e`、嵌套 `..`、反斜杠、空段），并补强 4 条拒绝用例（`.` 段、`%2F`、`?`、`#` 注入）与 query 透传/带 query 的穿越拒绝用例；`tests/unit/app/api/memory/route.test.ts` 补 root query 透传；共 30 用例通过。`isSafeMemoryPathSegment` 与 pathname 前缀断言未削弱。

### 17.3 合并中最小源修复（frontend/src 与配置，记录依据）

| 文件 | 修复 | 依据 |
| --- | --- | --- |
| `core/threads/hooks.ts` | 删除 beginSend 后提前 `turnSubmit.markDispatched()`；上传成功后统一 `turnSubmit.markDispatched()`（由它触发 `onSent`） | 真实合并回归：失败上传测试要求草稿/附件在 dispatch 前保留；`failed-upload`/`sidecar-submit-failure`/`send-message-on-sent` 红→绿。 |
| `core/models/api.ts` | 列表错误改 `throwGatewayApiError(res, \`Failed to load models: ${status} ${statusText}\`.trim())` | 上游错误语义与合并测试期望。 |
| `core/uploads/api.ts` | 合并上游 `readErrorDetail`/`formatErrorDetail`/`formatValidationIssue`/`serializeStructuredDetail`，保留本地 `code_packages`/`traceId`/encode | 上传错误详情并集。 |
| `core/threads/utils.ts` | `textOfMessage` 采用上游 flat array join（含裸字符串） | 消息文本并集。 |
| `components/workspace/input-box.tsx` | model trigger 加 `aria-label`/`data-testid="model-selector-trigger"`；移除静态 welcome SuggestionList；点击空白面聚焦 textarea；import/未用清理 | 本地 composer 契约与上游 inline mentions 合并；输入框测试 80 通过。 |
| `app/(auth)/login/page.tsx`、`setup/page.tsx`、`app/workspace/admin/**/layout.tsx` | 混合登录/初始化页：iDeer 品牌、本地 `t.auth`/errors、setup-status、SSO next/remember、AuthDisabled fallback、`account_disabled` 跳转；setup 当前密码必填 | 本地 auth 契约 + 上游 v2.2.0 登录特性并集；login/setup/layout 测试通过。 |
| `core/auth/AuthProvider.tsx` | 保留上游未知态清除/重连与 `account_disabled`，登出 `redirectOn401:false`/失败硬跳转，返回路径兼容测试 mock pathname；本地测试“瞬时错误保留用户”改期望 unknown 清除（对齐上游 recovery 契约） | AuthProvider/recovery 测试 31/17 通过。 |
| `components/workspace/agent-welcome.tsx`、`app/workspace/agents/[agent_name]/chats/[thread_id]/page.tsx` | AgentWelcome 接收 `presentAgent` 标题/描述并回退 agentName；标题用 h2/type-page-title | 本地 curated welcome 契约 + 上游新组件；agent chat 页 49 通过。 |
| `components/workspace/chats/chat-box.tsx` | 外层跟踪 threadId 变化并 `deselect()`（因 MessageDetailsProvider 以 threadId 为 key 重挂载） | chat-box 线程切换测试 23 通过。 |
| `components/workspace/settings/memory-settings-page.tsx` | `isMemorySummaryEmpty` 对 `cognitiveStyle`/section 做可选防御 | 旧 fixture 缺 cognitiveStyle 崩溃；160 通过。 |
| `core/settings/local.ts`、`core/mcp/types.ts` | `safeLocalStorage.setItem/removeItem` 返回 boolean；MCP config 宽松 Record 字段 | 合并类型/设置兼容。 |
| 57 个 frontend/src 文件 | 上游新增/合并文件 utility text size（`text-xs/sm/lg/xl/2xl/text-[10px]/[11px]`）替换为本地 `type-compact`/`type-supporting`/`type-section-title`/`type-page-title` 角色类 | 本地 typography contract（禁止 utility text sizes）；3/3 通过。 |
| `core/i18n/locales/{en-US,zh-CN}.ts` | `scheduledTasks.create.leadAgent` 去除原始 `lead_agent` 标识符（默认 Agent / 默认 Agent） | 本地 readable raw-identifier guard；readable 测试通过。 |
| `frontend/eslint.config.js` | `allowDefaultProject` 增补 `tests/unit/components/workspace/messages/subtask-card.test.tsx`（6/8 槽） | 合并测试文件未被 project service 收录导致 ESLint parsing error；pnpm check 0 errors。 |

### 17.4 Gate A：26 个 AUTO-MERGED frontend tests 审计

逐文件对照 `DARK_CONFLICTS.txt` 的 26 条 `AUTO-MERGED frontend/tests`：相对本地 HEAD 均为“上游增量新增 + 本地断言保留”（0 本地断言丢失；少量删除行仅上游替换/本批适配），全部随双轨套件通过。逐文件：

| 文件 | 审计结果 |
| --- | --- |
| `e2e/artifact-preview.spec.ts` | 本地断言保留；+289 上游新用例；通过静态/编译核对。 |
| `e2e/artifact-table-preview.spec.ts` | +16 上游增量；本地断言保留。 |
| `e2e/channels.spec.ts` | +469 上游增量；DeerFlow→iDeer 品牌行由上游替换，本地语义保留。 |
| `e2e/settings-model-sync.spec.ts` | +4 上游增量；本地保留。 |
| `e2e/settings-sync.spec.ts` | +2 上游增量；本地保留。 |
| `e2e/sidecar-chat.spec.ts` | 上游 reasoning_effort 替换 + 本地注释/断言保留。 |
| `e2e/thread-list-infinite-scroll.spec.ts` | 上游新增套件替换旧 import，本地断言保留。 |
| `unit/components/workspace/artifacts/artifact-file-detail.dom.test.tsx` | 上游 mock 更新，本地浏览器预览断言保留；通过。 |
| `unit/components/workspace/artifacts/artifact-table-preview.dom.test.tsx` | +22 上游增量；通过。 |
| `unit/components/workspace/capabilities/skill-export-dialog.dom.test.tsx` | +49 上游增量；通过。 |
| `unit/components/workspace/citations/artifact-link.test.ts` | +1 上游增量；通过。 |
| `unit/components/workspace/conversation-reference-picker.dom.test.tsx` | +1 上游增量；通过。 |
| `unit/components/workspace/input-box-empty-skills.dom.test.tsx` | 上游 selector/描述更新，本地断言保留；通过。 |
| `unit/components/workspace/messages/markdown-link.test.ts` | +104 上游增量；通过。 |
| `unit/components/workspace/messages/message-group.test.ts` | +389 上游增量，本地用例保留；通过。 |
| `unit/components/workspace/messages/tool-call-details.dom.test.tsx` | 上游新增 + 本地 group helper 断言保留；通过。 |
| `unit/components/workspace/projects/project-documents-section.dom.test.tsx` | +35 上游增量；通过。 |
| `unit/components/workspace/thread-subagent-batches.dom.test.tsx` | +79 上游增量；通过。 |
| `unit/core/agents/features.test.ts` | +26 上游增量；通过。 |
| `unit/core/api/static-mode.test.ts` | +147 上游增量；通过。 |
| `unit/core/auth/server.test.ts` | 本地 SSR 契约保留；适配本地 RBAC（admin→super_admin）/后端 email/raw Cookie header/401 json mock；83 用例通过。 |
| `unit/core/messages/usage-model.test.ts` | +23 上游增量；通过。 |
| `unit/core/skills/slash.test.ts` | +8 上游增量；通过。 |
| `unit/core/threads/incremental-stream-state.dom.test.tsx` | +13 上游增量；通过。 |
| `unit/core/threads/local-turn-order.dom.test.tsx` | +72 上游增量；通过。 |
| `unit/core/threads/stream-options.test.ts` | 上游 mock 增量 + 本地断言保留；通过。 |

### 17.5 依赖、检查、测试与 entry-parity 结果

- **依赖安装**：网络可用；`pnpm install --frozen-lockfile --ignore-scripts` 成功（rc=0），未改 `package.json`/`pnpm-lock.yaml`。
- **静态检查**：`pnpm check` **rc=0**——ESLint 0 errors（1278 warnings，均为测试/上游既有风格告警）、`tsc --noEmit` 0 errors、Prettier 全部匹配。
- **双轨单测**：Vitest **350 files / 12616 tests 全部通过**；Rstest **3002 passed / 0 failed**（全量；本批将 flaky project-attachment 400ms 固定等待改 `waitFor`）。
- **memory proxy**：30 用例通过（路径穿越 10 条拒绝 + query 透传/穿越带 query 拒绝；票 59 回归保留）。
- **Mock E2E**：`capability-center.spec.ts` 与重写后的 `workflows/slash-skill.spec.ts` 已对齐新 5-tab/@ mention 行为并通过 `tsc`；Playwright 运行受本机缺少 Chromium revision 1234 阻塞（旧缓存仅 1217），`pnpm exec playwright install chromium` 已启动下载（详见收尾状态；若未完成记环境受限，不改测试绕过）。
- **四层 entry-parity**（`scripts/check-frontend-entry-parity.sh` 仅支持 git ref，当前未提交 merge 树用等价静态核对；`.entry-parity-routes.txt` 不存在，未使用旧缓存）：
  1. 路由：baseline 35 → 合并树 52；**lost 0**。
  2. 可见导航：**lost 1 = `/workspace/capabilities/experts`**，命中脚本 `DEFAULT_NAV_REMOVALS` 的 ADR-0007 明确退休项；其余全部保留。
  3. i18n sidebar keys：**lost 0**。
  4. API orphan：脚本权威 route dump 被 `backend/pyproject.toml` UU（4-d 范围）阻断（uv 无法解析冲突 TOML）；等价静态前缀核对 7 个前端 family 全部命中已挂载 router：`/api`（threads/runs/etc 泛化 router）、`/api/admin/knowledge`（admin_knowledge 前缀）、`/api/mcp`（mcp router `/api` 前缀）、`/api/mcp/personal`（personal_mcp 前缀）、`/api/memory/`（memory router `/api` 前缀）、`/api/v1/auth`（auth 前缀）、`/api/v1/auth/login`（auth `/login/local`）。待 4-d 解 `backend/pyproject.toml` 后复跑脚本权威 dump。

### 17.6 待定 / 移交

- **Mock E2E 复验**：Playwright Chromium 1234 安装完成后运行 `capability-center.spec.ts`/`workflows/slash-skill.spec.ts`（及能力中心相关 chat/sidebar）；若环境仍缺浏览器，记录命令与错误，不虚报通过。
- **entry-parity layer 4 权威复跑**：`backend/pyproject.toml` UU 解决（4-d）后失效缓存并跑 `scripts/check-frontend-entry-parity.sh`（或等价 create_app dump）。
- **4-d 入口**：backend test 基础设施（`backend/pyproject.toml`/`backend/uv.lock`/`_router_auth_helpers.py`/test layout Decision 3/backend tests 86 UU 等）与 backend docs 16、scripts 8、.github 8、docker 6、skills 5、resources 3 等剩余 150 路径。
- **保留的 4-b 待定**：`AgentSettingsDialog` 能力缺口（`mcp_plugins`/`knowledge_scope` 默认编辑）、`SkillExportDialog` 未挂载、`KnowledgeScopeSelector` 本地工作区双选择器决策、legacy composer refactor 模块回收、上游 `thread-scheduled-tasks-button`/`agent-capability-selection` 留树未挂载。

## §18 Wave 4-d 处置表（backend test infra + Decision 3 归位，2026-12-23）

范围：handoff `wave4d-backend-test-infra-layout.md`。未 commit / 未 `merge --continue` / 未推送。只处理本批列出的 backend test 基础设施 + `backend/tests` 冲突/DU/UA；未动 backend docs 16、scripts/.github/docker/skills/resources/根治理等 Wave 5 范围未解（本批后仍 61 个未解，见 §18.5）。

### 18.1 基础设施

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `backend/pyproject.toml` | 语义合并 | 版本取 `2.2.0`；`dependencies` 保留本地 `agentplatform-extension` 并保持 upstream 直接依赖顺序；dev deps 并集：保留本地 `pytest-xdist`、`pytest-cov`、`uvloop`，吸收上游 `quickjs`（POSIX workflow worker，可选 wheel）与 `ruff`；pytest markers 保留本地 `serial`/`requires_llm`/`external`/`live`/`stress`；uv workspace members/sources 保留本地 `agentplatform-extension`。 |
| `backend/uv.lock` | 再生成（非手拼） | `cp uv.lock uv.lock.conflicted_backup` 后以 `MERGE_HEAD:backend/uv.lock` 为基底，在 `backend/` 下执行 `UV_CACHE_DIR=/tmp/deer-flow-uv-cache /home/neowyh/orca/workspaces/iDeer/wave0-e-patch037-retry/dev-log/uv011/uv-x86_64-unknown-linux-gnu/uv lock`（uv 0.11.1，exit 0，`Resolved 262 packages in 7m 15s`；新增/更新含 `agentplatform-extension`、`bandit`、`coverage`、`pytest-cov`、`pytest-xdist`、`python-docx` 等）。随后 `uv lock --check` → `Resolved 262 packages in 13ms`。 |
| `backend/tests/AGENTS.md` | 并集合并 | 保留本地 `Run-scoped paths in integration tests` 段 + 吸收上游 v2.2.0 新增段（Managed DeepSeek compatibility / Readability fallback / Classification request packing / JEV screening / Deploy home permission / Workspace snapshots / Web model provider presets / Helm redis/postgres / Multi-instance harness / Launcher dotenv / Channel artifact turn sequencing）。 |
| `backend/tests/_router_auth_helpers.py` | 语义合并 | 保留本地 `auth_source=AUTH_SOURCE_AUTH_DISABLED` / owner_check 行为；吸收上游 `bind_current_user`。`_STUB_PERMISSIONS` 并集：`THREADS_*`/`RUNS_*` + 本地 `ASSISTANTS_READ`/`MODELS_READ` + 上游 `MEMORY_READ/WRITE`/`AGENTS_READ/WRITE` + `PROJECTS_*`（与 `app.gateway.authz._ALL_PERMISSIONS` 对齐）。 |
| `backend/tests/contracts/test_authorization_route_permissions.py` | 语义合并 | 6 处权限列表冲突全部按并集解决（ASSISTANTS_READ/MODELS_READ + MEMORY_READ/WRITE/AGENTS_READ/WRITE + PROJECTS_*），保留本地 RBAC/权限契约与上游新 memory/agents 路由权限断言。 |
| `backend/tests/blocking_io/test_channel_runtime_config_store.py` | 语义合并 | import 并集：保留本地 `AUTH_SOURCE_AUTH_DISABLED` + 上游 `SqlChannelRuntimeConfigStore`。 |
| `backend/.test_durations` | 取上游 | 本地 HEAD 无该文件（DU：deleted by us, updated by them）；恢复 `MERGE_HEAD:backend/.test_durations`（32395 行）并 stage。 |

### 18.2 Decision 3 归位/合并明细

原则：仅处理冲突/DU 涉及的上游测试；不批量移动无冲突本地自研测试。冲突解决策略：import/权限集合冲突取并集；内容冲突在保留本地断言前提下并入上游新增用例（both-sides）；确认为同一语义的块取较完整一侧。

#### A. 50 个 moved UU（`unit/**` 44 + `integration/**` 6）→ `backend/tests/test_*.py`

全部存在上游根 `MERGE_HEAD:backend/tests/<basename>`。处理：三方冲突解后写入根路径、`git rm` 本地 moved 副本、stage 根文件；`parents[n]` 按深度差修正。

| Local moved path (removed) | Root (kept) | 处理要点 |
| --- | --- | --- |
| `backend/tests/integration/api/test_auth_me_permissions.py` | `backend/tests/test_auth_me_permissions.py` | 权限并集。 |
| `backend/tests/integration/api/test_memory_router.py` | `backend/tests/test_memory_router.py` | import+内容并集。 |
| `backend/tests/integration/api/test_threads_router.py` | `backend/tests/test_threads_router.py` | 本地 run-skill-view cleanup + 上游 MCP session cleanup 都保留。 |
| `backend/tests/integration/sandbox/test_aio_sandbox.py` | `backend/tests/test_aio_sandbox.py` | 内容并集。 |
| `backend/tests/integration/sandbox/test_aio_sandbox_local_backend.py` | `backend/tests/test_aio_sandbox_local_backend.py` | 内容并集。 |
| `backend/tests/integration/sandbox/test_docker_sandbox_mode_detection.py` | `backend/tests/test_docker_sandbox_mode_detection.py` | import/marker 冲突修复，内容并集。 |
| `backend/tests/unit/agentplatform/test_run_worker_delivery.py` | `backend/tests/test_run_worker_delivery.py` | 内容并集。 |
| `backend/tests/unit/channels/test_channel_file_attachments.py` | `backend/tests/test_channel_file_attachments.py` | 内容并集。 |
| `backend/tests/unit/channels/test_channels.py` | `backend/tests/test_channels.py` | 内容并集。 |
| `backend/tests/unit/channels/test_dingtalk_channel.py` | `backend/tests/test_dingtalk_channel.py` | 内容并集；补回上游 guard-log 用例。 |
| `backend/tests/unit/gateway/test_agent_guidance_check.py` | `backend/tests/test_agent_guidance_check.py` | 内容并集。 |
| `backend/tests/unit/gateway/test_auth_config.py` | `backend/tests/test_auth_config.py` | 本地 prod-secret 断言 + 上游 replica-race 断言并存。 |
| `backend/tests/unit/gateway/test_durable_context_middleware.py` | `backend/tests/test_durable_context_middleware.py` | import 冲突。 |
| `backend/tests/unit/gateway/test_feedback.py` | `backend/tests/test_feedback.py` | 冲突清理，保留本地 `_TEST_USER_ID`。 |
| `backend/tests/unit/gateway/test_gateway_lifespan_shutdown.py` | `backend/tests/test_gateway_lifespan_shutdown.py` | 内容并集。 |
| `backend/tests/unit/gateway/test_gateway_services.py` | `backend/tests/test_gateway_services.py` | 内容并集。 |
| `backend/tests/unit/gateway/test_initialize_admin.py` | `backend/tests/test_initialize_admin.py` | 内容并集。 |
| `backend/tests/unit/gateway/test_langgraph_studio_routes.py` | `backend/tests/test_langgraph_studio_routes.py` | import/parents 修复。 |
| `backend/tests/unit/gateway/test_llm_error_handling_middleware.py` | `backend/tests/test_llm_error_handling_middleware.py` | import 并集。 |
| `backend/tests/unit/gateway/test_loop_detection_middleware.py` | `backend/tests/test_loop_detection_middleware.py` | 保留本地 skill-workflow 频控阈值用例 + 上游 warning/save-before-final-answer 用例；修复冲突导致的 import 语法。 |
| `backend/tests/unit/gateway/test_oidc_auth.py` | `backend/tests/test_oidc_auth.py` | 内容并集。 |
| `backend/tests/unit/gateway/test_subagent_executor.py` | `backend/tests/test_subagent_executor.py` | 内容并集；去除冲突引入的重复缩进 import。 |
| `backend/tests/unit/gateway/test_thread_runs_internal_scope.py` | `backend/tests/test_thread_runs_internal_scope.py` | 内容并集。 |
| `backend/tests/unit/gateway/test_thread_runs_page.py` | `backend/tests/test_thread_runs_page.py` | import 冲突。 |
| `backend/tests/unit/gateway/test_view_image_middleware.py` | `backend/tests/test_view_image_middleware.py` | 内容并集；修复缩进 import。 |
| `backend/tests/unit/mcp_tasks/test_mcp_task_service.py` | `backend/tests/test_mcp_task_service.py` | 内容并集；清理缩进 import。 |
| `backend/tests/unit/memory/test_deermem_self_contained.py` | `backend/tests/test_deermem_self_contained.py` | 内容并集（时间戳 helper 冲突按实际引用保留）。 |
| `backend/tests/unit/models/test_client_live_policy.py` | `backend/tests/test_client_live_policy.py` | 内容并集。 |
| `backend/tests/unit/models/test_codex_provider.py` | `backend/tests/test_codex_provider.py` | import 冲突。 |
| `backend/tests/unit/models/test_model_factory.py` | `backend/tests/test_model_factory.py` | 内容并集（本地 max_tokens + 上游 reasoning contract）；清理缩进 import。 |
| `backend/tests/unit/runtime/test_context_compaction.py` | `backend/tests/test_context_compaction.py` | import 冲突。 |
| `backend/tests/unit/runtime/test_run_event_store.py` | `backend/tests/test_run_event_store.py` | 内容并集；修复残留冲突标记。 |
| `backend/tests/unit/runtime/test_stream_bridge.py` | `backend/tests/test_stream_bridge.py` | 内容并集；清理缩进 import。 |
| `backend/tests/unit/runtime/test_thread_state_reducers.py` | `backend/tests/test_thread_state_reducers.py` | 内容并集（read_marks + tool_artifacts）。 |
| `backend/tests/unit/sandbox/test_aio_sandbox_provider.py` | `backend/tests/test_aio_sandbox_provider.py` | import 冲突。 |
| `backend/tests/unit/sandbox/test_local_sandbox_encoding.py` | `backend/tests/test_local_sandbox_encoding.py` | 内容并集。 |
| `backend/tests/unit/sandbox/test_opensandbox_provider.py` | `backend/tests/test_opensandbox_provider.py` | 内容并集；修复 imports 交错。 |
| `backend/tests/unit/sandbox/test_tenki_provider.py` | `backend/tests/test_tenki_provider.py` | monotonic/等待语义按上游方向修复（保留既有断言）。 |
| `backend/tests/unit/scripts/test_check_script.py` | `backend/tests/test_check_script.py` | 内容并集；修复路径拼接语法。 |
| `backend/tests/unit/scripts/test_config_version.py` | `backend/tests/test_config_version.py` | 内容并集；清理缩进 import。 |
| `backend/tests/unit/scripts/test_gateway_startup.py` | `backend/tests/test_gateway_startup.py` | import 冲突。 |
| `backend/tests/unit/scripts/test_nginx_langgraph_body_size.py` | `backend/tests/test_nginx_langgraph_body_size.py` | 采用上游 v2.2.0 root 版本（等价覆盖，使用 `support.nginx_conf` helper；本地 moved 副本无独有断言需保留）。 |
| `backend/tests/unit/tools/test_browser_router.py` | `backend/tests/test_browser_router.py` | import 冲突/重复 import 修复。 |
| `backend/tests/unit/tools/test_fastcrw_tools.py` | `backend/tests/test_fastcrw_tools.py` | fixture 冲突按 upstream `public_dns` 形态收敛。 |
| `backend/tests/unit/tools/test_file_conversion.py` | `backend/tests/test_file_conversion.py` | 本地 legacy `app.agentplatform.utils.file_conversion` import 保留 + 上游 `deerflow.utils.file_conversion` 覆盖并集；修复损坏 import 块。 |
| `backend/tests/unit/tools/test_invoke_acp_agent_tool.py` | `backend/tests/test_invoke_acp_agent_tool.py` | 内容并集；修复语法。 |
| `backend/tests/unit/tools/test_mcp_cache.py` | `backend/tests/test_mcp_cache.py` | 内容并集；清理缩进 import。 |
| `backend/tests/unit/tools/test_setup_agent_tool.py` | `backend/tests/test_setup_agent_tool.py` | 内容并集。 |
| `backend/tests/unit/tools/test_skill_manage_tool.py` | `backend/tests/test_skill_manage_tool.py` | 内容并集。 |
| `backend/tests/unit/tools/test_tool_error_handling_middleware.py` | `backend/tests/test_tool_error_handling_middleware.py` | 以上游 v2.2.0 root 为基底（匹配 v2.2.0 middleware stack）并确认本地唯一回归 `test_workflow_subagent_runtime_avoids_non_terminating_after_model_hooks` 已存在。 |

#### B. 8 个 DU 根测试

| Root (restored, staged) | Local moved copy (removed) | 本地独有回归并入 |
| --- | --- | ---: |
| `backend/tests/test_db_event_store_lock_lifecycle.py` | `backend/tests/unit/runtime/test_db_event_store_lock_lifecycle.py` | 0 |
| `backend/tests/test_discord_channel.py` | `backend/tests/unit/channels/test_discord_channel.py` | 22 |
| `backend/tests/test_extension_route_principal.py` | `backend/tests/unit/extensions/test_extension_route_principal.py` | 5 |
| `backend/tests/test_infoquest_client.py` | `backend/tests/unit/models/test_infoquest_client.py` | 10 |
| `backend/tests/test_skills_bundled.py` | `backend/tests/unit/skills/test_skills_bundled.py` | 1 |
| `backend/tests/test_token_usage_middleware.py` | `backend/tests/unit/gateway/test_token_usage_middleware.py` | 10 |
| `backend/tests/test_vllm_provider.py` | `backend/tests/unit/models/test_vllm_provider.py` | 8 |
| `backend/tests/test_wechat_channel.py` | `backend/tests/unit/channels/test_wechat_channel.py` | 87 |

说明：DU 含义为本地删除根文件 + 上游更新根文件。恢复 upstream root 后，将本地 moved 副本中“上游根不存在的 def/test”按 AST 提取追加到根文件末尾（保留本地回归）；随后删除 moved 副本。

#### C. 24 个 `unit/skills/**`（17 UA + 7 UU）— 保持本地布局

无 upstream `backend/tests/test_*.py` 根对应；上游来源为 `tests/skills/*`。UA 以 stage-3（=MERGE_HEAD `tests/skills/<name>`）为内容基底，仅做 `parents[2] -> parents[4]` / 路径适配到 `backend/tests/unit/skills`。UU（`skill_loader.py`, `test_music_generation.py`, `test_skill_creator_quick_validate.py`, `test_skill_projection.py`, `test_skill_review_core.py`, `test_skill_review_waivers.py`, `test_skills_custom_router.py`）按三方合并保留本地 `resources/skills`/布局假设并吸收上游增量；`skill_loader.py` 保留字节码写入抑制。

### 18.3 验证证据

- `git ls-files -u -- backend/tests backend/pyproject.toml backend/uv.lock` → 空。
- `rg -n "^<<<<<<<|^=======|^>>>>>>>" backend/tests backend/pyproject.toml backend/uv.lock` → 无匹配。
- `python3 -m py_compile`：infra 文件 + 抽样 30 个改动测试通过；全量 `backend/tests/**/*.py` 语法扫描 **0 bad**。
- `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv lock --check`（uv 0.11.1）→ `Resolved 262 packages in 13ms`。
- `python3 scripts/test_inventory.py --json` → exit 0，2613 entries，`backend/tests/unit/skills` 52 条，`backend/tests/test_*.py` root 625 条，0 missing paths。
- 定向 pytest（系统 python + `PYTHONPATH=backend:backend/packages/harness:backend/packages/extension-api:backend/packages/agentplatform-extension:backend/tests`，因 worktree 无 `.venv`）：
  - `tests/test_auth_config.py tests/contracts/test_authorization_route_permissions.py` → **4 passed**。
  - `tests/test_mcp_cache.py` → **75 passed**。
  - `tests/test_loop_detection_middleware.py` → **71 passed**。
  - `tests/unit/skills/test_skill_loader.py tests/unit/skills/test_skill_review_core.py tests/unit/skills/test_skill_review_waivers.py tests/unit/skills/test_skill_creator_quick_validate.py tests/unit/skills/test_skill_projection.py` → **70 passed**。
  - `tests/blocking_io/test_channel_runtime_config_store.py` → **2 passed**。
- 扩大样本（记录问题，不掩盖）`tests/test_auth_config.py tests/test_gateway_services.py tests/test_stream_bridge.py tests/test_memory_router.py tests/test_threads_router.py tests/test_client_live_policy.py tests/test_config_version.py tests/test_file_conversion.py` → **68 passed, 4 failed, 2 errors**。失败/错误归类：`test_memory_router` 期望当前 merged router 暴露 `get_memory_data`（合并后符号/结构差异，需后续 Wave 适配）；`test_file_conversion` 有重复用例名/1 个期望不匹配（合并重复导入测试）；`test_gateway_services` 2 条与合并后 service 行为不一致；`test_threads_router` 2 条在该最小解释器环境缺 `langgraph`（环境阻塞）。未删除测试掩盖。
- entry-parity：`rm -f .entry-parity-routes.txt && bash scripts/check-frontend-entry-parity.sh dbb2a813 HEAD` → layer 1/2/3 PASS（route parity OK；visible nav OK，`/workspace/capabilities/experts` 为 ADR-0007 允许移除；sidebar i18n keys OK）。layer 4（API orphan sweep）脚本在本 worktree 无 backend venv 时 `uv run` 失败（`No virtual environment found; run uv venv`），未产出权威 dump；旧缓存已删除。**待后续在可用 uv venv 环境重跑 layer 4**。

### 18.4 台账/文档

- `UPSTREAM_PATCH_LEDGER.md`：本批未触达 harness 补丁语义/注册表；未改 `upstream_baseline` pin 与 `file_budget`（按 handoff 约束）。仅本节记录补充（无行增删）。
- `docs/testing/test-migration-ledger.md`：追加 2026-12-23 Wave 4-d 批次（本文件）。
- `docs/governance/document-policy.json`：同批刷新 `docs/testing/test-migration-ledger.md`、`docs/upgrades/deerflow-v2.2.0/CONFLICT_LEDGER.md`、`docs/upgrades/deerflow-v2.2.0/WORKING_POINTER.md`、`UPSTREAM_PATCH_LEDGER.md`（supplements）指纹/行数。

### 18.5 剩余冲突与待定

- 未解冲突（唯一路径口径 `git diff --name-only --diff-filter=U | wc -l`）**61**（55 UU + 2 AU + 2 DD + 2 UA）：backend docs 16、scripts 8、.github 8、docker 6、skills 5、resources 3、根/治理/其他 15（Wave 5 范围）。backend/tests / backend pyproject / uv.lock 冲突清零。
- 收尾补记：`backend/tests/unit/models/test_client.py`（`_AIMessageAccumulator` 适配）与 `frontend/tests/e2e/workflows/slash-skill.spec.ts`（`@` mention picker 重写）的最终工作树改动已在本批 `git add` 入暂存区。
- 待定：layer 4 entry-parity 权威 dump 需在具备 backend uv venv 的环境重跑；上述 4 fail/2 error 的 relocated 测试样本需在完整后端测试环境按 Wave 4/5 归类（上游 API 变更/环境缺依赖/真实回归）。

## §19 Wave 5-a 处置表（剩余路径冲突：scripts/docker 部署链，2026-12-24，合并进行中态，未提交）

范围：Wave 5-a 剩余路径冲突（任务单 `wave5a-remaining-conflicts.md`；HEAD `bf29c3be9` develop × MERGE_HEAD `58fc5bd5b` v2.2.0）。本节记录 Wave 5-a 至今全部处置：前序会话批（14 路径，按前序会话摘要口径补记）+ 本会话 `scripts/deploy.sh`、`docker/docker-compose.yaml` 解决与 `backend/tests/test_docker_sandbox_mode_detection.py` 复修。仍**未 commit / 未 `merge --continue` / 未推送 / develop 未改动**；`local-runtime/` 未触碰；github-stars 维持 drop；无 Wave 5-b 工作。未解冲突 61 → **45**（workflows 8、backend docs 16、根文档 10、backend 3、docker 5、`scripts/doctor.py`、`.env.example`）。

测试口径：`cd backend && PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests UV_CACHE_DIR=/tmp/deer-flow-uv-cache <wave0 venv>/bin/python -m pytest <file> -q -p no:cacheprovider`。

### 19.1 前序会话批（14 路径，补记）

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `resources/skills/vercel-deploy-claimable/SKILL.md` 及 vercel-deploy 家族 5 件 | 并集合并，已 stage | **待定决策**：关联测试失败未决（修 skill 内容 / 目录改名 / 适配测试，三选一交协调者）。 |
| `resources/skills/ppt-generation/scripts/generate.py`、`skills/public/{music,podcast,video}-generation/scripts/generate.py` | 并集合并，已 stage | 技能脚本编码/内容并集。 |
| `skills/public/skill-creator/scripts/run_eval.py` | 并集合并，已 stage | **待定**：编码约定冲突（显式 UTF-8 vs 依赖平台 locale）待协调者定；**待定**：skill-creator 测试布局不匹配。 |
| `scripts/load_memory_sample.py`、`backend/tests/test_load_memory_sample.py` | 语义合并，已 stage | 本地 `default_target` 退休（收上游）。 |
| `scripts/detect_uv_extras.py`、`backend/tests/unit/scripts/test_detect_uv_extras.py` | 语义合并，已 stage | 上游查找链（`DEER_FLOW_CONFIG_PATH` → `DEER_FLOW_PROJECT_ROOT/config.yaml` → legacy checkout 候选）+ 本地检测门（discord/buzz 兼容 `channel_connections`）并集；测试 yaml import 修复。标准库-only 契约保持。 |
| `scripts/serve.sh` | 语义合并，已 stage | 本地启动链保留（`DEER_FLOW_GATEWAY_STARTUP_TIMEOUT`、WSL2 `ss` 端口清理、`sandbox-mode.sh` 调用契约、config-presence gate 收上游 project-root 兼容）。 |
| `scripts/cleanup-containers.sh` | 重解，已 stage | 08-L4：锚定 `<prefix>-` 名称过滤（Docker `name=` 子串过滤之后）+ argv 传 prefix；Apple Container JSON 不把 prefix 内插进 Python 源。 |
| `scripts/AGENTS.md` | 并集合并，已 stage | **待办**：两处过时文案需 records 阶段修正——「`_sandbox_config.sh` is the single shared config resolver for docker.sh and serve.sh」（docker.sh 模式检测现走 `sandbox-mode.sh`）与「Do not seed ... deploy.sh」（08-L7 要求 seed `frontend/.env`；本批 deploy.sh 按可执行测试口径保留 seeding，见 19.2）。 |
| `scripts/docker.sh` | 完整解决，已 stage | 08-L6：数组 `COMPOSE_CMD` + 钉住 sandbox 镜像默认；`COMPOSE_PROJECT_NAME`（默认 `deer-flow-dev`）。**待办**：与 deploy.sh 一致性复核（records 阶段）。 |
| `scripts/sandbox-mode.sh` | 新增解决，已 stage | 上游新文件；BOM 修复（UTF-8 读取剥离前导 BOM）。 |
| `backend/tests/test_docker_sandbox_mode_detection.py` | 前序恢复 yaml import | 本会话复修，见 19.4。 |

### 19.2 `scripts/deploy.sh`（本会话，完整解决）

品牌总原则：**DEER_FLOW_\* 为规范名**（上游 v2.2.0 deploy 测试与 Gateway 读取均钉该组）；**IDEER_\* 为 legacy seed 别名**——`DEER_FLOW_*` 未设时从 `IDEER_*` 播种（compat_env.py 规则：绝不覆盖显式新式名），并始终 `export IDEER_*` 供 compose 插值与容器内 legacy 读取（`internal_auth.py` OR 链先读 `DEER_FLOW_`，空 `IDEER_` 不会遮蔽）。

| 决策点 | 处置 | 依据 |
| --- | --- | --- |
| 路径/密钥变量族 | `DEER_FLOW_HOME`/`DEER_FLOW_CONFIG_PATH`/`DEER_FLOW_EXTENSIONS_CONFIG_PATH`/`DEER_FLOW_REPO_ROOT` 规范 + seed + 别名导出；上游可写性 preflight（`fail_home_permission`）保留 | 上游 deploy 测试钉 DEER_FLOW_*；08-L9 用 IDEER_* 跑 down |
| Compose 项目名 | `COMPOSE_CMD` 硬编码 `-p deer-flow` | `-p ideer` 钉在 `deploy-intranet.sh`（develop 独有、不在冲突清单），deploy.sh 不背 |
| UV_EXTRAS 链 | develop 的 sed 读取 + 内联 detect + 重复 `--env-file` 追加块退休（留注释）；收上游 `load_uv_extras_from_dotenv` + `COMPOSE_ENV_FILE_ARGS` + secrets 区 auto-detect | develop 块与上游链重复且语义更弱 |
| **UV_EXTRAS auto-detect 锚点** | detect 子进程强制 `DEER_FLOW_CONFIG_PATH="$REPO_ROOT/config.yaml"`（checkout 锚点） | `backend/tests/conftest.py` autouse fixture `_test_runtime_config`（**本地 develop 的 fixture，上游 conftest 无**——前序记录归因有误）把 `DEER_FLOW_CONFIG_PATH` monkeypatch 成仓外 config.example.yaml 副本，子进程测试 `os.environ.copy()` 继承 → 检测读污染配置 → extras 为空、2 测试失败。develop 生产行为本就是 checkout 配置驱动检测（旧检测用 `IDEER_CONFIG_PATH`，默认 checkout）。**取舍**：操作者显式设非 checkout `DEER_FLOW_CONFIG_PATH` 时 auto-detect 不反映该配置；显式 `UV_EXTRAS`（env 或 .env）永远覆盖。 |
| `frontend/.env` | 保留 seeding（08-L7 钉精确串 `[ "$CMD" != "down" ] && [ ! -f "$REPO_ROOT/frontend/.env" ]` + `cp "$REPO_ROOT/frontend/.env.example" "$REPO_ROOT/frontend/.env"`）；**example 缺失分支由 fatal `exit 1` 改为非致命** | 合并后 compose 把 `../frontend/.env` 声明为 optional（long-form `path`/`required: false`）；上游测试（test_deploy_home_writability 等）在无 `frontend/` 的 worktree 跑 deploy.sh 期望 rc 0。与上游 scripts/AGENTS.md「Do not seed」文案冲突：可执行测试优先；seeding 保留且在 example 缺失时无害。 |
| 三密钥（BETTER_AUTH_SECRET / INTERNAL_AUTH_TOKEN / CREDENTIALS_KEY） | 收上游完整链：DEER_FLOW_HOME 持久化文件、compose-config-stub dotenv 探针、`CMD != down` 门、readable 检查；legacy seed（IDEER→DEER_FLOW）+ 别名导出（`IDEER_INTERNAL_AUTH_TOKEN` 仅当 DEER_FLOW 非空时导出，dotenv-provided/unexported 时跳过） | 上游 `test_deploy_dotenv_secrets.py`/`test_deploy_home_writability.py` 钉顺序与探针；「Do not export a value the script read from .env」红线保持 |
| `detect_sandbox_mode` | 上游单行 `bash "$REPO_ROOT/scripts/sandbox-mode.sh" "$DEER_FLOW_CONFIG_PATH"` | scripts/AGENTS.md 钉 prod 传 `DEER_FLOW_CONFIG_PATH` |
| services 列表 | 保留 develop `"frontend gateway nginx"`（无 redis） | develop 有意去掉 redis（compose 无 redis 服务，见 19.3） |
| down 块 | 扩展 DEER_FLOW_* 镜像（HOME/CONFIG_PATH/EXTENSIONS/REPO_ROOT/INTERNAL_AUTH_TOKEN/CREDENTIALS_KEY 占位）+ IDEER_* 别名 | down 路径也需让 compose 解析；08-L9 用 IDEER_* 验证 |
| 启动失败报告 | 收上游 `report_startup_failure()`（ps + gateway logs + 「upgrade to Docker Compose 2.24+」），两处 start 块改 `report_startup_failure; exit 1`；保留 develop `--wait-timeout 120` 与 flag 顺序 | develop 内联 echo 缺 2.24+ 钉（`test_gateway_startup.py` 钉三句） |
| 端口/绑定汇总 | 恢复 `RESOLVED_PORT`/`RESOLVED_BIND_HOST` 赋值（auto-merge 丢失）；收上游 bind-host summary 块；`${PORT:-2026}` echo 改 `${RESOLVED_PORT}` | 变量被下游引用，丢失即未定义 |
| 属主迁移（08-M5） | 原样保留 | IDEER_UID 派生自 home owner → owner 匹配时早退；测试中为 no-op |
| docker socket 区（DooD） | 保留 develop 块（`!= local` 门、DooD overlay 追加、`DEER_FLOW_DOCKER_GID`、`IDEER_DOCKER_SOCKET` legacy 别名、Windows 默认 socket 豁免/unset） | develop DooD 特性；上游 aio socket 测试依赖该行为 |
| 横幅品牌 | 混态保留：「iDeer Production Deployment」+「DeerFlow is running!」 | 后者被 `test_gateway_startup.py` 钉住 |
| 验证 | `bash -n` 过；deploy 套件 **310 passed / 2 skipped**（test_root_deploy_scripts、test_docker_sandbox_mode_detection、test_gateway_startup、test_deploy_dotenv_secrets、test_deploy_home_writability、test_deploy_env_file、test_deploy_uv_extras） | — |

### 19.3 `docker/docker-compose.yaml`（本会话，完整解决）

| 决策点 | 处置 | 依据 |
| --- | --- | --- |
| 头部 env 文档 | 改 DEER_FLOW_* 规范名 + 注明 deploy.sh 同时导出 IDEER_* 别名 | 插值变量已切 DEER_FLOW_*（下） |
| nginx 镜像 | 收上游 `nginx:1.31.2-alpine` 钉版（musl 1.2.6 pwritev2 seccomp 重启循环 #7615）+ loopback 默认注释；容器名保留 `ideer-nginx` | 上游修的是真实故障；品牌名从 develop |
| nginx command | develop envsubst API-docs 门（08-M10，`NGINX_EXPOSE_API_DOCS`）+ 上游 `set -e`/`exec`（PID 1 信号处理）合并 | 两侧都是修复，语义正交 |
| gateway build args | 收上游 `NPM_REGISTRY`、`LARK_CLI_NPM_VERSION` | backend/Dockerfile（UU，backend 批）解决后须声明这两个 arg |
| gateway 运行契约 | 保留 develop 非 root `user: "${IDEER_UID:-10001}:${IDEER_GID:-10001}"`（08-M5）；收上游 `exec` + `--timeout-graceful-shutdown 10`、`stop_grace_period: 90s`、`init: true`；容器名保留 `ideer-gateway` | `test_gateway_sigterm_delivery.py`/`_gateway_shutdown_budget.py` 钉 SIGTERM/init/预算 |
| gateway environment | 双接线：DEER_FLOW_* 规范 + IDEER_* 别名（compat_env import 期映射多数名）；收上游 `DEER_FLOW_CREDENTIALS_KEY`、`AUTH_TRUSTED_PROXIES=nginx`、`NO_PROXY`/`no_proxy`、`DEER_FLOW_STREAM_BRIDGE_REDIS_URL`（惰性旋钮）；保留 develop `IDEER_HOST_SKILLS_PATH`（DooD） | `internal_auth.py` OR 链先 DEER_FLOW_，空 IDEER_ 不遮蔽；上游测试钉 DEER_FLOW_* 集合 |
| gateway healthcheck | 收上游 `/health/ready`（interval 5s/retries 30/start_period 20s），弃 develop `/health` | 合并后 backend 有 `/health/ready`（app.py:1860）；stream_bridge 默认 memory（harness `StreamBridgeConfig` 核实），无 redis 服务不影响 |
| **redis** | **维持 develop 去除**（无 redis 服务；base 有、develop 删、上游未触及该区 → auto-merge 落删）；**上游 `depends_on: redis: service_healthy` 一并去掉**（依赖不存在的服务 compose 直接报错）；`DEER_FLOW_STREAM_BRIDGE_REDIS_URL` 保留为惰性 env 旋钮 | 操作者若启用 redis bridge 需自备 Redis 并设该 URL；是否补回 redis 服务 = 待定决策（19.5-6） |
| **卷插值** | gateway + workflow-worker 卷源切 `${DEER_FLOW_CONFIG_PATH}`/`${DEER_FLOW_EXTENSIONS_CONFIG_PATH}`/`${DEER_FLOW_HOME}`；env 内宿主插值（HOST_BASE_DIR/THREADS/SKILLS_HOST_PATH）同切 | 上游 `test_deploy_env_file.py` 只设 DEER_FLOW_* 环境；IDEER_* 插值出空卷源 → `docker compose config` 报 `invalid spec: empty section between colons`。deploy.sh 双导出，生产不受影响 |
| workflow-worker（develop 独有） | env_file 改 optional long-form `${DEER_FLOW_COMPOSE_ENV_FILE:-../.env}` + `required: false`；补 DEER_FLOW_PROJECT_ROOT/CONFIG_PATH/EXTENSIONS_CONFIG_PATH 别名 | 与 gateway/provisioner 一致；否则无 .env 的 fresh checkout 解析失败 |
| provisioner | 保留 develop `K8S_NAMESPACE=ideer` + intranet `SANDBOX_IMAGE` + `resources/skills` 路径；收上游 `LARK_CLI_INIT_IMAGE`/`LARK_CLI_BROKER_IMAGE`/`DEER_FLOW_HOST_BASE_DIR` | intranet 红线；上游 lark-cli 沙箱新特性（空值 = 关闭） |
| frontend | 补 `DEER_FLOW_INTERNAL_GATEWAY_BASE_URL`（与 IDEER_* 并列） | 合并后 frontend `gateway-config.ts` 读双名、`route.ts` 只读 IDEER_*，两名都须设 |
| 网络/服务清单 | 网络保持 `ideer`、容器名全部 ideer-*；服务 = nginx/frontend/gateway/workflow-worker/provisioner（无 redis） | 品牌一致性 |
| 验证 | `yaml.safe_load` 过、无冲突标记；deploy 套件全绿（见 19.2） | — |

### 19.4 `backend/tests/test_docker_sandbox_mode_detection.py` 复修（本会话）

8 个 `test_aio_deploy_socket_*` 测试各加一行 `env["DEER_FLOW_CONFIG_PATH"] = str(worktree / "config.yaml")` 钉住 worktree 配置。根因：本地 conftest `_test_runtime_config` autouse fixture 向 pytest 进程导出 `DEER_FLOW_CONFIG_PATH`/`DEER_FLOW_HOME`/`DEER_FLOW_EXTENSIONS_CONFIG_PATH`，子进程测试经 `os.environ.copy()` 继承；这些上游测试写于该 fixture 存在之前（上游 conftest 无此 fixture，归因见 19.2），依赖「`DEER_FLOW_CONFIG_PATH` 未设 → deploy.sh 默认 checkout 配置」驱动 aio 模式检测。污染 → `sandbox-mode.sh` 读 example 副本 → mode=local → socket preflight 区整段跳过：4 个失败（preflight 不触发、走到真实 compose 拉镜像）、3 个碰巧通过（socket 区被跳过时断言恰好成立，实际未测到目标行为）、1 个因宿主有真实 socket 被 skip。钉住后 8 个测试均真实执行 DooD preflight/unset/别名逻辑。属合并兼容测试修复（冲突批的污染副作用），测试断言零改动。

### 19.5 docker/nginx + Compose nginx launcher（本会话第二批）

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `docker/nginx/nginx.conf` | 3 hunk 解决 | hunk1：收上游 4 个 map（`$forwarded_proto`/`$connection_upgrade`/`$loopback_canonical_host`/`$loopback_origin`）；**重复 `$connection_upgrade` 删除**——develop 顶部 http 块已有 `'' close;` map（3d078973f，test-hardening 提交；上游 v2.2.0 未改空值情形，三方语义 = 保本地值），重复 map 会 nginx 启动报错；下方 server 块（auto-merged）引用 `$loopback_origin`，map 必须保留。hunk2：`/api/skills` 收上游 `$forwarded_proto` + 600s（LLM 安全扫描超时注释）。hunk3：三 location 并集——develop `workflow-runs/with-files`（iDeer 自定义 API，尾部 body 原样保留）+ 上游 `projects/documents` + 上游 `browser/stream` WebSocket 完整块（Upgrade/Connection 'upgrade'/cache_bypass/600s，`test_nginx_browser_websocket.py` 钉住；冲突区 auto-merge 曾丢失其 body，按上游原文补回）。 |
| `docker/nginx/nginx.local.conf` | 2 hunk 解决 | 同构：重复 `$connection_upgrade` 删除（保顶部 map）；location 并集同上，browser/stream 用上游 local 版（`http://gateway` + `proxy_buffering/cache off` + 600s）。 |
| `docker/docker-compose.yaml`、`docker/docker-compose-dev.yaml` nginx command | 改为 list 形 `cp → envsubst 渲染 → mv → IPv6 guard → exec nginx` | 上游 `test_compose_nginx_ipv6_guard.py` 钉「`cp /etc/nginx/nginx.conf.template` 在 guard 前、guard target == nginx 加载文件、三 launcher 同一 sed pattern」；develop 08-M10 envsubst docs 门必须保留，故 cp 模板后再渲染。两个坑已排：folded scalar 会把 `set -e` 与 `cp` 折行成 `set -e cp`（sh 吞为位置参数，cp 不执行）；guard 行尾分号会污染 target 捕获。dev compose 非冲突文件但同测 `[dev]` 参数同样失败，随批改齐（记录在案）。 |
| `backend/tests/test_nginx_langgraph_body_size.py` | 修复合并残损 | Wave 4-d 去重把 develop `unit/scripts` 版尾部的 4 个本地 helper（`_read`/`_extract_location_block`/`_parse_body_size_bytes`/`_parse_read_timeout_seconds` + `from pathlib import Path`）追加到上游根文件，但 `REPO_ROOT`/`re`/`_SIZE_MULTIPLIERS`/`_DURATION_MULTIPLIERS` 未定义 → 26 个 NameError。上游文件已从 `support/nginx_conf` import 同名 helper，追加块整体删除（根文件测试集 ⊇ develop 旧版，另含上游 2 个新用例，零丢失）。属冲突批导致的直接引用错误，按红线记录。 |
| 备注：`$forwarded_proto` 部分采纳 | 记录不改 | nginx.conf/local.conf 非冲突区约 20 处 `X-Forwarded-Proto $scheme` 为 auto-merge 结果（develop 侧），按红线不动；与上游全链 `$forwarded_proto` 的差异仅在 DeerFlow nginx 位于外部 TLS 终止代理之后时显现（默认 `$scheme` 回退语义不变）。后续复核项。 |
| 验证 | nginx 测试组 **106 passed / 2 skipped**（test_nginx_browser_websocket / test_nginx_loopback_canonical / test_compose_nginx_ipv6_guard / test_nginx_langgraph_body_size / test_gateway_runtime_cleanup）；deploy 套件复测 **310 passed / 2 skipped**；两 compose `yaml.safe_load` 过 | — |

### 19.6 待定决策 / 后续批待办（随 worker_done 上报）

1. vercel-deploy skill 测试失败：修内容 / 目录改名 / 适配测试，三选一交协调者。
2. `run_eval.py` 编码约定冲突（显式 UTF-8 vs 平台 locale 依赖）。
3. skill-creator 测试布局不匹配。
4. `scripts/AGENTS.md` 两处过时文案（sandbox-config resolver 表述、「Do not seed deploy.sh」vs 08-L7）——records 阶段修正并重 stage；root/backend AGENTS.md 解完后跑 `sync_agent_guidance.py --write` + `--check`。
5. docker.sh / deploy.sh 一致性复核（records 阶段）。
6. redis 去除：企业若需 redis stream bridge，补回上游 redis 服务定义 + `depends_on`（上游 v2.2.0 有完整定义）——交后续决策。
7. `docker/nginx/nginx.conf`（UU）须兼容 08-M10 envsubst 门 + browser-stream WebSocket 正则（上游钉 `backend/tests/test_nginx_browser_websocket.py`）。**已于 §19.5 完成**。
8. `backend/Dockerfile`（UU）须声明 `NPM_REGISTRY`/`LARK_CLI_NPM_VERSION` build args（compose 已传）。
9. 文档批次（backend docs 16、根 10、workflows 8、docs/ARCHITECTURE.md）：union 合并，保留本地 iDeer/企业/intranet/离线内容，吸收上游新章节；workflows 保本地分片矩阵/required-check 名/Real E2E 路径选择，YAML 须可解析（yaml.safe_load、无重复键）。
10. nginx `$forwarded_proto` 全链覆盖：非冲突区约 20 处 `$scheme` 为 auto-merge 结果未动（§19.5 备注）；若企业部署会置于外部 TLS 终止代理后，需全链切换并复核。
11. backend-unit-tests lane job 若要真正跑 dedupe 集成测试（上游 #4120），需为 `backend-unit-tests` job 增加 postgres:17 service + `uv sync --extra postgres` + `TEST_POSTGRES_URI`/`DEDUPE_TEST_POSTGRES_URL`/`DEERFLOW_TEST_WORKFLOW_POSTGRES` env——涉及 lane runner 行为，交后续决策（§19.10）。
12. CI auth E2E 覆盖：develop 有意将 workflow 级 auth 步 lane 化移除，frontend-auth lane 存在但未接任何 workflow；上游 v2.2.0 e2e-tests 有 playwright.auth.config.ts auth-recovery 步（tests/e2e-auth，自带 webServer build）。若企业需要 CI auth 覆盖：接 frontend-auth lane 到 e2e-tests.yml，或适配吸收上游步（去 matrix 条件）——交后续决策（§19.11）。
13. 上游 v2.2.0 backend/AGENTS.md 新增契约摘要（subagent execution_id 拆分、scheduled-task 队列准入/租约、McpTaskService、extensions_config 双锁写入等）在合并树指引文档无落点（代码已实现）——文档批后续并入 `backend/docs/development-reference.md` 或对应模块 AGENTS.md（§19.12）。

### 19.7 `docker/dev-entrypoint.sh`（本会话第三批）

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `docker/dev-entrypoint.sh` | 1 hunk 解决（文件尾 uvicorn 交接段） | 三方并集：保 develop 的 `ROLE` case 结构（`gateway`/`worker`/unknown-exit-1；`docker-compose-dev.yaml` 的 workflow-worker 服务以 `dev-entrypoint.sh worker` 调用，case 结构是硬依赖）；gateway 分支吸收上游两项——`--timeout-graceful-shutdown 10`（连同上游注释：SSE 连接延迟 lifespan 关停上界，compose `stop_grace_period: 90s` 覆盖该界 + ~61s 最坏 drain）与显式 `--reload-exclude=/app/backend/.deer-flow`（与 `$DEER_FLOW_HOME` 排除并存：后者可被环境变量改写，显式路径兜底，重复排除无害）。worker 分支与 upstream 直跑 uvicorn 的旧形态不冲突（上游无 worker 角色）。`bash -n` 过。 |

### 19.8 docker/provisioner（本会话第四批）

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `docker/provisioner/app.py` | 2 hunk 解决 | hunk1（API key 校验）：收上游安全加固——`compare_digest` 前双方 `.encode("utf-8", "surrogatepass")` 按字节比较（header 值 latin-1 解码，非 ASCII str 会令 `compare_digest` 抛 TypeError）；develop 侧为旧 str 比较，无 iDeer 特有内容，整体取上游。hunk2（`_build_volumes` broker 凭据卷）：取上游 PVC 模式 `continue` 分支——上游设计为「user-data 卷只声明一次，broker 凭据挂载复用 `user-data` 卷 + subPath」（`_build_lark_broker_sidecar` 已 auto-merge 为上游版：`name=USERDATA_VOLUME_NAME if USERDATA_PVC_NAME else volume_name` + `sub_path=_extra_mount_pvc_sub_path(...)`），若保留 develop 的独立 lark-cli-* PVC 卷声明会产生无挂载引用的孤儿卷，两半必须同侧。hostPath 模式独立卷语义不变（上游与 develop 一致）。合并后全文件 vs 上游 diff 仅 develop ruff-format 换行风格差异，零语义漂移；vs develop diff 确认上游新增（`USERDATA_VOLUME_NAME` 常量、bytes 比较、broker PVC 复用）全部到位。`py_compile` 过。 |
| `docker/provisioner/README.md` | 1 hunk 解决 + 2 处非冲突一致性修复（记录在案） | 冲突区（PVC User-Data Upgrade Note）：develop 侧 = 6ebe258d7 六月 rebrand 对 merge-base 文本的纯改名（`deer-flow/`→`ideer/`），上游侧 = 对同一 base 文本的实质扩写（`threads_meta` owner 语义、`--allow-missing-thread-owners`、误迁移恢复 SQL、`migration-conflicts/` 冲突处理、hostPath skills 卷两段）。取上游扩写全文：develop 侧无上游缺失的独立信息（仅 rebrand 差异），机械并列即重复。非冲突修复 2 处：env 表 `subPath: ideer/users/...` 与 note 首段 `ideer/users/...` 改回 `deer-flow/users/...`——合并后代码（`_extra_mount_pvc_sub_path` join `"deer-flow"`、userdata subPath `deer-flow/users/...`，develop/upstream 两版相同）硬编码 `deer-flow/` 前缀；e931b7511「standardize state directory under deer-flow」只修了本文件 `.ideer/threads` 一处，漏掉 note 内 rebrand 残留，属未完成回退。产品名措辞（"iDeer data directory" 等）非路径 token，保留不动。 |

### 19.9 scripts/doctor.py（本会话第五批）

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `scripts/doctor.py` | 4 hunk 解决 | 全部取上游逻辑 + develop 排版风格：hunk1 Codex auth——`auth_path.exists()` → `_codex_auth_file_has_access_token()`（上游内容校验：文件存在但无 access token 不再误报 ok）；hunk2 Claude auth——新增 `valid_path`（`_claude_credentials_file_has_access_token` 内容校验），ok 判定由 `existing_path` 改 `valid_path`；hunk3 Claude fail 分支——收上游 detail（`str(existing_path)` 指向「存在但无效」的凭据文件，便于排障），fix 文案两侧一致、保 develop 括号排版；hunk4 free_providers——收上游 `youcom`（You.com 无 key 可用；`YDC_API_KEY` 启用完整 Search API），merge-base == develop（ddg only），上游新增，无本地语义可保。两个 helper（`_codex_auth_file_has_access_token`/`_claude_credentials_file_has_access_token`，基于 `_load_json_object` utf-8-sig，符合 scripts/AGENTS.md 凭据编码契约）已 auto-merge 在位。验证：`tests/unit/scripts/test_doctor.py` + `test_credential_file_encoding.py` + `test_setup_script_encoding.py` **202 passed**；vs 上游 diff 仅排版。 |

### 19.10 .github/workflows 批（一）：blocking-io + backend-unit-tests（本会话第六批）

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `.github/workflows/backend-blocking-io-tests.yml` | 1 hunk 解决 | push branches：base `["main","2.0.x-dev"]` → develop 收窄 `["main"]` 并新增 schedule(30 2 \* \* \*)/workflow_dispatch；上游仅将 `2.0.x-dev` 泛化为 `*-dev`（上游发布分支布局，iDeer 无此分支）。保本地全部三项（收窄 + 两个新触发器），不吸 `*-dev`。pull_request/paths/concurrency 两侧一致或 auto-merge 无冲突。`yaml.safe_load` 过，job `backend-blocking-io` 完整。 |
| `.github/workflows/backend-unit-tests.yml` | 2 hunk 解决 | develop 已将该 workflow 重构为 lane 体系（`scripts/run-test-lane.sh` + TEST_LANE_* env，jobs：backend-unit-tests 4 分片 / backend-full / backend-serial / backend-coverage，触发器 push [develop, product/offline-\*] + schedule + workflow_dispatch，无 pull_request——PR 测试走本地 lane，为 develop 有意移除 base 的 pull_request 触发）。上游侧仍是旧结构（`make test-shard` + postgres service）。按「保本地分片矩阵/required-check 名/lane」红线：hunk1 触发器、hunk2 job 尾部均保 HEAD 侧全文。**未吸收**：上游 v2.2.0 新增 `DEERFLOW_TEST_WORKFLOW_POSTGRES`/`DEDUPE_TEST_POSTGRES_URL` env（issue #4120，依赖上游 job 的 postgres:17 service + `--extra postgres`）——develop lane job 无 postgres service，`TEST_POSTGRES_URI` 未定义时注入空串对消费方语义不明（`in os.environ` 与 truthy 判断结果不同），不盲目并入；dedupe 集成测试在 lane CI 中维持 silent-skip 现状（与合并前一致）。列入待定（§19.6 追加项 11）。`yaml.safe_load` 过，4 job 完整。 |

### 19.11 .github/workflows 批（二）：chart/container/e2e/frontend-unit/lint/skill-review（本会话第七批）

总原则（协调者指令）：保本地分片矩阵/required-check 名/Real E2E 路径选择/lane 体系；吸收上游新 job/action 版本/路径过滤；YAML 必须可解析。本批 8 文件全部 `yaml.safe_load` 通过。

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `chart.yaml` | 1 hunk | verify-versions `if:` 保本地 `refs/tags/ideer-`（iDeer tag 约定；publish-chart 同条件为公共区佐证）；吸收上游注释扩写「or a stale backend/uv.lock」（verify_versions 确实查 lockfile，test_verify_versions_lockfile.py 佐证）。公共区第 78 行「v\* tag」字样两侧同文，按红线未动。 |
| `container.yaml` | 1 hunk | 保 develop 删除：base 的 verify-versions 注释（「v\* tag」措辞对 ideer-\* 已失准）被 develop 有意移除，上游侧扩写注释仍带「v\* tag」，不复活；tag 触发 `ideer-*` 为公共区。 |
| `e2e-tests.yml` | 3 hunk + 1 处连带修复 | 触发器保本地（push [develop, product/offline-\*]，无 paths/pull_request——develop 有意改 lane 化 + push 全量跑）；上游扩写的 paths 过滤与 pull_request 触发绑定其 PR 分片跑法，不吸。job 头保本地（无 matrix、ubuntu-24.04、60min、if push/schedule/dispatch）。运行步保本地 lane `run-test-lane.sh frontend-mock-e2e`；上游分片 playwright + auth-recovery 步不吸——**auth 覆盖决策**：base 原有 workflow 级 auth 步，develop 在 lane 化时有意移除（frontend-auth lane 注释明示 auth 目录走专用 lane、不得混入 mock lane），本地 frontend-auth lane 未接 CI 为 develop 现状选择；上游 v2.2.0 的 playwright.auth.config.ts 步依赖 matrix 条件且与 lane 体系重复，若企业需要 CI auth 覆盖，接 frontend-auth lane 或适配吸收（待定 §19.6 项 12）。**吸收**：上游新增 Python/uv/bookmark-fixture 安装步（公共区 auto-merge 保留）——frontend-mock-e2e lane glob `tests/e2e/*.spec.ts` 覆盖上游新增 bookmark-plugin.spec.ts（起 Python fixture gateway），该步为 lane 跑通所必需。**连带修复**：upload 步 `name: playwright-report-${{ matrix.shard }}` → `playwright-report`（hunk2 保无 matrix 后 matrix 引用为空，恢复 develop 原名；直接引用一致性，记录在案）。 |
| `frontend-unit-tests.yml` | 1 hunk | 同 backend-unit-tests 模式：保本地触发器（push [develop, product/offline-\*] + schedule + workflow_dispatch，无 pull_request），不吸 main/\*-dev 与 PR 触发。 |
| `lint-check.yml` | 2 hunk | hunk1 触发器保本地（push only，develop 有意移除 base 的 pull_request['\*']）。hunk2 并集：保 document-gate 尾部 develop 新增步（`uv sync --group dev` + **intranet 部署包契约测试** `tests/unit/scripts/test_intranet_deploy_scripts.py`——离线内网打包链，红线必保）+ **吸收上游新 job `label-declarations`**（check_label_declarations.py/test_label_declarations.py/labels.yml 均在位，stdlib-only 低风险）+ job 名保本地 `lint`（required-check 名；上游 `lint-backend` 为 base 名，develop 已改名）。 |
| `skill-review-ci.yml` | 2 hunk + 1 处 auto-merge 缺陷修复 | 两处 paths 过滤保本地 `resources/skills/**`：review 脚本 `SKILL_PACKAGE_PATHSPEC = ":(glob)resources/skills/**"`（脚本注释：resources/skills 为运行时 ship + 企业维护的权威树，skills/public 仅上游 landing zone），触发器必须与脚本实际扫描范围一致。上游 `skills/public/**` + `tests/skills/**` 不吸（根 tests/skills 已被 develop a14c0c469 迁入 backend/tests/unit/skills，合并树无此目录）。**auto-merge 缺陷修复**：上游 v2.2.0 新增 `skill-tests` job（base/develop 均无）被无冲突并入，但其 `pytest ../tests/skills` 指向 develop 已迁移删除的目录 → CI 必败（pytest exit 4）；develop 迁移意图是这些测试归 backend 单测 lane（backend-standard 已覆盖），故整体移除该 job（记录：若需独立 skill 脚本测试 job，应适配 tests/unit/skills 路径与依赖组）。 |

### 19.12 backend 批：AGENTS.md / Dockerfile / Makefile（本会话第八批）

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `backend/AGENTS.md` | 2 hunk 均保 HEAD（develop 精简结构，29 行） | develop 已有意将 backend/AGENTS.md 精简为指针文件（详情迁往 `docs/README.md`、`docs/development-reference.md`、模块级 AGENTS.md）；上游 v2.2.0 侧为旧详细指引 + v2.2.0 新 Runtime 契约摘要（subagent execution_id 拆分、scheduled-task 队列准入、McpTaskService、extensions_config 锁等）。hunk1 保精简指针段（弃上游 intro + Runtime bullets + Documentation Update Policy），hunk2 保空（弃 deermem benchmark 细则 + Commands + Architecture + TDD + Key Features 等——develop 已迁移至 development-reference.md）。**已验证**：模块级指引均在位（harness/mcp/persistence/config/image_search/gateway/channels 七份 AGENTS.md）；development-reference.md 为 develop 迁移产物。 **缺口记录**：上游 v2.2.0 新增契约标识（execution_id/uq_scheduled_task_run_active/extensions_config_write_lock 等）在合并树任何指引文档中均无落点（grep 0 命中）——代码已实现行为，指引摘要待文档批后续并入 development-reference.md（§19.6 项 13）。auto-merge 带入的公共区两行（Image result URL policy 指针 + Sandbox benchmarks 段）与精简指针风格一致，按红线保留。root/backend AGENTS.md 解完后统一跑 `scripts/sync_agent_guidance.py --write` + `--check`。 |
| `backend/Dockerfile` | 1 hunk 解决 | runtime 阶段 CMD 收上游 `exec` 加固（#6835：uv 须取代 sh 成为 PID 1，否则 `docker stop` SIGTERM 不达 uvicorn；dev 阶段同改已由 auto-merge 完成，`test_gateway_sigterm_delivery.py` 钉住）+ 保 develop 尾部 `USER ideer`（iDeer 安全加固，上游无 USER 声明）。**待定项 8 已消**：`ARG NPM_REGISTRY`/`ARG LARK_CLI_NPM_VERSION=1.0.65` 均已在位（第 23/24 行，auto-merge），compose 传参有落点。develop 离线 node 方案（`ARG NODE_IMAGE` + node-source 阶段，替代 NodeSource apt 源——内网/离线打包链）为 develop 侧 auto-merge 保留，上游 `NODE_MAJOR` NodeSource 方案未进入，合并文件无 NODE_MAJOR 悬空引用。 |
| `backend/Makefile` | 3 hunk 解决 + 1 处 auto-merge 孤儿块移除 | hunk1/2（dev/gateway）并集：保 develop `PYTHONPATH=.:tests` 与 gateway 目标的 `DEER_FLOW_HOME="$(DEER_FLOW_HOME)"`（本地增强），host 收上游 `127.0.0.1`（v2.2.0 安全加固：LAN 主机不得绕过 nginx 直连 API——develop 自己的 serve.sh BIND_HOST 注释已表达同一立场，合并版 scripts/AGENTS.md「Local runs bind the Gateway and Next.js to 127.0.0.1」一致；Docker dev/prod 不受影响，Dockerfile CMD 仍 0.0.0.0 容器内部）。hunk3（test）保 develop lane 体系（`test:`→`run-test-lane.sh backend-standard` + `test-full`/`test-llm`），弃上游 `make -j` 分片编排；随之移除上游孤儿变量块（`TEST_JOBS`/`TEST_SHARD_TARGETS`/`.PHONY`/「duration-balanced shards」注释——全树 grep 仅被所弃规则引用，lane runner 不调用 `make test-shard`；记录在案）。`test-shard`/`test-shard-durations` 目标为两侧公共区，保留。`make -n dev`/`make -n test` 干跑验证过。 |

### 19.13 文档批（一）：root `AGENTS.md`（本会话，fresh-resume 重解）

前 worker 在 9-hunk 并集合并中途崩溃（工作树留部分修改）。本会话评估后**弃部分状态干净重解**：`git checkout -m -- AGENTS.md` 恢复规范冲突态（整文件单 hunk：ours=develop 63 行精简规则源，theirs=上游 v2.2.0 249 行完整指引），按任务单第 5 条「文档并集」手工合并。

| 决策点 | 处置 | 依据 |
| --- | --- | --- |
| 标题/Guidance 段 | 保 ours（`# Repo Guide` + CLAUDE.md UTF-8 mirror + sync_agent_guidance.py 纪律）；不吸上游「CLAUDE.md is a thin import shim / Don't edit CLAUDE.md」 | 合并树 CLAUDE.md 实为全文 mirror（非 @AGENTS.md shim，auto-merge 结果核实），本地 Guidance 纪律与树一致；上游 shim 说法失准，且与本地 mirror 纪律直接冲突 |
| 本地核心段全保 | Implementation discipline / Skill routing / Paths / Testing and delivery / Compatibility / Task documentation / Commit, security and operations / Agent skills（issue tracker Orbit-Crew→Gitea TechCode、triage labels、domain docs）/ GitNexus 块 | iDeer 企业特性与治理规则（PATH_POLICY #16 本地拥有）；上游侧无对应增量 |
| 吸收上游新章节 | What is DeerFlow、Service topology（四服务表 + nginx browser/stream WebSocket 正则钉 + compose bind-host 钉 + provisioner PVC 注记，`test_nginx_browser_websocket.py`/`test_compose_default_bind_host.py` 钉住）、Repository map、Extensions and plugins（第三方扩展 config.yaml plugins、extension-first、knowledge management、root runtime configs、skill-reviewer、scheduled-task note——同时消解 §19.6 项 13 的 scheduled-task 契约落点缺口）、Commands: root vs. module（extension-* 包装、support-bundle、pnpm.py、single test、logs）、References、Cross-cutting conventions | 上游 v2.2.0 新章节/修正（任务单第 5 条吸收义务）；全部引用路径经工作树存在性核查（skill-reviewer、examples/deerflow-extension-*、frontend/src/content/*/harness/extensions、Install/SECURITY/RELEASING/README_pt/ko、bump_version.sh/verify_versions.sh/review_changed_public_skills.py、根 Makefile extension-*/support-bundle/up/down 目标） |
| 合并树适配（3 处） | ① Repository map 树补 `resources/` 行、`skills/public/` 标注 upstream landing zone only、删上游 `tests/` 行（合并树无根 tests/，§18 Decision 3 已迁 backend）并加注「public skill script regressions live in `backend/tests/unit/skills/`」；② backend `make test` 描述改「backend-standard lane via scripts/run-test-lane.sh」（上游「Four parallel shards」已被 develop lane 体系取代，§19.12）；③ version lockstep 条「`v*` tag CI」改「Tag-triggered CI (iDeer: `ideer-*` tags)」（verify-versions.yml 触发 `refs/tags/ideer-*`，§19.11 chart.yaml 同） | 照抄上游会对合并树失准；适配不改变上游语义只对齐本地树实态 |
| CLAUDE.md 镜像 | `python3 scripts/sync_agent_guidance.py --write` + `--check` 过（21 pairs）；root/backend/CLAUDE.md mirror 随批 stage | §19.6 项 4 既定流程；backend/AGENTS.md 前批已解，本批补齐 mirror |
| 验证 | 无冲突标记；sync --check 过；已 stage | — |

**收尾修正（纪律 53 记录）**：重解后的 `AGENTS.md` 丢失末尾换行符（HEAD 与 MERGE_HEAD 两侧原件均以 `\n` 结尾，合并文件末尾无换行；`CLAUDE.md` 镜像同缺）——本批重解引入的直接错误。已补换行并重跑 `sync_agent_guidance.py --write/--check`（21 pairs 过）。同批发现 channels/gateway/tests/scripts 4 个 CLAUDE.md 镜像 index 仍为 develop 版（未被 merge 触及、非 UU），工作树自本批 §19.13 sync 起即为合并后 AGENTS.md 镜像（§19.13 仅 stage 了 root/backend）；本批一并 stage 补齐 guidance 批（兑现 Wave 3-a「`gateway/CLAUDE.md` 镜像待 guidance 批刷新」注记）。`document-policy.json` 指纹同批刷新（32 条 inventory/supplements 条目 + 3 条 `guidance.bytes`：root/backend/scripts AGENTS.md；`protected_files.fingerprints` 未动）。另有 13 个 sync 生成的新 CLAUDE.md 镜像（对应 AGENTS.md 为合并新增 staged `A`）保持未跟踪，是否入库归协调者 checkpoint-commit 决策。

### 19.14 文档批（二）：`docs/ARCHITECTURE.md`（本会话）

1 hunk（§2 Service Topology 尾段）。并集：保本地测试路径 `backend/tests/unit/scripts/test_compose_default_bind_host.py`（**合并树实态**：该测试仅存于 develop 的 unit/scripts 布局，上游根路径版 `backend/tests/test_compose_default_bind_host.py` 在合并树不存在，ls 核实）+ 吸收上游新增句「Local `make dev`/`make start` 同模型 loopback 绑定（Gateway/frontend 绑 127.0.0.1，nginx loopback 除非设 BIND_HOST）」——其钉住测试 `backend/tests/test_local_dev_loopback_bind.py` 在合并树存在（上游带入，ls 核实）。文件其余 203 行为公共区 auto-merge（上游 v2.2.0 架构文档重构 + develop 内容），无冲突标记。已 stage。

### 19.15 文档批（三）：root `README.md`（本会话）

37 hunk 全解（工作树 4218→4023 行）。总策略：develop 精简 iDeer README（802 行）为骨架，吸收上游 v2.2.0 完整 README（4081 行）的新特性文档章节；**品牌规则**——两侧同文行保 iDeer 品牌（norm-swap，iDeer↔DeerFlow 归一比较），上游新增散文保留 DeerFlow 原词；`DEER_FLOW_*` 规范名优先于 `IDEER_*` legacy（§19.2 品牌总原则）。

| 类别 | 处置 | 代表 |
| --- | --- | --- |
| 上游新章节全吸 | RAGFlow、Workspace、Chat Archive、Session Goals、Manual Context Compaction、Agentic Browser Control、Reading a Referenced Conversation、Current Task Notes、Projects（instructions/shelf/archive-read/trash）、Scheduled Tasks（含 IM 通知/lifecycle/API preview）、Terminal Workbench (TUI)、安全加固文档（Gateway Admin=code execution、External Chat Message Roles、Deployment Defaults）、Script workflows、extensions 管理内容、v2.2.0 配置修正注记（run_events UTC 规范化、run.terminal、prompt overlays、request_admission、Gemini/MindIE、malformed-payload 处理、ACP agents、IM 通道行为等） | 任务单第 5 条吸收义务 |
| 本地独有内容保留 | Knowledge Center 段（RBAC/Resource Governance，h10 ours 侧）、Sub-Agents 引导段 3 段（develop 新增，base 无）、`.skill` frontmatter 注记 + Tools philosophy 段（h11 ours 侧）、MCP disabled-servers 离线注记（h6 唯一行，插回 OAuth 行后）、claude-to-ideer CCI 段 | iDeer 企业特性/本地编辑 |
| 品牌置换 | 两侧同文行取 ours 版：vLLM/Qwen 行（iDeer toggles）、MCP/IM/no-command-prefix/Strict Tool-Call Recovery/Memory/Embedded-client 引导行等 | 本地核心段不整篇上游覆盖 |
| 被取代/重复的 develop 侧删除 | 旧 `/mnt/skills/` 平铺树（上游 `public/custom/integrations` 三分类树已在 h11 theirs 侧 auto-merge 在位）、粗粒度 provisioner 启动行（上游 aio/provisioner 模式精确版取代）、`IDEER_ENV` tags 行（上游 `DEER_FLOW_ENV` 规范版）、上游 claude-to-deerflow CCI 段（替换为 iDeer claude-to-ideer 版：bytedance/ideer URL + resources/skills 路径——合并树实态 `resources/skills/claude-to-ideer` 为规范技能，`skills/public/claude-to-deerflow` 仅 landing zone） | 避免双份/失准 |
| TOC 修复 | 删悬空 Sister Projects 条目（auto-merge TOC 有链接但正文无该节；上游生态推广段不吸收）；补 Knowledge Center + Workspace 条目（正文有节而 TOC 缺——develop/上游 TOC 均漏，补齐保导航一致） | TOC↔正文一致 |
| 验证 | 冲突标记 0；无连续重复行（插入 bug 修复：OAuth 行重复 1 处已删、disabled 行补插）；`#### Claude Code Integration` 唯一且全为 claude-to-ideer（deerflow 版 0 残留）；TOC 链接除 H1 标题外全有正文落点 | — |

### 19.16 文档批（四）：README 四译本 `README_zh/ja/fr/ru.md`（本会话）

与 root README 同一品牌规则（两侧同文行保 iDeer/本地品牌，上游新增散文保原词）。四文件共 33 hunk 全解，标记 0 残留。

| 文件 | hunk 数 | 处置要点 |
| --- | --- | --- |
| `README_zh.md` | 18 | 空侧 8 hunk 收上游；品牌置换 5（IM 引导、no-command-prefix、.skill frontmatter、sandbox 引导、dict-conformance——ratio≥0.9 匹配后取本地行）；`claude-to-deerflow`→`claude-to-ideer` API 引用行替换（其余 40 行新章节吸收）；provisioner 模块路径取上游 `deerflow.community.aio_sandbox`（合并树无 `ideer.community` 模块，grep 0 命中——develop 侧为过时 rebrand 路径）；h5 上游 provider 注记（API Route/OpenAI responses/reasoning 块）+ 本地「4. 设置 API key」步骤并集（补空行保列表渲染）；h1 保本地 ideer.tech 官网图（上游 deerflow.tech 文案不吸，后置公共区已有 ideer.tech 链接）；Acknowledgments 保本地 iDeer 版 |
| `README_ja.md` | 6 | 同构：provisioner 模块路径取上游；IM 引导品牌置换；claude-to-ideer 引用行替换 + 17 行新章节吸收；dict-conformance 置换 + 99 行吸收 |
| `README_fr.md` | 5 | 同构（fr h2 上游版含 `--profile provisioner` 增句，取上游） |
| `README_ru.md` | 4 | 同构 |
| 验证 | — | 四文件冲突标记 0；`claude-to-deerflow` 残留 0、`claude-to-ideer` 引用在位；`ideer.community` 残留 0 |

### 19.17 文档批（五）：`CHANGELOG.md`、`CHANGELOG_zh.md`、`CONTRIBUTING.md`（本会话）

| 路径 | 处置 | 说明 |
| --- | --- | --- |
| `CHANGELOG.md` | 2 hunk 均收上游 | h1 ours 空；h2 ours 6 行链接定义（#5509–#5769）全部逐字包含于上游 1073 行链接定义超集（v2.2.0 全量 PR 链接）→ 收上游 |
| `CHANGELOG_zh.md` | 4 hunk 均收上游 | h1 上游 zh changelog 大块 8018 行（ours 空）；h2/h3 ours 空；h4 同 CHANGELOG.md h2（6 行链接定义被上游超集包含） |
| `CONTRIBUTING.md` | 4 hunk | h1/h2/h4 收上游（Docker Compose v2.24+ 要求注记——合并树 compose env_file 已为 long-form optional 语法（§19.3）；DEER_FLOW_ROOT/compose 包装器指引；test-config-version uv mirror + test-live 警告注记——`make test-config-version`/`test-live` 目标合并树在位）。h3 并集：保本地「# Backend tests / cd backend / make test」（lane 体系实态）+ 收上游 `make test-blocking-io`、`make test-live` 块（目标在位）；**不吸**上游「Public skill scripts」块（`tests/skills/` 根目录合并树不存在，§18 Decision 3 已迁 `backend/tests/unit/skills`）、「four parallel shards」注释与 `make test TEST_JOBS=1`（`TEST_JOBS` 为 §19.12 已移除的孤儿变量，lane runner 不接受） |

### 19.18 文档批（六）：backend/docs 小文件 7 件（本会话）

| 路径 | hunk | 处置 | 依据 |
| --- | --- | --- | --- |
| `backend/docs/README.md` | 1 收上游 | STREAMING.md 行取上游 `DeerFlowClient`（合并树 `iDeerClient` grep 0 命中，类名实为 `deerflow.client.DeerFlowClient`）+ 新增 `RUN_EVENT_STREAM.md` 索引行（文件在位） |
| `backend/docs/SETUP.md` | 1 收上游 | 配置探测命令取上游 `uv run --no-sync --project backend python -c ...`（v2.2.0 规范调用形态，合并树 backend Makefile 同款） |
| `backend/docs/plan_mode_usage.md` | 1 保本地 | 上游 `agent.py:57` 行号失准（合并树 `_create_todo_list_middleware` 实在 383 行，grep 核实）；保本地无行号形态防漂移 |
| `archive/2026/title-generation-implementation-2026-07-15.md` | 2 保本地 | `../../AUTO_TITLE_GENERATION.md` 从 `backend/docs/archive/2026/` 正确解析到 `backend/docs/AUTO_TITLE_GENERATION.md`（在位）；上游同目录相对链接指向不存在路径（broken） |
| `backend/docs/ARCHITECTURE.md` | h1-h3 保本地 / h4 收上游 | h1-h3 ASCII 图具体文件引用（`mcp/cache.py`、`skills/parser.py`）合并树在位（ls 核实），保 develop 更具体引用；h4 MCP 配置重载流程取上游 generation-marker/worker-reset 版（v2.2.0 已实现行为，§19.12 extensions_config 锁契约同源；本地 mtime 检测描述已过时） |
| `backend/docs/AUTH_DESIGN.md` | 2 收上游 | h1 上游为本地超集（AUTH_TRUSTED_PROXIES 逗号分隔 IP/CIDR/主机名解析细则）；h2 状态表取上游：OIDC SSO 已实现（`backend/docs/SSO.md` 在位）、`auth.local.throttle_storage` DB 限速已实现（`auth_config.py:81` `resolve_login_throttle_storage` 核实）、`channel_connections` 绑定 `users.id` + `require_bound_identity`（v2.2.0 实态）+ 新增 Internal Auth 终端直持 token 风险行 |
| `backend/docs/STREAMING.md` | h1 混合 / h2-h4 收上游 | h1 bullet1 保本地 iDeer 品牌（两侧同文）；bullet2 公共；bullet3 取上游（合并树 `client.py` 实态 `streamed_usage_by_id` dict + `counted_usage_ids`（1115-1141 行核实），本地「三个 set」描述为旧模型）；h2/h3/h4 上游为超集（stream_modes 调用点扩写、`heartbeat_interval_seconds`/`producer_lease_recovery_enabled` v2.2.0 旋钮、翻译行调用点注记） |

### 19.19 文档批（七）：backend/docs MCP/config/archive 3 件 + 零标记 5 件（前会话解决并 stage，本会话核实+补录）

前会话（checkpoint 移交）已解决并 stage 这 8 件但未记台账。本会话逐件核实：冲突标记 0、关键处置断言抽查命中、零标记件 fabricated-lines=0（工作树每非空行 ∈ ours∪theirs），现补录处置依据。

| 路径 | 处置 | 依据 |
| --- | --- | --- |
| `backend/docs/MCP_SERVER.md` | 6 hunk：h1/h2/h4/h6 收上游；h3 = ours[0:2] iDeer 行 + theirs[2:]（Durable Background Tasks）；h5 区段收上游全 span（Lifecycle 段 + secret-context 例 `extract_request_secrets` + runtime 段 + `config.context.secrets` JSON + "rejected with HTTP 422" 段 + bullets） | 前会话发现 legacy metadata python 块 sits 在 "common" 区（develop 重写该节而上游保 base，3-way 保了 ours），`git checkout -m` 恢复规范冲突态再解。代码证据：`services.py:2448,3074-3077` 拒 `metadata.auth_token`；`mcp/context_headers.py` + `mcp/AGENTS.md:56` 实现 secret-context。本会话核实 `extract_request_secrets`×2、`Durable Background Tasks`×1、标记 0 |
| `backend/docs/CONFIGURATION.md` | 8 hunk：h1 UNION（ours `when_thinking_disabled` + theirs Models-Web/MindIE + ours 粗体 Gemini 标题，与公共区粗体 MiMo 标题平行——共享行→本地规则）；h2/h5 收上游 + 品牌置换（"DeerFlow APIs/exposes"→"iDeer"，仅共享句）；h3/h4/h6 收上游（h4 弃 stale `auto_start`——全仓非合法键；`container_prefix: deer-flow-sandbox` 依 `aio_sandbox_provider.py:89`）+ h5 吸收 trailing-slash 注记；h7 UNION（ours 离线策略注记 + theirs "Skills and sandbox paths" 节及其单条 "How Skills Work" bullet）；h8 收上游 | `when_thinking_disabled` 实：`model_config.py:171`；`IDEER_NETWORK_MODE` 实：`skill_storage.py:27`、`config.example.yaml:2308`（iDeer 专属变量，distinct from `DEERFLOW_NETWORK_MODE` 沙箱隔离）。本会话核实 `when_thinking_disabled`×5、`IDEER_NETWORK_MODE`×1、标记 0 |
| `backend/docs/archive/2026/memory-improvements-summary-2026-03-10.md` | 修两处坏 `packages/harness/ideer/...` → `packages/harness/deerflow/...`；保 ours 的 archive frontmatter/notes | 合并树无 ideer harness 目录（恢复 base 的历史 deerflow 路径形态）。本会话核实 `harness/deerflow`×5、`harness/ideer`×0。注：`archive/2026/memory-improvements-2026-03-10.md`（无 "summary"）系更早批次已 stage，不属本批 |
| `backend/docs/APPLE_CONTAINER.md` | 零标记 auto-merge，核实 | fabricated-lines=0；上游 runtime-detection 文本更 enriched + darwin 测试引用更具体，取为准确取代 |
| `backend/docs/GUARDRAILS.md` | 零标记 auto-merge，核实 | fabricated-lines=0；测试计数 25→49 为准确修正（取上游较新计数）。**预存 staleness（记 5-b，未修）**：文档引用 `tests/test_guardrail_middleware.py`，实际路径 `backend/tests/unit/gateway/test_guardrail_middleware.py` |
| `backend/docs/PATH_EXAMPLES.md` | 零标记 auto-merge，核实 | fabricated-lines=0；`sandbox_uploads_dir`→推荐 `get_uploads_dir` 为准确取代 |
| `backend/docs/summarization.md` | 零标记 auto-merge，核实 | fabricated-lines=0；stale "regular messages"→v2.2.0 `ThreadState.summary_text` 为准确取代 |
| `backend/docs/IM_CHANNEL_CONNECTIONS.md` | 零标记 auto-merge（3-way 并集），核实 | fabricated-lines=0（973 行全部非空行 ∈ ours∪theirs）；内容异于 develop 与 v2.2.0 两侧（真并集），本会话无需人工干预 |

### 19.20 `backend/docs/API.md`（本会话，Wave 5-a 最后一条 UU 路径；剩余未解 **0**）

10 hunk（标记 30，工作树 2397→2248 行）。总策略：**h1/h2/h9/h10 单点取舍；h3–h8（MCP→Skills 整区）结构重排并集**。后者因 git 行级交错已把 hunk 间公共区织成结构损坏态——上游 5 个 MCP 管理子节挂在 iDeer Resources 标题之下、上游 `### Skills`/`#### List Skills`/`#### Get Skill Details` 标题丢失、`#### Get Published Resource Content` 顶着上游 Get Skill Details 的描述、Export/Reload 内容被 h7/h8 撕开且中间夹 ours 的 http 块。单 hunk 取舍无法恢复一致性，故按任务单第 5 条「文档并集」（保本地企业内容、吸上游新章节、不整篇上游覆盖、不机械重复）把整区（`### MCP Configuration` 起至 Reload Skills 末，工作树 795–1435）重建为一致并集。

| hunk | 处置 | 依据 |
| --- | --- | --- |
| h1（顶部 Authentication+PAT，ours=0/theirs=144） | 保 ours（空） | 公共区（~1864 行）已有单一 iDeer 版 `## Authentication`（含完整 PAT 管理：Create/List/Revoke Token + PAT Constraints），develop 有意 dedup 为一；取 theirs 会重新引入重复冲突节。**预存 staleness（记 5-b，未修）**：公共区 Account Preferences 作 "four fields"，合并树 `Preferences` 模型实为五（含 `locale`，`user_preferences.py:17-31`）；theirs 顶节恰作 "five" 但随 dedup 整体弃去，four→five + 缺 locale 的 doc 缺口记 5-b |
| h2（stream modes，ours=2/theirs=22） | 收上游 | ours 把 `events` 列于 "Use:"，树拒绝——`backend/app/gateway/AGENTS.md:254` + `runtime/stream_modes.py`："public `messages`, `events`, and other unsupported modes are rejected"（422）。上游另加 Run Option Compatibility + Request Validation 节 |
| h3–h8（MCP→Skills 区） | 结构重建（见下表） | 公共区交错已结构损坏，单 hunk 取舍不可恢复 |
| h9（Stateless streaming + SSE replay，ours=0/theirs=60） | 收上游 | v2.2.0 新增 stateless streaming（`POST /api/langgraph/runs/stream`）+ `### SSE replay retention and gaps`（Last-Event-ID/StreamGap/`stream_replay_gap`），与合并树行为一致（gateway AGENTS.md StreamGap/stream_replay_gap 契约） |
| h10（cURL 例，ours=2/theirs=4） | UNION（上游在前） | `# Enable skill`（PUT /api/skills/{name}，`skills.py:1101`）与 `# List resources`（GET /api/resources，`resources.py:482`）为两个独立真实端点，均保；上游在前使三条 /api/resources 例（List resources/Get published/Resolve alias）相邻成组 |

**h3–h8 区重建**（并集，单段 concatenation 一次写入，杜绝 stale 偏移）：

| 节 | 来源 | 说明 |
| MCP Configuration（Get/Update + 5 管理子节） | 收上游 | **修 ours doc drift**：ours GET/PUT 例用 `mcpServers`（camelCase）+ Update 响应 `{"success":true,"message":...}`，但合并树 API 实际请求/响应键为 `mcp_servers`（`McpConfigResponse`/`McpConfigUpdateRequest` 无 alias，`mcp.py:509/518`），PUT 返回 `McpConfigResponse`（回显）；前端 `mcp/api.ts:90` 发 `{ mcp_servers: servers }`、`types.ts:65`/`capabilities/static.ts:96` 读 `mcp_servers`。`mcpServers` 是 extensions_config.json **文件**键（`mcp.py:1428/1339`）非 API 键——ours 文档混用二者。上游（==base）版准确，且一并恢复 ours 删去的两安全段（Get 的 secret-masking 说明 + Update 的 `DEER_FLOW_MCP_STDIO_COMMAND_ALLOWLIST` 命令 allowlist），皆述合并树真实行为（`_mask_server_config`、allowlist 校验）。5 管理子节（PATCH /api/mcp/config、POST /api/mcp/config/servers、PUT /api/mcp/config/server、DELETE /api/mcp/config/servers/{name}、POST /api/mcp/cache/reset）皆合并树真实端点（`mcp.py:1559/1588/1647/1669/1694/1715`），按并集规则吸收。**此为 h3 冲突解决所必需的公共区一致性修正，依纪律第 53 条记录** |
| Skills, Agents & Workflows (Resources) | 保 ours | iDeer 企业核心（PATH_POLICY #11/#16）：中文 Resource Catalog 说明 + List Resources（企业 JSON：slug/visibility/scope_department_id/lifecycle_status/authz_revision/can_modify/system_owned/provenance/is_favorited）+ Get Published Resource Content + Update Agent Draft + Publish Resource + Resolve Legacy Name Alias + Import Agent（+中文更多端点注记）+ Import Skill（front-matter 规则 + ticket 42 tightening note），逐字保全。ours 的 Export a Custom Skill 移入 Skills 节 dedup（见下） |
| `### Skills`（capability-page 管理端点） | 收上游 + 一句桥接 | 上游 v2.2.0 完整 /api/skills 管理端点（List Skills RBAC / Get Skill Details / Enable or Disable / Install / Upload and Install / List Custom / Get Custom Content / Edit / Delete / History / Rollback / Export / Reload），皆合并树真实端点（`skills.py:504/1018/1101/532/549/604/651/734/766/833/882/917/693/713`）。中文段已述 "/api/skills 仅保留上游能力页所需的自定义技能管理端点"，新 `### Skills` 节为其自然延续；加一句英文桥接指向顶部 Resources 目录（两个 Skills 节并存需导航，**记为编辑性新增**） |
| Export a Custom Skill dedup | 并集 | ours Export 节（Resources 内，含显式 http 块 + Response 字段表 + "204 on disconnect" + `skill_export_cancelled`）与上游 Export 节（Skills 内，v2.2.0 版含 eligibility/limits/120s deadline/no-follow 操作）述同两个端点。仅保 Skills 节一份（端点属 /api/skills/custom/...），以上游版为骨架，**外科技俩已核实事实**：① 错误码表补 `skill_export_cancelled` 503（`export.py:84` 实，上游版漏）；② disconnect 句补 "returning `204` with no body"（`skills.py:698-699,723-724` 实，上游版漏）。避免机械双向重复 |

**验证**（本会话）：冲突标记 0；标题结构一致（无重复标题、单一 `## Authentication`、MCP→Resources→Skills→File Uploads 顺序正确）；代码围栏 234（偶）；`git diff --check` rc=0；关键内容抽查全中（`mcp_servers`/masking 段/中文段/`authz_revision`/`skill_export_cancelled`/204/ticket 42/桥接句）；`mcpServers` 残留 0。已 stage。

**Wave 5-b 待办（记录，未做）**：API.md 公共区 Account Preferences "four fields"→five + 缺 `locale` 文档；GUARDRAILS.md 测试路径 staleness（`tests/test_guardrail_middleware.py`→`backend/tests/unit/gateway/test_guardrail_middleware.py`）。

### 19.21 Wave 5-a 全量验证（本会话收尾，命令 + 结果）

| # | 检查 | 命令 | 结果 |
| --- | --- | --- | --- |
| 1 | 未解冲突清零 | `git diff --name-only --diff-filter=U \| wc -l` | **0** |
| 2 | 全仓冲突标记扫描 | `git grep -E '^((<{7})\|(>{7}))'` + `^={7}$`（排除 dev-log） | 无歧义标记 **0**、独立 `=======` **0** 文件（干净） |
| 3 | 空白错误 | `git diff --check` | rc=**0** |
| 4a | 改动 .py 语法 | `python3 -m py_compile`（全部 1856 个改动 .py） | 全过（0 错） |
| 4b | 改动 .sh 语法 | `bash -n`（全部 18 个改动 .sh） | 全过 |
| 4c | 改动 .yml/.yaml | Python `yaml.safe_load_all`（28 件） | 19/19 真 YAML 过；**9 件 `deploy/helm/deer-flow/templates/*.yaml` 为 Helm 模板（含 `{{- /* */}}`/`{{ include }}` Go 指令，raw-YAML 解析失败属预期，由 Helm 渲染，非缺陷）** |
| 5 | docker compose | `docker compose -f docker/docker-compose.yaml config` | **rc=0**（240 行解析，6 服务 frontend/gateway/nginx/provisioner/workflow-worker/ideer 全出）。注：未设 env 直跑 rc=1 系 `DEER_FLOW_CONFIG_PATH`/`DEER_FLOW_EXTENSIONS_CONFIG_PATH`/`DEER_FLOW_HOME` 未设→空卷源 `:/app/backend/config.yaml:ro`（§19.3 已记 IDEER_* 空卷源陷阱）；设此三变量后过，5 条 warning 为其余可选 env 默认空串 |
| 6 | nginx 配置 | `nginx -t -c docker/nginx/nginx.conf` + 静态括号 | 括号 **BALANCED**（nginx.conf 33/33、nginx.local.conf 29/29），结构 http/server/location 齐备；`nginx -t` 单独跑报 `unknown "nginx_expose_api_docs" variable`——该变量由容器启动 envsubst 渲染（nginx.conf:11-16，08-M10，默认 "false"），worktree 无渲染环境属**环境限制非语法缺陷** |
| 7a | github-stars 复扫 | `git grep -il github-stars/githubStars` + find route/component | 活跃 route/component **0** 文件；21 处引用全为文档/台账/inventory（UPSTREAM_PATCH_LEDGER、config.intranet.yaml 注、v2.1.0/v2.2.0 ledger、LOCAL_INVENTORY.tsv）——Decision 8 drop 维持，无新增 |
| 7b | local-runtime/ 未触碰 | `git status --short -- local-runtime/` | **0** 改动（目录不在工作树，未被本批触及） |
| 7c | 契约 waiver 本地 pattern | grep `contracts/skill_review/waiver_manifest.v1.schema.json` | `"pattern": "^resources/skills/"` **在位**（:16），本地 pattern 未动 |
| 7d | vercel-deploy 家族 | ls 本地规范树 + 上游落地带 | `resources/skills/vercel-deploy-claimable/`（SKILL.md+scripts）**在位**；`skills/public/vercel-deploy-claimable`、`skills/public/vercel-deploy` 均 **removed-ok**（§19.5 PATH_POLICY #9/#10 + blob 相同） |

**结论**：Wave 5-a 61 路径全部解决并 stage，剩余未解 **0**；全仓无冲突标记；语法/解析/部署链验证全过（Helm 模板 raw-YAML 与 nginx envsubst 变量两处为格式/环境固有，非缺陷）。未 commit / 未 `merge --continue` / 未推送 / develop 未改。

**收尾复核（2026-12-24 收尾会话）**：`git diff --cached --check`（index vs HEAD 全合并面，较上表第 3 项的工作树口径更完整）报 8 处 whitespace 检出，逐条溯源均非本批冲突解决引入，未修——① **5 处上游 v2.2.0 原文逐字继承**（对 MERGE_HEAD 逐字命中）：`CHANGELOG_zh.md:4382`（=MERGE_HEAD:4384）、`README.md:196/993` 空白行（上游 191/987）、`backend/packages/harness/deerflow/typesafe/AGENTS.md` EOF 空行（HEAD 无此文件，上游新增件原样并入）、`docs/plans/2026-07-10-pluggable-authorization-implementation-notes.md:529`（=MERGE_HEAD:517）——修之即改上游原文；② **3 处本合并工程台账文档书写副产品**：`docs/testing/test-migration-ledger.md:1958/1973`（Wave 4-d 条目书写）、`CONFLICT_LEDGER.md` EOF 空行（前会话 §19 书写）——非冲突解决引入，留 Wave 5-b 随指纹冻结统一处置。其余收尾：WORKING_POINTER 完成摘要 + Wave 5-b 指针、根台账 Wave 5-a 巡检行、`document-policy.json` 32 条指纹 + 3 条 `guidance.bytes` 刷新（`protected_files` 未动）；`AGENTS.md` 末尾换行修复（见 §19.13 收尾修正）与 4 个 CLAUDE.md 镜像补齐已 stage；`sync_agent_guidance.py --check` 21 pairs 过。

### 19.22 Wave 5-b 文档门禁收敛（本会话）：133 findings → 0；上游 `## Security Notes` 节恢复；锚点修复 13 件

**入口状态**：Wave 5-b 入口 `check_documents.py` 红（133 findings：inventory-coverage 89、protected-fingerprint 25、broken-anchor 13、baseline-delta 5、guidance-bytes 1；快照 `dev-log/wave5b-audit/documents-pre-repin.json` / `documents-current.json`）。逐类收敛如下，全部改动已 stage。

**（一）上游 `## Security Notes` 节恢复（合并内容修复）**：`backend/docs/CONFIGURATION.md` 8-hunk 解决（§19 h1–h8）中，上游 v2.2.0 尾部 `## Security Notes` 节（MERGE_HEAD :2135–2214，80 行：`### Sandbox Isolation and the Docker Socket (DooD)` + `#### The Docker socket is host root` + `### CLI Credential Mounts (Claude Code / Codex / MiniMax Code)`）整节丢失。丢失判定依据：合并 README（上游继承）仍引用 DooD 锚点 `#sandbox-isolation-and-the-docker-socket-dood`（README.md:1015，描述 aio 模式 Docker socket overlay 的 root-equivalent 访问）；`docs/README.md:41` 亦引用 DooD overlay（deployment/container-non-root-evaluation.md）；合并树代码含 DooD 特性（§19 docker socket 区保留 develop 块，上游 aio socket 测试依赖）。处置：上游原文逐字恢复（插入 `## Configuration Priority` 与 `## Best Practices` 之间，与上游节序一致）；**不做品牌置换**——与 h7 `#### Skills and sandbox paths` 先例一致（品牌置换仅限 §19 记录的共享句 "DeerFlow APIs/exposes"）；该节无内部链接，恢复后无新增链接发现；DooD 锚点随标题恢复原生有效。

**（二）broken-anchor 修复 13 → 0**（checker slug 规则：行内 code span 内容被剥离，故含反引号标题的锚点不含 code 内容）：

| 旧锚点 | 新锚点 | 位置 | 说明 |
| --- | --- | --- | --- |
| `#credentials-encryption-key-deer_flow_credentials_key` | `#credentials-encryption-key` | README.md:696、CONFIGURATION.md:941/998/2034、IM_CHANNEL_CONNECTIONS.md:742、MCP_SERVER.md:503（6 处） | 标题 `### Credentials encryption key (`DEER_FLOW_CREDENTIALS_KEY`)` 的 slug 剥离 code span |
| `#im-channel-leader-lease-channelsleader_lease` | `#im-channel-leader-lease` | README.md:696、CONFIGURATION.md:942、IM_CHANNEL_CONNECTIONS.md:785 | 同上，标题 `### IM channel leader lease (`channels.leader_lease`)` |
| `#goal-status-goal` | `#goal-status` | IM_CHANNEL_CONNECTIONS.md:423 | 标题 `### Goal status (`/goal`)` |
| `#三个-id-set-为什么不能合并` | `#消息-id-set-为什么不能合并` | docs/agents/routes/chat.md:20 | 合并树 STREAMING.md 收上游标题 `## 消息 id set 为什么不能合并`（develop 旧标题"三个 id set"被替代；内容已由三 set 演进为四 set，新增 `historical_message_ids`）。链接文本同步跟进："三个 ID set 不变量"→"消息 id set 不变量"、"三个 set 各有用途"→"各 set 各有用途"（避免与新节内容矛盾） |
| `#gemini-via-googles-openai-compatible-endpoint` | `#configuration-sections` | README.md:164 | **文档缺口记录**：合并树 CONFIGURATION.md 依 §19 h1「共享行→本地规则」裁决保留本地粗体 Gemini 标题（`**Gemini with thinking via OpenAI-compatible gateway**:`，与粗体 MiMo 标题平行），粗体文本不产生锚点，上游 README 锚点无对应标题。链接改指父节 `## Configuration Sections`。如需精确锚点，后续票须推翻 h1 裁决将粗体标题升为 `####` 标题（Gemini/MiMo 需同步处理以保平行），本批不改 |

**（三）document-policy.json 登记与冻结准备**：① 上游新增 .md 83 件登记 `supplements.files`（registration=post-baseline-addition，classification=inventory-only-supplement，sha256/lines 实测，referenced_by 自动探测），`supplements.count` 93→176；② exclusions 6 件：`root-community-and-release-docs` +README_ko/pt（10→12，与 README_fr/ja/ru/zh 先例一致）、`component-and-ops-docs` +benchmark README×4（23→27，与既有 benchmark README 先例一致）；`excluded_count` 342→348、`total_tracked_markdown` 705→873（`git ls-files '*.md'` 实测）；③ `baseline.baseline_delta` 5 条重锚（head_sha256/head_lines 更新至合并树终态：AGENTS.md/CLAUDE.md 305 行、CONFIGURATION.md 2235 行（含本节 Security Notes 恢复）、middlewares/AGENTS.md 191 行、skills/AGENTS.md 83 行）+ reason 追加 Wave 5-b 注记；④ `guidance.bytes` backend/tests/AGENTS.md 1415→31143（develop 侧治理增长，CLAUDE.md 镜像同尺寸）；⑤ `protected_files.fingerprints` 25 件刷新（24 件 harness AGENTS/README + `docs/ARCHITECTURE.md`，均为合并合法内容变更）。

**验证**：`python3 scripts/check_documents.py` **0 findings，rc=0**（`dev-log/wave5b-audit/documents-after-policy.txt`）；`python3 scripts/sync_agent_guidance.py --check` pass（21 pairs）。staged：`document-policy.json`、`CONFIGURATION.md`、`README.md`、`IM_CHANNEL_CONNECTIONS.md`、`MCP_SERVER.md`、`docs/agents/routes/chat.md`、根台账巡检行、本台账。未 commit / 未 `merge --continue` / 未推送。

### 19.23 Wave 5-b §19.6 待定决策处置（本会话）：项 1–5/7–10/13 已处置，6/11/12 延期

**项 1（vercel-deploy 测试失败）— 决策：修内容 + 适配测试**。根因：PATH_POLICY #9/#10 删除 `skills/public/vercel-deploy*` 落地带副本后，规范树 `resources/skills/vercel-deploy-claimable/SKILL.md` 仍引用旧容器路径 `/mnt/skills/public/vercel-deploy/scripts/deploy.sh`（4 处），而运行时容器路径按目录名派生为 `/mnt/skills/public/vercel-deploy-claimable`（实测 `get_container_path()`）——技能指令在运行时会指向不存在的脚本，属合并引入的真实内容损伤，非仅测试问题。处置：① SKILL.md 4 处引用改为 `vercel-deploy-claimable` 路径；② `backend/tests/test_skills_bundled.py::test_vercel_deploy_commands_use_the_mounted_script_path` 改从 `resources/skills` 注册表加载（新增 `RESOURCES_SKILLS_DIR`，注释记录 PATH_POLICY 迁移）。目录改名选项否决（违反 PATH_POLICY 规范树决策）。

**项 2（run_eval.py 编码）— 决策：根约定显式 UTF-8**（root AGENTS.md「Skill text encoding」）。`run_eval.py` 双副本（`resources/skills/skill-creator/scripts/` 规范 + `skills/public/skill-creator/scripts/` 落地带）：`command_file.write_text(...)` → `encoding="utf-8"`，`Path(args.eval_set).read_text()` → `encoding="utf-8-sig"`（BOM 容忍读）；顺带 `generate_report.py`/`run_loop.py` 的裸 `read_text()` 同标准修复。全脚本树无残留裸文本调用（正则复扫 0）。

**项 3（skill-creator 测试布局）— 决策：适配测试到规范树 + 规范脚本吸收上游 v2.2.0**。根因：上游 v2.2.0 新增测试 pin `skills/public/skill-creator`（完整 9 脚本树），合并树保留 develop 布局（public 落地带 3 脚本 + 规范 `resources/skills/skill-creator` 9 脚本）→ 基线 28 failed + 186 errors。处置：① `test_skill_creator_frontmatter.py`/`test_skill_creator_eval_output.py` 的 `SKILL_ROOT` 与 `test_skill_creator_benchmark.py` 脚本路径改 pin `resources/skills/skill-creator`（iDeer 规范树，与 waiver schema `^resources/skills/` 口径一致；落地带按 root AGENTS.md 仅上游落地）；② 发现规范 `run_eval.py`/`improve_description.py` 为旧变体——缺上游 v2.2.0 的 stdout EOF drain 修复（「Process exit does not imply its stdout pipe has been drained」）与 `parse_skill_md` ValueError 包装（`Error: ` + exit 1，杜绝 traceback）——以 public 合并版同步规范副本（diff 核实无 iDeer 特有内容，纯上游演进）。验证：**322 passed**（test_skills_bundled + test_skills_authorization + skill-creator 4 文件，`dev-log/wave5b-audit/evidence/skill-tests-wave5b.log`，rc=0）。

**项 4（scripts/AGENTS.md 两处过时文案）— 已修 + 镜像同步**。① resolver 表述：实测 `docker.sh:187-198`（模式检测走 `sandbox-mode.sh`，仅 `prefix` 查询走 resolver）与 `serve.sh:334-344`（resolve-config/mode/prefix），改为「shared resolver used by `serve.sh` … and by `docker.sh` for the `sandbox.container_prefix` lookup; `docker.sh`'s sandbox mode detection runs through `sandbox-mode.sh` instead」；② 「Do not seed them from the examples in `deploy.sh`」与实测相反：`docker.sh start` 以 `ensure_from_example` seed 根 `.env` + `frontend/.env`（:150-151），`deploy.sh` 仅 seed `frontend/.env`（08-L7，缺失非致命，§19.2 :327-331），根 `.env` 不 seed（Compose `--env-file` 读取）——按实际行为重写该句。`sync_agent_guidance.py --write` + `--check` pass（21 pairs）。

**项 5（docker.sh/deploy.sh 一致性复核）— 完成**。§19.2 已记录 deploy.sh 完整解决（DEER_FLOW_*/IDEER_* 双导出、`-p deer-flow`、UV_EXTRAS 链、frontend/.env seeding 08-L7、`RESOLVED_PORT`/`RESOLVED_BIND_HOST` 恢复）；§19.21 `bash -n` 18 件全过；本批项 4 的文案修正使 AGENTS.md 与两脚本实测行为对齐。

**项 7（nginx 08-M10 + browser-stream）— §19.5 已完成，本批复核在位**：`docker/nginx/nginx.conf:11/323`（08-M10 API docs 门）、`:283`（browser/stream WebSocket location 专则先于泛 threads 正则）。

**项 8（Dockerfile build args）— 在位，无需修**：`backend/Dockerfile:23-24` `ARG NPM_REGISTRY`/`ARG LARK_CLI_NPM_VERSION=1.0.65` + `:64-65` 使用；`docker/docker-compose.yaml:126-127`、`docker-compose-dev.yaml:170` 传参。

**项 10（`$forwarded_proto` 全链）— 决策：维持 `$scheme` 并记录**。内网部署无外部 TLS 终止代理，`X-Forwarded-Proto $scheme` 默认回退语义不变（§19.5 备注同判）；非冲突区约 20 处 auto-merge 结果按红线不动。若企业部署后续置于外部 TLS 终止代理后，需全链切换 `$forwarded_proto` 并复核（保留为后续票）。

**项 13（上游 v2.2.0 契约摘要落点）— 完成**。合并树符号核实：`subagents/executor.py:2256`（服务端 `execution_id` 生成）、`persistence/scheduled_tasks/sql.py:906/976`（`uq_scheduled_task_run_active`）+ `config/deployment_config.py:34`（`deployment.multi_instance`）、`app/mcp_tasks/service.py:102`（`McpTaskService`）、`config/extensions_config.py:713/951/955`（`atomic_write_extensions_config` + `extensions_config_write_lock` + `extensions_config_file_lock` 双锁）。`backend/docs/development-reference.md` 新增「Upstream v2.2.0 runtime contract summary」节（四组契约摘要 + 规范模块指引链接），frontmatter `last-verified: 2026-12-24` / `verified-against` 更新至合并树。

**延期（协调者决策，随 worker_done 与 PR_MATERIALS 上报）**：
- **项 6（redis 去除）**：企业若需 redis stream bridge，需补回上游 v2.2.0 redis 服务定义 + `depends_on`。
- **项 11（postgres lane）**：`backend-unit-tests` job 跑 dedupe 集成测试（上游 #4120）需 postgres:17 service + `uv sync --extra postgres` + `TEST_POSTGRES_URI`/`DEDUPE_TEST_POSTGRES_URL`/`DEERFLOW_TEST_WORKFLOW_POSTGRES` env——涉及 lane runner 行为（§19.10）。
- **项 12（CI auth 覆盖）**：frontend-auth lane 存在但未接任何 workflow；上游 v2.2.0 e2e-tests 有 playwright.auth.config.ts auth-recovery 步（§19.11）。接 lane 或适配吸收上游步，二选一交协调者。

**本批其余 stage 件**：`resources/skills/vercel-deploy-claimable/SKILL.md`、`resources/skills/skill-creator/scripts/{run_eval,improve_description,generate_report,run_loop}.py`、`skills/public/skill-creator/scripts/run_eval.py`、`backend/tests/test_skills_bundled.py`、`backend/tests/unit/skills/test_skill_creator_{frontmatter,eval_output,benchmark}.py`、`scripts/AGENTS.md` + `scripts/CLAUDE.md`（镜像同步）、`backend/docs/API.md`（Account Preferences four→five + `locale` + reasoning_effort 精确化，§19.20 待办）、`backend/docs/GUARDRAILS.md`（测试路径 staleness ×2，§19.20 待办）、`backend/docs/development-reference.md`。未 commit / 未 `merge --continue` / 未推送。

### 19.24 Wave 5-b 收尾：遗留对账、document-policy 冻结、whitespace 处置（本会话）

**遗留对账**（按协调者指示；工作树入口 4 件未 stage 编辑 + 14 件未跟踪）：

- **13 件未跟踪 CLAUDE.md 镜像**（`backend/app/gateway/routers/`、`examples/` ×6、`frontend/` ×4、`skills/public/` ×2）：对应 AGENTS.md 均为上游 v2.2.0 新增件（HEAD `bf29c3be9` 无、MERGE_HEAD `58fc5bd5` 有、status A），镜像系 `sync_agent_guidance.py --write` 按 root AGENTS.md「AGENTS.md 唯一规则源、CLAUDE.md 为其 UTF-8 镜像」纪律批量生成（mtime 一致，内容与对应 AGENTS.md 逐字节一致）。策略覆盖核对：10 件已登记 `supplements.files`（registration=post-baseline-addition，sha256 与实测一致），`skills/` 下 2 件由 `agent-skills-and-resources` 排除类覆盖（path_prefixes 含 `skills/`）。**决策：保留并 stage**——属 v2.2.0 合并工件（上游仅出 AGENTS.md，iDeer 镜像纪律补 CLAUDE.md），非孤儿文件；镜像不入库则提交树缺镜像，CI 侧 `sync_agent_guidance.py --check`（提交树口径）将报 missing。
- **4 件未 stage 编辑**：本台账（§19.23 追加）、`scripts/AGENTS.md` + `scripts/CLAUDE.md`（§19.23 项 4 镜像同步）、`backend/docs/development-reference.md`（§19.23 项 13 契约摘要节）——内容逐件核实为本会话产出，全部 stage。
- **`DoD_CHECKLIST.md` + `PR_MATERIALS.md`**（本会话新写）：按 v2.1.0 先例登记（inventory protected-baseline 行 + 指纹条目，见下）。

**document-policy.json 冻结**（本会话；checker 严格校验项与时点注册项全部更新至合并树终态）：

- 前置：`json.dumps(policy, indent=2, ensure_ascii=False) + '\n'` 与现文件逐字节一致（round-trip），重写不引入格式漂移。
- 严格校验项：① `guidance.bytes` 8 件重算（`scripts/AGENTS.md` 经本批 §19.23 项 4 有改动）；② `baseline.baseline_delta` 5 件 `head_sha256`/`head_lines` 重算；③ `protected_files.fingerprints` 既有 47 件全量刷新 + **新增 9 件**（v2.2.0 升级文档 7 件既有 + DoD_CHECKLIST + PR_MATERIALS；v2.1.0 先例 = 该轮升级文档 5 件全部在指纹集）→ **56 件**，`count` 47→56；inventory 外 6 件不变（harness upstream-harness-docs 排除类）。
- 时点注册项（checker 不校验，冻结时保持与树一致）：④ `inventory.files` 全部 stale 行 sha256/lines 更新至终态（含升级轮文档 7 件），**新增 2 行**（DoD_CHECKLIST/PR_MATERIALS，`classification=protected-baseline`、`protected=true`，v2.1.0 行形）→ `count` 356→358、`classification_counts.protected-baseline` 28→30；⑤ `supplements.files` 176 件 sha256/lines 更新至冻结时点（入口 21 件 stale 多为合并面与治理文档面变更、非本批编辑引入；checker 明确不校验该字段，`check_documents.py` 头注「point-in-time registration records」）。
- **EOF 规范化**（随冻结执行）：`line_count_rule` 声明「all inventoried files end in a newline」，实测 4 件 v2.2.0 轮文档（HISTORY_BRIEF/PATH_POLICY/UPSTREAM_LOCK/WAVE_PLAN，本合并前序波次的本 round 记录件）缺尾换行（旧 lines 值按 `wc -l` 少计 1）——补尾换行后按 text-mode 迭代口径记录（66/36/33/61）。另有 5 件既有 inventory 文档（`architecture/AgentPlatform 总体架构与模块边界基线.md`、`docs/AgentPlatform 多附件对话首字延迟排查与优化任务书.md`、`docs/governance/resource-governance-v2-cutover.md`、`docs/manual/user-manual-simple.md`、`docs/skill-rbac-api.md`）与 1 件 supplement（`docs/agents/task-routing.md`）同缺尾换行，属既有文档面预存在状态、与本合并无关，按范围红线**不动**，lines 按 text-mode 迭代如实记录（较旧 `wc -l` 值 +1）。
- 冻结后复跑：`check_documents.py` **0 findings，rc=0**；`sync_agent_guidance.py --check` **pass（21 pairs）**。

**whitespace 处置**（`git diff --cached --check`；§19.21 移交）：8 处检出——**5 处上游 v2.2.0 原文逐字继承**（`CHANGELOG_zh.md:4382`、`README.md:196/993`、`backend/packages/harness/deerflow/typesafe/AGENTS.md` EOF、`docs/plans/2026-07-10-pluggable-authorization-implementation-notes.md:529`），修之即改上游原文，按 §19.21 决定保留；**3 处本合并工程台账书写副产品**：`docs/testing/test-migration-ledger.md:1958` 行尾空白与 `:1973` EOF 空行已修并 re-stage；§19.21 所记 `CONFLICT_LEDGER.md` EOF 空行在本会话追加后的终版不再检出。

未 commit / 未 `merge --continue` / 未推送 / develop 未改。
