---
id: backend-docs-summarization
kind: reference
status: current
owner: repository maintainers
scope: conversation summarization: summarization config keys, trigger and keep policies, compaction flow, and middleware position
last-verified: 2026-10-04
verified-against: worktree docs/agent-doc-disclosure @ 3811ef515
---

# Conversation Summarization

iDeer includes automatic conversation summarization to handle long conversations that approach model token limits. When enabled, the system automatically condenses older messages while preserving recent context.

## Overview

The summarization feature uses the local `DeerFlowSummarizationMiddleware` (`packages/harness/deerflow/agents/middlewares/summarization_middleware.py`, a subclass of LangChain's `SummarizationMiddleware`) to monitor conversation history and trigger summarization based on configurable thresholds. When activated, it:

1. Monitors message token counts in real-time
2. Triggers summarization when thresholds are met
3. Keeps recent messages intact while summarizing older exchanges
4. Maintains AI/Tool message pairs together for context continuity
5. Injects the summary back into the conversation

## Configuration

Summarization is configured in `config.yaml` under the `summarization` key:

```yaml
summarization:
  enabled: true
  model_name: null  # Use default model or specify a lightweight model

  # Trigger conditions (OR logic across list entries - any entry triggers summarization)
  # Default policy: 50% of context_window with a 64K floor:
  #   effective threshold = max(int(context_window * value), min_tokens)
  trigger:
    - type: fraction
      value: 0.5
      min_tokens: 64000
    # Additional triggers (optional)
    # - type: messages
    #   value: 50
    # - type: tokens
    #   value: 32000  # Fallback only when context_window is unknown

  # Context retention policy
  keep:
    type: messages
    value: 20

  # Token trimming for summarization call
  trim_tokens_to_summarize: 4000

  # Custom summary prompt (optional)
  summary_prompt: null

  # Tool names treated as skill-file reads when capturing loaded skills
  # into the durable skill_context channel
  skill_file_read_tool_names:
    - read_file
    - read
    - view
    - cat
```

### Configuration Options

#### `enabled`
- **Type**: Boolean
- **Default**: `false`
- **Description**: Enable or disable automatic summarization

#### `model_name`
- **Type**: String or null
- **Default**: `null` (uses default model)
- **Description**: Model to use for generating summaries. Recommended to use a lightweight, cost-effective model like `gpt-4o-mini` or equivalent.

#### `trigger`
- **Type**: Single `ContextSize` or list of `ContextSize` objects
- **Required**: At least one trigger must be specified when enabled
- **Description**: Thresholds that trigger summarization. Uses OR logic - summarization runs when ANY threshold is met.

**ContextSize Types:**

1. **Token-based trigger**: Activates when token count reaches the specified value
   ```yaml
   trigger:
     type: tokens
     value: 4000
   ```

2. **Message-based trigger**: Activates when message count reaches the specified value
   ```yaml
   trigger:
     type: messages
     value: 50
   ```

3. **Fraction-based trigger (with optional `min_tokens` floor)**: Activates when token usage reaches a percentage of the model's `context_window` (mapped to `profile["max_input_tokens"]`), optionally bounded below by `min_tokens`:
   ```yaml
   trigger:
     type: fraction
     value: 0.5        # 50% of model's context_window
     min_tokens: 64000 # Optional floor: effective threshold = max(50% * context_window, 64000)
   ```

   > **Important (OR logic vs `min_tokens` floor):** Multiple list entries under `trigger` use **OR** logic. Do **not** write `[ {type: fraction, value: 0.5}, {type: tokens, value: 64000} ]` to express a 64K floor — OR logic would trigger a 1M-context model at 64K instead of 500K. Always place `min_tokens` inside the `fraction` object.

   Effective thresholds for the default `{type: fraction, value: 0.5, min_tokens: 64000}` policy:
   - `128K` (`128000`) → `64000`
   - `200K` (`200000`) → `100000`
   - `1M` (`1000000`) → `500000`
   - `100K` (`100000`, `max_tokens: 16384`) → `64000` (floor applies)
   - Small windows (`<=64K` / `32K`) where `min_tokens` meets or exceeds available input (`context_window` minus explicit `max_tokens`) → safely logs a warning and falls back to the fraction threshold (`50%`) so compaction fires before overflow (e.g. `65536` + `16384` → `("fraction", 0.5)`, effective `32768`; `32768` + `16384` → `("fraction", 0.5)`, effective `16384`; `32000` with omitted/skipped default `max_tokens` → `("fraction", 0.5)`, effective `16000`).
   - When even the fraction threshold exceeds available input (`fraction_threshold > available_input`), the trigger is clamped to `("tokens", max(1, available_input))` with a warning — this is distinct from the 50% fallback. Example: `context_window: 32000` with explicit `max_tokens: 16384` leaves `available_input = 15616`, so `{fraction: 0.5}` (16000) and `{fraction: 0.8}` (25600) both clamp to `("tokens", 15616)`. `max_tokens: 16384` on a `16385..32768` window is explicit; the factory default injection itself is skipped there (see below).
   - Undeclared `context_window` → drops the fraction clause with a warning while keeping manual `/compact` available and preserving any remaining absolute (`tokens` / `messages`) clauses.
   - `min_tokens` is rejected on `tokens`/`messages` triggers and on `keep` (it must be a positive integer on a `fraction` trigger). `/compact` requests also reject `keep.min_tokens` instead of silently ignoring it.

**Multiple Triggers:**
```yaml
trigger:
  - type: fraction
    value: 0.5
    min_tokens: 64000
  - type: messages
    value: 50
```

#### `keep`
- **Type**: `ContextSize` object
- **Default**: `{type: messages, value: 20}`
- **Description**: Specifies how much recent conversation history to preserve after summarization.

**Examples:**
```yaml
# Keep most recent 20 messages
keep:
  type: messages
  value: 20

# Keep most recent 3000 tokens
keep:
  type: tokens
  value: 3000

# Keep most recent 30% of model's max input tokens
keep:
  type: fraction
  value: 0.3
```

#### `trim_tokens_to_summarize`
- **Type**: Integer or null
- **Default**: `4000`
- **Description**: Token budget used to trim the raw input sections for the summarization call. Escaping, wrapper tags, and the summary prompt add overhead beyond this budget; it is not a hard limit on the final model request. When preserving the current user request leaves an assistant/tool-only summary window, trimming favors the most recent content in that window. If a mixed window still contains a human message but the human-anchored trim is empty, the existing final-message fallback is preserved. Set to `null` to skip trimming (not recommended for very long conversations).

#### `summary_prompt`
- **Type**: String or null
- **Default**: `null` (uses LangChain's default prompt)
- **Description**: Custom prompt template for generating summaries. The prompt should guide the model to extract the most important context.

#### `skill_file_read_tool_names`
- **Type**: List of strings
- **Default**: `["read_file", "read", "view", "cat"]`
- **Description**: Tool names treated as skill-file reads when capturing loaded skills into the durable `skill_context` channel (`DurableContextMiddleware`). A tool result is captured as a loaded skill only when its tool name appears in this list and its target path is under `skills.container_path` (e.g. `/mnt/skills/...`); captured skills are re-injected with each model call and therefore survive compaction.

**Default Prompt Behavior:**
The default LangChain prompt instructs the model to:
- Extract highest quality/most relevant context
- Focus on information critical to the overall goal
- Avoid repeating completed actions
- Return only the extracted context

## How It Works

### Summarization Flow

1. **Monitoring**: Before each model call, the middleware counts tokens in the message history
2. **Trigger Check**: If any configured threshold is met, summarization is triggered
3. **Message Partitioning**: Messages are split into:
   - Messages to summarize (older messages beyond the `keep` threshold)
   - Messages to preserve (recent messages within the `keep` threshold)
4. **Summary Generation**: The model generates a concise summary of the older messages
5. **Context Replacement**: The message history is updated:
   - All old messages are removed
   - A single summary message is added
   - Recent messages are preserved
6. **AI/Tool Pair Protection**: The system ensures AI messages and their corresponding tool messages stay together
7. **Skill Durability**: Loaded skill files (tool results whose tool name is in `skill_file_read_tool_names` and whose target path is under `skills.container_path`) are captured by `DurableContextMiddleware` into the checkpointed `skill_context` channel before summarization can compact them, and re-injected with each model call. The compaction step also preserves the latest real user message and locks the currently-in-flight request by id so the active turn is not summarized away.
8. **Read Mark Durability**: The read-before-write gate (`ReadBeforeWriteMiddleware`, ordered ahead of summarization in the middleware chain) captures every live read mark from stamped `read_file` ToolMessages into the checkpointed `ThreadState.read_marks` channel in its `before_model` hook, before summarization can compact the stamped messages away — writes to files read before a compaction stay gateable without a forced re-read. Manual `/compact` (`runtime/context_compaction.py`) carries the same marks into its compaction write-back.

### Token Counting

- Uses approximate token counting based on character count
- For Anthropic models: ~3.3 characters per token
- For other models: Uses LangChain's default estimation
- Can be customized with a custom `token_counter` function

### Message Preservation

The middleware intelligently preserves message context:

- **Recent Messages**: Always kept intact based on `keep` configuration
- **AI/Tool Pairs**: Never split - if a cutoff point falls within tool messages, the system adjusts to keep the entire AI + Tool message sequence together
- **Summary Format**: Summary is injected as a HumanMessage with the format:
  ```
  Here is a summary of the conversation to date:

  [Generated summary text]
  ```

## Best Practices

### Choosing Trigger Thresholds

1. **Token-based triggers**: Recommended for most use cases
   - Set to 60-80% of your model's context window
   - Example: For 8K context, use 4000-6000 tokens

2. **Message-based triggers**: Useful for controlling conversation length
   - Good for applications with many short messages
   - Example: 50-100 messages depending on average message length

3. **Fraction-based triggers with `min_tokens` floor**: Recommended default, especially when using multiple models
   - Automatically adapts to each model's capacity without over-compressing small-to-medium windows
   - Default policy: `{type: fraction, value: 0.5, min_tokens: 64000}` (`128K→64K`, `200K→100K`, `1M→500K`)
   - Declare `context_window` on every model entry in `config.yaml` (especially `config.intranet.yaml`, where vLLM `--max-model-len` must be confirmed by ops before relying on fraction triggers)

### Choosing Retention Policy (`keep`)

1. **Message-based retention**: Best for most scenarios
   - Preserves natural conversation flow
   - Recommended: 15-25 messages

2. **Token-based retention**: Use when precise control is needed
   - Good for managing exact token budgets
   - Recommended: 2000-4000 tokens

3. **Fraction-based retention**: For multi-model setups
   - Automatically scales with model capacity
   - Recommended: 0.2-0.4 (20-40% of max input)

### Model Selection

- **Recommended**: Use a lightweight, cost-effective model for summaries
  - Examples: `gpt-4o-mini`, `claude-haiku`, or equivalent
  - Summaries don't require the most powerful models
  - Significant cost savings on high-volume applications

- **Default**: If `model_name` is `null`, uses the default model
  - May be more expensive but ensures consistency
  - Good for simple setups

### Optimization Tips

1. **Balance triggers**: Combine token and message triggers for robust handling
   ```yaml
   trigger:
     - type: tokens
       value: 4000
     - type: messages
       value: 50
   ```

2. **Conservative retention**: Keep more messages initially, adjust based on performance
   ```yaml
   keep:
     type: messages
     value: 25  # Start higher, reduce if needed
   ```

3. **Trim strategically**: Limit tokens sent to summarization model
   ```yaml
   trim_tokens_to_summarize: 4000  # Prevents expensive summarization calls
   ```

4. **Monitor and iterate**: Track summary quality and adjust configuration

## Troubleshooting

### Summary Quality Issues

**Problem**: Summaries losing important context

**Solutions**:
1. Increase `keep` value to preserve more messages
2. Decrease trigger thresholds to summarize earlier
3. Customize `summary_prompt` to emphasize key information
4. Use a more capable model for summarization

### Performance Issues

**Problem**: Summarization calls taking too long

**Solutions**:
1. Use a faster model for summaries (e.g., `gpt-4o-mini`)
2. Reduce `trim_tokens_to_summarize` to send less context
3. Increase trigger thresholds to summarize less frequently

### Token Limit Errors

**Problem**: Still hitting token limits despite summarization

**Solutions**:
1. Lower trigger thresholds to summarize earlier
2. Reduce `keep` value to preserve fewer messages
3. Check if individual messages are very large
4. Consider using fraction-based triggers

## Implementation Details

### Code Structure

- **Configuration**: `packages/harness/deerflow/config/summarization_config.py`
- **Integration**: `packages/harness/deerflow/agents/lead_agent/agent.py` (`_create_summarization_middleware`)
- **Middleware**: `packages/harness/deerflow/agents/middlewares/summarization_middleware.py` (`DeerFlowSummarizationMiddleware`, extends `langchain.agents.middleware.SummarizationMiddleware`)

### Middleware Order

Summarization runs after ThreadData and Sandbox initialization but before Title and Clarification (full chain: [middleware-execution-flow.md](middleware-execution-flow.md)):

1. ThreadDataMiddleware
2. SandboxMiddleware
3. **SummarizationMiddleware** ← Runs here
4. TitleMiddleware
5. ClarificationMiddleware

### State Management

- Summarization is stateless - configuration is loaded once at startup
- Summaries are added as regular messages in the conversation history
- The checkpointer persists the summarized history automatically

## Example Configurations

### Minimal Configuration
```yaml
summarization:
  enabled: true
  trigger:
    type: tokens
    value: 4000
  keep:
    type: messages
    value: 20
```

### Production Configuration
```yaml
summarization:
  enabled: true
  model_name: gpt-4o-mini  # Lightweight model for cost efficiency
  trigger:
    - type: tokens
      value: 6000
    - type: messages
      value: 75
  keep:
    type: messages
    value: 25
  trim_tokens_to_summarize: 5000
```

### Multi-Model / Default Configuration (50% with 64K Floor)
```yaml
summarization:
  enabled: true
  model_name: null  # Or a lightweight model sized appropriately
  trigger:
    - type: fraction
      value: 0.5
      min_tokens: 64000
  keep:
    type: messages
    value: 10
  trim_tokens_to_summarize: 15564  # Template value (config.example.yaml/config.intranet.yaml); SummarizationConfig code default is 4000.
```

### Upgrade Notes (`tokens: 32000` → `fraction: 0.5, min_tokens: 64000`, config_version 47)
- `ContextSize.min_tokens` is a schema addition and both templates changed `summarization.trigger`; `config_version` is now `47`. `make config-upgrade` only adds missing keys and does **not** recursively merge list-valued keys, so an existing `summarization.trigger` (e.g. old `{type: tokens, value: 32000}` object/list) is not migrated automatically — update it manually to `[{type: fraction, value: 0.5, min_tokens: 64000}]`.
- Ensure every model used for runs (and any explicit `summarization.model_name`) declares its accurate `context_window` in `config.yaml`.
- **Pre-launch ops check** for internal deployments (e.g. `config.intranet.yaml` `qwen3-32b` vLLM): verify the actual `--max-model-len` with ops and set `context_window` before relying on automatic compaction. Do **not** guess/fabricate the value; if `context_window` is omitted, the fraction trigger is dropped with a warning and only manual `/compact` runs.
- `max_tokens` default behavior (factory): omitted `max_tokens` injects `16384` only when no provider output profile is known (and the model declares `max_tokens`), except:
  - known profile `max_output_tokens < 16384` → clamped to that limit (e.g. legacy Claude 3.5 `8192`, GPT-4 Turbo `4096`);
  - known profile `max_output_tokens >= 16384` → provider native cap preserved without injection (e.g. Claude Sonnet 4 `64000`, Opus 4 `32000`);
  - known context/profile input window `<= 32768` (`16385..32768` and below) → injection skipped so input headroom remains usable and summarization does not fire almost every turn;
  - profile unknown / normal window (`> 32768`) → `16384`; Codex, explicit `max_tokens`/`max_tokens_to_sample`/`max_completion_tokens`/`model_overrides` (e.g. `32768`), and providers without a `max_tokens` field (native Gemini declares `max_output_tokens`) are left unchanged. Explicit per-model caps always win.
- Pair this with `max_tokens: 16384` (factory default) or `32768` per model for high-capacity/1M models generating long reports. Examples in `config.example.yaml`/`CONFIGURATION.md` that keep explicit `4096`/`8192` are conservative caps for low-output-limit models or gateways; omit the field to use the factory default where supported.

### Conservative Configuration (High Quality)
```yaml
summarization:
  enabled: true
  model_name: gpt-4  # Use full model for high-quality summaries
  trigger:
    type: tokens
    value: 8000
  keep:
    type: messages
    value: 40  # Keep more context
  trim_tokens_to_summarize: null  # No trimming
```

## References

- [LangChain Summarization Middleware Documentation](https://docs.langchain.com/oss/python/langchain/middleware/built-in#summarization)
- [LangChain Source Code](https://github.com/langchain-ai/langchain)
