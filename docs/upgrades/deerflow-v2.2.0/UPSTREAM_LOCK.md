# DeerFlow v2.2.0 lock（Wave 1 Phase 0 冻结锁点）

- **AgentPlatform develop SHA**：`fbd01dd59a63b98c07dbf35a5772d7cef0df6aba`（Wave 0 完成后的 develop tip，PR #230–#235 已合入）
- **快照 tag**：`deerflow-v2.2.0` → `fbd01dd59a63b98c07dbf35a5772d7cef0df6aba`（annotated，本地，未推送）
- **DeerFlow 目标 tag**：`v2.2.0` → `58fc5bd5b8e6ea46538e9481ba06ca2a46e14e2a`（2026-11-04，已核对 = 任务说明指定 SHA）
- **上一轮锁定基线**：`345f08be00c8a9495079b732a39b46aa9af1584e`（`v2.1.0`，2026-09-24；`UPSTREAM_PATCH_LEDGER.md` 结构化注册表 `upstream_baseline` 同值）
- **真实 merge-base（拓扑陷阱）**：`git merge-base deerflow-v2.2.0 v2.2.0` = `769589e8daee14c2587a634b6b43bd96471a41a1`（`v2.1.0-rc0`），**不是** `v2.1.0`。详见 `CONFLICT_LEDGER.md` §3。
- **日期**：2026-12-23（Wave 1-a，Phase 0 + Phase 1；不改 develop、不推送、不合并）
- **Remote URL**：`https://github.com/bytedance/deer-flow.git`（本地 remote 名 `upstream`，仅 fetch 纪律；**严禁向该 remote 推送**，本分支也**未**授权推送 origin）
- **上游区间规模（查过）**：`345f08be..v2.2.0` = 1,239 commits、2,838 个 name-status 文件（与评估报告 §1.1 一致）
- **本地区间规模（查过）**：`345f08be..deerflow-v2.2.0` = 4,376 个 name-status 文件（A 2,919 / M 690 / R 716 / D 51）

## 命名陷阱（upstream-merge 技能 Phase 0 第 3 条）

快照 tag `deerflow-v2.2.0` 与上游 tag `v2.2.0` 版本号相同但语义相反：

- `deerflow-v2.2.0` = **我方**合并前 develop 状态（回滚锚点，只用于回滚）；
- `v2.2.0` = **上游**发布树（本轮吸收目标）。

## Probe 结果（2026-12-23，查过）

在 `deerflow-v2.2.0` 上开临时分支 `scratch/probe-v220` 执行 `git merge --no-commit --no-ff v2.2.0`，随后 `git merge --abort`，合并状态已清除、分支已删除、工作树干净（未留下任何合并痕迹）：

- **显式冲突（unmerged paths）：378**（自然 merge-base `769589e8` 口径；评估报告以旧 tip `392ced60` 预测约 373 = 325 + 48~54 假冲突，实测 378 与预测吻合，差异来自 Wave 0 提交与上游变更面的交集）
- **暗冲突交集（`comm -12` 双侧都改的文件）：389** = 242 个显式冲突 + **147 个 git 自动合并的静默文件**（Gate A 并集审计对象，全清单见 `CONFLICT_LEDGER.md` §5）
- 交集文件中 develop-tip 内容与 `v2.2.0` 完全相同的：**0**（无「免费吸收」文件，147 个自动合并文件全部需要人工并集核对）
- 区域分布与暗冲突拆分见 `CONFLICT_LEDGER.md` §4/§5。

## 集成指针

- 集成分支：`integration/upstream-v2.2.0`（本地分支，未推送），基于 `fbd01dd59`
- worktree：`/home/neowyh/orca/workspaces/iDeer/integration-upstream-v2.2.0`
- 详细工作指针见 `WORKING_POINTER.md`。
