# 工作指针（Wave 1-a 起，供后续 Wave 使用）

> upstream-merge 技能 Phase 2 规则：跨会话使用集成分支必须有本指针。编辑本目录任何文档时，**同一提交**内刷新 `docs/governance/document-policy.json` 对应指纹条目。

## Git 状态（2026-12-23，Wave 1-a 完成时）

| 项 | 值 |
| --- | --- |
| 集成分支 | `integration/upstream-v2.2.0`（**本地分支，未推送**；未授权推送 origin） |
| worktree | `/home/neowyh/orca/workspaces/iDeer/integration-upstream-v2.2.0` |
| 分支基点 | `fbd01dd59a63b98c07dbf35a5772d7cef0df6aba` = 快照 tag `deerflow-v2.2.0` = 冻结时 develop tip |
| 上游目标 | tag `v2.2.0` = `58fc5bd5b8e6ea46538e9481ba06ca2a46e14e2a`（本地 tag，已核对 SHA） |
| 上游 remote | `upstream` = `https://github.com/bytedance/deer-flow.git`（**仅 fetch；严禁推送**；网络不稳用 `1.1.1.1` DoH + `git -c http.curloptResolve="github.com:443:1.1.1.1"`） |
| 基线 | `345f08be00c8a9495079b732a39b46aa9af1584e`（`v2.1.0`）；真实 merge-base `769589e8`（`v2.1.0-rc0`，拓扑陷阱见 `CONFLICT_LEDGER.md` §3） |
| develop | **未改动**（`origin/develop` 仍 `fbd01dd59`；本波无合并、无 PR） |
| 工作树状态 | 干净；probe 合并已 `--abort`，无合并状态残留；临时分支 `scratch/probe-v220` 已删除 |

## 本目录文件

| 文件 | 用途 |
| --- | --- |
| `UPSTREAM_LOCK.md` | Phase 0 锁点记录（SHA/tag/日期/remote/probe 结果） |
| `PATH_POLICY.md` | 沿袭上一轮 + 17 个路径族所有权区域表（Phase 1 归类口径） |
| `CONFLICT_LEDGER.md` | Phase 1 盘点：本地 4,376 文件归类（harness 66 = 62+4 对账、unmapped 1 处置）、上游 2,838 文件面、拓扑陷阱、probe 378 普查、暗冲突 389 = 242 + 147（含 Gate A 审计全清单）、撞车/退休预告。**合并期逐路径处置表在此追加**（片 A–E 体例见 v2.1.0 轮） |
| `HISTORY_BRIEF.md` | 历史简报：轮次边界、补丁族意图、已知脆弱点（恢复提交索引）、上游意图摘要 |
| `WAVE_PLAN.md` | Wave 1–5 执行建议（范围/风险/验证/产出记录） |
| `LOCAL_INVENTORY.tsv` | 全量逐文件归类数据（4,376 行：status/类别/区域/路径）——Gate A 基线 |
| `DARK_CONFLICTS.txt` | 暗冲突交集 389 文件（CONFLICT/AUTO-MERGED 标记） |

## 文档治理登记说明

- 本目录 6 个 `.md` 已登记 `docs/governance/document-policy.json` `inventory.files`（classification `protected-baseline`，count 349→355），`check_documents.py` 0 findings（2026-12-23 实测）。
- **本轮文档仍在活跃编辑期**：暂不加入 `protected_files.fingerprints`（v2.1.0 轮先例是轮次冻结后才入列）；Wave 5 轮次收尾冻结时，按 v2.1.0 先例把冻结后的本目录文档补入 `protected_files.fingerprints`。
- 编辑本目录任何文档时，**同一提交**内刷新 `inventory.files` 对应行的 `sha256`/`lines`（治理要求，#91 教训）。

## 下一步（Wave 1 执行入口）

1. 在本 worktree 直接开工（`WAVE_PLAN.md` Wave 1 节）：吸收上游迁移 `0026..0048`、新增前向合并修订 `202612xx_rejoin_upstream_v220.py`、语义合并持久层四件、退休 PATCH-044、`users.disabled` 幂等核验。
2. 合并上游用 `git merge --no-ff v2.2.0`（自然基线 `769589e8`；rc0 假冲突按桶记录，不换基、不 rebase）。
3. 每波结束：更新本目录记录 + 台账 reassess；Wave 5 才允许 `--no-ff` 合入 develop 与推送（需主人授权）。

## 关键引用

- 任务说明：`/home/neowyh/.orca/bots/matt/handoffs/upstream-wave1/wave1-phase01-inventory.md`
- 评估报告：`/home/neowyh/orca/handoffs/upstream-sync-assessment/report.md`（Decision 1–8、Wave 0–5、51 条补丁裁决）
- 技能：`.agent/skills/upstream-merge/SKILL.md`（+ `references/anti-clobber-audits.md`、`references/frontend-merge-principles.md`）
- 上一轮档案：`docs/upgrades/deerflow-v2.1.0/`、`docs/upgrades/deerflow-main-0f7d8709/`
- 权威台账：`UPSTREAM_PATCH_LEDGER.md`（结构化注册表 pin `345f08be`；本轮落地后刷新为 `58fc5bd5`）
- 本波会话 scratch（不入库）：`dev-log/wave1-phase01/`（原始 name-status、归类 TSV、probe 输出）