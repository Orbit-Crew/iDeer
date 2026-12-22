---
id: document-governance
kind: policy
status: current
owner: repository maintainers
scope: engineering document checks and reading evaluation
---

# 文档治理契约

本文说明 [document-policy.json](document-policy.json) 的结构、消费方式与复现步骤。inventory 保存基线时点（`867f6709642854721f209a15e362d79a96b3b489`）的清单事实；supplements 登记后续增补，task_routes 登记现行任务路由。登记本身不证明文档内容与当前代码一致。哈希一致只证明字节未变，不证明内容正确。

## policy 文件结构

| 字段 | 含义 |
| --- | --- |
| `baseline` | 基线提交、生成口径（`git ls-files *.md` 过滤规则）、哈希算法、行数口径，以及 `baseline_delta`：工作树与基线捕获之间已知的差异清单 |
| `inventory` | 349 个跟踪 Markdown 路径，每条含 `path`、`classification`、`protected`、`sha256`、`lines`，按路径字节序排序。分类合计必须等于 349：252 `engineering-body-review` + 37 `agent-guidance` + 39 `fixture-or-manual-inventory-only` + 21 `protected-baseline`（2026-12-22 Wave 0-A：harness 20 个 CLAUDE.md 镜像随 PATCH-035 退役移除，agent-guidance 57→37） |
| `exclusions` | 基线捕获时按路径或目录前缀排除的文档。候选新增文档通过 supplements 登记；实际覆盖以检查器为准，不从旧计数推断 |
| `protected_files` | 47 条保护指纹，来自基线捕获的 governance-baseline。其中 41 条在清单内（20 个上游轨规则文件 + 21 个 protected-baseline 文档），6 条在清单外（`backend/packages/harness/**` 的 README）。保护文件正文不改，适用性只在这里描述 |
| `guidance` | 8 个 harness 之外 AGENTS.md 规则文件的字节数；每个都有同步生成的 CLAUDE.md 镜像。`backend/packages/harness/` 为豁免的上游领地：不生成 CLAUDE.md 镜像，其 AGENTS.md 保留上游原版（2026-12-22 Wave 0-A / Decision 2，`scripts/sync_agent_guidance.py` 按路径前缀豁免）。`check_documents.py` 校验字节数一致；同步命令：`python3 scripts/sync_agent_guidance.py --write` 后跑 `--check` |
| `import_baseline` | 导入基线工作树时保持不变的 10 个文件的哈希 |
| `authority_topics` | 按主题登记的权威来源，只收录当前已声明的权威（`docs/README.md` 的 current-source 表及 AGENTS.md 任务文档图）。产品治理与上游实现按 `scope` 区分，允许同主题不同范围各有一个权威。未定主题不登记 |
| `supplements` | 基线外登记文档，按 classification 参与正文检查；sha256/lines 是登记时快照，只有 protected_files 中的指纹用于不变性检查。当前数量从 policy 读取，避免另存易过期的计数 |
| `evaluation_fixture` | 八类任务提示（逐字来自评估契约的 `tasks` 字段）、每任务两次独立会话协议、300 秒定向时限、记录口径。实际评估状态与候选见[审查修复记录](disclosure-review-fixes-2026-10-06.md) |

清单行不复制文档状态。文档的 `status`/`last-verified` 等 frontmatter 仍是文档状态的唯一来源；清单只记录覆盖事实（分类、保护标记、哈希、行数）。

## 消费方式

只读检查器 `scripts/check_documents.py` 已接入 CI。支持 `--repo-root`、`--revision`、`--json`；退出码 0 表示通过、1 表示发现问题、2 表示执行失败。工作树模式读取当前文件；`--revision` 读取指定候选。CI 只校验，不修复或改写文档。

标准巡检入口：`scripts/check_doc_hygiene.sh` 一条命令依次运行上述检查器、guidance 镜像一致性（`sync_agent_guidance.py --check`）与保护指纹独立复核（对 `protected_files.fingerprints` 的 47 条重算 sha256），输出按入口前缀区分，任一失败即非零退出并输出聚合摘要；全绿输出一行 PASS。该脚本只检查工作树，指纹读自本 policy（受跟踪），不依赖 git-ignored 的基线捕获文件；候选修订核验仍用检查器的 `--revision`。

## AGENTS.md GitNexus 豁免行

根目录 `AGENTS.md` 的 GitNexus 管理块（`<!-- gitnexus:start -->` 到 `<!-- gitnexus:end -->` 之间）的 "## Always Do" 一节里，有一条手工加入的行，以粗体引导语 `**Doc-only commits are exempt from re-indexing.**` 开头。它的权威语义：纯文档提交（提交中每个变更路径都以 `.md` 结尾，不含代码、配置、工作流、脚本或测试）通过在提交信息里记录 `partial` 结果满足 detect-changes 要求，无需重索引（`--index-only`）；这是唯一允许 `partial` 的情形，其余任何提交仍须完整执行块内的 MUST。

