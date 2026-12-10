---
id: acceptance-issue-115-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 115 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #115 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#115](https://github.com/Orbit-Crew/iDeer/issues/115)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-115/evidence/installed-20261029/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-115/evidence/installed-20261029/command.json)；轮次 `exec-r11`。内层 `incomplete`，外层退出码 `1`。命令起止 `2026-10-29T03:17:38.9462190Z` / `2026-10-29T03:24:08.2037546Z`，场景起止 `2026-10-29T03:18:26.727Z` / `2026-10-29T03:24:04.403Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `f77261ce86a8efb87b49b1c5687230b36a85e876` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `82d336eae531067ba8daea0c936bfd17c67cc5dd` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `3f002ad818a0a54f892ce25bec2bfe9cbfe6a31fe3a7d3b6e7f7f46413b36b2b` |
| `fixtureSHA256` | `0695d3ee002bf4e6f7e9d4776ed396b2cd41a34fed93bdde4c4773bcc0c9b173` |
| `packageLockSHA256` | `379292ce21fce9ee27d3b21b366ec16a5c5e12ee851ebabc00a6600b0b78b99e` |
| `runtimeLockSHA256` | `c29657a8392b272b9bd7aa608dc0a3d7103d47a47196a664819203cb9d803d2d` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `{'platform': 'win32', 'architecture': 'x64', 'release': '10.0.26300', 'version': 'Windows 11 Pro', 'driverNode': 'v22.14.0'}`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T115-01 | 1、4 | 在 Desktop 预览本地 KB 发布内容及去向，先取消/不确认，再检查平台与实际上传记录。<br>未确认不上传整库，不生成伪服务端发布成功状态。 | passed | incomplete | 含未执行或被业务状态覆盖的必需子例 |
| T115-02 | 1、3、4 | A 明确确认，通过既有治理申请流程形成服务端副本，B 以获得的合法权限检索固定标记。<br>发布来源/版本清楚，服务端检索真实可用，权限由平台治理决定。 | unexecuted | unexecuted | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T115-03 | 2、4 | 仅修改设备 KB 可见性或让 B 直接请求设备查询，并尝试无权扩大服务端可见性。<br>不能把设备变成团队知识服务；无权请求拒绝，设备仍限本人 private。 | unexecuted | unexecuted | cases 为空，无对应执行证据 |
| T115-04 | 3、4 | 发布中断/失败后重试，修改本地 KB，查询已在运行的冻结 Run 与服务端已发布副本。<br>失败有明确状态；无自动双向同步，不静默替换运行中 Revision 或服务端副本来源。 | unexecuted | unexecuted | cases 为空，无对应执行证据 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T115-01/cases/0` | `unconfirmed-workspace` | `passed` | passed |
| `/scenarios/T115-01/cases/1` | `publish-cancel-dialog` | `unexecuted` | unexecuted |
| `/scenarios/T115-01/cases/2` | `ui-preview-cancel-walkthrough` | `passed` | passed |
| `/scenarios/T115-02/cases/0` | `confirmed-gate-exact-bytes-multipart` | `unexecuted` | unexecuted |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

`/scenarios/T115-01/cases/1/dependency`，`publish-cancel-dialog`

```text
The confirmation dialog never opened and no IPC rejection was surfaced; captured observation recorded. The refusal (no upload) is asserted from the wire data.
```

`/scenarios/T115-02/cases/0/dependency`，`confirmed-gate-exact-bytes-multipart`

```text
The installed Runtime confirmed-publish stalled before any platform POST (preview GETs only; no upload, no registry row after 300s) — recorded with the wire tail as a candidate defect observation. The multipart byte-contract is covered by the Server and runtime suites.
```

## 失败、缺口与复验

- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 无 request-summary / server-source-files 缺件。文件存在不自动证明内容充分或已净化。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
