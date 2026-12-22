---
id: docs-identity-resolution
kind: reference
status: current
owner: repository maintainers
scope: deterministic Skill/Agent catalog identity resolution rules — field priority, case/whitespace normalization, cross-field collision behavior, derived invocation identity and canonical keys, and the backend slash-activation boundary
last-verified: 2026-12-22
verified-against: 3741b7a1c6eeded66d4642cf0369997460dc779a
---

# Skill / Agent 身份解析规则

> audience: developers, maintainers<br>
> status: current<br>
> owner: repository maintainers<br>
> last-verified: 2026-12-22<br>
> canonical-path: `docs/identity-resolution.md`

本文记录 iDeer 前端目录身份解析的确定性规则：一个引用（reference）如何在 `resource_id`、`slug`、`name` 三个身份字段上被解析到唯一记录，以及跨字段身份碰撞（例如一个 skill 的 `name` 等于另一个 skill 的 `slug`、单条记录 `slug == resource_id`）时的行为。全部结论以 develop tip `3741b7a1c`（PR #227 收拢 Agent identity module 之后的候选）的代码核实为准；本文只描述现有行为，不定义新规则，也不代表行为应然。锁定这些行为的回归测试见[验证](#验证)一节。同名技能的更早历史记录（public/custom 类别组合键机制）见 [SKILL_NAME_CONFLICT_FIX.md](SKILL_NAME_CONFLICT_FIX.md)（archived，所述机制已不存在）。

## 代码入口与消费者

Skill 身份模块：[frontend/src/core/skills/identity.ts](../frontend/src/core/skills/identity.ts)

- `resolveSkill` / `resolveSkills` / `skillMatchesReference`：目录解析与匹配谓词。
- `skillInvocationName`：slash 调用身份（composer 线格式的前导 `/name`）。
- `skillIdentityKey`：规范身份键（去重与稳定渲染键）。

已核实的主要消费者：[core/skills/slash.ts](../frontend/src/core/skills/slash.ts) 的 `resolveSlashSkillDisplay`（`fields: ["slug", "name"]` + `enabledOnly`，resource_id 不作为 slash 引用）；[core/skills/selection.ts](../frontend/src/core/skills/selection.ts) 的 `offerableSkills`（`skillMatchesReference` 准入）、`matchSkills`（`skillInvocationName` 生成建议行）与 `fromDraft`（`resolveSkill` + `enabledOnly` 恢复芯片）；`core/scenarios/binding.ts`、`components/workspace/scenario/task-chip-bar.tsx`、`core/agents/badges.ts`（场景芯片与 Agent 技能徽章解析）；Agent 编辑页（`skillIdentityKey` 作 allowlist 规范键与稳定渲染键，`skillMatchesReference` 做选中匹配）；工作区聊天页只用 `resolveSkill` 解析所选场景芯片技能，不使用 `skillIdentityKey`。

Agent 身份模块：[frontend/src/core/agents/identity.ts](../frontend/src/core/agents/identity.ts)（PR #227 将散落解析收拢至此，纯收拢、不改规则）

- `agentInvocationName` / `agentMatchesInvocation` / `resolveAgentByInvocation`：组合调用身份（路由、场景 pill、导出文件名）。
- `agentMatchesReference` / `resolveAgent`：任一身份字段的目录解析。

已核实的主要消费者：`core/scenarios/descriptions.ts::findAgentForPill`（委托 `resolveAgentByInvocation`）；工作区聊天页的 `selectedAgent`（`resolveAgentByInvocation`）与新会话 URL 初始化（`resolveAgent` + `agentInvocationName`，未知引用回退原始字符串）；Agent 详情页的聊天链接与导出文件名、Agent 卡片的聊天身份（均为 `agentInvocationName`）。

## Skill：身份字段与规范化

- 身份字段为 `resource_id`、`slug`、`name`；默认匹配优先级 `["resource_id", "slug", "name"]`，`fields` 选项可覆盖顺序或取子集。
- 规范化对引用与记录字段同等生效：先 `trim()`，再 `toLowerCase()`。
- 引用为空串、纯空白或 null/undefined 时没有规范化值，永不匹配任何记录（`resolveSkill` 返回 `null`，`skillMatchesReference` 返回 `false`）。
- 记录的空白/缺失字段规范化为"无值"，永不匹配任何非空引用。
- 比较是规范化后的全串相等；`__proto__`、`constructor` 等原型链键按普通字面值处理，无特殊语义。

