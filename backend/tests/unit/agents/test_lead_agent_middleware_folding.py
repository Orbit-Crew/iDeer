"""Regression tests for folding lead-agent middlewares with CompositePhaseMiddleware (P1-08)."""

from __future__ import annotations

import operator
from typing import Annotated, Any, NotRequired, get_type_hints

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware.types import AgentMiddleware, AgentState, hook_config
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.checkpoint.memory import MemorySaver
from langgraph.runtime import Runtime

from deerflow.agents.lead_agent import agent as lead_agent_module
from deerflow.agents.middlewares.composite_phase_middleware import CompositePhaseMiddleware
from deerflow.agents.middlewares.summarization_middleware import DeerFlowSummarizationMiddleware
from deerflow.agents.thread_state import (
    _adapt_state_schema_for_delta,
    get_thread_state_schema,
    normalize_middleware_state_schemas,
)
from deerflow.config.app_config import AppConfig
from deerflow.config.model_config import ModelConfig
from deerflow.config.sandbox_config import SandboxConfig
from deerflow.config.summarization_config import ContextSize, SummarizationConfig
from deerflow.runtime.checkpoint_mode import INTERNAL_CHECKPOINT_MODE_KEY

_LIFECYCLE_SUFFIXES = (".before_agent", ".before_model", ".after_model", ".after_agent")


def _lifecycle_nodes(graph: Any) -> list[str]:
    return [name for name in graph.nodes if name.endswith(_LIFECYCLE_SUFFIXES)]


class _ToolBindingFakeModel(GenericFakeChatModel):
    def bind_tools(self, tools: Any, **kwargs: Any) -> _ToolBindingFakeModel:
        return self


def _make_test_app_config(*, summarization_enabled: bool = False) -> AppConfig:
    return AppConfig(
        sandbox=SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider"),
        models=[
            ModelConfig(
                name="test-model",
                display_name="Test Model",
                use="langchain_openai:ChatOpenAI",
                model="gpt-4o",
                api_key="test-key",
            )
        ],
        summarization=SummarizationConfig(
            enabled=summarization_enabled,
            trigger=ContextSize(type="messages", value=10),
            keep=ContextSize(type="messages", value=4),
        ),
    )


async def _run_turn_and_count_checkpoints(graph: Any, saver: MemorySaver, thread_id: str) -> tuple[dict[str, Any], int]:
    original_aput = saver.aput
    writes = 0

    async def _counting_aput(config, checkpoint, metadata, new_versions):
        nonlocal writes
        writes += 1
        return await original_aput(config, checkpoint, metadata, new_versions)

    saver.aput = _counting_aput
    try:
        result = await graph.ainvoke(
            {"messages": [HumanMessage(content="hello")]},
            config={"configurable": {"thread_id": thread_id}},
            context={"thread_id": thread_id},
        )
    finally:
        saver.aput = original_aput
    return result, writes


