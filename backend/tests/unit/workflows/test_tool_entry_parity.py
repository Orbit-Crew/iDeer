"""Three-entry parity: canonical Agent Run vs workflow Agent node tool assembly.

Both entries consume the same ``ToolAssembler`` seam (candidate #5): the
canonical lead assembly applies the per-Run knowledge scope through the
``bind_lead_tool_assembly`` ContextVar binding at the stock assembly tail,
while the workflow Agent node narrows the scope with ``narrow_knowledge_scope``
and passes it in its ``ToolAssemblyRequest`` to ``TOOL_ASSEMBLER.assemble``.
Under one config, tool groups and knowledge scope the two entries must
assemble the same tool names in the same order, and each entry must adapt the
knowledge tool exactly once — no double adaptation when a scope binding is
present around the assembly.

An explicit ``TOOL_ASSEMBLER.assemble`` call is isolated from whatever binding
is active in the calling context: the stock factory sees a clean list and the
request — never an outer binding — decides the adaptation, so a nested
explicit assembly can never double-wrap ``knowledge_search``, duplicate local
tools or have its scope silently overridden. The native ``task`` delegation
path (no explicit request) is the opposite case: it reads the binding at the
stock tail and stays fail-closed under a workflow binding.

Declared pre-existing differences (A2/A3 scope — declared, not fixed here):

- workflow nodes never mount device-local tools: the parity config carries no
  local authorization/executor pair on either entry;
- the workflow request does not pass ``subagent_enabled`` / ``include_*`` and
  relies on the stock defaults; the parity config uses a single non-vision
  model, no MCP catalog and no subagent tools so the defaults agree with the
  canonical lead call. The node's effective ``model_name`` *is* passed (B2):
  ``test_workflow_node_view_image_follows_node_model`` pins that the stock
  vision gating follows the node model;
- workflow nodes do not eagerly filter assembled tools by frozen-skill
  ``allowed_tools`` policies while the canonical assembly does — pinned by
  ``test_frozen_skill_eager_filtering_divergence_is_declared``.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from agentplatform_extension.knowledge.runtime_adapter import KnowledgeAccessDenied
from agentplatform_extension.knowledge.scope import KnowledgeScope
from langchain_core.tools import StructuredTool

import app.agentplatform.tool_adapter as tool_adapter_module
import deerflow.config
import deerflow.tools
import deerflow.tools.tools
from app.agentplatform.resources.runtime import CanonicalAgentDefinition
from app.agentplatform.runtime_adapter import build_canonical_agent_factory
from app.agentplatform.tool_adapter import (
    TOOL_ASSEMBLER,
    ToolAssemblyRequest,
    bind_lead_tool_assembly,
    bind_workflow_tool_scope,
    install_tool_scopes,
    narrow_knowledge_scope,
)
from app.agentplatform.workflows.v2 import executor_bridge as executor_module
from app.agentplatform.workflows.v2.adapters import (
    ActionAdapterRegistry,
    ActionContext,
    ActionResolutionError,
    _CanonicalAgentAdapter,
    _ToolAdapter,
)
from deerflow.config.agents_config import AgentConfig
from deerflow.config.app_config import AppConfig
from deerflow.config.extensions_config import ExtensionsConfig
from deerflow.config.loop_detection_config import LoopDetectionConfig
from deerflow.config.model_config import ModelConfig
from deerflow.config.sandbox_config import SandboxConfig
from deerflow.config.tool_config import ToolConfig
from deerflow.extensions import reset_default_extension_seams
from deerflow.skills.types import Skill

READ = "read_file"
KNOWLEDGE = "knowledge_search"
WRITE = "write_file"
UPLOAD = "list_uploaded_files"

#: Stock assembly output for the declared ``read`` group: the two config
#: tools (config order) plus the always-included upload builtin and the
#: upstream ``inspect_run_status`` builtin (unconditionally appended by
#: ``get_available_tools`` on both entries).
STOCK_READ_NAMES = [READ, KNOWLEDGE, UPLOAD, "inspect_run_status"]


def _make_app_config() -> AppConfig:
    return AppConfig(
        models=[
            ModelConfig(
                name="safe-model",
                display_name="safe-model",
                description=None,
                use="langchain_openai:ChatOpenAI",
                model="safe-model",
                supports_thinking=False,
                supports_vision=False,
            )
        ],
        tools=[
            ToolConfig(name=READ, group="read", use=f"parity:{READ}"),
            ToolConfig(name=KNOWLEDGE, group="read", use=f"parity:{KNOWLEDGE}"),
            ToolConfig(name=WRITE, group="write", use=f"parity:{WRITE}"),
        ],
        sandbox=SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider"),
        loop_detection=LoopDetectionConfig(),
    )


def _definition(*, knowledge_resource_ids=frozenset({"kb-a"})) -> CanonicalAgentDefinition:
    return CanonicalAgentDefinition(
        resource_id="0f7d8709-0000-0000-0000-000000000001",
        version=1,
        content_hash="a" * 64,
        path=Path("/unused"),
        config=AgentConfig(name="writer", tool_groups=["read", "write"], skills=[]),
        soul="frozen soul",
        knowledge_resource_ids=knowledge_resource_ids,
    )


def _make_skill(name: str, *, allowed_tools: tuple[str, ...] | None = None) -> Skill:
    return Skill(
        name=name,
        description=f"{name} skill",
        category="document",
        enabled=True,
        license="MIT",
        skill_dir=f"/mnt/skills/{name}",
        skill_file=f"/mnt/skills/{name}/SKILL.md",
        relative_path=f"{name}/SKILL.md",
        allowed_tools=allowed_tools,
    )


def _stub_stock_dependencies(monkeypatch: pytest.MonkeyPatch) -> None:
    """Dependency stubs letting the real stock factory assemble a controlled list.

    Same pattern as the canonical factory tests: the stock module and the
    ``deerflow.tools`` package attribute stay real, every blocking or
    environment-dependent dependency is stubbed, and the host seam is
    exercised for real through the registered ``ToolAssembler`` provider.
    """
    monkeypatch.setattr(deerflow.tools.tools, "is_host_bash_allowed", lambda app_config: True)
    monkeypatch.setattr(
        deerflow.tools.tools,
        "resolve_variable",
        lambda use, base: type("FakeTool", (), {"name": use.rsplit(":", 1)[-1]})(),
    )
    monkeypatch.setattr(deerflow.tools.tools, "BUILTIN_TOOLS", [])
    monkeypatch.setattr(deerflow.tools.tools, "SUBAGENT_TOOLS", [])
    monkeypatch.setattr(deerflow.tools.tools, "is_mcp_task_runtime_available", lambda: False)
    monkeypatch.setattr(deerflow.tools.tools, "is_subagent_batch_runtime_available", lambda: False)
    # MCP catalog discovery stays off regardless of the host environment.
    monkeypatch.setattr(
        ExtensionsConfig,
        "from_file",
        lambda *args, **kwargs: SimpleNamespace(get_enabled_mcp_servers=lambda: False),
    )


def _patch_lead_assembly(monkeypatch: pytest.MonkeyPatch) -> None:
    from deerflow.agents.lead_agent import agent as lead_agent_module

    monkeypatch.setattr(lead_agent_module, "build_middlewares", lambda config, **kwargs: [])
    monkeypatch.setattr(lead_agent_module, "apply_prompt_template", lambda **kwargs: "system prompt")
    monkeypatch.setattr(lead_agent_module, "create_chat_model", lambda **kwargs: object())
    monkeypatch.setattr(lead_agent_module, "create_agent", lambda **kwargs: kwargs)
    monkeypatch.setattr(lead_agent_module, "build_tracing_callbacks", lambda: [])

    def _fail_load_agent_config(name, *, user_id=None):
        raise AssertionError("load_agent_config must not be called for frozen runs")

    def _fail_load_skills(available_skills, *, app_config, user_id=None):
        raise AssertionError("_load_enabled_available_skills must not be called for frozen runs")

    monkeypatch.setattr(lead_agent_module, "load_agent_config", _fail_load_agent_config)
    monkeypatch.setattr(lead_agent_module, "_load_enabled_available_skills", _fail_load_skills)


class _CapturingExecutor:
    """Stand-in for the harness subagent executor; records the assembled tools."""

    captured: list = []

    def __init__(self, subagent, tools, app_config=None, thread_id=None) -> None:
        self.config = subagent
        _CapturingExecutor.captured = list(tools)


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch):
    """Register the seam provider, count every knowledge adaptation, stub the
    stock factory dependencies, and yield the adaptation-call log.

    The counting spy wraps the seam module's own ``adapt_knowledge_tools``
    reference, so every adaptation taken by either entry — the canonical
    bound provider at the stock tail and the workflow seam's ``scope_tools`` —
    lands in the log.
    """
    reset_default_extension_seams()
    install_tool_scopes()
    real_adapt = tool_adapter_module.adapt_knowledge_tools
    adaptations: list[KnowledgeScope] = []

    def counting_adapt(tools, scope, *, local_search=None):
        adaptations.append(scope)
        return real_adapt(tools, scope, local_search=local_search)

    monkeypatch.setattr(tool_adapter_module, "adapt_knowledge_tools", counting_adapt)
    _stub_stock_dependencies(monkeypatch)
    _patch_lead_assembly(monkeypatch)
    try:
        yield adaptations
    finally:
        reset_default_extension_seams()


def _canonical_tool_names(
    monkeypatch: pytest.MonkeyPatch,
    definition: CanonicalAgentDefinition,
    *,
    skills: list[Skill] | None = None,
    knowledge_scope: KnowledgeScope | None = None,
) -> list[str]:
    """Assemble one canonical Agent Run and return its graph tool names."""
    factory = build_canonical_agent_factory(
        definition,
        list(skills or []),
        runner_tool_groups=frozenset({"read"}),
        knowledge_scope=knowledge_scope,
    )
    graph = factory({"configurable": {}}, _make_app_config())
    return [tool.name for tool in graph["tools"]]


async def _workflow_tool_names(
    monkeypatch: pytest.MonkeyPatch,
    definition: CanonicalAgentDefinition,
    *,
    skills: list[Skill] | None = None,
    knowledge_scope: KnowledgeScope | None = None,
) -> list[str]:
    """Assemble one workflow Agent node's executor tools and return their names.

    The node assembly (``_build_executor``) runs before the executor bridge
    installs ``bind_workflow_tool_scope`` around ``_aexecute``, so it sees a
    clean context; the binding governs the native ``task`` delegation inside
    the execution, covered separately below.
    """
    _CapturingExecutor.captured = []
    monkeypatch.setattr(deerflow.config, "get_app_config", lambda: _make_app_config())
    monkeypatch.setattr(executor_module, "WorkflowSubagentExecutor", _CapturingExecutor)
    adapter = _CanonicalAgentAdapter(definition, list(skills or []), "runner", allowed_tool_groups=frozenset({"read"}))
    context = ActionContext(
        workflow_name="parity",
        run_id="run-parity",
        node_id="agent_node",
        inputs={},
        state={},
        outputs={},
        knowledge_scope=knowledge_scope,
    )
    await adapter._build_executor(context, {"prompt": "work"})
    return [tool.name for tool in _CapturingExecutor.captured]


def _stub_knowledge_tool_with_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """Let the stock factory resolve a knowledge tool that carries a real
    provider coroutine, so a test can invoke the scope-enforcing wrapper end
    to end. The default parity stub resolves bare placeholders without
    ``func``/``coroutine``, which the adapter's wrapper would deny before any
    provider dispatch."""
    fallback = deerflow.tools.tools.resolve_variable

    async def _provider(query: str, *, dataset_ids: list[str] | None = None, **kwargs: Any) -> dict:
        return {"results": ["hit"], "dataset_ids": dataset_ids}

    provider_tool = StructuredTool.from_function(coroutine=_provider, name=KNOWLEDGE, description="search the KB")

    def resolve(use: str, base: Any) -> Any:
        if use == f"parity:{KNOWLEDGE}":
            return provider_tool
        return fallback(use, base)

    monkeypatch.setattr(deerflow.tools.tools, "resolve_variable", resolve)


@pytest.mark.asyncio
async def test_canonical_and_workflow_agent_node_assemble_identical_tools(env: list, monkeypatch: pytest.MonkeyPatch) -> None:
    """Same config, tool groups and effective scope → same tool names, same
    order, and exactly one knowledge adaptation per entry."""
    definition = _definition()
    scope = KnowledgeScope.from_bindings({"kb-a": "dataset-a", "kb-hidden": "dataset-b"})
    narrowed = narrow_knowledge_scope(scope, definition.knowledge_resource_ids)

    canonical = _canonical_tool_names(monkeypatch, definition, knowledge_scope=narrowed)
    workflow = await _workflow_tool_names(monkeypatch, definition, knowledge_scope=scope)

    assert canonical == workflow == STOCK_READ_NAMES
    # The canonical run adapted once through the bound provider at the stock
    # tail; the workflow node adapted once through scope_tools — no entry
    # adapted twice.
    assert len(env) == 2


@pytest.mark.asyncio
async def test_workflow_missing_scope_fails_closed_while_canonical_none_is_unchanged(
    env: list,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A2: a workflow node without a recorded knowledge scope fails closed and
    drops ``knowledge_search``; the canonical Agent entry's explicit ``None``
    behavior is owned by A1 and stays unchanged."""
    definition = _definition()

    canonical = _canonical_tool_names(monkeypatch, definition, knowledge_scope=None)
    workflow = await _workflow_tool_names(monkeypatch, definition, knowledge_scope=None)

    assert canonical == STOCK_READ_NAMES
    assert workflow == [READ, UPLOAD, "inspect_run_status"]
    # Only the workflow assembly adapted, with the empty fail-closed scope.
    assert env == [KnowledgeScope()]


