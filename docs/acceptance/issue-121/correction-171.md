---
id: acceptance-issue-121-correction
kind: evidence
status: current
owner: repository maintainers
scope: issue 121 installed acceptance correction for the fixed 2026-10 candidate
last-verified: 2026-10-31
verified-against: iDeer b885014730dfae067998d60f40fdee16b68bb1b4 and iDeer-Desktop 22d968f8363a2609c48970eabbaacaac557a65bf
---

# #121 安装验收纠错

本记录于 2026-10-31 追加，适用固定归档，不改写[历史 Server 报告](report.md)。关闭结论以本纠错和[#171 总表](../issue-171/report.md)的证据限制重评。

原票为 [#121](https://github.com/Orbit-Crew/iDeer/issues/121)。2026-10-31 读取时仍为 closed；按原票必需现代 Windows 项不得 failed/unexecuted/incomplete 的规则，当前证据不足以关闭，应恢复待验状态。此提交只记录重评，未修改 tracker。Win7 单独为 unexecuted，由 [#131](https://github.com/Orbit-Crew/iDeer/issues/131) 跟踪。

原始安装证据为 [result.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-121/evidence/installed-20261029/result.json)、[command.json](https://github.com/Orbit-Crew/iDeer-Desktop/blob/22d968f8363a2609c48970eabbaacaac557a65bf/docs/acceptance/issue-121/evidence/installed-20261029/command.json)；轮次 `exec-r39`。内层 `incomplete`，外层退出码 `1`。命令起止 `2026-10-29T11:15:49.6374424Z` / `2026-10-29T11:36:58.5441040Z`，场景起止 `2026-10-29T11:16:34.229Z` / `2026-10-29T11:36:53.917Z`，均为 UTC。清理成功不能抵消外层失败。

## 候选绑定

| 字段 | 原记录值 |
| --- | --- |
| `serverCandidate` | `f77261ce86a8efb87b49b1c5687230b36a85e876` |
| `serverSourceSHA256` | `3e8a3923ba727770b9cdcc98bf5f26bd38b95edf1ce283d2dee24bf52a1c5745` |
| `desktopCandidate` | `missing` |
| `installerSHA256` | `5bb8fb587d25e1705cd21f7753d105c6d9c9f6abae46767b6fe9ead206f18ba2` |
| `appASARSHA256` | `2d1c60436a0bfc702dc29b3d5291caf92e3837c591620ea0cb4dce691efdc391` |
| `driverSHA256` | `2e1726e3d3c8e727102f87ad4101830f71ae8bc8019f80b5276189868024dd4b` |
| `fixtureSHA256` | `55733224dc25c4fc8fe11951b894a26307fced931c7b11208a1a4f03e1304b31` |
| `packageLockSHA256` | `missing` |
| `runtimeLockSHA256` | `missing` |

`serverCandidate` / `desktopCandidate` 是原记录的 base commit，不能冒充归档头或完整受测工作树。归档读取锚点分别为 Server `b885014730dfae067998d60f40fdee16b68bb1b4`、Desktop `22d968f8363a2609c48970eabbaacaac557a65bf`。安装包、ASAR 和锁摘要仅按原记录引用，本轮未安装或重算实物。系统原记录为 `None`。完整字节摘要和源码验证见[来源索引](../issue-171/sources.md)。

## 场景与规格映射

逐行操作及预期来自原票 Acceptance operations。同名的驱动场景并不自动覆盖该操作的全部要求；所有列出的子例均保留为必需项，不新增可选豁免。子例执行成功仅表示该断言，不代表整个用户路径通过。

| 场景 | 规格条目 | 原操作与预期 | 原状态 | 纠正状态 | 依据 |
| --- | --- | --- | --- | --- | --- |
| T121-01 | 1、4 | 在 Desktop 配置明确选择、关键词、空关键词始终注入、适用 Agent、优先级及启用偏好，向 Server 发送固定匹配/不匹配消息。<br>Server 实际匹配/装配结果符合既有规则及数量限制，Desktop 不自行驱动模型；无匹配时不误注入。 | passed | incomplete | 含未执行或被业务状态覆盖的必需子例 |
| T121-02 | 2、4 | 通过手动选择和自动触发分别请求不可见、未发布、不可用和依赖闭包不满足的技能。<br>两条入口都校验资源权限/可用性/依赖，不因偏好或强制 ID 越权激活。 | incomplete | incomplete | 保留原状态；整轮/命令和必需用户路径仍需独立核验 |
| T121-03 | 1、3 | 切 B 核对偏好，再尝试借偏好修改公共技能或直接运行脚本。<br>偏好按用户隔离，不授予公共编辑或本地脚本执行权限。 | passed | incomplete | 缺借偏好修改公共技能或运行脚本的实际权限拒绝证据 |
| T121-04 | 3、4 | Run 开始后修改偏好并发布新 Skill 版本，继续旧 Run，再发起新 Run。<br>旧 Run 冻结内容不变化，新 Run 按新的有效选择处理；记录能对应原版本。 | passed | incomplete | 含未执行或被业务状态覆盖的必需子例 |

原有 passed 断言保留在下表；场景级 incomplete 不表示这些已运行断言失败。完整安装场景通过还需原票操作、环境和同候选证据全部满足。

## 必需子例逐条记录

证据定位是原始 result.json 的 JSON Pointer。数组下标区分同名子例，不合并重名记录。原 status 的数字、denied、device_offline、failed 可能是业务状态，统一记 incomplete 等待明确断言证据；不自动当作 passed 或测试失败。

| 证据定位 | 子例 | 原 status | 纠正状态 |
| --- | --- | --- | --- |
| `/scenarios/T121-01/cases/0` | `skill-and-closure-agent-published` | `passed` | passed |
| `/scenarios/T121-01/cases/1` | `first-preference-created-server-side` | `204` | incomplete |
| `/scenarios/T121-01/cases/2` | `five-field-surface-renders-server-truth` | `passed` | passed |
| `/scenarios/T121-01/cases/3` | `ui-edit-put-relays-five-fields` | `unexecuted` | unexecuted |
| `/scenarios/T121-01/cases/4` | `preference-row-frozen-server-state` | `passed` | passed |
| `/scenarios/T121-01/cases/5` | `server-bounds-refusal-surfaces-without-drift` | `unexecuted` | unexecuted |
| `/scenarios/T121-01/cases/6` | `keyword-restore-after-refused-save` | `unexecuted` | unexecuted |
| `/scenarios/T121-01/cases/7` | `preference-hit-real-model-run` | `unexecuted` | unexecuted |
| `/scenarios/T121-01/cases/8` | `explicit-selection-injects-without-any-keyword` | `unexecuted` | unexecuted |
| `/scenarios/T121-01/cases/9` | `miss-continues-without-injection-or-audit` | `passed` | passed |
| `/scenarios/T121-02/cases/0` | `preference-endpoint-rejection-matrix` | `passed` | passed |
| `/scenarios/T121-02/cases/1` | `explicit-outside-closure-hard-409` | `409` | incomplete |
| `/scenarios/T121-02/cases/2` | `out-of-closure-preference-skips-and-audits-run-proceeds` | `passed` | passed |
| `/scenarios/T121-02/cases/3` | `delete-idempotent-and-audited` | `passed` | passed |
| `/scenarios/T121-02/cases/4` | `unpublished-required-dependency-refuses-the-run` | `409` | incomplete |
| `/scenarios/T121-02/cases/5` | `required-dependency-made-invisible-refusal` | `unexecuted` | unexecuted |
| `/scenarios/T121-03/cases/0` | `projection-carries-identity-and-availability-only` | `passed` | passed |
| `/scenarios/T121-03/cases/1` | `bad-shapes-refused-before-any-wire-traffic` | `passed` | passed |
| `/scenarios/T121-04/cases/0` | `model-echo-T121_CONTENT_V1` | `unexecuted` | unexecuted |
| `/scenarios/T121-04/cases/1` | `runtime-stream-observation` | `passed` | passed |
| `/scenarios/T121-04/cases/2` | `preference-rewrite-and-v2-publication-never-drift-the-running-run` | `passed` | passed |
| `/scenarios/T121-04/cases/3` | `model-echo-T121_CONTENT_V2` | `unexecuted` | unexecuted |
| `/scenarios/T121-04/cases/4` | `new-run-follows-the-rewritten-preference-and-v2` | `passed` | passed |

## 未执行依赖原文

以下内容逐字取自原始 JSON dependency 值；保留其历史套件覆盖声明，只证明当时如何解释未执行，不证明该声明已验证，也不抵消必需安装场景。

`/scenarios/T121-01/cases/3/dependency`，`ui-edit-put-relays-five-fields`

```text
The SkillSection re-mounts on every Server projection refresh, detaching the preference controls mid-interaction (5 retry attempts recorded). The PUT contract is asserted server-side above (204 + skill_trigger_preference_updated audit) and the UI button relays the identical fixed IPC channel pinned by the security guardrail tests.
```

`/scenarios/T121-01/cases/5/dependency`，`server-bounds-refusal-surfaces-without-drift`

```text
The UI walk races the projection refresh (controls detach mid-interaction); the identical bounds contract is asserted through the API (422 + unchanged stored row) and the UI button relays the same fixed IPC channel pinned by the security guardrail tests.
```

`/scenarios/T121-01/cases/6/dependency`，`keyword-restore-after-refused-save`

```text
Same projection-refresh race family; the stored keywords already equal T121_HIT (asserted above), so there is nothing left to restore.
```

`/scenarios/T121-01/cases/7/dependency`，`preference-hit-real-model-run`

```text
The model provider answered ReadTimeout inside the 120s budget (environment latency); the injection contract is proven by the archived selection snapshot and the applied audit, asserted below.
```

`/scenarios/T121-01/cases/8/dependency`，`explicit-selection-injects-without-any-keyword`

```text
The explicit-selection run ended error on the model-provider/environment path (ReadTimeout or interruption family, runId 68fa6b2e-26c0-4fef-9a75-2909a68fa2c4, modelError "model provider error"); the injection contract for this leg is proven by the archived selection snapshot of the hit run.
```

`/scenarios/T121-02/cases/5/dependency`，`required-dependency-made-invisible-refusal`

```text
Driving a required closure dependency invisible needs a visibility reduction on a resource the runner can see; every resource in this fixture is the runner's own (registered accounts get no department), visibility expansion needs platform approval, and resources have no delete endpoint — the A/B user API cannot reach that state. The rule itself is unchanged existing closure behavior pinned by the Server suite (same audit family as the 409 above).
```

`/scenarios/T121-04/cases/0/dependency`，`model-echo-T121_CONTENT_V1`

```text
LocalSandboxProvider fixture does not mount run-skill-views into the model tool roots (/mnt/skills); the model was asked to read the mounted skill and could not. Docker sandbox deployments mount the view.
```

`/scenarios/T121-04/cases/3/dependency`，`model-echo-T121_CONTENT_V2`

```text
LocalSandboxProvider fixture does not mount run-skill-views into the model tool roots (/mnt/skills); the model was asked to read the mounted skill and could not. Docker sandbox deployments mount the view.
```

## 失败、缺口与复验

- 外层命令退出 `1`；原命令步骤、起止和错误在 command.json。Windows PowerShell 编码缺陷由 [Desktop #43](https://github.com/Orbit-Crew/iDeer-Desktop/issues/43) 跟踪，须以新轮退出码和完整步骤证明修复。
- 本轮缺失文件为 无 request-summary / server-source-files 缺件。文件存在不自动证明内容充分或已净化。
- 安装/UI/真实跨仓复验本次为 unexecuted；对应执行入口、补件要求和阻塞缺陷见[复验清单](../issue-171/recheck.md)。不得用计划、未来轮次或其他候选分层套件替代。
