---
name: fault-zeroing
description_zh: 基于资料完成故障归零分析、故障树构建和归零报告编制
description: 基于文件资料完成归零排故、故障树构建、底事件评估和生成归零报告
allowed-tools:
  - ls
  - glob
  - grep
  - read_file
  - read_document
  - write_file
  - str_replace
  - present_files
  - task
  - ask_clarification
  - list_uploaded_files
  - analyze_code_evidence
  - read_binary_hex
  - code_interpreter
  - read_dat
  - parse_dat
  - start_zeroing_run
  - confirm_zeroing_run
  - check_zeroing_run
---

# 归零排故工作流

## 工作目标

基于用户上传的问题描述、日志、试验记录、设计资料、历史案例和报告模板，完成故障树构建、底事件评估、根因归因、验证计划和 Markdown 归零报告的生成。

## 输入资料读取规则

1. 先确认顶事件、故障现象、发生条件、影响范围和已有资料清单。
2. 优先读取 `/mnt/user-data/uploads/`，其次读取 `/mnt/user-data/workspace/`。配置在 `sandbox.mounts` 中的挂载目录（如 `/mnt/eval-case/`）同样可读：把挂载下的子目录作为资料目录传入即可，其中的 `.docx`/`.pdf` 等办公文档也可用 `read_document` 打开。
3. 不确定文件位置时，先用 `glob` 获取目录结构，再用 `grep` 定位关键词。
4. 按文件格式选择读取方式：
   - `.doc` / `.docx` / `.pdf` / `.xls` / `.xlsx` / `.ppt` / `.pptx`：调用 `read_document` 工具转 Markdown 后读取（分段读取，遇截断标记用 `page_range` 或分段继续）。`read_document` 返回转换失败错误时按失败契约处理并如实记录，不得猜测内容。
   - `.md` / `.txt` / `.log` 等纯文本：直接用 `read_file` 读取。
   - `.c` / `.h` / `.cpp` 等源码文本：直接用 `read_file` 读取（工具自动识别 UTF-8 / GB18030，GBK 兼容），中文注释乱码或读取报错时不要让用户重传，先换 `grep` 按英文关键词定位再分段读。
   - `.dat` 遥测文件：调用 `read_dat` 裸读或结构摸底，依据遥测格式文档起草 Frame Layout Spec（帧布局参数）后用 `parse_dat` 解帧；解出的数值默认按待验证级（pending_verification）对待（见 `references/evidence_rules.md`）。
5. 文档读取后检测空文本与工具错误：`read_document` 返回 JSON 错误（文件不存在、转换失败、疑似扫描件等）时，必须记录文件名、精确路径和错误原因，不得把错误 JSON 当作文档内容或猜测内容。对关键资料先调用 `ask_clarification`，向用户提供三种选择：补传/重试后继续、以待验证状态继续、停止分析；在用户确认前不得输出已确认根因或“已归零”结论。用户选择继续时，相关证据、底事件和根因只能标为 `pending_verification`，并写入遗留风险。非关键资料可记录缺失后继续。
6. 长文档按章节或行号范围读取，不一次性吞入无关内容。
7. 缺少关键输入时调用 `ask_clarification`，不得用假设替代资料。
8. 即使用户只给出一句“做归零排故分析”，也要主动盘点上传目录，把盘点到的文件经 `start_zeroing_run` 参数声明后发起正式 Run，不要求用户补写详细 prompt（见「运行入口边界」）。
9. 资料覆盖矩阵必须逐项检查结果契约声明的全部资料类别（类别清单以 `/mnt/skills/fault-zeroing/references/result_contract.md` 的「资料覆盖类别」为准）。缺失项必须同时写入报告“输入资料”和“遗留风险”。
10. `06_expected_analysis.md`、`*_expected_analysis.md` 等验收参考文件只可用于人工验收，不得作为底事件、根因或报告结论的证据来源。