@pytest.mark.asyncio
async def test_lead_agent_middlewares_fold_reduces_graph_nodes_and_turn_checkpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    app_config = _make_test_app_config()
    app_config.memory.enabled = False
    app_config.title.enabled = False

    # Baseline: unfolded logical stack compiled directly through create_agent.
    raw_middlewares = lead_agent_module.build_middlewares(
        {"configurable": {}},
        model_name="test-model",
        app_config=app_config,
        memory_enabled=False,
    )
    baseline_saver = MemorySaver()
    baseline_graph = create_agent(
        model=GenericFakeChatModel(messages=iter([AIMessage(content="baseline reply")])),
        tools=[],
        middleware=normalize_middleware_state_schemas(raw_middlewares, "delta"),
        system_prompt="You are a test assistant.",
        state_schema=get_thread_state_schema("delta"),
        context_schema=dict,
        checkpointer=baseline_saver,
    )
    _, baseline_checkpoints = await _run_turn_and_count_checkpoints(baseline_graph, baseline_saver, "t-baseline")
    baseline_lifecycle_nodes = _lifecycle_nodes(baseline_graph)

    # Folded: real lead-agent assembly wired with CompositePhaseMiddleware.
    folded_saver = MemorySaver()
    real_create_agent = lead_agent_module.create_agent

    def _create_agent_with_saver(**kwargs):
        return real_create_agent(**kwargs, checkpointer=folded_saver)

    monkeypatch.setattr(lead_agent_module, "create_agent", _create_agent_with_saver)
    monkeypatch.setattr(
        lead_agent_module,
        "create_chat_model",
        lambda **kwargs: GenericFakeChatModel(messages=iter([AIMessage(content="folded reply")])),
    )
    monkeypatch.setattr("deerflow.tools.get_available_tools", lambda **kwargs: [])
    monkeypatch.setattr(lead_agent_module, "_load_enabled_available_skills", lambda *args, **kwargs: [])
    monkeypatch.setattr(lead_agent_module, "apply_prompt_template", lambda **kwargs: "You are a test assistant.")
    monkeypatch.setattr(lead_agent_module, "build_tracing_callbacks", lambda: [])

    folded_graph = lead_agent_module._make_lead_agent(
        {"configurable": {"model_name": "test-model", INTERNAL_CHECKPOINT_MODE_KEY: "delta"}},
        app_config=app_config,
    )
    folded_result, folded_checkpoints = await _run_turn_and_count_checkpoints(folded_graph, folded_saver, "t-folded")
    folded_lifecycle_nodes = _lifecycle_nodes(folded_graph)

    assert len(baseline_lifecycle_nodes) >= 15
    assert len(folded_lifecycle_nodes) <= 4
    assert folded_checkpoints < baseline_checkpoints
    assert folded_checkpoints <= 7
    assert folded_result["messages"][-1].content == "folded reply"


