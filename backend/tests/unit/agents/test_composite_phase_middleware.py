"""Unit tests for CompositePhaseMiddleware."""

from __future__ import annotations

import copy
import operator
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, NotRequired, get_type_hints
from unittest.mock import MagicMock

import pytest
from langchain.agents import create_agent
from langchain.agents.factory import _get_can_jump_to
from langchain.agents.middleware.types import (
    AgentMiddleware,
    AgentState,
    ExtendedModelResponse,
    ModelRequest,
    ModelResponse,
    PrivateStateAttr,
    ToolCallRequest,
    hook_config,
)
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph.message import REMOVE_ALL_MESSAGES
from langgraph.runtime import Runtime
from langgraph.types import Command, Overwrite

from deerflow.agents.middlewares.composite_phase_middleware import CompositePhaseMiddleware
from deerflow.agents.thread_state import normalize_middleware_state_schemas


def _make_runtime() -> Runtime[Any]:
    return MagicMock(spec=Runtime)


def _make_model_request(messages: list[Any] | None = None) -> ModelRequest[Any]:
    msgs = messages if messages is not None else [HumanMessage(content="hello")]
    return ModelRequest(
        model=MagicMock(),
        messages=msgs,
        state={"messages": msgs},
        runtime=_make_runtime(),
    )


def _make_tool_request(name: str = "echo", args: dict[str, Any] | None = None) -> ToolCallRequest:
    return ToolCallRequest(
        tool_call={"name": name, "args": args or {}, "id": "call_1"},
        tool=None,
        state={"messages": []},
        runtime=_make_runtime(),
    )


class TestEmptyNoOp:
    """An empty CompositePhaseMiddleware must degrade cleanly to a no-op."""

    def test_empty_sync_lifecycle_hooks_return_none(self) -> None:
        mw = CompositePhaseMiddleware([])
        state: dict[str, Any] = {"messages": [HumanMessage(content="hi")]}
        runtime = _make_runtime()

        assert mw.middlewares == ()
        assert mw.name == "CompositePhaseMiddleware"
        assert mw.before_agent(state, runtime) is None
        assert mw.before_model(state, runtime) is None
        assert mw.after_model(state, runtime) is None
        assert mw.after_agent(state, runtime) is None

    @pytest.mark.asyncio
    async def test_empty_async_lifecycle_hooks_return_none(self) -> None:
        mw = CompositePhaseMiddleware([])
        state: dict[str, Any] = {"messages": [HumanMessage(content="hi")]}
        runtime = _make_runtime()

        assert await mw.abefore_agent(state, runtime) is None
        assert await mw.abefore_model(state, runtime) is None
        assert await mw.aafter_model(state, runtime) is None
        assert await mw.aafter_agent(state, runtime) is None

    def test_empty_sync_wrappers_pass_through(self) -> None:
        mw = CompositePhaseMiddleware([])
        model_req = _make_model_request()
        expected_model_resp = ModelResponse(result=[AIMessage(content="ok")])
        assert mw.wrap_model_call(model_req, lambda _r: expected_model_resp) is expected_model_resp

        tool_req = _make_tool_request()
        expected_tool_msg = ToolMessage(content="done", tool_call_id="call_1")
        assert mw.wrap_tool_call(tool_req, lambda _r: expected_tool_msg) is expected_tool_msg

    @pytest.mark.asyncio
    async def test_empty_async_wrappers_pass_through(self) -> None:
        mw = CompositePhaseMiddleware([])
        model_req = _make_model_request()
        expected_model_resp = ModelResponse(result=[AIMessage(content="ok")])

        async def model_handler(_r: ModelRequest[Any]) -> ModelResponse[Any]:
            return expected_model_resp

        assert await mw.awrap_model_call(model_req, model_handler) is expected_model_resp

        tool_req = _make_tool_request()
        expected_tool_msg = ToolMessage(content="done", tool_call_id="call_1")

        async def tool_handler(_r: ToolCallRequest) -> ToolMessage:
            return expected_tool_msg

        assert await mw.awrap_tool_call(tool_req, tool_handler) is expected_tool_msg

    def test_custom_name_and_shallow_copy(self) -> None:
        mw = CompositePhaseMiddleware([], name="pre_turn")
        assert mw.name == "pre_turn"
        assert mw.state_schema is AgentState

        cloned = copy.copy(mw)
        assert isinstance(cloned, CompositePhaseMiddleware)
        assert isinstance(cloned, AgentMiddleware)
        assert cloned is not mw
        assert cloned.name == "pre_turn"
        assert cloned.middlewares == ()


