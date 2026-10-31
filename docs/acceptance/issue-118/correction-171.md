---
id: acceptance-issue-118-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 118 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #118 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#118](https://github.com/Orbit-Crew/iDeer/issues/118)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-118/evidence/installed-20261029/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-118/evidence/installed-20261029/command.json)；轮次 `exec-r4`。内层 `failed`，外层退出码 `1`。命令起止 `2026-10-28T22:25:08.5310337Z` / `2026-10-28T22:37:06.7371664Z`，场景起止 `2026-10-28T22:25:47.545Z` / `2026-10-28T22:37:02.033Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `f77261ce86a8efb87b49b1c5687230b36a85e876` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `82d336eae531067ba8daea0c936bfd17c67cc5dd` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `2cbcf37404587fd11b24f4f0701e9b19e712e74a6c5052838c8db56b4726b74e` |
| `fixtureSHA256` | `65065a66a9c28d9c25ea80dd23e0fa5bccfd23c9caff5b7cd582c75f00649de5` |
| `packageLockSHA256` | `379292ce21fce9ee27d3b21b366ec16a5c5e12ee851ebabc00a6600b0b78b99e` |
| `runtimeLockSHA256` | `c29657a8392b272b9bd7aa608dc0a3d7103d47a47196a664819203cb9d803d2d` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `{'platform': 'win32', 'architecture': 'x64', 'release': '10.0.26300', 'version': 'Windows 11 Pro', 'driverNode': 'v22.14.0'}`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T118-01 | 1、4 | A 对获准 Revision 发起 Wiki 生成，查看 Server 编排和设备取材/上传范围。<br>Server 驱动模型，生成输入/页面/来源绑定正确版本，设备不自动上传整库。 | unexecuted | unexecuted | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T118-02 | 2、4 | 从 Desktop 进入 Wiki 列表，打开生成页面并沿引用定位材料；核对进度、跳过和部分失败。<br>有可用列表/正文与真实来源，状态与实际页面一致；后台脚本成功不能单独判通过。 | unexecuted | unexecuted | cases 为空，无对应执行证据 |
| T118-03 | 3、4 | 部分失败后重试；Run 进行中发布新版本；重开旧 Wiki 和对应历史。<br>重试不混用来源或覆盖冻结依据，旧页面仍能标明原版本或明确不可用。 | unexecuted | unexecuted | cases 为空，无对应执行证据 |
| T118-04 | 1、3 | 切 B 或缩小权限后直接请求页面与来源，再请求超出范围的生成。<br>未授权页面/材料不可见，拒绝执行越界生成，无泄漏标题/正文。 | unexecuted | unexecuted | cases 为空，无对应执行证据 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T118-01/cases/0` | `frozen-revision-registered` | `passed` | passed |
| `/scenarios/T118-01/cases/1` | `view-before-generation-is-honest` | `passed` | passed |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

原轮没有 dependency 字段。空 cases 仍为 unexecuted，不能据此解释为依赖已满足。

## 失败、缺口与复验

- 原整轮错误为 `Error: Timeout: wiki refusal alert`，保留 failed，不降格为仅缺模型的 incomplete。
- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 无 request-summary / server-source-files 缺件。文件存在不自动证明内容充分或已净化。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
