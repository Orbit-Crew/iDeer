# Definition of Done — checklist（deer-flow v2.2.0 合并，Wave 5-b 收口）

> `✅` = 有证据通过，`⚠️` = 如实记录的例外，`⏳` = 待办/挂起（协调者决策）。
> 合并身份：HEAD `bf29c3be9`（develop）× MERGE_HEAD `58fc5bd5`（upstream v2.2.0），未 commit。
> 证据主目录：`dev-log/wave5b-audit/`（gitignored）。分节与 `deerflow-v2.1.0/DoD_CHECKLIST.md` 对齐。

## Git 与红线

- ✅ 未解冲突 **0**（`git diff --name-only --diff-filter=U | wc -l` = 0）。
- ✅ 全仓冲突标记 **0**（`git grep -E '^((<{7})|(>{7}))'` + `^={7}$`，排除 dev-log）。
- ✅ 未 commit / 未 `merge --continue` / 未推送；develop 分支未改（origin/develop 指针保持 `fbd01dd59`）。
- ✅ 全部改动 `git add` staged（index 与 worktree 一致，最终复核见 PR_MATERIALS §验证）。
- ✅ 冻结 ticket 项 44/56/58/59/64/65/66 未被本批触碰（ticket 号口径，非 PATCH ID）。

## 台账重钉与补丁审计（Wave 5-b 核心）

- ✅ `upstream_baseline` 345f08be → **58fc5bd5**（v2.2.0）重钉（`UPSTREAM_PATCH_LEDGER.md` prose + JSON 同步）。
- ✅ `file_budget` 66 → **63**（59 代码 + 4 文档；`git diff --name-only --no-renames 58fc5bd5 -- backend/packages/harness/deerflow/` 实测）；`budget_basis.previous_code_files` 64 → 62（base bf29c3be9 分配 62/4）。
- ✅ PATCH-056 登记（Wave 1-b migration rejoin 对 `persistence/migrations/versions/20261223_rejoin_upstream_v220.py` + `persistence/migrations/AGENTS.md`）；PATCH-048/055 stale 路径清理。
- ✅ 21 条 `current_verification` 写入（18 flagged + 048/055 + 056）；证据 `dev-log/wave5b-audit/evidence/`（002/005/006/011/019/024/025/026/027/029/030/041/048/053/055 等）。
- ✅ `check_upstream_patches.py --base bf29c3be99057d3b55d177b413bcae6c5c4aa699 --upstream-baseline 58fc5bd5b8e6ea46538e9481ba06ca2a46e14e2a` **PASS**（63/63，0 errors）。
- ✅ 根台账 Wave 5-b 巡检行已记（2026-12-24）。

## 文档门禁

- ✅ `check_documents.py` **0 findings，rc=0**（入口 133 findings：inventory-coverage 89 / protected-fingerprint 25 / broken-anchor 13 / baseline-delta 5 / guidance-bytes 1 → 全清零，§19.22）。
- ✅ 上游新增 .md 登记：83 件 supplements（post-baseline-addition）+ 6 件 exclusions（README_ko/pt、benchmark README×4）；`document-policy.json` count 同步。
- ✅ 上游 `## Security Notes` 节（DooD + CLI Credential Mounts）恢复入 `backend/docs/CONFIGURATION.md`（合并丢失修复，§19.22）。
- ✅ 锚点修复 13 → 0（含 `chat.md` 随 STREAMING.md 标题更名跟进；gemini 粗体标题缺口已记录，§19.22）。
- ✅ 文档缺口闭环：API.md Account Preferences four→five + `locale`（`user_preferences.py` 模型核实）+ reasoning_effort 精确化；GUARDRAILS.md 测试路径 ×2（`tests/unit/gateway/test_guardrail_middleware.py`，49 tests 核实）。
- ✅ `sync_agent_guidance.py --write` + `--check` pass（21 pairs）；scripts/AGENTS.md 两处过时文案修正（§19.23 项 4）。
- ✅ 冻结：`protected_files.fingerprints` 全量刷新 + 本轮升级文档（含 DoD/PR_MATERIALS，v2.1.0 先例）入指纹；inventory 行 sha/lines 更新至终态。

## 测试

- ✅ 技能批修复后全绿：`test_skills_bundled` + `test_skills_authorization` + skill-creator 4 文件 **322 passed**（`evidence/skill-tests-wave5b.log`，rc=0；§19.23 项 1–3）。
- ✅ 合并损伤测试修复 2 件：`test_tool_error_handling_middleware.py`（缺失导入，43 passed）、`test_ragflow_tools.py`（§51 endpoint masking 措辞，80 passed）。
- ⚠️ 已归类非生产回归（不阻塞，记录在案）：PATCH-047 全量 423 passed/10 failed（6× canonical-mode legacy-name 测试 stub 非 async `TypeError`、3× sandbox middleware 既有 lease stub、1× local-sandbox read-only mount 源保护断言通过项）；PATCH-031 `test_migrate_skill_applications.py` 单独 20 setup errors（`Table 'workflow_runs' is already defined` 重复注册 artifact，仅合并/双导入时出现，分文件全过）；PATCH-016 sniffing-only 32 passed。
- ⏳ **PostgreSQL 矩阵**：本环境无 `DEERFLOW_TEST_POSTGRES_URL`/`TEST_POSTGRES_URI`/`DEDUPE_TEST_POSTGRES_URL`/`DEERFLOW_TEST_WORKFLOW_POSTGRES`（实测 env 空），postgres lane 无法执行——如实记录阻塞，待有 PG 的环境补跑（关联延期项 11）。
- ✅ **entry-parity layer 4（权威重跑）**：`create_app()` 真实路由 dump **302 条 /api 路由**（backend/.venv，合并树）× 前端 `/api` 调用族 7 族交叉核对——**0 孤儿**（`.entry-parity-routes.txt` 缓存，gitignored）。Layer 1–3 见 §17.5（Wave 4-c 静态等价核对 PASS）。

## §19.6 待定决策

- ✅ 项 1–5、7–10、13 已处置（§19.23 逐项记录：vercel 修内容+适配测试、run_eval 显式 UTF-8、skill-creator 布局适配+脚本同步、scripts/AGENTS.md 修正、docker/deploy 一致性、nginx 复核、Dockerfile build args 在位、`$forwarded_proto` 维持 `$scheme`、契约摘要入 development-reference.md）。
- ⏳ 项 6（redis 去除后补回决策）、项 11（postgres lane service+env）、项 12（CI auth E2E 覆盖）——延期，协调者决策（PR_MATERIALS §延期决策）。

## 风险与回滚

- 见 `PR_MATERIALS.md` §风险点 / §回滚。
