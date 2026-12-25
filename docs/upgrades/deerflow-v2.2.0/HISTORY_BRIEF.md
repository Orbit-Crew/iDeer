# 历史简报（Wave 1-a，Phase 1「先读历史再归类」产出）

> 依据 upstream-merge 技能 Phase 1：先做有界历史通读（近两轮 + 在盘文件），把每个本地补丁族的意图、已知脆弱点与上游意图写下来，供冲突裁决引用「为什么」。范围：`0f7d8709` 轮、`v2.1.0` 轮与 Wave 0；上游侧 `v2.1.0-rc0..v2.2.0`。

## §1 轮次边界（本地）

| 合并提交 | 轮次 | 记录 |
| --- | --- | --- |
| `8ff2c2dde` | merge: integrate DeerFlow main `0f7d8709` | `docs/upgrades/deerflow-main-0f7d8709/`（含冻结台账档案、BASELINE_REPORT、各验收报告） |
| `0f632ade4` → `85075252a` | merge: deer-flow v2.1.0 into develop | `docs/upgrades/deerflow-v2.1.0/`（UPSTREAM_LOCK/PATH_POLICY/CONFLICT_LEDGER/DoD/PR_MATERIALS）；有效锁定 SHA 经 2026-10-05 D6 裁决钉在 `345f08be`（tag 是唯一稳定锚点，集成头 `51dbcc14` 属本地历史） |
| Wave 0（2026-12，PR #230–#235） | 合并前瘦身拆雷 | 本目录 `CONFLICT_LEDGER.md` §1.1（66 = 62 + 4 对账、5 文件外移清零） |

## §2 本地补丁族意图与已知脆弱点

### 证据/回执族（PATCH-002/005/007/008/027/028 + 扩展包）
- **意图**：Run Evidence Envelope 全生命周期——task 生命周期边界播种 bare envelope（002）、逐工具调用写时回执桥接与子代理委托检索谱系（005）、Code Evidence/静态扫描契约（007/008）、Run 终态 fail-closed 归档 `persist_current_record`（027）、子代理 `retrieval_receipts` 收割（028）。引入提交集中在 2026-09 之前的证据链建设。
- **脆弱点**：桥接三个消费点全在上游 runtime 逐调用路径上（`_stamp_message`、`wrap_tool_call`/`awrap_tool_call`、task_tool 终态轮询），#64 装配期三缝承载不了（票 65 复评已论证）；`worker.py`/`manager.py` 是上游最重演进文件（v2.2.0 合计 +3,900/-800 行级），027 重放必须以上游新事件管线为基底。上游 `0045_completed_run_evidence` 是**事后只读快照**，不替代写时归档门禁——合并时警惕「tolerant wrapper」：不得以 0045 为由删 027。

### 沙箱/编码族（PATCH-012/016/017/018/019/021/036/047/053）
- **意图**：run 级冻结技能视图（`RUN_SKILL_VIEW_RESOLVER`，fail-closed，canonical run 按 run-scoped identity 服务只读 `/mnt/skills`，012/021/047）；GB18030 严格嗅探与 `[encoding: GB18030]` 渲染契约（016/017/018/019）；混合语言扫描 + 证据树只读访问（036）；#64 后的 `identity_references_run` 只读查询（views-t4，2026-12-20）。
- **脆弱点**：`sandbox/tools.py` 是**三族叠加热点**（017/036/047）且上游 v2.2.0 爆改近 2,300 行（+1920/-347）——Wave 2 必须同批集中语义合并，禁止分批各取一半。上游 `local_sandbox.py` 只加了 Windows locale fallback，**未**给 `read_file`/`grep` 加 GB18030 嗅探（016 保留依据仍成立）。Decision 7 撞车预警：上游 main 的 `sandbox/identity.py` + `SkillSandboxScope` 与 047 同名同概念，本轮 v2.2.0 树内尚不存在，处理 047 时以 v2.2.0 实测为准、不得预覆盖。