class _ReducerState(AgentState[Any]):
    tags: NotRequired[Annotated[list[str], operator.add]]
    title: NotRequired[str]


class _RecorderMiddleware(AgentMiddleware[Any, Any, Any]):
    """Records hook calls and returns configured state updates."""

    def __init__(
        self,
        label: str,
        log: list[str],
        *,
        updates: dict[str, dict[str, Any] | None] | None = None,
        seen_states: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        super().__init__()
        self._label = label
        self._log = log
        self._updates = updates or {}
        self._seen_states = seen_states

    def _record(self, hook: str, state: dict[str, Any]) -> dict[str, Any] | None:
        self._log.append(f"{self._label}:{hook}")
        if self._seen_states is not None:
            self._seen_states[f"{self._label}:{hook}"] = dict(state)
        return self._updates.get(hook)

    def before_agent(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._record("before_agent", state)

    async def abefore_agent(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._record("abefore_agent", state)

    def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._record("before_model", state)

    async def abefore_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._record("abefore_model", state)

    def after_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._record("after_model", state)

    async def aafter_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._record("aafter_model", state)

    def after_agent(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._record("after_agent", state)

    async def aafter_agent(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._record("aafter_agent", state)


class TestLifecycleOrderingAndMerging:
    """before_* runs forward; after_* runs strictly reversed; state updates merge cleanly."""

    @pytest.mark.parametrize(
        ("hook", "expected_order"),
        [
            ("before_agent", ["m1:before_agent", "m2:before_agent", "m3:before_agent"]),
            ("before_model", ["m1:before_model", "m2:before_model", "m3:before_model"]),
            ("after_model", ["m3:after_model", "m2:after_model", "m1:after_model"]),
            ("after_agent", ["m3:after_agent", "m2:after_agent", "m1:after_agent"]),
        ],
    )
    def test_sync_lifecycle_execution_order_and_merge(self, hook: str, expected_order: list[str]) -> None:
        log: list[str] = []
        seen: dict[str, dict[str, Any]] = {}
        m1 = _RecorderMiddleware("m1", log, updates={hook: {"shared": "from_m1", "k1": 1}}, seen_states=seen)
        m2 = _RecorderMiddleware("m2", log, updates={hook: None}, seen_states=seen)
        m3 = _RecorderMiddleware("m3", log, updates={hook: {"shared": "from_m3", "k3": 3}}, seen_states=seen)

        composite = CompositePhaseMiddleware([m1, m2, m3])
        initial_state: dict[str, Any] = {"messages": [HumanMessage(id="u1", content="hi")]}
        result = getattr(composite, hook)(initial_state, _make_runtime())

        assert log == expected_order
        assert initial_state == {"messages": [HumanMessage(id="u1", content="hi")]}
        assert result is not None
        assert result["k1"] == 1
        assert result["k3"] == 3
        if hook.startswith("before_"):
            assert result["shared"] == "from_m3"
            assert seen[f"m2:{hook}"]["shared"] == "from_m1"
            assert seen[f"m3:{hook}"]["k1"] == 1
        else:
            assert result["shared"] == "from_m1"
            assert seen[f"m2:{hook}"]["shared"] == "from_m3"
            assert seen[f"m1:{hook}"]["k3"] == 3

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("hook", "expected_order"),
        [
            ("abefore_agent", ["m1:abefore_agent", "m2:abefore_agent", "m3:abefore_agent"]),
            ("abefore_model", ["m1:abefore_model", "m2:abefore_model", "m3:abefore_model"]),
            ("aafter_model", ["m3:aafter_model", "m2:aafter_model", "m1:aafter_model"]),
            ("aafter_agent", ["m3:aafter_agent", "m2:aafter_agent", "m1:aafter_agent"]),
        ],
    )
    async def test_async_lifecycle_execution_order_and_merge(self, hook: str, expected_order: list[str]) -> None:
        log: list[str] = []
        seen: dict[str, dict[str, Any]] = {}
        m1 = _RecorderMiddleware("m1", log, updates={hook: {"shared": "from_m1", "k1": 1}}, seen_states=seen)
        m2 = _RecorderMiddleware("m2", log, updates={hook: {}}, seen_states=seen)
        m3 = _RecorderMiddleware("m3", log, updates={hook: {"shared": "from_m3", "k3": 3}}, seen_states=seen)

        composite = CompositePhaseMiddleware([m1, m2, m3])
        initial_state: dict[str, Any] = {"messages": [HumanMessage(id="u1", content="hi")]}
        result = await getattr(composite, hook)(initial_state, _make_runtime())

        assert log == expected_order
        assert result is not None
        assert result["k1"] == 1
        assert result["k3"] == 3
        if hook.startswith("abefore_"):
            assert result["shared"] == "from_m3"
            assert seen[f"m3:{hook}"]["shared"] == "from_m1"
        else:
            assert result["shared"] == "from_m1"
            assert seen[f"m1:{hook}"]["shared"] == "from_m3"

    def test_all_none_updates_return_none(self) -> None:
        log: list[str] = []
        m1 = _RecorderMiddleware("m1", log)
        m2 = _RecorderMiddleware("m2", log)
        composite = CompositePhaseMiddleware([m1, m2])

        assert composite.before_model({"messages": []}, _make_runtime()) is None
        assert log == ["m1:before_model", "m2:before_model"]

    def test_messages_and_custom_reducers_merge_and_propagate_to_downstream(self) -> None:
        observed_by_m2: dict[str, Any] = {}

        class _First(AgentMiddleware[Any, Any, Any]):
            state_schema = _ReducerState

            def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                return {
                    "messages": [AIMessage(id="a1", content="step1")],
                    "tags": ["t1"],
                    "title": "first",
                }

        class _Second(AgentMiddleware[Any, Any, Any]):
            state_schema = _ReducerState

            def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                observed_by_m2["messages"] = list(state["messages"])
                observed_by_m2["tags"] = list(state.get("tags", []))
                observed_by_m2["title"] = state.get("title")
                return {
                    "messages": [AIMessage(id="a2", content="step2")],
                    "tags": ["t2"],
                    "title": "second",
                }

        composite = CompositePhaseMiddleware([_First(), _Second()])
        u1 = HumanMessage(id="u1", content="hi")
        update = composite.before_model({"messages": [u1], "tags": ["t0"]}, _make_runtime())

        assert [m.id for m in observed_by_m2["messages"]] == ["u1", "a1"]
        assert observed_by_m2["tags"] == ["t0", "t1"]
        assert observed_by_m2["title"] == "first"

        assert update is not None
        assert [m.id for m in update["messages"]] == ["a1", "a2"]
        assert update["tags"] == ["t1", "t2"]
        assert update["title"] == "second"

    def test_messages_remove_all_and_overwrite_preserved(self) -> None:
        observed_by_m2: list[str | None] = []

        class _Compact(AgentMiddleware[Any, Any, Any]):
            state_schema = _ReducerState

            def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                return {
                    "messages": [
                        RemoveMessage(id=REMOVE_ALL_MESSAGES),
                        HumanMessage(id="s1", content="summary"),
                    ],
                    "tags": Overwrite(["reset"]),
                }

        class _Append(AgentMiddleware[Any, Any, Any]):
            state_schema = _ReducerState

            def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                observed_by_m2.extend(m.id for m in state["messages"])
                assert state["tags"] == ["reset"]
                return {"messages": [AIMessage(id="a2", content="after")]}

        composite = CompositePhaseMiddleware([_Compact(), _Append()])
        update = composite.before_model(
            {"messages": [HumanMessage(id="old", content="old")], "tags": ["old"]},
            _make_runtime(),
        )

        assert observed_by_m2 == ["s1"]
        assert update is not None
        assert isinstance(update["messages"][0], RemoveMessage)
        assert update["messages"][0].id == REMOVE_ALL_MESSAGES
        assert [m.id for m in update["messages"][1:]] == ["s1", "a2"]
        assert isinstance(update["tags"], Overwrite)
        assert update["tags"].value == ["reset"]

    @pytest.mark.asyncio
    async def test_async_hook_falls_back_to_sync_only_child_and_skips_unimplemented(self) -> None:
        log: list[str] = []

        class _SyncOnlyBeforeAgent(AgentMiddleware[Any, Any, Any]):
            def before_agent(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                log.append("sync_only")
                return {"from_sync": True}

        class _NoBeforeAgent(AgentMiddleware[Any, Any, Any]):
            def after_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                log.append("should_not_run")
                return {"wrong": True}

        class _AsyncOnlyBeforeAgent(AgentMiddleware[Any, Any, Any]):
            async def abefore_agent(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                log.append("async_only")
                return {"from_async": True}

        composite = CompositePhaseMiddleware([_SyncOnlyBeforeAgent(), _NoBeforeAgent(), _AsyncOnlyBeforeAgent()])
        result = await composite.abefore_agent({"messages": []}, _make_runtime())

        assert log == ["sync_only", "async_only"]
        assert result == {"from_sync": True, "from_async": True}

    def test_sync_hook_raises_for_async_only_child(self) -> None:
        class _AsyncOnly(AgentMiddleware[Any, Any, Any]):
            async def abefore_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                return {"x": 1}

        composite = CompositePhaseMiddleware([_AsyncOnly()])
        with pytest.raises(NotImplementedError):
            composite.before_model({"messages": []}, _make_runtime())


class TestJumpToShortCircuit:
    """Any truthy jump_to merges prior updates and short-circuits remaining children."""

    @pytest.mark.parametrize(
        ("hook", "expected_log", "expected_keys"),
        [
            ("before_agent", ["m1:before_agent", "m2:before_agent"], {"k1": 1, "k2": 2, "jump_to": "end"}),
            ("before_model", ["m1:before_model", "m2:before_model"], {"k1": 1, "k2": 2, "jump_to": "end"}),
            ("after_model", ["m3:after_model", "m2:after_model"], {"k3": 3, "k2": 2, "jump_to": "end"}),
            ("after_agent", ["m3:after_agent", "m2:after_agent"], {"k3": 3, "k2": 2, "jump_to": "end"}),
        ],
    )
    def test_sync_jump_to_short_circuits_remaining_middlewares(self, hook: str, expected_log: list[str], expected_keys: dict[str, Any]) -> None:
        log: list[str] = []
        m1 = _RecorderMiddleware("m1", log, updates={hook: {"k1": 1}})
        m2 = _RecorderMiddleware("m2", log, updates={hook: {"k2": 2, "jump_to": "end"}})
        m3 = _RecorderMiddleware("m3", log, updates={hook: {"k3": 3}})

        composite = CompositePhaseMiddleware([m1, m2, m3])
        result = getattr(composite, hook)({"messages": []}, _make_runtime())

        assert log == expected_log
        assert result == expected_keys

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("hook", "expected_log", "expected_keys"),
        [
            ("abefore_agent", ["m1:abefore_agent", "m2:abefore_agent"], {"k1": 1, "k2": 2, "jump_to": "model"}),
            ("abefore_model", ["m1:abefore_model", "m2:abefore_model"], {"k1": 1, "k2": 2, "jump_to": "model"}),
            ("aafter_model", ["m3:aafter_model", "m2:aafter_model"], {"k3": 3, "k2": 2, "jump_to": "model"}),
            ("aafter_agent", ["m3:aafter_agent", "m2:aafter_agent"], {"k3": 3, "k2": 2, "jump_to": "model"}),
        ],
    )
    async def test_async_jump_to_short_circuits_remaining_middlewares(self, hook: str, expected_log: list[str], expected_keys: dict[str, Any]) -> None:
        log: list[str] = []
        m1 = _RecorderMiddleware("m1", log, updates={hook: {"k1": 1}})
        m2 = _RecorderMiddleware("m2", log, updates={hook: {"k2": 2, "jump_to": "model"}})
        m3 = _RecorderMiddleware("m3", log, updates={hook: {"k3": 3}})

        composite = CompositePhaseMiddleware([m1, m2, m3])
        result = await getattr(composite, hook)({"messages": []}, _make_runtime())

        assert log == expected_log
        assert result == expected_keys

    def test_explicit_none_jump_to_does_not_short_circuit(self) -> None:
        log: list[str] = []
        m1 = _RecorderMiddleware("m1", log, updates={"before_model": {"k1": 1, "jump_to": None}})
        m2 = _RecorderMiddleware("m2", log, updates={"before_model": {"k2": 2}})

        composite = CompositePhaseMiddleware([m1, m2])
        result = composite.before_model({"messages": []}, _make_runtime())

        assert log == ["m1:before_model", "m2:before_model"]
        assert result == {"k1": 1, "jump_to": None, "k2": 2}

    def test_can_jump_to_metadata_aggregated_for_create_agent(self) -> None:
        class _JumpEnd(AgentMiddleware[Any, Any, Any]):
            @hook_config(can_jump_to=["end"])
            def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
                return None

        class _JumpModelAsync(AgentMiddleware[Any, Any, Any]):
            @hook_config(can_jump_to=["model", "end"])
            async def abefore_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
                return None

        composite = CompositePhaseMiddleware([_JumpEnd(), _JumpModelAsync()])
        assert _get_can_jump_to(composite, "before_model") == ["end", "model"]
        assert _get_can_jump_to(composite, "after_model") == []


class _ModelWrapperMiddleware(AgentMiddleware[Any, Any, Any]):
    def __init__(self, label: str, log: list[str]) -> None:
        super().__init__()
        self._label = label
        self._log = log

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any]:
        self._log.append(f"{self._label}:enter")
        try:
            updated = request.override(messages=[*request.messages, HumanMessage(content=f"in:{self._label}")])
            response = handler(updated)
            self._log.append(f"{self._label}:exit")
            return ModelResponse(
                result=[*response.result, AIMessage(content=f"out:{self._label}")],
                structured_response=response.structured_response,
            )
        except Exception:
            self._log.append(f"{self._label}:error")
            raise

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        self._log.append(f"{self._label}:aenter")
        try:
            updated = request.override(messages=[*request.messages, HumanMessage(content=f"in:{self._label}")])
            response = await handler(updated)
            self._log.append(f"{self._label}:aexit")
            return ModelResponse(
                result=[*response.result, AIMessage(content=f"out:{self._label}")],
                structured_response=response.structured_response,
            )
        except Exception:
            self._log.append(f"{self._label}:aerror")
            raise


class _ToolWrapperMiddleware(AgentMiddleware[Any, Any, Any]):
    def __init__(self, label: str, log: list[str]) -> None:
        super().__init__()
        self._label = label
        self._log = log

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        self._log.append(f"{self._label}:enter")
        try:
            trace = list(request.tool_call["args"].get("trace", []))
            trace.append(self._label)
            updated = request.override(tool_call={**request.tool_call, "args": {**request.tool_call["args"], "trace": trace}})
            result = handler(updated)
            self._log.append(f"{self._label}:exit")
            if isinstance(result, ToolMessage):
                return ToolMessage(
                    content=f"{result.content}|out:{self._label}",
                    tool_call_id=result.tool_call_id,
                )
            return result
        except Exception:
            self._log.append(f"{self._label}:error")
            raise

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        self._log.append(f"{self._label}:aenter")
        try:
            trace = list(request.tool_call["args"].get("trace", []))
            trace.append(self._label)
            updated = request.override(tool_call={**request.tool_call, "args": {**request.tool_call["args"], "trace": trace}})
            result = await handler(updated)
            self._log.append(f"{self._label}:aexit")
            if isinstance(result, ToolMessage):
                return ToolMessage(
                    content=f"{result.content}|out:{self._label}",
                    tool_call_id=result.tool_call_id,
                )
            return result
        except Exception:
            self._log.append(f"{self._label}:aerror")
            raise


class TestOnionWrappersAndPartialHooks:
    """wrap_model_call and wrap_tool_call compose outermost-first and skip partial children."""

    def test_sync_wrap_model_call_onion_order_and_partial_skip(self) -> None:
        log: list[str] = []

        class _LifecycleOnly(AgentMiddleware[Any, Any, Any]):
            def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
                log.append("lifecycle_only")
                return None

        composite = CompositePhaseMiddleware(
            [
                _ModelWrapperMiddleware("m0", log),
                _LifecycleOnly(),
                _ModelWrapperMiddleware("m1", log),
                _ToolWrapperMiddleware("t_only", log),
                _ModelWrapperMiddleware("m2", log),
            ]
        )

        seen_in_handler: list[str] = []

        def base_handler(req: ModelRequest[Any]) -> ModelResponse[Any]:
            log.append("handler")
            seen_in_handler.extend(str(m.content) for m in req.messages)
            return ModelResponse(result=[AIMessage(content="base")])

        response = composite.wrap_model_call(_make_model_request([HumanMessage(content="start")]), base_handler)

        assert log == [
            "m0:enter",
            "m1:enter",
            "m2:enter",
            "handler",
            "m2:exit",
            "m1:exit",
            "m0:exit",
        ]
        assert seen_in_handler == ["start", "in:m0", "in:m1", "in:m2"]
        assert isinstance(response, ModelResponse)
        assert [str(m.content) for m in response.result] == ["base", "out:m2", "out:m1", "out:m0"]

    @pytest.mark.asyncio
    async def test_async_wrap_model_call_onion_order_and_exception_propagation(self) -> None:
        log: list[str] = []
        composite = CompositePhaseMiddleware([_ModelWrapperMiddleware("m0", log), _ModelWrapperMiddleware("m1", log)])

        async def failing_handler(_req: ModelRequest[Any]) -> ModelResponse[Any]:
            log.append("handler:boom")
            raise RuntimeError("model failed")

        with pytest.raises(RuntimeError, match="model failed"):
            await composite.awrap_model_call(_make_model_request(), failing_handler)

        assert log == ["m0:aenter", "m1:aenter", "handler:boom", "m1:aerror", "m0:aerror"]

    def test_sync_wrap_model_call_exception_propagation(self) -> None:
        log: list[str] = []
        composite = CompositePhaseMiddleware([_ModelWrapperMiddleware("m0", log), _ModelWrapperMiddleware("m1", log)])

        def failing_handler(_req: ModelRequest[Any]) -> ModelResponse[Any]:
            log.append("handler:boom")
            raise ValueError("sync model failed")

        with pytest.raises(ValueError, match="sync model failed"):
            composite.wrap_model_call(_make_model_request(), failing_handler)

        assert log == ["m0:enter", "m1:enter", "handler:boom", "m1:error", "m0:error"]

    def test_wrap_model_call_normalizes_aimessage_and_merges_extended_commands_with_retry(self) -> None:
        attempts = 0

        class _OuterRetry(AgentMiddleware[Any, Any, Any]):
            def wrap_model_call(
                self,
                request: ModelRequest[Any],
                handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
            ) -> ExtendedModelResponse[Any]:
                first = handler(request)
                assert isinstance(first, ModelResponse)
                # Retry once to verify stale commands from attempt 1 are cleared
                second = handler(request)
                assert isinstance(second, ModelResponse)
                return ExtendedModelResponse(
                    model_response=second,
                    command=Command(update={"outer": "yes", "shared": "outer_wins"}),
                )

        class _InnerExtended(AgentMiddleware[Any, Any, Any]):
            def wrap_model_call(
                self,
                request: ModelRequest[Any],
                handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
            ) -> ExtendedModelResponse[Any]:
                nonlocal attempts
                attempts += 1
                resp = handler(request)
                return ExtendedModelResponse(
                    model_response=resp,
                    command=Command(update={"attempt": attempts, "shared": "inner"}),
                )

        class _InnermostAIMessage(AgentMiddleware[Any, Any, Any]):
            def wrap_model_call(
                self,
                request: ModelRequest[Any],
                handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
            ) -> AIMessage:
                _ = handler(request)
                return AIMessage(content="bare_ai")

        composite = CompositePhaseMiddleware([_OuterRetry(), _InnerExtended(), _InnermostAIMessage()])
        result = composite.wrap_model_call(
            _make_model_request(),
            lambda _r: ModelResponse(result=[AIMessage(content="raw")]),
        )

        assert isinstance(result, ExtendedModelResponse)
        assert [str(m.content) for m in result.model_response.result] == ["bare_ai"]
        assert result.command is not None
        assert result.command.update == {"attempt": 2, "outer": "yes", "shared": "outer_wins"}

    def test_sync_wrap_tool_call_onion_order_and_partial_skip(self) -> None:
        log: list[str] = []

        class _ModelOnly(AgentMiddleware[Any, Any, Any]):
            def wrap_model_call(
                self,
                request: ModelRequest[Any],
                handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
            ) -> ModelResponse[Any]:
                log.append("wrong_model_hook")
                return handler(request)

        composite = CompositePhaseMiddleware(
            [
                _ToolWrapperMiddleware("t0", log),
                _ModelOnly(),
                _ToolWrapperMiddleware("t1", log),
            ]
        )

        def base_tool(req: ToolCallRequest) -> ToolMessage:
            log.append("tool")
            return ToolMessage(content=",".join(req.tool_call["args"]["trace"]), tool_call_id="call_1")

        result = composite.wrap_tool_call(_make_tool_request(), base_tool)

        assert log == ["t0:enter", "t1:enter", "tool", "t1:exit", "t0:exit"]
        assert isinstance(result, ToolMessage)
        assert result.content == "t0,t1|out:t1|out:t0"

    @pytest.mark.asyncio
    async def test_async_wrap_tool_call_onion_order_and_exception_propagation(self) -> None:
        log: list[str] = []
        composite = CompositePhaseMiddleware([_ToolWrapperMiddleware("t0", log), _ToolWrapperMiddleware("t1", log)])

        async def failing_tool(_req: ToolCallRequest) -> ToolMessage:
            log.append("tool:boom")
            raise KeyError("missing")

        with pytest.raises(KeyError, match="missing"):
            await composite.awrap_tool_call(_make_tool_request(), failing_tool)

        assert log == ["t0:aenter", "t1:aenter", "tool:boom", "t1:aerror", "t0:aerror"]

    def test_sync_wrap_tool_call_exception_propagation_and_short_circuit(self) -> None:
        log: list[str] = []

        class _ShortCircuitTool(AgentMiddleware[Any, Any, Any]):
            def wrap_tool_call(
                self,
                request: ToolCallRequest,
                handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
            ) -> Command[Any]:
                log.append("short_circuit")
                return Command(update={"blocked": True})

        composite = CompositePhaseMiddleware(
            [
                _ToolWrapperMiddleware("t0", log),
                _ShortCircuitTool(),
                _ToolWrapperMiddleware("t2", log),
            ]
        )
        result = composite.wrap_tool_call(
            _make_tool_request(),
            lambda _r: (_ for _ in ()).throw(AssertionError("base handler should not run")),
        )

        assert log == ["t0:enter", "short_circuit", "t0:exit"]
        assert isinstance(result, Command)
        assert result.update == {"blocked": True}

        err_log: list[str] = []
        err_composite = CompositePhaseMiddleware([_ToolWrapperMiddleware("t0", err_log), _ToolWrapperMiddleware("t1", err_log)])

        def boom(_req: ToolCallRequest) -> ToolMessage:
            err_log.append("tool:boom")
            raise RuntimeError("tool exploded")

        with pytest.raises(RuntimeError, match="tool exploded"):
            err_composite.wrap_tool_call(_make_tool_request(), boom)

        assert err_log == ["t0:enter", "t1:enter", "tool:boom", "t1:error", "t0:error"]

    def test_wrapper_sync_async_mismatch_raises_not_implemented(self) -> None:
        class _AsyncOnlyModelWrapper(AgentMiddleware[Any, Any, Any]):
            async def awrap_model_call(
                self,
                request: ModelRequest[Any],
                handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
            ) -> ModelResponse[Any]:
                return await handler(request)

        composite = CompositePhaseMiddleware([_AsyncOnlyModelWrapper()])
        with pytest.raises(NotImplementedError):
            composite.wrap_model_call(
                _make_model_request(),
                lambda _r: ModelResponse(result=[AIMessage(content="ok")]),
            )


class _SchemaAlpha(AgentState[Any]):
    alpha_flag: NotRequired[bool]
    shared_val: NotRequired[int]


class _SchemaBeta(AgentState[Any], total=False):
    beta_items: Annotated[list[str], operator.add]
    shared_val: str
    internal_note: Annotated[str, PrivateStateAttr]


class TestStateSchemaMergingAndCreateAgentIntegration:
    """Merged state_schema preserves all custom fields and integrates cleanly with create_agent."""

    def test_state_schema_merges_multiple_custom_schemas_and_preserves_optionality(self) -> None:
        class _AlphaMW(AgentMiddleware[Any, Any, Any]):
            state_schema = _SchemaAlpha

        class _DefaultMW(AgentMiddleware[Any, Any, Any]):
            pass

        class _BetaMW(AgentMiddleware[Any, Any, Any]):
            state_schema = _SchemaBeta

        composite = CompositePhaseMiddleware([_AlphaMW(), _DefaultMW(), _BetaMW()])
        hints = get_type_hints(composite.state_schema, include_extras=True)

        assert "messages" in hints
        assert "alpha_flag" in hints
        assert "beta_items" in hints
        assert "internal_note" in hints
        # Later schema overrides earlier schema on shared field name
        assert hints["shared_val"] == NotRequired[str]
        # Optional keys from total=False TypedDict remain optional
        assert "beta_items" in composite.state_schema.__optional_keys__
        assert "internal_note" in composite.state_schema.__optional_keys__

        # Compatible with delta-mode state schema normalization (shallow copy)
        normalized = normalize_middleware_state_schemas([composite], mode="delta")
        assert len(normalized) == 1
        assert isinstance(normalized[0], CompositePhaseMiddleware)
        assert normalized[0] is not composite
        assert "alpha_flag" in get_type_hints(normalized[0].state_schema, include_extras=True)
        assert "beta_items" in get_type_hints(normalized[0].state_schema, include_extras=True)

    def test_child_tools_and_transformers_are_aggregated_as_tuples(self) -> None:
        @tool
        def ping(value: str) -> str:
            """Echo value."""
            return f"pong:{value}"

        sentinel_transformer = object()

        class _ToolDeclaringMW(AgentMiddleware[Any, Any, Any]):
            tools = [ping]
            transformers = (sentinel_transformer,)

        composite = CompositePhaseMiddleware([_ToolDeclaringMW()])
        assert composite.tools == (ping,)
        assert composite.transformers == (sentinel_transformer,)

    @pytest.mark.asyncio
    async def test_create_agent_collapses_nodes_preserves_custom_state_and_honors_jump_to(self) -> None:
        log: list[str] = []

        class _AlphaBefore(AgentMiddleware[Any, Any, Any]):
            state_schema = _SchemaAlpha

            def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                log.append("alpha:before_model")
                return {"alpha_flag": True}

        class _BetaBeforeAndAfter(AgentMiddleware[Any, Any, Any]):
            state_schema = _SchemaBeta

            def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                log.append("beta:before_model")
                assert state.get("alpha_flag") is True
                return {"beta_items": ["from_before"]}

            def after_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                log.append("beta:after_model")
                return {"beta_items": ["from_after"]}

        class _GammaAfter(AgentMiddleware[Any, Any, Any]):
            def after_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
                log.append("gamma:after_model")
                return None

        composite = CompositePhaseMiddleware(
            [_AlphaBefore(), _BetaBeforeAndAfter(), _GammaAfter()],
            name="phase_bundle",
        )
        fake_model = GenericFakeChatModel(messages=iter([AIMessage(content="hello from fake")]))
        agent = create_agent(model=fake_model, tools=[], middleware=[composite])

        # Only active lifecycle hooks become graph nodes (no before_agent or after_agent nodes!)
        graph_nodes = set(agent.nodes.keys())
        assert "phase_bundle.before_model" in graph_nodes
        assert "phase_bundle.after_model" in graph_nodes
        assert "phase_bundle.before_agent" not in graph_nodes
        assert "phase_bundle.after_agent" not in graph_nodes

        result = await agent.ainvoke({"messages": [HumanMessage(content="hi")]})
        assert log == [
            "alpha:before_model",
            "beta:before_model",
            "gamma:after_model",
            "beta:after_model",
        ]
        assert result["alpha_flag"] is True
        assert result["beta_items"] == ["from_before", "from_after"]

    @pytest.mark.asyncio
    async def test_create_agent_short_circuits_to_end_on_child_jump_to(self) -> None:
        log: list[str] = []

        class _Step1(AgentMiddleware[Any, Any, Any]):
            state_schema = _SchemaAlpha

            def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                log.append("step1")
                return {"alpha_flag": True}

        class _JumpToEnd(AgentMiddleware[Any, Any, Any]):
            @hook_config(can_jump_to=["end"])
            def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                log.append("jump_end")
                return {
                    "messages": [AIMessage(content="short-circuited")],
                    "jump_to": "end",
                }

        class _NeverRuns(AgentMiddleware[Any, Any, Any]):
            def before_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any]:
                log.append("never")
                return {}

        composite = CompositePhaseMiddleware(
            [_Step1(), _JumpToEnd(), _NeverRuns()],
            name="guard_phase",
        )
        # Empty iterator: if the model node were invoked, StopIteration would fail the test.
        fake_model = GenericFakeChatModel(messages=iter([]))
        agent = create_agent(model=fake_model, tools=[], middleware=[composite])

        result = await agent.ainvoke({"messages": [HumanMessage(content="blocked")]})
        assert log == ["step1", "jump_end"]
        assert result["alpha_flag"] is True
        assert result["messages"][-1].content == "short-circuited"

    @pytest.mark.asyncio
    async def test_async_wrap_model_call_merges_extended_commands_with_retry(self) -> None:
        attempts = 0

        class _AsyncOuterRetry(AgentMiddleware[Any, Any, Any]):
            async def awrap_model_call(
                self,
                request: ModelRequest[Any],
                handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
            ) -> ExtendedModelResponse[Any]:
                _ = await handler(request)
                second = await handler(request)
                return ExtendedModelResponse(
                    model_response=second,
                    command=Command(update={"outer": True, "shared": "outer"}),
                )

        class _AsyncInnerExtended(AgentMiddleware[Any, Any, Any]):
            async def awrap_model_call(
                self,
                request: ModelRequest[Any],
                handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
            ) -> ExtendedModelResponse[Any]:
                nonlocal attempts
                attempts += 1
                resp = await handler(request)
                return ExtendedModelResponse(
                    model_response=resp,
                    command=Command(update={"attempt": attempts, "shared": "inner"}),
                )

        composite = CompositePhaseMiddleware([_AsyncOuterRetry(), _AsyncInnerExtended()])

        async def base_handler(_r: ModelRequest[Any]) -> ModelResponse[Any]:
            return ModelResponse(result=[AIMessage(content="ok")])

        result = await composite.awrap_model_call(_make_model_request(), base_handler)
        assert isinstance(result, ExtendedModelResponse)
        assert result.command is not None
        assert result.command.update == {"attempt": 2, "outer": True, "shared": "outer"}

    def test_identical_child_state_schemas_preserve_schema_identity(self) -> None:
        class _First(AgentMiddleware[Any, Any, Any]):
            state_schema = _SchemaAlpha

        class _Second(AgentMiddleware[Any, Any, Any]):
            state_schema = _SchemaAlpha

        composite = CompositePhaseMiddleware([_First(), _Second()])
        assert composite.state_schema is _SchemaAlpha
