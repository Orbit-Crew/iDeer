"""Frozen canonical Agent inputs entering the DeerFlow lead assembly.

AgentPlatform freezes a canonical resource closure (UUID / version / hash)
before a Run starts.  The assembly must build the lead graph from that frozen
closure — never from mutable on-disk agent state — must intersect the frozen
tool groups with the caller's runner groups, and must withhold agent
self-mutation for read-only enterprise resources.

Tool assembly is exercised through the real stock factory with stubbed
dependencies (candidate #5): the ``deerflow.tools`` package attribute stays
stock — scoping travels through the ``ToolAssembler`` provider and per-Run
ContextVar binding, never through a rewritten module attribute.
"""

from __future__ import annotations

import pytest

import deerflow.tools.tools
from deerflow.agents.lead_agent import agent as lead_agent_module
from deerflow.agents.lead_agent.agent import FrozenAgentInputs, assemble_lead_agent
from deerflow.config.agents_config import AgentConfig
from deerflow.config.app_config import AppConfig
from deerflow.config.loop_detection_config import LoopDetectionConfig
from deerflow.config.model_config import ModelConfig
from deerflow.config.sandbox_config import SandboxConfig
from deerflow.skills.types import Skill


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
        sandbox=SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider"),
        loop_detection=LoopDetectionConfig(),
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


def _frozen_inputs(**overrides) -> FrozenAgentInputs:
    values = {
        "agent_name": "0f7d8709-0000-0000-0000-000000000001",
        "config": AgentConfig(name="canonical-agent"),
        "soul": "frozen soul",
        "skills": [_make_skill("srs-writing")],
        "runner_tool_groups": frozenset({"files", "web"}),
        "resource": {
            "resource_id": "0f7d8709-0000-0000-0000-000000000001",
            "version": 3,
            "content_hash": "abc123",
        },
    }
    values.update(overrides)
    return FrozenAgentInputs(**values)


def _patch_assembly(monkeypatch, captured: dict) -> None:
    monkeypatch.setattr(lead_agent_module, "build_middlewares", lambda config, **kwargs: [])
    monkeypatch.setattr(lead_agent_module, "apply_prompt_template", lambda **kwargs: "system prompt")
    monkeypatch.setattr(lead_agent_module, "create_chat_model", lambda **kwargs: object())
    monkeypatch.setattr(lead_agent_module, "create_agent", lambda **kwargs: kwargs)
    monkeypatch.setattr(lead_agent_module, "build_tracing_callbacks", lambda: [])
    # Sentinel replacing the real ``update_agent`` builtin: if the harness
    # appends it to the graph tools for a frozen run, this object shows up.
    sentinel = type("UpdateAgentSentinel", (), {"name": "update_agent-builtin"})()
    import deerflow.tools.builtins as builtins_module

    monkeypatch.setattr(builtins_module, "update_agent", sentinel)

    # Dependency stubs let the real stock factory assemble a controlled list:
    # every call runs the host-bash gate first, which records the assembly
    # inputs and keeps the real tool loading out of these tests.
    def _record_host_bash(app_config):
        captured.setdefault("tools_calls", []).append(app_config)
        return True

    monkeypatch.setattr(deerflow.tools.tools, "is_host_bash_allowed", _record_host_bash)
    monkeypatch.setattr(
        deerflow.tools.tools,
        "resolve_variable",
        lambda use, base: type("T", (), {"name": "read_file"})(),
    )
    monkeypatch.setattr(deerflow.tools.tools, "BUILTIN_TOOLS", [type("T", (), {"name": "read_file"})()])
    monkeypatch.setattr(deerflow.tools.tools, "SUBAGENT_TOOLS", [])
    monkeypatch.setattr(deerflow.tools.tools, "is_mcp_task_runtime_available", lambda: False)
    monkeypatch.setattr(deerflow.tools.tools, "is_subagent_batch_runtime_available", lambda: False)