### 配置族（PATCH-004/023 → Wave 0 已外移；PATCH-049/050/051）
- **意图**：企业 Workflow/知识配置退出上游 `AppConfig`（Wave 0，a2b99a27d）；loop_detection 交付收尾文案（049，D3，2026-12-20）；模型输出速度 tok/s（050，PR A）；摘要 50%+64K 保底与 `max_tokens=16384` 默认（051，item 16，`config_version` 46→47）。
- **脆弱点**：051 与上游 `summarization_middleware.py`（prefix cache/vLLM reasoning/compact prompt）及 `models/factory.py`（provider fallback chains）大幅重构正面相撞，需精细语义合并；`config_version` 本地 47 vs 上游 63 的断层在 Wave 3 对齐，`config.intranet.yaml` 与 Helm 两处版本同步。

### 迁移/持久层族（PATCH-006 closed、011/014/015/031/009）
- **意图**：统一前向迁移链（015：`20260908_unify_migration_chains` + `_chain_meta` 采纳状态机 + `20261001_rejoin_upstream_line` 重连上游 `0025` 线）；旧库回放幂等守卫（014）；SQLite WAL 的 aiosqlite `run_async` 桥（011）；Workflow V2 六表模型命名空间（009）；legacy 表与 Alembic 统一链同构（031）。
- **脆弱点**：**forward-only 铁律**——已部署历史修订不可改写；本轮须新增前向 merge revision 连接本地 head 与上游 `0048`（禁止 restamp）。`0039_user_disabled` 自带 `_has_column()` 守卫可安全共存，但认证拦截语义与本地 `disabled` 拦截需对齐（两套错误码/双检冲突）。011 是暗冲突文件（上游增 Postgres pool_recycle/JSON serializer），人工核对 `run_async` 桥保留。

### lead-agent 冻结装配族（PATCH-010/041/046/048/055）
- **意图**：canonical run 从服务端冻结 UUID/version/hash 闭包装配（`FrozenAgentInputs`、`frozen=` 缝、只读 `update_agent` 扣留，010）；builtin 工具覆盖缝（041）；产品身份提示词（046，上游 #5794 `PromptOverlay` 出现后的保留决策）；技能激活/工具策略（048/055）。
- **脆弱点**：`agent.py`/`prompt.py` 四族叠加 + 上游 +470/-113 与 +310/-195 行级演进；**上游 #6935 已删除 `skill_tool_policy_middleware.py`**，本地 048/055 仍引用——Decision 7 选项 A 随上游删除；上游新特性（ContextUsage/HITL/后台 worker，main 线）须同时接 frozen 与非 frozen 两条装配路径（v2.2.0 范围较小，但装配签名变化仍需全路径核验）。

### 接缝族（PATCH-039/040/041 + extension-api 注册面）
- **意图**：#64（124389433，2026-10-13）三缝 `tool_scopes`/`subagent_middlewares`/`builtin_tools` 终态（monkeypatch 已全删，registry 单 provider 轨）；extension-api `__init__.py`/`contracts.py` 承载注册面（+144 行）。
- **脆弱点**：extension-api 本地差异在结构化注册表 scope 之外（治理观察项，PATH_POLICY #3）；上游 v2.2.0 已原生 `knowledge_scope`（可替代 039）与 `AgentScope.SUBAGENT`（可替代 040）——Wave 2 重构退休 039/040，041 最小保留。

### 渠道/前端安全族（app 层，不占 harness 预算）
- **意图**：票 61 渠道生命周期五件（2026-10-11 登记，上游 PR 候选 `channel-lifecycle-loop-affinity.md`）；memory proxy 路径穿越修复（票 59，上游仍无）；#85 测试分层重排（553 测试迁移）。
- **脆弱点**：上游已大幅重构修复渠道大部分缺陷，残差逐项核对（`is_running` 线程存活覆写、manager 默认 reader 白名单）；#85 布局是**每轮机械税**（本轮 backend/tests 91 冲突的主因），Decision 3 已拍板上游测试原地保留。

