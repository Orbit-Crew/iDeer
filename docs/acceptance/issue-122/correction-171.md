---
id: acceptance-issue-122-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 122 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #122 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#122](https://github.com/Orbit-Crew/iDeer/issues/122)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-122/evidence/installed-20261029/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-122/evidence/installed-20261029/command.json)；轮次 `exec-r17`。内层 `incomplete`，外层退出码 `1`。命令起止 `2026-10-29T13:14:11.6964001Z` / `2026-10-29T13:22:47.7686554Z`，场景起止 `2026-10-29T13:14:54.029Z` / `2026-10-29T13:22:44.041Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `f77261ce86a8efb87b49b1c5687230b36a85e876` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `b64e51d4a7f20740337dcbf7ac6c00544282b379` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `5e0d34a8f7cc23dae0f8a52b5a1b3a0fa05248c095739db2892f26177157fa07` |
| `fixtureSHA256` | `5485c600f0521a88a6897db5b30630e9e02fc6a5ce5c1faf5790702e037b84fd` |
| `packageLockSHA256` | `379292ce21fce9ee27d3b21b366ec16a5c5e12ee851ebabc00a6600b0b78b99e` |
| `runtimeLockSHA256` | `c29657a8392b272b9bd7aa608dc0a3d7103d47a47196a664819203cb9d803d2d` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `{'platform': 'win32', 'architecture': 'x64', 'release': '10.0.26300', 'version': 'Windows 11 Pro', 'driverNode': 'v22.14.0'}`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T122-01 | 1、4 | 核对每个移植技能的数据/OS/依赖/软件/工具环境清单，在 Server 和设备各执行一个已知输出代表技能。<br>按声明环境执行，设备脚本只走唯一 Runtime；实际输出与输入固定件一致。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T122-02 | 1、2、4 | 默认关闭自定义脚本时请求执行；再显式授权确切内容/范围，在设备离线或依赖不符时重试。<br>默认不执行；有效授权才执行；环境不符明确不可用，不自动跨环境降级。 | passed | incomplete | 含未执行或被业务状态覆盖的必需子例 |
| T122-03 | 2、4 | 分别修改脚本内容、依赖或所需权限后沿用旧授权；仅改说明且执行内容/依赖/权限未变再试。<br>执行内容或扩权变更触发重新授权；纯说明变更不额外重问，授权依据含确切版本/摘要。 | passed | incomplete | 含未执行或被业务状态覆盖的必需子例 |
| T122-04 | 2、3、4 | 切账号/设备，撤销或重绑；仅给目录授权、共享技能权限或内置身份，再加本地 DENY 请求脚本执行。<br>上述条件均不豁免脚本授权或本地拒绝，旧身份授权不可复用。 | passed | incomplete | 含未执行或被业务状态覆盖的必需子例 |
| T122-05 | 3、4 | 使用损坏包执行并在合法执行后中断回执上传，重启恢复。<br>损坏包不执行；合法任务回执带正确版本/授权依据，仅补传不重做。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T122-01/cases/0` | `server-authorize-content-bound` | `passed` | passed |
| `/scenarios/T122-01/cases/1` | `server-execute-receipt-binding` | `passed` | passed |
| `/scenarios/T122-01/cases/2` | `user-device-declaration-refuses-server-authorization` | `400` | incomplete |
| `/scenarios/T122-01/cases/3` | `device-representative-execution-with-bound-receipt` | `unexecuted` | unexecuted |
| `/scenarios/T122-01/cases/4` | `device-consent-approve-then-remember-silent` | `unexecuted` | unexecuted |
| `/scenarios/T122-01/cases/5` | `server-declared-skill-refused-on-device` | `passed` | passed |
| `/scenarios/T122-01/cases/6` | `os-mismatch-explicitly-unavailable` | `passed` | passed |
| `/scenarios/T122-02/cases/0` | `server-execute-default-off` | `passed` | passed |
| `/scenarios/T122-02/cases/1` | `admin-route-extra-path-key-refused` | `denied` | incomplete |
| `/scenarios/T122-02/cases/2` | `device-default-off-asks-and-executes-nothing` | `unexecuted` | unexecuted |
| `/scenarios/T122-02/cases/3` | `offline-dispatch-device-offline-queued` | `device_offline` | incomplete |
| `/scenarios/T122-02/cases/4` | `retry-after-relaunch-asks-again` | `unexecuted` | unexecuted |
| `/scenarios/T122-02/cases/5` | `receipt-ledger-and-registry-projection-survive-restart` | `passed` | passed |
| `/scenarios/T122-03/cases/0` | `dependency-change-requires-reauthorization` | `403` | incomplete |
| `/scenarios/T122-03/cases/1` | `regrant-replaces-binding-and-executes` | `passed` | passed |
| `/scenarios/T122-03/cases/2` | `prose-only-bump-executes-on-old-grant` | `passed` | passed |
| `/scenarios/T122-03/cases/3` | `changed-script-bytes-reauthorization-on-server` | `unexecuted` | unexecuted |
| `/scenarios/T122-04/cases/0` | `local-deny-outranks-every-grant` | `denied` | incomplete |
| `/scenarios/T122-04/cases/1` | `authorization-card-list-and-empty-state` | `unexecuted` | unexecuted |
| `/scenarios/T122-04/cases/2` | `grants-never-cross-accounts` | `passed` | passed |
| `/scenarios/T122-04/cases/3` | `revoke-roundtrip-refuses-execution` | `403` | incomplete |
| `/scenarios/T122-05/cases/0` | `drifted-frozen-bytes-refused-before-execution` | `409` | incomplete |
| `/scenarios/T122-05/cases/1` | `interrupted-receipt-upload-server-restart-recovery` | `unexecuted` | unexecuted |
| `/scenarios/T122-05/cases/2` | `durable-projections-survive-power-cycle` | `unexecuted` | unexecuted |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

`/scenarios/T122-01/cases/3/dependency`，`device-representative-execution-with-bound-receipt`

```text
No reachable approval surface exists for local.skill.script on the installed Desktop: the chat consent card filters to local.files.write (platform_chat.py _consents) and the tray decision surface is not attached in desktop mode. The settings-rule bypass would execute but stamp basis "policy", which the Server receipt archive refuses for completed skill receipts (receipt_archive.py), poisoning the session. Covered at runtime-test level per the Desktop report; recorded here as unexecuted+dependency.
```

`/scenarios/T122-01/cases/4/dependency`，`device-consent-approve-then-remember-silent`

```text
Same approval-surface dependency; remember additionally requires a tray-origin always decision (consent_coord.py), which no installed-UI surface can express.
```

`/scenarios/T122-02/cases/2/dependency`，`device-default-off-asks-and-executes-nothing`

```text
No reachable approval surface exists for local.skill.script on the installed Desktop (chat consent card filters to local.files.write; tray decision surface not attached in desktop mode), so the ask never settles to consent_required within the driver window. Nothing executed: the task carries no result and the archive stays empty (asserted).
```

`/scenarios/T122-02/cases/4/dependency`，`retry-after-relaunch-asks-again`

```text
Same approval-surface dependency as device-default-off-asks-and-executes-nothing; the retried ask also stays unsettled.
```

`/scenarios/T122-03/cases/3/dependency`，`changed-script-bytes-reauthorization-on-server`

```text
No real surface republishes different script bytes into the same frozen resource (skill-draft carries script members forward; re-import collides on slug). The device leg covers byte drift with SKILL_SCRIPT_CONTENT_MISMATCH (T122-01) and the unit suite covers the server-side category.
```

`/scenarios/T122-04/cases/1/dependency`，`authorization-card-list-and-empty-state`

```text
The mount-time list IPC raced the runtime-restart window (RUNTIME_UNAVAILABLE/timeout family) and the Alert replaced the honest empty-state text inside the driver window. The registry itself is honestly empty: the direct list returns zero authorizations (asserted) and the runtime snapshot carries skillScriptAuthorizations: [].
```

`/scenarios/T122-05/cases/1/dependency`，`interrupted-receipt-upload-server-restart-recovery`

```text
Rides the durable outbox covered by the runtime suite; a dedicated Server-restart exercise stays staged per both reports.
```

`/scenarios/T122-05/cases/2/dependency`，`durable-projections-survive-power-cycle`

```text
Same mount-time list-IPC/restart race as the T122-04 empty-state leg; the durable projection is asserted from the direct list (zero authorizations) and the restored task ledger (asserted).
```

## 失败、缺口与复验

- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 无 request-summary / server-source-files 缺件。文件存在不自动证明内容充分或已净化。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