def test_assemble_lead_agent_builds_from_frozen_inputs(monkeypatch):
    """The frozen closure replaces on-disk agent config, skills and soul."""
    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)

    def _fail_load_agent_config(name, *, user_id=None):
        raise AssertionError("load_agent_config must not be called for frozen runs")

    def _fail_load_skills(available_skills, *, app_config, user_id=None):
        raise AssertionError("_load_enabled_available_skills must not be called for frozen runs")

    monkeypatch.setattr(lead_agent_module, "load_agent_config", _fail_load_agent_config)
    monkeypatch.setattr(lead_agent_module, "_load_enabled_available_skills", _fail_load_skills)

    result = assemble_lead_agent(
        {"configurable": {}},
        app_config=app_config,
        frozen=_frozen_inputs(),
    )

    graph = result.graph
    # Tools resolved with the frozen AgentConfig's tool groups.
    assert captured["tools_calls"], "get_available_tools must be called"
    # Self-mutation is withheld for read-only frozen resources: the real
    # update_agent builtin is never appended to the graph tools.
    tool_names = [tool.name for tool in graph["tools"]]
    assert "update_agent-builtin" not in tool_names
    assert result.descriptor is None  # no observers registered


def test_assemble_lead_agent_filters_tools_by_frozen_skill_allowed_tools(monkeypatch):
    """Frozen skill allowed_tools narrows the executable tool set.

    A frozen skill's allowlist is an execution policy for the resource
    closure, not just catalog metadata: tools outside it may be installed
    but are not executable through this run (develop behavior, agent.py
    ``filter_tools_by_skill_allowed_tools``).
    """
    import deerflow.tools.tools as tools_module

    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)
    read_file = type("T", (), {"name": "read_file"})()
    write_file = type("T", (), {"name": "write_file"})()
    monkeypatch.setattr(tools_module, "BUILTIN_TOOLS", [read_file, write_file])

    skill = _make_skill("srs-writing", allowed_tools=("read_file",))

    result = assemble_lead_agent(
        {"configurable": {}},
        app_config=app_config,
        frozen=_frozen_inputs(skills=[skill]),
    )

    tool_names = {tool.name for tool in result.graph["tools"]}
    assert tool_names == {"read_file"}


def test_assemble_lead_agent_keeps_builtin_read_file_when_frozen_skill_restricts_tools(monkeypatch):
    """Framework built-ins (e.g. read_file) stay available under frozen skill allowed-tools."""
    import deerflow.tools.tools as tools_module

    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)
    bash = type("T", (), {"name": "bash"})()
    read_file = type("T", (), {"name": "read_file"})()
    write_file = type("T", (), {"name": "write_file"})()
    monkeypatch.setattr(tools_module, "BUILTIN_TOOLS", [bash, read_file, write_file])

    skill = _make_skill("bash-only-skill", allowed_tools=("bash",))

    result = assemble_lead_agent(
        {"configurable": {}},
        app_config=app_config,
        frozen=_frozen_inputs(skills=[skill]),
    )

    tool_names = {tool.name for tool in result.graph["tools"]}
    assert tool_names == {"bash", "read_file"}


def test_assemble_lead_agent_unrestricted_sibling_prevents_narrow_skill_stripping_tools(monkeypatch):
    """A narrow-policy skill beside an unrestricted sibling must not strip sibling core tools."""
    import deerflow.tools.tools as tools_module

    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)
    tools = [type("T", (), {"name": name})() for name in ("read_file", "write_file", "bash", "ask_clarification")]
    monkeypatch.setattr(tools_module, "BUILTIN_TOOLS", tools)

    unrestricted_sibling = _make_skill("translate", allowed_tools=None)
    narrow_skill = _make_skill("humanizer-zh", allowed_tools=("read_file", "write_file"))

    result = assemble_lead_agent(
        {"configurable": {}},
        app_config=app_config,
        frozen=_frozen_inputs(skills=[unrestricted_sibling, narrow_skill]),
    )

    tool_names = {tool.name for tool in result.graph["tools"]}
    assert {"read_file", "write_file", "bash", "ask_clarification", "list_uploaded_files"} <= tool_names