## Skill：解析顺序与碰撞行为（resolveSkill）

解析是双层循环，这是碰撞确定性的唯一来源：外层按优先级遍历身份字段（默认 resource_id → slug → name），内层按目录顺序扫描候选，返回该字段层第一个命中的记录。因此：

- **字段优先级压过目录顺序**：引用命中记录 A 的 `slug` 又命中记录 B 的 `name` 时，A 获胜，即使 B 在目录中更靠前。
- **同一字段层内目录顺序定胜负**：多条记录命中同一字段时返回第一条。
- **不报歧义、不抛错**：碰撞时静默返回确定性首命中；无命中返回 `null`。
- `enabledOnly: true` 在字段分层**之前**过滤候选（仅 `enabled === true` 的记录参与，缺失 `enabled` 字段的记录被排除），因此禁用记录在高层字段命中时，默认仍获胜；`enabledOnly` 下则让位于低层字段命中的启用记录。
- `resolveSkills` 逐引用调用 `resolveSkill`，丢弃无命中项，保持引用顺序，最后按 `skillIdentityKey` **先见先留**去重——两个不同引用解析到共享同一规范身份键（如同一 `resource_id`）的两条记录时，收敛为最先出现的那条。

### 跨字段碰撞场景速查

以下结果均在"引用值 V 规范化后同时出现在多个字段"时成立：

| 碰撞场景 | 确定性结果 |
| --- | --- |
| A 的 `name` == B 的 `slug` | B 获胜（slug 层先于 name 层，与目录顺序无关） |
| A 的 `slug` == B 的 `resource_id` | B 获胜（resource_id 层最先扫描，与目录顺序无关） |
| 单条记录 `slug` == 自身 `resource_id` | 该记录唯一可解析；`skillIdentityKey` 取 `resource_id` 值 |
| 碰撞值仅大小写/空白不同 | 两侧规范化后按上述分层判定；slug 层仍先于 name 层 |
| 高层字段被禁用记录命中 | 默认获胜；`enabledOnly` 下该记录先被过滤，低层启用记录获胜 |

## Skill：调用身份与规范键

- `skillInvocationName(skill)`：`trim(slug) || trim(name)`——空白/空 slug 按 falsy 回退到 name；保留大小写；两者皆空白返回 `""`。它是 composer 的 slash 线身份（`selection.ts::submitTextFor` 生成前导 `/name `）。
- `skillIdentityKey(skill)`：`trim(resource_id) || trim(slug) || trim(name)`；保留大小写；全空白返回 `""`。它是 `resolveSkills` 的去重键，也是列表与编辑页的稳定渲染键。
- 与解析的不对称：解析不区分大小写且 trim，而这两个派生值保留大小写。调用身份只用于生成线格式；引用能否解析回原记录由 `resolveSkill` 的规范化规则决定（碰撞无关目录中可往返）。

## Agent：组合调用身份与任一字段解析

Agent 模块（PR #227 收拢）与 Skill 模块的规则不同，以下差异全部为现有设计并被测试锁定：

- `agentInvocationName(agent)`：`slug ?? name` 按原值保留——**不 trim、不大小写折叠**；空串 slug 是一个值而非缺失字段（与 Skill 侧 `||` falsy 回退对照）。
- `resolveAgentByInvocation` / `agentMatchesInvocation`：对组合身份做精确比较；返回列表中第一条相等的记录；**记录带 slug 时其 `name` 不是引用形式**（组合身份已解析为 slug）。
- `resolveAgent` / `agentMatchesReference`：在 `resource_id`/`slug`/`name` 任一字段匹配；精确比较；**record-first**——目录中第一条在任一字段携带该引用的记录获胜，即目录顺序压过字段优先级（与 Skill 解析器的字段分层相反）。
- 空串引用 `""` 是字面值：可命中空串 slug 的记录；`null`/`undefined` 永不匹配；无命中返回 `undefined`。

### 跨字段碰撞行为（Agent）

