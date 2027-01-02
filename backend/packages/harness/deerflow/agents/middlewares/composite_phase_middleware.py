"""Phase-level composite middleware for folding multiple AgentMiddlewares into fewer graph nodes."""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Annotated, Any, NotRequired, Required, TypedDict, get_args, get_origin, get_type_hints

from langchain.agents.middleware.types import (
    AgentMiddleware,
    AgentState,
    ExtendedModelResponse,
    JumpTo,
    ModelCallResult,
    ModelRequest,
    ModelResponse,
    ToolCallRequest,
    _DefaultAgentState,
)
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.channels.base import BaseChannel
from langgraph.graph.message import add_messages
from langgraph.runtime import Runtime
from langgraph.types import Command, Overwrite

_LIFECYCLE_HOOKS: tuple[tuple[str, bool], ...] = (
    ("before_agent", False),
    ("before_model", False),
    ("after_model", True),
    ("after_agent", True),
)


def _overrides_method(middleware: AgentMiddleware[Any, Any, Any], method_name: str) -> bool:
    return getattr(type(middleware), method_name, None) is not getattr(AgentMiddleware, method_name, None)


def _collect_can_jump_to(middlewares: Sequence[AgentMiddleware[Any, Any, Any]], hook_name: str) -> tuple[JumpTo, ...]:
    """Collect deduplicated ``can_jump_to`` destinations declared on child hooks in order."""
    destinations: list[JumpTo] = []
    async_hook_name = f"a{hook_name}"
    for mw in middlewares:
        for method_name in (hook_name, async_hook_name):
            if not _overrides_method(mw, method_name):
                continue
            method = getattr(type(mw), method_name, None)
            raw = getattr(method, "__can_jump_to__", None)
            if raw:
                for dest in raw:
                    if dest not in destinations:
                        destinations.append(dest)
    return tuple(destinations)


def _make_lifecycle_sync_method(hook_name: str, *, reverse: bool, can_jump_to: tuple[JumpTo, ...]) -> Callable[..., dict[str, Any] | None]:
    def _hook(
        self: CompositePhaseMiddleware,
        state: AgentState[Any],
        runtime: Runtime[Any],
    ) -> dict[str, Any] | None:
        return self._run_lifecycle_sync(hook_name, state, runtime, reverse=reverse)

    _hook.__name__ = hook_name
    if can_jump_to:
        _hook.__can_jump_to__ = list(can_jump_to)  # type: ignore[attr-defined]
    return _hook


def _make_lifecycle_async_method(hook_name: str, *, reverse: bool, can_jump_to: tuple[JumpTo, ...]) -> Callable[..., Awaitable[dict[str, Any] | None]]:
    async def _ahook(
        self: CompositePhaseMiddleware,
        state: AgentState[Any],
        runtime: Runtime[Any],
    ) -> dict[str, Any] | None:
        return await self._run_lifecycle_async(hook_name, state, runtime, reverse=reverse)

    _ahook.__name__ = f"a{hook_name}"
    if can_jump_to:
        _ahook.__can_jump_to__ = list(can_jump_to)  # type: ignore[attr-defined]
    return _ahook


@functools.lru_cache(maxsize=128)
def _build_specialized_class(
    base_cls: type[CompositePhaseMiddleware],
    hook_specs: tuple[tuple[str, bool, tuple[JumpTo, ...]], ...],
) -> type[CompositePhaseMiddleware]:
    """Build a cached subclass exposing only active lifecycle hooks and their jump metadata.

    LangChain's ``create_agent`` inspects ``middleware.__class__.<hook>`` to decide
    which graph nodes and conditional jump edges to wire. Binding inactive lifecycle
    hooks back to ``AgentMiddleware.<hook>`` avoids creating empty graph nodes while
    keeping direct calls (which return ``None``) valid no-ops.
    """
    namespace: dict[str, Any] = {"__module__": base_cls.__module__}
    reverse_map = dict(_LIFECYCLE_HOOKS)
    for hook_name, is_active, can_jump_to in hook_specs:
        async_hook_name = f"a{hook_name}"
        if not is_active:
            namespace[hook_name] = getattr(AgentMiddleware, hook_name)
            namespace[async_hook_name] = getattr(AgentMiddleware, async_hook_name)
        else:
            reverse = reverse_map[hook_name]
            namespace[hook_name] = _make_lifecycle_sync_method(hook_name, reverse=reverse, can_jump_to=can_jump_to)
            namespace[async_hook_name] = _make_lifecycle_async_method(hook_name, reverse=reverse, can_jump_to=can_jump_to)

    specialized = type(base_cls.__name__, (base_cls,), namespace)
    specialized.__qualname__ = base_cls.__qualname__
    return specialized