def test_assemble_lead_agent_unrestricted_sibling_prevents_empty_policy_zeroing_tools(monkeypatch):
    """An explicit empty allowed-tools skill beside an unrestricted sibling must not zero tools."""
    import deerflow.tools.tools as tools_module

    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)
    tools = [type("T", (), {"name": name})() for name in ("read_file", "write_file", "bash")]
    monkeypatch.setattr(tools_module, "BUILTIN_TOOLS", tools)

    empty_skill = _make_skill("no-tools-skill", allowed_tools=())
    unrestricted_sibling = _make_skill("unrestricted-sibling", allowed_tools=None)

    result = assemble_lead_agent(
        {"configurable": {}},
        app_config=app_config,
        frozen=_frozen_inputs(skills=[empty_skill, unrestricted_sibling]),
    )

    tool_names = {tool.name for tool in result.graph["tools"]}
    assert {"read_file", "write_file", "bash", "list_uploaded_files"} <= tool_names


def test_assemble_lead_agent_unions_explicit_only_skills(monkeypatch):
    """When every bound skill declares allowed-tools, assembly keeps their union plus builtins."""
    import deerflow.tools.tools as tools_module

    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)
    tools = [type("T", (), {"name": name})() for name in ("read_file", "write_file", "bash", "grep")]
    monkeypatch.setattr(tools_module, "BUILTIN_TOOLS", tools)

    skill_a = _make_skill("skill-a", allowed_tools=("bash",))
    skill_b = _make_skill("skill-b", allowed_tools=("write_file",))

    result = assemble_lead_agent(
        {"configurable": {}},
        app_config=app_config,
        frozen=_frozen_inputs(skills=[skill_a, skill_b]),
    )

    tool_names = {tool.name for tool in result.graph["tools"]}
    assert tool_names == {"bash", "write_file", "read_file"}


def test_assemble_lead_agent_records_resource_identity_in_policies(monkeypatch):
    """The assembly descriptor policies carry the frozen resource identity."""
    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)

    seen: dict = {}

    real_complete = lead_agent_module._complete_assembly

    def _capture_complete(**kwargs):
        seen["policies"] = kwargs["effective_policies"]
        return real_complete(**kwargs)

    monkeypatch.setattr(lead_agent_module, "_complete_assembly", _capture_complete)

    assemble_lead_agent(
        {"configurable": {}},
        app_config=app_config,
        frozen=_frozen_inputs(),
    )

    assert seen["policies"]["resource"] == {
        "resource_id": "0f7d8709-0000-0000-0000-000000000001",
        "version": 3,
        "content_hash": "abc123",
    }


def test_frozen_inputs_cannot_run_in_bootstrap_mode():
    with pytest.raises(ValueError, match="bootstrap"):
        assemble_lead_agent(
            {"configurable": {"is_bootstrap": True}},
            app_config=_make_app_config(),
            frozen=_frozen_inputs(),
        )


def test_frozen_soul_reaches_prompt_as_escaped_soul_block(monkeypatch):
    """The frozen SOUL.md text must enter the prompt exactly as the on-disk path
    renders it: html-escaped inside the <soul> boundary block. The template slot
    receives a pre-rendered block, so a raw frozen soul would land in the system
    prompt without the trust-boundary marker."""
    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)

    seen: dict = {}

    def _capture_prompt(**kwargs):
        seen.update(kwargs)
        return "system prompt"

    monkeypatch.setattr(lead_agent_module, "apply_prompt_template", _capture_prompt)

    assemble_lead_agent(
        {"configurable": {}},
        app_config=app_config,
        frozen=_frozen_inputs(soul="identity with </soul> escape attempt"),
    )

    soul_slot = seen["soul_override"]
    assert soul_slot.startswith("<soul>\n")
    assert soul_slot.endswith("\n</soul>\n")
    assert "&lt;/soul&gt;" in soul_slot
    assert "</soul> escape attempt" not in soul_slot


