# Dify 风格应用模型接入手册

> audience: operators, developers<br>
> status: current<br>
> owner: models 域维护者<br>
> last-verified: 2026-12-22<br>
> canonical-path: `docs/manual/dify-app-model-enablement.md`

> **适用版本**: develop ≥ PR #231 合入后（PATCH-045 适配器已外移出 harness，`use:` 路径同步更新）  
> **更新日期**: 2026-12-22

---

## 目录

- [1. 概述](#1-概述)
- [2. 背景与协议差异](#2-背景与协议差异)
- [3. 前置条件](#3-前置条件)
- [4. 启用步骤](#4-启用步骤)
- [5. 使用须知](#5-使用须知)
- [6. 故障排查](#6-故障排查)
- [7. 变更与治理](#7-变更与治理)
- [8. 参考](#8-参考)

---

## 1. 概述

本手册说明如何把一个 **Dify 风格的应用级对话服务**（如临空智言平台上的
「档案全文智能检索」Chatflow 应用）接入 iDeer，使其像普通 LLM 一样出现在
平台模型选择器中。

这类服务暴露的不是裸模型接口，而是 `POST {base_url}/chat-messages` 应用
端点。平台通过 `app.agentplatform.models.dify_app_provider:DifyAppChatModel` 适配
器完成协议翻译。接入完全由配置驱动，**默认不加载**：只有运营在
`config.yaml` 显式登记后才会实例化。

技术细节见 [`backend/docs/CONFIGURATION.md`](../../backend/docs/CONFIGURATION.md)
的 "App-level chat APIs (Dify-style)" 小节；本手册面向操作者，给出完整
启用流程与边界说明。

## 2. 背景与协议差异

「为什么不能像 OpenAI 兼容端点那样只加一行配置」——两套协议的能力面
不同，适配器做了如下映射：

| iDeer 模型层期望 | Dify 应用 API 实际提供 | 适配器行为 |
|---|---|---|
| 传入完整消息列表 | 单条 `query` 字符串 | 全量历史压平为角色标注文本（`[系统]`/`[用户]`/`[助手]`/`[工具:*]`） |
| 按 `conversation_id` 恢复会话 | 远端自持会话状态 | 不传 `conversation_id`，保持无状态，兼容 Run/Thread 恢复与分支 |
| 流式 token 输出 | Dify SSE 事件流 | `message`→chunk；`message_end` usage→`usage_metadata`；`error`→`RuntimeError`；workflow/node/ping 忽略 |
| `Authorization: Bearer` | Bearer + 自定义 `X-Email` 头 | 两个头都拼装，`user` 字段按 `dify_user`→`email`→`"deerflow"` 解析 |
| blocking 或 streaming | blocking 有 100s 截断 | 内部固定 streaming，`_generate` 聚合流 |
| function calling / 视觉 | 无 | `bind_tools` 告警并忽略工具；非文本内容块丢弃 |

## 3. 前置条件

1. **版本**：代码合入 PR #231 及之后（适配器已外移出 harness；模型本身最初由 PR #181 引入）。
2. **凭据**（在临空智言平台获取）：
   - 应用「访问 API」页面的**访问密钥**（API Key）；
   - 平台**成员账号邮箱**（`X-Email` 头必填）。
3. **网络**：运行 iDeer 后端的机器可达 `https://10.20.10.88`（内网自签名
   证书部署）。
4. 密钥保管纪律：密钥只放未跟踪的本地 `.env`，**不得提交进仓库**（服务端
   保管原则，见平台开放接口说明）。

## 4. 启用步骤

### 第 0 步：预检凭据与连通性

先在终端手动验证密钥可用，同时确认后端机器能通内网地址：

```bash
export DIFY_APP_API_KEY='app-xxxx'   # 换成真实密钥
export DIFY_APP_EMAIL='you@example.com'
curl -sk https://10.20.10.88/v1/chat-messages \
  -H "Authorization: Bearer $DIFY_APP_API_KEY" \
  -H "X-Email: $DIFY_APP_EMAIL" \
  -H 'Content-Type: application/json' \
  -d '{"inputs": {}, "query": "测试", "response_mode": "streaming", "user": "precheck"}' | head -5
```

看到 `data: {"event": "message"...}` 流即凭据有效。

### 第 1 步：写入本地 `.env`

编辑仓库根 `.env`（已 gitignore），追加：

```bash
DIFY_APP_API_KEY=app-xxxx            # 应用访问密钥
DIFY_APP_EMAIL=you@example.com       # 平台账号邮箱
```

> **注意**：`config.yaml` 里以 `$` 引用的环境变量在**缺失时会直接导致后端
> 启动失败**（fail-fast 设计）。变量名必须与 config 引用完全一致。
> 后端经 `app_config.py` 的 `load_dotenv()` 自动加载仓库根 `.env`。

### 第 2 步：在 `config.yaml` 登记模型

在 `models:` 列表下追加（完整注释示例见
[`config.example.yaml`](../../config.example.yaml)）：

```yaml
  - name: linkong-archive-qa
    display_name: 档案全文智能检索
    description: 临空智言 chatflow 应用（RAG 档案检索问答），不支持工具调用
    use: app.agentplatform.models.dify_app_provider:DifyAppChatModel
    model: linkong-archive-qa        # 仅作元数据标签，进 response metadata
    base_url: https://10.20.10.88/v1
    api_key: $DIFY_APP_API_KEY
    email: $DIFY_APP_EMAIL           # X-Email 头，该部署必填
    verify_ssl: false                # 内网自签名证书，必须关闭校验
    timeout: 300.0                   # SSE 单块读超时（非总时长）
    inputs: {}                       # 应用对话变量，按需填
    supports_thinking: false
    supports_vision: false
    supports_reasoning_effort: false
```

字段说明：

- `use`：指向适配器类，模型工厂经 `use:` 反射实例化，无需改代码；
- `inputs`：Dify 应用的用户输入表单变量，可调 `GET {base_url}/parameters`
  查询该应用定义了哪些变量；
- `dify_user`（可选）：覆盖请求体 `user` 标识，默认取 `email`；
- 能力位保持 `false`：声明与实际不符会误导上层 Agent 派发它做工具调用或
  图像理解。

### 第 3 步：重启 Gateway

```bash
make dev        # 或日常启动方式
```

**必须重启**：仅已存在模型的运行时字段（如 `max_tokens`）支持热加载，
新增模型条目需重启生效。

### 第 4 步：验证

```bash
# 1) 环境体检
make doctor

# 2) 确认模型已注册（应能看到 linkong-archive-qa）
curl -s http://localhost:8001/api/models | python3 -m json.tool | grep -A 3 archive
```

打开前端聊天页，模型选择器出现「档案全文智能检索」；选中后发送一条真实
问题（如档案检索类提问），应看到流式回答，回答结尾的引用与用量随
`message_end` 事件计入。

## 5. 使用须知

| 场景 | 实际行为 |
|---|---|
| 单轮提问 | 基本等价于直接调用该应用 |
| 多轮对话 | 每轮把 iDeer 侧全部历史压平进 `query`，不传 `conversation_id`，远端不持有会话状态 |
| 主聊天 Agent | Lead Agent 仍绑定工具，但该模型不发起工具调用，Agent 退化为直接回答（启动日志有一条忽略工具的 warning） |
| System prompt | 会被拼进 `query`，但应用自带 RAG 编排提示词，不保证遵循 iDeer 侧指令 |
| Token 统计 | 取自 `message_end` 的 usage，计费面板正常计入 |
| 不支持 | 工具调用、图像/文件理解、thinking 模式、内容审查替换事件（`message_replace` 记日志跳过）、`retriever_resources` 结构化透出 |

## 6. 故障排查

| 现象 | 原因与处理 |
|---|---|
| 启动报 missing environment variable | `.env` 变量名与 config 引用不一致，或 `.env` 不在仓库根 |
| 启动报 `DifyAppChatModel requires an api_key` | config 条目 `api_key` 为空串，检查 `$` 引用是否被写成字面量 |
| SSL 证书错误 | `verify_ssl` 未设 `false` |
| 长回答中途断开 | 调大 `timeout`（单块间隔超时；流式下一般不会触发） |
| 401 / 400 `provider_not_initialize` | 密钥无效，或 `X-Email` 不是有效平台账号 |
| 模型不出现在选择器 | 未重启 Gateway；或 `GET /api/models` 未返回该条目（检查 config 条目缩进） |

## 7. 变更与治理

- 2026-12-22，PR [#231](https://github.com/Orbit-Crew/iDeer/pull/231) 将适配器
  外移出 harness（**PATCH-045 退役**）：文件现为
  `backend/app/agentplatform/models/dify_app_provider.py`，属平台应用代码而非
  上游差异；[`UPSTREAM_PATCH_LEDGER.md`](../../UPSTREAM_PATCH_LEDGER.md) 中的
  登记已同步退役（见 2026-12-22 巡检记录），原「移除条件」（上游提供等价
  Dify 应用级 chat model 适配器时迁移 config `use:` 指向并删除补丁）随之
  失效，无需再按上游补丁口径维护；
- config `use:` 指向新路径
  `app.agentplatform.models.dify_app_provider:DifyAppChatModel`，启用无需任何
  补丁登记。注意 PR #231 合入前的 develop 上该路径尚不存在（适配器仍在
  harness 内、使用旧 `use:` 路径），照抄本手册会在模型工厂导入阶段失败；
- 下线该模型：从 `config.yaml` 删除对应条目并重启 Gateway 即可，无需回滚
  代码。

## 8. 参考

- 协议与配置细节：[`backend/docs/CONFIGURATION.md`](../../backend/docs/CONFIGURATION.md)
- 配置示例：[`config.example.yaml`](../../config.example.yaml)（`models:` 段 "Dify-style app service API" 注释块）
- 环境变量：[`.env.example`](../../.env.example)
- 合入记录：PR [#181](https://github.com/Orbit-Crew/iDeer/pull/181)