## 代码证据包规则

检测到运行上下文中的服务端代码证据包时，先用 `glob` 枚举，再用 `grep` 检索并用 `read_file` 按行号分段读取 `/mnt/user-data/code-evidence/<package_id>/source`，直接分析已展开源码；同时必须回到 `/mnt/user-data/uploads/` 盘点并读取同一消息中的 PDF、Office 文档和其他普通证据，不能因为存在代码包而跳过它们。文档使用 `read_document`，源码使用 `read_file`。`read_file`、`grep` 在全路径自动识别 UTF-8、UTF-8 BOM 和 GB18030（兼容 GBK），命中 GB 编码时输出带 `[encoding: GB18030]` 前缀。禁止要求用户在本地解压或重新上传，也不要尝试读取原始 ZIP。原始 ZIP、manifest 和源码树均为当前线程私有、只读证据。

- C/C++：递归阅读源码、关联日志，并可调用 `analyze_code_evidence` 使用受限的固定扫描器；不得传入自定义路径、命令或参数。
- Python：递归阅读源码并可调用 `analyze_code_evidence` 使用 Ruff 与 Bandit 固定扫描器；不执行代码、不安装依赖，也不传入自定义命令或参数。
- 混合语言包：对 C/C++ 和 Python 分别运行对应扫描器；依据返回的 `languages` 和 `scanner_status` 报告覆盖范围。扫描器不可用、跳过或超时时如实说明，不得将未扫描表述为无告警。
- 其他文本源码：按只读源码证据处理，并在证据台账中保留文件路径与定位信息。

## 证据处理规则

执行前读取 `references/evidence_rules.md`。每条关键结论必须包含 evidence id 或明确资料来源，来源至少包含文件路径；能定位行号时写明行号或章节名。把内容区分为事实、推断、假设、待验证项。证据台账是证据评估和报告结论的唯一 evidence id 来源；演绎建树不读取证据台账，证据提取与演绎建树的执行关系由 Workflow V2 图和节点文件访问策略控制。底事件、根因和报告结论不得引用证据台账之外的 evidence id。

## 运行入口边界（聊天二分规则）

- 概念解释、方法答疑和有限编辑（改措辞、改格式、局部重写）保持普通对话交互，不得发起 Run；只有用户明确发起真实归零分析时才进入执行。
- 用户提出真实归零分析请求（给出问题/现象并期望产出归零报告）时，必须调用 `start_zeroing_run` 把请求转正为正式 Run，并通过参数声明会话中的证据（`upload_paths` 上传文件、`code_package_id` 代码证据包）；系统会把声明的证据物化进 Run 工作区并以输入快照哈希绑定。禁止在聊天里内联产出五件套。即使用户只给出一句“做归零排故分析”，也要先盘点上传目录，再把盘点到的文件经参数声明后发起，不要求用户补写详细 prompt。
- 发起后按工具返回驱动闭环：
  - `queued`：告知用户分析已发起并附运行详情链接（`detail_url`）；
  - `paused`：用 `ask_clarification` 呈现三选一（补传缺失材料 / 缺侧继续 / 停止）；用户选择继续时调用 `confirm_zeroing_run` 回传发起时返回的 `input_snapshot_hash`；确认后新增材料会改变快照哈希并被拒绝确认，需要重新向用户确认；
  - 之后用 `check_zeroing_run` 查询进度：Run 完成（含 `pending_verification` 披露性完成）时五件套产物自动送回会话展示；契约违规时把违规摘要与产物链接回传给用户，用户修正材料后重新发起。