@pytest.mark.asyncio
async def test_empty_declared_kb_set_fails_closed_identically_on_both_entries(
    env: list,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An Agent node declaring no KBs narrows to an empty scope: both entries
    drop the knowledge tool the same way (fail-closed), once each."""
    definition = _definition(knowledge_resource_ids=frozenset())
    scope = KnowledgeScope.from_bindings({"kb-a": "dataset-a"})
    narrowed = narrow_knowledge_scope(scope, definition.knowledge_resource_ids)

    canonical = _canonical_tool_names(monkeypatch, definition, knowledge_scope=narrowed)
    workflow = await _workflow_tool_names(monkeypatch, definition, knowledge_scope=scope)

    assert canonical == workflow == [READ, UPLOAD, "inspect_run_status"]
    assert len(env) == 2


@pytest.mark.asyncio
async def test_assemble_under_workflow_binding_keeps_the_request_scope(env: list, monkeypatch: pytest.MonkeyPatch) -> None:
    """An explicit ``TOOL_ASSEMBLER.assemble`` call nested inside an active
    binding is isolated — the request is the single source of truth. Under a
    fail-closed workflow binding with ``subagent_enabled=False`` the stock
    tail sees no binding, so the request's own scope survives (it is not
    silently overridden by the binding's empty-scope drop), is applied exactly
    once, and the outer binding is restored for every assembly after the
    call."""
    outer = KnowledgeScope.from_bindings({"kb-outer": "dataset-outer"})
    inner = KnowledgeScope.from_bindings({"kb-inner": "dataset-inner"})
    app_config = _make_app_config()
    monkeypatch.setattr(deerflow.config, "get_app_config", lambda: app_config)
    _stub_knowledge_tool_with_provider(monkeypatch)

    with bind_workflow_tool_scope(outer):
        result = TOOL_ASSEMBLER.assemble(
            ToolAssemblyRequest(
                runner_allowed_groups=frozenset({"read"}),
                subagent_enabled=False,
                knowledge_scope=inner,
                include_mcp=False,
                app_config=app_config,
            )
        )
        # The request's scope wins: knowledge_search survives (not the
        # fail-closed empty-scope drop of the outer binding), wrapped exactly
        # once — with the request scope.
        assert [tool.name for tool in result] == STOCK_READ_NAMES
        assert len(env) == 1
        assert env[0] == inner

        # The adapted tool enforces the request scope when invoked: an
        # in-scope selector dispatches to the provider, an outer-only selector
        # is denied.
        adapted = next(tool for tool in result if tool.name == KNOWLEDGE)
        outcome = await adapted.ainvoke({"query": "q", "knowledge_base": "kb-inner"})
        assert outcome["results"] == ["hit"]
        with pytest.raises(KnowledgeAccessDenied):
            await adapted.ainvoke({"query": "q", "knowledge_base": "kb-outer"})

        # The outer binding survives the call: it is still the active binding
        # and still fail-closed for non-subagent assemblies.
        binding = tool_adapter_module._PENDING_TOOL_ASSEMBLY.get()
        assert binding is not None
        assert binding.knowledge_scope == outer
        assert binding.fail_closed_on_non_subagent is True


@pytest.mark.asyncio
async def test_assemble_under_lead_binding_adapts_once_and_mounts_local_tools_once(
    env: list,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The canonical-lead trap: a bound knowledge scope plus a bound local-tool
    pair must not double-process an explicit ``assemble`` call. Without the
    suspension the stock tail adapted ``knowledge_search`` with the binding's
    scope and mounted the binding's local tools, and ``assemble`` then wrapped
    the already-wrapped tool again and mounted its own local pair a second
    time — duplicate tool names bypassing the stock dedup. With the isolation
    the request is applied exactly once."""
    outer = KnowledgeScope.from_bindings({"kb-outer": "dataset-outer"})
    request_scope = KnowledgeScope.from_bindings({"kb-inner": "dataset-inner"})
    app_config = _make_app_config()
    monkeypatch.setattr(deerflow.config, "get_app_config", lambda: app_config)
    build_calls: list[tuple[Any, Any]] = []

    def fake_build(authorization: Any, executor: Any, *, descriptors: Any = None) -> list[Any]:
        build_calls.append((authorization, executor))
        return [SimpleNamespace(name="local.sentinel")]

    monkeypatch.setattr(tool_adapter_module, "build_langchain_local_tools", fake_build)

    with bind_lead_tool_assembly(
        knowledge_scope=outer,
        local_authorization="outer-auth",
        local_tool_executor="outer-executor",
    ):
        result = TOOL_ASSEMBLER.assemble(
            ToolAssemblyRequest(
                runner_allowed_groups=frozenset({"read"}),
                knowledge_scope=request_scope,
                local_authorization="request-auth",
                local_tool_executor="request-executor",
                include_mcp=False,
                app_config=app_config,
            )
        )
        names = [tool.name for tool in result]
        # No duplicate names: knowledge_search wrapped once, local tools
        # mounted once — the request's pair, not both.
        assert names == [READ, KNOWLEDGE, UPLOAD, "inspect_run_status", "local.sentinel"]
        assert len(names) == len(set(names))
        # Exactly one adaptation — the request's scope — and one local mount.
        assert len(env) == 1
        assert env[0] == request_scope
        assert build_calls == [("request-auth", "request-executor")]
        # The outer binding is restored after the call.
        binding = tool_adapter_module._PENDING_TOOL_ASSEMBLY.get()
        assert binding is not None and binding.knowledge_scope == outer


@pytest.mark.asyncio
async def test_native_task_delegation_under_workflow_binding_fails_closed(env: list, monkeypatch: pytest.MonkeyPatch) -> None:
    """The real native ``task`` delegation path: the harness task tool assembles
    the child tool list through ``deerflow.tools.get_available_tools`` with
    ``subagent_enabled=False`` — no explicit ``ToolAssemblyRequest``. Under a
    workflow binding that assembly is fail-closed: the bound scope is replaced
    by an empty ``KnowledgeScope`` and ``knowledge_search`` is dropped — the
    exact matrix the former ``WorkflowKnowledgeToolScopes`` provider pinned.
    ``assemble``'s suspension must not leak into this path: there the binding
    *is* the child's scope contract."""
    app_config = _make_app_config()
    monkeypatch.setattr(deerflow.config, "get_app_config", lambda: app_config)
    scope = KnowledgeScope.from_bindings({"kb-a": "dataset-a"})

    with bind_workflow_tool_scope(scope):
        tools = deerflow.tools.get_available_tools(
            groups=["read"],
            subagent_enabled=False,
            include_mcp=False,
            app_config=app_config,
        )

    assert [tool.name for tool in tools] == [READ, UPLOAD, "inspect_run_status"]
    # Exactly one adaptation — the fail-closed stock tail — with the empty
    # scope, never the bound one.
    assert len(env) == 1
    assert env[0] == KnowledgeScope()


@pytest.mark.asyncio
async def test_frozen_skill_eager_filtering_divergence_is_declared(
    env: list,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Declared pre-existing difference (A2/A3): the canonical assembly
    eagerly filters assembled tools by frozen-skill ``allowed_tools``
    policies; workflow nodes do not filter at the assembly entry. Declared
    here, not fixed — the executor-side skill policy is a separate surface."""
    definition = _definition()
    skill = _make_skill("research", allowed_tools=(READ,))

    canonical = _canonical_tool_names(monkeypatch, definition, skills=[skill], knowledge_scope=None)
    workflow = await _workflow_tool_names(monkeypatch, definition, skills=[skill], knowledge_scope=None)

    assert canonical == [READ]
    assert workflow == [READ, UPLOAD, "inspect_run_status"]


@pytest.mark.asyncio
async def test_workflow_node_view_image_follows_node_model(env: list, monkeypatch: pytest.MonkeyPatch) -> None:
    """B2: the node assembly passes the node's effective model to the stock
    factory, so ``view_image`` visibility follows the node model instead of
    always the first configured model. The first configured model stays
    vision-less: a node bound to the vision model gains ``view_image``, a node
    on the text model does not, and a node without an explicit model keeps the
    stock first-model default (the former equivalent behavior)."""
    app_config = AppConfig(
        models=[
            ModelConfig(
                name="text-model",
                display_name="text-model",
                description=None,
                use="langchain_openai:ChatOpenAI",
                model="text-model",
                supports_thinking=False,
                supports_vision=False,
            ),
            ModelConfig(
                name="vision-model",
                display_name="vision-model",
                description=None,
                use="langchain_openai:ChatOpenAI",
                model="vision-model",
                supports_thinking=False,
                supports_vision=True,
            ),
        ],
        tools=[
            ToolConfig(name=READ, group="read", use=f"parity:{READ}"),
            ToolConfig(name=KNOWLEDGE, group="read", use=f"parity:{KNOWLEDGE}"),
            ToolConfig(name=WRITE, group="write", use=f"parity:{WRITE}"),
        ],
        sandbox=SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider"),
        loop_detection=LoopDetectionConfig(),
    )
    monkeypatch.setattr(deerflow.config, "get_app_config", lambda: app_config)
    monkeypatch.setattr(executor_module, "WorkflowSubagentExecutor", _CapturingExecutor)
    adapter = _CanonicalAgentAdapter(_definition(), [], "runner", allowed_tool_groups=frozenset({"read"}))
    context = ActionContext(
        workflow_name="parity",
        run_id="run-parity",
        node_id="agent_node",
        inputs={},
        state={},
        outputs={},
    )

    async def _assembled_model_names(model_name: str | None) -> list[str]:
        _CapturingExecutor.captured = []
        await adapter._build_executor(context, {"prompt": "work"}, model_name=model_name)
        return [tool.name for tool in _CapturingExecutor.captured]

    assert "view_image" in await _assembled_model_names("vision-model")
    assert "view_image" not in await _assembled_model_names("text-model")
    assert "view_image" not in await _assembled_model_names(None)


def test_tool_node_effective_tool_follows_the_seam_scope() -> None:
    """The workflow tool node scopes its single tool through the seam: a
    missing or empty scope fails closed with the unchanged error text, and a
    bound scope keeps the knowledge tool name on the scope-enforcing wrapper."""
    knowledge_tool = SimpleNamespace(name=KNOWLEDGE)
    plain_tool = SimpleNamespace(name=READ)

    def _context(**extra) -> ActionContext:
        return ActionContext(
            workflow_name="parity",
            run_id="run-parity",
            node_id="tool_node",
            inputs={},
            state={},
            outputs={},
            **extra,
        )

    missing = _context(knowledge_scope=None)
    assert _ToolAdapter(plain_tool)._effective_tool(missing) is plain_tool
    with pytest.raises(ActionResolutionError, match="knowledge tool is unavailable in this workflow scope"):
        _ToolAdapter(knowledge_tool)._effective_tool(missing)

    assert _ToolAdapter(plain_tool)._effective_tool(_context()) is plain_tool
    with pytest.raises(ActionResolutionError, match="knowledge tool is unavailable in this workflow scope"):
        _ToolAdapter(knowledge_tool)._effective_tool(_context())

    scoped = _context(knowledge_scope=KnowledgeScope.from_bindings({"kb-a": "dataset-a"}))
    assert _ToolAdapter(plain_tool)._effective_tool(scoped) is plain_tool
    adapted = _ToolAdapter(knowledge_tool)._effective_tool(scoped)
    assert adapted.name == KNOWLEDGE
    assert adapted is not knowledge_tool

    empty = _context(knowledge_scope=KnowledgeScope())
    with pytest.raises(ActionResolutionError, match="knowledge tool is unavailable in this workflow scope"):
        _ToolAdapter(knowledge_tool)._effective_tool(empty)


@pytest.mark.asyncio
async def test_compiled_graph_tool_node_uses_frozen_knowledge_scope(env: list, monkeypatch: pytest.MonkeyPatch) -> None:
    """H1 runtime effect: the graph's frozen scope reaches a real tool node,
    and its adapted ``knowledge_search`` dispatches with the frozen document
    allowlist and retrieval profile."""
    from app.agentplatform.workflows.v2.compiler import WorkflowGraphCompiler
    from app.agentplatform.workflows.v2.parser import parse_workflow_v2

    app_config = _make_app_config()
    monkeypatch.setattr(deerflow.config, "get_app_config", lambda: app_config)
    calls: list[tuple[str | None, list[str] | None, list[str] | None, dict | None]] = []

    async def provider(
        query: str,
        *,
        dataset_ids: list[str] | None = None,
        document_ids: list[str] | None = None,
        retrieval_profile: dict | None = None,
    ) -> dict:
        calls.append((query, dataset_ids, document_ids, retrieval_profile))
        return {"results": ["hit"]}

    provider_tool = StructuredTool.from_function(coroutine=provider, name=KNOWLEDGE, description="search the KB")
    fallback = deerflow.tools.tools.resolve_variable

    def resolve(use: str, base: Any) -> Any:
        if use == f"parity:{KNOWLEDGE}":
            return provider_tool
        return fallback(use, base)

    monkeypatch.setattr(deerflow.tools.tools, "resolve_variable", resolve)

    class GraphKnowledgeAdapter:
        def __init__(self, tool: Any) -> None:
            self.inner = _ToolAdapter(tool)

        async def run(self, context: ActionContext, params: dict[str, Any]) -> Any:
            adapted = self.inner._effective_tool(context)
            return await adapted.ainvoke({"query": "q", "knowledge_base": "kb-a"})

    definition = parse_workflow_v2(
        """
schema_version: 2
name: graph-knowledge-scope
inputs: {}
state: {}
entrypoint: search
nodes:
  - id: search
    type: action
    action:
      kind: tool
      name: knowledge_search
edges: []
"""
    )
    scope = {
        "bindings": {"kb-a": "dataset-a"},
        "logical_selectors": ["kb-a"],
        "revisions": {"kb-a": {"revision_id": "revision-1"}},
        "ready_document_ids": {"dataset-a": ["provider-doc-1"]},
        "retrieval_profiles": {"dataset-a": {"top_k": 5}},
        "revision_metadata": {
            "dataset-a": {
                "knowledge_base_id": "kb-a",
                "revision_id": "revision-1",
                "configuration_source": "frozen_run_revision",
            }
        },
    }
    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", KNOWLEDGE): GraphKnowledgeAdapter(provider_tool)}),
    ).compile()

    result = await graph.ainvoke(
        {"inputs": {}, "state": {}, "outputs": {}, "knowledge_scope": scope},
        config={"configurable": {"thread_id": "wf:graph-knowledge-scope"}},
    )

    assert result["outputs"]["search"] == {"results": ["hit"]}
    assert calls == [("q", ["dataset-a"], ["provider-doc-1"], {"top_k": 5})]