@pytest.mark.asyncio
async def test_lead_agent_middlewares_preserve_hook_order_and_jump_to_short_circuit() -> None:
    log: list[str] = []

    class _First(AgentMiddleware[Any, Any, Any]):
        def before_agent(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
            log.append("m1:before_agent")
            return None

        def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
            log.append("m1:before_model")
            return None

        def wrap_model_call(self, request, handler):
            log.append("m1:wrap_model:enter")
            resp = handler(request)
            log.append("m1:wrap_model:exit")
            return resp

        async def awrap_model_call(self, request, handler):
            log.append("m1:wrap_model:enter")
            resp = await handler(request)
            log.append("m1:wrap_model:exit")
            return resp

        def after_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
            log.append("m1:after_model")
            return None

        def after_agent(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
            log.append("m1:after_agent")
            return None

    class _Second(AgentMiddleware[Any, Any, Any]):
        def before_agent(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
            log.append("m2:before_agent")
            return None

        def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
            log.append("m2:before_model")
            return None

        def wrap_model_call(self, request, handler):
            log.append("m2:wrap_model:enter")
            resp = handler(request)
            log.append("m2:wrap_model:exit")
            return resp

        async def awrap_model_call(self, request, handler):
            log.append("m2:wrap_model:enter")
            resp = await handler(request)
            log.append("m2:wrap_model:exit")
            return resp

        def after_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
            log.append("m2:after_model")
            return None

        def after_agent(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
            log.append("m2:after_agent")
            return None

    folded = lead_agent_module.fold_lead_middlewares([_First(), _Second()])
    assert len(folded) == 1
    assert isinstance(folded[0], CompositePhaseMiddleware)

    graph = create_agent(
        model=GenericFakeChatModel(messages=iter([AIMessage(content="ok")])),
        tools=[],
        middleware=folded,
        state_schema=get_thread_state_schema("delta"),
    )
    await graph.ainvoke({"messages": [HumanMessage(content="hi")]})
    assert log == [
        "m1:before_agent",
        "m2:before_agent",
        "m1:before_model",
        "m2:before_model",
        "m1:wrap_model:enter",
        "m2:wrap_model:enter",
        "m2:wrap_model:exit",
        "m1:wrap_model:exit",
        "m2:after_model",
        "m1:after_model",
        "m2:after_agent",
        "m1:after_agent",
    ]

    # Verify jump_to short-circuiting through fold_lead_middlewares.
    jump_log: list[str] = []

    class _ShortCircuit(AgentMiddleware[Any, Any, Any]):
        @hook_config(can_jump_to=["end"])
        def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
            jump_log.append("short_circuit")
            return {"messages": [AIMessage(content="stopped")], "jump_to": "end"}

    class _Skipped(AgentMiddleware[Any, Any, Any]):
        def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
            jump_log.append("skipped")
            return None

    folded_jump = lead_agent_module.fold_lead_middlewares([_ShortCircuit(), _Skipped()])
    jump_graph = create_agent(
        model=GenericFakeChatModel(messages=iter([])),
        tools=[],
        middleware=folded_jump,
        state_schema=get_thread_state_schema("delta"),
    )
    jump_result = await jump_graph.ainvoke({"messages": [HumanMessage(content="halt")]})
    assert jump_log == ["short_circuit"]
    assert jump_result["messages"][-1].content == "stopped"


@pytest.mark.asyncio
async def test_lead_agent_middlewares_clarification_interrupt_preserved_when_folded() -> None:
    from deerflow.tools.builtins.clarification_tool import ask_clarification_tool

    app_config = _make_test_app_config()
    app_config.memory.enabled = False
    app_config.title.enabled = False

    @tool
    def sibling_tool() -> str:
        """Must not run when emitted alongside ask_clarification."""
        raise AssertionError("sibling_tool must be dropped by ClarificationMiddleware.after_model")

    raw_middlewares = lead_agent_module.build_middlewares(
        {"configurable": {}},
        model_name="test-model",
        app_config=app_config,
        memory_enabled=False,
    )
    folded = normalize_middleware_state_schemas(lead_agent_module.fold_lead_middlewares(raw_middlewares), "delta")
    assert len(folded) == 1
    assert isinstance(folded[0], CompositePhaseMiddleware)

    ai_with_sibling = AIMessage(
        content="",
        id="ai-clarify",
        tool_calls=[
            {"id": "tc-clarify", "name": "ask_clarification", "args": {"question": "Which region?", "clarification_type": "missing_info"}},
            {"id": "tc-sibling", "name": "sibling_tool", "args": {}},
        ],
    )
    graph = create_agent(
        model=_ToolBindingFakeModel(messages=iter([ai_with_sibling])),
        tools=[ask_clarification_tool, sibling_tool],
        middleware=folded,
        state_schema=get_thread_state_schema("delta"),
        context_schema=dict,
    )
    result = await graph.ainvoke(
        {"messages": [HumanMessage(content="deploy")]},
        config={"configurable": {"thread_id": "t-clarify"}},
        context={"thread_id": "t-clarify"},
    )
    last_msg = result["messages"][-1]
    assert isinstance(last_msg, ToolMessage)
    assert last_msg.name == "ask_clarification"
    assert "Which region?" in str(last_msg.content)


def test_lead_agent_middlewares_keep_summarization_standalone_for_frontend_compaction() -> None:
    app_config = _make_test_app_config(summarization_enabled=True)
    raw_middlewares = lead_agent_module.build_middlewares(
        {"configurable": {}},
        model_name="test-model",
        app_config=app_config,
        memory_enabled=False,
    )
    assert any(isinstance(mw, DeerFlowSummarizationMiddleware) for mw in raw_middlewares)

    folded = lead_agent_module.fold_lead_middlewares(raw_middlewares)
    standalone_summarizers = [mw for mw in folded if isinstance(mw, DeerFlowSummarizationMiddleware)]
    composites = [mw for mw in folded if isinstance(mw, CompositePhaseMiddleware)]
    assert len(standalone_summarizers) == 1
    assert len(composites) == 2
    assert len({mw.name for mw in composites}) == 2

    graph = create_agent(
        model=GenericFakeChatModel(messages=iter([AIMessage(content="ok")])),
        tools=[],
        middleware=normalize_middleware_state_schemas(folded, "delta"),
        state_schema=get_thread_state_schema("delta"),
        context_schema=dict,
    )
    baseline_graph = create_agent(
        model=GenericFakeChatModel(messages=iter([AIMessage(content="ok")])),
        tools=[],
        middleware=normalize_middleware_state_schemas(raw_middlewares, "delta"),
        state_schema=get_thread_state_schema("delta"),
        context_schema=dict,
    )
    assert "DeerFlowSummarizationMiddleware.before_model" in graph.nodes
    assert len(_lifecycle_nodes(graph)) < len(_lifecycle_nodes(baseline_graph))


def test_lead_agent_middlewares_folded_delta_schema_does_not_leak_cache_entries() -> None:
    class _CustomState(AgentState[Any]):
        custom_tags: NotRequired[Annotated[list[str], operator.add]]

    class _CustomMW(AgentMiddleware[Any, Any, Any]):
        state_schema = _CustomState

        def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
            return {"custom_tags": ["seen"]}

    app_config = _make_test_app_config()
    raw_a = lead_agent_module.build_middlewares({"configurable": {}}, model_name="test-model", app_config=app_config, memory_enabled=False)
    raw_b = lead_agent_module.build_middlewares({"configurable": {}}, model_name="test-model", app_config=app_config, memory_enabled=False)

    folded_a = normalize_middleware_state_schemas(lead_agent_module.fold_lead_middlewares(raw_a), "delta")
    size_after_first = _adapt_state_schema_for_delta.cache_info().currsize
    folded_b = normalize_middleware_state_schemas(lead_agent_module.fold_lead_middlewares(raw_b), "delta")
    size_after_second = _adapt_state_schema_for_delta.cache_info().currsize

    assert size_after_second == size_after_first
    assert folded_a[0].state_schema is folded_b[0].state_schema

    # Custom middleware state fields survive folding and delta normalization.
    raw_custom = lead_agent_module.build_middlewares(
        {"configurable": {}},
        model_name="test-model",
        app_config=app_config,
        memory_enabled=False,
        custom_middlewares=[_CustomMW()],
    )
    folded_custom = normalize_middleware_state_schemas(lead_agent_module.fold_lead_middlewares(raw_custom), "delta")
    hints = get_type_hints(folded_custom[0].state_schema, include_extras=True)
    assert "custom_tags" in hints


def test_lead_agent_middlewares_bootstrap_path_also_folds_graph_nodes(monkeypatch: pytest.MonkeyPatch) -> None:
    app_config = _make_test_app_config()
    app_config.memory.enabled = False
    app_config.title.enabled = False

    monkeypatch.setattr(
        lead_agent_module,
        "create_chat_model",
        lambda **kwargs: GenericFakeChatModel(messages=iter([AIMessage(content="bootstrap ok")])),
    )
    monkeypatch.setattr("deerflow.tools.get_available_tools", lambda **kwargs: [])
    monkeypatch.setattr(lead_agent_module, "_load_enabled_available_skills", lambda *args, **kwargs: [])
    monkeypatch.setattr(lead_agent_module, "apply_prompt_template", lambda **kwargs: "bootstrap prompt")
    monkeypatch.setattr(lead_agent_module, "build_tracing_callbacks", lambda: [])

    graph = lead_agent_module._make_lead_agent(
        {"configurable": {"model_name": "test-model", "is_bootstrap": True, INTERNAL_CHECKPOINT_MODE_KEY: "delta"}},
        app_config=app_config,
    )
    assert len(_lifecycle_nodes(graph)) <= 4
