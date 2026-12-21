"""Unit tests for the ``ToolAssembler`` seam (candidate #5, ticket T1).

The seam is a pure addition in this ticket: no production path consumes it
yet (provider registration and call-site migration land in T2-T4). These
tests pin the contract with the real ``KnowledgeScope`` /
``adapt_knowledge_tools`` dependencies where they are cheap, and with
dependency stubs where the stock assembly or the local-tool builder would
otherwise reach the runtime.
"""

from __future__ import annotations

import contextvars
from dataclasses import FrozenInstanceError
from types import SimpleNamespace
from typing import Any

import pytest
from agentplatform_extension.knowledge.scope import KnowledgeScope
from langchain_core.tools import StructuredTool

import deerflow.tools.tools
from app.agentplatform import tool_adapter
from app.agentplatform.tool_adapter import (
    ToolAssembler,
    ToolAssemblyRequest,
    ToolScopeBinding,
    bind_lead_tool_assembly,
    bind_workflow_tool_scope,
    effective_tool_groups,
    narrow_knowledge_scope,
)
from deerflow.agents.lead_agent.agent import _intersect_tool_groups

assembler = ToolAssembler()


def _tool(name: str) -> SimpleNamespace:
    return SimpleNamespace(name=name)


def _names(tools: Any) -> list[str]:
    return [tool.name for tool in tools]


_FULL_SCOPE = KnowledgeScope.from_bindings(
    {"kb-a": "ds-a", "kb-b": "ds-b"},
    ready_document_ids={"ds-a": ("doc-1", "doc-2"), "ds-b": ("doc-3",)},
    retrieval_profiles={"ds-a": {"top_k": 5}},
    revision_metadata={"ds-a": {"revision": 1}, "ds-b": {"revision": 2}},
)


# --- Tool-group intersection (pure rule + harness parity) --------------------

# (declared, runner, expected) — the four-state matrix plus the dedup/order
# rules pinned by both existing implementations.
_GROUP_INTERSECTION_CASES = [
    (None, None, None),
    (None, frozenset(), []),
    (None, frozenset({"web", "sandbox"}), ["sandbox", "web"]),
    ([], None, []),
    ([], frozenset({"web"}), []),
    (["web", "sandbox", "web"], None, ["web", "sandbox"]),
    (["sandbox", "web"], None, ["sandbox", "web"]),
    (["sandbox", "web"], frozenset({"web", "docs"}), ["web"]),
    (["web"], frozenset(), []),
    (["ghost"], frozenset({"web"}), []),
]


@pytest.mark.parametrize(("declared", "runner", "expected"), _GROUP_INTERSECTION_CASES)
def test_effective_tool_groups_rules(declared: list[str] | None, runner: frozenset[str] | None, expected: list[str] | None) -> None:
    assert effective_tool_groups(declared, runner) == expected


@pytest.mark.parametrize(("declared", "runner"), [(case[0], case[1]) for case in _GROUP_INTERSECTION_CASES])
def test_effective_tool_groups_parity_with_harness(declared: list[str] | None, runner: frozenset[str] | None) -> None:
    """The seam rule must stay identical to the harness lead-agent intersection
    (``deerflow.agents.lead_agent.agent._intersect_tool_groups``), which the
    frozen canonical assembly still computes internally (PATCH-010 stays put).
    """
    assert effective_tool_groups(declared, runner) == _intersect_tool_groups(declared, runner)


# --- Knowledge-scope narrowing ------------------------------------------------


def test_narrow_knowledge_scope_none_scope_fails_closed() -> None:
    # A2: a missing workflow knowledge scope is treated as the empty scope,
    # so the raw knowledge tool is dropped instead of passed through.
    assert narrow_knowledge_scope(None, frozenset({"kb-a"})) == KnowledgeScope()
    assert narrow_knowledge_scope(None, None) == KnowledgeScope()


def test_narrow_knowledge_scope_none_ids_keeps_scope_unchanged() -> None:
    # ``declared_ids is None`` means "do not narrow" (workflow tool nodes use
    # the workflow-level scope as-is).
    assert narrow_knowledge_scope(_FULL_SCOPE, None) == _FULL_SCOPE


