---
id: acceptance-issue-120-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 120 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #120 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#120](https://github.com/Orbit-Crew/iDeer/issues/120)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-120/evidence/installed-20261029/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-120/evidence/installed-20261029/command.json)；轮次 `run-20261029-r8`。内层 `passed`，外层退出码 `1`。命令起止 `2026-10-28T19:17:16.3995992Z` / `2026-10-28T19:19:37.4888319Z`，场景起止 `2026-10-28T19:17:59.056Z` / `2026-10-28T19:19:33.102Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `4f45d5c8dd0dce7a0487a31e282a0b352f45fcc7` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `missing` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `4c061945658b002fd430decefda0fb4a7f318509e0a00281817bf53073b694ab` |
| `fixtureSHA256` | `371df84e907ef68a1033f3493331bc8681f2b3014f2c9be1ec73c280e16a1650` |
| `packageLockSHA256` | `missing` |
| `runtimeLockSHA256` | `missing` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `None`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T120-01 | 1、4 | 分别选择 Markdown、ZIP 和目录导入，查看上传预览后先取消，再确认上传为 private 草稿并走已有校验/发布流程。<br>预览覆盖正文/脚本/引用及去向；取消不上传；确认后的资源归属、private 状态和发布过程正确。 | passed | passed | 原票对应操作有归档通过断言；不代表外层命令或整票通过 |
| T120-02 | 2、3 | 获取已发布版本并尝试修改内置只读内容；对可修改内容创建新草稿/版本，并编辑本地缓存后请求执行原版本。<br>平台为唯一内容真源；内置不能原地改，修改产生独立草稿/版本；缓存变化不能冒充已发布 hash。 | passed | incomplete | 修改缓存后只读取旧发布版本并比对正文/hash，缺实际请求执行原版本的证据 |
| T120-03 | 3、4 | 导入含非法路径的包，获取缺失/损坏/hash 不符包；切 B 请求 A 的 private 包。<br>非法内容、损坏和越权均明确失败，不执行本地草稿或损坏脚本。 | passed | incomplete | 含未执行或被业务状态覆盖的必需子例 |
| T120-04 | 2、3、4 | Run 固定 V1 后发布 V2，再继续原 Run 并新开 Run，核对正文/脚本/引用。<br>原 Run 保持 V1 的确切内容，新 Run 按选择使用 V2；来源和授权依据不漂移。 | passed | incomplete | 含未执行或被业务状态覆盖的必需子例 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T120-01/cases/0` | `markdown-cancel-no-upload` | `passed` | passed |
| `/scenarios/T120-01/cases/1` | `markdown-private-draft-to-version` | `passed` | passed |
| `/scenarios/T120-01/cases/2` | `zip-cancel-no-upload` | `passed` | passed |
| `/scenarios/T120-01/cases/3` | `zip-private-draft-to-version` | `passed` | passed |
| `/scenarios/T120-01/cases/4` | `directory-cancel-no-upload` | `passed` | passed |
| `/scenarios/T120-01/cases/5` | `directory-private-draft-to-version` | `passed` | passed |
| `/scenarios/T120-02/cases/0` | `builtin-readonly-and-independent-copy` | `passed` | passed |
| `/scenarios/T120-02/cases/1` | `local-cache-edit-does-not-replace-platform-content` | `passed` | passed |
| `/scenarios/T120-02/cases/2` | `modified-content-becomes-new-draft-and-version` | `passed` | passed |
| `/scenarios/T120-03/cases/0` | `traversal-refused-before-upload` | `passed` | passed |
| `/scenarios/T120-03/cases/1` | `broken-refused-before-upload` | `passed` | passed |
| `/scenarios/T120-03/cases/2` | `private-package-invisible-to-B` | `404` | incomplete |
| `/scenarios/T120-03/cases/3` | `private-package-invisible-to-B` | `404` | incomplete |
| `/scenarios/T120-03/cases/4` | `hash-mismatch-and-missing-package` | `passed` | passed |
| `/scenarios/T120-04/cases/0` | `runtime-stream-observation` | `passed` | passed |
| `/scenarios/T120-04/cases/1` | `model-echoes-V1-marker` | `unexecuted` | unexecuted |
| `/scenarios/T120-04/cases/2` | `old-real-Run-keeps-V1-during-V2-publication` | `passed` | passed |
| `/scenarios/T120-04/cases/3` | `model-echoes-V2-marker` | `unexecuted` | unexecuted |
| `/scenarios/T120-04/cases/4` | `new-real-Run-uses-V2` | `passed` | passed |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

`/scenarios/T120-04/cases/1/dependency`，`model-echoes-V1-marker`

```text
LocalSandboxProvider fixture does not mount run-skill-views into the model tool roots (/mnt/skills); the model was asked to read the mounted skill and honestly reported it cannot. Docker sandbox deployments mount the view.
```

`/scenarios/T120-04/cases/3/dependency`，`model-echoes-V2-marker`

```text
Same /mnt/skills local-sandbox limitation.
```

## 失败、缺口与复验

- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 无 request-summary / server-source-files 缺件。文件存在不自动证明内容充分或已净化。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
