---
id: acceptance-issue-117-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 117 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #117 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#117](https://github.com/Orbit-Crew/iDeer/issues/117)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-117/evidence/installed-20261029/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-117/evidence/installed-20261029/command.json)；轮次 `exec-r23`。内层 `incomplete`，外层退出码 `1`。命令起止 `2026-10-29T06:09:22.5470698Z` / `2026-10-29T06:11:51.4960993Z`，场景起止 `2026-10-29T06:10:13.013Z` / `2026-10-29T06:11:46.540Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `f77261ce86a8efb87b49b1c5687230b36a85e876` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `82d336eae531067ba8daea0c936bfd17c67cc5dd` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `64281e0ffb683017f18f33c8bfd48c4d9c35fb3a680b45b655eebab231834b2d` |
| `fixtureSHA256` | `b9f154a3e82bb8c1fa859ea7c01f6fb2b05e691380adbaeea2895aeaba49df01` |
| `packageLockSHA256` | `379292ce21fce9ee27d3b21b366ec16a5c5e12ee851ebabc00a6600b0b78b99e` |
| `runtimeLockSHA256` | `c29657a8392b272b9bd7aa608dc0a3d7103d47a47196a664819203cb9d803d2d` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `{'platform': 'win32', 'architecture': 'x64', 'release': '10.0.26300', 'version': 'Windows 11 Pro', 'driverNode': 'v22.14.0'}`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T117-01 | 1、2、4 | 只选 X，查询 X 中实体/关系并进行范围问答，再扩大到 X/Y。<br>结果限已选文档且带真实来源；扩大范围后才可加入 Y，权限不能只靠展示标签过滤。 | passed | incomplete | 缺可用图谱上代表实体/关系及范围问答的真实来源核对 |
| T117-02 | 1、3、4 | 绕过 UI 提交未选文档或未授权 KB，检查 Server/Runtime 拒绝及模型调用归属。<br>服务端/设备拒绝越权；Desktop 不自行驱动模型或通过旧通道查询。 | passed | incomplete | 拒绝断言不能单独证明完整 Server/Runtime 执行归属 |
| T117-03 | 2、4 | 移除冻结版本、隐藏原来源或注入部分查询失败，询问依赖缺失材料的问题。<br>明确缺版本/来源或部分失败；不能生成冒充有依据的结论。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T117-04 | 1、2、4 | Run 开始后发布新 Revision，重开原会话并核对代表问答/关系。<br>原 Run 使用冻结依据，新版本不静默替换原来源；按关系/原文核对，不要求逐字答案。 | passed | incomplete | 缺真实 Run 中发布新 Revision 后问答/关系事实核验 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T117-01/cases/0` | `two-frozen-revisions-registered` | `passed` | passed |
| `/scenarios/T117-01/cases/1` | `view-bound-to-frozen-revision-with-scope-block` | `passed` | passed |
| `/scenarios/T117-01/cases/2` | `scope-narrows-only-by-explicit-uncheck` | `passed` | passed |
| `/scenarios/T117-01/cases/3` | `scoped-search-posts-selected-scope` | `passed` | passed |
| `/scenarios/T117-01/cases/4` | `widening-reposts-the-explicit-scope` | `passed` | passed |
| `/scenarios/T117-02/cases/0` | `prevalidation-empty-scope` | `passed` | passed |
| `/scenarios/T117-02/cases/1` | `prevalidation-malformed-scope` | `passed` | passed |
| `/scenarios/T117-02/cases/2` | `prevalidation-blank-query` | `passed` | passed |
| `/scenarios/T117-02/cases/3` | `prevalidation-overlong-search` | `passed` | passed |
| `/scenarios/T117-02/cases/4` | `prevalidation-overlong-ask` | `passed` | passed |
| `/scenarios/T117-02/cases/5` | `server-refusals-bypass-ui` | `passed` | passed |
| `/scenarios/T117-03/cases/0` | `ask-device-budget-refusal` | `passed` | passed |
| `/scenarios/T117-03/cases/1` | `structured-ask-refusal-display` | `unexecuted` | unexecuted |
| `/scenarios/T117-03/cases/2` | `generate-device-budget-refusal-and-context-reset` | `passed` | passed |
| `/scenarios/T117-03/cases/3` | `gapped-generation-fails-each-document` | `unexecuted` | unexecuted |
| `/scenarios/T117-03/cases/4` | `ask-refused-server-side-without-answer` | `passed` | passed |
| `/scenarios/T117-03/cases/5` | `GRAPH_CONTENT_DRIFTED-drift-presentation` | `unexecuted` | unexecuted |
| `/scenarios/T117-03/cases/6` | `scoped-query-over-failed-scope` | `passed` | passed |
| `/scenarios/T117-04/cases/0` | `commands-bound-to-exact-kb-and-revision` | `passed` | passed |
| `/scenarios/T117-04/cases/1` | `reopen-original-session-view-does-not-drift` | `passed` | passed |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

`/scenarios/T117-03/cases/1/dependency`，`structured-ask-refusal-display`

```text
The structured refusal payload (answerAvailable=false with per-document categories) never reaches the device: the #116 material-consent approval surface is not reachable in installed automation (chat consent covers local.files.write only) and no knowledge provider exists to serve material (T112-03 503 precedent).
```

`/scenarios/T117-03/cases/3/dependency`，`gapped-generation-fails-each-document`

```text
The R2 graph view stayed unreachable (non-200) inside the 540s window — generation parked on the material gap; the per-document category is pinned by the Server suites.
```

`/scenarios/T117-03/cases/5/dependency`，`GRAPH_CONTENT_DRIFTED-drift-presentation`

```text
Drift injection needs material whose consent can be approved on the device; the deterministic drift category is pinned by the Server suites and the gapped categories above are the live equivalents.
```

## 失败、缺口与复验

- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 无 request-summary / server-source-files 缺件。文件存在不自动证明内容充分或已净化。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