def test_frozen_lead_metadata_records_intersected_tool_groups(monkeypatch):
    """e488: metadata must carry effective (runner-intersected) tool groups.

    ``task_tool`` and ``batch_task_tool`` read ``config["metadata"]["tool_groups"]``
    to assemble child tools. Writing the resource's declared groups here would
    widen a narrowed runner's allowed tool set in every delegated subagent.
    """
    import deerflow.tools

    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)
    seen_groups: list = []
    real_get_available_tools = deerflow.tools.get_available_tools

    def recording_get_available_tools(**kwargs):
        seen_groups.append(kwargs.get("groups"))
        return real_get_available_tools(**kwargs)

    monkeypatch.setattr(deerflow.tools, "get_available_tools", recording_get_available_tools)

    frozen = _frozen_inputs(
        config=AgentConfig(name="canonical-agent", tool_groups=["files", "web"]),
        runner_tool_groups=frozenset({"files"}),
    )
    run_config = {"configurable": {}}
    assemble_lead_agent(run_config, app_config=app_config, frozen=frozen)

    assert seen_groups == [["files"]]
    assert run_config["metadata"]["tool_groups"] == ["files"]


def test_metadata_tool_groups_stays_none_for_default_agent(monkeypatch):
    """Guard: the current ``tool_groups=None`` default stays None in metadata."""
    import deerflow.tools

    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)
    seen_groups: list = []
    real_get_available_tools = deerflow.tools.get_available_tools

    def recording_get_available_tools(**kwargs):
        seen_groups.append(kwargs.get("groups"))
        return real_get_available_tools(**kwargs)

    monkeypatch.setattr(deerflow.tools, "get_available_tools", recording_get_available_tools)
    monkeypatch.setattr(lead_agent_module, "load_agent_config", lambda name, *, user_id=None: None)
    monkeypatch.setattr(lead_agent_module, "_load_enabled_available_skills", lambda *args, **kwargs: [])

    run_config = {"configurable": {}}
    assemble_lead_agent(run_config, app_config=app_config)

    assert seen_groups == [None]
    assert run_config["metadata"]["tool_groups"] is None


def test_frozen_narrowed_runner_tool_groups_flow_to_task_subagent(monkeypatch):
    """e488 end-to-end: the frozen lead's narrowed groups reach a ``task`` child."""
    import asyncio
    import importlib
    from enum import Enum
    from types import SimpleNamespace

    import deerflow.tools
    from deerflow.subagents.config import SubagentConfig

    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)
    seen_groups: list = []
    real_get_available_tools = deerflow.tools.get_available_tools

    def recording_get_available_tools(**kwargs):
        seen_groups.append(kwargs.get("groups"))
        return real_get_available_tools(**kwargs)

    monkeypatch.setattr(deerflow.tools, "get_available_tools", recording_get_available_tools)

    frozen = _frozen_inputs(
        config=AgentConfig(name="canonical-agent", tool_groups=["files", "web"]),
        runner_tool_groups=frozenset({"files"}),
    )
    run_config = {"configurable": {}}
    assemble_lead_agent(run_config, app_config=app_config, frozen=frozen)
    assert seen_groups == [["files"]]

    task_tool_module = importlib.import_module("deerflow.tools.builtins.task_tool")

    class FakeSubagentStatus(Enum):
        PENDING = "pending"
        RUNNING = "running"
        COMPLETED = "completed"
        FAILED = "failed"
        CANCELLED = "cancelled"
        TIMED_OUT = "timed_out"

    events = []

    class DummyExecutor:
        def __init__(self, **_kwargs) -> None:
            pass

        def execute_async(self, prompt, task_id=None):
            return "execution-1"

    async def _no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(task_tool_module, "SubagentStatus", FakeSubagentStatus)
    monkeypatch.setattr(task_tool_module, "SubagentExecutor", DummyExecutor)
    monkeypatch.setattr(
        task_tool_module,
        "get_subagent_config",
        lambda _name: SubagentConfig(
            name="general-purpose",
            description="General helper",
            system_prompt="Base system prompt",
            max_turns=5,
            timeout_seconds=10,
        ),
    )
    monkeypatch.setattr(
        task_tool_module,
        "get_background_task_result",
        lambda _execution_id: SimpleNamespace(
            status=FakeSubagentStatus.COMPLETED,
            result="done",
            error=None,
            stop_reason=None,
            ai_messages=[],
            token_usage_records=[],
            tool_receipts=None,
            bash_executions=None,
        ),
    )
    monkeypatch.setattr(task_tool_module, "get_stream_writer", lambda: events.append)
    monkeypatch.setattr(task_tool_module.asyncio, "sleep", _no_sleep)

    seen_groups.clear()
    runtime = SimpleNamespace(
        state={
            "sandbox": {"sandbox_id": "local"},
            "thread_data": {"workspace_path": "/tmp/workspace"},
            "uploaded_files": [],
        },
        context={"thread_id": "thread-1"},
        config={"metadata": run_config["metadata"]},
    )
    coroutine = getattr(task_tool_module.task_tool, "coroutine", None)
    if coroutine is not None:
        asyncio.run(
            coroutine(
                runtime=runtime,
                description="delegated task",
                prompt="use only the narrowed groups",
                subagent_type="general-purpose",
                tool_call_id="tc-narrowed-groups",
            )
        )
    else:
        task_tool_module.task_tool.func(
            runtime=runtime,
            description="delegated task",
            prompt="use only the narrowed groups",
            subagent_type="general-purpose",
            tool_call_id="tc-narrowed-groups",
        )

    assert seen_groups == [["files"]]


