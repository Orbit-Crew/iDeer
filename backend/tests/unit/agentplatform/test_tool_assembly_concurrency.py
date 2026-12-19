"""Concurrency regression for the ToolAssembler per-Run bindings (candidate #5, T2).

The seam replaces the process-wide ``WorkflowKnowledgeToolScopes`` provider
(and its ContextVar) with one stateless ``ToolAssembler`` plus per-Run
``ContextVar`` bindings, so concurrent assemblies must isolate: two threads
binding different scopes each see only their own scope at the stock assembly
tail, and a plain (unbound) assembly stays a passthrough. All synchronization
uses ``threading.Barrier`` / ``threading.Event`` — no sleep-based timing.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import pytest
from agentplatform_extension.knowledge.scope import KnowledgeScope

import deerflow.tools.tools
from app.agentplatform.tool_adapter import (
    bind_lead_tool_assembly,
    bind_workflow_tool_scope,
    install_tool_scopes,
)
from deerflow.extensions import reset_default_extension_seams

_TIMEOUT = 30.0


def _tool(name: str) -> SimpleNamespace:
    return SimpleNamespace(name=name)


def _names(tools: Any) -> list[str]:
    return [tool.name for tool in tools]


def _stub_stock_factory(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Load only a ``knowledge_search`` tool and one plain tool through the
    stock factory (the same dependency stubs the seam-contract tests use).

    The config is a plain namespace (not a ``MagicMock``) and is passed as
    ``app_config`` so concurrent assemblies never race on mock attribute
    creation and never reach the process-global ACP config lookup.
    """
    knowledge_tool = _tool("knowledge_search")
    plain_tool = _tool("write_file")
    config = SimpleNamespace(
        tools=[SimpleNamespace(name="knowledge_search", group="test", use="tests.fake:knowledge_search")],
        models=[],
    )
    monkeypatch.setattr(deerflow.tools.tools, "is_host_bash_allowed", lambda app_config: True)
    monkeypatch.setattr(deerflow.tools.tools, "resolve_variable", lambda use, base: knowledge_tool)
    monkeypatch.setattr(deerflow.tools.tools, "BUILTIN_TOOLS", [plain_tool])
    monkeypatch.setattr(deerflow.tools.tools, "SUBAGENT_TOOLS", [])
    monkeypatch.setattr(deerflow.tools.tools, "is_mcp_task_runtime_available", lambda: False)
    monkeypatch.setattr(deerflow.tools.tools, "is_subagent_batch_runtime_available", lambda: False)
    return SimpleNamespace(config=config, knowledge=knowledge_tool, plain=plain_tool)


def _scoped_scope(tool: Any) -> KnowledgeScope | None:
    """The ``KnowledgeScope`` the knowledge adapter captured for ``tool``.

    ``adapt_knowledge_tools`` builds the scope-enforcing wrapper with the
    scope closed over; scanning the closure keeps the observation tied to the
    real adaptation instead of a stub, so the test proves which Run's scope
    each concurrent assembly actually consumed.
    """
    func = getattr(tool, "func", None)
    for cell in getattr(func, "__closure__", None) or ():
        if isinstance(cell.cell_contents, KnowledgeScope):
            return cell.cell_contents
    return None