def test_narrow_knowledge_scope_empty_ids_fail_closed() -> None:
    narrowed = narrow_knowledge_scope(_FULL_SCOPE, frozenset())
    assert narrowed == KnowledgeScope()
    assert narrowed.bindings == ()


def test_narrow_knowledge_scope_filters_by_declared_logical_ids() -> None:
    narrowed = narrow_knowledge_scope(_FULL_SCOPE, frozenset({"kb-a"}))
    assert narrowed.bindings == (("kb-a", "ds-a"),)
    assert narrowed.ready_document_ids == (("ds-a", ("doc-1", "doc-2")),)
    assert narrowed.retrieval_profiles == (("ds-a", (("top_k", 5),)),)


def test_narrow_knowledge_scope_preserves_revision_metadata() -> None:
    """Narrowing restricts the *declared dependency range*; it must not drop
    scope fields (B1). ``revision_metadata`` survives for the datasets the
    kept bindings resolve to, exactly like ``ready_document_ids`` /
    ``retrieval_profiles``; undeclared datasets are filtered out."""
    narrowed = narrow_knowledge_scope(_FULL_SCOPE, frozenset({"kb-a"}))
    assert _FULL_SCOPE.revision_metadata == (("ds-a", (("revision", 1),)), ("ds-b", (("revision", 2),)))
    assert narrowed.revision_metadata == (("ds-a", (("revision", 1),)),)


def test_narrow_knowledge_scope_unknown_ids_drop_every_binding() -> None:
    narrowed = narrow_knowledge_scope(_FULL_SCOPE, frozenset({"kb-zzz"}))
    assert narrowed.bindings == ()
    assert narrowed.ready_document_ids == ()
    assert narrowed.retrieval_profiles == ()
    assert narrowed.revision_metadata == ()


# --- scope_tools ---------------------------------------------------------------


def test_scope_tools_none_scope_returns_unchanged_copy() -> None:
    tools = [_tool("knowledge_search"), _tool("write_file")]
    result = assembler.scope_tools(tools, None)
    assert _names(result) == ["knowledge_search", "write_file"]
    assert result is not tools


def test_scope_tools_replaces_knowledge_tool_in_place() -> None:
    original = _tool("knowledge_search")
    write_file = _tool("write_file")
    result = assembler.scope_tools([original, write_file], _FULL_SCOPE)
    assert _names(result) == ["knowledge_search", "write_file"]
    assert result[0] is not original
    assert getattr(result[0], "args_schema", None) is not None
    # Non-knowledge tools are carried over untouched, in order.
    assert result[1] is write_file


def test_scope_tools_empty_bindings_drop_the_knowledge_tool() -> None:
    result = assembler.scope_tools([_tool("knowledge_search"), _tool("write_file")], KnowledgeScope())
    assert _names(result) == ["write_file"]


def test_scope_tools_keeps_non_knowledge_tools_untouched() -> None:
    tools = [_tool("write_file"), _tool("bash")]
    result = assembler.scope_tools(tools, _FULL_SCOPE)
    assert all(result[index] is tools[index] for index in range(len(tools)))


def test_scope_tools_single_knowledge_tool_with_empty_scope_is_empty() -> None:
    assert assembler.scope_tools([_tool("knowledge_search")], KnowledgeScope()) == []


def test_scope_tools_accepts_local_search_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    # The adapter wiring for device-local datasets (#113); dispatch semantics
    # themselves belong to ``adapt_knowledge_tools`` and its own tests. The
    # dispatch callable must reach ``adapt_knowledge_tools`` unchanged — a
    # dropped ``local_search`` would silently deny every local dataset search.
    def local_search(query: str, dataset_id: str) -> Any:
        return None

    recorded: dict[str, Any] = {}

    def recording_adapt(tools: list[Any], scope: Any, *, local_search: Any = None) -> list[Any]:
        recorded["local_search"] = local_search
        return [_tool(tool.name) for tool in tools]

    monkeypatch.setattr(tool_adapter, "adapt_knowledge_tools", recording_adapt)
    result = assembler.scope_tools([_tool("knowledge_search")], _FULL_SCOPE, local_search=local_search)
    assert _names(result) == ["knowledge_search"]
    assert recorded["local_search"] is local_search


# --- mount_local_tools ---------------------------------------------------------


