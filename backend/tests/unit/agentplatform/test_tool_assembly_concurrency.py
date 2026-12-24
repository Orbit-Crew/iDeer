"""Concurrency regression for the ToolAssembler per-Run bindings (candidate #5, T2/T3).

The seam replaces the process-wide ``WorkflowKnowledgeToolScopes`` provider
(and its ContextVar) with one stateless ``ToolAssembler`` plus per-Run
``ContextVar`` bindings, so concurrent assemblies must isolate: two threads
binding different scopes each see only their own scope at the stock assembly
tail, and a plain (unbound) assembly stays a passthrough. T3 extends this to
the canonical factory level: ``build_canonical_agent_factory`` carries its
scope through ``bind_lead_tool_assembly`` instead of a module lock plus a
package-attribute monkey-patch, so concurrent canonical assemblies must not
serialize globally and must never leak another Run's scope/local tools to a
plain caller. All synchronization uses ``threading.Barrier`` /
``threading.Event`` — no sleep-based timing.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import pytest
from agentplatform_extension.knowledge.scope import KnowledgeScope
from agentplatform_extension.local_runtime import LocalAuthorization, LocalToolExecutor

import deerflow.tools
import deerflow.tools.tools
from app.agentplatform.runtime_adapter import build_canonical_agent_factory
from app.agentplatform.tool_adapter import (
    bind_lead_tool_assembly,
    bind_workflow_tool_scope,
    install_tool_scopes,
)
from deerflow.extensions import reset_default_extension_seams
from deerflow.utils.assembly_io import run_assembly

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
    assert _names(results["workflow"]) == ["knowledge_search", "write_file", "inspect_run_status"]
    assert _scoped_scope(results["workflow"][0]) is scope_a
    assert _names(results["lead"]) == ["knowledge_search", "write_file", "inspect_run_status"]
    assert _scoped_scope(results["lead"][0]) is scope_b
    # Plain thread: no binding → passthrough; the stock knowledge tool stays
    # the untouched stub (no scope was consumed).
    assert _names(results["plain"]) == ["knowledge_search", "write_file", "inspect_run_status"]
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
        assert _names(plain) == ["knowledge_search", "write_file", "inspect_run_status"]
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


# --- Canonical factory level (candidate #5, T3) --------------------------------


def _local_pair(capability: str) -> tuple[LocalAuthorization, LocalToolExecutor]:
    """A fully authorized local-tool pair for one capability (executor never
    dispatches here; only the tool list is observed)."""
    authorization = LocalAuthorization.from_capabilities({capability}, device_online=True)

    class Route:
        def revalidate(self, value):
            self.authorization = value

        async def dispatch(self, cap, payload, sender):
            return await sender("device", cap, payload)

    async def sender(device_id, cap, payload):
        return {"capability": cap, "payload": dict(payload)}

    return authorization, LocalToolExecutor(authorization, Route(), sender)


def _canonical_definition(resource_id: str) -> SimpleNamespace:
    return SimpleNamespace(resource_id=resource_id, version=1, content_hash="hash", config=object(), soul="soul")


def test_canonical_factory_assemblies_isolate_without_global_serialization(installed_scopes: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """T3 factory-level race: two canonical factories with different scopes and
    different local-tool capabilities assemble concurrently while a plain
    caller assembles at once.

    Each bound factory must see only its own scope/local tools; the second
    factory must reach its own assembly while the first is parked inside
    assembly (the removed module-level lock serialized every canonical
    assembly); and the plain caller must complete immediately without ever
    observing another Run's scope/local tools — the cross-Run leak the
    package-attribute monkey-patch caused for lazy importers."""
    scope_a = KnowledgeScope.from_bindings({"kb-a": "ds-a"})
    scope_b = KnowledgeScope.from_bindings({"kb-b": "ds-b"})
    auth_a, executor_a = _local_pair("local.files.read")
    auth_b, executor_b = _local_pair("local.python")
    entered_a = threading.Event()
    entered_b = threading.Event()
    release_a = threading.Event()
    release_b = threading.Event()
    results: dict[str, Any] = {}
    errors: list[BaseException] = []

    def fake_assemble(config, *, app_config=None, frozen=None):
        # The harness resolves tools through the package attribute at call
        # time; under the ToolAssembler seam the stock tail consults the
        # per-Run ContextVar binding instead of a rewritten module attribute.
        tools = deerflow.tools.get_available_tools(
            app_config=installed_scopes.config,
            subagent_enabled=True,
            include_mcp=False,
            include_upload_tool=False,
        )
        current = threading.current_thread().name
        if current == "canonical-a":
            entered_a.set()
            assert release_a.wait(timeout=_TIMEOUT)
        elif current == "canonical-b":
            entered_b.set()
            assert release_b.wait(timeout=_TIMEOUT)
        return SimpleNamespace(graph=tools)

    monkeypatch.setattr("app.agentplatform.runtime_adapter.assemble_lead_agent", fake_assemble)

    def run_factory(tag: str, scope: KnowledgeScope, authorization: LocalAuthorization, executor: LocalToolExecutor) -> None:
        try:
            factory = build_canonical_agent_factory(
                _canonical_definition(f"agent-{tag}"),
                [],
                runner_tool_groups=None,
                knowledge_scope=scope,
                local_authorization=authorization,
                local_tool_executor=executor,
            )
            # The factory hands back the assembly's ``graph``; here that is
            # the assembled tool list, the observation point of this test.
            results[tag] = factory({"configurable": {}})
        except BaseException as exc:  # reported in the main thread below
            errors.append(exc)

    thread_a = threading.Thread(target=run_factory, args=("a", scope_a, auth_a, executor_a), name="canonical-a")
    thread_b = threading.Thread(target=run_factory, args=("b", scope_b, auth_b, executor_b), name="canonical-b")
    thread_a.start()
    assert entered_a.wait(timeout=_TIMEOUT), "canonical-a never reached the assembly"
    # canonical-a is parked inside its assembly: canonical-b must still
    # progress (no process-wide serialization), and the plain caller must
    # complete immediately and stay a passthrough.
    thread_b.start()
    assert entered_b.wait(timeout=_TIMEOUT), "canonical-b blocked behind canonical-a (global assembly lock)"
    plain = deerflow.tools.get_available_tools(
        app_config=installed_scopes.config,
        subagent_enabled=True,
        include_mcp=False,
        include_upload_tool=False,
    )
    assert _names(plain) == ["knowledge_search", "write_file", "inspect_run_status"]
    assert plain[0] is installed_scopes.knowledge
    assert _scoped_scope(plain[0]) is None
    release_a.set()
    release_b.set()
    thread_a.join(timeout=_TIMEOUT)
    thread_b.join(timeout=_TIMEOUT)
    assert not thread_a.is_alive() and not thread_b.is_alive()
    assert not errors, errors
    tools_a = results["a"]
    tools_b = results["b"]
    assert _names(tools_a) == ["knowledge_search", "write_file", "inspect_run_status", "local.files.read"]
    assert _scoped_scope(tools_a[0]) is scope_a
    assert _names(tools_b) == ["knowledge_search", "write_file", "inspect_run_status", "local.python"]
    assert _scoped_scope(tools_b[0]) is scope_b


def test_canonical_factory_binding_is_effective_across_run_assembly_and_reset_afterwards(installed_scopes: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    """The production topology runs the factory on the dedicated assembly pool
    (``run_worker`` -> ``run_assembly(agent_factory)``): the ContextVar binding
    the factory installs must reach the assembly on that worker thread, and
    must be invisible once the factory returns."""
    scope = KnowledgeScope.from_bindings({"kb-a": "ds-a"})
    observed: dict[str, Any] = {}

    def fake_assemble(config, *, app_config=None, frozen=None):
        observed["thread"] = threading.current_thread().name
        observed["tools"] = deerflow.tools.get_available_tools(
            app_config=installed_scopes.config,
            subagent_enabled=True,
            include_mcp=False,
            include_upload_tool=False,
        )
        return SimpleNamespace(graph="graph")

    monkeypatch.setattr("app.agentplatform.runtime_adapter.assemble_lead_agent", fake_assemble)
    factory = build_canonical_agent_factory(
        _canonical_definition("agent-r"),
        [],
        runner_tool_groups=None,
        knowledge_scope=scope,
    )
    graph = asyncio.run(run_assembly(factory, {"configurable": {}}))

    assert graph == "graph"
    assert observed["thread"].startswith("assembly"), "factory did not run on the assembly pool"
    assert _names(observed["tools"]) == ["knowledge_search", "write_file", "inspect_run_status"]
    assert _scoped_scope(observed["tools"][0]) is scope
    # Binding lifecycle: after the factory returns, a plain assembly in the
    # caller's context is a passthrough — the binding never leaks out.
    after = deerflow.tools.tools.get_available_tools(
        app_config=installed_scopes.config,
        subagent_enabled=True,
        include_mcp=False,
        include_upload_tool=False,
    )
    assert _names(after) == ["knowledge_search", "write_file", "inspect_run_status"]
    assert after[0] is installed_scopes.knowledge


def test_canonical_run_outer_scope_keeps_lead_and_fails_closed_for_native_task(
    installed_scopes: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Canonical Run lifecycle across ``run_assembly``:
    the Run wraps its execution in ``bind_canonical_run_subagent_scope()``;
    ``canonical_factory`` overrides it during lead assembly (even when the lead
    runs with ``subagent_enabled=False``), and after lead assembly returns, a
    native ``task`` subagent assembly via ``deerflow.tools.get_available_tools``
    with ``subagent_enabled=False`` drops ``knowledge_search`` and local tools.
    """
    from app.agentplatform.tool_adapter import bind_canonical_run_subagent_scope

    scope_a = KnowledgeScope.from_bindings({"kb-a": "ds-a"})
    scope_b = KnowledgeScope.from_bindings({"kb-b": "ds-b"})
    auth_a, executor_a = _local_pair("local.files.read")
    auth_b, executor_b = _local_pair("local.python")
    entered = threading.Barrier(2)
    results: dict[str, Any] = {}
    errors: list[BaseException] = []

    def fake_assemble(config, *, app_config=None, frozen=None):
        tools = deerflow.tools.get_available_tools(
            app_config=installed_scopes.config,
            subagent_enabled=False,
            include_mcp=False,
            include_upload_tool=False,
        )
        return SimpleNamespace(graph=tools)

    monkeypatch.setattr("app.agentplatform.runtime_adapter.assemble_lead_agent", fake_assemble)

    def run_canonical(tag: str, scope: KnowledgeScope, auth: LocalAuthorization, executor: LocalToolExecutor) -> None:
        try:
            factory = build_canonical_agent_factory(
                _canonical_definition(f"agent-{tag}"),
                [],
                runner_tool_groups=None,
                knowledge_scope=scope,
                local_authorization=auth,
                local_tool_executor=executor,
            )

            async def _run() -> tuple[list[Any], list[Any]]:
                with bind_canonical_run_subagent_scope():
                    lead_tools = await run_assembly(factory, {"configurable": {}})
                    entered.wait(timeout=_TIMEOUT)
                    subagent_tools = await run_assembly(
                        deerflow.tools.get_available_tools,
                        app_config=installed_scopes.config,
                        subagent_enabled=False,
                        include_mcp=False,
                        include_upload_tool=False,
                    )
                    return lead_tools, subagent_tools

            results[tag] = asyncio.run(_run())
        except BaseException as exc:
            errors.append(exc)

    thread_a = threading.Thread(target=run_canonical, args=("a", scope_a, auth_a, executor_a), name="run-a")
    thread_b = threading.Thread(target=run_canonical, args=("b", scope_b, auth_b, executor_b), name="run-b")
    thread_a.start()
    thread_b.start()
    thread_a.join(timeout=_TIMEOUT)
    thread_b.join(timeout=_TIMEOUT)
    assert not thread_a.is_alive() and not thread_b.is_alive()
    assert not errors, errors

    lead_a, sub_a = results["a"]
    lead_b, sub_b = results["b"]
    assert _names(lead_a) == ["knowledge_search", "write_file", "inspect_run_status", "local.files.read"]
    assert _scoped_scope(lead_a[0]) is scope_a
    assert _names(sub_a) == ["write_file", "inspect_run_status"]
    assert _names(lead_b) == ["knowledge_search", "write_file", "inspect_run_status", "local.python"]
    assert _scoped_scope(lead_b[0]) is scope_b
    assert _names(sub_b) == ["write_file", "inspect_run_status"]

    # Plain caller outside the canonical Run contexts remains a passthrough.
    plain = deerflow.tools.get_available_tools(
        app_config=installed_scopes.config,
        subagent_enabled=False,
        include_mcp=False,
        include_upload_tool=False,
    )
    assert _names(plain) == ["knowledge_search", "write_file", "inspect_run_status"]
    assert plain[0] is installed_scopes.knowledge