@pytest.fixture
def installed_scopes(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Stock assembly stubs plus the registered ``TOOL_ASSEMBLER`` provider,
    isolated from other process-default seam registrations."""
    stubs = _stub_stock_factory(monkeypatch)
    reset_default_extension_seams()
    install_tool_scopes()
    yield stubs
    reset_default_extension_seams()


def test_concurrent_bound_assemblies_isolate_their_scopes(installed_scopes: SimpleNamespace) -> None:
    """Two threads binding different scopes through the two binding APIs and
    a plain thread all assemble at once: each bound thread sees only its own
    scope, the plain thread stays a passthrough (no crosstalk)."""
    scope_a = KnowledgeScope.from_bindings({"kb-a": "ds-a"})
    scope_b = KnowledgeScope.from_bindings({"kb-b": "ds-b"})
    barrier = threading.Barrier(3)
    results: dict[str, Any] = {}
    errors: list[BaseException] = []

    def assemble(tag: str, bind: Callable[[], Any]) -> None:
        try:
            barrier.wait(timeout=_TIMEOUT)
            with bind():
                results[tag] = deerflow.tools.tools.get_available_tools(
                    app_config=installed_scopes.config,
                    subagent_enabled=True,
                    include_mcp=False,
                    include_upload_tool=False,
                )
        except BaseException as exc:  # reported in the main thread below
            errors.append(exc)

    threads = [
        threading.Thread(
            target=assemble,
            args=("workflow", lambda: bind_workflow_tool_scope(scope_a)),
            name="bound-workflow",
        ),
        threading.Thread(
            target=assemble,
            args=("lead", lambda: bind_lead_tool_assembly(knowledge_scope=scope_b)),
            name="bound-lead",
        ),
        threading.Thread(target=assemble, args=("plain", nullcontext), name="plain"),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=_TIMEOUT)
        assert not thread.is_alive(), f"thread {thread.name} did not finish"

    assert not errors, errors
    assert _names(results["workflow"]) == ["knowledge_search", "write_file"]
    assert _scoped_scope(results["workflow"][0]) is scope_a
    assert _names(results["lead"]) == ["knowledge_search", "write_file"]
    assert _scoped_scope(results["lead"][0]) is scope_b
    # Plain thread: no binding → passthrough; the stock knowledge tool stays
    # the untouched stub (no scope was consumed).
    assert _names(results["plain"]) == ["knowledge_search", "write_file"]
    assert results["plain"][0] is installed_scopes.knowledge
    assert _scoped_scope(results["plain"][0]) is None


def test_plain_assembly_is_not_blocked_by_in_flight_bound_assemblies(monkeypatch: pytest.MonkeyPatch) -> None:
    """The provider swap introduces no process-wide serialization: while two
    bound assemblies are blocked inside the stock factory, an unbound
    assembly on the main thread completes. (Removing the canonical factory's
    global lock is ticket T3; this pins that the seam itself adds no lock.)"""
    scope_a = KnowledgeScope.from_bindings({"kb-a": "ds-a"})
    scope_b = KnowledgeScope.from_bindings({"kb-b": "ds-b"})
    stubs = _stub_stock_factory(monkeypatch)
    entered_a = threading.Event()
    entered_b = threading.Event()
    release = threading.Event()

    def blocking_resolve(use: str, base: str) -> Any:
        current = threading.current_thread().name
        if current == "bound-a":
            entered_a.set()
            assert release.wait(timeout=_TIMEOUT)
        elif current == "bound-b":
            entered_b.set()
            assert release.wait(timeout=_TIMEOUT)
        return stubs.knowledge

    monkeypatch.setattr(deerflow.tools.tools, "resolve_variable", blocking_resolve)
    reset_default_extension_seams()
    install_tool_scopes()
    try:
        results: dict[str, Any] = {}
        errors: list[BaseException] = []

        def bound_assemble(tag: str, scope: KnowledgeScope, bind: Callable[[KnowledgeScope], Any]) -> None:
            try:
                with bind(scope):
                    results[tag] = deerflow.tools.tools.get_available_tools(
                        app_config=stubs.config,
                        subagent_enabled=True,
                        include_mcp=False,
                        include_upload_tool=False,
                    )
            except BaseException as exc:  # reported in the main thread below
                errors.append(exc)

        thread_a = threading.Thread(
            target=bound_assemble,
            args=("a", scope_a, bind_workflow_tool_scope),
            name="bound-a",
        )
        thread_b = threading.Thread(
            target=bound_assemble,
            args=("b", scope_b, lambda scope: bind_lead_tool_assembly(knowledge_scope=scope)),
            name="bound-b",
        )
        thread_a.start()
        thread_b.start()
        assert entered_a.wait(timeout=_TIMEOUT), "bound-a never reached the assembly"
        assert entered_b.wait(timeout=_TIMEOUT), "bound-b never reached the assembly"

        # Both bound assemblies are blocked inside the factory; an unbound
        # assembly must still complete (no global serialization at the seam).
        plain = deerflow.tools.tools.get_available_tools(
            app_config=stubs.config,
            subagent_enabled=True,
            include_mcp=False,
            include_upload_tool=False,
        )
        assert _names(plain) == ["knowledge_search", "write_file"]
        assert plain[0] is stubs.knowledge

        release.set()
        thread_a.join(timeout=_TIMEOUT)
        thread_b.join(timeout=_TIMEOUT)
        assert not thread_a.is_alive() and not thread_b.is_alive()
        assert not errors, errors
        assert _scoped_scope(results["a"][0]) is scope_a
        assert _scoped_scope(results["b"][0]) is scope_b
    finally:
        reset_default_extension_seams()
