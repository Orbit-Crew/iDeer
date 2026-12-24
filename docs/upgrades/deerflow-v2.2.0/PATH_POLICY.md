# Path policy（Wave 1，v2.2.0 轮）

> 沿袭上一轮（`docs/upgrades/deerflow-v2.1.0/PATH_POLICY.md` 与 `deerflow-main-0f7d8709/PATH_POLICY.md` 原文）：
>
> AgentPlatform Resource Governance, Workflow, business packages, and intranet distribution are local-owned. DeerFlow runtime packages are upstream-owned. Gateway, config, persistence, frontend, deployment, and lockfiles require semantic merge. No global ours/theirs or namespace replacement is permitted.

本轮（2026-12-23）按 Phase 1 全量盘点（4,376 个本地差异文件）补全新路径族与所有权归属。决策表（upstream-merge 技能 Step 3）继续有效；下表是路径族到决策表区域的落位，供逐文件归类与 Gate A 审计使用。

## 所有权区域表（Phase 1 盘点口径）

| # | 路径族 | 所有权 / 决策区域 | 登记与纪律 |
| --- | --- | --- | --- |
| 1 | `backend/packages/harness/deerflow/**` | 上游拥有；本地差异**仅**经补丁台账行存在 | 逐文件映射 `UPSTREAM_PATCH_LEDGER.md` 结构化注册表（本轮 66 文件 = 62 代码 + 4 文档，46 行，0 未映射）。合并时取上游、重放台账行；每行移除条件本轮复评（Phase 4 reassess）。 |
| 2 | `backend/packages/harness/pyproject.toml` 及 harness 元文件 | 上游拥有 | PATCH-037 已于 Wave 0 退休（`python-docx`/`pymupdf4llm` 迁宿主 manifest，f1d7ba017）；本地差异已清零，上游对该文件的改动直接收上游。 |
| 3 | `backend/packages/extension-api/**` | 上游拥有的 API 契约包 | 本地差异（`__init__.py`、`contracts.py`）不在结构化注册表 scope（台账仅覆盖 harness）；既有归属：v2.1.0 轮 `CONFLICT_LEDGER.md` §片 C「__all__ 并集；版本 0.2.1」+ #64 企业接缝扩展（124389433，PATCH-039/040/041 注册面）。**治理观察项**：建议 Wave 5 评估把该包纳入注册表 scope 或在台账声明豁免。 |
| 4 | `backend/packages/agentplatform-extension/**` | 本地拥有（扩展包） | 不属上游修改，无需台账登记（台账 scope 声明）。 |
| 5 | `backend/app/**` | 本地拥有（AgentPlatform 控制面） | 其中 `gateway/`、`auth/`、`channels/`、`persistence 调用面` 为语义合并子区（决策表「应用代码双侧触碰」+「安全/授权门禁本地优先」）；RBAC、部门、桌面登录错误码白名单（Issue #98）、`/api/resources`、canonical run 准备链为 Gate A 必查。 |
| 6 | `backend/tests/**` | 测试布局区（Decision 3 已拍板） | 上游原生测试原地保留 `backend/tests/test_*.py`；iDeer 企业新增测试走 `tests/{unit,integration,contracts}/` 分层。本轮合并把被移动的上游测试逐步归位原路径，同步 `scripts/test_inventory.py` 与 `docs/testing/test-migration-ledger.md`。 |
| 7 | `backend/docs/**`、`backend/scripts/**`、`backend/.vscode/**` | 本地 | — |
| 8 | `frontend/**`（src/tests/public/配置） | 语义合并区 | 前端 P1–P6 原则与四层 entry-parity 门禁（`references/frontend-merge-principles.md`）；死守 `frontend/src/app/api/memory/[...path]/route.ts` 路径穿越修复；`github-stars` 外呼路由继续 drop；lockfile 由合并后 manifest 重生成，严禁手拼。 |
| 9 | `resources/**` | 本地拥有（运行时技能/资源） | Wave 0/`cc3e5b674` 起为技能评审与测试的规范树（skills 自 `skills/public/` 迁入）；离线技能策略（Decision 5/item 60）在此族收敛。 |
| 10 | `skills/public/**` | 上游落地带（AGENTS.md） | 仅上游落地用途；本轮本地差异 7 文件（其余为迁入 resources 的 rename 旧端）。 |
| 11 | `docs/**`、`architecture/**`、`.scratch/**`、`plans/**` | 本地拥有（文档/规划） | 新增 tracked `.md` 需 `docs/governance/document-policy.json` 登记（本轮已登记，见工作指针）。 |
| 12 | `scripts/**`、`docker/**`、`deploy/**` | 本地内网交付；语义合并 | 保留 WSL2 `ss` 端口清理、离线打包链路、`local-runtime/`；上游部署改动仅在内网路径仍可用时采纳；内网不得激活的外网能力「代码吸收、配置关闭」（`config.intranet.yaml` 覆盖）。 |
| 13 | `.github/**`、`.gitea/**` | 本地 CI/治理 | 分片矩阵、门禁与 Real E2E 高风险路径选择随 Wave 5。 |
| 14 | `.agent/**` | 本地治理（agent 技能） | `upstream-merge` 技能本体所在。 |
| 15 | `contracts/**`（**本轮新增族**） | 混合：上游拥有的共享运行时契约 vs 本地 skill_review waiver | 上游 `v2.1.0..v2.2.0` 改 9 个契约文件（语义合并）；本地仅改 `contracts/skill_review/waiver_manifest.v1.schema.json`（package pattern `^skills/public/` → `^resources/skills/`，cc3e5b674；上游对该文件沉默，保本地）。此即 Phase 1 盘点唯一 unmapped 文件的落位处置，详见 `CONFLICT_LEDGER.md` §1。 |
| 16 | 根文件（`config.example.yaml`、`config.intranet.yaml`、`Makefile`、`README*`、`.env.example`、`AGENTS.md`、`CLAUDE.md`、`CONTEXT.md`、`UPSTREAM_PATCH_LEDGER.md`、点文件等） | 语义合并 / 本地 | `config_version` 合并后对齐上游 63；内网覆盖与 Helm values 同步（Wave 3）；台账/指导文档 union-merge（Phase 2 规则 4）。 |
| 17 | `tests/`（根级 tests/skills）、`vendor/**`、`workflows/**`、`pr-build/**` | 本地（小族，FLAG） | 与上游同路径族无交集（上游根级 `tests/` 差异 20 文件为另一组文件）；合并时按语义合并处理，若上游触碰则逐文件核对。 |

## 纪律（沿袭，不得放宽）

- 禁止全局 `-X ours` / `-X theirs` 与整命名空间替换；只按上表逐路径归属裁决。
- 每个「ours」裁决必须在 `CONFLICT_LEDGER.md` 引用依据（台账行 / 区域规则 / 提交历史 / 主人决策）。
- 台账、指导文档、锁文件 union-merge：移植双侧行，不得用按单侧版式编写的脚本重建。
- 迁移 forward-only：不得改写已部署历史修订，合流用新的前向 merge revision。
