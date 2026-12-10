---
id: acceptance-issue-116-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 116 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #116 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#116](https://github.com/Orbit-Crew/iDeer/issues/116)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-116/evidence/installed-20261029/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-116/evidence/installed-20261029/command.json)；轮次 `exec-20261029`。内层 `incomplete`，外层退出码 `1`。命令起止 `2026-10-28T19:31:24.2268260Z` / `2026-10-28T19:32:41.8206575Z`，场景起止 `2026-10-28T19:32:01.600Z` / `2026-10-28T19:32:37.230Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `f77261ce86a8efb87b49b1c5687230b36a85e876` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `82d336eae531067ba8daea0c936bfd17c67cc5dd` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `06a2a5da933f569d9538f942389116a028a5275227f58f069133d694b213f3f2` |
| `fixtureSHA256` | `cab3f508141cf2868345c9d5450df66589e32f7e262f6736ad06297ff0587126` |
| `packageLockSHA256` | `379292ce21fce9ee27d3b21b366ec16a5c5e12ee851ebabc00a6600b0b78b99e` |
| `runtimeLockSHA256` | `c29657a8392b272b9bd7aa608dc0a3d7103d47a47196a664819203cb9d803d2d` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `{'platform': 'win32', 'architecture': 'x64', 'release': '10.0.26300', 'version': 'Windows 11 Pro', 'driverNode': 'v22.14.0'}`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T116-01 | 1、2、4 | A 对固定 Revision 发起图谱生成，检查 Server 编排、设备取材及网络上传范围。<br>模型由 Server 驱动；设备只返回获准材料，不自动上传整库；生成状态与 KB/Revision 关联。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T116-02 | 2、3、4 | 在 Desktop 图谱入口查看实体、代表关系并点击来源定位原文。<br>能看到可用实体/关系/来源；代表关系能由固定材料核实，页面可操作，不以脚本存在替代交付。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T116-03 | 2、3 | 切换 B、缩小范围或选择另一 Revision，再尝试查看旧图实体和来源。<br>权限/版本隔离，不泄露越权关系或文档，历史来源不漂移。 | passed | incomplete | 缺收紧可见范围后的实体与来源矩阵 |
| T116-04 | 2、4 | 使部分文档取材/生成失败，查看状态、重开页面并核对仍成功的来源。<br>失败与部分成功如实可见，不把缺失关系当完整成功；按来源事实判定，不比对模型措辞。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T116-01/cases/0` | `server-orchestrated-generation-structured-failure` | `passed` | passed |
| `/scenarios/T116-01/cases/1` | `completed-real-model-graph` | `unexecuted` | unexecuted |
| `/scenarios/T116-01/cases/2` | `material-consent-card-ask-first-remember-deny` | `unexecuted` | unexecuted |
| `/scenarios/T116-02/cases/0` | `sources-digests-and-local-locate` | `passed` | passed |
| `/scenarios/T116-02/cases/1` | `manual-usability-pass-with-model-generated-graph` | `unexecuted` | unexecuted |
| `/scenarios/T116-03/cases/0` | `cross-account-invisibility` | `passed` | passed |
| `/scenarios/T116-03/cases/1` | `revision-isolation-R1-R2` | `passed` | passed |
| `/scenarios/T116-04/cases/0` | `reopen-page-persistence` | `passed` | passed |
| `/scenarios/T116-04/cases/1` | `device-drift-and-offline-structured-failures` | `unexecuted` | unexecuted |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

`/scenarios/T116-01/cases/1/dependency`，`completed-real-model-graph`

```text
The candidate gateway seam (backend/app/gateway/knowledge_seam.py) constructs the knowledge facade without graph_broker_factory, so the observed generation stores a per-document GRAPH_DEVICE_UNAVAILABLE failure and never dispatches local.knowledge.material (material-summary.json stays empty). A completed real-model graph for a device-local revision is staged on that seam wiring, with the model already configured here.
```

`/scenarios/T116-01/cases/2/dependency`，`material-consent-card-ask-first-remember-deny`

```text
The consent legs need a material dispatch to observe: no local.knowledge.material task reaches the device in this candidate, and the installed Desktop exposes no surface that resolves a device material consent (the chat consent card covers local.files.write only). The ask-first/allow-once contract stays pinned by local-runtime tests.
```

`/scenarios/T116-02/cases/1/dependency`，`manual-usability-pass-with-model-generated-graph`

```text
A click-through usability pass over a completed model-generated graph is staged on T116-01's completed-graph leg.
```

`/scenarios/T116-04/cases/1/dependency`，`device-drift-and-offline-structured-failures`

```text
GRAPH_CONTENT_DRIFTED and device-offline failures arise only when material is dispatched and the device answers; no dispatch occurs in this candidate. The structured per-source failure presentation itself is executed above with the observed fixed category.
```

## 失败、缺口与复验

- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 `request-summary.json`, `server-source-files.json`。不能从其他票复制来冒充本轮请求或逐文件绑定。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
