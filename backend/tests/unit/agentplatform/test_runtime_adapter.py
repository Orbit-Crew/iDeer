"""Canonical Agent assembly adapter tests.

The adapter is the single Gateway-facing seam that binds one frozen canonical
resource closure into the DeerFlow lead assembly.  It must hand the frozen
inputs (identity, config, soul, skills, caller tool groups, resource
governance identity) to ``assemble_lead_agent`` and return a factory whose
graphs come from the DeerFlow assembly — the legacy harness factory is not
involved.

The factory's per-Run scope reaches the assembly through the ``ToolAssembler``
seam's ``bind_lead_tool_assembly`` ContextVar binding (candidate #5 T3): the
tests stub the stock factory's *dependencies* — the package attribute stays
stock — install the registered provider, and observe the assembly the way the
harness performs it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from agentplatform_extension.knowledge.scope import KnowledgeScope
from agentplatform_extension.local_runtime import LocalAuthorization, LocalToolExecutor
from langchain_core.tools import BaseTool

import deerflow.tools
import deerflow.tools.tools
from app.agentplatform.runtime_adapter import build_canonical_agent_factory
from app.agentplatform.tool_adapter import install_tool_scopes
from deerflow.extensions import reset_default_extension_seams


@dataclass(frozen=True)
class _Definition:
    resource_id: str
    version: int
    content_hash: str
    path: Path
    config: object
    soul: str


def _stub_stock_factory(monkeypatch, *, with_knowledge: bool = True) -> SimpleNamespace:
    """Dependency stubs letting the real stock factory (``deerflow.tools.tools``)
    assemble a controlled tool list — the same stubbing the seam-contract and
    concurrency tests use.  The ``deerflow.tools`` package attribute stays
    stock; the seam applies the per-Run scope through the ContextVar binding
    at the stock assembly tail.
    """
    knowledge_tool = type("KnowledgeTool", (), {"name": "knowledge_search"})()
    plain_tool = type("PlainTool", (), {"name": "write_file"})()
    config = SimpleNamespace(
        tools=([SimpleNamespace(name="knowledge_search", group="test", use="tests.fake:knowledge_search")] if with_knowledge else []),
        models=[],
    )

    def resolve(use, base):
        if not with_knowledge:
            raise AssertionError("no tool config may be resolved without a knowledge stub")
        return knowledge_tool

    monkeypatch.setattr(deerflow.tools.tools, "is_host_bash_allowed", lambda app_config: True)
    monkeypatch.setattr(deerflow.tools.tools, "resolve_variable", resolve)
    monkeypatch.setattr(deerflow.tools.tools, "BUILTIN_TOOLS", [plain_tool])
    monkeypatch.setattr(deerflow.tools.tools, "SUBAGENT_TOOLS", [])
    monkeypatch.setattr(deerflow.tools.tools, "is_mcp_task_runtime_available", lambda: False)
    monkeypatch.setattr(deerflow.tools.tools, "is_subagent_batch_runtime_available", lambda: False)
    return SimpleNamespace(config=config, knowledge=knowledge_tool, plain=plain_tool)


def test_canonical_factory_builds_through_deerflow_assembly(monkeypatch) -> None:
    captured: dict = {}

    def fake_assemble(config, *, app_config=None, frozen=None):
        captured.update(
            config=config,
            app_config=app_config,
            frozen=frozen,
        )
        return SimpleNamespace(graph="graph")

    monkeypatch.setattr(
        "app.agentplatform.runtime_adapter.assemble_lead_agent",
        fake_assemble,
    )

    definition = _Definition(
        resource_id="0f7d8709-0000-0000-0000-000000000001",
        version=3,
        content_hash="abc123",
        path=Path("/tmp/agent"),
        config=object(),
        soul="frozen soul",
    )
    skills = [object()]
    groups = frozenset({"files"})

    factory = build_canonical_agent_factory(
        definition,
        skills,
        runner_tool_groups=groups,
    )
    result = factory({"configurable": {}})

    assert result == "graph"
    frozen = captured["frozen"]
    assert frozen.agent_name == "0f7d8709-0000-0000-0000-000000000001"
    assert frozen.config is definition.config
    assert frozen.soul == "frozen soul"
    assert frozen.skills == skills
    assert frozen.runner_tool_groups == groups
    assert frozen.resource == {
        "resource_id": definition.resource_id,
        "version": 3,
        "content_hash": "abc123",
    }


def test_canonical_factory_binds_one_immutable_closure(monkeypatch) -> None:
    """Each factory call assembles from the same frozen closure object."""
    seen: list = []

    def fake_assemble(config, *, app_config=None, frozen=None):
        seen.append(frozen)
        return SimpleNamespace(graph=f"graph-{len(seen)}")

    monkeypatch.setattr(
        "app.agentplatform.runtime_adapter.assemble_lead_agent",
        fake_assemble,
    )

    definition = _Definition(
        resource_id="agent-1",
        version=1,
        content_hash="h",
        path=Path("/tmp/agent"),
        config=object(),
        soul="soul",
    )
    factory = build_canonical_agent_factory(definition, [], runner_tool_groups=None)

    first = factory({"configurable": {}})
    second = factory({"configurable": {}})

    assert first == "graph-1"
    assert second == "graph-2"
    assert seen[0] is seen[1]


def test_canonical_factory_scopes_tools_at_the_assembly_seam(monkeypatch) -> None:
    """The factory's knowledge scope reaches the assembly through the per-Run
    ContextVar binding: at the stock assembly tail the registered
    ``ToolAssembler`` provider adapts the knowledge tool to the bound scope —
    no module attribute is rewritten."""
    stubs = _stub_stock_factory(monkeypatch)
    reset_default_extension_seams()
    install_tool_scopes()
    try:
        observed: list[list[object]] = []

        def fake_assemble(config, *, app_config=None, frozen=None):
            # The harness resolves tools through the package attribute at
            # call time; the stubbed stock tail consults the binding.
            observed.append(
                deerflow.tools.get_available_tools(
                    app_config=stubs.config,
                    include_mcp=False,
                    include_upload_tool=False,
                )
            )
            return SimpleNamespace(graph="graph")

        monkeypatch.setattr("app.agentplatform.runtime_adapter.assemble_lead_agent", fake_assemble)
        definition = _Definition("agent", 1, "hash", Path("/tmp/agent"), object(), "soul")

        factory = build_canonical_agent_factory(
            definition,
            [],
            runner_tool_groups=None,
            knowledge_scope=KnowledgeScope.from_bindings({"docs": "dataset"}),
        )
        factory({"configurable": {}})

        assert observed and observed[0][0].name == "knowledge_search"
        assert isinstance(observed[0][0], BaseTool)
    finally:
        reset_default_extension_seams()


def test_canonical_factory_does_not_expose_provider_dataset_ids_to_model(
    monkeypatch,
) -> None:
    captured: dict = {}

    def fake_assemble(config, *, app_config=None, frozen=None):
        captured["frozen"] = frozen
        return SimpleNamespace(graph="graph")

    monkeypatch.setattr("app.agentplatform.runtime_adapter.assemble_lead_agent", fake_assemble)
    definition = _Definition("agent", 1, "hash", Path("/tmp/agent"), object(), "soul")

    factory = build_canonical_agent_factory(
        definition,
        [],
        runner_tool_groups=None,
        knowledge_scope=KnowledgeScope.from_bindings({"docs": "opaque-dataset"}),
    )
    factory({"configurable": {}})

    resource = captured["frozen"].resource
    assert resource["knowledge_scope"] == {"logical_selectors": ["docs"]}
    assert "opaque-dataset" not in repr(resource)


def test_canonical_factory_adds_executable_local_tools(monkeypatch) -> None:
    """Local tools mount through the bound provider at the assembly tail —
    appended after the stock tools, only for a fully authorized pair."""
    stubs = _stub_stock_factory(monkeypatch, with_knowledge=False)
    reset_default_extension_seams()
    install_tool_scopes()
    try:
        observed: list[list[object]] = []

        def fake_assemble(config, *, app_config=None, frozen=None):
            observed.append(
                deerflow.tools.get_available_tools(
                    app_config=stubs.config,
                    include_mcp=False,
                    include_upload_tool=False,
                )
            )
            return SimpleNamespace(graph="graph")

        monkeypatch.setattr("app.agentplatform.runtime_adapter.assemble_lead_agent", fake_assemble)
        definition = _Definition("agent", 1, "hash", Path("/tmp/agent"), object(), "soul")
        authorization = LocalAuthorization.from_capabilities({"local.files.read"}, device_online=True)

        class Route:
            def revalidate(self, value):
                self.authorization = value

            async def dispatch(self, capability, payload, sender):
                return await sender("device", capability, payload)

        async def sender(device_id, capability, payload):
            return {"capability": capability, "payload": dict(payload)}

        executor = LocalToolExecutor(authorization, Route(), sender)
        factory = build_canonical_agent_factory(
            definition,
            [],
            runner_tool_groups=None,
            local_authorization=authorization,
            local_tool_executor=executor,
        )
        factory({"configurable": {}})

        # Stock assembly yields only the plain builtin; the local tool is
        # appended at the end.
        assert observed and [tool.name for tool in observed[0]] == ["write_file", "local.files.read"]
        assert isinstance(observed[0][-1], BaseTool)
    finally:
        reset_default_extension_seams()


def test_canonical_factory_preserves_announced_mcp_schema(monkeypatch) -> None:
    stubs = _stub_stock_factory(monkeypatch, with_knowledge=False)
    reset_default_extension_seams()
    install_tool_scopes()
    try:
        observed: list[list[object]] = []

        def fake_assemble(config, *, app_config=None, frozen=None):
            observed.append(
                deerflow.tools.get_available_tools(
                    app_config=stubs.config,
                    include_mcp=False,
                    include_upload_tool=False,
                )
            )
            return SimpleNamespace(graph="graph")

        monkeypatch.setattr("app.agentplatform.runtime_adapter.assemble_lead_agent", fake_assemble)
        definition = _Definition("agent", 1, "hash", Path("/tmp/agent"), object(), "soul")
        capability = "local.mcp.fs.read_file"
        authorization = LocalAuthorization.from_capabilities({capability}, device_online=True)

        class Route:
            def revalidate(self, value):
                self.authorization = value

            async def dispatch(self, capability, payload, sender):
                return await sender("device", capability, payload)

        async def sender(device_id, capability, payload):
            return payload

        executor = LocalToolExecutor(authorization, Route(), sender)
        factory = build_canonical_agent_factory(
            definition,
            [],
            runner_tool_groups=None,
            local_authorization=authorization,
            local_tool_executor=executor,
            local_tool_descriptors={
                capability: {
                    "description": "read a file",
                    "input_schema": {
                        "type": "object",
                        "properties": {"path": {"type": "string"}},
                        "required": ["path"],
                    },
                }
            },
        )
        factory({"configurable": {}})

        tool = next(tool for tool in observed[0] if tool.name == capability)
        assert tool.args_schema.model_json_schema()["properties"]["path"]["type"] == "string"
    finally:
        reset_default_extension_seams()