def _merge_state_schemas(middlewares: Sequence[AgentMiddleware[Any, Any, Any]]) -> type[Any]:
    """Merge declared ``state_schema`` classes in declaration order without losing custom fields."""
    custom_schemas: list[type[Any]] = []
    for mw in middlewares:
        schema = getattr(mw, "state_schema", None)
        if schema is not None and schema is not AgentState and schema is not _DefaultAgentState:
            custom_schemas.append(schema)

    if not custom_schemas:
        return AgentState
    # Deduplicate keeping last occurrence to match LangChain's last-wins schema merge
    # and avoid dynamic TypedDict creation when all children share one schema (e.g. ThreadState).
    unique_schemas = list(reversed(dict.fromkeys(reversed(custom_schemas))))
    if len(unique_schemas) == 1:
        return unique_schemas[0]

    merged_annotations: dict[str, Any] = dict(get_type_hints(AgentState, include_extras=True))
    for schema in unique_schemas:
        hints = get_type_hints(schema, include_extras=True)
        optional_keys: frozenset[str] = getattr(schema, "__optional_keys__", frozenset())
        for field_name, field_type in hints.items():
            origin = get_origin(field_type)
            if field_name in optional_keys and origin not in (NotRequired, Required):
                field_type = NotRequired[field_type]
            merged_annotations[field_name] = field_type

    return TypedDict("CompositePhaseState", merged_annotations)  # type: ignore[operator]


def _extract_field_reducer(field_type: Any) -> Callable[[Any, Any], Any] | None:
    """Extract a binary reducer callable from a TypedDict field annotation, if present."""
    origin = get_origin(field_type)
    if origin in (Required, NotRequired):
        args = get_args(field_type)
        if args:
            field_type = args[0]
            origin = get_origin(field_type)
    if origin is not Annotated:
        return None
    for meta in get_args(field_type)[1:]:
        if isinstance(meta, BaseChannel):
            operator_fn = getattr(meta, "operator", None)
            if callable(operator_fn):
                return operator_fn
            return None
        if callable(meta) and not isinstance(meta, type):
            return meta
    return None


def _extract_schema_reducers(schema: type[Any]) -> dict[str, Callable[[Any, Any], Any]]:
    reducers: dict[str, Callable[[Any, Any], Any]] = {}
    for field_name, field_type in get_type_hints(schema, include_extras=True).items():
        reducer = _extract_field_reducer(field_type)
        if reducer is not None:
            reducers[field_name] = reducer
    return reducers


def _as_message_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else [value]


def _should_short_circuit(update: Mapping[str, Any]) -> bool:
    jump_value = update.get("jump_to")
    if isinstance(jump_value, Overwrite):
        jump_value = jump_value.value
    return bool(jump_value)


def _apply_update(
    *,
    working_state: dict[str, Any],
    merged_update: dict[str, Any],
    update: Mapping[str, Any],
    reducers: Mapping[str, Callable[[Any, Any], Any]],
) -> None:
    """Merge a child middleware's state update into both the working state and returned update."""
    for key, value in update.items():
        if isinstance(value, Overwrite):
            working_state[key] = value.value
            merged_update[key] = value
            continue

        if key == "messages":
            working_state["messages"] = add_messages(working_state.get("messages", []), value)
            if "messages" in merged_update:
                prev = merged_update["messages"]
                if isinstance(prev, Overwrite):
                    merged_update["messages"] = Overwrite(add_messages(prev.value, value))
                else:
                    merged_update["messages"] = _as_message_list(prev) + _as_message_list(value)
            else:
                merged_update["messages"] = value
            continue

        reducer = reducers.get(key)
        if reducer is not None:
            if key in working_state:
                working_state[key] = reducer(working_state[key], value)
            else:
                working_state[key] = value

            if key in merged_update:
                prev = merged_update[key]
                if isinstance(prev, Overwrite):
                    merged_update[key] = Overwrite(reducer(prev.value, value))
                else:
                    merged_update[key] = reducer(prev, value)
            else:
                merged_update[key] = value
        else:
            working_state[key] = value
            merged_update[key] = value


def _unpack_model_call_result(
    result: ModelCallResult[Any],
) -> tuple[ModelResponse[Any], Command[Any] | None]:
    if isinstance(result, ExtendedModelResponse):
        return result.model_response, result.command
    if isinstance(result, AIMessage):
        return ModelResponse(result=[result], structured_response=None), None
    return result, None


