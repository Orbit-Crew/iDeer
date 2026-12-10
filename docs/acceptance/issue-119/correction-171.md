---
id: acceptance-issue-119-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 119 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #119 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#119](https://github.com/Orbit-Crew/iDeer/issues/119)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-119/evidence/installed-20261029/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-119/evidence/installed-20261029/command.json)；轮次 `exec-r10`。内层 `incomplete`，外层退出码 `1`。命令起止 `2026-10-29T11:52:39.9156964Z` / `2026-10-29T11:57:27.1444628Z`，场景起止 `2026-10-29T11:53:33.147Z` / `2026-10-29T11:57:22.315Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `f77261ce86a8efb87b49b1c5687230b36a85e876` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `82d336eae531067ba8daea0c936bfd17c67cc5dd` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `93c0368cc17d11c068208f2eaa383d7a88d72a89bb38bdfe32a9ac31335afc89` |
| `fixtureSHA256` | `99758a60fb89632856d7908c033490f6dee826fa12179e3b355fd47527c03d72` |
| `packageLockSHA256` | `missing` |
| `runtimeLockSHA256` | `missing` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `{'platform': 'win32', 'architecture': 'x64', 'release': '10.0.26300', 'version': 'Windows 11 Pro', 'driverNode': 'v22.14.0'}`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T119-01 | 1、3、4 | 在 Desktop 从索引打开 P，沿链接到 Q，查看 Q 反链与关联图，再返回来源。<br>索引/链接/反链/图中已定义关系与固定页面一致，阅读导航闭环可用，来源可定位。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T119-02 | 1、4 | 以 B 或收紧 KB/文档范围后查看索引、反链和图，直接访问越权页面/其他版本节点。<br>各入口遵守同一权限/Revision，不泄露未授权标题、关系或正文。 | passed | incomplete | 缺收紧范围、其他版本节点的逐入口矩阵 |
| T119-03 | 2、4 | 使 Q 缺失、部分生成或原来源不可用，点击链接/图节点并查看反链。<br>清楚显示目标/来源不可用或部分状态，不伪造可访问页面。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T119-04 | 1、3 | 发布新知识版本后重开旧 Wiki 和来源，核对旧链接/图的版本归属。<br>旧来源不静默改成新材料，版本缺失有明确状态。 | passed | incomplete | 含未执行或被业务状态覆盖的必需子例 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T119-01/cases/0` | `generate-command-bounded-at-60s` | `passed` | passed |
| `/scenarios/T119-01/cases/1` | `skipped-page-has-no-read-entry` | `passed` | passed |
| `/scenarios/T119-01/cases/2` | `completed-target-qianwang-fanhui-walk` | `unexecuted` | unexecuted |
| `/scenarios/T119-01/cases/3` | `backlinks-name-completed-sources` | `unexecuted` | unexecuted |
| `/scenarios/T119-02/cases/0` | `other-account-navigation-invisible` | `passed` | passed |
| `/scenarios/T119-03/cases/0` | `projection-shape-bounds-on-real-payload` | `passed` | passed |
| `/scenarios/T119-03/cases/1` | `missing-link-dead-end-presentation` | `unexecuted` | unexecuted |
| `/scenarios/T119-03/cases/2` | `non-completed-target-not-clickable` | `unexecuted` | unexecuted |
| `/scenarios/T119-03/cases/3` | `flood-bounds-200-100-100-200` | `unexecuted` | unexecuted |
| `/scenarios/T119-04/cases/0` | `r1-frozen-beside-r2-server-truth` | `passed` | passed |
| `/scenarios/T119-04/cases/1` | `revision-context-change-resets-index-and-body` | `unexecuted` | unexecuted |
| `/scenarios/T119-04/cases/2` | `reopen-old-session-binds-old-revision` | `unexecuted` | unexecuted |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

`/scenarios/T119-01/cases/2/dependency`，`completed-target-qianwang-fanhui-walk`

```text
A completed page is unreachable in this environment: the frozen-document material ask (local.knowledge.material) is a LEVEL_1 local consent, and the installed app has no answerable surface for it (the tray decide path is tray-UI-only and the chat consent surface matches local.files.write only), so the ask times out and the page is honestly recorded as skipped. The isolated environment also has no knowledge provider (same dependency precedent as T112-03).
```

`/scenarios/T119-01/cases/3/dependency`，`backlinks-name-completed-sources`

```text
A completed page is unreachable in this environment: the frozen-document material ask (local.knowledge.material) is a LEVEL_1 local consent, and the installed app has no answerable surface for it (the tray decide path is tray-UI-only and the chat consent surface matches local.files.write only), so the ask times out and the page is honestly recorded as skipped. The isolated environment also has no knowledge provider (same dependency precedent as T112-03).
```

`/scenarios/T119-03/cases/1/dependency`，`missing-link-dead-end-presentation`

```text
A completed page is unreachable in this environment: the frozen-document material ask (local.knowledge.material) is a LEVEL_1 local consent, and the installed app has no answerable surface for it (the tray decide path is tray-UI-only and the chat consent surface matches local.files.write only), so the ask times out and the page is honestly recorded as skipped. The isolated environment also has no knowledge provider (same dependency precedent as T112-03).
```

`/scenarios/T119-03/cases/2/dependency`，`non-completed-target-not-clickable`

```text
A completed page is unreachable in this environment: the frozen-document material ask (local.knowledge.material) is a LEVEL_1 local consent, and the installed app has no answerable surface for it (the tray decide path is tray-UI-only and the chat consent surface matches local.files.write only), so the ask times out and the page is honestly recorded as skipped. The isolated environment also has no knowledge provider (same dependency precedent as T112-03).
```

`/scenarios/T119-03/cases/3/dependency`，`flood-bounds-200-100-100-200`

```text
Flooding the projection to its caps (200 pages / 100 resolved links / 100 missing targets / 200 association rows) needs that many completed model-generated pages or model-extracted graph rows; links only derive from completed bodies, and completed pages are unreachable here for the dependency recorded on T119-01. The caps themselves are pinned end to end by the runtime and Server unit suites.
```

`/scenarios/T119-04/cases/1/dependency`，`revision-context-change-resets-index-and-body`

```text
The R1 index panel never renders in this fixture (staged in T119-01), so the UI context switch has no panel to exercise. The server-side contract is asserted above: R1 keeps its frozen manifest beside R2 and R2 carries its own manifest.
```

`/scenarios/T119-04/cases/2/dependency`，`reopen-old-session-binds-old-revision`

```text
Same index-render dependency as the context leg; the reopened session binds the old revision server-side (asserted above against the frozen manifest hash).
```

## 失败、缺口与复验

- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 无 request-summary / server-source-files 缺件。文件存在不自动证明内容充分或已净化。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
