---
id: acceptance-issue-112-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 112 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #112 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#112](https://github.com/Orbit-Crew/iDeer/issues/112)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-112/evidence/installed-20261028/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-112/evidence/installed-20261028/command.json)；轮次 `run-20261028-installed`。内层 `incomplete`，外层退出码 `1`。命令起止 `2026-10-28T14:09:28.0536772Z` / `2026-10-28T14:11:33.7928120Z`，场景起止 `2026-10-28T14:10:13.946Z` / `2026-10-28T14:11:29.012Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `f4bca92e7f467714d7eb5cf365cbbabc6584a6f3` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `b64e51d4a7f20740337dcbf7ac6c00544282b379` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `a08afb126fb3b31aaf443c3c13d74ea6563cdeba6eabf6cc023f3c670fa88aba` |
| `fixtureSHA256` | `5f6f9dbecd9b908bdd25b43a4db7713beada82bb26f23cbfde94695eca09fbe8` |
| `packageLockSHA256` | `379292ce21fce9ee27d3b21b366ec16a5c5e12ee851ebabc00a6600b0b78b99e` |
| `runtimeLockSHA256` | `c29657a8392b272b9bd7aa608dc0a3d7103d47a47196a664819203cb9d803d2d` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `{'platform': 'win32', 'architecture': 'x64', 'release': '10.0.26300', 'version': 'Windows 11 Pro', 'driverNode': 'v22.14.0'}`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T112-01 | 1、2 | A 显式导入 W 内固定原文件，查看 Desktop 与平台资源/版本列表，并核对对外请求。<br>平台 KB UUID、owner/visibility、manifest/hash 一致；本机 ID/索引仅内部使用；原文件和完整索引不自动上传。 | passed | passed | 原票对应操作有归档通过断言；不代表外层命令或整票通过 |
| T112-02 | 2、4 | 未确认导入旧工作区，切 B/D2；请求导入受限路径和链接/junction 越界文件，再注入解析/导入失败。<br>无静默接管旧资料；换身份不继承，越界拒绝；失败状态真实且不冒充已发布版本。 | passed | incomplete | 含未执行或被业务状态覆盖的必需子例 |
| T112-03 | 3、4 | 发布 Revision R1 后修改原文件标记，再导入形成 R2；分别读取或请求使用 R1/R2。<br>R1 不原地覆盖；两版内容/hash可区分；若历史版本无法提供则明确不可用，不返回 R2 冒充。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T112-04 | 1、3、4 | 重启后用 A/B 分别访问 KB/Revision；对照 Desktop 显示、Server 权限和设备内容漂移。<br>版本身份持久一致，越权不可见；原文/hash漂移可检测并按版本语义处理。 | passed | passed | 原票对应操作有归档通过断言；不代表外层命令或整票通过 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T112-01/cases/0` | `identity-only-import-through-installed-ui` | `passed` | passed |
| `/scenarios/T112-02/cases/0` | `unconfirmed-workspace` | `passed` | passed |
| `/scenarios/T112-02/cases/1` | `protected` | `passed` | passed |
| `/scenarios/T112-02/cases/2` | `unsupported` | `passed` | passed |
| `/scenarios/T112-02/cases/3` | `outside` | `passed` | passed |
| `/scenarios/T112-02/cases/4` | `junction` | `passed` | passed |
| `/scenarios/T112-02/cases/5` | `other-account-server-refusal` | `404` | incomplete |
| `/scenarios/T112-03/cases/0` | `immutable-R1-and-R2` | `passed` | passed |
| `/scenarios/T112-03/cases/1` | `draft-local-import-prepare-refusal` | `unexecuted` | unexecuted |
| `/scenarios/T112-03/cases/2` | `draft-local-import-publish-refusal` | `unexecuted` | unexecuted |
| `/scenarios/T112-04/cases/0` | `installed-owner-restart` | `passed` | passed |
| `/scenarios/T112-04/cases/1` | `account-and-device-isolation` | `passed` | passed |
| `/scenarios/T112-04/cases/2` | `workspace-generation-drift` | `passed` | passed |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

`/scenarios/T112-03/cases/1/dependency`，`draft-local-import-prepare-refusal`

```text
A real configured knowledge provider is required before the facade reaches local-import validation. This response is not counted as the expected 409.
```

`/scenarios/T112-03/cases/2/dependency`，`draft-local-import-publish-refusal`

```text
A real configured knowledge provider is required before the facade reaches local-import validation. This response is not counted as the expected 409.
```

## 失败、缺口与复验

- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 无 request-summary / server-source-files 缺件。文件存在不自动证明内容充分或已净化。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
