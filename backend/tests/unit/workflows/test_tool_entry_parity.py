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

Declared pre-existing differences (A2/A3 scope — declared, not fixed here):

- workflow nodes never mount device-local tools: the parity config carries no
  local authorization/executor pair on either entry;
- the workflow request does not pass ``model_name`` / ``subagent_enabled`` /
  ``include_*`` and relies on the stock defaults; the parity config uses a
  single non-vision model, no MCP catalog and no subagent tools so the
  defaults agree with the canonical lead call;
- workflow nodes do not eagerly filter assembled tools by frozen-skill
  ``allowed_tools`` policies while the canonical assembly does — pinned by
  ``test_frozen_skill_eager_filtering_divergence_is_declared``.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from agentplatform_extension.knowledge.scope import KnowledgeScope

import app.agentplatform.tool_adapter as tool_adapter_module
import deerflow.config
import deerflow.tools.tools
from app.agentplatform.resources.runtime import CanonicalAgentDefinition
from app.agentplatform.runtime_adapter import build_canonical_agent_factory
from app.agentplatform.tool_adapter import bind_workflow_tool_scope, install_tool_scopes, narrow_knowledge_scope
from app.agentplatform.workflows.v2 import executor_bridge as executor_module
from app.agentplatform.workflows.v2.adapters import (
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
#: tools (config order) plus the always-included upload builtin.
STOCK_READ_NAMES = [READ, KNOWLEDGE, UPLOAD]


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
    under_workflow_binding: bool = False,
) -> list[str]:
    """Assemble one workflow Agent node's executor tools and return their names.

    ``under_workflow_binding`` simulates a nested run: the node assembly
    executes inside the ``bind_workflow_tool_scope`` binding the executor
    bridge installs around ``_aexecute`` for native task delegation.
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
    if under_workflow_binding:
        agent_scope = narrow_knowledge_scope(context.knowledge_scope, definition.knowledge_resource_ids)
        with bind_workflow_tool_scope(agent_scope):
            await adapter._build_executor(context, {"prompt": "work"})
    else:
        await adapter._build_executor(context, {"prompt": "work"})
    return [tool.name for tool in _CapturingExecutor.captured]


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
async def test_parity_holds_without_knowledge_scope(env: list, monkeypatch: pytest.MonkeyPatch) -> None:
    definition = _definition()

    canonical = _canonical_tool_names(monkeypatch, definition, knowledge_scope=None)
    workflow = await _workflow_tool_names(monkeypatch, definition, knowledge_scope=None)

    assert canonical == workflow == STOCK_READ_NAMES
    # No scope → no binding and no explicit adaptation on either entry.
    assert env == []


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

    assert canonical == workflow == [READ, UPLOAD]
    assert len(env) == 2


@pytest.mark.asyncio
async def test_nested_workflow_binding_drops_knowledge_tool_without_double_adaptation(
    env: list,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A workflow node assembly nested inside a bound execution (native task
    delegation) sees the fail-closed workflow binding: the stock tail drops
    the knowledge tool and the seam's explicit ``scope_tools`` finds nothing
    left to adapt — the result is the fail-closed list, never a
    double-wrapped knowledge tool and never a crash."""
    definition = _definition()
    scope = KnowledgeScope.from_bindings({"kb-a": "dataset-a"})
    narrowed = narrow_knowledge_scope(scope, definition.knowledge_resource_ids)

    canonical = _canonical_tool_names(monkeypatch, definition, knowledge_scope=narrowed)
    before = len(env)
    nested = await _workflow_tool_names(monkeypatch, definition, knowledge_scope=scope, under_workflow_binding=True)

    assert canonical == STOCK_READ_NAMES
    assert nested == [READ, UPLOAD]
    # One fail-closed tail adaptation plus one no-op scope_tools adaptation —
    # the knowledge tool was dropped by the first, so the second could not
    # wrap it again.
    assert len(env) - before == 2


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
    assert workflow == STOCK_READ_NAMES


def test_tool_node_effective_tool_follows_the_seam_scope() -> None:
    """The workflow tool node scopes its single tool through the seam: no
    scope is a pass-through, a bound scope keeps the knowledge tool name on
    the scope-enforcing wrapper, and an empty scope fails closed with the
    unchanged error text."""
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

    assert _ToolAdapter(plain_tool)._effective_tool(_context()) is plain_tool
    assert _ToolAdapter(knowledge_tool)._effective_tool(_context()) is knowledge_tool

    scoped = _context(knowledge_scope=KnowledgeScope.from_bindings({"kb-a": "dataset-a"}))
    assert _ToolAdapter(plain_tool)._effective_tool(scoped) is plain_tool
    adapted = _ToolAdapter(knowledge_tool)._effective_tool(scoped)
    assert adapted.name == KNOWLEDGE
    assert adapted is not knowledge_tool

    empty = _context(knowledge_scope=KnowledgeScope())
    with pytest.raises(ActionResolutionError, match="knowledge tool is unavailable in this workflow scope"):
        _ToolAdapter(knowledge_tool)._effective_tool(empty)
