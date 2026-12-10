---
id: acceptance-issue-123-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 123 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #123 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#123](https://github.com/Orbit-Crew/iDeer/issues/123)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-123/evidence/installed-20261029/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-123/evidence/installed-20261029/command.json)；轮次 `exec-r7`。内层 `failed`，外层退出码 `1`。命令起止 `2026-10-28T23:54:12.8339149Z` / `2026-10-28T23:57:22.1845610Z`，场景起止 `2026-10-28T23:54:56.916Z` / `2026-10-28T23:57:17.305Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `f77261ce86a8efb87b49b1c5687230b36a85e876` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `b64e51d4a7f20740337dcbf7ac6c00544282b379` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `bb27b0604f02b6cd4f24025d404dd688f21950778e1ce36350c5305366929084` |
| `fixtureSHA256` | `bddb9b911cdf6e5592da2068be6103ca8e4cb0c2fed4aa3eb2031257c70ff032` |
| `packageLockSHA256` | `379292ce21fce9ee27d3b21b366ec16a5c5e12ee851ebabc00a6600b0b78b99e` |
| `runtimeLockSHA256` | `c29657a8392b272b9bd7aa608dc0a3d7103d47a47196a664819203cb9d803d2d` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `{'platform': 'win32', 'architecture': 'x64', 'release': '10.0.26300', 'version': 'Windows 11 Pro', 'driverNode': 'v22.14.0'}`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T123-01 | 1、4 | 从候选安装可选组件，核对版本/依赖/入口与受控配置，启动、发现工具、调用受控 echo/读写，退出后核对进程。<br>安装后实际工具可调用、结果与文件内容匹配，任务走 local.mcp.* 与 Runtime，生命周期无孤儿进程。 | unexecuted | unexecuted | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T123-02 | 1、4 | 依次移除组件/依赖、换不匹配版本、使入口无效和连接失败，再重试。<br>每种故障显示可操作原因，未连接不冒充可用，修复后经真实调用核实恢复。 | unexecuted | unexecuted | cases 为空，无对应执行证据 |
| T123-03 | 2 | 安装后检查平台资源和共享状态；切 B/D2 请求使用 D1 的绑定，检查配置同步及脱敏日志。<br>Connector canonical 身份可追溯；安装不自动发布/共享，凭据/环境/启动绑定留设备，不被同步为别设备配置。 | unexecuted | unexecuted | cases 为空，无对应执行证据 |
| T123-04 | 3、4 | 分别执行目录外/链接逃逸写入、未经批准的脚本、平台拒绝和本地 DENY，即使工具已批准也重试。<br>按真实效果分类风险，工具批准不豁免目录/脚本及双层策略；拒绝无副作用，秘密不进 Server/模型。 | unexecuted | unexecuted | cases 为空，无对应执行证据 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T123-01/cases/0` | `preview-then-cancel-registers-nothing` | `passed` | passed |
| `/scenarios/T123-01/cases/1` | `installed-ui-registers-canonical-identity` | `passed` | passed |
| `/scenarios/T123-01/cases/2` | `managed-copy-rehashed-and-controlled-config` | `passed` | passed |
| `/scenarios/T123-01/cases/3` | `controlled-mcp-tool-discovery-and-consented-echo` | `unexecuted` | unexecuted |
| `/scenarios/T123-01/cases/4` | `consented-echo-known-output` | `unexecuted` | unexecuted |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

`/scenarios/T123-01/cases/3/dependency`，`controlled-mcp-tool-discovery-and-consented-echo`

```text
The tray supervisor (tray.py desktop-mode combination) did not announce the controlled MCP tools to the paired device inside the driver window in this Playwright-driven fixture; the controlled configuration, managed copy re-hash, platform registration and removal legs are asserted above and below. The stdio echo chain is covered end-to-end by the runtime tests (test_connector_install.py) per the Desktop report.
```

`/scenarios/T123-01/cases/4/dependency`，`consented-echo-known-output`

```text
Tray-started MCP discovery never announced the tools in this fixture; the echo/write/escape legs stay unexecuted here and remain covered by the runtime stdio tests.
```

## 失败、缺口与复验

- 原整轮错误为 `TypeError: Cannot read properties of undefined (reading 'detail')`，保留 failed，不降格为仅缺模型的 incomplete。
- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 `request-summary.json`, `server-source-files.json`。不能从其他票复制来冒充本轮请求或逐文件绑定。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
