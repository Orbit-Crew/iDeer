---
id: acceptance-issue-113-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 113 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #113 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#113](https://github.com/Orbit-Crew/iDeer/issues/113)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-113/evidence/installed-20261029/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-113/evidence/installed-20261029/command.json)；轮次 `exec-r17`。内层 `incomplete`，外层退出码 `1`。命令起止 `2026-10-29T04:52:00.3311275Z` / `2026-10-29T04:55:38.4518933Z`，场景起止 `2026-10-29T04:52:52.792Z` / `2026-10-29T04:55:34.561Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `f77261ce86a8efb87b49b1c5687230b36a85e876` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `2bf0b2f7151e9250ea69b86081c7aa4a41fcaf2a` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `8104315c07a70b5ed294a1fa4dcbed4650f16dcd0faf84bfcb66659569ef87b5` |
| `fixtureSHA256` | `f666ed765a884c15b527714667b5081d07c8e091cfc43543469a6fa6a4c133ed` |
| `packageLockSHA256` | `379292ce21fce9ee27d3b21b366ec16a5c5e12ee851ebabc00a6600b0b78b99e` |
| `runtimeLockSHA256` | `c29657a8392b272b9bd7aa608dc0a3d7103d47a47196a664819203cb9d803d2d` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `{'platform': 'win32', 'architecture': 'x64', 'release': '10.0.26300', 'version': 'Windows 11 Pro', 'driverNode': 'v22.14.0'}`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T113-01 | 1、4 | 选定 K1 范围，分别以 LIVE/PINNED 启动 Run；运行中发布 R2，再重复查询并检查模型可见资源。<br>两种模式均按 Run 开始冻结；运行中不漂移到新内容，K2 不进入模型可见范围。 | unexecuted | unexecuted | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T113-02 | 2、3、4 | 在 Desktop 问固定资料中的问题，核对实际检索片段、KB/Revision/文档/位置及原 Run 回执。<br>答案依据可回指真实原文；Tool/Retrieval Receipt 与设备记录关联，必要片段之外无整库上传或内部路径暴露。 | unexecuted | unexecuted | cases 为空，无对应执行证据 |
| T113-03 | 1、3、4 | 对未授权 K2、R1 缺失或设备内容漂移分别查询，并将原文件与平台附件展示对照。<br>越权拒绝；缺冻结版本不能用当前版冒充；原文件不伪装为可下载 Artifact。 | unexecuted | unexecuted | cases 为空，无对应执行证据 |
| T113-04 | 2、4 | 设备离线、检索中途断开或必要模型不可用时发起/继续请求。<br>显示明确不可用/部分失败，不把错误当无资料或有依据成功；真实模型条件缺失记 unexecuted。 | unexecuted | unexecuted | cases 为空，无对应执行证据 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T113-01/cases/0` | `unactivated-local-kb-refuses-publication` | `409` | incomplete |
| `/scenarios/T113-01/cases/1` | `draft-local-import-prepare-refused` | `409` | incomplete |
| `/scenarios/T113-01/cases/2` | `draft-local-import-publish-refused` | `409` | incomplete |
| `/scenarios/T113-01/cases/3` | `mid-run-R2-drift-drill` | `unexecuted` | unexecuted |
| `/scenarios/T113-01/cases/4` | `chat-run-R2-drill` | `unexecuted` | unexecuted |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

`/scenarios/T113-01/cases/3/dependency`，`mid-run-R2-drift-drill`

```text
The runtime chat create keeps answering CHAT_NOT_FOUND for the freshly published agent (CHAT_NOT_FOUND); the frozen-visibility semantics are asserted Gateway-side below and covered by the Server suite.
```

`/scenarios/T113-01/cases/4/dependency`，`chat-run-R2-drill`

```text
The chat-run R2 drill needs a working chat create for the fresh agent (see the observation above).
```

## 失败、缺口与复验

- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 无 request-summary / server-source-files 缺件。文件存在不自动证明内容充分或已净化。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