def _merge_commands(
    commands: Sequence[Command[Any]],
    reducers: Mapping[str, Callable[[Any, Any], Any]],
) -> Command[Any] | None:
    """Merge inner-first accumulated ``Command`` instances into a single ``Command``."""
    if not commands:
        return None
    if len(commands) == 1:
        return commands[0]

    merged_update: dict[str, Any] = {}
    working_state: dict[str, Any] = {}
    goto: Any = ()
    resume: Any = None
    graph: str | None = None

    for cmd in commands:
        if isinstance(cmd.update, Mapping):
            _apply_update(
                working_state=working_state,
                merged_update=merged_update,
                update=cmd.update,
                reducers=reducers,
            )
        if cmd.goto:
            goto = cmd.goto
        if cmd.resume is not None:
            resume = cmd.resume
        if cmd.graph is not None:
            graph = cmd.graph

    return Command(
        graph=graph,
        update=merged_update or None,
        resume=resume,
        goto=goto,
    )


class CompositePhaseMiddleware(AgentMiddleware[AgentState[Any], Any, Any]):
    """Compose an ordered sequence of ``AgentMiddleware`` instances into a single middleware."""

    def __new__(
        cls,
        middlewares: Sequence[AgentMiddleware[Any, Any, Any]] = (),
        *,
        name: str | None = None,
    ) -> CompositePhaseMiddleware:
        items = tuple(middlewares)
        hook_specs = tuple(
            (
                hook_name,
                any(_overrides_method(mw, hook_name) or _overrides_method(mw, f"a{hook_name}") for mw in items),
                _collect_can_jump_to(items, hook_name),
            )
            for hook_name, _ in _LIFECYCLE_HOOKS
        )
        specialized_cls = _build_specialized_class(cls, hook_specs)
        return super().__new__(specialized_cls)

    def __init__(
        self,
        middlewares: Sequence[AgentMiddleware[Any, Any, Any]],
        *,
        name: str | None = None,
    ) -> None:
        super().__init__()
        self._middlewares: tuple[AgentMiddleware[Any, Any, Any], ...] = tuple(middlewares)
        self._name: str = name if name is not None else type(self).__name__
        self.state_schema: type[Any] = _merge_state_schemas(self._middlewares)
        self._reducers: dict[str, Callable[[Any, Any], Any]] = _extract_schema_reducers(self.state_schema)
        self.tools: tuple[BaseTool, ...] = tuple(tool for mw in self._middlewares for tool in getattr(mw, "tools", ()))
        self.transformers: tuple[Any, ...] = tuple(factory for mw in self._middlewares for factory in getattr(mw, "transformers", ()))
        self._model_wrappers: tuple[AgentMiddleware[Any, Any, Any], ...] = tuple(mw for mw in self._middlewares if _overrides_method(mw, "wrap_model_call") or _overrides_method(mw, "awrap_model_call"))
        self._tool_wrappers: tuple[AgentMiddleware[Any, Any, Any], ...] = tuple(mw for mw in self._middlewares if _overrides_method(mw, "wrap_tool_call") or _overrides_method(mw, "awrap_tool_call"))

    def __copy__(self) -> CompositePhaseMiddleware:
        cloned = object.__new__(type(self))
        cloned.__dict__.update(self.__dict__)
        return cloned

    @property
    def name(self) -> str:
        return self._name

    @property
    def middlewares(self) -> tuple[AgentMiddleware[Any, Any, Any], ...]:
        return self._middlewares

    def _run_lifecycle_sync(
        self,
        hook_name: str,
        state: AgentState[Any],
        runtime: Runtime[Any],
        *,
        reverse: bool,
    ) -> dict[str, Any] | None:
        ordered = tuple(reversed(self._middlewares)) if reverse else self._middlewares
        async_hook_name = f"a{hook_name}"
        working_state: dict[str, Any] = dict(state)
        merged_update: dict[str, Any] = {}

        for mw in ordered:
            has_sync = _overrides_method(mw, hook_name)
            has_async = _overrides_method(mw, async_hook_name)
            if not has_sync and not has_async:
                continue
            if not has_sync:
                msg = f"Synchronous implementation of {hook_name} is not available on {mw.name}; only {async_hook_name} is implemented."
                raise NotImplementedError(msg)

            update = getattr(mw, hook_name)(working_state, runtime)
            if update:
                _apply_update(
                    working_state=working_state,
                    merged_update=merged_update,
                    update=update,
                    reducers=self._reducers,
                )
                if _should_short_circuit(update):
                    break

        return merged_update or None

    async def _run_lifecycle_async(
        self,
        hook_name: str,
        state: AgentState[Any],
        runtime: Runtime[Any],
        *,
        reverse: bool,
    ) -> dict[str, Any] | None:
        ordered = tuple(reversed(self._middlewares)) if reverse else self._middlewares
        async_hook_name = f"a{hook_name}"
        working_state: dict[str, Any] = dict(state)
        merged_update: dict[str, Any] = {}

        for mw in ordered:
            has_async = _overrides_method(mw, async_hook_name)
            has_sync = _overrides_method(mw, hook_name)
            if not has_async and not has_sync:
                continue

            if has_async:
                update = await getattr(mw, async_hook_name)(working_state, runtime)
            else:
                update = getattr(mw, hook_name)(working_state, runtime)

            if update:
                _apply_update(
                    working_state=working_state,
                    merged_update=merged_update,
                    update=update,
                    reducers=self._reducers,
                )
                if _should_short_circuit(update):
                    break

        return merged_update or None

    def before_agent(self, state: AgentState[Any], runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._run_lifecycle_sync("before_agent", state, runtime, reverse=False)

    async def abefore_agent(self, state: AgentState[Any], runtime: Runtime[Any]) -> dict[str, Any] | None:
        return await self._run_lifecycle_async("before_agent", state, runtime, reverse=False)

    def before_model(self, state: AgentState[Any], runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._run_lifecycle_sync("before_model", state, runtime, reverse=False)

    async def abefore_model(self, state: AgentState[Any], runtime: Runtime[Any]) -> dict[str, Any] | None:
        return await self._run_lifecycle_async("before_model", state, runtime, reverse=False)

    def after_model(self, state: AgentState[Any], runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._run_lifecycle_sync("after_model", state, runtime, reverse=True)

    async def aafter_model(self, state: AgentState[Any], runtime: Runtime[Any]) -> dict[str, Any] | None:
        return await self._run_lifecycle_async("after_model", state, runtime, reverse=True)

    def after_agent(self, state: AgentState[Any], runtime: Runtime[Any]) -> dict[str, Any] | None:
        return self._run_lifecycle_sync("after_agent", state, runtime, reverse=True)

    async def aafter_agent(self, state: AgentState[Any], runtime: Runtime[Any]) -> dict[str, Any] | None:
        return await self._run_lifecycle_async("after_agent", state, runtime, reverse=True)

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelCallResult[Any]:
        if not self._model_wrappers:
            return handler(request)

        def invoke_layer(index: int, req: ModelRequest[Any]) -> tuple[ModelResponse[Any], list[Command[Any]]]:
            if index >= len(self._model_wrappers):
                return handler(req), []

            mw = self._model_wrappers[index]
            inner_commands: list[Command[Any]] = []

            def next_handler(next_req: ModelRequest[Any]) -> ModelResponse[Any]:
                inner_commands.clear()
                resp, cmds = invoke_layer(index + 1, next_req)
                inner_commands.extend(cmds)
                return resp

            raw_result = mw.wrap_model_call(req, next_handler)
            model_response, own_command = _unpack_model_call_result(raw_result)
            commands = list(inner_commands)
            if own_command is not None:
                commands.append(own_command)
            return model_response, commands

        model_response, commands = invoke_layer(0, request)
        merged_command = _merge_commands(commands, self._reducers)
        if merged_command is not None:
            return ExtendedModelResponse(model_response=model_response, command=merged_command)
        return model_response

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], Awaitable[ModelResponse[Any]]],
    ) -> ModelCallResult[Any]:
        if not self._model_wrappers:
            return await handler(request)

        async def invoke_layer(index: int, req: ModelRequest[Any]) -> tuple[ModelResponse[Any], list[Command[Any]]]:
            if index >= len(self._model_wrappers):
                return await handler(req), []

            mw = self._model_wrappers[index]
            inner_commands: list[Command[Any]] = []

            async def next_handler(next_req: ModelRequest[Any]) -> ModelResponse[Any]:
                inner_commands.clear()
                resp, cmds = await invoke_layer(index + 1, next_req)
                inner_commands.extend(cmds)
                return resp

            raw_result = await mw.awrap_model_call(req, next_handler)
            model_response, own_command = _unpack_model_call_result(raw_result)
            commands = list(inner_commands)
            if own_command is not None:
                commands.append(own_command)
            return model_response, commands

        model_response, commands = await invoke_layer(0, request)
        merged_command = _merge_commands(commands, self._reducers)
        if merged_command is not None:
            return ExtendedModelResponse(model_response=model_response, command=merged_command)
        return model_response

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        if not self._tool_wrappers:
            return handler(request)

        def invoke_layer(index: int, req: ToolCallRequest) -> ToolMessage | Command[Any]:
            if index >= len(self._tool_wrappers):
                return handler(req)
            mw = self._tool_wrappers[index]
            return mw.wrap_tool_call(req, lambda next_req: invoke_layer(index + 1, next_req))

        return invoke_layer(0, request)

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        if not self._tool_wrappers:
            return await handler(request)

        async def invoke_layer(index: int, req: ToolCallRequest) -> ToolMessage | Command[Any]:
            if index >= len(self._tool_wrappers):
                return await handler(req)
            mw = self._tool_wrappers[index]

            async def next_handler(next_req: ToolCallRequest) -> ToolMessage | Command[Any]:
                return await invoke_layer(index + 1, next_req)

            return await mw.awrap_tool_call(req, next_handler)

        return await invoke_layer(0, request)