## §3 上游 v2.2.0 意图摘要（CHANGELOG + 评估报告 §2.2A，1,239 commits / 1,068 PRs）

- **知识检索与范围契约**：`deerflow/knowledge/` 统一只读契约、`knowledge_scope.py`（每消息检索范围 + `KnowledgeDocumentFilter` 文档级过滤）、RAGFlow 可验证引用——冲击 PATCH-022/039（Wave 2 重构）。
- **插件与扩展生态**：`PluginContribution`/`ModelTool`/`BrowserModule` 统一插件 API、有界模型调用 `ModelInvoker`、扩展执行租约 `0048`、事后只读归档证据 `0045`、workflows/agent-teams/bookmarks 示例扩展——冲击 PATCH-024/038（Wave 2 迁 `plugin()`/`ModelTool`）。
- **技能系统重构**：#6935 删除 `skill_tool_policy_middleware`（allowed-tools 降为兼容元数据）、#5645 受控技能演化宿主 API + `0046_skill_mutations`、#6063 行内 @ 多技能、#6495 跨副本技能缓存失效、前端 extension-gallery/skill-diagnostics/plugin-directory——冲击 PATCH-048/055 与 item 61（Wave 2/4）。
- **运行时/调度/账号/安全**：`create_or_reject` 原生 `run_id`（退 013）、`list_by_user_and_thread` 原生超集（退 044）、loop_detection 警告加 `present_files` 收尾（#7588，退 049 核心诉求）、运营商 `PromptOverlay`（#5794）、`0039_user_disabled`（带守卫）、`0035_login_throttle`、MCP OAuth `0047`、细粒度 authz 与渠道租约 `0038..0044`——Wave 1/2/3。
- **版本指标**：migrations 0026..0048、`config_version` 63、extension-api 0.2.x。

## §4 记录性损失与恢复提交（已知脆弱点索引，`git log --grep=restore`）

| 提交 | 事件 | 本轮教训 |
| --- | --- | --- |
| `c4daec18c` | 「restore the test-dedup decision row lost in the merge」（#91） | 台账/指导文档必须 union-merge（Phase 2 规则 4）；#85 sweep 还漏登记 15 个差异文件致 CI 全线红——本轮合并后必跑 `check_upstream_patches.py` 全量对账 |
| `dc5383266` / `7079f760d` | 恢复 GitNexus 指导块 / doc-only 豁免行 | 指导文档合并后逐块核对，别信自动合并 |
| `f4f5e3615` | 恢复 develop lint/unit 基线（issues 112-123） | 合并后基线类失败要先分桶（预存在 vs 新引入） |
| `51d78d5d0` | Wave 0：RAGFlow `document_ids` 检索兼容恢复 | 外移重构后必须复跑真实链路兼容测试——Wave 0 外移的 ragflow client 在 v2.2.0 上游已大改，Wave 2 重放 022 时先核对上游 `knowledge_scope` 是否已覆盖该兼容 |
| `6778a2e5f` | Wave 0：移除 harness 指导分叉、恢复上游原版 | harness 指导文档（AGENTS.md）回归上游领地；本轮 4 个文档差异行（003/053/054/055）按内容裁决，不再整文件重指 |

## §5 功能级问题追踪入口（合并期用）

- 函数级意图：`git log -L :<function>:<file>`（如 `manager.py::create_or_reject`、`engine.py::init_engine`）。
- 文件级本地意图：`git log --follow --oneline 345f08be..deerflow-v2.2.0 -- <file>`。
- 文件级上游意图：`git log 345f08be..v2.2.0 --oneline -- <file>`。
- 评估报告全文：`/home/neowyh/orca/handoffs/upstream-sync-assessment/report.md`（51 条补丁逐项裁决、Decision 1–8、Wave 0–5 路线）。
