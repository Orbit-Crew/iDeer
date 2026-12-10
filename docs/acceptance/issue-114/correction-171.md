---
id: acceptance-issue-114-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 114 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #114 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#114](https://github.com/Orbit-Crew/iDeer/issues/114)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-114/evidence/installed-20261029/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-114/evidence/installed-20261029/command.json)；轮次 `exec-r4`。内层 `incomplete`，外层退出码 `1`。命令起止 `2026-10-28T22:40:21.1765397Z` / `2026-10-28T22:42:00.0733822Z`，场景起止 `2026-10-28T22:41:00.246Z` / `2026-10-28T22:41:56.652Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `f77261ce86a8efb87b49b1c5687230b36a85e876` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `2bf0b2f7151e9250ea69b86081c7aa4a41fcaf2a` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `11b89201e6d7a0446c28e7d43e61e2609a99230e62ada56d54af677bb4eff666` |
| `fixtureSHA256` | `1e431e728f368c19b7b5d78b0b138fe704631ab12c0226ffa655d0aae6edfed1` |
| `packageLockSHA256` | `379292ce21fce9ee27d3b21b366ec16a5c5e12ee851ebabc00a6600b0b78b99e` |
| `runtimeLockSHA256` | `c29657a8392b272b9bd7aa608dc0a3d7103d47a47196a664819203cb9d803d2d` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `{'platform': 'win32', 'architecture': 'x64', 'release': '10.0.26300', 'version': 'Windows 11 Pro', 'driverNode': 'v22.14.0'}`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T114-01 | 1、2、4 | 在 Web 与 Desktop 选择同一授权 KB/Revision 集合问同一固定问题，对照范围、来源和回执。<br>两入口采用同一身份/范围/冻结版本和 Runtime 校验；不默认搜索其他工作区或扩大授权。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T114-02 | 1 | 从 Web 触发需本机确认的检索，尝试在 Web 代批，再在本机完成允许或拒绝。<br>Web 仅显示等待，不产生本机许可；后续结果取决于本机授权，拒绝不执行。 | passed | incomplete | 子例只验证跨账号不可见，未覆盖 Web 等待及本机允许/拒绝 |
| T114-03 | 2、3、4 | 混合查询两来源，分别让设备离线/中途断线，保持服务端成功；再将任务设为必须依赖本地资料。<br>非必需本地时可用服务端结果但明确不完整；必需本地时暂停，失败不显示无资料；原始分数不直接当跨引擎同尺度排名。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T114-04 | 1、4 | 尝试加入 B 的 KB 或 A 未选中的工作区，恢复设备后重开历史。<br>越权或未选范围不参与检索；已发生的失败/部分成功和回执不被新结果静默改写。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T114-01/cases/0` | `scope-view-reads-the-frozen-run-surface` | `passed` | passed |
| `/scenarios/T114-01/cases/1` | `runtime-selection-binds-the-authorized-frozen-scope` | `passed` | passed |
| `/scenarios/T114-01/cases/2` | `runtime-restriction-cannot-add-unknown-knowledge` | `passed` | passed |
| `/scenarios/T114-01/cases/3` | `unanchored-local-kb-stays-out-of-the-view` | `passed` | passed |
| `/scenarios/T114-01/cases/4` | `installed-dual-ui-walkthrough` | `unexecuted` | unexecuted |
| `/scenarios/T114-02/cases/0` | `unauthorized-kb-invisible-to-a-teammate` | `passed` | passed |
| `/scenarios/T114-03/cases/0` | `device-search-completes-with-validated-chunks` | `passed` | passed |
| `/scenarios/T114-03/cases/1` | `remote-consent-cannot-approve-device-gated-search` | `403` | incomplete |
| `/scenarios/T114-03/cases/2` | `tampered-manifest-refused-with-typed-error` | `failed` | incomplete |
| `/scenarios/T114-03/cases/3` | `offline-device-reported-in-the-scope-view` | `passed` | passed |
| `/scenarios/T114-03/cases/4` | `offline-device-task-is-structured-not-raised` | `device_offline` | incomplete |
| `/scenarios/T114-03/cases/5` | `paused-local-required-live-run` | `unexecuted` | unexecuted |
| `/scenarios/T114-03/cases/6` | `mid-retrieval-disconnect` | `unexecuted` | unexecuted |
| `/scenarios/T114-04/cases/0` | `device-receipt-consistent-across-archive-and-ledger` | `passed` | passed |
| `/scenarios/T114-04/cases/1` | `retrieval-receipt-engine-labels-and-statuses-in-run-evidence` | `unexecuted` | unexecuted |
| `/scenarios/T114-04/cases/2` | `no-cross-engine-score-merge-live` | `unexecuted` | unexecuted |
| `/scenarios/T114-04/cases/3` | `web-knowledge-scope-selector-visual-walkthrough` | `unexecuted` | unexecuted |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

`/scenarios/T114-01/cases/4/dependency`，`installed-dual-ui-walkthrough`

```text
The Web chat entry needs the Next.js frontend served against this Gateway plus a browser login; the selector contract is exercised here through the scope-view API it reads, and the component itself is covered by knowledge-scope-selector tests recorded in the Server report.
```

`/scenarios/T114-03/cases/5/dependency`，`paused-local-required-live-run`

```text
A local-only Run that pauses instead of answering needs the model to invoke retrieval against the paused projection; the isolated Gateway has no real model, and paused_local_required receipts are covered by backend automated evidence.
```

`/scenarios/T114-03/cases/6/dependency`，`mid-retrieval-disconnect`

```text
A disconnect injected between task dispatch and completion needs broker fault injection against the paired device; covered by backend automated evidence (test_mid_disconnect_failure_is_structured_not_raised).
```

`/scenarios/T114-04/cases/1/dependency`，`retrieval-receipt-engine-labels-and-statuses-in-run-evidence`

```text
engine=local_device/server_provider attribution and source_unavailable/paused_local_required retrieval-receipt statuses are produced inside a Run; that needs a real model to invoke retrieval, staged on the model-credentials dependency.
```

`/scenarios/T114-04/cases/2/dependency`，`no-cross-engine-score-merge-live`

```text
Merging never happens across engines; the provider engine itself requires a configured knowledge provider (RAGFlow), which is unavailable in the isolated Gateway — recorded like the T112-03 provider dependency.
```

`/scenarios/T114-04/cases/3/dependency`，`web-knowledge-scope-selector-visual-walkthrough`

```text
The Web selector (frontend/src/components/workspace/chats/knowledge-scope-selector.tsx) needs the Next.js frontend served and a browser session; the selection surface it reads (GET knowledge-scope, narrow_only, device_online) is verified live above and the component is covered by frontend unit tests in the Server report.
```

## 失败、缺口与复验

- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 无 request-summary / server-source-files 缺件。文件存在不自动证明内容充分或已净化。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