def test_assemble_lead_agent_frozen_skill_filters_post_appended_and_middleware_tools(monkeypatch):
    """SPEC-H6: frozen skill allowed-tools closure must cover post-appended tools
    (memory_*, history_*, task_note, project_document) and middleware-declared
    tools (e.g. write_todos), not only raw_tools."""
    from langchain_core.tools import StructuredTool

    import deerflow.tools.tools as tools_module
    from deerflow.config.memory_config import MemoryConfig
    from deerflow.config.task_continuity_config import TaskContinuityConfig
    from deerflow.runtime.context_keys import PROJECT_CONTEXT_KEY

    app_config = AppConfig(
        models=_make_app_config().models,
        sandbox=_make_app_config().sandbox,
        loop_detection=LoopDetectionConfig(),
        memory=MemoryConfig(enabled=True, mode="tool"),
        task_continuity=TaskContinuityConfig(enabled=True),
    )
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)

    write_todos_tool = StructuredTool.from_function(lambda x="": x, name="write_todos", description="Plan todos")

    class _FakeTodoMiddleware:
        name = "TodoListMiddleware"
        tools = [write_todos_tool]

    monkeypatch.setattr(lead_agent_module, "build_middlewares", lambda config, **kwargs: [_FakeTodoMiddleware()])
    read_file = type("T", (), {"name": "read_file"})()
    write_file = type("T", (), {"name": "write_file"})()
    monkeypatch.setattr(tools_module, "BUILTIN_TOOLS", [read_file, write_file])

    skill = _make_skill("reader-only", allowed_tools=("read_file",))

    result = assemble_lead_agent(
        {"configurable": {PROJECT_CONTEXT_KEY: {"project_id": "proj-1"}}},
        app_config=app_config,
        frozen=_frozen_inputs(skills=[skill]),
    )

    tool_names = {tool.name for tool in result.graph["tools"]}
    middleware_tool_names = {tool.name for mw in result.graph["middleware"] for tool in getattr(mw, "tools", ())}
    assert tool_names == {"read_file"}
    assert "write_todos" not in middleware_tool_names