- 真实归零分析与工作流入口共用同一执行内核（`app.agentplatform.fault_zeroing.kernel`）：相同输入从任一入口发起实际归零 Run 时，使用相同的输入快照、证据规则、阶段策略和 Result Contract 版本，得到语义等价的结构化结果。
- 单侧证据（仅文档或仅代码证据包）继续的 Run 仍为 hybrid 模式，必须在资料覆盖矩阵和遗留风险中按 `/mnt/skills/fault-zeroing/references/result_contract.md` 的「证据缺失侧披露短语」原样披露缺失侧，Result Contract 会强制校验该披露。
- 结构化最终产物的完成判定以 Result Contract 为准（版本 `1.0.0`），`pending_verification` 是完整的披露性完成状态，不等同于根因已确认。

## 故障树构建规则

1. 顶事件必须来自用户问题或资料原文。
2. 中间事件用于表达故障传播链、功能失效链或条件组合。
3. 底事件必须可验证，避免把笼统原因写成底事件。
4. 对每个底事件记录 `id`、`name`、`description`、`parent_ids`、`evidence_ids`、`probability`、`probability_basis`、`confidence`、`status`、`verification_suggestion`。
5. 证据不足时，`probability` 填 `null`，`confidence` 填 `low`，`status` 填 `to_verify`。
6. `fault_tree.json` 必须符合 `templates/fault_tree.schema.json`。不确定字段也要保留键名并填 `null`、空数组或“待验证”说明。
7. `verification_plan` 每项必须包含 `id`、`target_id`（引用其指向的底事件或根因 id）、`item`、`method`、`expected_result`、`status` 六个字段；`status` 枚举为 `pending` / `in_progress` / `passed` / `failed` / `blocked`（新验证项用 `pending`）。注意与底事件/根因的 `status` 枚举（`confirmed` / `rejected` / `to_verify` / `not_applicable`）区分，不要混用。

## 底事件评估规则

使用“证据强度 + 机理一致性 + 反证情况 + 复现实验情况”形成概率判断。没有行业统计、历史频次或专家打分表时，不得给出精确数值概率，只给出高/中/低倾向和置信度。

## 输出规则

**运行模式作用域**：当 system prompt 中出现「运行模式：工作流节点」一节时，以该节的「当前阶段指令」为准，只产出本节点指令声明的文件，不得越权补写其他阶段的产物；`write_file` 被拒绝时不要更换路径重试。下述文件级要求仅约束工作流节点产出的对应文件。

聊天入口不内联产出五件套：真实归零分析经 `start_zeroing_run` 发起正式 Run，Run 完成后由 `check_zeroing_run` 把结果契约「五件产物清单」（`/mnt/skills/fault-zeroing/references/result_contract.md`）所列的五件套产物复制回会话展示（`present_files` 通道）。不在对话中直接散落文件路径冒充交付。

工作流节点产出的报告与图形仍须满足：

1. 报告章节以 `/mnt/skills/fault-zeroing/references/result_contract.md` 的「报告章节」清单为准。
2. 根因结论至少引用一条 A/B 级证据；否则必须写“待验证”。
3. 数值概率必须有统计、历史频次或专家打分依据；没有依据时 `probability` 保持 `null`。
4. `zeroing_report.md` 的顶事件、主根因和待验证项必须与 `fault_tree.json` 一致。
5. SVG 只使用内联 `<svg>`、`<rect>`、`<line>`、`<text>` 等静态元素，不写脚本和外链资源，不包含远程图片或动态交互代码。`fault_tree.svg` 展示顶事件、中间事件、底事件、逻辑门和底事件状态；`analysis_process.svg` 展示 `/mnt/skills/fault-zeroing/references/result_contract.md`「分析阶段标记」所列的分析链路。
6. 报告必须显式包含 `/mnt/skills/fault-zeroing/references/result_contract.md`「报告关键短语」所列的关键短语。
7. 报告必须包含 `/mnt/skills/fault-zeroing/references/result_contract.md`「阶段职责说明」所列的职责说明，且不得出现该节禁止的反义声明。
8. 产物落盘后可提示用户运行离线 validator：`python /mnt/skills/fault-zeroing/scripts/validate_fault_zeroing_outputs.py --outputs-dir <产物目录>`。