GitNexus 重索引会重新生成整个管理块，可能无声吞掉这条手工行，因此该行受机械守卫：`scripts/check_documents.py` 的 `gitnexus-exemption-missing` 规则断言该粗体引导语出现在 `gitnexus:start` 标记之后。规则只匹配引导语、不匹配整句——引导语之后的措辞可以演进；候选完全没有管理块时不报，整块移除属于明示的治理决定，不是本规则针对的丢失方式。重索引后必须回填该行，检查器报错即为回填提醒；同步镜像 `CLAUDE.md` 的字面一致由 `sync_agent_guidance.py --check` 保证，无须单独守卫。

## 清单核验复现

对一个候选修订（工作树或 `--revision` 指定的检出）：

1. 路径集合：`git -c core.quotepath=off ls-files '*.md'`。用 policy 的 inventory、exclusions 与 supplements 核对覆盖；所有登记文档必须存在。基线 inventory 保持冻结，新文档登记在 supplements；两组正文执行相同分类规则，包含元数据、链接、唯一 ID、证据及 supersession 检查。
2. 清单哈希与行数：`inventory.files` 行是基线时点的冻结快照，不随工作树后续漂移重写；`baseline_delta` 中登记的每条差异，其 `head_sha256` 与 `head_lines` 必须与候选一致（`baseline-delta-mismatch` 规则）。修改被 inventory 收录的文档时，将候选头哈希/行数记入 `baseline_delta`。
3. 分类合计：252 + 37 + 39 + 21 必须等于 349。
4. 保护指纹：对 `protected_files.fingerprints` 的 47 个路径重算 sha256，全部一致才算干净；指纹失配说明保护文件被改动，按补丁台账流程处理。受保护文档确需修改时（如引用路径重指、上游补丁落地），必须在**同一变更内**重算并刷新 policy 中对应指纹，否则所有 PR 的 `test-contracts` 会持续报 `protected-fingerprint-mismatch`（2026-10 的 #85 参考重指漏刷 29 条指纹，集成线 CI 因此对任何 PR 必红，见 #91）；指纹只允许跟随已确认的内容变更刷新，不允许为消除失败而未经确认改写登记值。
5. 规则镜像：`python3 scripts/sync_agent_guidance.py --check` 应通过；`guidance.bytes` 与实际字节数一致（`guidance-bytes-mismatch` 规则），修改 AGENTS.md 后同步刷新 policy 中对应字节数。

有 `--revision` 时，第 2、4 步用 `git show <rev>:<path>` 或 `git archive <rev>` 读内容，不读本地未提交修改，避免未提交内容掩盖候选问题。

## 阅读评估复现

八个任务类别：`ui`、`chat`、`knowledge`、`permissions`、`runtime`、`tests`、`upstream`、`history`，提示词逐字取自 policy 的 `evaluation_fixture.task_prompts`。

每个类别跑两次独立会话：相同模型与工具配置；会话无历史；只读候选修订内的仓库指引；从候选根目录 `AGENTS.md` 开始；定向时限 300 秒。每次会话记录：`elapsed_seconds`、实际读取字节、是否误把历史计划/决策当现行依据，以及六个答案字段（entry、constraints、authorities、relevant_decisions、validation、unknowns）。

边界：评估者只拿候选修订和任务提示，不读评分细则、阈值或他人会话记录；答案记录不是源码核验的替代品；未完成的运行明确记为 incomplete；完成采集与评分后才能记录结论。候选污染或中断的会话保留原记录并标记无效，复测使用新的独立会话，不能抹去失败记录。协调者评分细则见 [独立评分规则](disclosure-scoring-rubric-2026-10-07.md)，仅校准评分者和协调者可访问；正式会话收集器必须将该文件、包含固定答案的测试夹具及所有 scorer/report 路径列入拒绝清单。此仓库中的 Git 可见性不等于评估者访问授权。

## 清单覆盖不是语义审查

哈希、行数、分类合计、链接与指纹检查只证明清单覆盖和字节状态。一篇文档是否与代码一致、是否仍是当前做法、历史记录适用于哪段时期，靠人工审查判定，结论写进文档自己的 frontmatter（`status`、`last-verified`、`verified-against`），不写进本清单。不要因为某行哈希没变就认定它内容现行，也不要批量刷新验证日期来代替内容审查。

## 基线变化时

接受的基线提交变化后：重新捕获清单与指纹，逐条比对旧行，把全部差异记入 `baseline_delta`（路径、旧/新哈希与行数、原因），同步更新分类合计；不得静默覆盖行或吞掉差异。保护文件变动必须先走对应补丁台账，再更新指纹。种子数保持 360；新增文档先进 `supplements`，随下一轮基线捕获决定是否入种子。

## 任务路由检查

`task_domains` 声明本仓九个任务域，`task_routes` 为每域登记一条 route、非空 targets 和 validation。route 指向任务导航页，targets 登记契约和代码入口，validation 指向验证说明。缺配置、缺域、重复域、缺目标或验证入口都会产生 `route-incomplete`；所有路径都必须存在于候选。新增或删除任务域时，同时审查路由页和这两项策略配置。自动检查只能验证完整性与可达性，指针是否适合任务仍需人工审查。