def test_assemble_lead_agent_frozen_skill_empty_allowed_tools_blocks_post_appended_and_middleware_tools(monkeypatch):
    """SPEC-H6 + STD-H4: explicit empty allowed_tools=() blocks every business tool
    including post-appended memory/continuity/project tools and middleware tools."""
    from langchain_core.tools import StructuredTool

    import deerflow.tools.tools as tools_module
    from deerflow.config.memory_config import MemoryConfig
    from deerflow.config.task_continuity_config import TaskContinuityConfig
    from deerflow.runtime.context_keys import PROJECT_CONTEXT_KEY
    from deerflow.skills.tool_policy import ALWAYS_AVAILABLE_BUILTIN_TOOL_NAMES

    app_config = AppConfig(
        models=_make_app_config().models,
        sandbox=_make_app_config().sandbox,
        loop_detection=LoopDetectionConfig(),
        memory=MemoryConfig(enabled=True, mode="tool"),
        task_continuity=TaskContinuityConfig(enabled=True),
    )
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)

    write_todos_tool = StructuredTool.from_function(lambda x="": x, name="write_todos", description="Plan todos")

    class _FakeTodoMiddleware:
        name = "TodoListMiddleware"
        tools = [write_todos_tool]

    monkeypatch.setattr(lead_agent_module, "build_middlewares", lambda config, **kwargs: [_FakeTodoMiddleware()])
    read_file = type("T", (), {"name": "read_file"})()
    write_file = type("T", (), {"name": "write_file"})()
    monkeypatch.setattr(tools_module, "BUILTIN_TOOLS", [read_file, write_file])

    skill = _make_skill("no-tools", allowed_tools=())

    result = assemble_lead_agent(
        {"configurable": {PROJECT_CONTEXT_KEY: {"project_id": "proj-1"}}},
        app_config=app_config,
        frozen=_frozen_inputs(skills=[skill]),
    )

    tool_names = {tool.name for tool in result.graph["tools"]}
    middleware_tool_names = {tool.name for mw in result.graph["middleware"] for tool in getattr(mw, "tools", ())}
    assert tool_names <= ALWAYS_AVAILABLE_BUILTIN_TOOL_NAMES
    assert "write_todos" not in middleware_tool_names


def test_assemble_lead_agent_frozen_offline_skill_filtered_fail_closed(monkeypatch, tmp_path):
    """SPEC-L2: under IDEER_NETWORK_MODE=offline, a direct FrozenAgentInputs run
    with a requires-internet skill must drop that skill from enabled_skills and
    must NOT revert its allowed_tools to allow-all."""
    import deerflow.tools.tools as tools_module

    monkeypatch.setenv("IDEER_NETWORK_MODE", "offline")
    app_config = _make_app_config()
    captured: dict = {}
    _patch_assembly(monkeypatch, captured)

    seen_mw_kwargs: dict = {}

    def _capture_middlewares(config, **kwargs):
        seen_mw_kwargs.update(kwargs)
        return []

    monkeypatch.setattr(lead_agent_module, "build_middlewares", _capture_middlewares)
    web_fetch = type("T", (), {"name": "web_fetch"})()
    read_file = type("T", (), {"name": "read_file"})()
    monkeypatch.setattr(tools_module, "BUILTIN_TOOLS", [web_fetch, read_file])

    skill_dir = tmp_path / "internet-research"
    skill_dir.mkdir()
    skill_file = skill_dir / "SKILL.md"
    skill_file.write_text(
        "---\nname: internet-research\ndescription: Needs internet\nrequires-internet: true\nallowed-tools:\n  - web_fetch\n---\nBody\n",
        encoding="utf-8",
    )

    internet_skill = Skill(
        name="internet-research",
        description="Needs internet",
        category="research",
        enabled=True,
        license="MIT",
        skill_dir=skill_dir,
        skill_file=skill_file,
        relative_path="internet-research/SKILL.md",
        allowed_tools=("web_fetch",),
    )

    result = assemble_lead_agent(
        {"configurable": {}},
        app_config=app_config,
        frozen=_frozen_inputs(skills=[internet_skill]),
    )

    assert seen_mw_kwargs["skills_override"] == []
    tool_names = {tool.name for tool in result.graph["tools"]}
    assert "web_fetch" not in tool_names
    assert tool_names == {"read_file"}