def _stub_local_tool_builder(monkeypatch: pytest.MonkeyPatch) -> tuple[list[Any], dict[str, Any]]:
    sentinel = [_tool("local_device"), _tool("local_shell")]
    calls: dict[str, Any] = {}

    def fake_build(authorization: Any, executor: Any, *, descriptors: Any = None) -> list[Any]:
        calls["authorization"] = authorization
        calls["executor"] = executor
        calls["descriptors"] = descriptors
        return sentinel

    monkeypatch.setattr(tool_adapter, "build_langchain_local_tools", fake_build)
    return sentinel, calls


def test_mount_local_tools_appends_builder_output_at_the_end(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_local_tool_builder(monkeypatch)
    authorization = object()
    executor = object()
    descriptors = {"local_device": {"type": "object"}}
    request = ToolAssemblyRequest(
        local_authorization=authorization,
        local_tool_executor=executor,
        local_tool_descriptors=descriptors,
    )
    result = assembler.mount_local_tools([_tool("write_file")], request)
    assert _names(result) == ["write_file", "local_device", "local_shell"]


def test_mount_local_tools_passes_request_fields_to_the_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_local_tool_builder(monkeypatch)
    authorization = object()
    executor = object()
    descriptors = {"local_device": {"type": "object"}}
    request = ToolAssemblyRequest(
        local_authorization=authorization,
        local_tool_executor=executor,
        local_tool_descriptors=descriptors,
    )
    # Re-run through a recording builder to pin the exact call shape.
    recorded: dict[str, Any] = {}

    def fake_build(auth: Any, exec_obj: Any, *, descriptors: Any = None) -> list[Any]:
        recorded["authorization"] = auth
        recorded["executor"] = exec_obj
        recorded["descriptors"] = descriptors
        return []

    monkeypatch.setattr(tool_adapter, "build_langchain_local_tools", fake_build)
    assembler.mount_local_tools([], request)
    assert recorded["authorization"] is authorization
    assert recorded["executor"] is executor
    assert recorded["descriptors"] is descriptors


@pytest.mark.parametrize(
    ("authorization", "executor"),
    [(object(), None), (None, object()), (None, None)],
)
def test_mount_local_tools_requires_both_authorization_and_executor(
    monkeypatch: pytest.MonkeyPatch,
    authorization: Any,
    executor: Any,
) -> None:
    _, calls = _stub_local_tool_builder(monkeypatch)
    request = ToolAssemblyRequest(local_authorization=authorization, local_tool_executor=executor)
    result = assembler.mount_local_tools([_tool("write_file")], request)
    assert _names(result) == ["write_file"]
    assert not calls


# --- assemble ------------------------------------------------------------------


def _stub_stock_factory(monkeypatch: pytest.MonkeyPatch, tools: list[Any]) -> dict[str, Any]:
    """Replace the stock module attribute.

    ``ToolAssembler`` must resolve ``deerflow.tools.tools.get_available_tools``
    at call time (ticket T1: dynamic lookup keeps tests off the package
    attribute), so this stub is only observed if the seam reads the module
    attribute per assembly.
    """
    calls: dict[str, Any] = {}

    def fake_factory(**kwargs: Any) -> list[Any]:
        calls.update(kwargs)
        return list(tools)

    monkeypatch.setattr(deerflow.tools.tools, "get_available_tools", fake_factory)
    return calls


def test_assemble_calls_stock_with_intersection_and_every_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _stub_stock_factory(monkeypatch, [_tool("knowledge_search"), _tool("write_file")])
    request = ToolAssemblyRequest(
        declared_groups=["web", "sandbox"],
        runner_allowed_groups=frozenset({"sandbox", "docs"}),
        model_name="vision-model",
        subagent_enabled=True,
        include_mcp=False,
        include_upload_tool=False,
        include_conversation_reader=True,
        app_config="app-config",
    )
    result = assembler.assemble(request)
    assert calls == {
        "groups": ["sandbox"],
        "include_mcp": False,
        "model_name": "vision-model",
        "subagent_enabled": True,
        "include_upload_tool": False,
        "include_conversation_reader": True,
        "app_config": "app-config",
    }
    assert _names(result) == ["knowledge_search", "write_file"]


def test_assemble_defaults_reach_stock_as_none_and_false(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _stub_stock_factory(monkeypatch, [])
    assembler.assemble(ToolAssemblyRequest())
    assert calls == {
        "groups": None,
        "include_mcp": True,
        "model_name": None,
        "subagent_enabled": False,
        "include_upload_tool": True,
        "include_conversation_reader": False,
        "app_config": None,
    }


def test_assemble_fixed_order_scope_then_local_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_stock_factory(monkeypatch, [_tool("knowledge_search"), _tool("write_file")])
    _stub_local_tool_builder(monkeypatch)
    request = ToolAssemblyRequest(
        knowledge_scope=KnowledgeScope(),  # empty bindings: drop knowledge_search
        local_authorization=object(),
        local_tool_executor=object(),
    )
    result = assembler.assemble(request)
    assert _names(result) == ["write_file", "local_device", "local_shell"]


def test_assemble_scope_none_keeps_knowledge_tool_and_skips_local(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_stock_factory(monkeypatch, [_tool("knowledge_search"), _tool("write_file")])
    _, calls = _stub_local_tool_builder(monkeypatch)
    request = ToolAssemblyRequest(local_authorization=object())  # executor missing
    result = assembler.assemble(request)
    assert _names(result) == ["knowledge_search", "write_file"]
    assert not calls


def test_assemble_suspends_an_active_binding_for_the_stock_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicit ``assemble`` call must see a clean stock list even inside an
    active binding: the stock factory observes ``_PENDING_TOOL_ASSEMBLY`` as
    ``None`` during the call (its tail then passes the list through untouched),
    and the outer binding is restored before ``assemble`` returns so it keeps
    governing every assembly after this call."""
    observed: list[Any] = []

    def fake_factory(**kwargs: Any) -> list[Any]:
        observed.append(tool_adapter._PENDING_TOOL_ASSEMBLY.get())
        return [_tool("knowledge_search"), _tool("write_file")]

    monkeypatch.setattr(deerflow.tools.tools, "get_available_tools", fake_factory)
    scope = KnowledgeScope.from_bindings({"kb-a": "ds-a"})

    with bind_lead_tool_assembly(knowledge_scope=scope):
        result = assembler.assemble(ToolAssemblyRequest(knowledge_scope=scope))
        assert tool_adapter._PENDING_TOOL_ASSEMBLY.get() is not None

    assert observed == [None]
    assert tool_adapter._PENDING_TOOL_ASSEMBLY.get() is None
    # The request scope is still applied exactly once through ``scope_tools``.
    assert getattr(result[0], "args_schema", None) is not None


def test_assemble_under_lead_binding_mounts_request_local_tools_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Under a bound local-tool pair, an explicit ``assemble`` call with its own
    local pair mounts the local tools exactly once — the request's pair. (The
    pre-isolation stock tail mounted the binding's pair and ``assemble`` the
    request's, duplicating the tool names past the stock dedup.)"""
    _stub_stock_factory(monkeypatch, [_tool("knowledge_search")])
    build_calls: list[tuple[Any, Any]] = []

    def fake_build(authorization: Any, executor: Any, *, descriptors: Any = None) -> list[Any]:
        build_calls.append((authorization, executor))
        return [_tool("local_device")]

    monkeypatch.setattr(tool_adapter, "build_langchain_local_tools", fake_build)
    request_auth = object()
    request_executor = object()
    request = ToolAssemblyRequest(local_authorization=request_auth, local_tool_executor=request_executor)
    with bind_lead_tool_assembly(local_authorization=object(), local_tool_executor=object()):
        result = assembler.assemble(request)
    assert _names(result) == ["knowledge_search", "local_device"]
    assert build_calls == [(request_auth, request_executor)]


def test_assemble_passes_local_knowledge_search_to_the_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    """``assemble`` must hand ``request.local_knowledge_search`` to the
    knowledge adapter unchanged (device-local retrieval, #113)."""
    _stub_stock_factory(monkeypatch, [_tool("knowledge_search"), _tool("write_file")])
    recorded: dict[str, Any] = {}

    def recording_adapt(tools: list[Any], scope: Any, *, local_search: Any = None) -> list[Any]:
        recorded["local_search"] = local_search
        return [_tool(tool.name) for tool in tools]

    monkeypatch.setattr(tool_adapter, "adapt_knowledge_tools", recording_adapt)

    def local_search(query: str, dataset_id: str) -> Any:
        return None

    request = ToolAssemblyRequest(knowledge_scope=_FULL_SCOPE, local_knowledge_search=local_search)
    result = assembler.assemble(request)
    assert _names(result) == ["knowledge_search", "write_file"]
    assert recorded["local_search"] is local_search


@pytest.mark.asyncio
async def test_assemble_dispatches_local_dataset_through_local_knowledge_search(monkeypatch: pytest.MonkeyPatch) -> None:
    """End-to-end wiring for #113: a ``local:`` dataset binding resolves through
    the adapted tool into ``request.local_knowledge_search`` — never the
    provider (a local KB must not silently fall back to a provider)."""

    async def _provider(query: str, *, dataset_ids: list[str] | None = None, **kwargs: Any) -> dict:
        raise AssertionError("a device-local dataset must never reach the provider")

    knowledge_tool = StructuredTool.from_function(coroutine=_provider, name="knowledge_search", description="search")
    _stub_stock_factory(monkeypatch, [knowledge_tool])
    dispatched: list[tuple[str, str]] = []

    def local_search(query: str, dataset_id: str) -> Any:
        dispatched.append((query, dataset_id))
        return {"results": ["local-hit"]}

    scope = KnowledgeScope.from_bindings({"kb-local": "local:rev-1"})
    request = ToolAssemblyRequest(knowledge_scope=scope, local_knowledge_search=local_search)
    result = assembler.assemble(request)
    assert _names(result) == ["knowledge_search"]
    outcome = await result[0].ainvoke({"query": "q", "knowledge_base": "kb-local"})
    assert outcome == {"results": ["local-hit"]}
    assert dispatched == [("q", "local:rev-1")]


# --- apply_tool_scopes (ToolScopeAdapter protocol) ------------------------------


def test_apply_tool_scopes_without_binding_is_passthrough() -> None:
    tools = [_tool("knowledge_search"), _tool("write_file")]
    result = assembler.apply_tool_scopes(tools, subagent_enabled=False)
    assert result is tools


def test_apply_tool_scopes_workflow_binding_fail_closed_for_non_subagent() -> None:
    tools = [_tool("knowledge_search"), _tool("write_file")]
    with bind_workflow_tool_scope(_FULL_SCOPE):
        result = assembler.apply_tool_scopes(tools, subagent_enabled=False)
    assert _names(result) == ["write_file"]


def test_apply_tool_scopes_workflow_binding_adapts_for_subagent() -> None:
    original = _tool("knowledge_search")
    tools = [original, _tool("write_file")]
    with bind_workflow_tool_scope(_FULL_SCOPE):
        result = assembler.apply_tool_scopes(tools, subagent_enabled=True)
    assert _names(result) == ["knowledge_search", "write_file"]
    assert result[0] is not original
    assert getattr(result[0], "args_schema", None) is not None


def test_apply_tool_scopes_workflow_binding_without_scope_fails_closed() -> None:
    # A2: a workflow binding with a missing (``None``) scope must not pass the
    # raw knowledge tool through for either subagent or non-subagent assembly.
    tools = [_tool("knowledge_search"), _tool("write_file")]
    with bind_workflow_tool_scope(None):
        binding = tool_adapter._PENDING_TOOL_ASSEMBLY.get()
        assert binding is not None
        assert binding.knowledge_scope == KnowledgeScope()
        non_subagent = assembler.apply_tool_scopes(tools, subagent_enabled=False)
        subagent = assembler.apply_tool_scopes(tools, subagent_enabled=True)
    assert _names(non_subagent) == ["write_file"]
    assert _names(subagent) == ["write_file"]


def test_apply_tool_scopes_fail_closed_binding_without_scope_fails_closed() -> None:
    # Defense in depth: a workflow-marked binding constructed directly with a
    # missing scope still drops the raw knowledge tool while mounting local
    # tools independently.
    tools = [_tool("knowledge_search"), _tool("write_file")]
    token = tool_adapter._PENDING_TOOL_ASSEMBLY.set(ToolScopeBinding(knowledge_scope=None, fail_closed_on_non_subagent=True))
    try:
        result = assembler.apply_tool_scopes(tools, subagent_enabled=True)
    finally:
        tool_adapter._PENDING_TOOL_ASSEMBLY.reset(token)
    assert _names(result) == ["write_file"]


def test_apply_tool_scopes_lead_binding_adapts_without_fail_closed() -> None:
    # The canonical lead binding keeps its scope for non-subagent assembly
    # (fail_closed_on_non_subagent defaults to False there).
    original = _tool("knowledge_search")
    tools = [original, _tool("write_file")]
    with bind_lead_tool_assembly(knowledge_scope=_FULL_SCOPE):
        result = assembler.apply_tool_scopes(tools, subagent_enabled=False)
    assert _names(result) == ["knowledge_search", "write_file"]
    assert result[0] is not original


def test_apply_tool_scopes_lead_binding_mounts_local_tools_at_the_end(monkeypatch: pytest.MonkeyPatch) -> None:
    _stub_local_tool_builder(monkeypatch)
    authorization = object()
    executor = object()
    tools = [_tool("knowledge_search"), _tool("write_file")]
    with bind_lead_tool_assembly(
        knowledge_scope=_FULL_SCOPE,
        local_authorization=authorization,
        local_tool_executor=executor,
    ):
        result = assembler.apply_tool_scopes(tools, subagent_enabled=True)
    assert _names(result) == ["knowledge_search", "write_file", "local_device", "local_shell"]


def test_apply_tool_scopes_local_without_scope_mounts_only_local_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    # Mirrors the legacy canonical patch: scope adaptation and local mounting
    # are independent conditions.
    _stub_local_tool_builder(monkeypatch)
    tools = [_tool("knowledge_search"), _tool("write_file")]
    with bind_lead_tool_assembly(local_authorization=object(), local_tool_executor=object()):
        result = assembler.apply_tool_scopes(tools, subagent_enabled=True)
    assert _names(result) == ["knowledge_search", "write_file", "local_device", "local_shell"]


# --- Binding dataclasses and ContextVar lifecycle -------------------------------


def test_tool_scope_binding_defaults() -> None:
    binding = ToolScopeBinding(knowledge_scope=None)
    assert binding.fail_closed_on_non_subagent is False
    assert binding.local_knowledge_search is None
    assert binding.local_authorization is None
    assert binding.local_tool_executor is None
    assert binding.local_tool_descriptors is None


def test_request_and_binding_are_frozen() -> None:
    with pytest.raises(FrozenInstanceError):
        ToolAssemblyRequest().declared_groups = ["web"]  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        ToolScopeBinding(knowledge_scope=None).fail_closed_on_non_subagent = True  # type: ignore[misc]


def test_workflow_binding_marks_fail_closed_and_lead_binding_does_not() -> None:
    with bind_workflow_tool_scope(_FULL_SCOPE):
        workflow_binding = tool_adapter._PENDING_TOOL_ASSEMBLY.get()
    with bind_lead_tool_assembly(knowledge_scope=_FULL_SCOPE):
        lead_binding = tool_adapter._PENDING_TOOL_ASSEMBLY.get()
    assert workflow_binding is not None and workflow_binding.fail_closed_on_non_subagent is True
    assert lead_binding is not None and lead_binding.fail_closed_on_non_subagent is False


def test_binding_does_not_leak_after_context_exit() -> None:
    tools = [_tool("knowledge_search"), _tool("write_file")]
    assert tool_adapter._PENDING_TOOL_ASSEMBLY.get() is None
    with bind_workflow_tool_scope(_FULL_SCOPE):
        assert _names(assembler.apply_tool_scopes(tools, subagent_enabled=False)) == ["write_file"]
    assert tool_adapter._PENDING_TOOL_ASSEMBLY.get() is None
    assert assembler.apply_tool_scopes(tools, subagent_enabled=False) is tools


def test_binding_propagates_across_copy_context_boundary() -> None:
    # ``run_assembly`` (deerflow utils/assembly_io.py) hops to a worker thread
    # through an explicit ``contextvars.copy_context()``; the binding must
    # survive that hop and must not leak back out of it.
    tools = [_tool("knowledge_search"), _tool("write_file")]
    with bind_workflow_tool_scope(_FULL_SCOPE):
        copied = contextvars.copy_context()
        observed = copied.run(assembler.apply_tool_scopes, tools, subagent_enabled=False)
        assert _names(observed) == ["write_file"]

        def _bind_inner() -> None:
            with bind_lead_tool_assembly(knowledge_scope=KnowledgeScope.from_bindings({"kb-x": "ds-x"})):
                pass

        copied.run(_bind_inner)
    assert tool_adapter._PENDING_TOOL_ASSEMBLY.get() is None


def test_canonical_run_subagent_scope_fails_closed_and_restores_after_lead_assembly(monkeypatch: pytest.MonkeyPatch) -> None:
    """Under ``bind_canonical_run_subagent_scope``:
    - native non-subagent assembly drops ``knowledge_search`` (fail-closed)
      and never mounts parent local tools;
    - an inner ``bind_lead_tool_assembly`` temporarily overrides it so a lead
      agent with ``subagent_enabled=False`` keeps its scoped ``knowledge_search``
      and local tools;
    - exiting the lead binding restores the outer fail-closed binding;
    - exiting the outer binding leaves no leaked ContextVar state.
    """
    _stub_local_tool_builder(monkeypatch)
    original = _tool("knowledge_search")
    tools = [original, _tool("write_file")]
    assert tool_adapter._PENDING_TOOL_ASSEMBLY.get() is None

    with tool_adapter.bind_canonical_run_subagent_scope():
        outer_binding = tool_adapter._PENDING_TOOL_ASSEMBLY.get()
        assert outer_binding is not None
        assert outer_binding.knowledge_scope == KnowledgeScope()
        assert outer_binding.fail_closed_on_non_subagent is True

        # Before lead assembly: fail-closed for both subagent flags.
        assert _names(assembler.apply_tool_scopes(tools, subagent_enabled=False)) == ["write_file"]
        assert _names(assembler.apply_tool_scopes(tools, subagent_enabled=True)) == ["write_file"]

        # During lead assembly: lead keeps adapted knowledge_search and local tools
        # even when subagent_enabled=False (e.g. allowed_subagents=[]).
        with bind_lead_tool_assembly(
            knowledge_scope=_FULL_SCOPE,
            local_authorization=object(),
            local_tool_executor=object(),
        ):
            lead_tools = assembler.apply_tool_scopes(tools, subagent_enabled=False)
            assert _names(lead_tools) == ["knowledge_search", "write_file", "local_device", "local_shell"]
            assert lead_tools[0] is not original

        # After lead assembly exits: outer fail-closed binding is restored, so
        # subsequent native task subagent assembly drops knowledge_search and
        # does not inherit the parent's local tools.
        assert tool_adapter._PENDING_TOOL_ASSEMBLY.get() is outer_binding
        copied = contextvars.copy_context()
        subagent_tools = copied.run(assembler.apply_tool_scopes, tools, subagent_enabled=False)
        assert _names(subagent_tools) == ["write_file"]

    assert tool_adapter._PENDING_TOOL_ASSEMBLY.get() is None
    assert assembler.apply_tool_scopes(tools, subagent_enabled=False) is tools


def test_assemble_under_canonical_run_subagent_scope_keeps_request_scope(monkeypatch: pytest.MonkeyPatch) -> None:
    """``TOOL_ASSEMBLER.assemble`` suspends the outer canonical fail-closed
    binding during its stock call and restores it afterwards."""
    observed: list[Any] = []

    def fake_factory(**kwargs: Any) -> list[Any]:
        observed.append(tool_adapter._PENDING_TOOL_ASSEMBLY.get())
        return [_tool("knowledge_search"), _tool("write_file")]

    monkeypatch.setattr(deerflow.tools.tools, "get_available_tools", fake_factory)
    with tool_adapter.bind_canonical_run_subagent_scope():
        outer_binding = tool_adapter._PENDING_TOOL_ASSEMBLY.get()
        result = assembler.assemble(ToolAssemblyRequest(knowledge_scope=_FULL_SCOPE))
        assert tool_adapter._PENDING_TOOL_ASSEMBLY.get() is outer_binding

    assert observed == [None]
    assert _names(result) == ["knowledge_search", "write_file"]
    assert getattr(result[0], "args_schema", None) is not None
    assert tool_adapter._PENDING_TOOL_ASSEMBLY.get() is None
