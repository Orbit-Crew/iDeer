# Upstream Patch Ledger

对 `backend/packages/harness/`（上游 DeerFlow harness）及 `backend/packages/extension-api/`（上游扩展契约包）的每一处修改必须在此登记，
含测试证据、原因、Owner 与移除条件（架构基线 §"架构不变量"上游修改纪律）。
仅改 `backend/app/`（AgentPlatform 控制面）或 `backend/packages/agentplatform-extension/`
（扩展包）不属上游修改，无需登记。

> **唯一权威登记处**（2026-10-01 起）：本文件是 harness 本地补丁的唯一权威台账。
> 对照命令（2026-12-24 起锁定 v2.2.0）：`git diff 58fc5bd5b8e6ea46538e9481ba06ca2a46e14e2a -- backend/packages/harness/deerflow`
> （`58fc5bd5b` 即 `v2.2.0` 标签所指提交；与下方 JSON 注册表 `upstream_baseline` 一致）。
> `docs/upgrades/deerflow-main-0f7d8709/UPSTREAM_PATCH_LEDGER.md` 已冻结为历史档案，
> 后续巡检只更新本文件。

## 巡检记录

| 日期 | 候选 | 结果 |
| --- | --- | --- |
| 2026-09-08 | m0 票 03（deerflow-main-0f7d8709 全量巡检） | 对照 `0f7d8709` 实测 20 个差异文件，全部归属 PATCH-002..015，无未登记差异；上游锁定 `0f7d8709`，各 open 行移除条件均未因上游变化满足，逐项复评结论均为 keep（见下表）。 |
| 2026-09-13 | feature/m4-knowledge-revisions（M4 票 06 Gate 5/6 巡检） | 本轮涉及 `community/ragflow/client.py`（PATCH-001）；未发现未登记的上游修改。GitNexus 在本工作区不可用（无索引、npx 无法引导，见 dev-log），以人工调用方分析替代。 |
| 2026-10-01 | v2.1.0 合并前置（票 01） | 发现 4 个未登记 sandbox 补丁文件并补登记（见 PATCH-016..019）；PATCH-016/017 与上游 v2.1.0 变更重叠。全面对账 44 个 harness 文件（43 个代码文件 + 1 个文档）后另发现 15 个未登记文件，补登记为 PATCH-020..032（其中 `config/app_config.py`、`runtime/runs/manager.py` 与既有行共享文件），44 个原始 harness 文件全部归属、未登记清零；本候选新增 17 个 CLAUDE.md 文档，预算据此从 44（43 代码 + 1 文档）修订为 61（43 代码 + 18 文档），代码预算仍为 43（见"2026-10-01 全量对账"）。 |
| 2026-10-01 | v2.1.0 收敛票 10（合并后复评） | 对照 `git diff v2.1.0 --name-only -- backend/packages/harness/deerflow` 实测 44 个差异文件全部映射到 PATCH 行、未映射 0（PATCH-030 的 `skills/storage/user_scoped_skill_storage.py` 因被上游 v2.1.0 等价实现吸收而退出差异集；票 06 的 `versions/20261001_rejoin_upstream_line.py` 新进入差异集，归 PATCH-015）。逐行复评 PATCH-001..032：31 行 keep、PATCH-006 维持 closed、1 项 absorbed（P030 的 user_scoped 条款，其余 5 条款仍为本地差异，行保持 open）。另在 canonical 对照命令路径之外发现 `backend/packages/harness/pyproject.toml` 携带未登记本地差异（`python-docx>=1.1.2`，引入提交 `7ae6b5907`，与 PATCH-032 同提交），不在本轮登记范围，移交后续票补登记或明确豁免。 |
| 2026-10-05 | D6 裁决票（v2.1.0 有效锁定 SHA 登记） | owner 裁决并经代码核对确认：v2.1.0 合并后的有效上游锁定点为 `v2.1.0` 标签所指提交 `345f08be00c8a9495079b732a39b46aa9af1584e`，头部对照命令已随之更新。依据：① 2026-10-01 合并后复评即以 `git diff v2.1.0` 为 canonical 对照命令，44 个差异文件全部映射到 PATCH 行；② 合并提交 `85075252a` 的上游侧父提交为本地集成线（`51dbcc14`，其上含 tag 之后 2416 个本地提交），tag 是唯一稳定的上游锚点，中间集成头属本地历史；③ 本轮复核 scoped 差异 65 个文件，与修订预算 61（43 代码 + 18 文档）及后续候选的持续登记口径相容。`backend/packages/harness/pyproject.toml`（python-docx）仍为既有行标注的待登记项。 |
| 2026-10-11 | PR-only CI 门禁修复（结构化注册表落地） | 按 `scripts/check_upstream_patches.py` 的结构化注册表要求完成首次登记：注册表 pin 2026-10-05 裁决的有效上游锁定点 `345f08be0`（v2.1.0），CI `test-lane-shadow` 的 `--upstream-baseline` 同步由 `0f7d8709` 更新为 `345f08be0`（旧 pin 会把上游自身演进计为"未登记差异"，产生虚假治理记录）。实测对照 `345f08be0` 差异 66 文件（45 代码 + 21 文档），全部归属：PATCH-001..032 按登记表映射（PATCH-030 的 `user_scoped_skill_storage.py` 已被上游吸收，注册表仅列其余 5 文件），新增 PATCH-033（`extensions/ordering.py`，引入提交 `fea7dc178`）、PATCH-034（`tools/builtins/update_agent_tool.py`，引入提交 `a959b99be`）、PATCH-035（20 个 harness `CLAUDE.md` 指导文档镜像，10-01 巡检行计入预算但未设登记行，本行补齐归属）。预算据此从 61（43 代码 + 18 文档）修订为 66（45 代码 + 21 文档）：代码 +2 为 PATCH-033/034 新登记文件（65→66 的增量即 10-05 之后的 `fea7dc178`），文档 +3 为镜像计数自 10-01 合并后的实际增量（17→20，合并自身带入）。 |
| 2026-10-11 | 批次1治理票 49（04-M7 台账补登记） | 登记对照命令前缀之外的 harness 差异：`backend/packages/harness/pyproject.toml`（2026-10-01 巡检行移交的待登记项，`python-docx` 条款）补登记为 PATCH-036（合并 develop 时因 fault-zeroing 登记 issue #22 撞号，重编为 PATCH-037，内容不变），覆盖该文件全部本地差异（`python-docx>=1.1.2`，引入提交 `7ae6b5907`；`pymupdf4llm>=0.0.17,<2`，引入提交 `44498da80`）。该文件在对照命令 `-- backend/packages/harness/deerflow` 前缀之外，与结构化注册表 `paths` 同 scope，不进注册表、不占 66 文件预算；`python3 scripts/check_upstream_patches.py --base HEAD --upstream-baseline 345f08be0` 复测 pass。同票核对 04-M7 指认的内置工具消息文案一行变更归属：即 `update_agent_tool.py` 迁移脚本路径文案修正，2026-10-11 结构化注册表落地行已登记为 PATCH-034（原因/修改/测试/Owner/移除条件齐全，注册表携 current 验证证据），无重复登记。 |
| 2026-10-11 | 批次4整改票 59（07-H1 上游 PR 候选登记） | 本地修复 `frontend/src/app/api/memory/[...path]/route.ts` catch-all 代理的路径穿越（07-H1：Next 动态段解码后拼回 pathname，`new URL` 归一化 `..`/`%2e%2e` 使 `/api/memory` 前缀失效，`GET /api/memory/..%2F..%2Fv1%2Fadmin` 可达网关任意路径）。上游 `v2.1.0`（`345f08be0`）内同名文件同病（仅 `BACKEND_BASE_URL` 环境变量回退链不同），整理为上游 PR 候选与 P003/P011/P014/P032 并列进下轮收敛 reassess：目标仓库 `bytedance/deer-flow`，diff 草稿与 PR 正文见 `docs/upgrades/upstream-pr-candidates/memory-proxy-path-traversal.md`（段白名单 + 重编码拼接 + 构造后 `pathname.startsWith("/api/memory/")` 断言，拒绝返回 404）。该文件属前端面（非 `backend/packages/harness/` 差异），不进结构化注册表、不占 66 文件预算；本地验证：`tests/unit/app/api/memory/[...path]/route.test.ts` 新增 6 条穿越用例先红（6/6 失败）后绿，`tests/unit/app/api/memory/route.test.ts` 与登录面共享 `next-path` 校验收敛用例全绿。 |
| 2026-10-11 | 批次4整改票 61（03 渠道族上游 PR 候选登记） | 本地修复渠道生命周期与循环亲和五件（03-H1/H2/M3/M4/M6+M5）：Telegram/DingTalk 轮询线程死亡后清 `_running` 并覆写 `is_running` 检查线程存活（与既有 Feishu/Discord 覆写对齐）；飞书 stop() 断开 lark WS（`_disconnect` 有界提交 + 停 SDK 循环阻断无限自动重连）并置 `_stopped` 屏蔽旧实例事件；Slack connect Future 保存 + done callback 清 `_running`；Discord 身份附加并入 `_publish_reserved` 以 attach+commit 协程提交网关主循环（对齐 Slack `_publish_inbound_with_connection`）、`/connect` 绑定比照 Telegram 提交主循环；manager 默认 inbound 文件 reader 收敛为白名单式（无注册 reader 的渠道丢弃 URL 附件并告警）。上游 `v2.1.0`（`345f08be0`）内 `slack.py:145`/`feishu.py stop`/`telegram.py`/`dingtalk.py`/`discord.py:578`/`manager.py:1107` 同病，整理为上游 PR 候选进下轮收敛 reassess：目标仓库 `bytedance/deer-flow`，三模式 diff 草稿与验证证据见 `docs/upgrades/upstream-pr-candidates/channel-lifecycle-loop-affinity.md`。适配器与 manager 属 `backend/app/` 控制面（非 harness 差异），不进结构化注册表、不占 66 文件预算；本地验证：`tests/unit/channels/test_channel_lifecycle_contracts.py` 新增 10 条合同测试先红（8/8 目标用例失败）后绿，`backend/tests/unit/channels/` 1480 passed 全绿，邻接面（root tests/test_channels.py 等 6 文件）全绿。 |
| 2026-12-20 | views-t4（item 10 T4 定时 TTL GC + 配置/日志） | 涉及 `config/app_config.py`（PATCH-004/023，新增 `RunSkillViewsConfig`）、`sandbox/local/local_sandbox_provider.py`（PATCH-012/047）、`community/aio_sandbox/aio_sandbox_provider.py`（PATCH-021/047）、`sandbox/identity.py`（PATCH-047，新增 `identity_references_run`）：为网关/workflow-worker 定时清理孤儿视图增加 provider 只读 `is_run_bound` 查询；无新增 harness 文件，预算维持 52 代码 + 34 文档 = 86 不变；已更新相关行 current 验证证据。GitNexus 本工作区不可用（无索引），以源码调用检索与聚焦测试替代。 |
| 2026-10-13 | 批次5整改票 63（04-M5 registry 重复注册语义 + 上游 PR 候选登记） | 补登记 PATCH-038：`extensions/registry.py` 的 `runtime_evidence()` 由无条件 append（重复注册静默 `[-1][1]` 取最后一个、前者被覆盖且无诊断，04-M5）改为单 provider 拒绝重复——桶内已有注册即抛 `ValueError` 并命名既有/被拒 source，经 loader 既有失败路径变为回滚 + error diagnostic + `required` 启动中止；`extensions/__init__.py` 的 `resolve_runtime_evidence_hooks` 行为不变，docstring 由 "the latest" 收敛为单 provider 语义。两文件与 PATCH-024 注册行共享，按 PATCH-004/023 共享文件先例在结构化注册表并列登记（重叠 ownership，不新增差异文件、不占 66 文件预算），PATCH-024 的 current_verification 同步复验刷新（35 passed）。上游比对结论与票面预判相反：`git show deerflow/main`（`81fa17c15ab`）与 `345f08be0`（v2.1.0）内 `extensions/__init__.py`/`registry.py` 均无 `resolve_runtime_evidence_hooks`/`runtime_evidence`——runtime evidence 注册缝为 fork 本地新增（`ef2ed33dd`，PATCH-024 面），上游今日无同病可提；上游 PR 候选按"候选登记+diff 草稿"收口（与 #59/#61 同口径，实际提交由用户决定），语义为：若该注册缝随 PATCH-005 移除条件（runtime 暴露 receipt/evidence contribution callbacks）等路径上提上游，单 provider 确定性语义须随提案原生携带，草稿见 `docs/upgrades/upstream-pr-candidates/registry-duplicate-evidence-hooks.md`，并列进下轮收敛 reassess。本地验证：新增 4 条合同测试（registry 跨源/同源拒绝、loader 双 spec 显式失败/required 中止）先红（4 failed）后绿，三文件合计 75 passed；治理门 `check_upstream_patches.py --base f0a33e741 --upstream-baseline 345f08be0` pass。 |
| 2026-10-13 | 批次5整改票 64（02-M6 企业定制接缝 expand：monkeypatch→registry 契约，过渡态） | 登记三处新上游接缝面（PATCH-039/040/041）：`tools/tools.py` 的 `get_available_tools` 尾端 consult `resolve_tool_scopes`（工具装配 tool-scope 缝，新差异文件，预算 66→67、代码 45→46）；`subagents/executor.py` `_create_agent` consult `resolve_subagent_middlewares`（子代理组装中间件缝，与 PATCH-028 共享文件）；`agents/lead_agent/agent.py` `_assemble_lead_agent` consult `resolve_builtin_tool_overrides`（builtin 工具覆盖缝，与 PATCH-010 共享文件）。配套注册面在 `extensions/registry.py`/`extensions/__init__.py` 增三桶（`tool_scopes`/`subagent_middlewares`/`builtin_tools`，全部单 provider：重复注册注册期 `ValueError`，语义与 #63 PATCH-038 一致）+ 进程默认 setter（解析链 extensions 参数→进程 loaded 集→进程默认，对照 `resolve_runtime_evidence_hooks` 先例）。**过渡态（expand）**：三处原导入期 monkeypatch（`executor_bridge` 两处 `_install_scope_aware_*`、`agent_bootstrap.install()` 属性改写）保留且默认仍生效；新轨经 env 开关启用（`IDEER_TOOL_SCOPE_SEAM`/`IDEER_SUBAGENT_MIDDLEWARE_SEAM`/`IDEER_BUILTIN_TOOL_SEAM` = `registry`），注册方为 workflows v2 executor_bridge（前两缝，归属：ContextVar 与 FilesystemScopeMiddleware 均在 app 层，agentplatform_extension 不可 import app）与 agent_bootstrap（第三缝，归属：canonical 工具本体所在）；合同测试（`tests/unit/workflows/test_v2_executor_bridge_seam_contract.py`、`tests/unit/agentplatform/test_agent_bootstrap_seam.py`、registry/loader/boundary 增量）证明两轨可独立启用且行为等价（含 #55 先例子进程探针：registry 轨断言上游绑定零改写，legacy 轨探针锁定旧改写仍在）。**移除条件（contract 各批落地后）**：monkeypatch 移除、开关删除后，三缝的移除条件=上游 harness 提供等价扩展点并被采纳（详见各行）；上游均无对应缝（`deerflow/main`/`v2.1.0` 比对），候选文档 `docs/upgrades/upstream-pr-candidates/host-seam-extension-points.md` 并列下轮收敛 reassess。 |
| 2026-10-13 | 批次5整改票 64 contract（02-M6 移除 monkeypatch，三缝终态） | 按调用方分三批移除全部导入期改写与开关：批 1 删 `executor_bridge` 的 `_install_scope_aware_tool_loading` 与 `IDEER_TOOL_SCOPE_SEAM`；批 2 删 `_install_scope_aware_create_agent`、`IDEER_SUBAGENT_MIDDLEWARE_SEAM` 与 `_seam_track`；批 3 删 `agent_bootstrap.install()` 的属性改写分支（`setup_agent_tool.setup_agent`/`builtins.setup_agent`/tool module 挂 `get_session_factory`）与 `IDEER_BUILTIN_TOOL_SEAM`，gateway 调用点（`app/gateway/services.py` 的 `install()`）不变，catalog session 缝保持 `agent_bootstrap.get_session_factory` 模块命名空间形态（PATCH-041 登记形态）。PATCH-039/040/041 的 **修改/移除条件** 同步由过渡态改写为终态（本缝即唯一轨道），`current_verification` 刷新为 contract 证据。残留清零：全树 grep `_workflow_knowledge_scope_aware`/`_workflow_scope_aware`/三个 `IDEER_*_SEAM` 开关零命中（代码/文档/CI）；harness 三个 consult 消费点本阶段零改动（diff 仅 app 层与测试）。本地验证：seam 合同测试探针翻转为 registry-only 断言（import 后上游绑定全 stock、三 provider 就位），新增 #55 先例总揽探针（`tests/contracts/test_agentplatform_extension_boundary.py::test_importing_the_enterprise_composition_rewrites_no_upstream_binding`，同解释器 import executor_bridge + app.gateway.services 断言零进程全局改写）；等价证据：fail-closed 矩阵、无 provider 直通、executor 链后 append 三态、canonical 行为三用例全绿，行为等价矩阵由 expand 阶段双轨合同测试锁定后保留为单轨断言。上游无对应缝结论不变，候选 rider 文档同步终态。**标准 lane（backend-standard）**：首轮 4 个 setup_agent 业务路径用例失败（29624 passed/4 failed）——`agent_bootstrap.install()` 一次性 `_installed` 标志使"seam 测试清理重置进程默认后、gateway 模块已导入"的进程永久回退 stock builtin（legacy 属性改写不受该清理影响故 expand 未暴露）；修复（`d8f1418d2`）：install() 改为同对象幂等可重挂（模块级单 provider 实例，空槽重注册、异 provider 拒绝）、`create_app()` 每次组装重发布、conftest 增 autouse `_preserve_extension_seam_defaults` 逐测试快照/恢复三缝进程默认（同时保护无重挂点的 workflow 两缝）、seam 测试补重挂回归用例；复跑 backend-standard 全绿：29629 passed / 236 skipped（TEST_LANE_DURATION 1128s，产物 `logs/test-lanes/backend-standard-20261013T032048Z-2535601`）；治理门 `--base f0a33e741 --head HEAD --upstream-baseline 345f08be0` pass。 |
| 2026-10-13 | 批次5整改票 65（04-M3 PATCH-005 退役评估） | reassess 结论：**续期（keep，移除条件改写）**。按 #64 落地后的接缝面逐项复核 receipt→evidence bridge 能否移到扩展边界之后：bridge 三个消费点全在上游 runtime 内部逐调用路径上（`_stamp_message` 的 stamp 时点、`wrap_tool_call`/`awrap_tool_call` 的 handler 包裹、task_tool 子代理终态轮询点），而 #64 三缝（`tool_scopes`/`subagent_middlewares`/`builtin_tools`）均为装配期单 provider 缝（`get_available_tools` 尾端、`_create_agent` 链后 append、bootstrap builtin 绑定），形状不承载逐调用观测，不能承载 bridge。退役所需信息面存在两处硬缺口：① tool-call 身份绑定——`bind_tool_call_evidence` 是企业包内部 `agentplatform_extension/evidence.py` 的 ContextVar 缝，未上 `RuntimeEvidenceHooks` 契约，是全 harness 仅剩的企业包反向 import（04-M3 本体；task_tool 侧 delegation binding/delegated retrieval/verification 三处已全部走注册契约 `bind_delegation_evidence`/`record_delegated_retrieval_receipts`/`record_subagent_verification`，04-M3 方向性风险较 2026-10-01 复评收窄到 middleware 单点）；② 子代理 retrieval receipts——仅经 runtime 内部 `SubagentResult.retrieval_receipts`（executor 终态自 evidence binding 收割）传入 task_tool，从不进入 task ToolMessage additional_kwargs（`make_subagent_additional_kwargs` 无此字段），扩展侧没有任何消息/回调观测面。备选"贡献 middleware 刮消息"路径否决：需在扩展侧重造 `deerflow_tool_meta`/`subagent_receipt_verdict` 消息形状耦合并复制 VERIFIED 派生与 fail-closed adoption 语义，违背 Extension → Adapter → registered minimal runtime patch 归属规则。移除条件按回调形状逐项改写（三条，见详情行）。GitNexus impact：`bind_tool_call_evidence` UNKNOWN（图 0 callers，grep 补证生产消费点仅 middleware :123/:136 与扩展包自身）、`_stamp_message` LOW（直接 caller `_stamp`），无 HIGH/CRITICAL。本地验证：焦点六文件 `tests/unit/agentplatform/test_tool_receipt_middleware.py`+`tests/contracts/test_agentplatform_extension_boundary.py`+registry/loader/injection/api_contracts 合计 168 passed；治理门 `--base f0a33e741 --head HEAD --upstream-baseline 345f08be0` pass（67/67 预算），结构化注册表 PATCH-005 行 `current_verification` 同步刷新。 |
| 2026-10-16 | 批次7收尾票 70（09-L1 测试侧 conftest 预 mock 债务登记） | 登记 `backend/tests/conftest.py` 的全进程 `sys.modules["deerflow.subagents.executor"] = MagicMock()` 预注入（09-L1）：**原因**——生产代码真实存在循环导入链 `deerflow.subagents.__init__ → .executor → deerflow.agents.thread_state → deerflow.agents.__init__ → lead_agent.agent → subagent_limit_middleware → .executor`，注入发生在任何测试模块触发该导入之前，使 `__init__.py` 的 `from .executor import ...` 直接成功；**备选**——在生产侧打破环（`executor.py` 内延迟导入 `thread_state`，或 `subagent_limit_middleware` 反向解耦）是正解，列为上游收敛顺手项；**影响**——需要真模块的测试必须先 `del sys.modules[...]` 再 importlib 重建并自管保存/恢复（`test_subagent_executor.py` 既有做法），mock 面（`SubagentExecutor`/`SubagentResult`/`SubagentStatus`/`MAX_CONCURRENT_SUBAGENTS=3`/`get_background_task_result`）对全 session 生效；**验证**——backend-standard 及各批次 lane 长期全绿即本适配无回归的运行证据，`test_subagent_executor.py` 以重建方式覆盖真模块；**Owner/移除条件**——测试基建 owner；移除条件=上游 harness 打破该循环导入（延迟导入或结构解耦）并被本仓采纳，届时删除预注入块与对应重建逻辑。属 `backend/tests/` 测试面（非 harness 差异），不进结构化注册表、不占文件预算。 |
| 2026-10-16 | 集成线 CI 必红修复（票 91 / PR 92） | #85 参考重指 sweep（`222925341`）把 13 个 harness 域 `AGENTS.md` 与 2 个 harness 代码文件（`skills/slash.py`、`subagents/acceptance_checks.py`）文档内的根级测试路径重指到 #85 分层迁移后的规范路径（14 对 CLAUDE.md 镜像同步重指，归属既有 PATCH-035），但漏做两项登记：① `docs/governance/document-policy.json` 的 protected_files 29 条指纹未刷新（`check_documents.py` 29 findings，任何 PR 的 test-contracts 必红，#88/#90 同源）；② 15 个新增上游差异文件未登记（`check_upstream_patches.py` 18 errors，预算 67（46 代码 + 21 文档）→ 82（48 代码 + 34 文档）全线超支）——此前 test-contracts 先死于 check_documents 步骤，本缺陷被遮蔽，develop 顶端（`2ea182ab8`）同样命中。本行补齐：指纹按验证后内容重登记（29 条，15 个唯一 sha256）；新增 PATCH-042（13 个 AGENTS.md，纯指导文档路径重指）与 PATCH-043（2 个代码文件注释/docstring 路径重指，无可执行语义变化），预算修订携修正案（见 budget_basis）。复测：`check_documents.py` 0 findings、`check_doc_hygiene.sh` 3/3 PASS、`check_upstream_patches.py --base 2ea182ab8 --head HEAD --upstream-baseline 345f08be0` pass。同票复核 `protect develop` ruleset：required 列表中的裸名 `backend-unit-tests` 无任何 PR workflow 可上报（shadow 与 push workflow 均为 4 分片矩阵，check 名为 `backend-unit-tests (1..4)`），属孤儿 required check、普通合并永不可满足，已移除该条（保留 4 个分片条目），其余 9 个 required 上下文均与实际会运行的 job 对应。 |
| 2026-11-26 | feat(models) 接入 Dify 风格应用服务 API（临空智言"档案全文智能检索"） | 新增登记 PATCH-045：`models/dify_app_provider.py`（`DifyAppChatModel`，把 Dify 风格 `/chat-messages` 应用端点包装为 chat model，经模型工厂既有 `use:` 反射缝挂载，无核心改动）。对照 develop `b3366ee3c` 差异 50 代码 + 34 文档全部归属、未登记清零；预算携修正案由 83（49 代码 + 34 文档）修订为 84（50 代码 + 34 文档），previous 分配 49/34。本地验证：`tests/unit/models/test_dify_app_provider.py` 18 条用例先红后绿；backend-standard 全绿 27226 passed / 237 skipped（TEST_LANE_DURATION 1271s status=0，2026-11-25）；`check_documents.py` pass；GitNexus 索引重建后 `detect-changes --scope all` 完整（5 files / 73 symbols / 0 affected processes / risk low）；`check_upstream_patches.py --base b3366ee3c --upstream-baseline 345f08be0` 登记后 pass。 |
| 2026-12-20 | D3（item 15 loop_detection 交付收尾文案） | 新增登记 PATCH-049：`agents/middlewares/loop_detection_middleware.py`（新增差异文件，原为上游 stock）。修改 identical-call 与 tool-frequency 两类 warn 的模型可见文案：移除笼统「Stop calling tools」，明确停止开始新工作/重复调用，并要求本轮创建或修改 `/mnt/user-data/outputs` 文件且尚未 `present_files` 时，在最终答复前调用一次 `present_files`（该交付调用在警告后仍被允许且必需）。不修改检测阈值、`tool_freq_overrides` 默认值、hard-stop 剥离逻辑或 `worker.py` 交付校验。预算携修正案由 88（54 代码 + 34 文档）修订为 89（55 代码 + 34 文档），previous 分配维持 49/34。GitNexus 本工作区不可用（无索引），以源码调用检索与聚焦测试替代。 |
| 2026-12-20 | D3 根因跟进（item 15 产出前 tool_freq 警告收尾） | 复验更新既有 PATCH-049（`agents/middlewares/loop_detection_middleware.py`，无新增 harness 差异文件，预算维持 55 代码 + 34 文档 = 89）：保留 Layer-1 identical-call 严格禁重复文案与 `_DELIVERY_CLOSING_GUIDANCE`；细化 Layer-2 `_TOOL_FREQ_WARNING_MSG` 展示 `{count}/{hard_limit}` 预算、停止探索与重复检查、允许在到达 `{hard_limit}` 前执行最小构建与校验收尾写入 `/mnt/user-data/outputs` 后再 `present_files`。配套非 harness 改动：`config.intranet.yaml` 增加 `tool_freq_overrides.bash: {warn: 45, hard_limit: 65}`（严格低于 1000 supersteps 对应的 ~82 轮上限）及 `resources/skills/data-report/SKILL.md` 工具预算与脚本批处理指引。GitNexus 本工作区不可用（无索引），以源码调用检索与聚焦测试替代。 |
| 2026-12-21 | PR A（模型输出速度，拆分自 feat/model-output-speed） | 新增登记 PATCH-050：`agents/middlewares/token_usage_middleware.py`（新增差异文件，原为上游 stock），在 `TokenUsageMiddleware` 的 `wrap_model_call`/`awrap_model_call` 标注单次模型调用耗时与输出 token 到 AI 消息 `additional_kwargs.llm_response_timing`，供前端计算 tok/s。对照 develop `56ae71568` 差异 56 代码 + 34 文档全部归属、未登记清零；预算携修正案由 89（55 代码 + 34 文档）修订为 90（56 代码 + 34 文档），previous 分配 55/34。本地验证：`test_token_usage_middleware.py` 109 passed；前端 usage/usage-model/message-token-usage 3 文件 105 passed、tsc/eslint 通过；`check_documents.py` pass；`check_upstream_patches.py --base 56ae71568 --upstream-baseline 345f08be0` 登记后 pass。 |
| 2026-12-21 | item 16（摘要触发 50%+64K 保底与 max_tokens 默认 16384） | 新增登记 PATCH-051：`config/summarization_config.py`、`agents/middlewares/summarization_middleware.py` 与 `models/factory.py`（3 个新增差异文件，原为上游 stock）。`ContextSize` 支持仅限 `fraction` trigger 的 `min_tokens` 正整数保底下限（拒绝 `bool`/浮点/字符串/非正数及 `keep`/非 `fraction` 用法，`/compact` 请求 `keep.min_tokens` 显式 422 拒绝）；`create_summarization_middleware` 在保留既有 `#3103` 无 `context_window` 降级警告与 OR 语义前提下，按模型 `profile["max_input_tokens"]` 与显式 `max_tokens` 计算可用输入窗口并解析 `max(fraction * context_window, min_tokens)`（避免误用 OR `tokens: 64000` 导致 1M 模型在 64K 提前压缩），小窗口 `<=64K/32K` 降级回比例阈值；`fraction_threshold > available_input` 时钳位到 `("tokens", available_input)` 并警告（如 32000+显式 16384 → 15616），钳位分支已参数化覆盖；`models/factory.py` 新增 `_DEFAULT_MAX_TOKENS = 16384`，仅在无已知 provider 输出 profile 时注入（未配置 profile 的 `ChatAnthropic` 回退 4096/`ChatOpenAI` 默认不传）；构造后读取 provider profile：已知 `max_output_tokens < 16384` 钳到该上限（旧 Claude 3.5 8192、GPT-4 Turbo 4096），已知 `max_output_tokens >= 16384` 保留模型原生上限不注入（Claude Sonnet 4 64000、Opus 4 32000，避免静默降配），已知 context/input 窗口 `<= 32768`（含 16385..32768）跳过注入以免 available_input 被挤至不可用、摘要几乎每轮触发；显式 `max_tokens`/`max_tokens_to_sample`/`max_completion_tokens`/`model_overrides`（含 per-model `32768`）优先不变，Codex 与无 `max_tokens` 字段 provider（Gemini 原生 `max_output_tokens`）跳过；`_anchor_profile_max_input_tokens` 排除 bool，非正窗口的 clamp/effective 日志统一按实际生效 1 输出。`config_version` 46→47 并同步 Helm 两处版本。对照 develop `0d2cee9b8` 差异 59 代码 + 34 文档全部归属、未登记清零；预算携修正案由 90（56 代码 + 34 文档）修订为 93（59 代码 + 34 文档），previous 分配 56/34。本地验证：513 passed（摘要、release policy、model factory、config contract/reload/version/modules），threads compact integration 5 passed，ruff check/format 通过，`check_documents.py`/`check_doc_hygiene.sh`/`check_config_version.sh`/`check_upstream_patches.py` 通过。 |
| 2026-12-21 | item 47 P0（harness Run 外 knowledge scope + e488） | 新增登记 PATCH-052：`backend/packages/harness/deerflow/subagents/batch_service.py`（新增差异文件）在每个 durable batch item 装配后应用空 `KnowledgeScope` fail-closed（drop `knowledge_search`，其余工具不变），Gateway `app/subagent_batches/service.py` 同步以 A1 `bind_canonical_run_subagent_scope()` 包住 item `_execute_item`；共享修改 `agents/lead_agent/agent.py`（PATCH-010/041/048）将 run metadata `tool_groups` 改为求交后的 `effective_tool_groups`（e488）。对照 develop `ddcd861e0` 差异 60 代码 + 34 文档全部归属、未登记清零；预算携修正案由 93（59 代码 + 34 文档）修订为 94（60 代码 + 34 文档），previous 分配重锚为 59/34。本地验证：`test_subagent_batch_tool_scope.py`（3）与 `test_frozen_agent_inputs.py`（8）先红后绿，聚焦套件 133 passed（rebase 到 ddcd861e0 后复跑）；`check_documents.py` pass；`check_upstream_patches.py --base ddcd861e0 --upstream-baseline 345f08be0` 登记后 pass；GitNexus `detect-changes --scope compare --base-ref ddcd861e0` 完整（8 files / 56 symbols / 0 affected processes / risk low，rebase 后复跑）。 |
| 2026-12-21 | item 17（read-before-write 读状态持久化与 sandbox 缺文件日志降噪） | 新增登记 PATCH-053：`agents/thread_state.py`（`read_marks` 通道 + `merge_read_marks` reducer，按 path 存内容哈希、上限 256 条保留最新）、`agents/middlewares/read_before_write_middleware.py`（`before_model`/`abefore_model` 捕获变更标记进通道，消息 stamp 优先、通道兜底，摘要压缩后门禁不再误判未读）、`community/aio_sandbox/aio_sandbox.py`（缺文件读失败 ERROR→debug，其余错误级别与返回不变）、`subagents/builtins/general_purpose.py` 与 `agents/AGENTS.md`（Read Before Write 工具使用指引与通道清单文档）（5 个新增差异文件，原与上游一致）。对照 rebase 后 develop `8be355d20` 差异 64 代码 + 35 文档全部归属、未登记清零；预算携修正案由 94（60 代码 + 34 文档）修订为 99（64 代码 + 35 文档），previous 分配重锚为 60/34（item 47 已先行合入并占用 PATCH-052，本票顺延为 PATCH-053）。本地验证：焦点 5 测试文件 214 passed（含真实摘要压缩端到端持久化用例）；ruff check/format 通过，`check_documents.py`、`check_upstream_patches.py --base 8be355d20 --upstream-baseline 345f08be0` 通过；backend-standard lane 全绿 27923 passed / 237 skipped（TEST_LANE_DURATION 305s status=0）。SSE values 事件因新 `read_marks` 状态键出现协议漂移，按 `test_replay_golden.py` 自带再生成流程刷新 `tests/fixtures/replay/write_read_file.ultra.events.json` golden（测试侧 fixture，非 harness 差异、不占预算）；首轮 lane 中 22 例 web_fetch 用例因沙箱 npm 缓存只读（EROFS，Readability.js 无法引导）失败、1 例因 ripgrep 缺失失败，均以可写 npm 缓存与 rg 入 PATH 复跑通过，与本补丁无关。GitNexus 本工作区不可用（无索引，npm 引导受只读文件系统阻断），以源码调用检索与聚焦测试替代（新符号调用方均收敛于本补丁文件内）。 |
| 2026-12-22 | Wave 0-C item 70（PATCH-001 外移退役） | 退役 PATCH-001：RAGFlow 写/管理端点（`upload_document`/`create_dataset`/`parse_document`/`get_document_status`/`delete_document`/`list_dataset_documents` 与 `_request` multipart 分支）外移至 `backend/app/agentplatform/knowledge/ragflow_admin_client.py`（app 层，不属上游修改）；`community/ragflow/client.py` 回归上游纯只读 client，对基线 `345f08be0` 零差异，从结构化注册表移除；预算携修正案由 69（65 代码 + 4 文档）修订为 68（64 代码 + 4 文档），previous 分配重锚为基线台账 65/4（rebase 到 3530ed7bb 后重算；原基线 50765fe40 的 101→100 与 60/34 分配已被 Wave 0-A/0-B/0-F 治理重锚取代）。调用点同步：`app/agentplatform/knowledge/ragflow.py` provider 类型与新增 `configured_admin_client()` 装配缝、gate4/7/8 活体验收测试；单测迁移至 `tests/unit/knowledge/test_ragflow_admin_client.py`（补 multipart 上传与 harness 只读边界回归）。验证：焦点 pytest 28 passed（client+admin）、`tests/unit/knowledge` + 受影响 gateway 知识测试 408 passed / 3 skipped（live 缺凭据跳过）、boundary+治理脚本 17 passed；ruff check/format 通过；`check_upstream_patches.py --base 3530ed7bb --upstream-baseline 345f08be0` pass（68/68，64 代码 + 4 文档）；`check_documents.py` 0 findings；`test_inventory.py` pass（新测试归 backend-standard）。GitNexus 本工作区不可用（无索引，npx 引导受只读文件系统阻断），以源码调用检索替代：写/管理外移方法的唯一生产调用方为 `app/agentplatform/knowledge/ragflow.py`。更正（PR #233 审查，见下一行）：原"tools.py 仅用上游读方法"表述不成立——PATCH-022 `_retrieve_dataset_groups` 经 `document_ids_by_dataset` 向 `client.retrieve` 传 `document_ids`，该参数随整文件回归基线被连带删除，已在下一行修复。 |
| 2026-12-22 | PR #233 审查修复（Wave 0-C item 70 复审 CHANGES_REQUESTED：高 1 / 低 2） | [高-1] 修复 `retrieve(document_ids=...)` 兼容回归：新增 `agentplatform_extension/knowledge/ragflow_compat.py`（`RAGFlowDocumentScopedClient` override `retrieve` 保留 `document_ids: list[str] | None = None` 并写入请求体，`build_document_scoped_client` 镜像 harness `tools._build_client` 接线）；`runtime_adapter._search_legacy_ragflow` 改用该 compat client；app `RAGFlowAdminClient` 基类由 harness client 换为 compat client（`retrieve` 单一实现共享），`ragflow.py` 新增 `build_admin_client_from_settings()` 装配 helper；`retrieval_test._ragflow_search` 改用 app 侧 client（evaluation 默认 `_ragflow_search` 随之修复）。harness `community/ragflow/client.py` 维持对 `345f08be0` 零差异（复测 diff 为空），无新增 harness 文件、预算不变（68 = 64 代码 + 4 文档）。回归测试改走真实 client + MockTransport（不再被 `**kwargs` 假 client 掩盖）：`test_ragflow_document_scope_compat.py` 6 条（compat 请求体、`_retrieve_dataset_groups` 真实链、`_search_legacy_ragflow` 带/不带 document_ids 端到端）、`test_retrieval_tests.py` 增 2 条（`_ragflow_search` 与 `execute()` 默认 search 走真实 `RAGFlowAdminClient` 断言请求体含 document_ids）、`test_ragflow_admin_client.py` 增 retrieve 契约断言（harness 无 document_ids 参数、app/compat 侧保留）与 multipart 错误归一化 5 条（超时/连接/HTTP 错误体/HTTP JSON code/非法 JSON，[低-1]）、`test_knowledge_ragflow.py` 增 `configured_admin_client` 3 条（缺失返回 None、字段接线、api_key 缺失，[低-2]）；gate4/7/8 live 测试恢复 `_settings_or_error()` 错误详情断言（[低-2]）。验证：焦点 49 passed，`tests/unit/knowledge` + extension boundary + 受影响 gateway 知识测试 450 passed / 3 skipped，retrieval 套件 26 passed；ruff check/format 通过；`check_upstream_patches.py --base 3530ed7bb --upstream-baseline 345f08be0` 与 `check_documents.py` 结果见 PR（rebase 到 3530ed7bb 时台账按双方意图并集解决冲突，预算经 check_upstream_patches.py 复算）。 |
| 2026-12-21 | item 17 评审修复（PR #218 复审，2 中 + 5 低） | PATCH-053 扩展登记（2 个新增差异文件）：`runtime/context_compaction.py`——手动 `/compact` 经从中间件抽出的共享 helper `collect_read_marks` 收集压缩前读标记并随压缩写回（走 `merge_read_marks` reducer），手动压缩后门禁不再误判未读；`subagents/builtins/bash_agent.py`——Read Before Write 指引条目与 `general_purpose.py` 口径对齐。同时收窄 `aio_sandbox._is_missing_file_error`（仅 FileNotFoundError/errno.ENOENT/body 含缺文件提示的 404 降级 debug，其余 404 与 PermissionError 保持 ERROR，真实错误不再静默）、`extensions/ordering.py` 登记 ReadBeforeWrite(outer)/DeerFlowSummarization(inner) 排序不变量（PATCH-033 文件面）、middleware release policy 测试补声明、`development-reference.md` 与 `summarization.md` 文档同步。对照 rebase 后 develop `8be355d20` 差异 66 代码 + 35 文档全部归属、未登记清零；预算携修正案由 99（64 代码 + 35 文档）修订为 101（66 代码 + 35 文档），previous 分配重锚为 60/34（item 47 已先行合入并占用 PATCH-052，本票顺延为 PATCH-053）。本地验证：聚焦 9 测试文件 302 passed in 13.27s（含手动压缩标记携带、真实变更图门禁放行、errno/404 边界、bash prompt 锚点、ordering 约束声明）；ruff check/format 通过，`check_documents.py`、`check_upstream_patches.py --base 8be355d20 --upstream-baseline 345f08be0` 与 `test_inventory.py` 通过。replay golden `write_read_file.ultra.events.json` 的漂移除新 `read_marks` 状态键外还含 `end` 前一个额外 `values` 事件帧（capture-batch 更新帧，增量协议演进，已确认接受并随 item 17 提交刷新），本轮复跑 golden 稳定、无需再生成。本轮按 dispatch 指示跳过完整测试 lane（聚焦已绿、本机内存压力大概率杀 lane），全量由 CI 重跑。 |
| 2026-12-22 | Wave 0-A 治理瘦身（item 67，Decision 2：upstream-sync-assessment 报告 §3.1/§3.4，owner 2026-12-22 批准；合并 develop `5829dd520`，其已含 item 47 P0 的 PATCH-052 与 item 17 的 PATCH-053） | 退役 PATCH-035/042/043、归档 PATCH-006、新登记 PATCH-054（原拟编号 052，因 develop 已占用 052/053 顺延）：① 20 个 harness CLAUDE.md 镜像整体删除（PATCH-035 注册行移除），`scripts/sync_agent_guidance.py` 豁免 `backend/packages/harness/` 镜像同步，8 对非 harness 镜像保留；② 12 个 harness AGENTS.md 恢复上游 v2.1.0 原文（#85 测试路径重指回退，PATCH-042 注册行移除）；混合文件 `agents/middlewares/AGENTS.md` 部分回退——仅保留 PATCH-050 `llm_response_timing` 与 PATCH-053 `read_marks` 文档行，残余两行差异登记为 PATCH-054（document-policy 指纹与 baseline_delta 同变更刷新）；③ `skills/slash.py`、`subagents/acceptance_checks.py` docstring 重指回退（前者仅余 PATCH-048 代码差异，PATCH-043 注册行移除）；④ PATCH-006 注册行保留 closed（`persistence/bootstrap.py`/`env.py` 残余 unified-chain 差异仍需归属），台账行 lifecycle 单元格追加归档注记。对照 develop `5829dd520` 差异 65 代码 + 3 文档（agents/AGENTS.md 归 PATCH-053、agents/middlewares/AGENTS.md 归 PATCH-054、config/AGENTS.md 归 PATCH-003）全部归属、未登记清零；预算携修正案由 101（66 代码 + 35 文档）修订为 68（65 代码 + 3 文档），previous 分配重锚为基线台账 66/35。本地验证：`check_documents.py` 0 findings、`sync_agent_guidance.py --check` 8 对、`check_agent_guidance.py` 通过、`check_upstream_patches.py --base 5829dd520 --head HEAD --upstream-baseline 345f08be0` 通过。GitNexus 本工作区不可用（无索引），以源码比对替代。 |
| 2026-12-22 | Wave 0-B（item 69，上游同步评估报告 §3.2 PATCH-045 外移归零，主人 Decision 6；rebase 到 develop `0c4469695`，即叠加在 Wave 0-A 退役 PATCH-035/042/043 并把预算重锚为 68 的基线之上） | PATCH-045 退役：`models/dify_app_provider.py` 迁出 harness 至 `backend/app/agentplatform/models/dify_app_provider.py`（类名 `DifyAppChatModel` 与协议不变，仍经模型工厂 `use:` 反射缝挂载，`use:` 路径改为 `app.agentplatform.models.dify_app_provider:DifyAppChatModel`；同步更新 `config.example.yaml` 注释示例、`backend/docs/CONFIGURATION.md`、`docs/manual/dify-app-model-enablement.md`，测试由 `tests/unit/models/` 移至 `tests/unit/agentplatform/` 并新增 2 条外移合同用例）。结构化注册表移除 PATCH-045 条目与详情节，预算携修正案由 68（65 代码 + 3 文档）修订为 67（64 代码 + 3 文档），previous 分配重锚为基线台账 65/3（本 PR 原基线 e9d390be6 的 60/34 分配已被 Wave 0-A 的 65/3 重锚取代）；改动仅涉 `backend/app/` 与测试/文档，不构成上游修改（本台账首段）。本地验证：聚焦套件 rebase 后复跑 193 passed（迁移后 provider 20 条用例 + factory/config-reload/intranet 契约/harness-boundary；rebase 前原始运行 199 passed）；TDD 先红（`ModuleNotFoundError: app.agentplatform.models`）后绿；ruff check/format 通过；`check_documents.py` pass；`check_upstream_patches.py --base 0c4469695 --upstream-baseline 345f08be0` pass（64 代码 + 3 文档 = 67，与修订预算一致）；`check_config_version.sh` OK（config_version=47 未变，无需 bump）；`test_inventory.py` 已按新路径归属 backend-standard。GitNexus 本工作区不可用（无索引），以源码调用检索与聚焦测试替代。 |
| 2026-12-22 | Wave 0-F（item 60 离线技能过滤统一 + `/` 技能调用修复，item 68） | 新增登记 PATCH-055：`skills/storage/skill_storage.py`（新增差异文件，原为上游 stock）与 `skills/AGENTS.md` 文档行。统一 `apply_offline_skill_policy` 在离线模式过滤 `requires-internet: true` 技能，并在 legacy storage、prompt/slash 发现、sandbox projection 与 canonical `/api/resources` / frozen-run closure 执行同一门禁；同时让 legacy storage 识别内网扁平 `resources/skills` 布局（直接 `<root>/<name>/SKILL.md` 作为 PUBLIC）。共享修改 PATCH-030（`skills/projection.py`）与 PATCH-048（`agents/lead_agent/prompt.py`、`skill_activation_middleware.py`、`skill_tool_policy_middleware.py`、`skills/slash.py`）；删除 app 层 `EnterpriseSkillStorage`/`EnterpriseUserScopedSkillStorage` 行为孤岛，保留一个版本周期的弃用别名 `EnterpriseSkillStorage`（薄转发默认 storage，存量 `config.yaml` 仍钉旧 `use:` 时升级不再 ImportError）并同步 `config.example.yaml`/`backend/docs/CONFIGURATION.md` 迁移说明；`skills/AGENTS.md` 的 Loading 行补充离线过滤与扁平发现文档（Wave 0-A 恢复上游原文后随本票重新成为文档差异）。对照 rebase 后 develop `dc6d3e437` 差异 65 代码 + 4 文档全部归属、未登记清零；预算携修正案由 67（64 代码 + 3 文档）修订为 69（65 代码 + 4 文档），previous 分配重锚为 64/3（item 47 已先行合入并占用 PATCH-052，item 17 已先行合入并占用 PATCH-053，Wave 0-A 已占用 PATCH-054，本票顺延登记为 PATCH-055）。本地验证：合并 develop 3305b33b1 后聚焦复跑 270 passed（2026-12-22，较合并前 266 多 4 条：develop 侧 read-before-write prompt 新用例 1 条 + 本票旧配置兼容别名回归 3 条）；前端 focused tests 119 passed；`pnpm check`、ruff check/format、`blocking_io` 149 passed（合并后复跑）、`check_documents.py`、`check_upstream_patches.py` 通过。 |
| 2026-12-22 | Wave 0-D item 71（PATCH-004/023 退役：企业配置外移控制面独立 loader） | 按主人决策 6 将 `WorkflowRuntimeConfig`（含 `RunSkillViewsConfig`）与 `KnowledgeConfig` 从 harness 迁回 `backend/app/agentplatform/config/enterprise_config.py` 独立 loader：loader 复用 harness 上游工具 `resolve_config_path`/`resolve_env_variables`/`get_config_signature` 读取 `config.yaml` 的 `knowledge`/`workflow_runtime`/`run_skill_views` 段，默认值、`ge` 边界、`$ENV_VAR` 解析、null 段回退与基于签名的热重载均与原 `AppConfig` 语义一致；调用点全部切换——workflow-worker `entrypoint`/`run_session`（lease/heartbeat/max_attempts、事件上限、节点超时、并发）、Gateway resources 路由上传/启动限制、run-skill-view GC 默认 getter（`run_skill_view_gc_loop`/`load_run_skill_view_gc_settings`/`deps`/`threads`/gateway `app.py`）、knowledge `config_value`（`eval_gate`/`reconciliation`）、`zeroing_run_tool` 并发缝、`scripts/run_fault_zeroing_acceptance.py` 验收脚本（PR #234 审查 M1 补迁）。`config/app_config.py` 恢复上游 v2.1.0 基线（移除三个字段与 `KnowledgeConfig`/`RunSkillViewsConfig` 两类），`config/workflow_runtime_config.py` 删除，两文件退出差异集；PATCH-004 与 PATCH-023 随之退役：台账行标记 closed、结构化注册表登记行移除，**rebase-resync（2026-12-22）**：已 rebase 到最新 develop `ba683c2f9`（含 #230 Wave 0-F、#231 Wave 0-B、#232 Wave 0-A、#233 Wave 0-C 及 PR #233 审查修复），台账取并集：本行预算按新基线重算——携修正案由 68（64 代码 + 4 文档）修订为 66（62 代码 + 4 文档），previous 分配重锚为 base `ba683c2f9` 的 64/4；PATCH-001/035/042/043/045 退役、PATCH-006 归档与 PATCH-054/055 登记等 Wave 0-A/B/C/F 治理结果全部保留；原行相对 base `17109c726` 所记 101→99（66/35→64/35）已被 Wave 0 治理重锚取代。**PR #234 审查修复随本行一并落地**：`scripts/run_fault_zeroing_acceptance.py` 验收脚本漏改（中-1：合并后读取 `config.workflow_runtime.*` 确定性 AttributeError）已切换至 `get_workflow_runtime_config()` 并在 head 树实跑验证；`backend/docs/CONFIGURATION.md` 过期的 `get_app_config()` 加载器指称改为 enterprise loader（低-1）；fault-zeroing 集成验证计数由 25 更正为实收集 22（低-2）；`settings_from_app_config` 更名 `settings_from_enterprise_config`（低-3）。本地验证：新增 `tests/unit/agentplatform/test_enterprise_config.py` 26 条（默认值/边界/段解析/null 段/环境变量/热重载/显式路径/harness 清洁守卫/GC 默认 getter）；聚焦套件（knowledge 对账/发布、workflows、resources、gateway kernel entry、view cleanup、knowledge freeze、zeroing run tools、GC 单测与 blocking-io）及 fault-zeroing worker/entry 等价集成 22 条全绿；ruff、`check_documents.py`、`check_upstream_patches.py --base ba683c2f9 --upstream-baseline 345f08be0` 通过；head 树实跑 `scripts/run_fault_zeroing_acceptance.py` 确认配置路径不再 AttributeError。GitNexus 本工作区不可用（无索引），以源码调用检索与聚焦测试替代。 |
| 2026-12-22 | Wave 0-E item 72（PATCH-037 退役，主人决策 6：离线依赖声明外移出 harness） | 退役 PATCH-037：`backend/packages/harness/pyproject.toml` 恢复上游 v2.1.0 零差异（blob `099a1e0d4` 级核对一致；移除 `python-docx>=1.1.2`（引入提交 `7ae6b5907`）与 `pymupdf4llm>=0.0.17,<2`（引入提交 `44498da80`）两行本地声明）；两依赖移至宿主 `backend/pyproject.toml` 主依赖——app 层 `agentplatform/utils/docx_rich` 与 `file_conversion` auto 模式直接 import 二者，离线镜像仍携带首选 PDF→Markdown 转换器、hermetic 测试走真实路径；harness 侧为惰性守卫 import，缺失时静默回退 MarkItDown，独立安装不受影响。dev 组 `python-docx` 钉住声明随迁主依赖后删除（原注释"不进入生产安装"前提已反转）；上游 `pymupdf` extra 不受影响。PATCH-037 原不进结构化注册表、不占文件预算，无预算变化（最新 develop 基线为 66 = 62 代码 + 4 文档，本 PR 维持 66/66）。本地验证：治理测试 `backend/tests/unit/scripts/test_upstream_governance.py` 新断言先红后绿、全文件 17 passed（含 2026-12-23 审查新增的上游零差异 blob 门禁）；`check_upstream_patches.py --base f1b6f8332 --upstream-baseline 345f08be0` pass（66/66 预算、0 errors）；`uv lock` 命令重生成锁文件并随本 PR 落地；`check_documents.py` 0 findings。审查修复说明（2026-12-23，PR #235 双轴审查）：（高-1）`backend/uv.lock` 经 `uv lock` 命令重生成（仓库固定 uv 0.11.1，未手改锁文件）并纳入本 PR，本行原「锁文件同步」表述自此与 diff 一致；锁 diff 仅为归属迁移（python-docx 1.2.0 / pymupdf4llm 1.27.2.3 锁定版本不变），另有两处重解析副作用——boxlite 0.9.7→0.17.3（约束 `>=0.9.7` 内；0.9.7 无 cp314 轮子且为纯轮子包，uv 0.11.1/0.13.14 重解析均无法保留）、audioop-lts/standard-chunk 仅新增 `python_full_version >= '3.13'` 标记（该两包仅 3.13+ 需要，标记更精确，无版本变化）；（中-1）治理测试新增 `test_harness_pyproject_is_byte_identical_to_upstream_baseline`（harness pyproject blob 对照上游基线 `099a1e0d4` + pymupdf extra 断言），红绿两态已验证；（低-1）PATCH-037 移除条件补注决策 6 机制（见本节）；（低-2）PR 描述 import 枚举更正为与代码一致。rebase 说明：已 rebase 到 develop `f1b6f8332`（已含 #230/#231/#232/#233/#234），台账巡检行冲突按双方意图并集解决（保留 Wave 0-D 行并追加本行），预算经 check_upstream_patches.py 复算为 66/66。 |
| 2026-12-23 | Wave 3-b（merge v2.2.0；router/channels/config 收敛 + 票 59/61 复评） | 非 harness 批次（gateway routers 8 件、channels 7 件、config/helm/upgrade 脚本），不新增/删除 harness 文件，`upstream_baseline` pin `345f08be...` 与 `file_budget` 66 未动。票 61 五项复评：上游 v2.2.0 已等价修复 03-H1/H2（`telegram.py`/`dingtalk.py` `is_running` 线程存活 + 异常清 `_running`）、03-M3（`feishu.py` `_request_ws_shutdown`/`_shutdown_ws` 清 `_auto_reconnect` → `_disconnect` → 停 SDK 循环并 join；本地 `_stopped` 旧实例屏蔽保留）、03-M5（`discord.py` `_publish_reserved` handoff + `_commit_reserved_inbound_with_identity` + `/connect` 主循环绑定 + `_run_on_discord_loop` 回复）、03-M6（`manager.py` `INBOUND_FILE_READERS` 白名单注册表）；残差 03-M4 Slack：上游 `_connect_socket_mode` 记日志但不清 `_running`，保留本地 `_connect_future` done callback/失败清 `_running` 并与上游 close-task 生命周期并集（`channel._connect_future` 断言维持）。票 59 memory proxy 路径穿越修复属前端 `frontend/src/app/api/memory/[...path]/route.ts`（本批未动，留 Wave 4）；backend `routers/memory.py` 无文件代理路径。详见 `CONFLICT_LEDGER.md` §14。 |
| 2026-12-23 | Wave 4-a（merge v2.2.0；frontend 基础设施/App/Core/Content 收敛 + 票 59 复评） | 非 harness 批次（frontend 基础设施 4 件、`pnpm-lock.yaml` pnpm 重生成、app 8 件、core 21 件含 i18n 三件套、content 35 件），不新增/删除 harness 文件，`upstream_baseline` pin `345f08be...` 与 `file_budget` 66 未动。**票 59 memory proxy 路径穿越修复（`frontend/src/app/api/memory/[...path]/route.ts`）完整保留**：段白名单 `isSafeMemoryPathSegment`（拒绝空/`.`/`..`/`/ \ % ? #`）、逐段 `encodeURIComponent` 重编码、构造后 `pathname.startsWith("/api/memory/")` 断言（否则 404 不代理）、`x-forwarded-*` 伪造头清除与压缩传输头清理全部在位；上游 v2.2.0 仍无该修复（评估报告 §4.4），仅吸收其 `url.search = request.nextUrl.search` 查询透传（路径校验只作用于 pathname，不降低安全性）。`github-stars` 外呼路由继续 drop（前端零命中）。能力中心 `/api/resources` 单权威客户端（agents/skills canonical API）与 `users.disabled` 前端语义（account_disabled/user_disabled、AuthProvider/server/fetcher/layout/i18n `auth.errors.account_disabled` + `login.errors.account_disabled`）保留。其余处置与 Gate A 暗冲突核对见 `CONFLICT_LEDGER.md` §15。 |
| 2026-12-23 | Wave 4-b（merge v2.2.0；frontend components 37 路径收敛 + item 61/60 收口 + 票 59 维持） | 非 harness 批次（`frontend/src/components` 37 未解路径全部 staged、能力中心 `resource-gallery` 5 tab 收口、item 60 离线过滤复核、agent chat 新特性接入 `useThreadPage`/`turn-submit`、Gate A 23 个 AUTO-MERGED components 核对），不新增/删除 harness 文件，`upstream_baseline` pin `345f08be...` 与 `file_budget` 66 未动。**票 59 memory proxy 路径穿越修复维持**（本批未改该路由）。**item 61（Decision 4 A）**：移除 skills/connectors 双挂载（`SkillGallery`/`PluginGallery` 不再叠挂），`agents`/`skills` 唯一走 canonical `/api/resources` `SkillList` + admin `SkillDiagnostics`，`connectors`/`plugins`/`extensions` 分 tab；`capabilities?tab=` 透传重定向；`plugin-adapters` Lark 导入本地去重后的 `integrations-settings-page`。**item 60（Decision 5 A）复核**：后端 `is_skill_blocked_offline`/`apply_offline_skill_policy` 单一策略点已覆盖 canonical `/api/resources` 列表/详情/alias/run 准备/运行时选择与旧 `/api/skills`/harness；前端无第二处过滤/禁用语义，`requires_internet` 仅类型/映射；残余缺口记录 `CONFLICT_LEDGER.md` §16.3（Wave 5）。静态核对：`frontend/src` 冲突标记 0、components 未解 0、TS 解析 723 文件 0 语法错误、import/export/依赖解析 0 缺失；`pnpm check`/测试因依赖未安装（离线 tarball 缺失）未运行。详见 `CONFLICT_LEDGER.md` §16。 |
| 2026-12-23 | Wave 4-d（merge v2.2.0；backend test infra + Decision 3 归位） | 非 harness 语义批次（test infra/测试布局/测试冲突），不改 harness 补丁实现与注册表；`upstream_baseline` pin 与 `file_budget` 不动。`backend/pyproject.toml` 并集（2.2.0 + pytest-xdist/pytest-cov/uvloop+quickjs+ruff）；`uv.lock` 用 uv 0.11.1+`UV_CACHE_DIR=/tmp/deer-flow-uv-cache` 重生成并 `uv lock --check` 通过；tests AGENTS/_router_auth_helpers（权限并集保 MODELS_READ/ASSISTANTS_READ）/authz route-permissions contract/blocking_io channel runtime config store/.test_durations 解决。Decision 3（A）：50 moved UU 归位 `backend/tests/test_*.py`，8 DU 恢复 upstream root 并合并本地独有回归，24 unit/skills 保持本地布局三方合并。验证：全 backend/tests py_compile 0 bad；test_inventory --json exit 0（2613 entries, 0 missing）；定向 pytest 222 passed（见 §18）；扩大样本 68 passed/4 failed/2 errors 记录未掩盖；entry-parity 1-3 OK、layer 4 因 worktree 无 uv venv 未出权威 dump（缓存已删）。未解 150→61（backend docs/scripts/.github/docker/skills/resources/根治理其他）。见 `CONFLICT_LEDGER.md` §18 / `test-migration-ledger.md` 2026-12-23 batch。 |
| 2026-12-23 | Wave 4-c（merge v2.2.0；frontend tests 37 路径收敛 + §16.5 适配 + 票 59 回归补强 + entry-parity/Gate A） | 非 harness 批次（`frontend/tests` 37 路径全部落定并 staged、frontend/tests 未解 0；§16.5 测试适配、composer `@`/mention、5-tab 能力中心、三聊天页/useThreadPage、admin `super_admin`、settings/memory/channels、E2E `slash-skill.spec.ts` 重写为 inline `@` mention）；不新增/删除 harness 文件，`upstream_baseline` pin `345f08be...` 与 `file_budget` 66 未动。**票 59 memory proxy 路径穿越回归维持并补强**：`tests/unit/app/api/memory/[...path]/route.test.ts` 原 6 条穿越用例保留 + 新增 `.`/`%2F`/`?`/`#` 拒绝与 query 透传/穿越带 query 拒绝；`route.test.ts` 补 root query 透传；30 用例通过，`isSafeMemoryPathSegment`/prefix 断言未削弱。**依赖/检查**：`pnpm install --frozen-lockfile --ignore-scripts` 成功；`pnpm check` rc=0（ESLint 0 errors/1278 warnings、tsc 0、prettier 全匹配）；Vitest 350 files/12616 passed；Rstest 全量通过；Gate A 26/26 AUTO-MERGED frontend tests 审计通过；entry-parity 等价静态核对路由 lost 0/导航仅 ADR-0007 允许项/i18n lost 0/API 7 families 静态命中（权威 dump 待 4-d 解 `backend/pyproject.toml`）；Mock E2E 待 Chromium 1234 安装复验。剩余唯一未解路径 187→150。详见 `CONFLICT_LEDGER.md` §17。 |
| 2026-12-24 | Wave 5-a（merge v2.2.0；61 路径冲突收敛） | 非 harness 批次（backend docs/scripts/.github/docker/skills/resources/根治理 61 UU 全部解决并 staged：部署链 `deploy.sh`/compose/nginx、8 workflows、backend docs 16 件与 `API.md` MCP→Skills 区结构重建、root `AGENTS.md` 重解与 README 家族/CHANGELOG×2/`CONTRIBUTING.md` 文档并集），不新增/删除 harness 文件，`upstream_baseline` pin `345f08be...` 与 `file_budget` 66 未动（重钉 `58fc5bd5` 与预算重算留待 Wave 5-b）。验证：剩余未解 0、全仓冲突标记 0、`git diff --check` rc=0、改动 .py 1856 件/`.sh` 18 件语法全过、真 YAML 全过（Helm 模板 raw 解析失败属预期）、`docker compose config` rc=0（设 DEER_FLOW_* env）、deploy 套件 310 passed / 2 skipped、nginx 套件 106 passed / 2 skipped（详见 `CONFLICT_LEDGER.md` §19.2/§19.5/§19.21）。详见 `CONFLICT_LEDGER.md` §19。 |
| 2026-12-24 | Wave 5-b（merge v2.2.0；全量 Gate A/B 审计 + 台账重钉 + 文档门禁收敛） | harness 基线重钉批：`upstream_baseline` 345f08be→58fc5bd5（v2.2.0）重钉，`file_budget` 66→63（59 代码 + 4 文档，`git diff --name-only --no-renames 58fc5bd5 -- backend/packages/harness/deerflow/` 实测），`budget_basis.previous_code_files` 64→62（base bf29c3be9 分配 62/4）；PATCH-056 登记（Wave 1-b migration rejoin 对 `persistence/migrations/versions/20261223_rejoin_upstream_v220.py` + `persistence/migrations/AGENTS.md`）；PATCH-048/055 stale 路径清理；21 条 current_verification 写入（18 flagged + 048/055 + 056；证据 dev-log/wave5b-audit/evidence/）。`check_upstream_patches.py --base bf29c3be99057d3b55d177b413bcae6c5c4aa699 --upstream-baseline 58fc5bd5b8e6ea46538e9481ba06ca2a46e14e2a` PASS（63/63，0 errors）。合并损伤测试修复 2 件：`test_tool_error_handling_middleware.py` 补缺失导入（43 passed）；`test_ragflow_tools.py` 措辞对齐 §51 endpoint masking（80 passed）。文档门禁 `check_documents.py` 133→0：上游新增 .md 83 件 supplements 登记 + 6 件 exclusions 登记（README_ko/pt、benchmark README×4），protected fingerprints 25 件刷新，baseline_delta 5 条重锚，guidance.bytes 更新，broken-anchor 13 件修复（恢复 `backend/docs/CONFIGURATION.md` 合并中丢失的上游 `## Security Notes` 节（DooD + CLI Credential Mounts，h7 先例逐字收录）；`docs/agents/routes/chat.md` 锚点随 `STREAMING.md` 标题更名跟进）；`sync_agent_guidance.py --check` pass（21 pairs）。 |
| 2026-12-24 | PR #236（PATCH-057 登记） | 补登记 `backend/packages/harness/deerflow/skills/tool_policy.py` 为 PATCH-057（恢复冻结技能 eager `allowed-tools` 过滤，非 frozen 与 workflow 节点不受影响）；预算由 63（59 代码 + 4 文档）修订为 64（60 代码 + 4 文档），previous 分配维持 Wave 5-b 重锚 62/4；验证：35 passed in 6.56s（`test_tool_entry_parity.py`、`test_skill_policy_deferred_discovery.py`、`test_lead_agent_skills.py`）。 |
| 2026-12-26 | F7（台账修复、extension-api 纳入监管与丢失测试恢复） | STD-M1 修复 11 条失效 `current_verification.command`（10 条迁移测试路径 + PATCH-054 基线 SHA `345f08be`→`58fc5bd5`）、重跑并刷新 PATCH-033/034/039/054/050/017/047 证据、清理 PATCH-048/055 正文已删 `skill_tool_policy_middleware.py` 活跃引用、修正 `budget_basis.amendment` 中 `persistence/migrations/AGENTS.md` 归属为 PATCH-056 并补记本表 PR #236/PATCH-057 行；STD-L1 将 `backend/packages/extension-api/` 纳入 `scripts/check_upstream_patches.py` 监管并新增登记 PATCH-058（`__init__.py`、`contracts.py`），预算由 64（60 代码 + 4 文档）修订为 66（62 代码 + 4 文档），previous 分配重锚 60/4；STD-L7 为 `sandbox/tools.py` 6 处静默 `except Exception: pass` 补 `logger.warning`；STD-M6 从 `fbd01dd59` 恢复 `test_token_usage_middleware.py` 丢失的 33 个本地测试（126 passed）。 |

| 2026-12-29 | PR #247 终审（item 97，7 个 medium 修复） | 非 harness 批次（前端 settings/skill-list/human-input/turn-submit/input-box 修复），不新增/删除 harness 文件。对照 `58fc5bd5` 的 harness 差异集与注册表逐项核对，全部归属既有 PATCH 行、未登记清零；本行补齐 PR #247 登记的 PATCH-058 缺失巡检记录，并按 #249 已占用同号重编为 PATCH-059（`capabilities/builtin.json`，62/4→63/4 已在 amendment 中留痕）。`previous_code_files` 按 develop 当前状态重锚为 62（origin/develop 分配）；rebase 后 `code_files`/`file_budget` 重算为 63/67（62/4→63/4）。 |
| 2026-12-26 | PR #246（F3 + R2 补修：SPEC-M5 + NEW-STD-M1） | F3 重开 `PATCH-032`（`utils/readability.py`：纯 Python 回退异常保护并无条件在缺失 `readabilipy/javascript/node_modules` 时跳过 `have_node()`，禁止容器运行期 `npm install`；CI `test-lane-shadow.yml` 预装 `readabilipy` JS 依赖以维持 5 项真实 Node 提取测试）与 `PATCH-049`（`loop_detection_middleware.py` 恢复 `{count}/{hard_limit}` 预算与最小收尾文案）；同步刷新实质修改的 6 个已登记补丁文件所属条目（`PATCH-005`/`010`/`020`/`024`/`038`/`041`/`048`/`052`/`055`）的 `current_verification.result`（覆盖 `STD-H4`/`SPEC-H5`/`SPEC-H6`/`SPEC-M6`/`SPEC-L2`/`STD-M10`）。预算数字在本分支维持 `66`（`62 code + 4 doc`，`previous_code_files=60`），rebase 至 origin/develop `f494e7c27`（含 PR #249/#247）后统一上调至 `69`（`65 code + 4 doc`，`previous_code_files=63`）。本地聚焦验证 722 passed（`test_extension_api_contracts.py` 仅 2 项因复用主仓旧 venv `0.2.1` metadata 差异失败，CI `uv sync` 校验 `0.2.9`）。

| 2027-01-01 | M1-seam 封车（Orca item 98：M1-02a/M1-02b/M1-05） | 新增登记 PATCH-068（`config/subagents_config.py` 迁入 `MAX_CONCURRENT_SUBAGENTS = 3`）与 PATCH-069（`subagent_limit_middleware.py` 改从 `config/subagents_config.py` 导入以断环）；`subagents/executor.py` 仅改为从该配置重导出，已归 PATCH-028，不占新槽位。对照 `58fc5bd5` 实测差异由 origin/develop 的 77（73 代码 + 4 文档）增至 79（75 代码 + 4 文档）；预算携修正案由 77（73 代码 + 4 文档）修订为 79（75 代码 + 4 文档），`previous_code_files`/`previous_document_files` 重锚为 origin/develop 基线 73/4。验证：聚焦套件 54 passed，`tests/test_subagent_executor.py` 331 passed，`ruff check tests/test_subagent_executor.py` 通过，`check_documents.py` 通过。 | |
| 2027-01-02 | M1-15 封车（Orca item 98：DeerMem `host_llm` 热重载） | 新增登记 PATCH-072（`agents/memory/backends/deermem/deer_mem.py` 新增 `DeerMem.refresh_llm`）与 PATCH-073（`agents/memory/manager.py` 新增 `MemoryManager.refresh_llm` 默认空实现与基于宿主模型目录签名的 `_refresh_llm_for_reloaded_config` 热重载）；`PATCH-071` 已由 PR #304（`train/m1-sandbox`）占用，编号连续为 071/072/073。对照 `58fc5bd5` 实测差异由 origin/develop（`d523589b4`）的 81（77 代码 + 4 文档）增至 83（79 代码 + 4 文档）；预算携修正案由 81（77 代码 + 4 文档）修订为 83（79 代码 + 4 文档），`previous_code_files`/`previous_document_files` 重锚为 origin/develop 基线 77/4。验证：`tests/unit/memory/test_deermem_llm_hot_reload.py`、`tests/test_deermem_self_contained.py`、`tests/unit/scripts/test_upstream_governance.py` 合计 73 passed in 21.13s，ruff check 通过，`check_documents.py` 与 `check_upstream_patches.py` 通过。 |
| 2027-01-02 | P1-11（合并 `POST /runs/stream` 重复 `threads_meta` 查询与请求级 `aauthorize` 缓存） | 新增登记 PATCH-074（`authz/skill_filter.py` 新增 `RequestScopedAuthzCache` 请求级 `aauthorize` 去重与 `resolve_skill_authorization(cache_decisions=...)` opt-in）；`start_run` 单次准入读经 `_THREAD_METADATA_SETUP_TIMEOUT_SECONDS` 有界（超时/异常回退逐步骤读），透传给 `_validate_scope_thread_binding`/`resolve_project_context`/`_ensure_thread_metadata`，属 `backend/app/` 层不占槽位。对照 `58fc5bd5` 差异由 base `cf7b93366` 的 79（79 代码 + 4 文档）增至 80（80 代码 + 4 文档）；预算携修正案由 83（79 代码 + 4 文档）修订为 84（80 代码 + 4 文档），`previous_code_files`/`previous_document_files` 重锚为 base `cf7b93366` 基线 79/4。验证：聚焦 113 passed / 8 skipped，`test_pending_cancel_bypasses_thread_metadata_and_logs_failure` 与 `test_thread_metadata_timeout_logs_and_run_still_starts` 2 passed，ruff 通过，`check_upstream_patches.py` 通过。 |

### 2026-09-08 巡检逐项结论（2026-10-01 自历史档案迁入，内容保持原文）

| ID | Conclusion | Reassess |
|---|---|---|
| PATCH-002 | keep — the extension (`EvidenceLifecycleContributor`) owns the envelope only in binding/authorization configurations; the harness stamp is the runtime guarantee of a bare envelope for non-participating extensions, pinned by `tests/unit/agentplatform/test_extension_task_lifecycle.py::test_start_and_stop_reach_contributors_in_order`. Removal requires upstream (not the extension) to own bare-envelope seeding | next upstream sync |
| PATCH-003 | keep — doc-only alignment of `config/AGENTS.md` with the upstream `memory_config.py` schema (files otherwise identical); the guidance stays where profile authors read it. Candidate to upstream verbatim, then revert the local line | next upstream sync |
| PATCH-004 | keep (schema clause) — compatibility-import clause verified satisfied (see row); the schema itself remains until upstream provides equivalent durable-workflow limits | next upstream sync |
| PATCH-005 | keep — the extension API ships `MiddlewareContributor`, but the runtime-owned receipt key and the sub-agent citation verdict are not exposed through it, so the receipt→evidence bridge cannot move behind the extension boundary yet | next upstream sync |
| PATCH-007 | keep — no upstream Code Evidence contract exists | next upstream sync |
| PATCH-008 | keep — no upstream scanner contract matching the fixed command/finding shape | next upstream sync |
| PATCH-009 | keep — removal condition (upstream/extension persistence contract for Workflow V2 tables and Run Evidence) still unmet; full DB execution verified 2026-09-08 (see row) | upstream contract, or the Workflow ExecutionTarget milestone (M10) |
| PATCH-010 | keep — upstream offers post-assembly observers only; no pre-assembly frozen-input seam | next upstream sync |
| PATCH-011 | keep — upstream SQLite connect hook assumes a sync driver | next upstream sync |
| PATCH-012 | keep — upstream projection config cannot express run-scoped frozen skill closures | next upstream sync |
| PATCH-013 | keep — upstream admission mints its own run id unconditionally | next upstream sync |
| PATCH-014 | keep — guards are permanent no-ops on fresh databases; removal is hygiene only | once no deployed database predates `20260908_unify_migration_chains` (M0 rollout complete) |
| PATCH-015 | keep — registration of the ticket-01 unified-entry machinery the inspection found unlisted; the machinery itself is verified and load-bearing for every deployed pre-merge database | next upstream sync |

### 2026-10-01 全量对账（票 01）

`git diff 0f7d8709d3bbf0be26460b6277fbad9329302243 --name-only -- backend/packages/harness/deerflow`
实测 44 个文件（36 修改 + 8 新增），逐个归属如下（路径省略
`backend/packages/harness/deerflow/` 前缀；带 `*` 的文件承载两个登记项的改动）：

| 登记项 | 文件（44） |
| --- | --- |
| PATCH-001 | `community/ragflow/client.py` |
| PATCH-002 | `extensions/notify.py` |
| PATCH-003 | `config/AGENTS.md` |
| PATCH-004 | `config/workflow_runtime_config.py`、`config/app_config.py*` |
| PATCH-005 | `agents/middlewares/tool_receipt_middleware.py`、`tools/builtins/task_tool.py` |
| PATCH-006 | `persistence/bootstrap.py`（含 legacy 表 `create_all` 块，与 PATCH-031 配套）、`persistence/migrations/env.py` |
| PATCH-007 | `uploads/code_evidence.py` |
| PATCH-008 | `uploads/code_analysis.py` |
| PATCH-009 | `persistence/models/workflow_v2.py` |
| PATCH-010 | `agents/lead_agent/agent.py`、`agents/lead_agent/prompt.py` |
| PATCH-011 | `persistence/engine.py` |
| PATCH-012 | `sandbox/local/local_sandbox_provider.py` |
| PATCH-013 | `runtime/runs/manager.py*` |
| PATCH-014 | `persistence/migrations/versions/0001_baseline.py` |
| PATCH-015 | `persistence/migrations/_chain_meta.py`、`persistence/migrations/alembic.ini`、`persistence/migrations/versions/20260908_unify_migration_chains.py` |
| PATCH-016 | `sandbox/local/local_sandbox.py` |
| PATCH-017 | `sandbox/tools.py` |
| PATCH-018 | `sandbox/encoding.py` |
| PATCH-019 | `sandbox/search.py` |
| PATCH-020 | `agents/middlewares/tool_error_handling_middleware.py` |
| PATCH-021 | `community/aio_sandbox/aio_sandbox_provider.py` |
| PATCH-022 | `community/ragflow/tools.py` |
| PATCH-023 | `config/app_config.py*`（`KnowledgeConfig`；其余差异属 PATCH-004） |
| PATCH-024 | `extensions/__init__.py`、`extensions/registry.py` |
| PATCH-025 | `models/openai_codex_provider.py` |
| PATCH-026 | `runtime/journal.py` |
| PATCH-027 | `runtime/runs/worker.py`、`runtime/runs/manager.py*`（`persist_current_record`；其余差异属 PATCH-013） |
| PATCH-028 | `subagents/executor.py` |
| PATCH-029 | `subagents/registry.py` |
| PATCH-030 | `agents/middlewares/input_sanitization_middleware.py`、`client.py`、`extensions/gateway.py`、`skills/frontmatter.py`、`skills/projection.py`、`skills/storage/user_scoped_skill_storage.py` |
| PATCH-031 | `persistence/models/legacy_tables.py`、`persistence/models/__init__.py` |
| PATCH-032 | `utils/readability.py` |

## 登记项

### PATCH-001（已退役 2026-12-22，Wave 0-C item 70）: RAGFlow 管理端 client 兼容 v0.27+ 批量文档端点

- **退役记录**: 写/管理端点（`upload_document`、`create_dataset`、`parse_document`、
  `get_document_status`、`delete_document`、`list_dataset_documents` 与 `_request` 的
  multipart 分支）整体外移至 `backend/app/agentplatform/knowledge/ragflow_admin_client.py`
  （AgentPlatform 控制面，按台账头部纪律不属上游修改、无需登记）；
  `community/ragflow/client.py` 回归上游纯只读 client，对基线 `345f08be0` 零差异。
  本行已从结构化注册表移除，预算由 69（65 代码 + 4 文档）修订为 68（64 代码 + 4 文档），
  previous 分配重锚为基线台账 65/4（rebase 到 3530ed7bb 后重算）。调用点同步：`app/agentplatform/knowledge/ragflow.py`
  （provider 与新增 `configured_admin_client()` 装配缝）、gate4/7/8 活体验收测试改用
  `configured_admin_client()`；单测迁移至 `tests/unit/knowledge/test_ragflow_admin_client.py`
  （补 multipart 上传与 harness 只读边界回归）。
- **原登记内容（历史存档）**: 修改 `parse_document` 改用批量解析端点
  `POST /datasets/{id}/documents/parse`（body `{"document_ids": [...]}`）；
  `get_document_status` 改经列表端点解析单文档状态（单文档 GET 返回非 JSON）；
  `delete_document` 改为 JSON body `{"ids": [...]}`（旧 query 参数形式被拒绝）；
  新增 `create_dataset`、`list_dataset_documents`（M4 发布/对账所需）。
- **原因**: 真实 RAGFlow v0.27.1 隔离栈验收（M4 票 06）发现单文档 parse 404、
  单文档 GET 非 JSON、DELETE query 形式被拒——既有单元测试的假 client 无法暴露。
- **测试**: `tests/unit/knowledge/test_ragflow_client.py`（批量 parse、列表化状态、JSON body 删除、
  create/list 端点、分页与响应形）；真实 provider 验收脚本全链路通过（dev-log）。
- **Owner**: knowledge 域维护者
- **移除条件**: 上游 RAGFlow 社区 client 提供等价能力（批量 parse/状态/删除/建库）
  并被本仓库采纳时，可整体移除。

### PATCH-002..015（2026-10-01 自 docs/upgrades/deerflow-main-0f7d8709/UPSTREAM_PATCH_LEDGER.md 整体迁入，行内容保持原文）

| ID | Path / symbol | Reason local behavior is required | Upstream alternative considered | Removal trigger | Verification | Status |
|---|---|---|---|---|---|---|
| PATCH-002 | `deerflow/extensions/notify.py` (`notify_task_start/stop`) | Initialize and finalize the shared Run Evidence Envelope at the runtime task lifecycle boundary | Upstream task lifecycle hooks do not own AgentPlatform's cross-cutting evidence envelope | Remove when the AgentPlatform extension owns this lifecycle binding without a harness patch | `tests/unit/agentplatform/test_extension_task_lifecycle.py`, extension API contract tests | runtime evidence maintainers | open — reassessed 2026-10-01 vs v2.1.0: keep (upstream task lifecycle hooks still have no evidence-envelope ownership; local notify.py adds the `RunEvidenceEnvelope` stamping) |
| PATCH-003 | `deerflow/config/AGENTS.md` (memory schema guidance) | Document the merged host-shared/pluggable Memory schema and migration boundary | Upstream documentation does not describe AgentPlatform's legacy profile migration | Remove when equivalent guidance is supplied by the extension/config package | `tests/unit/memory/test_memory_manager_pluggable.py` | memory configuration maintainers | **closed 2026-12-23** — retired by Wave 2-a（merge v2.2.0）：`config/AGENTS.md` 逐字收上游 v2.2.0（零差异）。上游 v2.2.0 原生吸收 host-shared Memory 契约：合并后 `config/memory_config.py` 与 v2.2.0 零差异，其模块 docstring 与 `_LEGACY_DEERMEM_FIELDS` 迁移注释已承载共享字段清单（`enabled`/`mode`/`injection_enabled`/`shutdown_flush_timeout_seconds`/`manager_class`/`backend_config`/`prescreen`/`signal_classification`）、DeerMem 私有字段经 `backend_config` 拆分与 legacy 字段自动迁移边界——等价指引已迁至拥有 schema 的 config 模块（本行移除条件满足）。本地 doc delta（host-shared memory 行、分层测试路径重指）随收上游离开；测试布局归一属 Wave 4。预算不动：该文件对钉住基线 `345f08be` 仍有差异（上游 v2.2.0 自身改写），Wave 5 重锚 `upstream_baseline` 至 `58fc5bd5` 后重算（`file_budget` 维持 66）。历史：reassessed 2026-10-01 vs v2.1.0: keep（当时上游仍为 legacy flat memory schema 行）。 |
| PATCH-004 | `deerflow/config/workflow_runtime_config.py`, `deerflow/config/app_config.py` (`WorkflowRuntimeConfig`) | Move durable workflow admission/lease limits into the DeerFlow-owned configuration schema while preserving AgentPlatform compatibility imports | No upstream workflow-v2 config model covers the AgentPlatform durable workflow limits | Remove compatibility import after all AgentPlatform callers use the DeerFlow symbol directly; retain schema until upstream provides equivalent limits | `tests/unit/workflows/test_v2_runtime_config.py` (3 passed), Ruff check/format | workflow runtime maintainers | **closed 2026-12-22** — retired by Wave 0-D item 71（主人决策 6）：`WorkflowRuntimeConfig`（含 `RunSkillViewsConfig`）迁回 AgentPlatform 自有的 `app/agentplatform/config/enterprise_config.py` 独立 loader，`config/workflow_runtime_config.py` 删除、`config/app_config.py` 恢复上游 v2.1.0 基线，本补丁文件对不再进入差异集，结构化注册表登记行同步移除。历史结论：compatibility-import clause verified satisfied 2026-09-08（零 AgentPlatform 侧兼容导入）；schema clause 2026-10-01 vs v2.1.0 复评 keep（上游无 `workflow_runtime_config.py`/`WorkflowRuntimeConfig`；`subagent_runtime`/`run_ownership` 属不同关切）。 |
| PATCH-005 | `deerflow/agents/middlewares/tool_receipt_middleware.py` (`ToolReceiptMiddleware._stamp_message`), `deerflow/tools/builtins/task_tool.py` (`_record_run_evidence_verification`) | Forward runtime-owned tool receipts and sub-agent verification verdicts into the AgentPlatform Run Evidence Envelope when the optional extension is active | Upstream receipt middleware/task tool have no enterprise Run Evidence sink; message-carried receipts remain unchanged without the extension | Remove once the upstream runtime exposes equivalent callbacks at the bridge's three consumption points: (1) a tool-call identity binding shaped like `bind_tool_call(tool_call_id) -> context manager` on the receipt-contribution hooks contract, consulted by `wrap_tool_call`/`awrap_tool_call`, replacing the harness's last enterprise-internal import (`agentplatform_extension.evidence.bind_tool_call_evidence`); (2) a sub-agent terminal callback carrying the child's retrieval receipts plus delegation identity (`parent_tool_call_id`, `child_task_id`, `child_agent_id`) — today they transit only the runtime-internal `SubagentResult.retrieval_receipts` and never the task ToolMessage kwargs; (3) a post-stamp receipt contribution callback handing the runtime-owned receipt to the registered hooks so `_stamp_message` carries no forwarding code. #64's assembly-time seams (`tool_scopes`/`subagent_middlewares`/`builtin_tools`) do not carry this bridge — its consumers are per-call runtime internals, not assembly seams | `tests/unit/agentplatform/test_tool_receipt_middleware.py`, extension boundary tests (44 combined), receipt projection tests | runtime evidence maintainers | open — reassessed 2026-10-01 vs v2.1.0: keep (upstream `extensions/run_evidence.py` is a read-only projection reader with no receipt/evidence write seam); reassessed 2026-10-13 post #64 (ticket 65): keep — upstream registry still ships no `runtime_evidence` registration or receipt callback (`345f08be0` registers only `middlewares`/`task_lifecycle`/`system_model_observer`/`agent_assembly_observer`/`context_compaction_observer`/`service`/`routers`); the task_tool side already flows exclusively through the registered `RuntimeEvidenceHooks` contract, so the 04-M3 enterprise-internal reverse import has narrowed to the middleware's `bind_tool_call_evidence`; verification refreshed (6 extension-contract focus files, 168 passed) |
| PATCH-006 | `deerflow/persistence/bootstrap.py`, `deerflow/persistence/migrations/env.py` (`deerflow_alembic_version`) | Isolate DeerFlow migration state from AgentPlatform's control-plane Alembic head during dual runtime | A shared `alembic_version` table cannot represent two independent histories | Remove only after a verified single forward-only migration chain replaces both histories | `tests/unit/persistence/test_unified_chain_adoption.py` (8 passed), Ruff | persistence maintainers | **closed 2026-09-08** — chains unified by merge revision `20260908_unify_migration_chains` (single `alembic_version`, `alembic heads` single-head verified); dedicated table bridged and dropped via `_chain_meta.adopt_unified_version_state`; control-plane `alembic.ini`/`env.py` retired; fresh/existing/dual-recorded/control-plane-only/pre-alembic DB shapes verified — reassessed 2026-10-01 vs v2.1.0: closed unchanged (residual `bootstrap.py`/`env.py` diffs are the P015/P031 unified-chain machinery, not a revival of the dedicated-table bridge); archived 2026-12-22 (Wave 0-A, Decision 2)：注册行保留 closed，作为 `persistence/bootstrap.py`/`env.py` 残余 unified-chain 差异的归属（PATCH-015 未列该两文件，禁止改动其他条目）；无复活——见 2026-12-22 巡检行 |
| PATCH-007 | `deerflow/uploads/code_evidence.py` (`package_root`) | Expose only the caller-scoped frozen package path to runtime tools after Code Evidence acceptance moved to AgentPlatform | No upstream Code Evidence contract exists; runtime tools need a neutral path projection | Remove when the runtime provides an equivalent package-root capability through the extension API | `tests/unit/gateway/test_code_evidence_package.py` (13 passed), Ruff | code evidence maintainers | open — reassessed 2026-10-01 vs v2.1.0: keep (upstream `uploads/` ships only `manager.py`; no Code Evidence contract exists) |
| PATCH-008 | `deerflow/uploads/code_analysis.py` (scanner inventory/normalization/report contract) | Keep deterministic, shell-free C analysis available to the DeerFlow built-in tool while removing the product implementation from `ideer` | No upstream scanner implementation provides AgentPlatform's fixed command and finding contract | Remove when the extension/runtime API supplies the same fixed scanner contract | `tests/unit/gateway/test_code_analysis.py` (5 passed), Ruff | code analysis maintainers | open — reassessed 2026-10-01 vs v2.1.0: keep (upstream `uploads/` has no scanner implementation matching the fixed contract) |
| PATCH-009 | `deerflow/persistence/models/workflow_v2.py` | Provide a DeerFlow-owned Workflow V2 model namespace for Gateway/runtime callers while keeping the enterprise table family out of standalone DeerFlow's generic model registry | Upstream runtime has no AgentPlatform Workflow V2 tables or Run Evidence fields | Remove only after Workflow V2 tables and Run Evidence are represented by an upstream/extension persistence contract | Gateway, Worker, Store, RunRecord and resource-governance service now import the DeerFlow namespace; six-table Alembic/ORM contract plus standalone/combined metadata checks passed; duplicate `ideer` Workflow mapping deleted; full DB execution verified on both backends (`tests/integration/workflows/test_v2_db_execution.py`: unified-chain `upgrade head` over an empty SQLite and PostgreSQL database and over a 20260715-shaped legacy database, driving the six-table family through Store/RunRepository and the Gateway canonical-run + Worker lease-takeover path) | workflow persistence maintainers | open — reassessed 2026-10-01 vs v2.1.0: keep (upstream `persistence/models/` has no Workflow V2 namespace, only `run_event.py`); **Wave 2-e merge（2026-12-23，merge v2.2.0）**：本补丁文件 `persistence/models/workflow_v2.py` 不在本批 9 文件范围（未改动、未重新复评）；本批 `runtime/events/store/{db,memory}.py`、`runtime/runs/store/memory.py`、`runtime/journal.py`、`runtime/AGENTS.md` 对钉住基线 `345f08be` 本地差异为零，事件账本/快照隔离/序列水位线（`evidence_receipt`、`_invalidate_evidence`、`RunEventThreadSeqRow` 等）随上游 v2.2.0 全收 — `CONFLICT_LEDGER.md` §12.1/§12.2 |
| PATCH-010 | `deerflow/agents/lead_agent/agent.py` (`FrozenAgentInputs`, `assemble_lead_agent(frozen=...)`, `_intersect_tool_groups`, read-only update_agent withholding, skill tool-policy application), `deerflow/agents/lead_agent/prompt.py` (`soul_override`, `requested_skill_name`) | Canonical resource runs must assemble from the server-frozen UUID/version/hash closure instead of the mutable on-disk agent store, with caller tool-group intersection and read-only semantics; the per-Run frozen carrier cannot be expressed through the process-global agent store or client-injectable configurable keys | Upstream extension API offers assembly observers (post-assembly) but no pre-assembly input override; the agent store is process-global and cannot represent per-Run isolation | Remove when upstream exposes a pre-assembly frozen-input parameter or an equivalent extension seam | `tests/unit/agentplatform/test_frozen_agent_inputs.py` (5 passed, incl. the escaped `<soul>` block regression), `tests/unit/agentplatform/test_runtime_adapter.py` (2 passed), lead-agent model resolution + assembly descriptor + prompt suites (110 passed combined) | agent runtime maintainers | open — reassessed 2026-10-01 vs v2.1.0: keep (upstream `assemble_lead_agent(config, *, app_config)` still has no `frozen=` pre-assembly seam; upstream `prompt.py` has no `soul_override`/`requested_skill_name`) |
| PATCH-011 | `deerflow/persistence/engine.py` (`init_engine` SQLite connect hook) | Upstream executes synchronous `PRAGMA journal_mode=WAL/...` on the DB-API cursor inside SQLAlchemy's connect event; with aiosqlite that adapted connection cannot run sync cursor calls, so the hook is bridged through `dbapi_conn.run_async` to keep WAL/foreign-key/busy-timeout semantics on the async engine | Upstream connect hook assumes a sync driver; no extension point exists for driver-specific connect configuration | Remove when upstream's SQLite connect hook supports async drivers (or upstream adopts the same bridge) | Gateway/persistence suites on the SQLite backend (WAL asserted in integration persistence tests) | persistence maintainers | open — reassessed 2026-10-01 vs v2.1.0: keep (upstream `_enable_sqlite_wal` still drives the DB-API cursor synchronously with no `run_async` bridge) |
| PATCH-012 | `deerflow/sandbox/local/local_sandbox_provider.py` (`RUN_SKILL_VIEW_RESOLVER` hook, `_build_thread_path_mappings` forced-view branch) | Canonical runs key their sandbox on a run-scoped identity and must serve the run's frozen, hash-verified skill closure read-only at `/mnt/skills` — fail-closed when the view is missing — instead of the mutable per-thread projection; the run-snapshot concept does not exist upstream, and the hook keeps the dependency direction (the runtime never imports `app.agentplatform`) | Upstream projection config cannot express per-run frozen closures; the enterprise layer installs the resolver at startup (`app.agentplatform.resources.canonical_sandbox.install_run_skill_view_resolver`) | Remove when upstream exposes an equivalent pre-acquire mapping override or a run-snapshot projection contract | `tests/unit/resources/test_canonical_sandbox.py` (6 passed, incl. fail-closed case) | sandbox maintainers | open — reassessed 2026-10-01 vs v2.1.0: keep (upstream sandbox projection has no run-snapshot concept and no resolver hook; applies to PATCH-021 equally) |
| PATCH-013 | `deerflow/runtime/runs/manager.py` (`create_or_reject(..., run_id=...)`, `_admit_thread_operation(..., run_id=...)`) | Canonical resource runs must admit the Run under the server-frozen run id: `prepare_run` freezes the dependency closure and run-skill view under `canonical_run_id` before `start_run` admits the record, so the Run row, `run_resource_snapshots`, and evidence binding must share one identity. Upstream's admission mints a fresh uuid unconditionally and offers no id override | No upstream extension seam or admission parameter carries a caller-supplied run id | Remove when upstream admission accepts a caller-supplied id (or an equivalent identity-binding hook) | `tests/test_run_repository.py`, `tests/test_run_manager.py` (129 passed); exercised end-to-end by `tests/integration/api/test_shared_resource_run_e2e.py` | runtime maintainers | **closed 2026-12-23** — retired by Wave 2-e（merge v2.2.0，`CONFLICT_LEDGER.md` §12.2）：上游 v2.2.0 `create_or_reject` 与 `_admit_thread_operation` 原生声明 `run_id: str | None = None`（并新增 `evidence_origin`/`evidence_agent_id`/`idempotency_request`/`execution_fence`），body `run_id = run_id or str(uuid.uuid4())` 原样落库，本地 `run_id` 参数三处差异全部被原生参数吸收（合并后 manager 仅余 PATCH-027 `persist_current_record`）；本地未登记 `renewal_timeout` 晚到成功护栏亦被上游新 `_renew_one_lease` 的 `asyncio.wait(timeout=deadline)` + 超期 fence 超集吸收。结构化注册表条目同步移除；`upstream_baseline` pin 与 `file_budget`（66）未动。历史：reassessed 2026-10-01 vs v2.1.0: keep（当时上游 `create_or_reject` 仍无条件生成 uuid；本地 `run_id` 参数存活至本轮） |
| PATCH-014 | `deerflow/persistence/migrations/versions/0001_baseline.py`, `app/agentplatform/persistence/migrations/versions/16147afec43b_add_departments_and_users_ext_tables.py`, `app/agentplatform/persistence/migrations/versions/c4d5e6f7a8b9_add_missing_core_tables.py`, `app/agentplatform/persistence/migrations/versions/f3a2b1c4d5e6_add_disabled_column_and_indexes.py` (inspector-guarded `create_table` / `add_column` / `create_index` blocks) | The unified migration chain (`20260908_unify_migration_chains`) can replay these revisions against databases where the tables already exist via `Base.metadata.create_all` (runtime-only Gateway DBs recorded at the runtime head) or via the other chain (control-plane-only DBs recorded at the control-plane head); `op.create_table` would crash with `table already exists`, and SQLite batch `add_column` on an already-present column builds a contradictory column-order dependency (`CircularDependencyError`) | Restamping such databases below the affected revisions is impossible (single version row) and replaying history is forbidden; guarding mirrors `create_all`'s `checkfirst` semantics | Remove when no deployed database predates `20260908_unify_migration_chains` (the guards are permanent no-ops for fresh databases, so removal is hygiene, not correctness) | `tests/unit/persistence/test_unified_chain_adoption.py`, `tests/integration/persistence/test_migration_schema.py` (unified-chain suites incl. the create_all-current stamp and pre-alembic enterprise pins), fresh/existing/dual-recorded/control-plane-only/pre-alembic SQLite upgrade matrix, Ruff | persistence migration maintainers | open — reassessed 2026-10-01 vs v2.1.0: keep (guards remain permanent no-ops on fresh databases; deployed pre-unification databases still exist) |
| PATCH-015 | `deerflow/persistence/migrations/_chain_meta.py`, `deerflow/persistence/migrations/alembic.ini`, `deerflow/persistence/migrations/versions/20260908_unify_migration_chains.py` (unified-chain entry machinery, registered 2026-09-08 after being found unlisted by the ledger inspection) | One forward-only chain must serve both historical migration trees: the merge revision joins them under a single `alembic_version`; `_chain_meta` is the chain-identity single source and the adoption state machine that restamps legacy databases (dedicated-table, hybrid, create_all-current, pre-alembic shapes); the ini plus `version_locations` pair exposes both version directories to every `command.upgrade`. 2026-10-01 (deer-flow v2.1.0 sync, ticket 06): the second chain divergence — upstream extended the runtime line linearly past the branch point `0018` to `0025_repair_run_change_seq` — is re-joined by the no-op merge revision `versions/20261001_rejoin_upstream_line.py` with `down_revision = ("20260918_knowledge_publish_eval_gate", "0025_repair_run_change_seq")`; `alembic heads` verified single-head (`20261001_rejoin_upstream_line`), no existing database restamped (forward-only discipline) | Upstream keeps two independent trees with no merge revision and no adoption machinery | Remove only when upstream represents both historical chains natively or no deployed database needs the adoption restamp paths; the merge revision itself is permanent chain history | `tests/unit/persistence/test_unified_chain_adoption.py`, `tests/integration/persistence/test_migration_schema.py` (unified-chain suites), fresh/existing/dual-recorded/control-plane-only/pre-alembic SQLite upgrade matrix, dual-backend `tests/integration/workflows/test_v2_db_execution.py` | persistence migration maintainers | open — reassessed 2026-10-01 vs v2.1.0: keep (upstream version line stays linear through `0025_repair_run_change_seq` with no adoption machinery; `20261001_rejoin_upstream_line` is permanent chain history) |

> **Wave 2-d merge（2026-12-23，merge v2.2.0）PATCH-010**: `agents/lead_agent/agent.py` + `prompt.py` 语义合并完成——保留 `FrozenAgentInputs`/`assemble_lead_agent(frozen=...)`/bootstrap 禁用 frozen 校验/`_intersect_tool_groups` 与 effective tool_groups（含 metadata 有效求交）、frozen `update_agent` 扣留、`soul_override`/`requested_skill_name`/`skills_override` 冻结闭包、`render_agent_soul_block` 与 `product_identity`/`role_identity`；吸收上游 v2.2.0 新 API：`RunInteractionPolicy`（`interaction_policy`/`bash_available`/`has_bash_tool`、disabled tools）、`resolve_run_interaction_policy` 与 `scheduler_capability`、`skill_authorization` Layer-1 过滤与 `SkillActivationMiddleware(skill_authorization=...)`、`chat_model` 单次构造与 `subagent_model_name`/`mcp_plugins`、prompt `rendered_prompt` + overlay 尾链。按 Decision 7 选项 A 随上游 #6935 删除 `skill_tool_policy_middleware.py`/`skills/tool_policy.py` 消费：移除 `SkillToolPolicyMiddleware` 接线与 frozen allowed-tools 工具过滤（allowed-tools 降为兼容元数据；冻结工具权限由 Agent/Workflow tool_groups/authz 管控），PATCH-048/055 同步收窄（见各行）。其余见 `docs/upgrades/deerflow-v2.2.0/CONFLICT_LEDGER.md` §11。

### PATCH-016: LocalSandbox.read_file 编码嗅探（GB18030）

- **Wave 2-c merge（2026-12-23，merge v2.2.0）**: `sandbox/local/local_sandbox.py` 以上游 v2.2.0 为基底语义合并——本地 GB18030 严格嗅探（`sniff_decode` → `DecodedText` 标签元数据，标签绝不嵌入文本）与 `grep` 的 `encoding` 透传全保留。**行尾语义改随上游 v2.2.0 新行为**：全量 `read_file` 保留存储行尾（不翻译 CRLF；承接上游 `newline="\n"` 修复，避免 `str_replace` 把 CRLF 文件整体改写为 LF，并让 ReadBeforeWrite 哈希能感知行尾变化），行切片仅按 `\n` 断行、对 CRLF 去 `\r` 后以 `\n` 拼接；本地原经 `universal_newlines` 归一化 CRLF 的副作用移除（本地测试 `tests/unit/sandbox/test_encoding_sniffing.py::test_read_file_preserves_crlf_line_endings` 同批改钉，上游新增 `test_sandbox_line_endings.py` 全绿）。上游无 GB18030 嗅探等价能力，移除条件未满足 → **keep（行尾语义收窄至上游契约）**。验证：`test_sandbox_line_endings.py` 15 + `test_encoding_sniffing.py` 32 = 47 passed（隔离副本，见 CONFLICT_LEDGER §10）；py_compile + ruff check/format 通过。
- **文件**: `backend/packages/harness/deerflow/sandbox/local/local_sandbox.py`
- **修改**: `read_file` 改为整文件字节读取后经 `sniff_decode` 严格解码
  （UTF-8 → UTF-8 BOM → GB18030），返回携带嗅探标签的 `DecodedText`
  （标签只作元数据、绝不嵌入文本，str_replace 读改写往返不变）；行切片与 grep
  共用 universal-newline 行号契约；`grep` 结果透传 `match.encoding`。
- **原因**: fault-zeroing 工具链承诺 GBK 中文源码/日志可读
  （`resources/skills/fault-zeroing/SKILL.md` 与 code-evidence 上下文中间件）；
  此前非 UTF-8 文本要么解码失败、要么被 `errors="replace"` 静默替换成乱码。
  引入提交 `280298ad7`（feat(sandbox): sniff GB18030 encoding in read_file and grep）。
- **测试**: `backend/tests/unit/sandbox/test_encoding_sniffing.py`
  （`test_read_file_carries_gb18030_encoding_label`、`test_read_file_gbk_line_slice`、
  `test_read_file_sliced_read_keeps_line_numbers_aligned`、
  `test_read_file_preserves_trailing_newline_on_full_read` 等）；
  `backend/tests/test_local_sandbox_provider_mounts.py::test_read_file_line_range_reads_file_in_single_pass`。
- **Owner**: fault-zeroing 域维护者
- **移除条件**: 上游 sandbox 读取路径提供等价编码嗅探（UTF-8→GB18030 严格序）
  并被本仓库采纳时。注意：与上游 v2.1.0 的 read_file 变更重叠，合并时须逐 hunk
  比对后再定去留。

### PATCH-017: read_file/grep 工具层渲染编码标记

- **Wave 2-c merge（2026-12-23，merge v2.2.0）**: `sandbox/tools.py` 以上游 v2.2.0 为基底语义合并——本地 GB 标记渲染条款全保留：`_format_grep_results` 在 fallback 解码文件的行组前插入 `[encoding: GB18030]`（按 path 边界去重）、`read_file_tool`/`read_current_file_content` 签发 `with_encoding_prefix`、二进制错误文案含 "UTF-8 and GB18030"。上游 v2.2.0 新 API/行为同步吸收：`read_file` 截断契约（`_truncate_read_file_output` 的 `line_offset`/`joined_lines`/`ends_at_eof`）、`_resolve_local_read_path` 共用、以及 PATCH-047 身份门控的 sync/async `ensure_sandbox_initialized` 合并（`_resolve_runtime_sandbox_identity*`/`_sandbox_matches_runtime_identity`/`allow_unscoped_borrow`/ownerless `get_scoped` 检查）。上游无等价编码标记渲染，移除条件未满足 → **keep**。验证：`test_encoding_sniffing.py` 32 + `test_sandbox_tools_security.py`/`test_read_file_line_range.py` 等 550 项聚焦沙箱测试通过（隔离副本，见 CONFLICT_LEDGER §10）；py_compile + ruff check/format 通过。
- **文件**: `backend/packages/harness/deerflow/sandbox/tools.py`
- **修改**: `read_file` 工具输出在 GB 命中时前置 `[encoding: GB18030]` 标记行
  （`read_current_file_content` 同步处理，保证 ReadBeforeWriteMiddleware
  哈希的字节与读工具所见一致）；`_format_grep_results` 在每个 fallback 解码
  文件的行组前插入标记；二进制错误文案改为"supports UTF-8 and GB18030"。
- **原因**: 同 PATCH-016（同一提交 `280298ad7`）——工具层须向 agent 显式暴露
  非 UTF-8 命中，避免 agent 把 GB 文本当乱码或误改写。
- **测试**: `backend/tests/unit/sandbox/test_encoding_sniffing.py`
  （`test_read_file_tool_prepends_gb18030_marker_for_gbk_file`、
  `test_grep_tool_output_carries_gb18030_group_marker`、
  `test_str_replace_on_gb_file_never_persists_the_marker_line`、
  `test_read_file_tool_illegal_bytes_report_binary_file_error` 等）。
- **Owner**: fault-zeroing 域维护者
- **移除条件**: 上游 read_file/grep 工具层渲染等价编码标记并被采纳时；
  与上游 v2.1.0 变更重叠，合并时逐 hunk 比对。

### PATCH-018: sandbox 编码嗅探共享模块（新增）

- **Wave 2-c merge（2026-12-23，merge v2.2.0）**: `sandbox/encoding.py` 对上游 v2.2.0 无差异（模块零改动）：`sniff_decode`/`DecodedText`/`encoding_label_of`/`with_encoding_prefix` 全部保留并被合并后的 `local_sandbox.py`/`search.py`/`tools.py` 消费。合并后 `read_file`/`grep` 的行号与行尾契约改为跟随上游 v2.2.0 的 `newline="\n"`（按 `\n` 断行、CRLF 去 `\r`、bare `\r` 保留）；本模块导出的 `universal_newlines`/`universal_newline_lines` 仍保留导出但已无生产调用（清理/收窄决策后续批评估）。上游无等价嗅探模块 → **keep**。
- **文件**: `backend/packages/harness/deerflow/sandbox/encoding.py`
- **修改**: 新模块：`sniff_decode`（严格嗅探序 + NUL 字节守卫，拒绝二进制
  落入 GB18030 伪解码）、`DecodedText`（携带标签的 str 子类）、
  `encoding_label_of`、`universal_newlines(_lines)`、`with_encoding_prefix`。
- **原因**: read_file 与 grep 共享同一解码契约与行号契约（`280298ad7`）。
- **测试**: `backend/tests/unit/sandbox/test_encoding_sniffing.py`
  （`test_sniff_decode_pure_ascii_is_utf8_without_label`、
  `test_sniff_decode_gbk_hits_gb18030_fallback`、
  `test_sniff_decode_binary_with_nul_keeps_explicit_error`、
  `test_with_encoding_prefix_adds_marker_line_only_for_gb_hits`、
  `test_encoding_label_of_plain_str_is_none` 等）。
- **Owner**: fault-zeroing 域维护者
- **移除条件**: 上游 sandbox 提供等价 sniff/带标签解码能力并被采纳时。

### PATCH-019: grep 严格解码与编码标注

- **Wave 2-c merge（2026-12-23，merge v2.2.0）**: `sandbox/search.py` 以上游 v2.2.0 为基底语义合并——本地条款保留：整文件 `sniff_decode` 严格解码（替换 `errors="replace"`）、无法解码文件按二进制跳过（NUL 守卫）、`GrepMatch.encoding` 字段与 `find_grep_matches`/`LocalSandbox.grep` 透传。上游 v2.2.0 新行为同步吸收：`_make_literal_matcher`（literal KMP 匹配）、`_GREP_RACE_ERRNOS`/`handle_walk_error`/`handle_search_error`、`relative_prefix`、`stat.S_ISREG` 过滤及仅 regex 应用长行阈值。**行契约改随上游**：grep 按 `\n` 断行并在 CRLF 行去 `\r`（bare `\r` 保留为内容），与合并后 `read_file` 行切片与 `count_file_lines` 一致。上游无严格解码/编码标注等价能力 → **keep**。验证：`test_encoding_sniffing.py`、`test_sandbox_search_contract.py` 等聚焦测试通过（隔离副本，见 CONFLICT_LEDGER §10）；py_compile + ruff 通过。
- **文件**: `backend/packages/harness/deerflow/sandbox/search.py`
- **修改**: `find_grep_matches` 弃用 `errors="replace"`，改为整文件
  `sniff_decode` 严格解码；无法解码的文件按二进制跳过；`GrepMatch` 新增
  `encoding` 字段；行号与 read_file 共用 `universal_newline_lines` 契约。
- **原因**: 同 PATCH-016/018（`280298ad7`）——旧路径对 GB 文本产生静默乱码
  匹配，对混合内容行号与 read_file 切片不对齐。
- **测试**: `backend/tests/unit/sandbox/test_encoding_sniffing.py`
  （`test_find_grep_matches_decodes_gbk_file_and_labels_matches`、
  `test_find_grep_matches_skips_undecodable_file_without_crashing`、
  `test_find_grep_matches_single_file_root_with_illegal_bytes_yields_no_matches`、
  `test_grep_match_encoding_defaults_to_none_for_other_providers` 等）。
- **Owner**: fault-zeroing 域维护者
- **移除条件**: 上游 grep 提供等价严格解码与编码标记并被采纳时。

### PATCH-020: workflow 子代理终止型中间件子集

- **Wave 2-d merge（2026-12-23，merge v2.2.0）**: `tool_error_handling_middleware.py` 导入并集（`Awaitable, Callable, Iterable` + `ContextVar`）；本地 PATCH-020 `_WORKFLOW_SUBAGENT_RUNTIME`/`workflow_subagent_runtime`/`reset_workflow_subagent_runtime` 与 `_filter_workflow_subagent_middlewares` 全保留；吸收上游 v2.2.0 #6935 改写（移除子代理链 `SkillToolPolicyMiddleware` 接线、skill-read metadata 收敛 authz `skill:activate` 决策、`TOOL_META_KEY`/`Iterable` 参数），与 PATCH-048/055 收窄一致。验证：py_compile + ruff 通过；隔离副本验证见 CONFLICT_LEDGER §11.4（导入链见 `tool_error_handling_middleware` 被 executor 电池覆盖）。

- **文件**: `backend/packages/harness/deerflow/agents/middlewares/tool_error_handling_middleware.py`
- **修改**: 新增 `_WORKFLOW_SUBAGENT_RUNTIME` ContextVar
  （`workflow_subagent_runtime` / `reset_workflow_subagent_runtime`）与
  `_filter_workflow_subagent_middlewares`：workflow 子代理组装图时只保留
  input 消毒、工具错误/回执/LLM 错误、ThreadData、Sandbox、SafetyFinish、
  日期上下文等终止型中间件，其余（守卫、durable-context、扩展钩子等
  条件型 after-model 边）被滤除，由显式 max_turns/timeout 兜底。
- **原因**: LangGraph 条件工具路由在完整原生中间件图与 workflow
  ThreadData/Sandbox before-agent 钩子组合下无法终止 workflow 子代理
  （已完结节点会被路由回模型）。引入提交 `ca65c5770`
  （feat(knowledge): complete M4 revision publish and run freeze）。
- **测试**: `backend/tests/test_tool_error_handling_middleware.py::test_workflow_subagent_runtime_avoids_non_terminating_after_model_hooks`。
- **Owner**: workflow 域维护者
- **移除条件**: 上游/workflow 执行器提供终止型子代理中间件组装开关
  （或中间件图可组合终止）并被采纳时。

### PATCH-021: AIO sandbox 挂载 canonical Run 冻结技能视图

- **Wave 2-c merge（2026-12-23，merge v2.2.0）**: `community/aio_sandbox/aio_sandbox_provider.py` 冲突（中断态 8 处标记）已三方语义合并：上游 v2.2.0 新功能全保留（quarantine/reuse policy、`_lark_broker_active(observed_mode=...)`、monotonic idle/lease renewal、`backend.create` 失败回滚、shutdown drain 等）；本地 `RUN_SKILL_VIEW_RESOLVER` 钩子、`supports_canonical_run_skill_view`（仅 LocalContainerBackend）、`_run_skill_view_scope`/`_data_thread_id_for`、`_host_mount_source`、`/mnt/skills` 冻结视图只读挂载与缺失/symlink fail-closed、`_get_extra_mounts` 抑制 user/integration 覆盖、`sandbox_matches_identity`、`is_thread_bound`/`is_run_bound`（T3/T4）与 data_thread_id 的挂载/锁目录/backend.create 映射全保留。上游无 run-snapshot 等价契约 → **keep**。验证：`test_three_way_skills_mount_e2e.py`、`test_sandbox_identity.py`、`test_local_sandbox_provider_mounts.py` 等 550 项聚焦测试通过（隔离副本，见 CONFLICT_LEDGER §10）；py_compile + ruff 通过。
- **文件**: `backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py`
- **修改**: 引入与 PATCH-012 相同的 `RUN_SKILL_VIEW_RESOLVER` 中立钩子；
  `_build_thread_path_mappings` 命中 run 视图时强制只读挂载冻结视图，
  视图缺失即 fail-closed（`Canonical Run Skill view is missing`）。
- **原因**: AIO（容器池）沙箱与本地沙箱必须对 canonical Run 施加同一份
  冻结只读技能闭包；钩子保持依赖方向（harness 不 import `app.agentplatform`）。
  引入提交 `6a79bab11`（fix(sandbox): mount frozen skill aliases in aio runs）。
- **测试**: `backend/tests/unit/sandbox/test_aio_sandbox_provider.py::test_canonical_run_skill_view_mounts_frozen_root`、
  `::test_canonical_run_extra_mounts_do_not_overlay_frozen_skill_root`；
  resolver 安装侧 `backend/tests/unit/resources/test_canonical_sandbox.py`
  （含 fail-closed 用例）。
- **Owner**: canonical-run 域维护者（与 PATCH-012 同域）
- **移除条件**: 与 PATCH-012 相同——上游暴露 pre-acquire 映射覆盖或
  run-snapshot 投影契约并被采纳时，两行同步移除。

### PATCH-022: RAGFlow 检索工具遥测/端点脱敏/文档级检索范围

- **Wave 2-b merge（2026-12-23，merge v2.2.0）**: `community/ragflow/tools.py` 以上游 v2.2.0 为基底语义合并——知识域收窄改由上游原生 `KNOWLEDGE_SCOPE_RUNTIME_KEY`/`canonicalize_knowledge_scope`/`execution_scope` 机制承载（fail-closed：ValidationError 与 disabled mode 均回错误文案）；本地低基数遥测 `_record_retrieval_metric`、§51 连接错误脱敏（端点不回显模型）与 legacy `(embedding_model, dataset_ids)` + `document_ids_by_dataset` 文档级兼容路径保留（唯一生产消费方 `agentplatform_extension/knowledge/runtime_adapter.py::_search_legacy_ragflow`，调用形状已核对一致）。上游 v2.2.0 未提供遥测/脱敏/文档级 legacy 范围等价能力，移除条件未满足 → **keep**。验证：py_compile + ruff check/format 通过；`test_ragflow_document_scope_compat.py`（干净测试）被真树导入链 UU 阻断（conftest autouse 导入 `app/gateway/app.py`/`thread_state.py` 等 UU 模块；`models/factory.py`、`agents/thread_state.py`、`sandbox/search.py` 等仍带 UU 标记），本批未能实跑，记录于 `docs/upgrades/deerflow-v2.2.0/CONFLICT_LEDGER.md` §9。
- **文件**: `backend/packages/harness/deerflow/community/ragflow/tools.py`
- **修改**: `_record_retrieval_metric` 低基数检索遥测
  （operation/result/latency_ms/error_category，不含查询与身份数据）；
  连接错误分支不再向模型回显内部 `base_url`（§51：端点只进 admin 侧告警日志，
  模型只见脱敏错误码与异常类名）；`_retrieve_dataset_groups` 新增
  `document_ids_by_dataset` 文档级检索范围（修订发布按冻结文档集合检索）。
- **原因**: 引入提交 `5d35c6d77`/`094f4d7f0`（knowledge 生命周期与授权检索）、
  `67c991c90`（Gate 1 脱敏验收发现连接错误分支向模型泄露内部 base_url）。
- **测试**: `backend/tests/unit/knowledge/test_ragflow_tools.py::test_connection_error_does_not_leak_internal_base_url`、
  `::test_connection_error_is_english_and_does_not_leak_key`；文档级范围经
  扩展包 `knowledge/runtime_adapter.py` 传入，由
  `backend/tests/unit/knowledge/test_knowledge_revisions.py`（修订文档集合）
  覆盖；`knowledge_metric` 遥测断言待补。
- **Owner**: knowledge 域维护者
- **移除条件**: 上游检索工具提供等价遥测/脱敏/文档级范围能力并被采纳时。

### PATCH-023: AppConfig 新增 KnowledgeConfig

- **状态**: **closed 2026-12-22** — retired by Wave 0-D item 71（主人决策 6）：`KnowledgeConfig`
  迁回 `backend/app/agentplatform/config/enterprise_config.py` 独立 loader（移除条件
  "该配置迁回控制面并被采纳"已满足），`config/app_config.py` 恢复上游 v2.1.0 基线，
  本补丁文件不再进入差异集，结构化注册表登记行同步移除；loader 专测见
  `backend/tests/unit/agentplatform/test_enterprise_config.py`。
- **文件**: `backend/packages/harness/deerflow/config/app_config.py`
  （仅 `KnowledgeConfig` 段；该文件其余本地差异属 PATCH-004）
- **修改**: 新增 `KnowledgeConfig`（`publish_eval_required`、
  `reconciliation_interval_seconds`）并挂到 `AppConfig.knowledge`。
- **原因**: M4 修订发布/对账需要 harness 侧配置 schema（引入提交 `ca65c5770`）。
- **测试**: 退役前 schema 本身无专测（修订发布/对账行为由
  `backend/tests/unit/knowledge/` 系列覆盖）；迁回控制面后由
  `backend/tests/unit/agentplatform/test_enterprise_config.py` 覆盖默认值/边界/段解析。
- **Owner**: knowledge 域维护者
- **移除条件**: 上游 app config 提供等价 knowledge 配置 schema，或该配置
  迁回控制面并被采纳时。（2026-12-22 已按后者退役。）

### PATCH-024: extension 注册面扩展（ToolContributor / RuntimeEvidenceHooks）

- **Wave 2-a rework（2026-12-23，merge v2.2.0）**: `tool_contributors`/`tools()` 桶已从 harness registry 删除——工具贡献迁移到上游 v2.2.0 原生 `registry.plugin(PluginContribution)`/`ModelTool` 面（extension-api `plugins.py`；harness `extensions/plugin_tools.py` schema 校验、`browser_assets.py`、`config/plugin_settings.py` 贡献校验；`plugins`/`knowledge_providers` 桶并入位置回滚与 `mark`/`rollback_to`）。harness registry 不再实现 `tools()`；extension-api 协议仍保留 `tools()`/`ToolContributor` 默认 no-op 声明（树内零消费者；是否随退役移除归协调者/Wave 2 hotspot 批——见 `docs/upgrades/deerflow-v2.2.0/CONFLICT_LEDGER.md` §8.4）。`runtime_evidence_hooks` 桶保留为单 provider 缝（见 PATCH-038）；02-M6 过渡缝 `tool_scopes`/`subagent_middlewares`/`builtin_tool_overrides`（PATCH-039/040/041）一并保留（registry 注释注明其向原生上游缝的重构随 Wave 2 hotspot 批落地）。验证：`test_extension_registry.py` 21 passed（Wave 2-a 聚焦验证；真树被导入链 UU 冲突阻断，验证在 dev-log 副本以披露修复完成，见 CONFLICT_LEDGER §8.3）。

- **文件**: `backend/packages/harness/deerflow/extensions/__init__.py`、
  `backend/packages/harness/deerflow/extensions/registry.py`
- **修改**: `LoadedExtensions`/`ExtensionRegistry` 新增 `tool_contributors` 与
  `runtime_evidence_hooks` 桶（含 mark/rollback/install 位置快照与
  `resolve_runtime_evidence_hooks` 解析入口）。
- **原因**: 扩展 API 需要在不 patch harness 的前提下贡献运行时证据钩子与
  工具；引入提交 `3bc6aa7a8`（m6 retrieval/eval）、`f3cd1793d`（M8 设备执行环）。
- **测试**: 端到端由 `backend/tests/unit/agentplatform/test_run_worker_delivery.py::test_retrieval_evidence_is_persisted_with_terminal_run`
  与 `backend/tests/unit/knowledge/test_retrieval_receipts.py`（经扩展包
  runtime_evidence 注册驱动）覆盖；注册桶本身的单元测试待补。
- **Owner**: evidence/extension 边界域维护者
- **移除条件**: 上游 extension API 原生提供等价 ToolContributor/
  RuntimeEvidenceHooks 注册面并被采纳时。

### PATCH-025: Codex provider 错误详情安全渲染

- **Wave 2-e merge（2026-12-23，merge v2.2.0）**: `models/openai_codex_provider.py` 以上游 v2.2.0 为基底语义合并——保留本地 `_safe_error_detail`（流式错误响应先 drain、键白名单 detail/error/message/code/type、500 字符截断去换行）与 `_call_codex_api` `HTTPStatusError` 拒绝告警（status/request-id/detail，位于重试分支前）；吸收上游新 API：`retry-after`/`Retry-After-Ms` 解析与 `_calc_backoff_ms`、`_convert_tool_choice`/`_validate_tool_choice`、tool `strict` 透传、空 `call_id` 丢弃、`response.failed`/`response.incomplete`/`error` 事件、`response.completed` break、`RequestAdmission` 禁 provider 重试等。验证（隔离副本，`CONFLICT_LEDGER.md` §12.4）：本地并集 `test_codex_provider.py` 47 passed、上游根同名 45 passed、`test_codex_retry_after.py`/`test_codex_stream_terminal_events.py`/`test_codex_tool_choice.py`/`test_codex_tool_strict.py` 通过（codex 聚焦套件 324 passed / 3 failed 为旧本地 `test_openai_codex_provider.py` 未适配上游新 `tool_choice`/retry-after 断言，分桶 §12.4）；py_compile + ruff pass。移除条件未满足 → **keep**。

- **文件**: `backend/packages/harness/deerflow/models/openai_codex_provider.py`
- **修改**: 新增 `_safe_error_detail`：流式错误响应先 drain 再解析（规避
  `ResponseNotRead`）、字典键白名单（detail/error/message/code/type）、
  截断 500 字符并去换行；`HTTPStatusError` 分支记录 status/request-id/detail
  告警日志。其余差异为 import/格式重排。
- **原因**: 引入提交 `c8534ea0b`（fix(workflows): preserve state across
  parallel control nodes）与 `7d6c44e8f`（M9 runtime/Windows lane）；
  此前 rate-limit/provider 错误无 actionable 诊断且可能泄露凭据。
- **测试**: `backend/tests/test_codex_provider.py::test_safe_error_detail_is_bounded_and_selective`、
  `::test_safe_error_detail_reads_streaming_error_responses`。
- **Owner**: models 域维护者
- **移除条件**: 上游 Codex provider 提供等价有界错误详情与拒绝日志并被采纳时。

### PATCH-026: RunJournal 首 token 计时（TTFT）

- **Wave 2-e merge（2026-12-23，merge v2.2.0）**: `runtime/journal.py` 语义并集——保留 PATCH-026 `ensure_trace_id`/`self._trace_id`、`_llm_first_token_run_ids`、`on_llm_new_token` 首非空 token `first_token_timing` 日志（不缓存 token 块）与 `on_llm_error` discard；吸收上游 v2.2.0 P0 per-call telemetry（`_capture_start_telemetry`/`_end_telemetry`/`_error_telemetry`、`_llm_start_telemetry`）、skill usage snapshot、consumed tool reconcile、owned async writes/quarantine 等。`on_llm_error` 合并 local pop+discard 与上游 `error_metadata`。验证（隔离副本，`CONFLICT_LEDGER.md` §12.4）：`tests/unit/runtime/test_run_journal.py` 162 passed（含本地 `test_on_llm_new_token_logs_only_first_non_empty_token` 单独 1 passed）；py_compile + ruff pass；真树窄测试待 `backend/pyproject.toml`/conftest/app.gateway UU（Wave 3/4）。移除条件未满足 → **keep**。

- **文件**: `backend/packages/harness/deerflow/runtime/journal.py`
- **修改**: `on_llm_new_token` 记录首个非空流式 token 的 `llm_ttft_ms` 日志
  （trace_id/caller/thread_id 维度，不缓存 token 块）；journal 挂
  `ensure_trace_id`；其余大段差异为纯格式重排。
- **原因**: 引入提交 `e4bcfa718`（feat(ttft): add multi-attachment timing
  diagnostics）。
- **测试**: `backend/tests/unit/runtime/test_run_journal.py::test_on_llm_new_token_logs_only_first_non_empty_token`
  （gateway 侧另有 `backend/tests/unit/gateway/test_first_token_timing.py`）。
- **Owner**: runtime 可观测域维护者
- **移除条件**: 上游 RunJournal 提供等价首 token 计时并被采纳时。

### PATCH-027: Run 完成时归档 run evidence

- **Wave 2-e merge（2026-12-23，merge v2.2.0）**: `runtime/runs/worker.py` 以上游 v2.2.0 重构后的 `finalize()` 为基底，在 `ctx.on_run_completed` 之后、`task_info` task-stop 之前重放本地 `resolve_runtime_evidence_hooks(extensions)` → `record.metadata["run_evidence"]`（`archive_status=archived/failed`，失败经 `persist_current_record`）；扩展导入并集 `resolve_runtime_evidence_hooks`。`runtime/runs/manager.py` 紧随上游 `persist_current_status` 保留 `persist_current_record`（`_persist_to_store(record)`）；PATCH-013 其余差异已退休（见该行）。上游新终态证据封账（`journal.finish_evidence`/`run_manager.seal_completed_evidence`/`confirm_terminal_event`）与本地 `RuntimeEvidenceHooks` 归档正交，移除条件未满足 → **keep**。验证（隔离副本，`CONFLICT_LEDGER.md` §12.4）：`test_run_worker_delivery.py` 并集 30 passed（含本地 `test_retrieval_evidence_is_persisted_with_terminal_run`）、上游根 29 passed；`test_run_worker.py` 56 passed、`test_run_worker_finalization_cancellation.py` 15 passed、`test_run_worker_sync_checkpointer_cancellation.py` 2 passed；`test_run_manager.py` 130 passed；py_compile + ruff pass。

- **文件**: `backend/packages/harness/deerflow/runtime/runs/worker.py`；
  `backend/packages/harness/deerflow/runtime/runs/manager.py`
  （仅 `persist_current_record`；该文件其余本地差异属 PATCH-013）
- **修改**: worker 收尾时经 `resolve_runtime_evidence_hooks` 读取当前 run 的
  证据绑定，写入 `record.metadata["run_evidence"]`（`archive_status`=
  archived/failed，失败时经 `persist_current_record` 重写）；manager 新增
  `persist_current_record`（完整持久化内存 run 记录含 metadata）。
- **原因**: 引入提交 `79556489f`（feat(knowledge): add retrieval receipt
  evidence view）、`3bc6aa7a8`——检索引用必须先归档成功才对模型可见（fail-closed）。
- **测试**: `backend/tests/unit/agentplatform/test_run_worker_delivery.py::test_retrieval_evidence_is_persisted_with_terminal_run`；
  `backend/tests/unit/knowledge/test_retrieval_receipts.py::test_retrieval_citation_is_delivered_only_after_archive_callback_succeeds`、
  `::test_archive_failure_does_not_deliver_a_verifiable_citation`。
- **Owner**: evidence 域维护者
- **移除条件**: 上游 run 生命周期暴露等价完成时证据归档回调
  （RuntimeEvidenceHooks 上游化）并被采纳时。

### PATCH-028: 委托检索谱系回执

- **Wave 2-d merge（2026-12-23，merge v2.2.0）**: `subagents/executor.py` 语义合并：本地 `SubagentResult.retrieval_receipts` 字段/`update_retrieval_receipts`/`snapshot_retrieval_receipts` 与 `current_retrieval_receipts` 收割保留；上游 `cleanup_execution()` + `await_drained(...)` + `release_sandbox_execution_lease_async` 重构吸收，本地收割移入 `cleanup_execution()`（位于 `notify_task_stop` 之前）并为轻量扩展桩增加 `hasattr(..., "runtime_evidence_hooks")` 守卫；上游 `update_knowledge_sources` 方法同批并集。验证：隔离副本 `test_subagent_executor.py`（测试侧披露性适配后）301 passed、`test_retrieval_receipts.py` 通过；py_compile + ruff 通过（CONFLICT_LEDGER §11.4）。移除条件未满足 → **keep**。

- **文件**: `backend/packages/harness/deerflow/subagents/executor.py`
- **修改**: `SubagentResult` 新增 `retrieval_receipts` 字段及
  update/snapshot（带锁）；子代理收尾时从 evidence hooks 绑定的
  `binding.retrieval_receipts` 收割，保持父任务可见的委托检索谱系。
- **原因**: 引入提交 `3bc6aa7a8`、`4595e95e4`（fix(evidence): preserve
  delegated retrieval lineage）。
- **测试**: `backend/tests/unit/knowledge/test_retrieval_receipts.py::test_retrieval_receipt_from_child_task_is_visible_to_parent`。
- **Owner**: evidence 域维护者
- **移除条件**: 与 PATCH-027 相同（RuntimeEvidenceHooks 上游化）后随之移除。

### PATCH-029: managed 子代理解析保留全局 runtime 覆盖

- **文件**: `backend/packages/harness/deerflow/subagents/registry.py`
- **修改**: `_managed_definitions` 解析默认存储前快照 subagents 配置单例，
  解析后若被 AppConfig 的同步副作用改写则恢复，避免丢弃
  `load_subagents_config_from_dict()` 刚设置的 runtime 覆盖。
- **原因**: 引入提交 `5fcb8fe6a`（fix(subagents): preserve global runtime
  overrides）。
- **测试**: `backend/tests/unit/gateway/test_managed_subagent_registry.py::test_config_yaml_overrides_remain_explicitly_higher_priority`
  （覆盖优先级守护；单例快照/恢复路径无专测，待补）。
- **Owner**: subagents 域维护者
- **移除条件**: 上游 managed subagent 解析不再以配置单例副作用覆盖调用方
  覆盖时。

### PATCH-030: lane/测试环境加固捆绑（3d078973f）

- **Wave 2-b merge（2026-12-23，merge v2.2.0）**: `skills/projection.py` 本地条款——重建重试 2→5、签名加入 `network_offline` 与扁平目录树、`_load_public_skills` 扁平发现 + `apply_offline_skill_policy` 过滤——以上游 v2.2.0 基底保留（上游将 public 源扫描重构为 `storage` 注入形态，合并后兼容共存）；本捆绑其余条款不在本批文件面。验证：py_compile + ruff 通过；窄测试被导入链 UU 阻断（见 CONFLICT_LEDGER §9）。
- **Wave 2-c merge（2026-12-23，merge v2.2.0）**: `client.py` 以上游 v2.2.0 为基底语义合并——本地流关闭条款保留：`_close_stream_generator`（同步关闭被委托的 `agent_items` 迭代器）与 `contextvars.copy_context().run(...)` 包裹 `inner.close()`（保证嵌套 `finally` 在绑定 trace id 的上下文内执行）；对上游 v2.2.0 仅该 4 处本地差异（含测试路径 docstring 重指）。上游未提供等价流关闭修复 → **keep**。验证：py_compile + ruff check/format 通过；`tests/test_client.py` 本批未在隔离副本运行（依赖后续批 UU 导入链），记录于 CONFLICT_LEDGER §10。
- **文件**: `backend/packages/harness/deerflow/agents/middlewares/input_sanitization_middleware.py`、
  `backend/packages/harness/deerflow/client.py`、
  `backend/packages/harness/deerflow/extensions/gateway.py`、
  `backend/packages/harness/deerflow/skills/frontmatter.py`、
  `backend/packages/harness/deerflow/skills/projection.py`、
  `backend/packages/harness/deerflow/skills/storage/user_scoped_skill_storage.py`
- **修改**: 输入消毒 denylist 增补 `requested_skill`（与 PATCH-010 的
  `requested_skill_name` 联动防注入）；`client.py` 流关闭改经
  `contextvars.copy_context().run(_close_stream_generator, ...)`，同步关闭被
  委托的 agent 迭代器，使其 `finally` 在绑定 trace id 的上下文内执行；
  gateway 路由把 `/api/webhooks/github` 加入 CSRF 豁免；skills frontmatter
  允许 `description_zh`/`requires-internet`（企业捆绑技能）；projection 重建
  重试 2→5（吸收并发技能写入的短暂签名漂移）；user-scoped 存储把临时文件
  写入挪入投影锁内（避免并发写者把 temp 文件暴露给签名扫描）。
- **原因**: 引入提交 `3d078973f`（test: unify lanes and harden test
  environment）——统一测试 lane 时暴露的运行时正确性/健壮性修复一并合入。
- **测试**: `backend/tests/unit/gateway/test_input_sanitization_middleware.py::test_denylist_covers_framework_authority_blocks`
  （denylist 反漂移守护）；`backend/tests/test_client.py::test_abandoned_embedded_stream_releases_execution_lease`；
  `backend/tests/unit/channels/test_github_webhooks.py`、`backend/tests/unit/gateway/test_gateway_request_path.py`
  （CSRF 豁免）；`backend/tests/unit/skills/test_skills_validation.py`
  （`description_zh` 白名单）、`backend/tests/unit/gateway/test_resources_api.py::test_skill_description_prefers_description_zh`；
  `backend/tests/unit/skills/test_local_skill_storage_write.py::test_write_is_atomic_overwrite`；
  projection 重试上限与锁内临时文件路径无专测，待补。
- **Owner**: 平台工程（lane 加固）域维护者
- **移除条件**: 逐项评估——各修复被上游等价实现并采纳后按文件移除，
  本捆绑行不整体移除。
- **Reassess 2026-10-01（vs v2.1.0，票 10）**: `skills/storage/user_scoped_skill_storage.py`
  条款 **retired / absorbed by upstream v2.1.0**——上游已带等价的投影锁内原子
  临时文件写入，合并取上游版，本地文件与上游逐字节一致（blob `e7a652039`），
  该文件退出 v2.1.0 差异集；其余 5 文件条款（input_sanitization `requested_skill`
  denylist、`client.py` `copy_context` 关闭桥、gateway `/api/webhooks/github`
  CSRF 豁免、frontmatter `description_zh`/`requires-internet`、projection 重试
  2→5）经逐项核对仍为本地差异（上游 projection 为 `_MAX_REBUILD_ATTEMPTS = 2`），
  行保持 open。

### PATCH-031: legacy 表 ORM 对齐 create_all

- **文件**: `backend/packages/harness/deerflow/persistence/models/legacy_tables.py`（新增）、
  `backend/packages/harness/deerflow/persistence/models/__init__.py`
- **修改**: 无活跃 ORM 实体的历史表 `workflow_runs`、`skill_applications` 以
  Core `sa.Table` 形式登记进 `Base.metadata` 并从 models 包导出，保证全新
  `Base.metadata.create_all` 数据库与统一 Alembic 链 base→head 升级产出同构
  （`persistence/bootstrap.py` 中同表的 create_all 块与 PATCH-006/015 行配套）。
- **原因**: 引入提交 `3d078973f`——统一链接管两棵历史迁移树后，create_all-only
  安装必须包含链内全部表，否则两套全新安装形态发散。
- **测试**: `backend/tests/integration/persistence/test_migration_schema.py`、
  `backend/tests/unit/persistence/test_migration_versions.py`、
  `backend/tests/integration/persistence/test_migrate_skill_applications.py`。
- **Owner**: persistence 域维护者
- **移除条件**: 与 PATCH-014/015 同前提——legacy 表由上游/扩展持久层契约
  承载，或不再有部署前置于 `20260908_unify_migration_chains` 的数据库时。

### PATCH-032: readability 纯 Python 回退容错与离线防 npm install

- **重开记录（2026-12-26，F3 / SPEC-M5，R2 补修去门）**: Wave 2-a 退役后复查发现上游 v2.2.0 `utils/readability.py` 并未捕获 `simple_json_from_html_string(html, use_readability=False)` 在空/脚本 HTML 上的 `IndexError`/`TypeError`/`ValueError`，且 `_readability_js_available()` 在有 `node` 无 `readabilipy/javascript/node_modules` 时直接调用 `have_node()` 会触发 `npm install` 外联或挂起。本次恢复纯 Python 回退异常保护并新增 `_readabilipy_node_modules_present()` 无条件预检（无论是否显式设置 `IDEER_NETWORK_MODE=offline`，缺失 `readabilipy/javascript/node_modules` 一律跳过 `have_node()`；CI 在 `.github/workflows/test-lane-shadow.yml` 的 `backend-unit-tests` 预装 `readabilipy` JS 依赖以继续真跑 5 项 Node 提取测试）。
- **文件**: `backend/packages/harness/deerflow/utils/readability.py`
- **修改**: ① `simple_json_from_html_string(html, use_readability=False)` 捕获 `(IndexError, TypeError, ValueError)`，记告警并回退空文章；② `_readability_js_available()` 在调用 `_readabilipy_have_node()` 前无条件校验 `readabilipy/javascript/node_modules` 存在，缺失时直接回退纯 Python 避免运行期触发 `npm install`。
- **原因**: 引入提交 `7ae6b5907`，并在 v2.2.0 全量审查 SPEC-M5 及 R2 复审中确认空/脚本/注释 HTML 必抛 `IndexError` 与缺 `node_modules` 时触发 `npm install` 外联/挂起（生产镜像与默认 `docker-compose.yaml`/`config.intranet.yaml` 未必显式设 `IDEER_NETWORK_MODE=offline`）。
- **上游替代方案**: 上游 `utils/readability.py` 直接透传 `readabilipy.simple_json.have_node()` 且未包裹纯 Python 回退异常；在 app 层包裹无法覆盖 harness 工具内部直接调用 `ReadabilityExtractor`。
- **测试**: `backend/tests/unit/utils/test_readability.py::test_extract_article_falls_back_when_readability_js_fails`、`::test_extract_article_re_raises_unexpected_exception`、`::test_pure_python_fallback_guards_empty_or_script_html`、`::test_pure_python_fallback_guards_parser_exceptions`、`::test_readability_js_probe_skips_have_node_when_node_modules_missing`、`backend/tests/unit/tools/test_readability_edge_cases.py`。
- **Owner**: tools 域维护者
- **移除条件**: 上游 `utils/readability.py` 原生捕获纯 Python 回退异常并避免无 `node_modules` 时触发 `npm install` 时移除。

### PATCH-033: extension 排序约束解析去缓存

- **文件**: `backend/packages/harness/deerflow/extensions/ordering.py`
- **修改**: 移除 `core_ordering_constraints()` 上的 `functools.cache`，改为每次
  调用即时解析，并在 docstring 补注缓存为何会固定首轮解析结果（真实类或测试桩）。
- **原因**: 引入提交 `fea7dc178`（fix(ci): harden gates against missing ripgrep,
  stub aliasing and venv yaml）——测试基建经 `sys.modules` 换装中间件桩，缓存的
  首轮解析会把桩类固定进排序断言，毒化同进程后续全部断言（含 pytest-xdist
  各 worker 内的后续用例）。
- **测试**: `backend/tests/unit/extensions/test_extension_ordering.py`（排序断言全量）。
- **Owner**: 平台工程（lane 加固）域维护者
- **移除条件**: 上游为该解析提供等价的非缓存/可重置语义，或本仓库测试基建不再
  经 `sys.modules` 换装中间件桩时移除。

### PATCH-034: update_agent 遗留布局错误提示路径修正

- **Wave 2-b merge（2026-12-23，merge v2.2.0）**: `tools/builtins/update_agent_tool.py` 以上游 v2.2.0 为基底语义合并；本地修复（迁移脚本路径提示 `backend/scripts/migrate_user_isolation.py` + memory-only 目录守卫的成因注释）保留于上游基底之上，代码逻辑两侧一致仅提示文案/注释差异；上游仍指 `scripts/migrate_user_isolation.py`，移除条件未满足 → **keep**。验证：py_compile + ruff 通过。
- **文件**: `backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py`
- **修改**: 遗留共享布局拦截文案中的迁移脚本路径 `scripts/migrate_user_isolation.py`
  改为 `backend/scripts/migrate_user_isolation.py`（与脚本实际位置一致），其余无差异。
- **原因**: 引入提交 `a959b99be`（fix(agents): point legacy agent errors at
  backend/scripts migration path）——按原提示路径执行会因找不到脚本而失败，误导用户。
- **测试**: `backend/tests/test_update_agent_tool.py::test_update_agent_rejects_legacy_agent_when_user_dir_has_only_memory`（断言该错误文案）。
- **Owner**: agents 域维护者
- **移除条件**: 上游修正同一提示路径（或迁移脚本位置变化使提示随之调整）时移除。

### PATCH-035: harness 指导文档 CLAUDE.md 镜像

> **Retired 2026-12-22 (Wave 0-A, Decision 2)**：20 个 harness CLAUDE.md 镜像整体删除，`scripts/sync_agent_guidance.py` 豁免 `backend/packages/harness/` 镜像同步（8 对非 harness 镜像保留）。结构化注册表条目已移除，本节保留为历史记录。见 2026-12-22 巡检行。

- **文件**: `backend/packages/harness/deerflow/` 下 20 个 `CLAUDE.md`
  （根目录及 agents、agents/memory、agents/middlewares、community/tavily、config、
  extensions、mcp、models、persistence/migrations、persistence/user、reflection、
  runtime、sandbox、skills、subagents、tools、tracing、tui、utils；完整清单以
  注册表 PATCH-035 paths 为准）
- **修改**: 为 harness 各包 `AGENTS.md`（上游 v2.1.0 原生文件；除 `config/AGENTS.md`
  属 PATCH-003 的本地对齐外均与上游一致）新增内容一致的 `CLAUDE.md` UTF-8 镜像，
  由 `scripts/sync_agent_guidance.py` 生成与校验。
- **原因**: 仓库纪律（根 `AGENTS.md` 为唯一规则源，`CLAUDE.md` 为其 UTF-8 镜像）；
  2026-10-01 巡检行已将镜像计入文档预算但未设登记行，本行补齐归属。
- **测试**: `python3 scripts/sync_agent_guidance.py --check`（镜像一致性门禁，
  CI test-contracts 调用）。
- **Owner**: 平台工程（文档治理）域维护者
- **移除条件**: 上游原生提供 CLAUDE.md 镜像或仓库放弃镜像纪律时整体移除。

### PATCH-036: 归零代码包混合语言扫描与本地报告只读访问

- **Wave 2-c merge（2026-12-23，merge v2.2.0）**: `sandbox/tools.py` 本地 `code-evidence` 只读访问条款保留于上游 v2.2.0 基底：`_resolve_local_read_path` 的 `code-evidence` 前缀解析与 symlink 包含校验完整；`ls_tool` 合并为并集——先 `validate_local_tool_path(read_only=True)`，非 skills/ACP/custom mount 路径用上游 `_user_data_root_dirs`/`_list_user_data_root` 只列 workspace/uploads/outputs（隐藏 user-data 根下其它文件），其余（含 code-evidence）回落本地 `_resolve_local_read_path`。**修复**：中断态预设把 `user_data_dirs` 恒置 `None` 丢失了上游 v2.2.0 聚合根目录列举行为（`test_ls_tool_lists_aggregate_user_data_root` 会失败）；本批恢复并集。上游无等价线程代码证据只读契约 → **keep**。验证：`test_local_sandbox_virtual_path_contract.py`、`test_sandbox_tools_security.py` 等 550 项聚焦测试通过（隔离副本，见 CONFLICT_LEDGER §10）；py_compile + ruff 通过。
- **状态**: open，GitHub issue #22，`fix/22-fault-zeroing-static-analysis`。
- **文件**: `backend/packages/harness/deerflow/uploads/code_analysis.py`、
  `backend/packages/harness/deerflow/sandbox/tools.py`。
- **原因**: 混合 C/C++、Python 包必须运行两组固定扫描器；Cppcheck
  原生 XML 来自 stderr，不能把 stdout 进度当报告解析。本地文件工具缺少
  当前线程 `code-evidence` 树的只读访问，模型无法读取源码和扫描报告。
- **修改**: 本地文件工具补充当前线程 `code-evidence` 树的只读访问，使模型能读取源码和扫描报告。
  执行错误按扫描器的正常退出码区分，汇总为 `partial` 并落盘失败原因；
  Ruff/Bandit 的告警退出码 1 保持正常扫描状态。
- **替代方案**: 工具注册、授权与 Run 包选择保留在 app/extension；仅返回
  扫描摘要无法满足模型读取报告与源码的契约。复制报告到 workspace 会引入
  第二套路径和同步状态，因此复用既有线程映射与读取工具。
- **影响**: `read_file`、`ls`、`glob`、`grep` 可读取线程内代码证据；不扩大写入
  路径，真实路径校验拒绝逃出证据树的符号链接，Run 创建核验包归属并记录选择快照。
- **测试**: Cppcheck 输出流回归先失败后通过，相关分析测试 33 passed；本地
  证据报告读取回归先失败后通过，沙箱相关测试 184 passed，Ruff 通过。
  真实 Agnes 浏览器 Run 已成功扫描混合包并读取两个报告；最终 `pr-standard`
  和正式工作流验收尚待完成，不以本记录声明整个 issue 已关闭。
  本次续验补充四扫描器异常退出和模型可见失败提示回归，分析相关测试
  38 passed，Ruff 通过；完整标准门禁结果另记在本次验收记录。
- **Owner**: fault-zeroing 域维护者。
- **移除条件**: 上游或可注册的 provider 读取策略提供等价的线程代码证据只读
  契约，固定分析器提供等价混合语言与 Cppcheck 输出流处理，并被本仓库采纳。

### PATCH-037: harness pyproject 依赖清单本地声明（python-docx / pymupdf4llm）

> **Retired 2026-12-22 (Wave 0-E, item 72, 主人决策 6)**：两行本地依赖声明外移至宿主 `backend/pyproject.toml` 主依赖（app 层 `docx_rich`/`file_conversion` 直接 import；离线镜像仍携带、hermetic 测试走真实路径；harness 侧为惰性守卫 import，缺失时静默降级 MarkItDown，独立安装不受影响），`backend/packages/harness/pyproject.toml` 恢复上游 v2.1.0 零差异（blob 级核对 `099a1e0d4`）。本节原不进结构化注册表、不占文件预算，无预算变化；本节保留为历史记录。见 2026-12-22 巡检行。

- **文件**: `backend/packages/harness/pyproject.toml`（harness 包依赖清单，位于对照命令
  `backend/packages/harness/deerflow` 前缀之外；2026-10-01 巡检行移交的待登记项，由
  2026-10-11 票 49 行补登记。结构化注册表 `paths` 与对照命令同 scope，本文件不进
  注册表、不占 66 文件预算，仅以本小节登记并按"修改"逐行对照）
- **修改**: 依赖清单新增两行本地声明，其余无差异：
  `python-docx>=1.1.2`（字母序插入 `packaging` 与 `pydantic` 之间）；
  `pymupdf4llm>=0.0.17,<2`（含注释：file_conversion auto 模式缺该 import 时静默
  回退 MarkItDown，缺失会安静降级，故在清单显式固定，使离线镜像携带、测试走真实路径）。
- **原因**: `python-docx` 引入提交 `7ae6b5907`（fix(testing): make backend and smoke
  lanes hermetic）——hermetic lane 须稳定驱动 docx 解析路径（`file_conversion` 的
  docx 转换依赖它，缺失时降级），不能依赖 markitdown extras 的传递解析；
  `pymupdf4llm` 引入提交 `44498da80`（build(harness): ship pymupdf4llm for the
  pymupdf PDF conversion path，特性提交 `ddfc988be`）——离线镜像须携带首选
  PDF→Markdown 转换器，避免 auto 模式静默回退。
- **测试**: `backend/tests/unit/tools/test_docx_rich.py`（docx 解析路径依赖
  python-docx）；`backend/tests/unit/tools/test_file_conversion.py`、
  `backend/tests/unit/tools/test_file_conversion_edge_cases.py`（pymupdf4llm 转换
  与回退路径）；`uv sync --locked` 依赖解析一致性。
- **Owner**: 平台工程（依赖/打包）域维护者
- **移除条件**: 上游 harness 清单原生声明同等依赖并被本仓库采纳，或对应转换路径
  从 harness 移除时，按行移除（两行独立评估，不整体捆绑）。
  2026-12-23 补注（PR #235 审查 LOW-1）：本次退役未逐字满足上述条件——上游
  v2.1.0 未原生声明 `python-docx`（仅 `pymupdf` extra 声明 `pymupdf4llm`），
  转换路径仍在 harness，且两行整体移除；实际依据为主人决策 6「离线依赖声明
  外移出 harness」机制（与 Wave 0-B PATCH-045 外移同一决策），构成对该移除
  条件字面的登记例外。决策留痕见本节退役注记与 2026-12-22 巡检行。
- **编号说明**: 原登记为 PATCH-036（2026-10-11 票 49），与 develop 侧 fault-zeroing
  登记（issue #22）撞号，合并时让位重编为 PATCH-037；内容不变。

### PATCH-038: extension registry runtime evidence hooks 重复注册确定性拒绝

- **Wave 2-a 复验（2026-12-23，merge v2.2.0）**: 单 provider ValueError 契约在合并 `registry.py` 完整保留（`_register_single` 命名既有/被拒 source）；`runtime_evidence` 桶随 PATCH-039/040/041 过渡缝一并保留（上游 v2.2.0 原生注册面 `plugin()`/`knowledge_provider()` 无 runtime evidence 注册缝，移除条件未满足）。`resolve_runtime_evidence_hooks` 解析链不变；消费缝位置记录见 CONFLICT_LEDGER §8.4。验证：`test_extension_registry.py` 21 passed（含跨源/同源拒绝、host-seam 桶单 provider、位置回滚用例；Wave 2-a 聚焦验证，副本运行，见 CONFLICT_LEDGER §8.3）。

- **文件**: `backend/packages/harness/deerflow/extensions/registry.py`
  （`ExtensionRegistry.runtime_evidence`）、
  `backend/packages/harness/deerflow/extensions/__init__.py`
  （`resolve_runtime_evidence_hooks` docstring 单 provider 语义澄清）。两文件与
  PATCH-024 注册行共享，结构化注册表按 PATCH-004/023 共享文件先例并列登记
  （重叠 ownership，不新增差异文件、不占 66 文件预算）。
- **修改**: `runtime_evidence()` 由无条件 append 改为单 provider 拒绝重复：桶内
  已有注册时抛 `ValueError`，错误消息命名既有注册 source 与被拒 source；异常经
  install() 传播，由 loader 既有失败路径处置（位置回滚 + error diagnostic，
  `required: true` 时 `ExtensionLoadError` 启动中止）。`resolve_runtime_evidence_hooks`
  解析行为不变（注册面保证 loaded 集至多一个 provider，`[-1][1]` 即唯一项），
  仅 docstring 由 "the latest" 收敛为单 provider 语义。
- **原因**: 此前重复注册静默按 `extensions.runtime_evidence_hooks[-1][1]` 取最后
  一个，前者被覆盖且无诊断（发现 04-M5，票 #63）；registry 其它桶为叠加语义，但
  runtime evidence 的全部消费方（`task_tool`、subagents executor、run worker、
  tool_receipt middleware）把解析结果当单一 hooks 对象使用，静默覆盖即缺陷本体，
  该桶只能单 provider。拒绝放在注册缝而非解析缝：错误在扩展装载期归属到具体
  source，复用 loader 全部既有失败机制，零新增运行时路径。唯一在树内注册方
  `agentplatform_extension.install` 的两个 `runtime_evidence(...)` 调用分支互斥，
  单次 install 至多注册一次；全库无其它注册点，合法场景不受影响。
- **影响**: 无扩展或恰好一个 provider 时行为不变（PATCH-024 验证命令复验
  35 passed）；第二次注册（同源或异源）显式失败；无扩展时
  `resolve_runtime_evidence_hooks` 仍回退进程全局默认（`get_runtime_evidence_hooks`）。
- **测试**: `backend/tests/unit/extensions/test_extension_registry.py`
  （跨源拒绝、同源二次拒绝、首个注册存活）、`backend/tests/unit/extensions/test_extension_loader.py`
  （双 spec 挂载第二个显式失败并回滚、error diagnostic 指认、
  `resolve_runtime_evidence_hooks` 返回首个 provider、required 中止启动）、
  `extension_test_fixtures/demo_extensions.py`（`install_evidence_hooks` fixture）。
  先红（4 条新用例全失败）后绿；三测试文件合计 75 passed。
- **Owner**: runtime evidence maintainers
- **移除条件**: 上游 harness registry 提供 runtime evidence 注册缝并内建等价的
  重复注册确定性语义（或吸收本补丁）并被本仓库采纳后，随 PATCH-024 一体评估
  移除；上游 applicability 核对比结论见
  `docs/upgrades/upstream-pr-candidates/registry-duplicate-evidence-hooks.md`
  （上游 `deerflow/main` 与 v2.1.0 均无该注册缝，候选为条件性 rider）。

### PATCH-039: 工具装配 tool-scope 扩展缝（02-M6，票 #64）

- **Wave 2-b 复验（2026-12-23，merge v2.2.0）**: `resolve_tool_scopes` 缝与消费点不受本批影响——`tools/tools.py` 在本 merge 中自动合并（M、无 UU），:358 `resolve_tool_scopes` 引用完整保留。`community/ragflow/tools.py` 的知识域收窄已随本批改由上游 v2.2.0 `KNOWLEDGE_SCOPE_RUNTIME_KEY` 机制承载（见 PATCH-022），但 `tool_scopes` 为通用工具装配缝、上游 v2.2.0 无等价扩展点 → **keep**；向原生上游缝的重构/退役决策仍归 Wave 2 hotspot 批（见 CONFLICT_LEDGER §9）。
- **文件**: `backend/packages/harness/deerflow/tools/tools.py`
  （`get_available_tools` 尾端 consult `resolve_tool_scopes`）——新差异文件
  （预算 66→67、代码 45→46，见结构化注册表修正案）；配套注册/解析面
  `backend/packages/harness/deerflow/extensions/registry.py`（`tool_scopes` 单
  provider 桶）与 `extensions/__init__.py`（`resolve_tool_scopes` + 进程默认
  setter）与 PATCH-024/038 行共享（共享文件先例，不另占预算）。
- **修改**: `get_available_tools` 完成去重后、返回前 consult
  `resolve_tool_scopes(None)`；provider 存在时以
  `apply_tool_scopes(tools, subagent_enabled=...)` 的返回值替换工具列表，
  无 provider 时原列表原样返回（零行为变化）。注册方（app 层，contract
  批 1 后唯一轨道）: `app/agentplatform/workflows/v2/executor_bridge.py`
  导入时经 `set_default_tool_scopes` 注册 `WorkflowKnowledgeToolScopes`
  （pending scope 为 None 时直通；`subagent_enabled=False`（native 委托）
  fail-closed 为空 `KnowledgeScope`；其余按 pending scope 收窄
  knowledge_search）。原导入期包装 `deerflow.tools.get_available_tools`
  包级绑定的 legacy 轨已随 contract 批 1（2026-10-13）移除。
- **原因**: 企业 knowledge-scope 工具收窄此前靠导入期改写上游模块属性
  （02-M6 发现 1），双轨制要求改动集中在分界面：上游工具装配点 consult 注册
  契约，企业行为经 harness 扩展点注册。桶语义选单 provider：该缝是"对整份
  工具列表施加一条授权收窄策略"，消费方每次解析恰好一个 adapter；两个
  provider 组合是顺序敏感的静默交互（与 #63 runtime evidence 同理），注册期
  显式拒绝优于解析期静默叠加。
- **上游替代方案**: 上游 harness 今日无任何工具装配定制缝（`deerflow/main`
  `81fa17c15ab` 与 v2.1.0 `345f08be0` 比对）；若上游未来提供等价的 per-run
  工具收窄扩展点并被采纳，本缝 consult 调用与本地桶整体让位（见移除条件）。
- **测试**: `backend/tests/unit/workflows/test_v2_executor_bridge_seam_contract.py`
  （registry 轨 deny-by-default 矩阵、与 legacy 包装行为等价、无 provider 直通、
  子进程探针两轨）、`backend/tests/unit/extensions/test_extension_registry.py`、
  `backend/tests/unit/extensions/test_extension_loader.py`、
  `backend/tests/contracts/test_agentplatform_extension_boundary.py`（解析链/重复拒绝）。
- **Owner**: workflow 运行时与企业接缝维护者
- **移除条件**: contract 批 1（2026-10-13）已移除 `executor_bridge` 的
  `_install_scope_aware_tool_loading` 与 `IDEER_TOOL_SCOPE_SEAM` 开关，本缝为
  唯一轨道；上游 harness 在工具装配处提供等价的 per-run 工具收窄扩展点（或
  等价 capability）并被本仓库采纳时，移除 consult 调用与本地桶。上游比对无
  对应缝，候选 rider 见
  `docs/upgrades/upstream-pr-candidates/host-seam-extension-points.md`。

### PATCH-040: 子代理组装 middleware 扩展缝（02-M6，票 #64）

- **Wave 2-d merge（2026-12-23，merge v2.2.0）**: `subagents/executor.py::_create_agent` 冲突语义合并：保留本地 `resolve_subagent_middlewares(extensions)` 缝（append pending middlewares），并置于上游 authorization Layer-1 middleware-declared tools 决策（`collect_declared_tools`/`decide_declared_tools`/`apply_declared_tool_view`/`verify_declared_tool_view`）之前，使扩展贡献中间件的声明工具纳入同一授权 pass；上游 async `_create_agent` 与 `declared_authorized` 路径吸收。验证：隔离副本 seam 回归 `test_registry_seam_appends_pending_middlewares_after_upstream_chain` 1 passed（对测试桩披露性加 async/fake agent 适配）；py_compile + ruff 通过。移除条件未满足 → **keep**（重构仍归 Wave 2 hotspot 批）。

- **Wave 2-a 复验（2026-12-23，merge v2.2.0）**: `resolve_subagent_middlewares` 缝保留——`extensions/__init__.py` 解析函数与 `subagent_middlewares` 单 provider 桶在合并树完整存在。消费缝位置（本波仅记录、不处置）：`subagents/executor.py:1166`（`_create_agent` consult 该缝）、`:1716`/`:1780`（`resolve_runtime_evidence_hooks`）；同族缝 `tools/tools.py:358`（PATCH-039 `resolve_tool_scopes`）、`agents/lead_agent/agent.py:1032`（PATCH-041 `resolve_builtin_tool_overrides`）。`executor.py`/`agent.py` 均 UU（后续批）——解决时须保留本地缝调用或按上游新 API 适配；向原生上游缝的重构随 Wave 2 hotspot 批落地（registry 注释）。executor 套件（`test_subagent_executor.py`）在 executor.py 解决前无法复验——记为待定项。registry 缝桶契约：`test_extension_registry.py` 21 passed（Wave 2-a 聚焦验证，副本运行，见 CONFLICT_LEDGER §8.3）。

- **文件**: `backend/packages/harness/deerflow/subagents/executor.py`
  （`SubagentExecutor._create_agent` 在 `build_subagent_runtime_middlewares`
  之后 consult `resolve_subagent_middlewares` 并 append pending 列表）——与
  PATCH-028 注册行共享文件（共享文件先例，不新增差异文件、不占预算）。
- **修改**: `_create_agent` 组装完上游 middleware 链后 consult
  `resolve_subagent_middlewares(extensions)`（解析链：executor extensions
  参数→进程 loaded 集→进程默认）；provider 存在且 pending 非空时
  `middlewares = [*middlewares, *pending]`（追加在链尾，与已移除的 legacy
  包装对 `create_agent` kwargs 的追加位置一致），否则链原样组装。注册方
  （contract 批 2 后唯一轨道）: `executor_bridge` 导入时经
  `set_default_subagent_middlewares` 注册 `WorkflowMiddlewareSource`（读
  `_PENDING_FILE_SCOPE` ContextVar：workflow 执行上下文返回
  `RunWorkspacePathsMiddleware`/`FilesystemScopeMiddleware` 列表，其余调用方
  返回空 = passthrough）。原导入期包装 executor 模块 `create_agent` 绑定的
  legacy 轨（`_install_scope_aware_create_agent`）已随 contract 批 2
  （2026-10-13）移除。
- **原因**: workflow 节点 file-access 中间件注入此前靠导入期包装 executor 模块
  的 `create_agent` 模块级绑定（02-M6 发现 2），影响一切经该绑定组装的 agent；
  接缝化后注入点收敛到 `_create_agent` 的显式 consult。桶语义选单 provider：
  pending 中间件集合是"当前执行上下文"的投影，两个 provider 对同一执行上下文
  各自声明集合无合并规则，注册期拒绝（同 #63 语义）。
- **上游替代方案**: 上游 `SubagentExecutor._create_agent` 今日无任何执行上下文
  middleware 贡献缝（比对同 PATCH-039）；`AgentBuildContext` 只携带注册期信息，
  无 per-execution 输入。若上游提供等价缝并被采纳，本缝让位（见移除条件）。
- **测试**: `backend/tests/unit/gateway/test_subagent_executor.py`
  （`TestCreateAgent::test_registry_seam_appends_pending_middlewares_after_upstream_chain`）、
  `backend/tests/unit/workflows/test_v2_executor_bridge_seam_contract.py`
  （provider 单元 + 子进程探针）、registry/loader/boundary 同 PATCH-039 行；
  端到端等价由 `tests/integration/workflows/test_v2_subagent_receipt_executed_workflow.py`
  （真实链路经 FilesystemScopeMiddleware 写沙箱产物）持续背书。
- **Owner**: workflow 运行时与企业接缝维护者
- **移除条件**: contract 批 2（2026-10-13）已移除
  `_install_scope_aware_create_agent` 与 `IDEER_SUBAGENT_MIDDLEWARE_SEAM`
  开关，本缝为唯一轨道；上游 subagent executor 提供等价的执行上下文
  middleware 贡献扩展点（或 `AgentBuildContext` 携带 per-execution 输入的
  等价机制）并被采纳时移除。上游无对应缝（比对同 PATCH-039），候选 rider
  见同文档。

### PATCH-041: builtin 工具覆盖扩展缝（02-M6，票 #64）

- **Wave 3-b merge（2026-12-23，merge v2.2.0）**: app 层模型/技能路由授权适配——`routers/models.py`、`routers/skills.py` 的 `resolve_model_authorization`/`authorize_model_use`/`resolve_skill_authorization` 增传 `platform_role`（新增 `authz.platform_role_for_request`：优先请求 `users_ext` 缓存身份，直连/测试回落 `system_role`，internal 投影 `None`→`default_role`），使上游 v2.2.0 模型可见性/使用与技能可见性过滤继续走本地 RBAC 平台身份；不新增 harness 差异，`services.py` 组合点不变（`CONFLICT_LEDGER.md` §14）。
- **Wave 3-a merge（2026-12-23，merge v2.2.0）**: `backend/app/gateway/services.py` 语义合并保留组合点 `_install_canonical_agent_bootstrap()` 调用不变（app 层，不新增 harness 差异）。验证：15 文件 py_compile + ruff pass；窄测试隔离副本（见 `CONFLICT_LEDGER.md` §13.3）。
- **Wave 2-d merge（2026-12-23，merge v2.2.0）**: `agents/lead_agent/agent.py::_assemble_lead_agent` 保留 `resolve_builtin_tool_overrides(None)` consult 与 `setup_agent` 覆盖；吸收上游 v2.2.0 bootstrap/main 双路径重建、`chat_model` 单次构造、`interaction_policy`/`skill_authorization`/`scheduler_capability`/`mcp_plugins`/`selected_child_model` 等新 API。验证：`test_agent_bootstrap_seam.py` 隔离副本除 gateway-import 子进程探针被批外 `app/gateway/app.py` UU 阻断外其余通过（随 318 项电池）；py_compile + ruff 通过。移除条件未满足 → **keep**。

- **文件**: `backend/packages/harness/deerflow/agents/lead_agent/agent.py`
  （`_assemble_lead_agent` 在懒加载 `deerflow.tools.builtins` 后 consult
  `resolve_builtin_tool_overrides` 覆盖 `setup_agent`）——与 PATCH-010 注册行
  共享文件（共享文件先例，不新增差异文件、不占预算）。
- **修改**: bootstrap 装配路径上，`setup_agent` 经
  `builtin_overrides.resolve_builtin_tool("setup_agent", setup_agent)` 解析；
  无 provider（或 provider 不管该名）时用上游 stock 工具（零行为变化），
  非覆盖名恒回退 default。注册方（contract 批 3 后唯一轨道）:
  `app/agentplatform/agent_bootstrap.py:install()`（gateway 组合点
  `app/gateway/services.py` 的唯一入口，调用点不变）经
  `set_default_builtin_tool_overrides` 注册
  `CanonicalBuiltinToolOverrides`（`setup_agent`→canonical 资源目录工具，
  其余 builtin 回退 default）；原改写
  `deerflow.tools.builtins.setup_agent` / `...setup_agent_tool.setup_agent`
  两处模块属性并在 tool module 挂 `get_session_factory` 的 legacy 轨已随
  contract 批 3（2026-10-13）移除；canonical 工具的 catalog session 缝统一
  为 `app.agentplatform.agent_bootstrap.get_session_factory`（模块命名空间，
  惰性读取；原经 tool module 挂载属性间接可达，树内无其它读取方，测试面
  无断裂）。
- **原因**: canonical setup_agent 此前靠导入期改写上游两个模块属性全局生效
  （02-M6 发现 3）；接缝化后覆盖决策发生在唯一消费点（lead-agent bootstrap
  装配的 builtin 绑定处）。桶语义选单 provider：builtin 是 host 单例，两个
  provider 争夺同名 builtin 是组合错误，注册期拒绝（同 #63 语义）。
- **上游替代方案**: 上游 `_assemble_lead_agent` 今日对 builtin 工具无任何覆盖
  缝（比对同 PATCH-039）；若上游提供等价 builtin 替换/覆盖扩展点并被采纳，
  本缝让位（见移除条件）。
- **测试**: `backend/tests/unit/agentplatform/test_agent_bootstrap_seam.py`
  （两轨子进程探针、install 幂等、覆盖解析合同、canonical 行为：空 soul 拒绝、
  默认 agent SOUL 文件写入、无 session factory 回退 agent store）、
  registry/loader/boundary 同 PATCH-039 行；真实 E2E 由
  `tests/test_setup_agent_http_e2e_real_server.py`（Real E2E lane）背书。
- **Owner**: 资源目录（canonical agent）域维护者
- **移除条件**: contract 批 3（2026-10-13）已移除 `agent_bootstrap.install()`
  的属性改写分支与 `IDEER_BUILTIN_TOOL_SEAM` 开关，本缝为唯一轨道；上游
  lead-agent 装配提供等价的 builtin 工具覆盖/替换扩展点并被采纳时移除。上游
  无对应缝（比对同 PATCH-039），候选 rider 见同文档。

### PATCH-042: harness 指导文档测试路径重指（#85 参考重指 sweep，票 91）

> **Retired 2026-12-22 (Wave 0-A, Decision 2)**：13 处测试路径重指回退——12 个文件恢复上游 v2.1.0 原文；混合文件 `agents/middlewares/AGENTS.md` 部分回退，仅保留 PATCH-050 `llm_response_timing` 与 PATCH-053 `read_marks` 文档行，残余差异登记为 PATCH-054。结构化注册表条目已移除，本节保留为历史记录。见 2026-12-22 巡检行。

- **文件**: harness 13 个域目录 `AGENTS.md`（`deerflow/` 根、`agents/middlewares/`、
  `community/tavily/`、`extensions/`、`mcp/`、`models/`、`persistence/migrations/`、
  `runtime/`、`sandbox/`、`skills/`、`subagents/`、`tools/`、`tracing/`）——上游
  文本引用根级 `tests/test_*.py` 布局，本仓 #85 将根级 553 个测试分层迁入
  `tests/{unit,integration,contracts}` 后这些引用失真，参考重指 sweep（提交
  `222925341`）将其指向分层规范路径。对应 CLAUDE.md 镜像同步重指，归属既有
  PATCH-035 注册行（共享文件先例，不新增差异文件、不占预算）。
- **修改**: 纯指导文档正文内的测试路径引用重指（如 `tests/test_x.py` →
  `tests/unit/<domain>/test_x.py`），不改任何语义、代码或配置；文档指纹已在
  `docs/governance/document-policy.json` 同一变更内刷新（票 91）。
- **原因**: 上游引用根级测试布局，#85 分层迁移后旧路径指向不存在或失义的文件；
  重指是指导文档在本地测试布局下保持正确的必要差异。
- **上游替代方案**: 上游 v2.1.0（`345f08be0`）保持根级测试布局，原引用在上游
  正确、无对应差异；若上游后续采用分层测试布局并被本仓同步吸收，重指随实际
  布局再收敛（见移除条件）。
- **测试**: `python3 scripts/check_documents.py`（0 findings）与
  `python3 scripts/sync_agent_guidance.py --check`（28 对镜像一致）覆盖全部
  13 个文件；#85 合并记录含 backend-standard lane 全绿（26734 passed）。
- **Owner**: 文档治理域维护者
- **移除条件**: 本体为上游轨规则文件（document-policy protected_files，指纹
  冻结），任何后续编辑须同一变更内刷新指纹并按本台账登记；上游采用与本仓
  一致的分层测试路径并被同步吸收时，重指随之失效移除。

### PATCH-043: harness 代码注释/docstring 测试路径重指（#85 参考重指 sweep，票 91）

> **Retired 2026-12-22 (Wave 0-A, Decision 2)**：docstring/注释重指回退——`subagents/acceptance_checks.py` 完整恢复上游原文；`skills/slash.py` 仅保留 PATCH-048 代码差异。结构化注册表条目已移除，本节保留为历史记录。见 2026-12-22 巡检行。

- **文件**: `skills/slash.py`、`subagents/acceptance_checks.py`——两文件
  docstring/注释引用的根级测试路径（如 `tests/test_slash_skill_contract.py`、
  `tests/test_auth.py`）随 #85 分层迁移失真，同 sweep（提交 `222925341`）重指
  为分层规范路径。
- **修改**: 仅注释与 docstring 内的测试路径文本重指，无可执行语义变化；上游
  绑定、导出面与运行时行为零改动。
- **原因**: 注释引用的测试文件已随 #85 分层迁移改址，保留旧路径会误导后续
  维护者与验证入口。
- **上游替代方案**: 上游 v2.1.0（`345f08be0`）根级测试布局下原路径正确，无
  对应差异；上游测试布局演进到与本仓分层一致并被同步吸收时随之移除。
- **测试**: `backend/tests/contracts/test_slash_skill_contract.py`、
  `backend/tests/unit/channels/test_slash_skills.py`、
  `backend/tests/unit/sandbox/test_acceptance_checks.py`（合同与导入面锁定两
  模块行为）。
- **Owner**: harness 上游同步维护者
- **移除条件**: 上游测试布局与本仓分层一致并被同步吸收时移除。

### PATCH-044（已退役 2026-12-23，Wave 1-b）: 定时任务关联历史执行会话（#176）

- **退役记录**: 上游 v2.2.0 的 `persistence/scheduled_tasks/sql.py` 原生吸收历史执行
  会话关联语义——`list_by_user_and_thread` 改为 `thread_id` OR `origin_thread_id` OR
  `ran_in_thread` EXISTS 匹配并返回 `thread_relation`/`thread_run` 标注，是本补丁本地
  EXISTS 增量的超集（本地 delta 仅该 EXISTS 查询）。Wave 1-b 合并（merge
  `v2.2.0` @ `58fc5bd5`）中该文件逐字采用上游版本
  （`git checkout v2.2.0 -- backend/packages/harness/deerflow/persistence/scheduled_tasks/sql.py`，
  对 v2.2.0 零差异）；Gateway 路由 `backend/app/gateway/routers/scheduled_tasks.py`
  自动合并后已消费 `thread_relation` 字段，模型层 `origin_thread_id` 与
  `run_number_expression` 均在上游版本内。本行已从结构化注册表移除，正文节按
  PATCH-001 退役先例保留为存档。`file_budget` 维持 66（62 代码 + 4 文档）不变：
  该文件对钉住基线 `345f08be0` 仍存在差异（上游 v2.2.0 自身修改了它，+395/-51），
  待 Wave 5 将 `upstream_baseline` 重锚至 `58fc5bd5` 后分配才重算为 65（61 代码 + 4 文档）。
  测试证据（上游布局 `tests/test_scheduled_task_router_behavior.py`、
  `tests/integration/test_thread_scheduled_tasks.py`、
  `tests/unit/scheduler/test_scheduled_task_repository.py`）见
  `docs/upgrades/deerflow-v2.2.0/MIGRATION_ACCEPTANCE_REPORT.md`。
- **原登记内容（历史存档）**: 文件 `persistence/scheduled_tasks/sql.py`；
  `list_by_user_and_thread` 在当前账号过滤内，以相关 EXISTS 查询纳入
  执行记录指向目标会话的任务。保持原有配置关联、排序和任务响应结构，不引入
  重复行，不改变调度、派发、任务状态或 Run/Thread 生命周期。
- **原因**: `fresh_thread_per_run` 不在任务配置中保存每次执行的会话 ID，原查询
  因而遗漏其生成的历史会话，Web 无法解释这些会话的定时任务来源。
- **上游替代方案**: 尚无 repository 查询扩展接口。Gateway 另做跨表查询会重复
  repository 的账号过滤和关联规则；仅按 last_thread_id 过滤仍会漏历史会话。
  此补丁统一已有只读查询的会话关联语义，不增加企业专属执行行为。
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run pytest
  tests/integration/test_thread_scheduled_tasks.py
  tests/unit/scheduler/test_scheduled_task_router_behavior.py -q`，50 passed。
  HTTP 集成覆盖历史新建会话、配置关联去重、跨账号隔离、读取权限及会话归属拒绝。
- **Owner**: scheduler/persistence maintainers
- **移除条件**: 上游提供等价的完整历史会话关联查询并被同步吸收，或提供可复用
  的 repository 查询扩展接口后迁移并移除此补丁。

### PATCH-046: lead agent 产品身份行（iDeer）

- **Wave 2-d merge（2026-12-23，merge v2.2.0）**: `agents/lead_agent/prompt.py` 保留 `DEFAULT_PRODUCT_IDENTITY = "iDeer"`、`{role_identity}` `<role>` 行（`AI agent platform assistant`）与 `product_identity` 参数；上游 v2.2.0 `interaction_policy` 三占位符/`bash_available`/`SYSTEM_PROMPT_TEMPLATE` 新内容与 `rendered_prompt` → `lead_prompt_overlay.apply` 尾链吸收；`apply_prompt_template` 签名并集（`skills_override`/`soul_override`/`requested_skill_name`/`interaction_policy`/`bash_available`），`role_identity`/`soul_override` 与 upstream overlay 兼容。验证：`test_lead_agent_prompt.py`/`test_lead_agent_edge_cases.py`/`test_lead_agent_prompt_additional_edge_cases.py` 等隔离副本 318 passed（2 项批外/上游新行为失败见 §11.4）；py_compile + ruff 通过。上游仍无产品身份配置项 → **keep**。

- **文件**: `backend/packages/harness/deerflow/agents/lead_agent/prompt.py`
- **修改**: `<role>` 行的产品身份与 `agent_name` 解耦：模板占位符 `{agent_name}`
  改为 `{role_identity}`，句式 `an open-source super agent` 改为
  `an AI agent platform assistant`；新增仅作用于该行的关键字参数
  `product_identity`（默认 `DEFAULT_PRODUCT_IDENTITY = "iDeer"`），渲染时取
  `agent_name or product_identity`。`agent_name` 仍驱动 SOUL 查找、
  `_build_self_update_section` 与 memory 作用域，自定义 agent 继续渲染自己的名字。
- **原因**: 默认工作台对话不携带 `agent_name`，系统提示词因此把助手固定介绍为
  "DeerFlow 2.0, an open-source super agent"。本产品以 iDeer 名称离线部署在内网，
  该身份与部署事实不符，且"open-source"措辞会诱导模型描述并不存在的公网检索、
  社区与在线服务能力。
- **上游替代方案**: 上游没有产品身份配置项。只用 SOUL.md 补充身份无法覆盖
  `<role>` 行（两处冲突时角色行更权威，模型表现不稳定）；把默认对话改为绑定
  同名自定义 agent 会改变产品入口与 run 语义。故保留最小补丁：只新增一个带
  默认值的参数，不改 `agent_name` 的任何既有语义。
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync pytest
  tests/unit/gateway/test_lead_agent_edge_cases.py tests/unit/gateway/test_lead_agent_prompt.py
  tests/unit/gateway/test_lead_agent_prompt_additional_edge_cases.py -q`（100 passed，含
  新加的身份行断言与 `product_identity` 覆盖用例）；
  `make test`（backend-standard）2026-12-12 跑 27248 passed / 237 skipped，仅有的两条
  环境性 flake（feishu 事件循环时序、lark-broker 本机代理对回环连接返回 502）与补丁
  文件无关——两者都不在本补丁修改的 `prompt.py` 上。
- **Owner**: agents 域维护者
- **移除条件**: 上游为系统提示词提供产品身份配置项，或把 `<role>` 默认值改为
  可配置身份时，迁移到该配置并删除此补丁。

### PATCH-047: Chat canonical run 冻结技能视图挂载（方向 A）

- **Wave 3-b merge（2026-12-23，merge v2.2.0）**: `backend/app/gateway/routers/threads.py` 语义合并保留线程删除的终端 run-skill-view 回收（`_run_skill_view_lifecycle()` + `cleanup_thread(thread_id, user_id=...)`，位于 run 行删除之前、fail-closed provider binding guard；上游 `await_drained(run_file_io(_delete_thread_data, ...))` 并入同一分支）；`DELETE /threads/{id}` 文件清理改走上游 drained file-io，本地回收顺序与 best-effort 语义不变（`CONFLICT_LEDGER.md` §14）。
- **Wave 3-a merge（2026-12-23，merge v2.2.0）**: `backend/app/gateway/services.py` 语义合并保留顶部 `_install_run_skill_view_resolver()` 调用与 `start_run` 的 `bind_canonical_run_subagent_scope()` canonical 运行栈（app 层）。
- **Wave 2-c merge（2026-12-23，merge v2.2.0）**: 本批覆盖的共享文件（`sandbox/tools.py`、`sandbox/local/local_sandbox_provider.py`、`community/aio_sandbox/aio_sandbox_provider.py`）与 Gate A 自动合并文件 `sandbox/middleware.py` 均完成三方复核——本地身份解析/冻结视图/挂载/只读查询条款全部保留，上游 v2.2.0 新行为吸收（`local_sandbox_provider.py` 吸收 `sandbox.environment` passthrough；`aio_sandbox_provider.py` 8 处冲突语义合并；`tools.py` ensure_sandbox_initialized sync/async 合并）。`sandbox/middleware.py` 自动合并并集审计：本地 `_resolve_sandbox_identity`/`RUN_SANDBOX_IDENTITY_RESOLVER`/`frozen_scope` 逻辑保留，上游 prewarm/authz/lease/network approval 更新保留（见 CONFLICT_LEDGER §10.3）。上游 v2.2.0 仍无同名 `sandbox/identity.py` 与 run-snapshot 契约 → **keep**（未来上游 2.3.0-dev 同名 collision 仍按记录观察）。验证：`test_sandbox_identity.py`、`test_ensure_sandbox_initialized.py`、`test_three_way_skills_mount_e2e.py` 等通过；`test_sandbox_middleware.py` 3 条 canonical 用例在隔离副本因上游 lease 新 live-client 校验与本地 stub `provider.get()->None` 不兼容失败，记入 §10.5 待定；py_compile + ruff 通过。
- **文件**: `backend/packages/harness/deerflow/sandbox/identity.py`、`backend/packages/harness/deerflow/sandbox/middleware.py`（新增差异）；共享 `backend/packages/harness/deerflow/sandbox/tools.py`、`backend/packages/harness/deerflow/sandbox/local/local_sandbox_provider.py`、`backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py`。
- **修改**: 新增中立运行期沙箱身份钩子 `RUN_SANDBOX_IDENTITY_RESOLVER` / `resolve_run_sandbox_identity`：仅当 embedder 已注册且 provider 声明支持 `supports_canonical_run_skill_view` 时，把 `(thread_id, runtime.context.run_id)` 解析为该 run 的 Chat canonical sandbox scope；middleware 与 lazy tool acquisition 使用同一身份，canonical Chat owner 跳过 legacy thread skill projection、eager acquire 并替换 checkpointed 旧 sandbox，subagent 保持继承/懒加载；tools 在冻结身份下复用 checkpointed sandbox 前通过 provider `sandbox_matches_identity` 校验，避免跨 run 误用。Local provider 对 run scope 跳过 legacy 投影、屏蔽 skills root 下静态/配置挂载、将 `/mnt/skills` 只读映射到 frozen view、user-data 映射回真实 thread 目录，并增加 `sandbox_matches_identity`；AIO provider 同语义解析 `(data_thread_id, frozen_view)`，将 `/mnt/skills` 根挂载转换为 host base 路径、抑制 user/integration skill 覆盖、在 acquire 复用/暖池前校验 frozen view 存在且非 symlink，并增加 `sandbox_matches_identity` 与 local-backend-only `supports_canonical_run_skill_view`。视图缺失/symlink fail-closed，保留 Workflow `canonical_run_*` 与 legacy Chat 原路径。 T3（2026-12-20，run-skill-view 终态回收）在同一补丁内为 `LocalSandboxProvider` 与 `AioSandboxProvider` 增加只读 `is_thread_bound(identity, *, user_id=None)` 查询：Local 检查 `_thread_sandboxes` 缓存 key/`local:<user>:<scope>` id；AIO 检查 `_thread_sandboxes`、`_active_sandbox_identity`/`_warm_pool_identity`、`_sandboxes`/`_sandbox_infos`/`_warm_pool`/`_local_teardown`/`_acquire_inflight` 与确定性 sandbox id（仅对进程内 memory ownership 做只读 peek，不发起阻塞 IO），供 app 侧 `ProviderSandboxBindingGuard` fail-closed 判断视图是否仍被活跃/暖池/缓存/teardown 沙箱绑定；不改动 acquire/release 行为。 T4（2026-12-20，run-skill-view 定时 TTL 兜底）在同一补丁内为 `sandbox/identity.py` 增加纯函数 `identity_references_run`，并在两个 provider 增加只读 `is_run_bound(run_key, *, user_id=None)`：扫描进程内 identity maps 中裸 run id、Workflow `canonical_run_<hex>_*` 与 Chat `chat_run_<hex>:*` 前缀外，复用它逐 identity 的 `_is_thread_bound_locked` 判定（含确定性 sandbox id/memory ownership peek）；缺 DB 行/thread id 的孤儿视图清理据此 fail-closed 保护绑定中的沙箱，不改动 acquire/release 行为。
- **原因**: 内网 canonical-only 部署 `resources/skills` 为扁平挂载，legacy SkillStorage 分类发现 0 个技能，Chat canonical run 的 thread skills_view 投影为空导致沙箱 `/mnt/skills` 为空；Chat 以 thread id 为 identity 时 resolver 不识别 canonical view。方向 A 让 Chat canonical run 挂载与 Workflow 同一份 `create_run_skill_view` 冻结字节，同时保留真实 thread `/mnt/user-data` 跨轮连续性。
- **上游替代方案**: 上游没有 canonical run frozen skill view/mount resolver 概念，也没有 run 身份→sandbox mount 的 pre-acquire hook；在 app 层复制 provider 挂载逻辑会绕过 harness 生命周期。保留中立 hook 注入，依赖方向仍为 app→harness。
- **测试**: `cd backend && PYTHONPATH=.:tests UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync pytest tests/unit/resources/test_run_skill_views.py tests/unit/resources/test_run_skill_view_lifecycle.py tests/unit/resources/test_resource_storage.py tests/unit/resources/test_canonical_sandbox.py tests/unit/gateway/test_run_skill_view_events.py tests/unit/gateway/test_canonical_agent_run.py tests/unit/gateway/test_gateway_services.py tests/unit/gateway/test_canonical_mode_legacy_name_run.py tests/unit/gateway/test_resources_api_skill_import.py tests/unit/runtime/test_gateway_run_recovery.py tests/unit/sandbox/test_aio_sandbox_provider.py tests/unit/sandbox/test_local_sandbox_provider_mounts.py tests/unit/sandbox/test_edge_cases_local_sandbox_provider.py tests/unit/sandbox/test_edge_cases_local_sandbox.py tests/unit/sandbox/test_three_way_skills_mount_e2e.py tests/unit/sandbox/test_sandbox_middleware.py tests/unit/sandbox/test_sandbox_middleware_edge_cases.py tests/unit/sandbox/test_edge_cases_sandbox_middleware_2.py tests/unit/sandbox/test_ensure_sandbox_initialized.py tests/unit/sandbox/test_sandbox_identity.py tests/unit/workflows/test_canonical_registry.py tests/unit/workflows/test_v2_store.py tests/unit/workflows/test_v2_worker.py tests/unit/workflows/test_workflow_worker_package.py tests/unit/workflows/test_workflow_view_cleanup.py tests/integration/workflows/test_v2_run_record.py tests/integration/api/test_threads_router.py tests/integration/api/test_canonical_run_skill_projection_e2e.py -q`：881 passed（2026-12-20，T3 新增 provider guard/终态事件/竞态/D1 scope 用例并入聚焦套件）；`tests/blocking_io` 146 passed（TEST_LANE_DURATION 27s, status=0）；`tests/integration/workflows/test_fault_zeroing_worker_runtime.py` + `test_fault_zeroing_entry_equivalence.py` 22 passed；ruff check/format 通过；`check_documents.py`、`check_upstream_patches.py` 通过。
- **Owner**: canonical-run / sandbox 域维护者
- **移除条件**: 上游提供等价 run-scoped sandbox identity/mount resolver 或 run-snapshot projection 契约并被采纳时，与 PATCH-012/021 同步移除。

### PATCH-048: canonical/frozen run 技能提示词、requested skill 与 slash 解析（D2）

- **Wave 2-d merge（2026-12-23，merge v2.2.0）**: 共享文件 `agents/lead_agent/agent.py`/`prompt.py` 语义合并完成。按 Decision 7 选项 A 随上游 #6935 彻底删除 `skill_tool_policy_middleware.py`（不复活死中间件）；`skills_override` 冻结闭包与 slash 激活保留（`SkillActivationMiddleware` 参数并集 `skill_authorization` + `skills_override`）；`prompt.py` 保留 `skills_override` 冻结技能渲染、`requested_skill_name` HTML 转义提示与 `get_skills_prompt_section` 冻结分支，吸收上游 `interaction_policy`/`bash_available` 新模板。直接测试同步：`test_frozen_skill_wiring.py` 移除 deleted-middleware 导入/策略用例/断言（保留冻结 prompt/slash 回归）。**后续更正（PATCH-057）**：PR #236 后修恢复了 `deerflow/skills/tool_policy.py` 与 `agent.py` 中 frozen-only 的 eager 过滤 `filter_tools_by_skill_allowed_tools(raw_tools, frozen.skills, always_allowed_tool_names=ALWAYS_AVAILABLE_BUILTIN_TOOL_NAMES)`（非 frozen 与 workflow 节点不受影响，见 PATCH-057 与 `test_frozen_agent_inputs.py::test_assemble_lead_agent_filters_tools_by_frozen_skill_allowed_tools`）。移除条件（上游 per-run 冻结技能快照输入）未满足 → **keep（收窄）**。验证：隔离副本 `test_frozen_skill_wiring.py` + `test_frozen_agent_inputs.py` 18 passed；py_compile + ruff 通过。JSON `paths` 暂保留 deleted path 至 Wave 5 重锚后重算。

- **Wave 2-b merge（2026-12-23，merge v2.2.0）**: `agents/middlewares/skill_activation_middleware.py` 以上游 v2.2.0 为基底语义合并——本地 `skills_override` 冻结闭包参数、`apply_offline_skill_policy` 离线过滤与 `build_snapshot_skill_registry` slash 索引保留于上游基底之上；override 非空时直接走冻结列表、不回退 legacy `SkillStorage`（冻结运行技能关闭语义保持）。上游 #6935 已删除 `skill_tool_policy_middleware.py`（Wave 2-a 维持删除、零再引入；本批文件 grep 零残留引用）。共享文件 `agents/lead_agent/agent.py`/`prompt.py` 仍 UU（后续批）。移除条件（上游提供 per-run 冻结技能快照输入）未满足 → **keep**。验证：py_compile + ruff 通过；窄测试被导入链 UU 阻断（见 CONFLICT_LEDGER §9）。
- **文件**: `backend/packages/harness/deerflow/agents/middlewares/skill_activation_middleware.py`（新增差异）；共享 `backend/packages/harness/deerflow/agents/lead_agent/agent.py`、`backend/packages/harness/deerflow/agents/lead_agent/prompt.py`（PATCH-010/041/046）、`backend/packages/harness/deerflow/skills/slash.py`。
- **修改**: `build_middlewares` / `_assemble_lead_agent` 增加可选 `skills_override` 并传入 `SkillActivationMiddleware` 与 `apply_prompt_template`（原 `SkillToolPolicyMiddleware` 已随上游 #6935 删除，frozen-only eager 工具过滤由 PATCH-057 `deerflow/skills/tool_policy.py` 承担）；`get_skills_prompt_section` 在 `skills_override` 非 `None` 时直接渲染该冻结列表的 `<available_skills>`（按 `available_skills` 过滤、跳过 legacy `SkillStorage` 与 disabled 扫描），deferred 模式沿用由同一列表构建的 `<skill_index>`/`describe_skill`；`apply_prompt_template` 的 `<requested_skill>` 提示在 deferred 模式改指 `describe_skill` 并对技能名做 HTML 转义。两个技能中间件在 `skills_override` 下从冻结列表解析 slash 激活与 active-skill 工具策略（读取冻结源 `SKILL.md`，不再访问 legacy storage / 报未安装或隔离失败），新增 `skills/slash.py::build_snapshot_skill_registry` 同时索引 D1 视图的 `custom/<alias>` 与根 `<alias>` 路径；`build_middlewares` 无 override 时保持原 legacy 行为。配套 app 侧改动（非 harness）：`runtime_adapter.py` 把 canonical Skill 适配为 harness Skill（容器路径 `/mnt/skills/custom/<alias>/SKILL.md`，与 D1 视图一致）并把 `requested_skill_name` 写入 `FrozenAgentInputs`，`canonical_agent_run_preparation.py` 将闭包选中的 preferred Skill 解析为其冻结技能名传入工厂。
- **原因**: D2 实测确认内网扁平 `resources/skills` 布局下 `LocalSkillStorage.load_skills()` 发现 0 个技能，canonical Chat run 的 system prompt 因而没有技能元数据（`<available_skills>` 为空且 `<requested_skill>` 未接线），模型不知道 `data-report` 存在；slash 激活与活动技能策略也依赖 legacy storage，扁平布局下 `/data-report` 报未安装、即使通过其他路径读到 SKILL.md 也会在策略层 fail-closed 清空业务工具。冻结运行只能暴露其快照闭包中的技能，不能让普通/legacy Chat 或未绑定技能泄漏进提示词。
- **上游替代方案**: 上游 `apply_prompt_template`/`get_skills_prompt_section` 与技能中间件只接受进程级 `SkillStorage` 目录发现，没有 per-run 冻结技能快照输入参数；在 app 层伪造 storage 会绕过 middleware 生命周期与 D1 的 run 视图契约。保留最小可选中性参数 `skills_override`（默认 `None` 即原行为），依赖方向仍为 app→harness。
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/agentplatform/test_frozen_skill_wiring.py tests/unit/agentplatform/test_frozen_agent_inputs.py tests/unit/agentplatform/test_runtime_adapter.py tests/unit/gateway/test_canonical_agent_run.py tests/unit/gateway/test_canonical_prep_single_pass.py tests/unit/gateway/test_canonical_mode_legacy_name_run.py tests/unit/gateway/test_skill_trigger_preferences.py tests/unit/gateway/test_lead_agent_prompt.py tests/unit/gateway/test_lead_agent_prompt_additional_edge_cases.py tests/unit/gateway/test_lead_agent_skills.py tests/unit/gateway/test_lead_agent_edge_cases.py tests/unit/gateway/test_middleware_release_policy.py tests/unit/gateway/test_agent_assembly_descriptor.py tests/unit/gateway/test_run_skill_view_events.py tests/unit/gateway/test_loop_detection_middleware.py tests/unit/gateway/test_loop_detection_config.py tests/unit/gateway/test_loop_detection_stop_reason.py tests/unit/channels/test_slash_skills.py tests/unit/skills/test_skill_describe.py tests/unit/skills/test_skill_catalog.py tests/unit/skills/test_skill_metadata_prompt_injection.py tests/unit/workflows/test_v2_agent_adapter.py tests/unit/workflows/test_canonical_registry.py tests/unit/workflows/test_v2_canonical_run.py tests/unit/workflows/test_file_roots.py tests/unit/workflows/test_workflow_view_cleanup.py tests/unit/models/test_lead_agent_model_resolution.py tests/unit/models/test_client.py tests/unit/gateway/test_harness_boundary.py tests/integration/api/test_canonical_chat_skill_prompt_e2e.py tests/integration/api/test_canonical_run_skill_projection_e2e.py -q`：892 passed（2026-12-20，含新 canonical 扁平布局 prompt/requested_skill/slash 集成用例与 loop_detection 阈值调查用例）；ruff check/format 通过；`check_documents.py`、`check_upstream_patches.py` 通过。
- **Owner**: canonical-run / skill 域维护者
- **移除条件**: 上游为提示词与技能中间件提供 per-run 冻结技能快照输入（或等价 run 快照技能投影契约）并被本仓采纳时，与 PATCH-010/047 同步移除。

### PATCH-049: loop_detection 警告区分停止新工作与 present_files 交付收尾（D3）

- **重开记录（2026-12-26，F3 / SPEC-M7）**: Wave 2-a 退役后复查发现上游 `_TOOL_FREQ_WARNING_MSG` 仍强令 `"Stop calling {tool_name} and wrap up now"` 且未告知 `{hard_limit}`，与 `config.intranet.yaml` 的 `bash` 45/65 预算及产物收尾契约冲突。本次恢复 `{count}/{hard_limit}` 预算提示与最小构建/校验收尾指引，同时保留上游 `_WRAP_UP_INSTRUCTIONS`（含 `write_file`/`present_files`）。

- **文件**: `backend/packages/harness/deerflow/agents/middlewares/loop_detection_middleware.py`（新增差异文件，原为上游 stock）。
- **修改**: 调整 identical-call 与 tool-frequency 两类 warn 的模型可见文案（`_WARNING_MSG`/`_TOOL_FREQ_WARNING_MSG` 与共享 `_DELIVERY_CLOSING_GUIDANCE`）：① 两类警告均移除笼统「Stop calling tools」，要求若本轮创建或修改了 `/mnt/user-data/outputs` 文件且尚未通过 `present_files` 呈现，必须在最终答复前调用一次 `present_files`（警告后仍被允许且必需）；② Layer-1 identical-call 继续严格禁止重复相同调用；③ Layer-2 tool-frequency 显式呈现 `{count}/{hard_limit}` 预算，停止探索与重复检查，并允许在到达 `{hard_limit}` 前完成进行中交付物的最小构建与校验收尾以落盘 `/mnt/user-data/outputs`。不修改全局检测/计数阈值、`LoopDetectionConfig` 默认值、hard-stop 剥离逻辑或 `worker.py` 交付校验；所有后续调用仍按既有规则计入各层计数并在硬上限触发 `FORCED STOP` 与 `stop_reason="loop_capped"`。
- **原因**: D2 复验（D3）中真实 data-report 整栈 run 在第 30 次 `bash` 调用触发 `tool_freq_warn=30`，旧警告使模型跳过 `present_files` 导致已产出报告被判失败；D3 复验尝试 3 又暴露产出前剩余缺口——第 30 次 `bash` 触发警告时工作区已完成分析与模板但尚未写入 `outputs/`，`_TOOL_FREQ_WARNING_MSG` 的「do not repeat this tool call」且未告知 `{hard_limit}` 让模型直接中止并输出空成功（0 outputs、0 artifacts）。修正后同时覆盖产出前最小构建校验收尾与产出后 `present_files` 交付收尾。
- **上游替代方案**: 上游 loop detection 没有感知交付收尾与产出前构建窗口的警告文案；在 app 层放宽 `worker.py` 交付校验、自动伪造 `present_files` 调用或提高全局 `tool_freq_warn` 会掩盖缺陷或削弱非 bash 工具循环保护。保留最小文案修复（配套内网部署模板 `config.intranet.yaml` 的 `bash` 覆盖与 `data-report` 技能批处理规范，均在 harness 外）；harness 不 import app，仅沿用既有 `/mnt/user-data/outputs` 与 `present_files` 平台约定，依赖方向不变。
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/gateway/test_loop_detection_middleware.py tests/unit/gateway/test_loop_detection_config.py tests/unit/gateway/test_loop_detection_stop_reason.py tests/unit/agentplatform/test_run_worker_delivery.py tests/unit/scripts/test_intranet_config_contract.py tests/unit/scripts/test_app_config_reload.py tests/unit/skills/test_data_report_offline.py tests/unit/models/test_model_factory.py tests/unit/resources/test_bundled_resources.py -q`：335 passed（2026-12-20，含产出前 tool_freq 警告最小构建校验+present_files 真实图路径、持续循环硬停不削弱、30/50 预算提示、内网 bash 45/65 覆盖契约、data-report 批处理规范及 model factory 思考配置契约）；ruff check/format 通过；`check_documents.py`、`check_upstream_patches.py` 通过。
- **Owner**: canonical-run / agent runtime 域维护者
- **移除条件**: 上游 loop detection 警告文案原生区分停止新工作与交付收尾（或上游交付契约不再要求警告后调用 `present_files`）并被本仓采纳时移除。

### PATCH-050: model 输出速度计时标注（TokenUsageMiddleware 单次调用耗时）

- **Wave 2-d merge（2026-12-23，merge v2.2.0）**: `token_usage_middleware.py` 冲突语义并集：本地 `_stamp_message_timing`/`_stamp_model_response_timing`/`_stamp_response_timing` 与 `wrap_model_call`/`awrap_model_call` 计时标注全保留；上游 v2.2.0 `_attribute_completed_subagent_usage`、`CompletedSubagentUsageMiddleware` 与 `_apply` 重构吸收（`_apply` 已改用共享 helper）；两侧行为并存。验证：隔离副本 `test_token_usage_middleware.py` 通过（318 项电池内）；py_compile + ruff 通过。上游仍无单次调用耗时/输出速度字段 → **keep**。

- **文件**: `backend/packages/harness/deerflow/agents/middlewares/token_usage_middleware.py`（新增差异文件，原为上游 stock）。
- **修改**: 在 `TokenUsageMiddleware` 覆写 `wrap_model_call` / `awrap_model_call`，以 `time.monotonic()` 测量单次模型调用耗时，并在返回的 AI 消息 `additional_kwargs.llm_response_timing` 写入 `{"version": 1, "duration_ms": int(...), "output_tokens": int(...)}`；仅当 `output_tokens > 0` 且 `duration_ms > 0` 时写入，支持 `ModelResponse`、`ExtendedModelResponse` 与裸 `AIMessage`，保留既有 `additional_kwargs`、`structured_response` 与 `command`，不修改原消息对象。
- **原因**: Chat token usage 需要展示每次模型调用的平均输出速度（tok/s）；模型消息自身只有 token 用量、没有调用耗时，无法计算速度。单次模型调用耗时只能在运行时 middleware 的 wrap 边界观测。
- **上游替代方案**: 上游 `TokenUsageMiddleware` 与 LangChain 模型响应元数据均不提供单次调用耗时字段；在 app 层再包一层模型或 middleware 会重复测量、绕过现有 `TokenUsageMiddleware` 装配生命周期，并使 streaming/非 streaming 路径分叉。保留最小 timing 标注并从消息 metadata 透传前端，harness 不 import app，依赖方向不变。
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/gateway/test_token_usage_middleware.py -q`：109 passed（2026-12-21，含 sync/async 计时标注、ExtendedModelResponse 与裸 AIMessage 元数据保留、无 output tokens 或零耗时跳过用例）；ruff check/format 通过；`check_documents.py`、`check_upstream_patches.py` 通过。
- **Owner**: chat / agent runtime 域维护者
- **移除条件**: 上游 `TokenUsageMiddleware` 或模型响应元数据原生提供单次调用耗时/输出速度字段并被本仓采纳时移除。

### PATCH-051: 摘要 fraction trigger `min_tokens` 保底下限与模型工厂 `max_tokens` 默认 16384（item 16）

- **Wave 2-e merge（2026-12-23，merge v2.2.0）**: `models/factory.py` 以上游 v2.2.0 为基底语义合并——保留本地 `from collections.abc import Mapping`、`_DEFAULT_MAX_TOKENS = 16384`、`_MIN_CONTEXT_WINDOW_FOR_DEFAULT_MAX_TOKENS`、`_should_apply_default_max_tokens`、`_profile_positive_int`、`_default_max_tokens_for_model`（已知 `max_output_tokens < 16384` 钳位 / `>= 16384` 保留原生 / 已知 `max_input_tokens <= 32768` 跳过）、`_apply_context_window_profile` 与构造后 `_apply_default_max_tokens(...)` 调用；吸收上游 v2.2.0 reasoning contract（`ReasoningContract`/resolve）、`_MODEL_METADATA_FIELDS`、thinking 模板深合并/vLLM 双拼写、`request_admission`、`use_responses_api`、`stream_chunk_timeout` 等新逻辑。验证（隔离副本，`CONFLICT_LEDGER.md` §12.4）：`test_model_factory.py` 并集 206 passed（含本地 PATCH-051 全部断言；wizard 2 条在 `scripts` PYTHONPATH 下通过）；上游根同名 179 passed + 2 wizard 环境项；py_compile + ruff pass。上游无 `fraction` 下限与 profile 感知默认 `max_tokens` → **keep**。

- **文件**: `backend/packages/harness/deerflow/config/summarization_config.py`、`backend/packages/harness/deerflow/agents/middlewares/summarization_middleware.py`、`backend/packages/harness/deerflow/models/factory.py`（3 个新增差异文件，原为上游 stock）。
- **修改**: ① `ContextSize` 新增 `min_tokens: int | None`（`strict=True`，仅允许 `type == "fraction"` 且正整数，拒绝 bool/float/字符串/非正数），`SummarizationConfig` 校验禁止在 `keep` 上设置 `min_tokens`，`/compact` 的 `ThreadCompactRequest.keep` 也显式校验拒绝；② `summarization_middleware.py` 新增 `_anchor_available_input_tokens` 与 `_resolve_fraction_min_tokens`，在既有 `_drop_unusable_fraction_clauses`（`#3103`）之后按 `max(int(max_input_tokens * value), min_tokens)` 解析 `fraction` 条款（128K→64K、200K→100K、1M→500K、100K→64K），当 `min_tokens >= available_input` 且比例阈值可用时降级回比例阈值，当 `fraction_threshold > available_input` 时钳位到 `("tokens", max(1, available_input))` 并打 WARNING（如 32000+显式 16384 → `("tokens", 15616)`；混合 `messages` 条款与单对象 trigger 均保留 OR/解析语义）；③ `models/factory.py` 新增 `_DEFAULT_MAX_TOKENS = 16384` 与构造后 profile 感知的 `_apply_default_max_tokens`：模型声明 `max_tokens`、未显式指定 `max_tokens`/`max_tokens_to_sample`/`max_completion_tokens`/`model_overrides`、非 Codex 时，读取构造后 provider `profile`，仅在无已知输出 profile 且已知 context/input 窗口 `> 32768` 时注入 16384（unprofiled `ChatAnthropic` 回退 4096/`ChatOpenAI` 默认不传）；已知 `max_output_tokens < 16384` 钳到该上限（旧 Claude 3.5 8192、GPT-4 Turbo 4096），已知 `max_output_tokens >= 16384` 保留模型原生上限不注入（Claude Sonnet 4 64000、Opus 4 32000，避免静默降配）；已知 context/input 窗口 `<= 32768`（`16385..32768` 及更小）跳过注入以保留输入可用空间、避免摘要几乎每轮触发；显式 per-model `max_tokens: 32768` 与显式配置完全优先，无 `max_tokens` 字段的 provider（Gemini 原生 `max_output_tokens`）跳过；`_anchor_profile_max_input_tokens` 排除 bool，`_resolve_fraction_min_tokens` 在非正窗口下把 clamp 目标与日志 effective threshold 统一为实际生效的 1；④ `config_version` 46→47 并同步 Helm 值/README，升级说明明确 `config-upgrade` 不递归合并列表型 `trigger` 需手工迁移。
- **原因**: LangChain `SummarizationMiddleware` 对 `trigger` 列表使用 OR 语义，无法用 `[fraction: 0.5, tokens: 64000]` 表达 `max(50% * context_window, 64K)`（会误在 1M 模型 64K 处压缩）；同时未携带 provider 输出 profile 的模型缺省输出上限不足（`ChatAnthropic` 对未知模型名回退 4096，`ChatOpenAI` 省略时不传该参数）会导致长报告/脚本写入截断及默认思考端点耗尽预算（item 15 / D3 根因）。但无条件注入 16384 会使已知输出上限较低的旧模型（Claude 3.5 8192、GPT-4 Turbo 4096）请求超限，把已知更高原生上限的模型（Claude Sonnet 4 64000、Opus 4 32000）静默降配，并把 16385..32768 小窗口的 `available_input` 挤到不可用、摘要阈值退化为几乎每轮触发；构造后按 provider profile 钳位/保留原生/跳过是安全兼容修复。
- **上游替代方案**: 上游 `SummarizationMiddleware` 不支持 `fraction` 保底下限，也不提供平台级 profile 感知的 `max_tokens=16384` 默认注入（含已知输出上限钳位与小窗口跳过）；在 `config.yaml` 单独写 OR `tokens: 64000` 会破坏 1M 模型行为，仅改示例 YAML 无法保护省略 `max_tokens` 的模型条目。保留最小 harness 补丁，无 app 层反向依赖。
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/gateway/test_summarization_middleware.py tests/unit/gateway/test_summarization_summary_text.py tests/unit/gateway/test_middleware_release_policy.py tests/unit/models/test_model_factory.py tests/unit/scripts/test_intranet_config_contract.py tests/unit/scripts/test_config_modules.py tests/unit/scripts/test_config_version.py tests/unit/scripts/test_app_config_reload.py -q`：513 passed, 1 warning in 16.46s；`tests/integration/api/test_threads_router.py -k compact`：5 passed；`tests/contracts`：750 passed, 22 warnings in 364.64s；ruff check/format 通过；`check_documents.py`、`check_doc_hygiene.sh`、`check_config_version.sh`、`check_upstream_patches.py --base 0d2cee9b8 --upstream-baseline 345f08be0` 通过。
- **Owner**: chat / agent runtime 域维护者
- **移除条件**: 上游 `SummarizationMiddleware` 原生支持 `fraction` 下限（floor）语义且模型工厂原生提供 profile 感知、带已知输出上限钳位与小窗口保护的 `>=16384` 输出默认上限并被本仓采纳时移除。

### PATCH-052: durable batch item fail-closed 工具范围与 metadata 有效 tool_groups

- **Wave 2-d merge（2026-12-23，merge v2.2.0）**: 共享 `agents/lead_agent/agent.py` run metadata 并集：保留本地 `effective_tool_groups` 求交写入（`_intersect_tool_groups` + `frozen.runner_tool_groups`），并吸收上游新增 `mcp_plugins` metadata 字段；上游 `tool_groups` 原始声明字段不覆盖本地有效求交契约（未来 RBAC actor 注记保留）。验证：`test_frozen_agent_inputs.py` 中 `test_frozen_lead_metadata_records_intersected_tool_groups`/`test_frozen_narrowed_runner_tool_groups_flow_to_task_subagent` 隔离副本通过（18 passed 内）；py_compile + ruff 通过。移除条件未满足 → **keep**。

- **文件**: `backend/packages/harness/deerflow/subagents/batch_service.py`（新增差异文件，原为上游 stock）；共享 `backend/packages/harness/deerflow/agents/lead_agent/agent.py`（PATCH-010/041/048）。
- **修改**: 在 `SubagentBatchService._execute_item` 的工具装配之后调用 `_fail_closed_batch_item_tools`：以空 `KnowledgeScope` 适配装配结果（经 `agentplatform_extension.knowledge.runtime_adapter.adapt_knowledge_tools`，缺失扩展包时按同一 `knowledge_search` 名称 fail-closed），移除 `knowledge_search` 并保持其他工具对象不变。Gateway 组合层（app 侧 `app/subagent_batches/service.py`，非 harness 差异）以 `bind_canonical_run_subagent_scope()` 包住每个 item 的 `_execute_item`，覆盖 poller/直接 `run_once`（harness 自带项同时覆盖 `SubagentRuntime`）。共享修改 `agents/lead_agent/agent.py` 的 run metadata 写入由声明 `agent_config.tool_groups` 改为求交后的 `effective_tool_groups`，使 `task_tool`/`batch_task_tool` 读取的子代理工具组与 runner 收窄一致，并在注释中记录：将来为 RBAC actor 配置 `tool_groups` 前必须保留本有效求交契约。
- **原因**: canonical Run 的 A1 fail-closed 绑定只覆盖 `_execute_run` 任务；durable batch item 在 gateway 启动期创建的 poller/子任务中装配，context 无该绑定，旧的 pending item 的 `execution_spec` 也不携带 scope，导致 batch 子代理拿到原始未适配 `knowledge_search`（P0 已实证复现）。e488 另使 frozen runner 收窄后的子代理从 metadata 读到未求交的声明工具组。
- **上游替代方案**: 上游 harness 的 batch service 不接入企业 run-scoped 工具范围契约，且 harness 不得 import app（`test_harness_boundary.py`）无法调用 app 侧 A1 绑定 helper；在 app 层只包 `start()` 会让启动期 task 继承绑定并遗漏直接 `run_once`/`SubagentRuntime`。故在批量 item 实际装配处复用现有共享扩展适配器实现同一空 scope 语义，并保留 Gateway 侧显式 A1 绑定。上游 lead agent metadata 仅记录声明组、无 runner 交集语义，本地 frozen 运行契约要求 metadata 反映有效交集。
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/gateway/test_subagent_batch_tool_scope.py tests/unit/agentplatform/test_frozen_agent_inputs.py tests/unit/gateway/test_subagent_batch_service.py tests/unit/gateway/test_subagent_runtime.py tests/unit/agentplatform/test_tool_assembler.py tests/unit/agentplatform/test_tool_assembly_concurrency.py tests/unit/gateway/test_services_behavior.py -q`：133 passed（2026-12-22 rebase 到 ddcd861e0 后复跑，含 canonical 绑定并发 batch 装配回归、直接 `run_once`/`SubagentRuntime` fail-closed、runner 收窄 metadata 流向 task 子代理、`tool_groups=None` 守卫；较原 132 多 1 条为 develop 侧 `test_tool_assembler.py` 新增用例）；ruff check/format 通过；`check_documents.py`、`check_upstream_patches.py` 通过。
- **Owner**: canonical-run / subagent runtime 域维护者
- **移除条件**: 上游 harness 的 batch 装配原生传播 run-scoped tool scope（或提供 per-item scope binding 扩展点）并被本仓采纳，且 lead metadata 原生表达 runner 交集后的有效 tool_groups 时移除。

### PATCH-053: read-before-write 读状态持久化（read_marks 通道）与 sandbox 缺文件日志降噪（item 17）

- **Wave 2-d merge（2026-12-23，merge v2.2.0）**: `agents/thread_state.py` 语义并集：保留本地 `_READ_MARKS_MAX_ENTRIES`/`ReadMark`/`merge_read_marks`、`ThreadState.read_marks` 通道与 `THREAD_STATE_REDUCER_FIELDS` 注册；吸收上游 v2.2.0 `tool_artifacts`/`tool_artifact_processed` 通道、`ArtifactEntry`/`merge_tool_artifacts`（cap 1000/trim_to）与 reducer 字段注册。`read_before_write_middleware.py` 导入并集（`TOOL_META_KEY` + `_READ_MARKS_MAX_ENTRIES`），本地 read_marks 捕获/release_policy/消息优先通道兜底全保留，上游 v2.2.0 新行为与字段吸收（未触上游 `READ_FILE_*`/`count_file_lines` 导入）。验证：隔离副本 `test_thread_state_reducers.py`（冲突测试并集适配）59 passed、`test_read_before_write_middleware.py` 通过（318 项电池内）；py_compile + ruff 通过。`test_context_compaction.py` 仍 UU（批外）。移除条件未满足 → **keep**。

- **Wave 2-b merge（2026-12-23，merge v2.2.0）**: `agents/AGENTS.md` 的本地文档行（AgentState 通道清单增 `read_marks`/`merge_read_marks` 描述）并入上游 v2.2.0 新版文档——文件与上游差异恰为该行（上游 v2.2.0 新增的 `tool_artifacts` 通道文档同步吸收）；代码侧 `thread_state.py`/`read_before_write_middleware.py` 仍 UU（后续批），本文档行的通道并集口径与 `thread_state.py` 的 read_marks×tool_artifacts 通道并集一致。文档性差异，无代码验证。
- **Wave 2-c merge（2026-12-23，merge v2.2.0）**: `community/aio_sandbox/aio_sandbox.py` 以上游 v2.2.0 为基底语义合并——本地缺文件日志降噪条款保留：`_MISSING_FILE_MESSAGE_HINTS` 与收窄后的 `_is_missing_file_error`（仅 `FileNotFoundError`/`OSError(errno=ENOENT)`/404 body 含缺文件提示降级 debug，其余 404 与 PermissionError 保持 ERROR），`read_file` 返回语义不变。上游 v2.2.0 自身改写同步吸收。上游无等价日志降噪 → **keep**。验证：py_compile + ruff 通过；`tests/integration/sandbox/test_aio_sandbox_edge_cases.py` 未在隔离副本运行（依赖后续批 UU 导入链），记录于 CONFLICT_LEDGER §10。
- **文件**: `backend/packages/harness/deerflow/agents/thread_state.py`、`backend/packages/harness/deerflow/agents/middlewares/read_before_write_middleware.py`、`backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox.py`、`backend/packages/harness/deerflow/runtime/context_compaction.py`、`backend/packages/harness/deerflow/subagents/builtins/bash_agent.py`、`backend/packages/harness/deerflow/subagents/builtins/general_purpose.py`（6 个新增差异文件，原与上游一致）与 `backend/packages/harness/deerflow/agents/AGENTS.md`（1 个文档差异文件，原与上游一致）。评审修复另触及 `extensions/ordering.py`（属 PATCH-033 文件面，非本补丁新增差异文件）。
- **修改**: ① `thread_state.py` 新增 `read_marks` 通道（`dict[str, ReadMark]`，`ReadMark = {path, hash}`）与 `merge_read_marks` reducer：`None`/空入参保留既有值，按 path 合并、畸形条目丢弃、以 key 为权威 path、刷新条目移至尾部，超过 `_READ_MARKS_MAX_ENTRIES = 256` 淘汰最旧条目；② `read_before_write_middleware.py` 新增 `before_model`/`abefore_model` → `_capture_read_marks(state)`：扫描携带 `READ_MARK_KEY` 的 ToolMessage，仅对变更/缺失条目发射 `{"read_marks": changed}`（无变化返回 `None` 不产生状态 churn）；`_latest_mark_hash` 保持消息 stamp 优先、`read_marks` 通道兜底（stamp 被摘要压缩移除后仍可按内容哈希校验）；`release_policy_parameters()` 追加 `read_marks_max_entries`；③ `aio_sandbox.py` 新增 `_is_missing_file_error`（`status_code == 404`、ApiError body 提示或错误文本含 `not found`/`no such file`），`read_file` 失败时缺文件降级为 debug 日志、其余错误保持 ERROR，返回值语义不变；④ `agents/AGENTS.md` 的 ThreadState 通道清单与 `subagents/builtins/general_purpose.py` 的 `<file_editing_workflow>` 补充结构化 Read Before Write 工具使用指引（lead_agent prompt 的同类指引属 PATCH-046 已登记面）。评审修复（2026-12-21，PR #218 复审 2 中 + 5 低）：⑤ 手动 `/compact` 同样持久化读标记——`runtime/context_compaction.py` 在构建压缩后消息列表后调用从中间件 `_capture_read_marks` 抽出的共享 helper `collect_read_marks`（校验非空 path+hash、同 path 取最后 stamp）收集压缩前读标记并随压缩状态写回（`read_marks` 走 `merge_read_marks` reducer），中间件 `_capture_read_marks` 重构复用同一 helper，手动压缩后门禁不再误判未读；⑥ `_is_missing_file_error` 按 errno 收窄：仅 `FileNotFoundError`、`errno.ENOENT` 的 `OSError` 与 body message 含缺文件提示（新 `_MISSING_FILE_MESSAGE_HINTS` 常量：`no such file`/`file not found`/`file does not exist`）的 404 判为缺文件降级 debug，其余 404（如 sandbox 不存在）与 `PermissionError` 等保持 ERROR，真实错误不再被静默；⑦ `extensions/ordering.py` 登记 `OrderingConstraint(outer=ReadBeforeWriteMiddleware, inner=DeerFlowSummarizationMiddleware)` 排序不变量（PATCH-033 文件面）；⑧ `subagents/builtins/bash_agent.py` 补 Read Before Write 指引条目，与 `general_purpose.py` 口径对齐；⑨ 文档同步：`backend/docs/development-reference.md`（ThreadState 字段增 `read_marks`、reducer 增 `merge_read_marks`、middleware spine 插入 ReadBeforeWrite 为第 8 项并重排后续编号）与 `backend/docs/summarization.md`（Summarization Flow 增第 8 步 Read Mark Durability）；⑩ 测试补齐：`test_context_compaction.py` 增"手动压缩携带读标记 + 真实变更图门禁放行"用例与无 churn 写回断言，`test_aio_sandbox_edge_cases.py` 补 FileNotFoundError/errno.ENOENT/404 空 body/PermissionError 边界，`test_subagent_prompt_security.py` 增 bash prompt 锚点，`test_extension_ordering.py` 增新约束声明，`test_middleware_release_policy.py` 增 release policy 声明。
- **原因**: read-before-write 门禁的读标记只存在于对话消息流（ToolMessage stamp）中，摘要压缩（summarization compaction）删除被标记的 ToolMessage 后门禁误判"未读文件"并阻断合法写入；同时 AIO sandbox `read_file` 对不存在的文件（agent 探索性读取属正常行为）一律打 ERROR 日志，产生大量噪音。
- **上游替代方案**: 上游 `ThreadState` 无读状态持久化通道，上游摘要压缩不保留 middleware 读状态，上游 `aio_sandbox.read_file` 对所有读失败打 ERROR 且无缺文件判别。把读标记持久化进 thread state 通道是最小 harness 补丁：消息 stamp 继续优先、压缩后通道兜底，`merge_read_marks` 保证 reducer 语义确定性；日志降噪仅调整级别不改变返回契约；无 app 层反向依赖。
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/runtime/test_context_compaction.py tests/unit/runtime/test_thread_state_reducers.py tests/unit/sandbox/test_read_before_write_middleware.py tests/integration/sandbox/test_aio_sandbox_edge_cases.py tests/unit/extensions/test_extension_ordering.py tests/unit/gateway/test_middleware_release_policy.py tests/unit/gateway/test_subagent_prompt_security.py tests/unit/gateway/test_lead_agent_prompt.py tests/integration/api/test_replay_golden.py -q`：302 passed in 13.27s（2026-12-21 评审修复运行：270 聚焦——含 `merge_read_marks` reducer、门禁 capture/无 churn/通道兜底/消息优先、自动与手动压缩端到端"标记被压缩但 `read_marks` 持久且门禁放行"、真实变更图门禁复核、aio_sandbox errno/404/PermissionError 边界与日志级别、bash/lead/subagent prompt 锚点、ordering 约束与 release policy 声明；另 32 为 lead-agent prompt 与 replay golden，golden 稳定无需再生成）；ruff check/format 通过；`check_documents.py`、`check_upstream_patches.py` 通过。首轮（item 17）backend-standard lane 27923 passed / 237 skipped status=0。
- **Owner**: chat / agent runtime 域维护者
- **移除条件**: 上游原生提供可跨压缩持久化的读状态（或 read-before-write 门禁）并被本仓采纳，或门禁整体迁移至扩展层时移除。

### PATCH-054: agents/middlewares/AGENTS.md 残余差异（PATCH-050/053 功能文档行）

- **Wave 2-b merge（2026-12-23，merge v2.2.0）**: 残余两行（第 22 条 TokenUsageMiddleware `llm_response_timing`、第 13 条 ReadBeforeWriteMiddleware `read_marks`）并入上游 v2.2.0 新版文档正文：两行均在上游新表述之上保留本地功能描述（上游新增的 subagent usage 归属文本、上游改写后的 mark 描述一并吸收），文件与上游差异仍恰好为这两行——本行残余口径继续有效 → **keep**。文档性差异，无代码验证。
- **文件**: `backend/packages/harness/deerflow/agents/middlewares/AGENTS.md`（Wave 0-A 残余差异文件）。
- **修改**: 2026-12-22 Wave 0-A Decision 2 部分回退：3 处 #85 测试路径重指（原 PATCH-042 归属）恢复上游 v2.1.0 原文；保留两条功能文档行——第 20 条 TokenUsageMiddleware `llm_response_timing`（PATCH-050，提交 `c76beeecd`）与第 11 条 ReadBeforeWriteMiddleware `read_marks` 通道文档（PATCH-053，develop `802a29ec1`）；文件与上游的差异恰好为这两行。document-policy protected 指纹与 baseline_delta head 哈希在同一变更内刷新（head_lines 126 不变，inventory 行为冻结基线快照不改写）。
- **原因**: Decision 2 要求 harness 指导文档回归上游原文。本文件为混合文件（PATCH-042 重指 + PATCH-050/053 功能文档）：整体回退会抹除 document-policy baseline_delta 已登记的 PATCH-050/053 文档（超出 Decision 2 范围）；把归属转移给 PATCH-050/053 须改动其他 PATCH 条目（票面禁止）。故将残余差异登记为新行并保持 open，直至移除条件满足。本行编号原拟 052，因 develop 的 item 47 P0（durable batch 工具范围）与 item 17（read-before-write）评审已先行占用 PATCH-052/053，合并 develop（`5829dd520`）时顺延为 054。
- **上游替代方案**: 上游 v2.1.0 原文不含 llm_response_timing/read_marks 文档行（两项能力均为本地 fork 功能，上游 middleware 指南无对应文档）；上游后续原生提供等价文档并被本仓同步吸收，或文档行随功能一并移除时，本差异随之消失。
- **测试**: `python3 scripts/check_documents.py`（0 findings；指纹/baseline_delta 校验）与 `python3 scripts/check_upstream_patches.py --base 5829dd520cf28fb1cf95d233d84225c58bb78464 --head HEAD --upstream-baseline 345f08be00c8a9495079b732a39b46aa9af1584e`（68 文件预算内、无 findings）；`python3 scripts/sync_agent_guidance.py --check`（8 对非 harness 镜像一致）。
- **Owner**: 文档治理域维护者（与原 PATCH-042/043 owner 同域）
- **移除条件**: 上游原生提供等价 TokenUsageMiddleware/ReadBeforeWriteMiddleware 文档并被本仓同步吸收，或 PATCH-050/053 文档行随功能移除时，本行退役。
### PATCH-055: 离线技能过滤统一与扁平技能目录发现（Wave 0-F / item 60）

- **Wave 3-b merge（2026-12-23，merge v2.2.0）**: `backend/app/gateway/routers/skills.py` 以上游 v2.2.0 为基底——`_load_user_skills`、`_read_custom_skill_response` 的 worker 线程加载路径与 `update_skill` 存储加载均保留 `apply_offline_skill_policy(...)` 包裹；新增上游 `_drain_skill_mutation`/`_publish_skills_cache_reset` 与可见性过滤 `_filter_visible_skills`（传 `platform_role`）并保留 `/skills`、`/skills/custom`、`/skills/{name}` 的过滤；无 harness 差异变化（`CONFLICT_LEDGER.md` §14）。
- **Wave 2-d merge（2026-12-23，merge v2.2.0）**: `agents/lead_agent/prompt.py` 共享文件合并完成——本地离线技能过滤条款保留（`apply_offline_skill_policy` 应用于 `get_cached_enabled_skills` / `get_enabled_skills_for_config` 缓存与返回路径及冻结/legacy `get_skills_prompt_section`、`skills_override` 分支）；上游 v2.2.0 `owner_is_managed` user-scoped 直取路径、`SKILLS_CACHE_RESET_MARKER` 跨副本缓存失效与 `interaction_policy` 新模板吸收；`get_enabled_skills_for_config` 早退路径依赖 `SkillStorage.load_skills` 统一离线过滤（`UserScopedSkillStorage` 经 super 调用）。`skill_tool_policy_middleware.py` 已随上游 #6935 删除且未再引入；**后续更正（PATCH-057）**：`deerflow/skills/tool_policy.py` 与 `agent.py` 中的 frozen-only eager 过滤（传入 `always_allowed_tool_names=ALWAYS_AVAILABLE_BUILTIN_TOOL_NAMES`）已在 PR #236 后修恢复，仅作用于 canonical frozen run（见 PATCH-048/057）。验证：隔离副本 `test_frozen_skill_wiring.py`（18 passed 含离线/扁平布局）与 prompt 电池通过；py_compile + ruff 通过。移除条件未满足 → **keep（收窄）**。

- **Wave 2-b merge（2026-12-23，merge v2.2.0）**: `skills/storage/skill_storage.py` 与 `skills/AGENTS.md`（Loading 文档行）以上游 v2.2.0 为基底语义合并——本地 `skill_network_is_offline`/`skill_requires_internet`/`apply_offline_skill_policy`/`flat_public_skill_files` 及调用点（`load_skills` 扁平 PUBLIC 最低优先级源、统一离线过滤）保留于上游基底之上；`skills/projection.py`（PATCH-030 共享）同步支持扁平布局与 `network_offline` 签名；`skill_activation_middleware.py` 在 legacy 与冻结路径均复用同一离线策略（见 PATCH-048）。上游 #6935 删除 `skill_tool_policy_middleware.py` 后本补丁文件清单中该文件退出差异集（Wave 2-a 维持删除）。移除条件（上游提供网络模式技能过滤/扁平发现/run 级技能策略输入）未满足 → **keep**。验证：py_compile + ruff 通过；`test_skill_storage.py`（干净测试）被真树导入链 UU 阻断，本批未能实跑，记录于 CONFLICT_LEDGER §9。
- **文件**: `backend/packages/harness/deerflow/skills/storage/skill_storage.py`（新增差异文件，原为上游 stock）；`backend/packages/harness/deerflow/skills/AGENTS.md`（Wave 0-A 恢复上游原文后，本票 Loading 行使其重新成为文档差异文件）；共享 `backend/packages/harness/deerflow/skills/projection.py`（PATCH-030）、`backend/packages/harness/deerflow/agents/lead_agent/prompt.py`（PATCH-010/046/048）、`backend/packages/harness/deerflow/agents/middlewares/skill_activation_middleware.py`、`backend/packages/harness/deerflow/skills/slash.py`（PATCH-048）。
- **修改**: 在 `SkillStorage` 基类新增单一离线技能过滤策略 `apply_offline_skill_policy`（`requires-internet: true` 技能在 `IDEER_NETWORK_MODE=offline` 时从 `load_skills()` 过滤；读取 frontmatter 并兼容已带 `requires_internet` 字段的 Skill），以及扁平布局发现 `flat_public_skill_files`（把 `<skills-root>/<name>/SKILL.md` 直接目录作为最低优先级 `PUBLIC` 技能，跳过分类目录/隐藏目录与嵌套包）。`load_skills()` 统一调用两者；`projection.py` 的 public 源扫描/签名与 `_load_public_skills` 同步支持扁平布局与离线过滤，签名加入 `network_offline` 与扁平目录树；`prompt.py`、`skill_activation_middleware.py` 与 `slash.py` 在 legacy 和冻结路径都复用同一策略过滤 `<available_skills>`/slash 候选。app 层删除无生产引用的 `EnterpriseSkillStorage`/`EnterpriseUserScopedSkillStorage` 行为孤岛，但保留一个版本周期的弃用别名 `EnterpriseSkillStorage`（`LocalSkillStorage` 薄子类，首次实例化打一次性弃用告警）——存量部署从旧 `config.example.yaml` 安装的 `config.yaml` 仍钉 `use: app.agentplatform.skills.storage:EnterpriseSkillStorage`，直接删类会让 `resolve_class` 升级即 ImportError；别名继承基类统一离线策略，行为与默认 storage 完全一致；`config.example.yaml` 与 `backend/docs/CONFIGURATION.md` 同步迁移说明（下一个配置升级周期移除 `use:` 行）；`/api/skills` 直接复用 `apply_offline_skill_policy`，canonical `/api/resources` 列表/读取与 `resolve_dependency_closure` / `CanonicalResourceLoader` / `runtime_adapter` 统一在 `is_offline()` 时过滤或阻断需要联网的技能。`skills/AGENTS.md` 的 Loading 行补充离线过滤与扁平 `resources/skills` 发现说明。
- **原因**: 旧路径（`EnterpriseSkillStorage`/legacy `SkillStorage`）过滤离线技能，而 canonical `/api/resources`、canonical frozen closure 与内网扁平挂载下的 legacy prompt/slash 路径未统一门禁，导致 offline 模式仍可列出/选择/注入需要联网技能（如 `image-generation`）；同时 `config.intranet.yaml` 的 `/app/skills` 是扁平 `resources/skills`，legacy storage 只扫描 `public/custom` 子目录而发现零技能，造成 `/` 建议与后端 slash 解析目录分裂。
- **上游替代方案**: 上游 `SkillStorage` 没有按网络模式过滤与扁平技能根发现契约；在 app 层再复制一套 enterprise storage 子类或把策略下沉到每个路由会继续双轨漂移。harness 不 import app，策略仅读取既有 `IDEER_NETWORK_MODE` 约定，因此保留单一策略函数的最小 harness 补丁。
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/skills/test_skill_storage.py tests/unit/skills/test_skills_loader.py tests/unit/skills/test_skill_projection.py tests/unit/agentplatform/test_frozen_skill_wiring.py tests/unit/gateway/test_lead_agent_prompt.py tests/unit/gateway/test_resources_api.py tests/unit/gateway/test_canonical_agent_run.py tests/unit/gateway/test_canonical_prep_single_pass.py tests/unit/resources/test_published_reader.py tests/unit/skills/test_user_scoped_skill_storage.py tests/unit/resources/test_canonical_sandbox.py tests/integration/api/test_canonical_chat_skill_prompt_e2e.py tests/unit/agentplatform/test_enterprise_storage_compat.py -q`：270 passed, 6 warnings in 17.62s（2026-12-22 合并 develop 3305b33b1 后复跑，含 develop 侧 read-before-write prompt 新用例与 3 条旧配置兼容别名回归；覆盖离线 canonical list/read/prepare 阻断、flat storage/projection/slash 解析、prompt `<available_skills>` 不注入 image-generation、online 保持可见、旧 `use:` 钉扎 resolve 成功且别名转发统一策略）；ruff check/format 通过；`tests/blocking_io` 149 passed（合并后复跑）；`check_documents.py`、`check_upstream_patches.py` 通过。
- **Owner**: skill / canonical-run 域维护者
- **移除条件**: 上游提供等价的网络模式技能过滤、扁平 `resources/skills` 发现与 run 级技能策略输入并被本仓采纳时移除。


### PATCH-056: 持久层迁移链 v2.2.0 rejoin 修订与链指引（Wave 1-b）

- **文件**: `backend/packages/harness/deerflow/persistence/migrations/versions/20261223_rejoin_upstream_v220.py`（新增文件，无前向 DDL 的合并修订）；`backend/packages/harness/deerflow/persistence/migrations/AGENTS.md`（链枚举与清单语义合并）。
- **修改**: 上游 v2.2.0 将 runtime 迁移链线性扩展至 `0048_extension_execution_leases`，与本地控制面链（`20261001_rejoin_upstream_line` 之后续推）分叉；Wave 1-b 吸收上游 0026..0048 共 23 个迁移入统一链，并新增前向 no-op 合并修订 `20261223_rejoin_upstream_v220.py`（`down_revision = ("20261027_connectors", "0048_extension_execution_leases")`）恢复单头；`migrations/AGENTS.md` 同步链枚举与清单语义。forward-only：不改写任何已部署历史修订、不 restamp 数据库。
- **原因**: 单头断言要求一条前向合并修订把两条 post-sync 链重新合流；基线重锚 v2.2.0 后这两个文件进入 harness 差异集，若无登记即成未登记差异。
- **上游替代方案**: 上游保持 runtime 链线性、无本地控制面链，故无合并修订与采纳机制；合并修订本身为永久链历史（与 PATCH-015 的 `20261001_rejoin_upstream_line` 先例同口径）。
- **测试**: `PYTHONPATH=backend/packages/harness alembic -c backend/packages/harness/deerflow/persistence/migrations/alembic.ini heads` 单头 `20261223_rejoin_upstream_v220 (head)`（Wave 1-b `MIGRATION_ACCEPTANCE_REPORT.md`，会话末冲突解决后复验）；`tests/unit/persistence/test_unified_chain_adoption.py` + `tests/integration/persistence/test_migration_schema.py`（Wave 5-b 合并树证据复跑，`dev-log/wave5b-audit/evidence/`）。
- **Owner**: persistence migration maintainers
- **移除条件**: 上游原生表示两条历史链、或无已部署数据库需要采纳 restamp 路径时移除；合并修订本身为永久链历史。


### PATCH-057: 冻结技能 eager 工具过滤恢复（skills/tool_policy.py）

- **文件**: `backend/packages/harness/deerflow/skills/tool_policy.py`（新增文件，v2.2.0 无此文件）；`agents/lead_agent/agent.py` 的 frozen-only 调用归既有条目（PATCH-010/041/048），本条只归属新文件。
- **修改**: 恢复 develop 的 `deerflow.skills.tool_policy`：`allowed_tool_names_for_skills` 取已加载技能工具权限的并集（无技能或任一绑定技能未声明 `allowed-tools`（`None`）时返回 `None` 保持 allow-all，避免单个窄权限技能误裁同智能体无限制兄弟技能的核心工具；仅当全部绑定技能均显式声明时取并集，Issue #257），`filter_tools_by_skill_allowed_tools` 按该并集（加框架内置白名单 `describe_skill`/`read_file`/`review_skill_package`/`tool_search`）过滤工具列表；`_assemble_lead_agent` 在非 bootstrap 的 frozen 路径上对 `frozen.skills` 提前过滤 `raw_tools`，workflow 节点与非 frozen run 不受影响。
- **原因**: 合并 v2.2.0 时丢失了 develop 的冻结技能工具策略（上游 #6935 删除 `skill_tool_policy_middleware.py`/`skills/tool_policy.py` 消费后，allowed-tools 降为兼容元数据）；canonical frozen run 携带技能 `allowed-tools` 时必须在装配期 eager 过滤——已安装的工具若不在冻结资源闭包的技能授权内不应可执行。`test_frozen_skill_eager_filtering_divergence_is_declared` 钉住 frozen eager 过滤与 workflow 节点不 eager 过滤的分歧。
- **上游替代方案**: 上游 v2.2.0 无 per-run 冻结技能快照的工具过滤契约（allowed-tools 仅作兼容元数据，工具权限由 tool_groups/authz 管控），无等价物可采纳；在 app 层复制过滤会绕过 harness 装配期工具面，造成 frozen 闭包与实际可执行工具漂移。
- **测试**: `UV_CACHE_DIR=/tmp/deer-flow-uv-cache timeout 600 backend/.venv/bin/pytest backend/tests/unit/workflows/test_tool_entry_parity.py backend/tests/unit/tools/test_skill_policy_deferred_discovery.py backend/tests/unit/gateway/test_lead_agent_skills.py -q`：35 passed in 6.56s（含 `test_frozen_skill_eager_filtering_divergence_is_declared`）。
- **Owner**: canonical-run / skill 域维护者
- **移除条件**: 上游提供 per-run 冻结技能快照的工具过滤契约（或 allowed-tools 过滤被上游原生采纳）并被本仓采纳时移除。

### PATCH-061: 受限沙箱网络模式强制校验 x86-64 宿主机架构（community/aio_sandbox/local_backend.py）

- **文件**: `backend/packages/harness/deerflow/community/aio_sandbox/local_backend.py`（新增差异文件，原与 v2.2.0 一致）。
- **修改**: 在 `LocalContainerBackend._require_restricted_network_support()` 既有 Docker Engine >= 28 校验之后，新增 `docker info --format '{{.Architecture}}'` 校验，仅接受 `x86_64`/`amd64`；不可达、为空或非 x86-64 架构立即抛出含修复指引的 `RuntimeError`（不静默降级或放行）。
- **原因**: Issue #252（M0 P0-1）锁定本周期离线交付基线为 x86-64 + Docker Engine >= 28。受限沙箱会挂载仅含 x86-64 架构的内置二进制（如 `officecli`）；仅检查 Docker 主版本无法阻止在 ARM64 主机上延后至首次工具调用才报 `Exec format error`。
- **上游替代方案**: 上游 `local_backend.py` 仅校验 Docker Engine >= 28，不限制宿主机架构；待本仓交付基线支持多架构（含 ARM64 二进制与镜像矩阵）或上游提供可插拔平台前置校验缝时移除。
- **测试**: `UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv --directory backend run --no-sync pytest tests/test_aio_sandbox_local_backend.py -k "not real_traffic and not live" -q`（含 `test_restricted_network_requires_x86_64_docker_host[aarch64|arm64|armv7l|]` 与 `test_restricted_network_accepts_docker_engine_28_on_x86_64`）：290 passed（含 `test_intranet_config_contract.py`）。
- **Owner**: sandbox / offline-delivery 维护者
- **移除条件**: 离线交付基线扩充为多架构（如提供 ARM64 `officecli` 与全套 ARM64 镜像验证）或上游提供可配置的平台前置校验钩子并被本仓采纳时移除。


### PATCH-058: extension-api 本地契约扩展（STD-L1 纳入监管）

- **文件**: `backend/packages/extension-api/deerflow_extension_api/__init__.py`、`backend/packages/extension-api/deerflow_extension_api/contracts.py`。
- **修改**: 在上游扩展契约包导出并声明企业/宿主扩展缝协议与数据类型：`RunEvidenceEnvelope`、`RuntimeEvidenceHooks`、`get_runtime_evidence_hooks`/`set_runtime_evidence_hooks`（PATCH-002/005/024 证据边界）、`ToolContributor`（工具贡献协议）、`ToolScopeAdapter`/`SubagentMiddlewareSource`/`BuiltinToolOverrides`（PATCH-039/040/041 宿主单 provider 接缝）以及 `ExtensionRegistry` 上对应的可选注册协议方法（`tools`/`tool_scopes`/`subagent_middlewares`/`builtin_tools`/`runtime_evidence`）。
- **原因**: iDeer 在 `deerflow_extension_api` 上增加了若干宿主-扩展契约协议以支持可逆扩展边界，但此前 `scripts/check_upstream_patches.py` 仅扫描 `backend/packages/harness/deerflow/`，导致 `extension-api` 的本地改动脱离台账与门禁监管（STD-L1，与早先 `PATCH-037` 盲区同源）。
- **上游替代方案**: 上游 `v2.2.0` 的 `deerflow_extension_api` 未包含上述 evidence envelope、runtime evidence hooks 或单 provider host seam 协议；在 `agentplatform-extension` 内私造协议会导致 harness 反向依赖企业包。故保留最小协议扩充并纳入 `check_upstream_patches.py` 监管。
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/extensions/test_extension_api_contracts.py tests/unit/extensions/test_extension_registry.py tests/unit/extensions/test_extension_loader.py -q -p no:cacheprovider`：110 passed in 7.26s（2026-12-26，F7）。
- **Owner**: extension-api / platform-boundary 维护者
- **移除条件**: 上游 `deerflow_extension_api` 原生提供等价的 runtime evidence hooks 与宿主接缝协议并被本仓采纳时移除。
### PATCH-059: 内置插件目录 setup 文案品牌收敛（capabilities/builtin.json）

- **文件**: `backend/packages/harness/deerflow/capabilities/builtin.json`（新增差异文件；对应前端静态镜像 `frontend/src/core/capabilities/builtin.demo.json` 同步更新，不计入 harness 预算）。
- **修改**: 将 5 个内置插件（`web-search`、`web-fetch`、`exa`、`firecrawl`、`browser-automation`）的 `setup.en-US` 与 `setup.zh-CN` 文案中的上游品牌 `"DeerFlow"` 替换为产品名 `"iDeer"`（不改写展示层归一化逻辑，在数据源头收敛）。
- **原因**: R2 审查 SPEC-M13 指出 `/workspace/capabilities/plugins` 直接渲染 `builtin.json` 中的 5 条 `"DeerFlow"` setup 文案，违反产品 UI 不得残留上游品牌硬编码的规范。
- **上游替代方案**: 上游 `builtin.json` 默认使用 `"DeerFlow"` 品牌名，无产品品牌注入参数；在前端 `plugin-gallery.tsx` 做正则字符串替换属于展示层补丁，会掩盖数据源头且造成前后端目录契约不一致，因此选择在源头登记最小 harness 补丁。
- **测试**: `cd frontend && pnpm rstest run tests/unit/core/api/static-mode.test.ts`：15 passed（校验 `builtin.demo.json` 与 `builtin.json` 除前端已过滤的上游 `source` URL 外一致，且不含 `"DeerFlow"` setup 文案）。
- **Owner**: frontend / capability-center 维护者
- **移除条件**: 上游为能力目录 `setup` 文案提供产品名占位符/模板参数，或目录迁出 harness 时移除。
### PATCH-060: 技能 allowed-tools 列表/字符串统一归一化（skills/parser.py）

- **文件**: `backend/packages/harness/deerflow/skills/parser.py`（既有上游文件，v2.2.0 仅在字符串形式做可移植别名归一化）。
- **修改**: 移除 `parse_allowed_tools` 中 `normalize_tools` 对 YAML 列表分支的跳过，使列表与空格分隔字符串两种声明形式均通过 `_normalize_unscoped_allowed_tool` 统一将已知可移植别名（`Read`/`Write`/`Edit`/`Glob`/`Grep`/`Bash`/`WebFetch`/`WebSearch`）映射为 DeerFlow 运行时工具名，同时保留带括号作用域模式（如 `Bash(tvly *)`）和自定义/MCP 工具名原样。`app.agentplatform.resources.skill_parser.parse_allowed_tools` 保留 Ticket 42 的标量字符串拒绝契约（仅接受 YAML 列表），并委托本函数完成元素校验与可移植别名归一化。
- **原因**: Issue #257（P0-10）发现 YAML 列表声明的大写别名未被归一化，导致 `summarize`、`wps-gongwen`、`wps-proofread` 在 frozen 执行下与小写工具名零匹配而工具清零。
- **上游替代方案**: 上游 `deerflow.skills.parser` 仅对字符串标量做归一化；在 app 层重复归一化会导致 harness 直接加载的技能与 canonical 技能语义分叉。
- **测试**: `UV_CACHE_DIR=/tmp/deer-flow-uv-cache backend/.venv/bin/pytest backend/tests/unit/workflows/test_skills_parser.py backend/tests/unit/workflows/test_parser_edge_cases.py backend/tests/contracts/test_bundled_skill_allowed_tools.py -q`：60 passed（与 `test_frozen_agent_inputs.py` 等关联用例共 305 passed）。
- **Owner**: canonical-run / skill 域维护者
- **移除条件**: 上游 `deerflow.skills.parser.parse_allowed_tools` 对 YAML 列表也执行可移植别名归一化时移除。


### PATCH-062: process-wide (provider, model) LLM circuit breaker registry（Stability 100× P0-4a）

- **文件**: `backend/packages/harness/deerflow/agents/middlewares/llm_error_handling_middleware.py`（新增差异文件，原与 v2.2.0 一致）。
- **修改**: circuit-breaker state moves from per-middleware-instance attributes to a process-wide `_CIRCUIT_BREAKERS` registry keyed by `(provider, model)` (provider qualified by the normalized endpoint), resolved per request and pinned once per call so probe settlement lands on the admitted entry; model-less requests keep the instance fallback state.
- **原因**: process-wide `(provider, model)` LLM circuit breaker registry for Stability 100× P0-4a — per-instance breakers let concurrent lead/subagent middleware instances each retry a failing provider independently, defeating the breaker; sharing by `(provider, model)` makes one provider's failure fail fast process-wide while keeping distinct endpoints and models isolated.
- **上游替代方案**: upstream `llm_error_handling_middleware.py` keeps circuit state on the middleware instance; no upstream process-wide registry or per-request `(provider, model)` keying seam exists, and app-layer sharing would duplicate breaker state outside the harness middleware. Remove when upstream provides a process-wide, per-(provider, model) circuit registry with per-call state pinning and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/gateway/test_llm_error_middleware_circuit_breaker.py tests/test_llm_error_handling_middleware.py -q`：370 passed in 7.66s.
- **Owner**: LLM reliability / agents middlewares 维护者
- **移除条件**: 上游提供 process-wide `(provider, model)` circuit-breaker registry 并被本仓采纳时移除。

### PATCH-063: run wall-clock timeout setting in `LlmCallConfig`（Stability 100× P0-4d）

- **文件**: `backend/packages/harness/deerflow/config/app_config.py`（既有上游文件）。
- **修改**: Add `run_timeout_seconds: float | None = 2100.0` (`gt=0`, boolean-rejecting validator) to `LlmCallConfig`; the runtime worker reads it to bound a run's streaming and goal-continuation loop with `asyncio.timeout`, ending stalled runs as `RunStatus.timeout` instead of hanging forever (`null` disables it).
- **原因**: Stability 100× P0-4/P0-5 — a run with no wall-clock bound can hang indefinitely; 2100s sits strictly above the default subagent timeout (1800s) so normal long subagent runs are never clipped.
- **上游替代方案**: upstream `LlmCallConfig` has no per-run wall-clock timeout setting; no upstream config seam exists, and an app-layer-only default would leave standalone harness runs unbounded. Remove when upstream provides a configurable per-run wall-clock timeout with the same default/null-disable semantics and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/runtime/test_run_wall_clock_timeout.py -q`：10 passed in 5.97s.
- **Owner**: runtime maintainers
- **移除条件**: 上游提供可配置的 per-run wall-clock timeout（默认 2100s、`null` 禁用）并被本仓采纳时移除。

### PATCH-064: Claude wrapper retries default to 1（Stability 100× P0-4b2）

- **文件**: `backend/packages/harness/deerflow/models/claude_provider.py`（既有上游文件）。
- **修改**: Lower module-level `MAX_RETRIES` from 3 to 1. Note the loop is `for attempt in range(1, self.retry_max_attempts + 1)`, so `MAX_RETRIES = 1` means **1 total attempt (0 retries)**, not a single retry: the Claude wrapper makes no wrapper-level retry and relies on SDK-level retries alone instead of stacking retries on top of them.
- **原因**: Stability 100× P0-4/P0-5 — stacked wrapper + SDK retries multiply provider load and latency during outages; with 1 total attempt (0 wrapper retries) the wrapper adds no amplification on top of SDK retries.
- **上游替代方案**: upstream `claude_provider.py` defaults `MAX_RETRIES` to 3; no upstream knob separates wrapper retries from SDK retries. Remove when upstream lowers the wrapper retry default to 1 total attempt (0 retries) (or makes it configurable with a default of 1 total attempt) and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/models/test_claude_provider.py -q`：101 passed in 6.36s.
- **Owner**: models maintainers
- **移除条件**: 上游将 Claude wrapper 默认尝试次数降至 1 次总尝试（0 次重试）（或提供默认 1 次总尝试的可配置项）并被本仓采纳时移除。

### PATCH-065: bound sandbox lease cancellation drain to a 5s grace（Stability 100× P0-5b）

- **文件**: `backend/packages/harness/deerflow/sandbox/lease.py`（既有上游文件）。
- **修改**: Bound `_drain_task_after_cancellation` by a monotonic deadline (`_CANCEL_DRAIN_GRACE_SECONDS = 5.0`, `timeout=None` restores the unbounded drain): on expiry the caller is freed with `CancelledError`, the still-running task keeps its fences, a done-callback consumes late exceptions, and a late acquire result is rolled back by `_deferred_release_unbound_acquire` under the originating serializer.
- **原因**: Stability 100× P0-4/P0-5 — an unbounded cancellation drain can hold the lease serializer for minutes on a stuck provider/worker thread, blocking every later acquire for that thread.
- **上游替代方案**: upstream `lease.py` drains cancelled tasks without bound; no upstream grace/deadline seam exists. Remove when upstream bounds cancellation drains with a grace deadline and deferred late-result rollback and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/sandbox/test_sandbox_leases.py -q`：33 passed in 7.20s.
- **Owner**: sandbox maintainers
- **移除条件**: 上游以 grace deadline + 迟到结果回滚的方式约束取消 drain 并被本仓采纳时移除。

### PATCH-066: stat-key freshness probe in `get_extensions_config()`（Stability 100× P0-6.3b）

- **文件**: `backend/packages/harness/deerflow/config/extensions_config.py`（既有上游文件）。
- **修改**: Record `_extensions_config_stat_key` (`st_mtime_ns`, `st_size`, `st_ino`) alongside `_extensions_config_signature`; `get_extensions_config()` first probes with a single `stat()` via `_probe_extensions_config_stat_key()` and returns the cached instance on a hot hit, skipping the SHA-256 signature probe. Any stat-key or path change falls through to the existing signature probe / signed read. The stat key is published only when a post-read stat still matches the pre-read one (`_stable_extensions_config_stat_key`), failed loads preserve the previous cache and key, and `reset_extensions_config()`/`set_extensions_config()` clear it.
- **原因**: Stability 100× P0-6.3b — every hot-path `get_extensions_config()` call re-read and SHA-256-hashed `extensions_config.json` to detect edits; a single `stat()` distinguishes edits and atomic `os.replace` swaps (nanosecond mtime + inode) at negligible cost while the signature probe still verifies content on any miss.
- **上游替代方案**: upstream `extensions_config.py` probes freshness only with a full-file SHA-256 signature; no upstream stat-key fast path exists. Remove when upstream provides a stat-key freshness probe with the same miss-fallthrough-to-signature and post-read stability semantics and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/test_extensions_config_freshness.py -q`：23 passed in 6.37s.
- **Owner**: config maintainers
- **移除条件**: 上游提供与 stat-key 快速探测 + 未命中回落签名校验 + 读后稳定性确认语义等价的 freshness 探测并被本仓采纳时移除。

### PATCH-067: stat-key freshness probe in `merge_managed_models()`（Stability 100× P0-6.3b）

- **文件**: `backend/packages/harness/deerflow/config/managed_models.py`（既有上游文件）。
- **修改**: `merge_managed_models()` now takes a fast path keyed by a single `_get_stat_key` (`st_mtime_ns`, `st_size`, `st_ino`) probe of both the managed-models catalog and its key file: a cache hit on `(path, catalog stat key, key-file stat key)` returns the cached effective snapshot without SHA-256 hashing, and a missing catalog is a miss (`None`), never a hit. Any stat-key change falls through to the `get_config_signature` probe, whose result is stored in `_cache` as `(config, stat_key, signature, result)` and compared on the next miss: a signature hit returns the cached snapshot without decrypting or rebuilding, refreshing the stat key only when a post-read stat still matches the pre-read one; a signature miss rebuilds, and the cache entry is published only if a post-read stat still matches the pre-read one.
- **原因**: Stability 100× P0-6.3b — every `merge_managed_models()` call SHA-256-hashed both the catalog and its key file to detect changes; probing both files with one `stat()` each still catches catalog edits and key rotations while avoiding the hash on hot hits, and the stored signature verifies content on stat-key misses so metadata-only touches (e.g. a key-file `touch`) do not force a decrypt/rebuild.
- **上游替代方案**: upstream `managed_models.py` probes freshness only with `get_config_signature` SHA-256 reads of both files; no upstream stat-key fast path exists. Remove when upstream provides a stat-key freshness probe for the catalog and key file with the same miss-fallthrough-to-signature and post-read stability semantics and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/test_extensions_config_freshness.py -q`：23 passed in 6.37s.
- **Owner**: config maintainers
- **移除条件**: 上游提供对 catalog 与 key 文件的 stat-key 快速探测 + 未命中回落签名校验 + 读后稳定性确认语义等价的 freshness 探测并被本仓采纳时移除。

### PATCH-068: move `MAX_CONCURRENT_SUBAGENTS` to `config/subagents_config.py`（Orca item 98, M1-02a/M1-02b）

- **文件**: `backend/packages/harness/deerflow/config/subagents_config.py`（既有上游文件）。
- **修改**: Add `MAX_CONCURRENT_SUBAGENTS = 3` alongside the other concurrency constants in `subagents_config.py`; the canonical definition moves here from `deerflow.subagents.executor`, which now re-exports it for backward compatibility (PATCH-028 file, no new budget slot).
- **原因**: M1 seam (Orca item 98) — the import cycle `deerflow.subagents.__init__ → .executor → deerflow.agents.thread_state → deerflow.agents.__init__ → lead_agent.agent → subagent_limit_middleware → .executor` forced a suite-level `MagicMock` for the executor in `conftest.py`; defining the constant in the config module the middleware already imports breaks the cycle without changing its value.
- **上游替代方案**: upstream defines `MAX_CONCURRENT_SUBAGENTS = 3` in `deerflow/subagents/executor.py` and `SubagentLimitMiddleware` imports it from there; no upstream config-module constant exists. Remove when upstream moves the constant to `deerflow/config/subagents_config.py` (or the middleware no longer needs to import it) and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/contracts/test_gateway_wiring_smoke.py tests/unit/gateway/test_subagent_limit_middleware.py tests/unit/scripts/test_upstream_governance.py -q`：54 passed in 20.38s（clean-subprocess import smoke asserts `executor.MAX_CONCURRENT_SUBAGENTS == 3` and joint executor/middleware/gateway import）; `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/test_subagent_executor.py -q`：331 passed in 18.57s。
- **Owner**: config maintainers
- **移除条件**: 上游将 `MAX_CONCURRENT_SUBAGENTS` 迁入 `deerflow/config/subagents_config.py`（或中间件不再需要从 executor 导入该常量）并被本仓采纳时移除。

### PATCH-069: import `MAX_CONCURRENT_SUBAGENTS` from config in `subagent_limit_middleware.py`（Orca item 98, M1-02a/M1-02b）

- **文件**: `backend/packages/harness/deerflow/agents/middlewares/subagent_limit_middleware.py`（既有上游文件）。
- **修改**: Import `MAX_CONCURRENT_SUBAGENTS` from `deerflow.config.subagents_config` (joined to the existing import block there) instead of `from deerflow.subagents.executor import MAX_CONCURRENT_SUBAGENTS`; no other behaviour changes.
- **原因**: M1 seam (Orca item 98) — this reverse import from the middleware into the executor closed the production import cycle described in PATCH-068, forcing the global executor mock; reading the constant from the config module the middleware already imports breaks the cycle while preserving the cap value.
- **上游替代方案**: upstream `subagent_limit_middleware.py` imports `MAX_CONCURRENT_SUBAGENTS` from `deerflow.subagents.executor`; no upstream config import for this constant exists. Remove when upstream imports it from `deerflow.config.subagents_config` (or otherwise breaks the middleware→executor import) and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/contracts/test_gateway_wiring_smoke.py tests/unit/gateway/test_subagent_limit_middleware.py tests/unit/scripts/test_upstream_governance.py -q`：54 passed in 20.38s（clean-subprocess import smoke imports executor, middleware and gateway together without `sys.modules` mocks）; `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/test_subagent_executor.py -q`：331 passed in 18.57s。
- **Owner**: subagents maintainers
- **移除条件**: 上游将 `MAX_CONCURRENT_SUBAGENTS` 从 `deerflow.config.subagents_config` 导入（或以其他方式断开中间件→executor 导入）并被本仓采纳时移除。

### PATCH-070: add minimal `BackgroundTaskSupervisor` skeleton in `runtime/task_supervisor.py`（Orca item 98, M1-03）

- **文件**: `backend/packages/harness/deerflow/runtime/task_supervisor.py`（新增文件）。
- **修改**: New `BackgroundTaskSupervisor` minimal skeleton: `spawn()` creates the task, keeps a strong reference in a task set, and registers a done callback that drops the reference, retrieves any exception (so it is never reported as "exception was never retrieved"), logs failures at ERROR, counts them in `error_count`, and invokes an optional `on_error` hook (a failing callback is logged, not propagated); `CancelledError` and cancelled tasks are not errors. Exposes `active_count`/`active_names`/`error_count`, a bounded idempotent `shutdown(timeout=5.0)` that cancels pending tasks, waits up to the timeout, and returns the names still pending, and `reset()`. This is the single supervised owner migrated onto by M1-06 (KnowledgeWorker, gateway lifespan), M1-07 (workflow-worker sweep) and M1-09 (gateway readiness surfacing).
- **原因**: M1-03 (Orca item 98) — bare fire-and-forget `asyncio.create_task` calls held no strong reference (tasks could be garbage-collected mid-flight) and retrieved no exception (failures surfaced only as "exception was never retrieved"), with no bounded shutdown or error accounting for callers to report against; a harness-level supervisor gives the app layers one importable owner without reversing the harness→app dependency.
- **上游替代方案**: upstream has no `runtime/task_supervisor.py` or `BackgroundTaskSupervisor`; background work is spawned with bare `asyncio.create_task`. Remove when upstream provides a supervisor with equivalent strong-reference retention, done-callback exception retrieval/logging plus an error hook, error counting, and bounded shutdown returning still-pending task names, and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/runtime/test_task_supervisor.py -q`：7 passed in 6.19s；聚焦套件 `tests/unit/runtime/test_task_supervisor.py tests/unit/knowledge/test_knowledge_worker_supervision.py tests/unit/workflows/test_worker_hot_config.py tests/unit/gateway/test_readiness_degraded.py tests/unit/scripts/test_upstream_governance.py tests/test_gateway_lifespan_shutdown.py tests/unit/scripts/test_compose_default_workers.py -q`：71 passed, 9 skipped in 32.90s（注：任务给的 `tests/test_compose_default_workers.py` 为 #85 迁移前旧路径，实测文件在 `tests/unit/scripts/`，原样执行 exit 4）。
- **Owner**: runtime maintainers
- **移除条件**: 上游提供强引用保留、完成回调异常检索与 ERROR 日志 + `on_error` 钩子、错误计数、以及返回仍未退出任务名的有界关闭语义等价的后台任务监督器并被本仓采纳时移除。

### PATCH-071: align E2B `read_file` / `write_file(append=True)` pre-read with `sniff_decode` and typed `OSError`（Orca item 98, M1-12/13/14）

- **文件**: `backend/packages/harness/deerflow/community/e2b_sandbox/e2b_sandbox.py`（既有上游文件；`community/aio_sandbox/aio_sandbox.py` 的 M1-13 对齐已在 PATCH-053 登记，不占新槽位）。
- **修改**: `read_file` 对 bytes 载荷改走 `deerflow.sandbox.encoding.sniff_decode`（UTF-8 → UTF-8 BOM → GB18030）并以 `DecodedText` 返回（编码标签仅作元数据，CRLF 原样保留），已解码的 `str` 仅剥离前导 BOM 字符；行切片保留 `encoding_label`。缺失文件、权限拒绝、其他沙箱读失败与不可解码内容分别 typed 抛出 `FileNotFoundError` / `PermissionError` / `OSError` / `UnicodeDecodeError`（不再返回 `f"Error: {e}"` 字符串）。`write_file(append=True)` 的预读对 bytes 载荷同样改走 `sniff_decode`，`UnicodeDecodeError` 直接上抛而非以 `errors="replace"` 解码后覆写原文。
- **原因**: M1-12/13/14（Orca item 98）— 跨适配器 `read_file` 契约要求 AIO/E2B 与 LocalSandbox 共享同一解码顺序与 typed 错误语义：上游 E2B 以 `decode("utf-8", errors="replace")` 读取，GB18030/BOM 文件被静默改写为 mojibake，且失败返回错误字符串，调用方无法区分缺失、权限与真实错误；追加写入的预读同样会把二进制/GB18030 原文用替换字符覆写。M1-13 的 AIO 对齐已落地（PATCH-053 文件面），本条登记 E2B 侧的最后一块。
- **上游替代方案**: upstream `e2b_sandbox.py` 的 `read_file` 以 `decode("utf-8", errors="replace")` 读取并以 `f"Error: {e}"` 返回失败，`write_file(append=True)` 预读同样用 `errors="replace"`；无上游 `sniff_decode`/`DecodedText` 共享解码与 typed 错误契约。Remove when upstream aligns E2B `read_file`/`write_file(append=True)` with the shared `sniff_decode` order and typed `FileNotFoundError`/`PermissionError`/`OSError`/`UnicodeDecodeError` semantics and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/contracts/test_sandbox_adapter_contract.py tests/unit/scripts/test_upstream_governance.py -q`：41 passed in 8.65s。
- **Owner**: sandbox maintainers
- **移除条件**: 上游将 E2B `read_file` 与 `write_file(append=True)` 预读对齐共享 `sniff_decode` 解码顺序与 typed `FileNotFoundError`/`PermissionError`/`OSError`/`UnicodeDecodeError` 语义并被本仓采纳时移除。

### PATCH-072: add `DeerMem.refresh_llm` for host model hot-reload in `agents/memory/backends/deermem/deer_mem.py`（Orca item 98, M1-15）

- **文件**: `backend/packages/harness/deerflow/agents/memory/backends/deermem/deer_mem.py`（注：`PATCH-071` 已由 PR #304 `train/m1-sandbox` 占用，本批连续使用 `PATCH-072`/`PATCH-073`）。
- **修改**: Add `DeerMem.refresh_llm(self, llm: Any) -> None`, mirroring `refresh_judge`: update both `self._llm` and `self._updater._llm` (when `self._updater` is present) without rebuilding storage or the queue. Passing `llm=None` disables extraction safely on the next batch when the host model catalog becomes empty again.
- **原因**: M1-15 (Orca item 98) — the memory manager singleton is built once, so a cold start with `models: []` keeps `self._llm` and `self._updater._llm` at `None` forever even after a default model is hot-added; extraction reads `self._updater._llm`, so both references must be kept in sync.
- **上游替代方案**: upstream `DeerMem` has no `refresh_llm` hook to swap the host-injected LLM after construction. Remove when upstream updates both the backend and updater LLM references on host model catalog reload and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/memory/test_deermem_llm_hot_reload.py tests/test_deermem_self_contained.py tests/unit/scripts/test_upstream_governance.py -q`：73 passed in 21.13s；`ruff check packages/harness/deerflow/agents/memory/backends/deermem/deer_mem.py packages/harness/deerflow/agents/memory/manager.py tests/unit/memory/test_deermem_llm_hot_reload.py`：All checks passed。
- **Owner**: memory maintainers
- **移除条件**: 上游提供在宿主模型目录热重载后同步更新 `DeerMem._llm` 与 `_updater._llm`（且不重建存储或队列）的等价机制并被本仓采纳时移除。

### PATCH-073: hot-reload memory manager host LLM on model catalog changes in `agents/memory/manager.py`（Orca item 98, M1-15）

- **文件**: `backend/packages/harness/deerflow/agents/memory/manager.py`（注：`PATCH-071` 已由 PR #304 `train/m1-sandbox` 占用，本批连续使用 `PATCH-072`/`PATCH-073`）。
- **修改**: Add default no-op `MemoryManager.refresh_llm(self, llm: Any) -> None`, module-level `_memory_llm_signature` (reset by `reset_memory_manager()` and initialized on creation), `_host_llm_signature()` (SHA-256 hash of `get_app_config().models` merged catalog; `[]` gets a distinct signature while unreadable returns `None`), `_has_explicit_memory_model()`, and `_refresh_llm_for_reloaded_config()` called from `get_memory_manager()`. Rebuilds only the host LLM when the effective catalog signature changes, revalidates under `_manager_lock` before publishing, skips explicit `backend_config.model` configurations, logs builder errors without caching failed attempts, and safely refreshes to `None` when the catalog empties.
- **原因**: M1-15 (Orca item 98) — `get_app_config().models` is hot-reloadable, but `get_memory_manager()` caches a singleton constructed once; an empty-model cold start permanently poisoned the host LLM with `None` until process restart. Signature-based refresh mirrors the existing `_refresh_judge_for_reloaded_config` pattern without storing credentials or rebuilding unchanged LLMs.
- **上游替代方案**: upstream `manager.py` only constructs the memory manager singleton once and has no host-LLM signature refresh hook (`refresh_llm` / `_refresh_llm_for_reloaded_config`). Remove when upstream refreshes the cached manager's host LLM on effective model catalog changes (while preserving explicit `backend_config.model`) and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/memory/test_deermem_llm_hot_reload.py tests/test_deermem_self_contained.py tests/unit/scripts/test_upstream_governance.py -q`：73 passed in 21.13s；`ruff check packages/harness/deerflow/agents/memory/backends/deermem/deer_mem.py packages/harness/deerflow/agents/memory/manager.py tests/unit/memory/test_deermem_llm_hot_reload.py`：All checks passed。
- **Owner**: memory maintainers
- **移除条件**: 上游在 `get_memory_manager()`（或等价单例管理路径）中提供随宿主模型目录变更热重载默认 LLM、跳过显式 `backend_config.model` 且锁内重验的机制并被本仓采纳时移除。

### PATCH-074: request-scoped `aauthorize` decision cache in `authz/skill_filter.py`（P1-11）

- **文件**: `backend/packages/harness/deerflow/authz/skill_filter.py`。
- **修改**: Add `RequestScopedAuthzCache`, a per-instance wrapper around an `AuthorizationProvider` that memoizes async `aauthorize()` decisions by (full principal identity, resource, action, target); requests carrying `context` and provider errors are never cached, and every other provider attribute delegates unchanged. `resolve_skill_authorization()` gains an opt-in `cache_decisions` flag that wraps the provider in a fresh cache for the lifetime of one request/agent assembly; the default remains unwrapped. The companion `threads_meta` coalescing (single bounded admission read in `start_run`, threaded through `_validate_scope_thread_binding`, `resolve_project_context` via `_PrefetchedThreadStore`, and `_ensure_thread_metadata`) lives in `backend/app/gateway/services.py` (app layer, not an upstream patch).
- **原因**: P1-11 — one `start_run` admission repeatedly read `threads_meta` (5-6 times) and repeated identical `aauthorize()` decisions for the same principal/resource within a single request/assembly. The admission read is bounded by `_THREAD_METADATA_SETUP_TIMEOUT_SECONDS` with per-step fallback, so a hung store never blocks `start_run`; the cache is never module-level or shared across requests or principals, so policy changes always take effect on the next request.
- **上游替代方案**: upstream `skill_filter.py` resolves the provider once per assembly and calls `aauthorize()` on every check with no request-scoped deduplication. Remove when upstream provides a request/assembly-scoped authorization decision cache keyed by principal identity, resource, action, and target (skipping context-bearing requests and provider errors) and this change is adopted.
- **测试**: `PYTHONPATH="$PWD/backend/packages/harness:$PWD/backend/packages/extension-api:$PWD/backend/packages/agentplatform-extension:$PWD/backend" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/gateway/test_start_run_query_coalescing.py tests/unit/gateway/test_authz.py -q --tb=short --maxfail=3`：113 passed, 8 skipped；`tests/test_gateway_services.py::test_pending_cancel_bypasses_thread_metadata_and_logs_failure` 与 `test_thread_metadata_timeout_logs_and_run_still_starts`：2 passed in 11.33s。
- **Owner**: gateway/authz maintainers
- **移除条件**: 上游在技能授权装配路径提供按请求/装配存活、按 principal 身份+resource+action+target 去重且跳过 context 请求与 provider 错误的 `aauthorize` 缓存并被本仓采纳时移除。

### PATCH-075: apply SQLite PRAGMAs and configurable checkpointer pool in `runtime/checkpointer/async_provider.py`（P1-01, P1-02）

- **文件**: `backend/packages/harness/deerflow/runtime/checkpointer/async_provider.py`。
- **修改**: Import `configure_aiosqlite_pragmas` from `deerflow.runtime.store.async_provider` and call it on the saver connection before `saver.setup()` in both SQLite paths (`_async_checkpointer` and `_async_checkpointer_from_database`). `_build_postgres_pool` gains keyword-only `min_size: int = 4` and `max_size: int = 24` parameters forwarded to `AsyncConnectionPool`, and both Postgres call sites read `checkpointer_pool_min_size` / `checkpointer_pool_max_size` via `getattr` with the same defaults.
- **原因**: P1-01 — LangGraph `from_conn_string` opens a raw `aiosqlite` connection with `synchronous=FULL` and no busy timeout, unlike the ORM engine on the same database, so checkpointer writes lacked WAL, foreign-key enforcement, and contention tolerance. P1-02 — the Postgres checkpointer pool bounds were hardcoded inside `_build_postgres_pool` with no configuration surface.
- **上游替代方案**: upstream `async_provider.py` builds the Postgres pool without explicit min/max bounds and calls `saver.setup()` on the raw SQLite connection without any PRAGMA setup. Remove when upstream applies WAL/NORMAL/foreign_keys/busy_timeout before `setup()` on both SQLite paths and exposes configurable checkpointer pool min/max bounds, and this change is adopted.
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/models/test_checkpointer_async_provider.py tests/unit/models/test_store_async_provider.py tests/integration/persistence/test_persistence_migrations_env.py tests/unit/test_database_config_pool.py tests/unit/persistence/test_run_event_message_id.py -q -p no:cacheprovider`：68 passed in 21.92s；`uv run --no-sync ruff check` on the five harness files：All checks passed。
- **Owner**: persistence maintainers
- **移除条件**: 上游在 checkpointer 的 SQLite 路径上于 `setup()` 前应用 WAL/NORMAL/foreign_keys/busy_timeout PRAGMA，且 Postgres 连接池 min/max 可配置并被本仓采纳时移除。

### PATCH-076: shared SQLite PRAGMA setup `configure_aiosqlite_pragmas` in `runtime/store/async_provider.py`（P1-01）

- **文件**: `backend/packages/harness/deerflow/runtime/store/async_provider.py`。
- **修改**: Add `configure_aiosqlite_pragmas(conn, conn_str: str = "")`, which executes `PRAGMA journal_mode=WAL;` (skipped for `:memory:`), `PRAGMA synchronous=NORMAL;`, `PRAGMA foreign_keys=ON;` and `PRAGMA busy_timeout=30000;`, and call it on the store connection before `store.setup()` in the SQLite path of `_async_store`. The checkpointer provider reuses this helper (PATCH-075) instead of duplicating the PRAGMA sequence.
- **原因**: P1-01 — the store's `AsyncSqliteStore.from_conn_string` likewise opened a raw `aiosqlite` connection with `synchronous=FULL` and no busy timeout; centralizing the PRAGMA sequence in the store provider lets both the store and checkpointer share one tested implementation.
- **上游替代方案**: upstream `async_provider.py` calls `store.setup()` directly on the raw connection with no PRAGMA setup and has no shared helper. Remove when upstream applies WAL/NORMAL/foreign_keys/busy_timeout before `setup()` (skipping WAL for `:memory:`) and this change is adopted.
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/models/test_checkpointer_async_provider.py tests/unit/models/test_store_async_provider.py tests/integration/persistence/test_persistence_migrations_env.py tests/unit/test_database_config_pool.py tests/unit/persistence/test_run_event_message_id.py -q -p no:cacheprovider`：68 passed in 21.92s；`uv run --no-sync ruff check` on the five harness files：All checks passed。
- **Owner**: persistence maintainers
- **移除条件**: 上游在 store 的 SQLite 路径上于 `setup()` 前应用 WAL/NORMAL/foreign_keys/busy_timeout PRAGMA（`:memory:` 跳过 WAL）并被本仓采纳时移除。

### PATCH-077: raise ORM pool and add configurable checkpointer pool bounds in `config/database_config.py`（P1-02）

- **文件**: `backend/packages/harness/deerflow/config/database_config.py`。
- **修改**: Raise `pool_size` default from 5 to 20; add `checkpointer_pool_min_size: int = 4` and `checkpointer_pool_max_size: int = 24` (Postgres only) with boolean rejection extended to both fields, and a `mode="after"` model validator rejecting `checkpointer_pool_min_size > checkpointer_pool_max_size`.
- **原因**: P1-02 — the ORM pool default of 5 throttled concurrent runs, and the checkpointer pool bounds existed only as hardcoded values in `async_provider.py` with no validated configuration surface (see PATCH-075).
- **上游替代方案**: upstream `DatabaseConfig` has only `pool_size` (default 5) and no checkpointer pool fields or bounds validation. Remove when upstream raises the ORM pool default and exposes validated checkpointer pool min/max bounds, and this change is adopted.
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/models/test_checkpointer_async_provider.py tests/unit/models/test_store_async_provider.py tests/integration/persistence/test_persistence_migrations_env.py tests/unit/test_database_config_pool.py tests/unit/persistence/test_run_event_message_id.py -q -p no:cacheprovider`：68 passed in 21.92s；`uv run --no-sync ruff check` on the five harness files：All checks passed。
- **Owner**: persistence maintainers
- **移除条件**: 上游提供 ORM 池默认值上调以及带布尔拒绝与 min≤max 校验的 checkpointer 池 min/max 配置并被本仓采纳时移除。

### PATCH-078: denormalized `message_id` column and index on `RunEventRow` in `persistence/models/run_event.py`（P1-04）

- **文件**: `backend/packages/harness/deerflow/persistence/models/run_event.py`。
- **修改**: Add nullable `message_id: Mapped[str | None]` column (`String(255)`, denormalized `message_identity(content)`; NULL for legacy rows and non-message events) and composite index `ix_run_events_thread_message_id` on (`thread_id`, `message_id`). The paired migration is PATCH-079.
- **原因**: P1-04 — `get_message_seqs` fell back to a LIKE scan for message lookup; an indexed denormalized message identity enables a direct `(thread_id, message_id)` lookup while legacy NULL rows keep the existing fallback.
- **上游替代方案**: upstream `RunEventRow` has no `message_id` column or index. Remove when upstream denormalizes a nullable indexed message identity on the run-events table and this change is adopted.
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/models/test_checkpointer_async_provider.py tests/unit/models/test_store_async_provider.py tests/integration/persistence/test_persistence_migrations_env.py tests/unit/test_database_config_pool.py tests/unit/persistence/test_run_event_message_id.py -q -p no:cacheprovider`：68 passed in 21.92s；`tests/integration/persistence/test_migration_schema.py tests/unit/persistence/test_unified_chain_adoption.py`：23 passed in 33.09s；`uv run --no-sync ruff check` on the five harness files：All checks passed。
- **Owner**: persistence maintainers
- **移除条件**: 上游在 run_events 模型上提供可空的索引化 message identity 列（历史行为 NULL）并被本仓采纳时移除。

### PATCH-079: migration `0049_run_events_message_id` adding the column and index（P1-04）

- **文件**: `backend/packages/harness/deerflow/persistence/migrations/versions/0049_run_events_message_id.py`。
- **修改**: New Alembic revision `0049_run_events_message_id`, revising `20261227_fix_vis_pending_idx`: `safe_add_column` adds nullable `message_id String(255)` to `run_events`, creates index `ix_run_events_thread_message_id` on (`thread_id`, `message_id`) when absent, and `downgrade` drops the index then the column. No backfill: legacy rows stay `message_id IS NULL` and fall back to the existing LIKE scan in `get_message_seqs`; new writes populate it from `message_identity(content)` (P1-05).
- **原因**: P1-04 — the model change in PATCH-078 alone does not migrate existing databases; the unified chain needs a forward-only revision so deployed SQLite/Postgres databases gain the column and index without data loss.
- **上游替代方案**: upstream's migration chain has no `0049_run_events_message_id` revision. Remove when upstream ships an equivalent revision adding the nullable `message_id` column and composite index on `run_events`, and this change is adopted.
- **测试**: `cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/models/test_checkpointer_async_provider.py tests/unit/models/test_store_async_provider.py tests/integration/persistence/test_persistence_migrations_env.py tests/unit/test_database_config_pool.py tests/unit/persistence/test_run_event_message_id.py -q -p no:cacheprovider`：68 passed in 21.92s；`tests/integration/persistence/test_migration_schema.py tests/unit/persistence/test_unified_chain_adoption.py`：23 passed in 33.09s；`uv run --no-sync ruff check` on the five harness files：All checks passed。
- **Owner**: persistence maintainers
- **移除条件**: 上游迁移链提供在 `run_events` 上新增可空 `message_id` 列与复合索引的等价 revision 并被本仓采纳时移除。

## Enforcement

每次收敛提交前重跑对照命令并更新本台账；存在未登记差异即门禁失败。
属于 AgentPlatform 的运行时行为必须实现在 `backend/app/agentplatform/` 或
`backend/packages/agentplatform-extension/`，不得靠扩张本 fork 解决。

## 结构化注册表

机器可读注册表，由 `scripts/check_upstream_patches.py` 校验（CI `test-lane-shadow`
的 test-contracts job 调用，`--upstream-baseline` 必须与本表 `upstream_baseline`
pin 一致）。`paths` 为相对仓库根的 harness 前缀路径，必须覆盖对照基线下的全部
差异文件；base→head 有 diff 的补丁（含新登记行）必须 `verification_status: current`
并携带 `current_verification` 证据，未变补丁 `historical` 即可。修改本表时同步
更新 `budget_basis` 并在巡检记录留痕。预算 basis 语义：`code_files` 增长与
`previous_code_files` 偏离 base 注册表分配均须携带非空 `amendment` 修正案方为
合法；`document_files` 的任何变化须携带修正案，且 `previous_document_files`
必须与 base 注册表分配一致。


## 2026-10-25 PATCH-030 reviewed update namespace reservation

Owner: Neowyh. Issue 107 adds the public, read-only /updates/ publication route.
The local harness extension route validator must reserve that namespace so
third-party extension handlers cannot inherit its unauthenticated access.
The change is one entry in extensions/gateway.py::_HOST_PUBLIC_PATH_PREFIXES,
kept equal to the Gateway authentication list.

An app-layer import into the reusable harness would violate the one-way
dependency. Leaving the independent reservation list unchanged is unsafe and
failed the existing equality contract. The minimal registered host patch is
retained until the extension API supplies a host-injected public-namespace
reservation contract; then remove this mirrored entry in favor of that contract.
Impact is restricted to rejecting contributed routes entering /updates/.
Other namespaces and the reviewed publication handler are unchanged.

The standard lane exposed the missing reservation. A regression contributing
/updates/extension-payload failed before the fix. The extension gateway, broker
and controlled-address focused run then passed 106 tests in 6.25 seconds,
including actual isolated Nginx. Logs are in dev-log/issue-110/
red-standard-fixes.log and green-standard-fixes.log. The latter broker fixture
now accepts the independent local_result admission metadata and still raises
its intended storage OSError, preserving the no-task-on-storage-failure check.
Nginx's system-package dependency is classified external; the CI backend
workflow explicitly installs ripgrep and does not declare Nginx.

<!-- upstream-registry:start -->
```json
{
  "schema_version": 1,
  "upstream_baseline": "58fc5bd5b8e6ea46538e9481ba06ca2a46e14e2a",
  "file_budget": 89,
  "budget_basis": {
    "code_files": 85,
    "document_files": 4,
    "previous_code_files": 79,
    "previous_document_files": 4,
    "amendment": "Issue #91 registers PATCH-042 (13 harness AGENTS.md guidance files whose test-path references were repointed to the layered layout by the #85 reference sweep, 222925341; the mirrored CLAUDE.md files stay on PATCH-035) and PATCH-043 (skills/slash.py and subagents/acceptance_checks.py comment/docstring path repoints from the same sweep, no executable semantic change): 46+2 code files = 48, 21+13 documents = 34, total 67->82. The sweep missed both registrations and the document-policy fingerprint refresh, which kept every develop PR red (#88/#90 failure set); see the 2026-10-16 inspection row for issue 91. Re-anchor (2026-10-17, PR #86): the branch merged develop at 16a84139d, so previous_code_files/previous_document_files re-anchor to that base's allocation 48/34 — no reallocation against the re-anchored base; the #91 amendment above remains the originating record for the 67->82 growth. Issue #176 registers PATCH-044 for persistence/scheduled_tasks/sql.py: the existing owner-scoped lookup now includes historical execution threads. Against develop 00105be2e the allocation grows from 48/34 to 49/34, total 82 to 83; previous allocation remains 48/34. This candidate registers PATCH-045 for models/dify_app_provider.py (new Dify-style app service API chat model adapter, mounted via the factory `use:` reflection seam with no core runtime change). Against develop b3366ee3c the allocation grows from 49/34 to 50/34, total 83 to 84; previous allocation remains 49/34. This candidate registers PATCH-046 for agents/lead_agent/prompt.py: the <role> line's product identity becomes a keyword parameter defaulting to iDeer while agent_name keeps its SOUL/self-update/memory semantics. The allocation grows from 50/34 to 51/34, total 84 to 85; previous allocation remains 49/34. D1 (2026-12-20) registers PATCH-047 for Chat canonical run frozen skill view mounting: new sandbox/identity.py and sandbox/middleware.py plus shared edits in sandbox/tools.py, sandbox/local/local_sandbox_provider.py and community/aio_sandbox/aio_sandbox_provider.py add a neutral run sandbox identity seam and mount the run-frozen run-skill-view for canonical Chat runs while keeping real thread user-data and workflow behavior; the allocation grows from 51/34 to 52/34, total 85 to 86; previous allocation remains 49/34. D2 (2026-12-20) registers PATCH-048 for canonical/frozen run skill prompt, requested-skill hint, and slash activation: `skill_activation_middleware.py` and `skill_tool_policy_middleware.py` (new diff files) plus shared edits in `agents/lead_agent/agent.py`, `agents/lead_agent/prompt.py` and `skills/slash.py` resolve skill metadata/activation against the run's frozen skill closure instead of legacy SkillStorage and carry `requested_skill_name` from the frozen preferred Skill; the allocation grows from 52/34 to 54/34, total 86 to 88; previous allocation remains 49/34. D3 (2026-12-20) registers PATCH-049 for loop_detection warning guidance: `agents/middlewares/loop_detection_middleware.py` (new diff file) replaces blanket stop-tool wording in identical-call and tool-frequency warnings with stop-new-work guidance plus an explicit required single `present_files` delivery call for files created/modified under `/mnt/user-data/outputs` when not yet presented; thresholds, hard-stop stripping and worker delivery validation are unchanged. The allocation grows from 54/34 to 55/34, total 88 to 89; previous allocation remains 49/34. PR A (2026-12-21) registers PATCH-050 for agents/middlewares/token_usage_middleware.py: TokenUsageMiddleware wraps model calls to stamp per-call duration and output tokens into AI message additional_kwargs.llm_response_timing for model output speed display. Against develop 56ae7156 the allocation grows from 55/34 to 56/34, total 89 to 90; previous allocation is 55/34. Item 16 (2026-12-21) registers PATCH-051 for config/summarization_config.py, agents/middlewares/summarization_middleware.py, and models/factory.py: fraction triggers gain an optional `min_tokens` floor resolved as max(fraction * context_window, min_tokens) with small-window fallback and available-input clamping (preserving OR semantics across list items, #3103 profile-less degradation, and single-object triggers), and create_chat_model injects default max_tokens 16384 only for models declaring max_tokens with no known provider output profile after inspecting the constructed profile: known max_output_tokens below 16384 is clamped to that limit, known max_output_tokens at or above 16384 preserves the provider native limit without injection (e.g. Claude Sonnet 4 64000, Opus 4 32000), known context/input windows at or below 32768 (including 16385..32768) skip injection, explicit overrides including max_tokens_to_sample alias/32768 plus Codex/provider-without-max_tokens-field remain unchanged; fraction resolution logs the effective clamped 1 for non-positive profile windows and ignores bool profile limits. Against develop 0d2cee9b8 the allocation grows from 56/34 to 59/34, total 90 to 93; previous allocation is 56/34. Item 47 P0 (2026-12-21, rebased onto develop ddcd861e0 after item 16's PATCH-051 landed) registers PATCH-052 for subagents/batch_service.py: durable batch item assembly applies the canonical fail-closed empty KnowledgeScope (dropping knowledge_search), matching the Gateway bind_canonical_run_subagent_scope binding around each batch item; shared agents/lead_agent/agent.py edit records effective runner-intersected tool_groups in run metadata. Against develop ddcd861e0 the allocation grows from 59/34 to 60/34, total 93 to 94; previous allocation re-anchored to 59/34. Item 17 (2026-12-21, renumbered PATCH-053 after item 47 merged as PATCH-052; rebased onto develop 8be355d20) registers PATCH-053 for read-before-write read-state persistence: `agents/thread_state.py` adds a `read_marks` channel with the `merge_read_marks` reducer so per-path content-hash read marks survive summarization compaction (cap 256 entries, most-recent retention); `agents/middlewares/read_before_write_middleware.py` captures changed marks into the channel in `before_model`/`abefore_model` and falls back to the persisted channel when message stamps are compacted away; `community/aio_sandbox/aio_sandbox.py` demotes missing-file read failures from ERROR to debug while keeping other read errors at ERROR; `agents/AGENTS.md` and `subagents/builtins/general_purpose.py` carry the structured read-before-write tool-use guidance. Against develop 8be355d20 the allocation grows from 60/34 to 64/35, total 94 to 99; previous allocation re-anchored to 60/34. Item 17 review fixes (2026-12-21, rebased onto develop 8be355d20) extend PATCH-053 with `runtime/context_compaction.py` (manual /compact carries read marks collected from pre-compaction message stamps into the compaction write-back via the shared `collect_read_marks` helper, so the gate survives manual compaction like automatic summarization) and `subagents/builtins/bash_agent.py` (Read Before Write guidance bullet aligned with general_purpose.py): against develop 8be355d20 the allocation grows from 64/35 to 66/35, total 99 to 101; previous allocation re-anchored to 60/34. Wave 0-A (2026-12-22, item 67, owner Decision 2 per the upstream-sync-assessment report §3.1/§3.4) retires PATCH-035/042/043 and archives PATCH-006 on top of the item 47/item 17 registrations: the 20 harness CLAUDE.md mirrors are deleted and backend/packages/harness/ is exempted from mirror sync (8 non-harness pairs remain); 12 harness AGENTS.md restore their upstream v2.1.0 originals; the mixed agents/middlewares/AGENTS.md is partially reverted keeping only the PATCH-050 llm_response_timing and PATCH-053 read_marks documentation lines, whose residual divergence is registered as PATCH-054 (numbered 054 because develop's item 47 P0 and item 17 had already taken PATCH-052/053); skills/slash.py and subagents/acceptance_checks.py docstring repoints revert (slash.py keeps only its PATCH-048 code divergence). PATCH-006 stays closed as the owner of the residual persistence/bootstrap.py and persistence/migrations/env.py unified-chain divergence. Against develop 5829dd520 the allocation shrinks from 66/35 to 65/3 (documents: agents/AGENTS.md on PATCH-053, agents/middlewares/AGENTS.md on PATCH-054, config/AGENTS.md on PATCH-003), total 101 to 68; previous allocation re-anchors to the base ledger's 66/35. Wave 0-B (2026-12-22, item 69, master Decision 6 per the upstream-sync assessment §3.2 PATCH-045; rebased onto develop 0c4469695 on top of the Wave 0-A governance slimming) retires PATCH-045: models/dify_app_provider.py moves out of the harness to backend/app/agentplatform/models/dify_app_provider.py — same class and protocol, still mounted through the factory `use:` reflection seam, now app.agentplatform.models.dify_app_provider:DifyAppChatModel (config example, CONFIGURATION.md and the dify-app-model-enablement manual repointed; tests move to tests/unit/agentplatform/) — removing 1 code file from the harness diff; against the Wave 0-A base the allocation shrinks from 65/3 to 64/3, total 68 to 67; previous allocation re-anchors to the base ledger's 65/3, superseding this PR's original e9d390be6-base anchor (60/34). Wave 0-F (2026-12-22, item 68; rebased onto develop dc6d3e437 on top of the Wave 0-A retirements of PATCH-035/042/043 and the Wave 0-B retirement of PATCH-045, renumbered PATCH-053 to PATCH-055 because develop's item 17 had taken PATCH-053 and Wave 0-A had taken PATCH-054) registers PATCH-055 for skills/storage/skill_storage.py plus the skills/AGENTS.md offline/flat-skill discovery documentation line: a single offline skill policy (requires-internet: true filtered when IDEER_NETWORK_MODE=offline) and flat resources/skills discovery shared by legacy storage, prompt/slash discovery and sandbox projections, with shared edits in PATCH-030/048 files for canonical read and frozen-run gating. Against develop dc6d3e437 the allocation grows from 64/3 to 65/4 (skill_storage.py is a new code file; skills/AGENTS.md becomes a new document divergence after Wave 0-A restored it to the upstream original), total 67 to 69; previous allocation re-anchors to the base ledger's 64/3. Wave 0-C item 70 (2026-12-22, rebased onto develop 3530ed7bb) retires PATCH-001: the RAGFlow write/management endpoints (upload_document/create_dataset/parse_document/get_document_status/delete_document/list_dataset_documents and the `_request` multipart branch) move out of the harness to app/agentplatform/knowledge/ragflow_admin_client.py, so community/ragflow/client.py returns to the upstream read-only client at zero diff against the pinned baseline; the registry entry is removed and the allocation shrinks from 65/4 to 64/4, total 69 to 68; previous allocation re-anchors to the base ledger allocation 65/4 (the pre-rebase 101->100 and 60/34 allocation against 50765fe40 is superseded by the Wave 0-A/0-B/0-F governance re-anchors). Wave 0-D item 71 (2026-12-22, rebased onto develop ba683c2f9 which already contains the Wave 0-A/0-B/0-C/0-F governance re-anchors and the PR #233 review fix) retires PATCH-004 and PATCH-023: WorkflowRuntimeConfig (with RunSkillViewsConfig) and KnowledgeConfig move back to the AgentPlatform-owned app/agentplatform/config/enterprise_config.py independent loader; config/app_config.py is restored to the upstream v2.1.0 baseline and config/workflow_runtime_config.py is deleted, so the two code files leave the diff set: the allocation shrinks from 64/4 to 62/4 (total 68 to 66) and previous_code_files/previous_document_files re-anchor to base ba683c2f9's allocation 64/4; the pre-rebase amendment against base 17109c726 recorded 101 to 99 with previous 66/35 and is superseded by the Wave 0 governance re-anchors recorded above. Wave 5-b (2026-12-24, merge v2.2.0 closing): re-anchor upstream_baseline 345f08be (v2.1.0) -> 58fc5bd5 (v2.2.0) after all 61 path conflicts resolved (CONFLICT_LEDGER.md SS19). The harness diff set is recomputed against the merged worktree tree vs 58fc5bd5 over backend/packages/harness/deerflow/: 63 files = 59 code + 4 documents (agents/AGENTS.md on PATCH-053, agents/middlewares/AGENTS.md on PATCH-054, skills/AGENTS.md on PATCH-055, persistence/migrations/AGENTS.md on PATCH-056); file_budget 66 -> 63 and previous_code_files/previous_document_files re-anchor to the base ledger (bf29c3be9) allocation 62/4. Retired patches (003/013/032/037/044/049) left the diff set as their files became zero-diff against v2.2.0 or moved out of the harness; this candidate registers PATCH-056 for the Wave 1-b migration rejoin pair (persistence/migrations/versions/20261223_rejoin_upstream_v220.py + persistence/migrations/AGENTS.md) which differs from v2.2.0 and was previously unowned; PATCH-048/055 drop the deleted skill_tool_policy_middleware.py path per the Wave 2-d handoff cleanup note. PR #236 (2026-12-24) registers PATCH-057 for skills/tool_policy.py (frozen-skill eager tool filtering restored after the v2.2.0 merge dropped develop's deerflow.skills.tool_policy and its frozen-only call in _assemble_lead_agent): one new code file, allocation grows from 59/4 to 60/4, total 63 to 64; previous allocation remains 62/4 (Wave 5-b re-anchor). F7 (2026-12-26, STD-L1): extend scripts/check_upstream_patches.py to supervise backend/packages/extension-api/ alongside backend/packages/harness/deerflow/, registering PATCH-058 for deerflow_extension_api/__init__.py and deerflow_extension_api/contracts.py (2 code files): allocation grows from 60/4 to 62/4, total 64 to 66; previous allocation re-anchors to base 0af890af6's 60/4. PR #247 rebase onto origin/develop 8aa9bbf14 (2026-12-29): renumber the PR's PATCH-058 (capabilities/builtin.json) to PATCH-059 because develop's #249/F7 already took PATCH-058 for extension-api; allocation grows from 62/4 to 63/4, total 66 to 67; previous_code_files/previous_document_files re-anchor to origin/develop 8aa9bbf14's allocation 62/4. PR #246 rebase onto origin/develop f494e7c27 (2026-12-29): re-open PATCH-032 for utils/readability.py (pure-Python fallback IndexError/TypeError/ValueError guard plus unconditional node_modules pre-check to prevent runtime npm install regardless of IDEER_NETWORK_MODE) and PATCH-049 for agents/middlewares/loop_detection_middleware.py (restore {count}/{hard_limit} budget and minimal build/validation wrap-up guidance in _TOOL_FREQ_WARNING_MSG): two code files, allocation grows from 63/4 to 65/4, total 67 to 69; previous_code_files/previous_document_files re-anchor to origin/develop f494e7c27's allocation 63/4. PR #265 rebase onto origin/develop 5cd30fb02 (2026-12-29): renumber the PR's PATCH-058 (skills/parser.py) to PATCH-060 because develop's F7/#247 already took PATCH-058/059 for extension-api and capabilities/builtin.json; allocation grows from 65/4 to 66/4, total 69 to 70; previous_code_files/previous_document_files re-anchor to origin/develop 5cd30fb02's allocation 65/4. PR #267 rebase onto origin/develop f588c9f64 (2026-12-29): renumber the PR's PATCH-058 (community/aio_sandbox/local_backend.py) to PATCH-061 because develop's F7/#247/#265 already took PATCH-058/059/060 for extension-api, capabilities/builtin.json and skills/parser.py; allocation grows from 66/4 to 67/4, total 70 to 71; previous_code_files/previous_document_files re-anchor to origin/develop f588c9f64's allocation 66/4. PR #288 (Stability 100x P0-4a) registers PATCH-062 for agents/middlewares/llm_error_handling_middleware.py: process-wide (provider, model) LLM circuit breaker registry. Against origin/develop fa112b9d3298257ff01bf2be120d9cf469e98321 the allocation grows from 67/4 to 68/4, total 71 to 72; previous_code_files/previous_document_files re-anchor to origin/develop fa112b9d3298257ff01bf2be120d9cf469e98321's allocation 67/4. Orca item 107 (Stability 100x P0-4/P0-5) registers PATCH-063 for config/app_config.py (run wall-clock timeout setting in LlmCallConfig, P0-4d), PATCH-064 for models/claude_provider.py (Claude wrapper retries default to 1, P0-4b2) and PATCH-065 for sandbox/lease.py (bound cancellation drain to a 5s grace, P0-5b). Against origin/develop 45b516e8b385e5d5443e23af0952dc2f421a4dde the allocation grows from 68/4 to 71/4, total 72 to 75; previous_code_files/previous_document_files re-anchor to origin/develop 45b516e8b385e5d5443e23af0952dc2f421a4dde's allocation 68/4. Orca item 107 (Stability 100x P0-6.3b) registers PATCH-066 for config/extensions_config.py (stat-key freshness probe in get_extensions_config()) and PATCH-067 for config/managed_models.py (stat-key freshness probe in merge_managed_models()). Against origin/develop a1e312eea84e4e7b723b3cd964c0f1a571a771f6 the allocation grows from 71/4 to 73/4, total 75 to 77; previous_code_files/previous_document_files re-anchor to origin/develop a1e312eea84e4e7b723b3cd964c0f1a571a771f6's allocation 71/4. Orca item 98 (M1-seam, M1-02a/M1-02b/M1-05) registers PATCH-068 for config/subagents_config.py (MAX_CONCURRENT_SUBAGENTS = 3 moved here from deerflow.subagents.executor) and PATCH-069 for agents/middlewares/subagent_limit_middleware.py (import MAX_CONCURRENT_SUBAGENTS from deerflow.config.subagents_config instead of the executor, breaking the middleware-executor import cycle); subagents/executor.py only re-exports the constant and stays on PATCH-028. Against origin/develop 6c8d09c24f585420cf7ea1875c14fcd5357bd027 the allocation grows from 73/4 to 75/4, total 77 to 79; previous_code_files/previous_document_files re-anchor to origin/develop 6c8d09c24f585420cf7ea1875c14fcd5357bd027's allocation 73/4. Orca item 98 (M1-03/M1-06/M1-07/M1-09) registers PATCH-070 for runtime/task_supervisor.py (new BackgroundTaskSupervisor minimal skeleton: strong-reference retention, done-callback exception retrieval/logging with an optional on_error hook, error counting, and bounded idempotent shutdown returning still-pending task names; KnowledgeWorker, gateway lifespan, workflow-worker sweep and gateway readiness migrate onto it). Against origin/develop d7f4dc80d31419c385cbff334e6ef8e5109f8a2b the allocation grows from 75/4 to 76/4, total 79 to 80; previous_code_files/previous_document_files re-anchor to origin/develop d7f4dc80d31419c385cbff334e6ef8e5109f8a2b's allocation 75/4. Orca item 98 (M1-12/13/14) registers PATCH-071 for community/e2b_sandbox/e2b_sandbox.py: read_file decodes byte payloads through the shared sniff_decode order (UTF-8 -> UTF-8 BOM -> GB18030) and returns DecodedText, raising typed FileNotFoundError/PermissionError/OSError/UnicodeDecodeError instead of returning an \"Error: ...\" string, and write_file(append=True) pre-reads byte payloads through sniff_decode so GB18030/BOM files append losslessly. community/aio_sandbox/aio_sandbox.py (M1-13) stays on PATCH-053 and takes no new slot. Against origin/develop 5c9828e01c6a1e81d1e2e22a9e43f870ffd2ec4d the allocation grows from 76/4 to 77/4, total 80 to 81; previous_code_files/previous_document_files re-anchor to origin/develop 5c9828e01c6a1e81d1e2e22a9e43f870ffd2ec4d's allocation 76/4. Orca item 98 (M1-15) registers PATCH-072 for agents/memory/backends/deermem/deer_mem.py (DeerMem.refresh_llm updates both _llm and _updater._llm) and PATCH-073 for agents/memory/manager.py (MemoryManager.refresh_llm default no-op plus signature-based host LLM hot-reload on effective model catalog changes, skipping explicit backend_config.model and revalidating under _manager_lock); PATCH-071 is already occupied by merged PR #304 (train/m1-sandbox). Against origin/develop d523589b4f14e181a0daf0de47f718cb52fa5868 the allocation grows from 77/4 to 79/4, total 81 to 83; previous_code_files/previous_document_files re-anchor to origin/develop d523589b4f14e181a0daf0de47f718cb52fa5868's allocation 77/4. P1-11 registers PATCH-074 for authz/skill_filter.py (RequestScopedAuthzCache, request-scoped aauthorize dedup): allocation grows from 79/4 to 80/4, total 83 to 84; previous_code_files/previous_document_files re-anchor to base cf7b933662a1cf594754fc991b4d45775b621ff6's allocation 79/4. Ledger fix for train/unified-p1 (local HEAD 255bac80f): registers PATCH-075 (runtime/checkpointer/async_provider.py) and PATCH-076 (runtime/store/async_provider.py) for P1-01, plus PATCH-077 (config/database_config.py) for P1-02 and PATCH-078 (persistence/models/run_event.py) and PATCH-079 (persistence/migrations/versions/0049_run_events_message_id.py) for P1-04, which the check against origin/develop 6219300ab also reported as unregistered. The allocation grows from 80/4 to 85/4, total 84 to 89; previous_code_files/previous_document_files re-anchor to origin/develop 6219300ab's allocation 79/4."
  },
  "patches": [
    {
      "id": "PATCH-002",
      "paths": [
        "backend/packages/harness/deerflow/extensions/notify.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/agentplatform/test_extension_task_lifecycle.py -q -p no:cacheprovider",
        "result": "16 passed in 9.88s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-002.log). notify.py RunEvidenceEnvelope task-lifecycle seam."
      }
    },
    {
      "id": "PATCH-005",
      "paths": [
        "backend/packages/harness/deerflow/agents/middlewares/tool_receipt_middleware.py",
        "backend/packages/harness/deerflow/tools/builtins/task_tool.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/agentplatform/test_tool_receipt_middleware.py tests/contracts/test_agentplatform_extension_boundary.py tests/unit/extensions/test_extension_registry.py tests/unit/extensions/test_extension_loader.py tests/unit/extensions/test_extension_injection.py tests/unit/extensions/test_extension_api_contracts.py -q -p no:cacheprovider",
        "result": "171 passed in 12.90s (Wave 5-b, 2026-12-24) | F3 STD-M10 re-run (2026-12-26): passed within 722-passed F3 suite; ToolReceiptMiddleware binds tool_call_id via RuntimeEvidenceHooks.bind_tool_call_evidence without importing agentplatform_extension (test_extension_api_contracts.py 2 dist-info version checks require CI uv sync 0.2.9 vs local shared venv 0.2.1)."
      }
    },
    {
      "id": "PATCH-006",
      "paths": [
        "backend/packages/harness/deerflow/persistence/bootstrap.py",
        "backend/packages/harness/deerflow/persistence/migrations/env.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "closed",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/persistence/test_unified_chain_adoption.py -q -p no:cacheprovider",
        "result": "10 passed in 6.00s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-006.log). unified-chain adoption machinery."
      }
    },
    {
      "id": "PATCH-007",
      "paths": [
        "backend/packages/harness/deerflow/uploads/code_evidence.py"
      ],
      "verification_status": "historical",
      "lifecycle_status": "open"
    },
    {
      "id": "PATCH-008",
      "paths": [
        "backend/packages/harness/deerflow/uploads/code_analysis.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/gateway/test_code_analysis.py tests/unit/agentplatform/test_analyze_code_evidence_tool.py tests/unit/sandbox/test_sandbox_tools_security.py tests/unit/resources/test_canonical_sandbox.py tests/integration/workflows/test_v2_run_record.py -q",
        "result": "213 passed (candidate incorporating develop cf10c6136)"
      }
    },
    {
      "id": "PATCH-009",
      "paths": [
        "backend/packages/harness/deerflow/persistence/models/workflow_v2.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && DEERFLOW_REQUIRE_POSTGRES_TESTS=1 DEERFLOW_TEST_POSTGRES_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55432/deerflow_test .venv/bin/pytest tests/integration/persistence/test_migration_dual_dialect.py tests/integration/persistence/test_migration_schema.py tests/unit/persistence/test_unified_chain_adoption.py tests/integration/persistence/test_migration_0025_repair_run_change_seq.py tests/integration/persistence/test_receipt_migration.py tests/test_migration_0047_mcp_oauth_tokens.py tests/unit/persistence/test_persistence_bootstrap.py tests/integration/persistence/test_migrate_visibility_app_pending_index.py tests/contracts/test_visibility_applications.py -q --tb=short",
        "result": "2026-12-27 (PR #272 review fix, Issue #259): added ix_workflow_definition_versions_name index to WorkflowDefinitionVersionRow matching 20260715_workflow_v2_runtime.py; test_migration_dual_dialect.py passed on SQLite and live PG16 (0 drifts across tables, columns, nullability, defaults, types, indexes, unique constraints, and FKs incl. ondelete); test_migration_schema.py 10 passed in 44.60s; combined suite 151 passed, 7 skipped (stale down_revisions assertion updated before rerun)."
      }
    },
    {
      "id": "PATCH-010",
      "paths": [
        "backend/packages/harness/deerflow/agents/lead_agent/agent.py",
        "backend/packages/harness/deerflow/agents/lead_agent/prompt.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/agentplatform/test_frozen_agent_inputs.py tests/unit/agentplatform/test_agent_bootstrap_seam.py -q",
        "result": "Wave 2-d merge (2026-12-23, 18 passed) | F3 SPEC-H6/SPEC-L2 re-run (2026-12-26): passed within 722-passed F3 suite; lead_agent/agent.py applies offline policy to frozen skills and enforces frozen allowed-tools across post-appended and middleware-declared tools."
      }
    },
    {
      "id": "PATCH-011",
      "paths": [
        "backend/packages/harness/deerflow/persistence/engine.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/persistence/test_unified_chain_adoption.py tests/integration/persistence/test_migration_schema.py -q -p no:cacheprovider",
        "result": "18 passed in 10.54s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-011.log). engine run_async WAL bridge on SQLite."
      }
    },
    {
      "id": "PATCH-012",
      "paths": [
        "backend/packages/harness/deerflow/sandbox/local/local_sandbox_provider.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && PYTHONPATH=.:tests UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync pytest tests/unit/resources/test_run_skill_view_gc.py tests/unit/resources/test_run_skill_views.py tests/unit/resources/test_run_skill_view_lifecycle.py tests/unit/resources/test_resource_storage.py tests/unit/resources/test_canonical_sandbox.py tests/unit/gateway/test_run_skill_view_events.py tests/unit/gateway/test_canonical_agent_run.py tests/test_gateway_services.py tests/unit/gateway/test_canonical_mode_legacy_name_run.py tests/unit/gateway/test_resources_api_skill_import.py tests/unit/gateway/test_reload_boundary.py tests/test_gateway_lifespan_shutdown.py tests/unit/runtime/test_gateway_run_recovery.py tests/test_aio_sandbox_provider.py tests/unit/sandbox/test_local_sandbox_provider_mounts.py tests/unit/sandbox/test_edge_cases_local_sandbox_provider.py tests/unit/sandbox/test_edge_cases_local_sandbox.py tests/unit/sandbox/test_three_way_skills_mount_e2e.py tests/unit/sandbox/test_sandbox_middleware.py tests/unit/sandbox/test_sandbox_middleware_edge_cases.py tests/unit/sandbox/test_edge_cases_sandbox_middleware_2.py tests/unit/sandbox/test_ensure_sandbox_initialized.py tests/unit/sandbox/test_sandbox_identity.py tests/unit/workflows/test_canonical_registry.py tests/unit/workflows/test_v2_store.py tests/unit/workflows/test_v2_worker.py tests/unit/workflows/test_workflow_worker_package.py tests/unit/workflows/test_workflow_view_cleanup.py tests/integration/workflows/test_v2_run_record.py tests/test_threads_router.py tests/integration/api/test_canonical_run_skill_projection_e2e.py tests/test_config_version.py tests/unit/scripts/test_intranet_config_contract.py tests/unit/scripts/test_app_config_reload.py -q",
        "result": "996 passed, 9 skipped in 387.59s (focused resources/sandbox/gateway/workflow/provider/config/reload run, 2026-12-20; includes T4 test_run_skill_view_gc.py and gateway lifespan task wiring); backend-blocking-io lane 149 passed in 43.19s (TEST_LANE_DURATION 73s, status=0); fault-zeroing worker runtime + entry equivalence 22 passed in 235.12s; ruff check/format pass; check_documents.py and check_upstream_patches.py pass Wave 2-c (2026-12-23, merge v2.2.0): local_sandbox_provider.py merged on the upstream v2.2.0 base — RUN_SKILL_VIEW_RESOLVER hook, forced-view branch, sandbox_matches_identity and is_thread_bound/is_run_bound retained; upstream sandbox.environment passthrough absorbed; py_compile + ruff pass; focused sandbox tests passed in a dev-log isolated copy — CONFLICT_LEDGER §10."
      }
    },
    {
      "id": "PATCH-014",
      "paths": [
        "backend/packages/harness/deerflow/persistence/migrations/versions/0001_baseline.py"
      ],
      "verification_status": "historical",
      "lifecycle_status": "open"
    },
    {
      "id": "PATCH-015",
      "paths": [
        "backend/packages/harness/deerflow/persistence/migrations/_chain_meta.py",
        "backend/packages/harness/deerflow/persistence/migrations/alembic.ini",
        "backend/packages/harness/deerflow/persistence/migrations/versions/20260908_unify_migration_chains.py",
        "backend/packages/harness/deerflow/persistence/migrations/versions/20261001_rejoin_upstream_line.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && DEERFLOW_REQUIRE_POSTGRES_TESTS=1 DEERFLOW_TEST_POSTGRES_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:55432/deerflow_test .venv/bin/pytest tests/integration/persistence/test_migration_dual_dialect.py tests/integration/persistence/test_migration_schema.py tests/unit/persistence/test_unified_chain_adoption.py tests/integration/persistence/test_migration_0025_repair_run_change_seq.py tests/integration/persistence/test_receipt_migration.py tests/test_migration_0047_mcp_oauth_tokens.py tests/unit/persistence/test_persistence_bootstrap.py tests/integration/persistence/test_migrate_visibility_app_pending_index.py tests/contracts/test_visibility_applications.py -q --tb=short",
        "result": "2026-12-27 (PR #272 review fix, Issue #259): guarded _is_create_all_current with _CONTROL_PLANE_SENTINEL_TABLES and stamped resolved ScriptDirectory head instead of MERGE_REVISION (0 revisions replayed on full create_all DB; clean-subprocess runtime-only CLI upgrade and bootstrap_schema both reach 20261227_fix_vis_pending_idx with full 81-table schema). Combined SQLite + live PG16 suite: 151 passed, 7 skipped (1 stale down_revisions assertion fixed and rerun: test_migration_schema.py 10 passed in 44.60s); test_migration_gate.py 15 passed in 6.71s; ruff check/format pass."
      }
    },
    {
      "id": "PATCH-016",
      "paths": [
        "backend/packages/harness/deerflow/sandbox/local/local_sandbox.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/sandbox/test_encoding_sniffing.py -q -p no:cacheprovider",
        "result": "32 passed in 5.64s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-016 rerun). LocalSandbox.read_file GB18030 sniffing seam; the read-only projected-copy case in test_local_sandbox_provider_mounts.py is a PATCH-047-surface test stub recorded in DoD_CHECKLIST.md."
      }
    },
    {
      "id": "PATCH-017",
      "paths": [
        "backend/packages/harness/deerflow/sandbox/tools.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && PYTHONPATH=.:tests UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync pytest tests/unit/resources/test_run_skill_views.py tests/unit/resources/test_run_skill_view_lifecycle.py tests/unit/resources/test_resource_storage.py tests/unit/resources/test_canonical_sandbox.py tests/unit/gateway/test_run_skill_view_events.py tests/unit/gateway/test_canonical_agent_run.py tests/test_gateway_services.py tests/unit/gateway/test_canonical_mode_legacy_name_run.py tests/unit/gateway/test_resources_api_skill_import.py tests/unit/runtime/test_gateway_run_recovery.py tests/test_aio_sandbox_provider.py tests/unit/sandbox/test_local_sandbox_provider_mounts.py tests/unit/sandbox/test_edge_cases_local_sandbox_provider.py tests/unit/sandbox/test_edge_cases_local_sandbox.py tests/unit/sandbox/test_three_way_skills_mount_e2e.py tests/unit/sandbox/test_sandbox_middleware.py tests/unit/sandbox/test_sandbox_middleware_edge_cases.py tests/unit/sandbox/test_edge_cases_sandbox_middleware_2.py tests/unit/sandbox/test_ensure_sandbox_initialized.py tests/unit/sandbox/test_sandbox_identity.py tests/unit/workflows/test_canonical_registry.py tests/unit/workflows/test_v2_store.py tests/unit/workflows/test_v2_worker.py tests/unit/workflows/test_workflow_worker_package.py tests/unit/workflows/test_workflow_view_cleanup.py tests/integration/workflows/test_v2_run_record.py tests/test_threads_router.py tests/integration/api/test_canonical_run_skill_projection_e2e.py -q",
        "result": "389 passed in 12.47s on F7 focused sandbox/tools verification (test_sandbox_identity.py, test_ensure_sandbox_initialized.py, test_sandbox_tools_security.py, test_encoding_sniffing.py; 2026-12-26) after STD-L7 added logger.warning to 6 silent except blocks in sandbox/tools.py (historical: 881 passed 2026-12-20; Wave 2-c CONFLICT_LEDGER §10)."
      }
    },
    {
      "id": "PATCH-018",
      "paths": [
        "backend/packages/harness/deerflow/sandbox/encoding.py"
      ],
      "verification_status": "historical",
      "lifecycle_status": "open"
    },
    {
      "id": "PATCH-019",
      "paths": [
        "backend/packages/harness/deerflow/sandbox/search.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/sandbox/test_encoding_sniffing.py -q -p no:cacheprovider",
        "result": "32 passed in 5.50s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-019.log). grep strict-decode + encoding-label seam."
      }
    },
    {
      "id": "PATCH-020",
      "paths": [
        "backend/packages/harness/deerflow/agents/middlewares/tool_error_handling_middleware.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/test_tool_error_handling_middleware.py -q -p no:cacheprovider",
        "result": "43 passed in 4.93s (Wave 5-b, 2026-12-24) | F3 SPEC-M6 re-run (2026-12-26): passed within 722-passed F3 suite; _filter_workflow_subagent_middlewares retains SystemMessageCoalescingMiddleware, ModelContentCompatibilityMiddleware, and PiiRedactionMiddleware."
      }
    },
    {
      "id": "PATCH-021",
      "paths": [
        "backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && PYTHONPATH=.:tests UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync pytest tests/unit/resources/test_run_skill_view_gc.py tests/unit/resources/test_run_skill_views.py tests/unit/resources/test_run_skill_view_lifecycle.py tests/unit/resources/test_resource_storage.py tests/unit/resources/test_canonical_sandbox.py tests/unit/gateway/test_run_skill_view_events.py tests/unit/gateway/test_canonical_agent_run.py tests/test_gateway_services.py tests/unit/gateway/test_canonical_mode_legacy_name_run.py tests/unit/gateway/test_resources_api_skill_import.py tests/unit/gateway/test_reload_boundary.py tests/test_gateway_lifespan_shutdown.py tests/unit/runtime/test_gateway_run_recovery.py tests/test_aio_sandbox_provider.py tests/unit/sandbox/test_local_sandbox_provider_mounts.py tests/unit/sandbox/test_edge_cases_local_sandbox_provider.py tests/unit/sandbox/test_edge_cases_local_sandbox.py tests/unit/sandbox/test_three_way_skills_mount_e2e.py tests/unit/sandbox/test_sandbox_middleware.py tests/unit/sandbox/test_sandbox_middleware_edge_cases.py tests/unit/sandbox/test_edge_cases_sandbox_middleware_2.py tests/unit/sandbox/test_ensure_sandbox_initialized.py tests/unit/sandbox/test_sandbox_identity.py tests/unit/workflows/test_canonical_registry.py tests/unit/workflows/test_v2_store.py tests/unit/workflows/test_v2_worker.py tests/unit/workflows/test_workflow_worker_package.py tests/unit/workflows/test_workflow_view_cleanup.py tests/integration/workflows/test_v2_run_record.py tests/test_threads_router.py tests/integration/api/test_canonical_run_skill_projection_e2e.py tests/test_config_version.py tests/unit/scripts/test_intranet_config_contract.py tests/unit/scripts/test_app_config_reload.py -q",
        "result": "996 passed, 9 skipped in 387.59s (focused resources/sandbox/gateway/workflow/provider/config/reload run, 2026-12-20; includes T4 test_run_skill_view_gc.py and gateway lifespan task wiring); backend-blocking-io lane 149 passed in 43.19s (TEST_LANE_DURATION 73s, status=0); fault-zeroing worker runtime + entry equivalence 22 passed in 235.12s; ruff check/format pass; check_documents.py and check_upstream_patches.py pass Wave 2-c (2026-12-23, merge v2.2.0): aio_sandbox_provider.py conflict resolved semantically — PATCH-021/047 run skill-view seams and read-only bound queries retained on the upstream v2.2.0 base (quarantine/reuse policy/monotonic idle/rollback/shutdown additions absorbed); py_compile + ruff pass; focused sandbox tests passed in a dev-log isolated copy — CONFLICT_LEDGER §10."
      }
    },
    {
      "id": "PATCH-022",
      "paths": [
        "backend/packages/harness/deerflow/community/ragflow/tools.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/knowledge/test_ragflow_tools.py -q -p no:cacheprovider",
        "result": "80 passed in 5.67s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-022 rerun) after aligning the [connection] case with the §51-sanitized message that sibling tests :841/:858 pin; merged production keeps the local endpoint-masking contract."
      }
    },
    {
      "id": "PATCH-024",
      "paths": [
        "backend/packages/harness/deerflow/extensions/__init__.py",
        "backend/packages/harness/deerflow/extensions/registry.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/extensions/test_extension_registry.py tests/test_run_worker_delivery.py tests/unit/knowledge/test_retrieval_receipts.py -q -p no:cacheprovider",
        "result": "69 passed in 7.10s (Wave 5-b, 2026-12-24) | F3 SPEC-H5 re-run (2026-12-26): passed within 722-passed F3 suite; ExtensionRegistry.tools() and LoadedExtensions.tool_contributors restored so agentplatform_extension.install() registers LocalToolContributor."
      }
    },
    {
      "id": "PATCH-025",
      "paths": [
        "backend/packages/harness/deerflow/models/openai_codex_provider.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/test_codex_provider.py -q -p no:cacheprovider",
        "result": "47 passed in 5.28s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-025.log). Codex _safe_error_detail bounded rendering."
      }
    },
    {
      "id": "PATCH-026",
      "paths": [
        "backend/packages/harness/deerflow/runtime/journal.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/runtime/test_run_journal.py tests/unit/gateway/test_first_token_timing.py -q -p no:cacheprovider",
        "result": "165 passed in 7.61s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-026.log). RunJournal first-token TTFT."
      }
    },
    {
      "id": "PATCH-027",
      "paths": [
        "backend/packages/harness/deerflow/runtime/runs/worker.py",
        "backend/packages/harness/deerflow/runtime/runs/manager.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/test_run_worker_delivery.py tests/unit/knowledge/test_retrieval_receipts.py -q -p no:cacheprovider",
        "result": "48 passed in 6.87s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-027.log). run-completion evidence archive hook."
      }
    },
    {
      "id": "PATCH-028",
      "paths": [
        "backend/packages/harness/deerflow/subagents/executor.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/test_subagent_executor.py tests/unit/knowledge/test_retrieval_receipts.py -q",
        "result": "expand phase (ticket #64 assembly seam rides on this file): 124 passed | Wave 2-d merge (2026-12-23, merge v2.2.0): executor.py semantic union; retrieval_receipts harvest kept inside upstream cleanup_execution/await_drained; isolated executor suite 301 passed + retrieval_receipts passed, py_compile+ruff pass (CONFLICT_LEDGER §11)."
      }
    },
    {
      "id": "PATCH-029",
      "paths": [
        "backend/packages/harness/deerflow/subagents/registry.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/gateway/test_managed_subagent_registry.py -q -p no:cacheprovider",
        "result": "8 passed in 5.00s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-029.log). managed subagent runtime override retention."
      }
    },
    {
      "id": "PATCH-030",
      "paths": [
        "backend/packages/harness/deerflow/agents/middlewares/input_sanitization_middleware.py",
        "backend/packages/harness/deerflow/client.py",
        "backend/packages/harness/deerflow/extensions/gateway.py",
        "backend/packages/harness/deerflow/skills/frontmatter.py",
        "backend/packages/harness/deerflow/skills/projection.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/gateway/test_input_sanitization_middleware.py tests/unit/models/test_client.py tests/unit/channels/test_github_webhooks.py tests/unit/gateway/test_gateway_request_path.py -q -p no:cacheprovider",
        "result": "551 passed, 13 skipped in 14.04s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-030.log). lane/test-env hardening bundle."
      }
    },
    {
      "id": "PATCH-031",
      "paths": [
        "backend/packages/harness/deerflow/persistence/models/legacy_tables.py",
        "backend/packages/harness/deerflow/persistence/models/__init__.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/integration/persistence/test_migration_schema.py -q -p no:cacheprovider ; cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/persistence/test_migration_versions.py -q -p no:cacheprovider",
        "result": "8 + 12 passed across test_migration_schema.py and test_migration_versions.py per-file (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-031 reruns). A combined-run duplicate-table-registration setup artifact in test_migrate_skill_applications.py is recorded in DoD_CHECKLIST.md."
      }
    },
    {
      "id": "PATCH-033",
      "paths": [
        "backend/packages/harness/deerflow/extensions/ordering.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/extensions/test_extension_ordering.py -q -p no:cacheprovider",
        "result": "12 passed in 10.95s (2026-12-26, F7 post-merge v2.2.0 re-run on origin/develop 0af890af6)."
      }
    },
    {
      "id": "PATCH-034",
      "paths": [
        "backend/packages/harness/deerflow/tools/builtins/update_agent_tool.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/tools/test_update_agent_tool.py -q -p no:cacheprovider",
        "result": "34 passed in 9.23s (2026-12-26, F7 post-merge v2.2.0 re-run on origin/develop 0af890af6)."
      }
    },
    {
      "id": "PATCH-036",
      "paths": [
        "backend/packages/harness/deerflow/uploads/code_analysis.py",
        "backend/packages/harness/deerflow/sandbox/tools.py"
      ],
      "verification_status": "historical",
      "lifecycle_status": "open"
    },
    {
      "id": "PATCH-038",
      "paths": [
        "backend/packages/harness/deerflow/extensions/__init__.py",
        "backend/packages/harness/deerflow/extensions/registry.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/extensions/test_extension_registry.py tests/unit/extensions/test_extension_loader.py tests/contracts/test_agentplatform_extension_boundary.py -q",
        "result": "21 passed (Wave 2-a, 2026-12-23) | F3 SPEC-H5 re-run (2026-12-26): passed within 722-passed F3 suite; ExtensionRegistry single-provider checks intact alongside restored tools() bucket (mark/rollback_to/discard)."
      }
    },
    {
      "id": "PATCH-039",
      "paths": [
        "backend/packages/harness/deerflow/tools/tools.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/workflows/test_v2_executor_bridge_seam_contract.py tests/unit/workflows/test_v2_agent_adapter.py tests/unit/tools/test_tool_deduplication.py -q -p no:cacheprovider",
        "result": "42 passed in 15.21s (2026-12-26, F7 post-merge v2.2.0 re-run on origin/develop 0af890af6)."
      }
    },
    {
      "id": "PATCH-040",
      "paths": [
        "backend/packages/harness/deerflow/subagents/executor.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/test_subagent_executor.py -q",
        "result": "seam kept (2026-12-23 Wave 2-a: resolve_subagent_middlewares resolver and subagent_middlewares single-provider bucket present in the merged tree; consumer seam subagents/executor.py:1166 is UU — executor-suite re-verification pending that later batch; registry seam-bucket contract test_extension_registry.py 21 passed; historical: 106 passed 2026-10-13) | Wave 2-d merge (2026-12-23, merge v2.2.0): executor.py seam resolve_subagent_middlewares kept and ordered before upstream authorization Layer-1 declared-tool pass; isolated seam regression 1 passed, executor suite 301 passed, py_compile+ruff pass (CONFLICT_LEDGER §11)."
      }
    },
    {
      "id": "PATCH-041",
      "paths": [
        "backend/packages/harness/deerflow/agents/lead_agent/agent.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/agentplatform/test_agent_bootstrap_seam.py -q -p no:cacheprovider",
        "result": "6 passed in 10.98s (Wave 5-b, 2026-12-24) | F3 SPEC-H6/SPEC-L2 re-run (2026-12-26): passed within 722-passed F3 suite; lead_agent/agent.py keeps builtin tool override seam intact alongside post-append/middleware frozen skill tool closure."
      }
    },
    {
      "id": "PATCH-046",
      "paths": [
        "backend/packages/harness/deerflow/agents/lead_agent/prompt.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync pytest tests/unit/gateway/test_lead_agent_edge_cases.py tests/unit/gateway/test_lead_agent_prompt.py tests/unit/gateway/test_lead_agent_prompt_additional_edge_cases.py -q && make test",
        "result": "100 lead-agent prompt tests pass (identity role line, product_identity override, placeholder preservation). backend-standard lane 2026-12-12: 27248 passed, 237 skipped; the two environment-dependent flakes (feishu event-loop timing; lark-broker proxy returning 502 on the loopback connection) touch no file this patch modifies. | Wave 2-d merge (2026-12-23, merge v2.2.0): product_identity/role_identity kept; upstream interaction_policy placeholders/bash_available/overlay absorbed; isolated prompt/lead-agent battery 318 passed (2 out-of-scope failures), py_compile+ruff pass (CONFLICT_LEDGER §11)."
      }
    },
    {
      "id": "PATCH-047",
      "paths": [
        "backend/packages/harness/deerflow/sandbox/identity.py",
        "backend/packages/harness/deerflow/sandbox/middleware.py",
        "backend/packages/harness/deerflow/sandbox/tools.py",
        "backend/packages/harness/deerflow/sandbox/local/local_sandbox_provider.py",
        "backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox_provider.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/resources/test_run_skill_views.py tests/unit/resources/test_run_skill_view_lifecycle.py tests/unit/resources/test_resource_storage.py tests/unit/resources/test_canonical_sandbox.py tests/unit/gateway/test_canonical_agent_run.py tests/unit/gateway/test_resources_api_skill_import.py tests/unit/gateway/test_run_skill_view_events.py tests/unit/sandbox/test_sandbox_identity.py tests/unit/sandbox/test_ensure_sandbox_initialized.py tests/unit/sandbox/test_three_way_skills_mount_e2e.py tests/unit/workflows/test_canonical_registry.py tests/unit/workflows/test_v2_store.py tests/unit/workflows/test_v2_worker.py tests/unit/workflows/test_workflow_view_cleanup.py tests/unit/workflows/test_workflow_worker_package.py tests/unit/runtime/test_gateway_run_recovery.py -q -p no:cacheprovider",
        "result": "290 passed in 38.85s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-047 subset rerun) on the canonical-run/frozen-skill-view seam; the full 29-file run test-stub incompatibilities (services.py MagicMock-await, sandbox lease stub, read-only mount) are bucketed in DoD_CHECKLIST.md. | F7 (2026-12-26): 389 passed in 12.47s on sandbox/tools.py STD-L7 logging verification."
      }
    },
    {
      "id": "PATCH-048",
      "paths": [
        "backend/packages/harness/deerflow/agents/middlewares/skill_activation_middleware.py",
        "backend/packages/harness/deerflow/agents/lead_agent/agent.py",
        "backend/packages/harness/deerflow/agents/lead_agent/prompt.py",
        "backend/packages/harness/deerflow/skills/slash.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/agentplatform/test_frozen_skill_wiring.py tests/unit/gateway/test_lead_agent_prompt.py -q -p no:cacheprovider",
        "result": "46 passed in 5.99s (Wave 5-b) | F3 SPEC-H6/SPEC-L2 re-run (2026-12-26): passed within 722-passed F3 suite; SkillActivationMiddleware._load_skill_registry_by_path() and lead_agent/agent.py apply offline skill policy to skills_override/frozen skills."
      }
    },
    {
      "id": "PATCH-050",
      "paths": [
        "backend/packages/harness/deerflow/agents/middlewares/token_usage_middleware.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/test_token_usage_middleware.py -q -p no:cacheprovider",
        "result": "126 passed in 7.05s (2026-12-26, F7 STD-M6 recovery of all 33 missing local tests from fbd01dd59)."
      }
    },
    {
      "id": "PATCH-051",
      "paths": [
        "backend/packages/harness/deerflow/config/summarization_config.py",
        "backend/packages/harness/deerflow/agents/middlewares/summarization_middleware.py",
        "backend/packages/harness/deerflow/models/factory.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/gateway/test_summarization_middleware.py tests/unit/gateway/test_summarization_summary_text.py tests/unit/gateway/test_middleware_release_policy.py tests/test_model_factory.py tests/unit/scripts/test_intranet_config_contract.py tests/unit/scripts/test_config_modules.py tests/test_config_version.py tests/unit/scripts/test_app_config_reload.py -q && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/test_threads_router.py -k compact -q && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/contracts -q",
        "result": "focused 513 passed, 1 warning in 16.46s; compact integration 5 passed; contracts 750 passed, 22 warnings in 364.64s; ruff check/format pass; check_documents.py, check_doc_hygiene.sh, check_config_version.sh and check_upstream_patches.py pass (2026-12-21) | Wave 2-e merge (2026-12-23, merge v2.2.0): models/factory.py semantic union on upstream v2.2.0 base — PATCH-051 _DEFAULT_MAX_TOKENS/profile clamp/small-window skip helpers and post-construction _apply_default_max_tokens kept; upstream reasoning contract/metadata/thinking/request_admission/defaults absorbed; isolated union model-factory suite 206 passed (wizard 2 under scripts PYTHONPATH), py_compile+ruff pass (CONFLICT_LEDGER §12)."
      }
    },
    {
      "id": "PATCH-052",
      "paths": [
        "backend/packages/harness/deerflow/subagents/batch_service.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:tests uv run --no-sync pytest tests/unit/gateway/test_subagent_batch_tool_scope.py tests/unit/agentplatform/test_frozen_agent_inputs.py tests/unit/gateway/test_subagent_batch_service.py tests/unit/gateway/test_subagent_runtime.py tests/unit/agentplatform/test_tool_assembler.py tests/unit/agentplatform/test_tool_assembly_concurrency.py tests/unit/gateway/test_services_behavior.py -q",
        "result": "133 passed (2026-12-22) | F3 STD-M10 re-run (2026-12-26): passed within 722-passed F3 suite; subagents/batch_service.py removes direct agentplatform_extension imports while retaining knowledge_search removal (verified by test_harness_boundary.py)."
      }
    },
    {
      "id": "PATCH-053",
      "paths": [
        "backend/packages/harness/deerflow/agents/AGENTS.md",
        "backend/packages/harness/deerflow/agents/middlewares/read_before_write_middleware.py",
        "backend/packages/harness/deerflow/agents/thread_state.py",
        "backend/packages/harness/deerflow/community/aio_sandbox/aio_sandbox.py",
        "backend/packages/harness/deerflow/runtime/context_compaction.py",
        "backend/packages/harness/deerflow/subagents/builtins/bash_agent.py",
        "backend/packages/harness/deerflow/subagents/builtins/general_purpose.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/test_context_compaction.py tests/test_thread_state_reducers.py tests/unit/sandbox/test_read_before_write_middleware.py tests/unit/extensions/test_extension_ordering.py -q -p no:cacheprovider",
        "result": "185 passed in 17.75s (Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/PATCH-053.log). read_marks persistence + compaction carry."
      }
    },
    {
      "id": "PATCH-054",
      "paths": [
        "backend/packages/harness/deerflow/agents/middlewares/AGENTS.md"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "python3 scripts/check_documents.py && python3 scripts/check_upstream_patches.py --base 0af890af68ba5884dd8565fa78a78353104618ac --upstream-baseline 58fc5bd5b8e6ea46538e9481ba06ca2a46e14e2a",
        "result": "check_documents.py passed (no findings); check_upstream_patches.py passed (66/66: 62 code + 4 documents, 0 errors; 2026-12-26 F7)."
      }
    },
    {
      "id": "PATCH-055",
      "paths": [
        "backend/packages/harness/deerflow/agents/lead_agent/prompt.py",
        "backend/packages/harness/deerflow/agents/middlewares/skill_activation_middleware.py",
        "backend/packages/harness/deerflow/skills/AGENTS.md",
        "backend/packages/harness/deerflow/skills/projection.py",
        "backend/packages/harness/deerflow/skills/slash.py",
        "backend/packages/harness/deerflow/skills/storage/skill_storage.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/skills/test_skill_storage.py tests/unit/skills/test_skill_projection.py tests/unit/skills/test_skills_loader.py -q -p no:cacheprovider",
        "result": "103 passed in 5.98s (Wave 5-b) | F3 SPEC-L2 re-run (2026-12-26): passed within 722-passed F3 suite; _load_skill_registry_by_path() applies apply_offline_skill_policy to skills_override."
      }
    },
    {
      "id": "PATCH-056",
      "paths": [
        "backend/packages/harness/deerflow/persistence/migrations/versions/20261223_rejoin_upstream_v220.py",
        "backend/packages/harness/deerflow/persistence/migrations/AGENTS.md"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=backend/packages/harness alembic -c backend/packages/harness/deerflow/persistence/migrations/alembic.ini heads; cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/persistence/test_unified_chain_adoption.py tests/integration/persistence/test_migration_schema.py -q -p no:cacheprovider",
        "result": "alembic heads single-head 20261223_rejoin_upstream_v220 (head); unified_chain_adoption 10 passed + migration_schema 8 passed (Wave 5-b merged-tree re-runs, Wave 5-b merged-tree re-run (2026-12-24), evidence dev-log/wave5b-audit/evidence/). Wave 1-b migration rejoin pair."
      }
    },
    {
      "id": "PATCH-057",
      "paths": [
        "backend/packages/harness/deerflow/skills/tool_policy.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "UV_CACHE_DIR=/tmp/deer-flow-uv-cache backend/.venv/bin/pytest backend/tests/unit/agentplatform/test_frozen_agent_inputs.py backend/tests/contracts/test_bundled_skill_allowed_tools.py backend/tests/unit/workflows/test_tool_entry_parity.py backend/tests/unit/tools/test_skill_policy_deferred_discovery.py backend/tests/unit/gateway/test_lead_agent_skills.py -q",
        "result": "Passed (Issue #257 / P0-10, 2026-12-26). Unrestricted sibling skills preserve allow-all alongside narrow/empty allowed-tools siblings; all 7 affected bundled agents assemble complete tool sets."
      }
    },
    {
      "id": "PATCH-060",
      "paths": [
        "backend/packages/harness/deerflow/skills/parser.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "UV_CACHE_DIR=/tmp/deer-flow-uv-cache backend/.venv/bin/pytest backend/tests/unit/workflows/test_skills_parser.py backend/tests/unit/workflows/test_parser_edge_cases.py backend/tests/contracts/test_bundled_skill_allowed_tools.py -q",
        "result": "Passed (Issue #257 / P0-10, 2026-12-26). Portable tool aliases normalize identically for both YAML list and space-separated string declarations in harness; canonical skill_parser rejects scalar strings per Ticket 42 API contract and delegates list normalization to harness."
      }
    },
    {
      "id": "PATCH-058",
      "paths": [
        "backend/packages/extension-api/deerflow_extension_api/__init__.py",
        "backend/packages/extension-api/deerflow_extension_api/contracts.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/extensions/test_extension_api_contracts.py tests/unit/extensions/test_extension_registry.py tests/unit/extensions/test_extension_loader.py -q -p no:cacheprovider",
        "result": "110 passed in 7.26s (2026-12-26, F7 STD-L1 extension-api supervision registration)."
      }
    },
    {
      "id": "PATCH-059",
      "paths": [
        "backend/packages/harness/deerflow/capabilities/builtin.json"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd frontend && pnpm rstest run tests/unit/core/api/static-mode.test.ts",
        "result": "15 passed (PR #247 R2 SPEC-M13 fix, 2026-12-26). Replaced 5 DeerFlow setup copy entries with iDeer in backend builtin.json and frontend builtin.demo.json; plugin-gallery.tsx renders source copy directly."
      }
    },
    {
      "id": "PATCH-032",
      "paths": [
        "backend/packages/harness/deerflow/utils/readability.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=backend/packages/harness:backend/packages/extension-api:backend/packages/agentplatform-extension:backend backend/.venv/bin/python -m pytest backend/tests/unit/utils/test_readability.py backend/tests/unit/tools/test_readability_edge_cases.py -q",
        "result": "passed within 722-passed F3 R2 verification run (2026-12-26; includes test_readability.py, test_readability_edge_cases.py, and test_web_fetch_relative_links.py). Guards pure-Python fallback against IndexError/TypeError/ValueError and unconditionally skips readabilipy have_node() whenever node_modules is missing regardless of IDEER_NETWORK_MODE."
      }
    },
    {
      "id": "PATCH-049",
      "paths": [
        "backend/packages/harness/deerflow/agents/middlewares/loop_detection_middleware.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=backend/packages/harness:backend/packages/extension-api:backend/packages/agentplatform-extension:backend backend/.venv/bin/python -m pytest backend/tests/test_loop_detection_middleware.py -q",
        "result": "passed within 439 passed F3 verification run (2026-12-26). Restores {count}/{hard_limit} budget and minimal build/validation wrap-up guidance in _TOOL_FREQ_WARNING_MSG."
      }
    },
    {
      "id": "PATCH-061",
      "paths": [
        "backend/packages/harness/deerflow/community/aio_sandbox/local_backend.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv --directory backend run --no-sync pytest tests/unit/scripts/test_intranet_config_contract.py tests/test_aio_sandbox_local_backend.py -k \"not real_traffic and not live\" -q",
        "result": "290 passed, 3 deselected in 9.24s (Issue #252, 2026-12-26). Enforces x86-64/amd64 Docker host architecture alongside Docker Engine >= 28 in _require_restricted_network_support."
      }
    },
    {
      "id": "PATCH-062",
      "paths": [
        "backend/packages/harness/deerflow/agents/middlewares/llm_error_handling_middleware.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/gateway/test_llm_error_middleware_circuit_breaker.py tests/test_llm_error_handling_middleware.py -q",
        "result": "370 passed in 7.66s (PR #288, Stability 100x P0-4a). Process-wide (provider, model) circuit breaker registry; per-call state pinning and endpoint-aware provider keys."
      }
    },
    {
      "id": "PATCH-063",
      "paths": [
        "backend/packages/harness/deerflow/config/app_config.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/runtime/test_run_wall_clock_timeout.py -q",
        "result": "10 passed in 5.97s (Orca item 107, Stability 100x P0-4d). LlmCallConfig.run_timeout_seconds defaults to 2100.0, null disables, booleans rejected; worker bounds run streaming/goal-continuation loop."
      }
    },
    {
      "id": "PATCH-064",
      "paths": [
        "backend/packages/harness/deerflow/models/claude_provider.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/models/test_claude_provider.py -q",
        "result": "101 passed in 6.36s (Orca item 107, Stability 100x P0-4b2). MAX_RETRIES defaults to 1 instead of 3, i.e. 1 total attempt (0 retries), not a single retry."
      }
    },
    {
      "id": "PATCH-065",
      "paths": [
        "backend/packages/harness/deerflow/sandbox/lease.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/sandbox/test_sandbox_leases.py -q",
        "result": "33 passed in 7.20s (Orca item 107, Stability 100x P0-5b). Cancellation drain bounded to 5s grace; late acquire results rolled back under the originating serializer."
      }
    },
    {
      "id": "PATCH-066",
      "paths": [
        "backend/packages/harness/deerflow/config/extensions_config.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/test_extensions_config_freshness.py -q",
        "result": "23 passed in 6.37s (Orca item 107, Stability 100x P0-6.3b). get_extensions_config() hot hits use a single (st_mtime_ns, st_size, st_ino) stat probe and skip SHA-256; misses fall through to the signature probe, and the stat key is published only when the post-read stat matches the pre-read one."
      }
    },
    {
      "id": "PATCH-067",
      "paths": [
        "backend/packages/harness/deerflow/config/managed_models.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/test_extensions_config_freshness.py -q",
        "result": "23 passed in 5.95s (Orca item 107, Stability 100x P0-6.3b; round-1 fix: signature stored in _cache and compared on stat-key misses, metadata-only touches return the cached snapshot without decrypting/rebuilding and refresh the stat key only on a stable post-read stat). merge_managed_models() hot hits probe the catalog and key file with a single stat each and skip SHA-256; a missing catalog is a miss, and the cache is published only when the post-read stat matches."
      }
    },
    {
      "id": "PATCH-068",
      "paths": [
        "backend/packages/harness/deerflow/config/subagents_config.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/contracts/test_gateway_wiring_smoke.py tests/unit/gateway/test_subagent_limit_middleware.py tests/unit/scripts/test_upstream_governance.py -q",
        "result": "54 passed in 20.38s (Orca item 98, M1-02a/M1-02b). MAX_CONCURRENT_SUBAGENTS = 3 now defined in deerflow.config.subagents_config; clean-subprocess smoke asserts executor re-export == 3 and joint executor/middleware/gateway import. tests/test_subagent_executor.py: 331 passed in 18.57s."
      }
    },
    {
      "id": "PATCH-069",
      "paths": [
        "backend/packages/harness/deerflow/agents/middlewares/subagent_limit_middleware.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/contracts/test_gateway_wiring_smoke.py tests/unit/gateway/test_subagent_limit_middleware.py tests/unit/scripts/test_upstream_governance.py -q",
        "result": "54 passed in 20.38s (Orca item 98, M1-02a/M1-02b). SubagentLimitMiddleware imports MAX_CONCURRENT_SUBAGENTS from deerflow.config.subagents_config instead of deerflow.subagents.executor; clean-subprocess smoke imports executor, middleware and gateway together with no sys.modules mocks. tests/test_subagent_executor.py: 331 passed in 18.57s."
      }
    },
    {
      "id": "PATCH-070",
      "paths": [
        "backend/packages/harness/deerflow/runtime/task_supervisor.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/runtime/test_task_supervisor.py tests/unit/knowledge/test_knowledge_worker_supervision.py tests/unit/workflows/test_worker_hot_config.py tests/unit/gateway/test_readiness_degraded.py tests/unit/scripts/test_upstream_governance.py tests/test_gateway_lifespan_shutdown.py tests/unit/scripts/test_compose_default_workers.py -q",
        "result": "71 passed, 9 skipped in 32.90s (Orca item 98, M1-03/M1-06/M1-07/M1-09). BackgroundTaskSupervisor retains strong task references, retrieves and logs exceptions via a done callback with an optional on_error hook, counts errors, and shuts down boundedly returning still-pending names. tests/unit/runtime/test_task_supervisor.py: 7 passed in 6.19s."
      }
    },
    {
      "id": "PATCH-071",
      "paths": [
        "backend/packages/harness/deerflow/community/e2b_sandbox/e2b_sandbox.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/contracts/test_sandbox_adapter_contract.py tests/unit/scripts/test_upstream_governance.py -q",
        "result": "41 passed in 8.65s (Orca item 98, M1-12/13/14). E2B read_file decodes bytes via sniff_decode (UTF-8 -> UTF-8 BOM -> GB18030) into DecodedText and raises typed FileNotFoundError/PermissionError/OSError/UnicodeDecodeError; write_file(append=True) pre-reads bytes via sniff_decode. aio_sandbox.py (M1-13) remains on PATCH-053."
      }
    },
    {
      "id": "PATCH-072",
      "paths": [
        "backend/packages/harness/deerflow/agents/memory/backends/deermem/deer_mem.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/memory/test_deermem_llm_hot_reload.py tests/test_deermem_self_contained.py tests/unit/scripts/test_upstream_governance.py -q",
        "result": "73 passed in 21.13s (Orca item 98, M1-15). DeerMem.refresh_llm updates both _llm and _updater._llm without rebuilding storage or the queue; ruff check passed."
      }
    },
    {
      "id": "PATCH-073",
      "paths": [
        "backend/packages/harness/deerflow/agents/memory/manager.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/memory/test_deermem_llm_hot_reload.py tests/test_deermem_self_contained.py tests/unit/scripts/test_upstream_governance.py -q",
        "result": "73 passed in 21.13s (Orca item 98, M1-15). MemoryManager.refresh_llm default no-op and signature-based _refresh_llm_for_reloaded_config hot-reload the host LLM after an empty-model cold start while skipping explicit backend_config.model and revalidating under _manager_lock; ruff check passed."
      }
    },
    {
      "id": "PATCH-074",
      "paths": [
        "backend/packages/harness/deerflow/authz/skill_filter.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "PYTHONPATH=\"$PWD/backend/packages/harness:$PWD/backend/packages/extension-api:$PWD/backend/packages/agentplatform-extension:$PWD/backend\" UV_CACHE_DIR=/tmp/deer-flow-uv-cache uv run --no-sync --directory backend pytest tests/unit/gateway/test_start_run_query_coalescing.py tests/unit/gateway/test_authz.py -q --tb=short --maxfail=3",
        "result": "113 passed, 8 skipped; tests/test_gateway_services.py::test_pending_cancel_bypasses_thread_metadata_and_logs_failure and test_thread_metadata_timeout_logs_and_run_still_starts: 2 passed in 11.33s."
      }
    },
    {
      "id": "PATCH-075",
      "paths": [
        "backend/packages/harness/deerflow/runtime/checkpointer/async_provider.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/models/test_checkpointer_async_provider.py tests/unit/models/test_store_async_provider.py tests/integration/persistence/test_persistence_migrations_env.py tests/unit/test_database_config_pool.py tests/unit/persistence/test_run_event_message_id.py -q -p no:cacheprovider",
        "result": "68 passed in 21.92s (P1-01/P1-02). SQLite paths apply configure_aiosqlite_pragmas before setup(); Postgres pool takes configurable min_size/max_size (defaults 4/24). ruff check on the five harness files: All checks passed.",
        "exit_code": 0
      }
    },
    {
      "id": "PATCH-076",
      "paths": [
        "backend/packages/harness/deerflow/runtime/store/async_provider.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/models/test_checkpointer_async_provider.py tests/unit/models/test_store_async_provider.py tests/integration/persistence/test_persistence_migrations_env.py tests/unit/test_database_config_pool.py tests/unit/persistence/test_run_event_message_id.py -q -p no:cacheprovider",
        "result": "68 passed in 21.92s (P1-01). configure_aiosqlite_pragmas pins WAL (skipped for :memory:), synchronous=NORMAL, foreign_keys=ON, busy_timeout=30000 before store.setup(). ruff check on the five harness files: All checks passed.",
        "exit_code": 0
      }
    },
    {
      "id": "PATCH-077",
      "paths": [
        "backend/packages/harness/deerflow/config/database_config.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/models/test_checkpointer_async_provider.py tests/unit/models/test_store_async_provider.py tests/integration/persistence/test_persistence_migrations_env.py tests/unit/test_database_config_pool.py tests/unit/persistence/test_run_event_message_id.py -q -p no:cacheprovider",
        "result": "68 passed in 21.92s (P1-02). pool_size default 5->20; checkpointer_pool_min_size 4 / checkpointer_pool_max_size 24 with boolean rejection and min<=max validation. ruff check on the five harness files: All checks passed.",
        "exit_code": 0
      }
    },
    {
      "id": "PATCH-078",
      "paths": [
        "backend/packages/harness/deerflow/persistence/models/run_event.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/models/test_checkpointer_async_provider.py tests/unit/models/test_store_async_provider.py tests/integration/persistence/test_persistence_migrations_env.py tests/unit/test_database_config_pool.py tests/unit/persistence/test_run_event_message_id.py -q -p no:cacheprovider ; cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/integration/persistence/test_migration_schema.py tests/unit/persistence/test_unified_chain_adoption.py -q -p no:cacheprovider",
        "result": "68 passed in 21.92s and 23 passed in 33.09s (P1-04). RunEventRow gains nullable message_id String(255) and ix_run_events_thread_message_id (thread_id, message_id). ruff check on the five harness files: All checks passed.",
        "exit_code": 0
      }
    },
    {
      "id": "PATCH-079",
      "paths": [
        "backend/packages/harness/deerflow/persistence/migrations/versions/0049_run_events_message_id.py"
      ],
      "verification_status": "current",
      "lifecycle_status": "open",
      "current_verification": {
        "command": "cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/unit/models/test_checkpointer_async_provider.py tests/unit/models/test_store_async_provider.py tests/integration/persistence/test_persistence_migrations_env.py tests/unit/test_database_config_pool.py tests/unit/persistence/test_run_event_message_id.py -q -p no:cacheprovider ; cd backend && UV_CACHE_DIR=/tmp/deer-flow-uv-cache PYTHONPATH=.:packages/harness:packages/extension-api:packages/agentplatform-extension:tests .venv/bin/python -m pytest tests/integration/persistence/test_migration_schema.py tests/unit/persistence/test_unified_chain_adoption.py -q -p no:cacheprovider",
        "result": "68 passed in 21.92s and 23 passed in 33.09s (P1-04). Revision 0049 adds nullable run_events.message_id and the composite index via safe helpers, no backfill. ruff check on the five harness files: All checks passed.",
        "exit_code": 0
      }
    }
  ]
}
```
<!-- upstream-registry:end -->