| 碰撞场景 | 确定性结果 |
| --- | --- |
| A 的 `name` == B 的 `slug`（A 无 slug） | 两条记录组合身份相同：`resolveAgentByInvocation` 按目录顺序定胜负；`resolveAgent` 同样 record-first |
| A 的 `resource_id` == B 的 `slug` | `resolveAgent` 由目录顺序决定（任一字段、首条记录），无字段优先级 |
| 单条记录 `slug` == 自身 `resource_id` | 两条解析路径均确定性命中该记录；调用身份取该值 |
| 引用与字段值仅大小写/空白不同 | 无规范化，不匹配（`undefined`/无命中） |

## Skill 与 Agent 模块差异对照

| 维度 | Skill 模块 | Agent 模块 |
| --- | --- | --- |
| 规范化 | trim + 小写（引用与记录两侧） | 无，原值精确比较 |
| 优先级模型 | 字段分层（resource_id → slug → name），层内目录顺序 | record-first（目录顺序），无字段优先级 |
| 空值回退 | `\|\|` falsy：空/空白 slug 回退 name | `??` nullish：空串 slug 是值 |
| 空引用 | `""`/纯空白永不匹配 | `""` 是字面值，可匹配空串 slug |
| 无命中返回 | `null` | `undefined` |

这些差异由两个模块的回归测试分别锁定（PR #227 的提交说明明确"不新增、不删除、不改变任何身份规则"）。本文如实记录，不提议统一。

## 边界：后端运行时 slash 激活

本文的目录解析不是唯一的技能名解析入口。后端运行时 slash 激活 [resolve_slash_skill](../backend/packages/harness/deerflow/skills/slash.py) 是独立 seam：它对 `name` 字段做**精确比较**（`candidate.name == reference.name` 且 `enabled`），返回首个命中；其后端 `Skill` 模型只有 `name`，没有 `slug`/`resource_id` 字段，因此该 seam 不存在跨字段分层，也不做 trim/大小写规范化。两端的 slash 语法与保留命令由共享夹具 [contracts/slash_skill_contract.json](../contracts/slash_skill_contract.json) 锁定（前端 [slash-contract.test.ts](../frontend/tests/unit/core/skills/slash-contract.test.ts)，后端 [test_slash_skill_contract.py](../backend/tests/contracts/test_slash_skill_contract.py)）。

因此，当目录中存在"A 的 name == B 的 slug"这类碰撞时，同一引用 `/V` 在两个入口可能解析到不同记录：前端目录解析器按字段分层返回 B，后端 slash 激活按 name 精确匹配命中 A。这是两个入口各自现有规则的状态；item 44 如实记录，不作改动。

## 验证

回归测试（锁定本文核实基线的行为）：

- [frontend/tests/unit/core/skills/identity.test.ts](../frontend/tests/unit/core/skills/identity.test.ts)：Skill 基础语义——三字段命中、trim/大小写规范化、字段优先级、同层目录顺序、`enabledOnly`、去重、原型键安全。
- [frontend/tests/unit/core/skills/identity-cross-field.test.ts](../frontend/tests/unit/core/skills/identity-cross-field.test.ts)：item 44 新增的 Skill 跨字段碰撞——name==slug、slug==resource_id、单记录 slug==resource_id、大小写/空白碰撞、`enabledOnly` 跨层、空白字段、跨字段去重收敛、碰撞无关目录往返。
- [frontend/tests/unit/core/agents/identity.test.ts](../frontend/tests/unit/core/agents/identity.test.ts)：Agent 基础语义（PR #227 收拢时锁定）。
- [frontend/tests/unit/core/agents/identity-cross-field.test.ts](../frontend/tests/unit/core/agents/identity-cross-field.test.ts)：item 44 新增的 Agent 跨字段碰撞——混合调用形式、record-first 任一字段、精确比较语义、单记录 slug==resource_id。

聚焦运行：

```
cd frontend && pnpm vitest run \
  tests/unit/core/skills/identity.test.ts \
  tests/unit/core/skills/identity-cross-field.test.ts \
  tests/unit/core/agents/identity.test.ts \
  tests/unit/core/agents/identity-cross-field.test.ts
```

配套一致性套件（消费者侧 API 契约）：`frontend/tests/unit/core/skills/identity-consumers.test.ts` 与 `frontend/tests/unit/core/agents/identity-consumers.test.ts`。