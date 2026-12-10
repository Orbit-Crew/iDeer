---
id: acceptance-issue-171-report
kind: evidence
status: current
owner: repository maintainers
scope: correction and closure reassessment of issues 112 through 123
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #171 安装验收纠错与关票重评

现有证据不能支持 #112 至 #123 已全部完成现代 Windows 安装验收。按各原票关闭规则，12 票均应恢复待验状态。本记录追加纠错，不删除历史正文、评论或 JSON，也没有重新执行安装、替用户签核或修改 GitHub/Gitea 工单。

规格为 [Server #171](https://github.com/Orbit-Crew/iDeer/issues/171)。核对日期为 2026-10-31，Asia/Shanghai。下表区分原始运行结果与当前可采信范围，不能把文档纠错完成解释为产品已经验收通过。Win7 全部保持 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 负责，现代 Windows 缺口仍留在原功能票。

## 固定范围与结论规则

原始记录锚点为 Server `b885014730dfae067998d60f40fdee16b68bb1b4` 和 Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。两者是归档/审查提交。各轮原记录的 Server base 并不相同，按逐票纠错中的 serverCandidate 原值追溯，例如 #112 是 `f4bca92e7f467714d7eb5cf365cbbabc6584a6f3`。本轮逐文件比对的 Server 内容参照为 `f77261ce86a8efb87b49b1c5687230b36a85e876`，10 份清单的 Python 树摘要为 `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745`；受测 Desktop base、驱动、锁摘要和系统按各票原值列出。

12 轮记录的安装包 SHA-256 为 `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2`，ASAR 为 `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391`。本次只核对归档的记录一致性，未重算安装包/ASAR 实物，也未将它们等同于当前 develop 的构建。

原票共同规定依赖缺失记 unexecuted，步骤或证据不全记 incomplete，必需场景存在 failed/unexecuted/incomplete 不得关闭。复用还必须匹配候选、依赖、配置、环境和场景。

- 原始内层结果为 9 incomplete、2 failed、1 passed；外层 command.exitCode 全部为 1。
- 原场景聚合为 21 passed、13 incomplete、15 unexecuted。逐项映射原规格后，本次可确认范围为 3 passed、31 incomplete、15 unexecuted。3 个通过场景是 T112-01、T112-04、T120-01；均为归档中可核对的操作，不表示整票通过或当前候选通过。
- 153 个子例保留 88 个 passed、46 个 unexecuted；19 个原 status 使用数字或业务任务状态，统一留 incomplete，等待可追溯的执行断言。原值、JSON Pointer 和同名数组下标全部保留。T114-03 的 failed 值属于任务事实，不能直接当作测试失败，也不能反过来自动当作 passed。
- 空 cases 永远不能改成 passed。原本 unexecuted 且有部分前置观察的场景保留 unexecuted，前置观察单列。新记录没有将未运行项标成可选。

## 逐票重评

每票纠错同时列出原规格操作、场景状态、所有必需子例、原文依赖、命令时间与候选。下表“现代 Windows 结论”是验收结论；外层失败与产品缺陷是否同根因另行区分。

| 原票及关闭评论 | 原始整轮 | 外层退出 | 现代 Windows 结论 | 逐项纠错 |
| --- | --- | --- | --- | --- |
| [#112](https://github.com/Orbit-Crew/iDeer/issues/112) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/112#issuecomment-6472704123) | incomplete | 1 | incomplete，尚不满足关闭规则 | [逐场景及子例](../issue-112/correction-171.md) |
| [#113](https://github.com/Orbit-Crew/iDeer/issues/113) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/113#issuecomment-6498157861) | incomplete | 1 | incomplete，尚不满足关闭规则 | [逐场景及子例](../issue-113/correction-171.md) |
| [#114](https://github.com/Orbit-Crew/iDeer/issues/114) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/114#issuecomment-6498173420) | incomplete | 1 | incomplete，尚不满足关闭规则 | [逐场景及子例](../issue-114/correction-171.md) |
| [#115](https://github.com/Orbit-Crew/iDeer/issues/115) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/115#issuecomment-6498174726) | incomplete | 1 | incomplete，尚不满足关闭规则 | [逐场景及子例](../issue-115/correction-171.md) |
| [#116](https://github.com/Orbit-Crew/iDeer/issues/116) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/116#issuecomment-6498186430) | incomplete | 1 | incomplete，尚不满足关闭规则 | [逐场景及子例](../issue-116/correction-171.md) |
| [#117](https://github.com/Orbit-Crew/iDeer/issues/117) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/117#issuecomment-6498187772) | incomplete | 1 | incomplete，尚不满足关闭规则 | [逐场景及子例](../issue-117/correction-171.md) |
| [#118](https://github.com/Orbit-Crew/iDeer/issues/118) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/118#issuecomment-6498199721) | failed | 1 | failed，保留整轮错误 | [逐场景及子例](../issue-118/correction-171.md) |
| [#119](https://github.com/Orbit-Crew/iDeer/issues/119) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/119#issuecomment-6498201208) | incomplete | 1 | incomplete，尚不满足关闭规则 | [逐场景及子例](../issue-119/correction-171.md) |
| [#120](https://github.com/Orbit-Crew/iDeer/issues/120) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/120#issuecomment-6498216472) | passed | 1 | incomplete，尚不满足关闭规则 | [逐场景及子例](../issue-120/correction-171.md) |
| [#121](https://github.com/Orbit-Crew/iDeer/issues/121) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/121#issuecomment-6498217960) | incomplete | 1 | incomplete，尚不满足关闭规则 | [逐场景及子例](../issue-121/correction-171.md) |
| [#122](https://github.com/Orbit-Crew/iDeer/issues/122) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/122#issuecomment-6498232141) | incomplete | 1 | incomplete，尚不满足关闭规则 | [逐场景及子例](../issue-122/correction-171.md) |
| [#123](https://github.com/Orbit-Crew/iDeer/issues/123) / [关闭评论](https://github.com/Orbit-Crew/iDeer/issues/123#issuecomment-6498233415) | failed | 1 | failed，保留整轮错误 | [逐场景及子例](../issue-123/correction-171.md) |

#118 的 T118-03/T118-04 通过声明撤回。原整轮是 failed，错误为 `Timeout: wiki refusal alert`，四个场景均 unexecuted，后三个 cases 为空。不能缩写成“只剩模型文本质量待核验”。

#123 保留整轮 failed 和 `Cannot read properties of undefined (reading 'detail')`。T123-01 原场景为 unexecuted，三个已执行前置子例单列；T123-02 至 T123-04 cases 为空。补记的后续轮计划没有已归档成功证据，本次未采信本地后续轮，更未填造其结果。

#120 的原始 passed 与两个 model-echo unexecuted、外层退出 1 同时保留。T120-02 修改缓存后只 GET 旧发布版本比对正文/hash，缺实际请求执行原版本的证据，纠正为 incomplete。T120-04 核对到选择快照和版本身份，不足以宣称正文、脚本、引用的安装执行链全部通过。#115、#119、#121、#122 的同类混合聚合均在逐票纠错中改为 incomplete。

## 阻塞关系重评

2026-10-31 通过 GitHub `issues/<n>/dependencies/blocked_by` 读取原生关系。下列原生前置当前都为 closed，因此 tracker 的 open blocker 数不能证明安装验收已完成。依赖 #112 至 #123 的后续验收仍需满足本次纠错后的真实前置，不从闭票图推导其成功。这里只记录读取结果，未增加、删除或重开依赖边。

| 原票 | 原生前置及读取状态 | 验收含义 |
| --- | --- | --- |
| #112 | [#103](https://github.com/Orbit-Crew/iDeer/issues/103) closed, [#104](https://github.com/Orbit-Crew/iDeer/issues/104) closed | 原票自身的现代 Windows 缺口仍未消除 |
| #113 | [#112](https://github.com/Orbit-Crew/iDeer/issues/112) closed | 原票自身的现代 Windows 缺口仍未消除 |
| #114 | [#113](https://github.com/Orbit-Crew/iDeer/issues/113) closed | 原票自身的现代 Windows 缺口仍未消除 |
| #115 | [#112](https://github.com/Orbit-Crew/iDeer/issues/112) closed | 原票自身的现代 Windows 缺口仍未消除 |
| #116 | [#113](https://github.com/Orbit-Crew/iDeer/issues/113) closed | 原票自身的现代 Windows 缺口仍未消除 |
| #117 | [#116](https://github.com/Orbit-Crew/iDeer/issues/116) closed | 原票自身的现代 Windows 缺口仍未消除 |
| #118 | [#113](https://github.com/Orbit-Crew/iDeer/issues/113) closed | 原票自身的现代 Windows 缺口仍未消除 |
| #119 | [#118](https://github.com/Orbit-Crew/iDeer/issues/118) closed | 原票自身的现代 Windows 缺口仍未消除 |
| #120 | [#99](https://github.com/Orbit-Crew/iDeer/issues/99) closed | 原票自身的现代 Windows 缺口仍未消除 |
| #121 | [#120](https://github.com/Orbit-Crew/iDeer/issues/120) closed | 原票自身的现代 Windows 缺口仍未消除 |
| #122 | [#103](https://github.com/Orbit-Crew/iDeer/issues/103) closed, [#104](https://github.com/Orbit-Crew/iDeer/issues/104) closed, [#120](https://github.com/Orbit-Crew/iDeer/issues/120) closed | 原票自身的现代 Windows 缺口仍未消除 |
| #123 | [#103](https://github.com/Orbit-Crew/iDeer/issues/103) closed, [#104](https://github.com/Orbit-Crew/iDeer/issues/104) closed, [#110](https://github.com/Orbit-Crew/iDeer/issues/110) closed | 原票自身的现代 Windows 缺口仍未消除 |

产品及工具阻塞跟踪如下。closed 只表示工单状态，不代表这次固定安装候选已修复或已复验。

| 工单 | 2026-10-31 状态 | 对应复验 |
| --- | --- | --- |
| [Server #167](https://github.com/Orbit-Crew/iDeer/issues/167) | closed | [defect] Agent publish that fails dependency validation leaves version 1 behind; retry hits "Resource version 1 already exists"；新组合必须重验受影响场景 |
| [Server #169](https://github.com/Orbit-Crew/iDeer/issues/169) | closed | [bug] 本地知识图谱与 Wiki 的生产 Gateway 未接入设备取材 broker；新组合必须重验受影响场景 |
| [Server #170](https://github.com/Orbit-Crew/iDeer/issues/170) | closed | [bug] Skill 环境声明未检查依赖与软件可用性，缺失环境仍放行执行；新组合必须重验受影响场景 |
| [Desktop #37](https://github.com/Orbit-Crew/iDeer-Desktop/issues/37) | open | [defect] Desktop chat stream disconnects on long silent model phases (15s read timeout, no reconnect)；新组合必须重验受影响场景 |
| [Desktop #39](https://github.com/Orbit-Crew/iDeer-Desktop/issues/39) | open | [bug] Desktop 无法审批设备 Skill 脚本及知识取材请求；新组合必须重验受影响场景 |
| [Desktop #40](https://github.com/Orbit-Crew/iDeer-Desktop/issues/40) | open | [bug] SkillSection 渲染反复触发 list 请求，覆盖未保存偏好并造成 BUSY；新组合必须重验受影响场景 |
| [Desktop #41](https://github.com/Orbit-Crew/iDeer-Desktop/issues/41) | open | [bug] Skill 脚本撤销成功回包被当作 SKILL_SCRIPT_FAILED；新组合必须重验受影响场景 |
| [Desktop #42](https://github.com/Orbit-Crew/iDeer-Desktop/issues/42) | open | [bug] 知识发布预览名称字段不匹配，确认框无法打开；新组合必须重验受影响场景 |
| [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) | open | [bug] 安装验收脚本在 Windows PowerShell 5.1 错读 UTF-8 JSON，外层退出1；新组合必须重验受影响场景 |

知识链依赖真实模型、获准固定资料、可用 RAG/provider 和双 UI；#116 至 #119 还依赖生产取材接线和本机审批。#121 依赖 UI 偏好交互、正确挂载的冻结包和完整会话结果。#122 依赖脚本审批、环境验证、撤销和回执恢复。#123 的工具发现/受控读写及后续故障/隔离/目录边界仍需安装场景证明，不能用任意 MCP 固定件自身的拒绝推导平台统一约束。

46 条 dependency 值在每票“未执行依赖原文”中逐字收录。它们是历史观察，部分仍把产品缺陷称为 fixture limitation 或 suite-covered；本次不继承这些免责判断。缺模型条件记未执行；缺审批入口、生产接线、名称合同等由上表产品票修复，不能统称外部模型依赖。

## 四类证据的边界

| 类别 | 本次如何处理 |
| --- | --- |
| 已运行的分层套件 | 原 Server/Runtime/Desktop 报告及 CI 链接保留在原件中，本次没有重跑或提升成完整安装结果；当前文档验证结果单独记录在下节 |
| 原始安装运行 | 采用固定 result/command 的实际轮次、起止、错误和退出码；保留已运行子例，不以补记摘要覆盖原值 |
| 计划复验 | [复验清单](recheck.md)全部为 unexecuted，包含执行入口与补件要求；没有执行日期、执行者、结果或新包 hash 就不能晋级 passed |
| 产品缺陷 | 独立工单跟踪修复，关闭后用匹配新候选复验；不修改历史 JSON 掩盖失败 |

[来源索引](sources.md)包含 197 个原件的固定提交链接、原始字节 SHA-256、逐文件清单复算、缺件和净化检查。#116/#123 缺少本轮请求摘要与逐文件清单，其他轮次只能交叉参照。12 份 ready 保留 settings 绝对路径，归档部分文件含 AppData 路径，历史“无路径残留”声明撤回；这不是发现有效凭据泄露的结论。

## 本次文档验证

本次只交付追加纠错与文档登记。没有产品接口改动或新增运行测试，TDD、TypeScript typecheck、打包、完整安装和真实模型验收不适用或未执行，不能拿文档检查替代它们。产品复验状态按上文保持未完成。

| 本次检查 | 实测结果 |
| --- | --- |
| `python dev-log/issue-171-verify.py --desktop <Desktop-clone>`，代码见 recheck.md；实际以本地同内容 verify.py 执行 | passed；197 原件、49 场景、153 子例、46 依赖、10 份清单及路径残留统计全部匹配 |
| WSL 现有锁环境 Python 执行 `-m pytest backend/tests/unit/scripts/test_check_documents.py backend/tests/unit/scripts/test_select_test_lanes.py -q -p no:cacheprovider` | 66 passed，15.86 秒；未修改这些测试 |
| `python scripts/check_documents.py` | passed，0 findings |
| `python scripts/sync_agent_guidance.py --check` / `git diff --cached --check` | passed，28 对指引一致，暂存差异无空白错误 |
| 原生 Git Bash `UV_OFFLINE=1 PYTHON=D:/software/anaconda/python.exe bash scripts/run-test-lane.sh pr-standard` | 预检 failed，115 秒，退出 1；pnpm 实际 11.25.0 与锁定 10.26.2 不符，缺 Playwright 包及浏览器缓存；backend-standard/frontend-standard/frontend-smoke 均未启动，不能记 passed |
| `python scripts/check_upstream_patches.py --base 00105be2e6306a01c20e6d811e8a0932e81e06f0 --upstream-baseline 345f08be00c8a9495079b732a39b46aa9af1584e` | pass，0 errors |

代码审查基线为本分支起点 `00105be2e6306a01c20e6d811e8a0932e81e06f0`，Standards / Spec 两轴独立执行。已修正逐轮 Server base 误归一、T120-02 部分验证被当成整场景 passed 两处问题，两轴定向复核均无剩余发现。原票正文、历史 report.md 和历史 JSON 均未改动。

文档核验环境为 Windows Python 3.12.8；66 个现有治理测试在 WSL Python 3.12.3、pytest 9.0.3 下执行，使用既有锁环境。测试选择器因 document-policy.json 将本次扩展为 governance、backend-standard、frontend-standard、frontend-smoke、static-checks；没有选中受保护 Real E2E。标准组合入口在预检失败后停止，未跳过预检来制造通过结果。真实安装、模型和 Win7 均未执行。

提交前执行 GitNexus `detect_changes(scope="all")`，通过同一只读后端保存完整结构化结果，87 个映射项均为文档节点，affected_count=0，risk_level=low，未出现 partial/error/truncated 字段。CLI 文本会省略列表，因此未把其省略摘要当完整结果。索引的全文检索构建因 Invalid UTF-8 降级，全库流程枚举仍有预算截断；这些工具限制保留，不据此推导全库调用关系完整。
