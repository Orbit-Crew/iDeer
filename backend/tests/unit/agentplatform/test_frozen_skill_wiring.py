"""Canonical frozen-run skill metadata, requested skill, and slash activation.

D2 regression: canonical Chat runs mount their frozen run-skill view at
``/mnt/skills`` (D1), but on a flat deployment ``LocalSkillStorage`` discovers
zero skills.  The lead prompt, requested-skill hint, slash activation, and
active-skill tool policy must therefore render/resolve the run's frozen skill
closure directly instead of falling back to legacy storage.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain.agents.middleware.types import ModelRequest
from langchain_core.messages import AIMessage, HumanMessage

from app.agentplatform.resources.skill_types import Skill as CanonicalSkill
from app.agentplatform.resources.skill_types import SkillCategory as CanonicalSkillCategory
from app.agentplatform.runtime_adapter import build_canonical_agent_factory
from deerflow.agents.lead_agent import prompt as prompt_module
from deerflow.agents.lead_agent.prompt import apply_prompt_template, get_skills_prompt_section
from deerflow.agents.middlewares.skill_activation_middleware import SkillActivationMiddleware, is_slash_skill_activation_reminder
from deerflow.agents.middlewares.skill_tool_policy_middleware import SkillToolPolicyMiddleware
from deerflow.config.agents_config import AgentConfig
from deerflow.config.app_config import AppConfig
from deerflow.config.loop_detection_config import LoopDetectionConfig
from deerflow.config.model_config import ModelConfig
from deerflow.config.sandbox_config import SandboxConfig
from deerflow.config.skills_config import SkillsConfig
from deerflow.runtime.secret_context import write_slash_skill_source_path
from deerflow.skills.describe import build_skill_search_setup
from deerflow.skills.storage.local_skill_storage import LocalSkillStorage
from deerflow.skills.types import Skill, SkillCategory

_SLASH_OWNER_TOKEN = "test-slash-source-owner"


def _make_flat_skills_root(tmp_path: Path) -> Path:
    """Create the deployed flat ``resources/skills`` layout (no categories)."""
    flat_root = tmp_path / "flat-skills"
    for name in ("data-report", "data-analysis", "unbound-skill"):
        skill_dir = flat_root / name
        skill_dir.mkdir(parents=True, exist_ok=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Flat layout {name}\n---\n\n# {name}\n",
            encoding="utf-8",
        )
    return flat_root


def _write_skill(tmp_path: Path, name: str, body: str = "# Data report skill\n\nUse scripts/.\n", *, allowed_tools: list[str] | None = None) -> Path:
    skill_dir = tmp_path / "frozen" / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    frontmatter = f"---\nname: {name}\ndescription: Render a data report\n"
    if allowed_tools is not None:
        frontmatter += "allowed-tools:\n" + "".join(f"  - {tool}\n" for tool in allowed_tools)
    frontmatter += "---\n\n"
    (skill_dir / "SKILL.md").write_text(frontmatter + body, encoding="utf-8")
    return skill_dir


def _canonical_skill(tmp_path: Path, name: str, body: str = "# Data report skill\n\nUse scripts/.\n", *, allowed_tools: list[str] | None = None) -> CanonicalSkill:
    skill_dir = _write_skill(tmp_path, name, body, allowed_tools=allowed_tools)
    return CanonicalSkill(
        name=name,
        description=f"Frozen {name} skill",
        license="MIT",
        skill_dir=skill_dir,
        skill_file=skill_dir / "SKILL.md",
        relative_path=Path(name),
        category=CanonicalSkillCategory.CUSTOM,
        allowed_tools=allowed_tools,
        enabled=True,
    )


def _harness_skill(tmp_path: Path, name: str, body: str = "# Data report skill\n\nUse scripts/.\n", *, allowed_tools: tuple[str, ...] | None = None) -> Skill:
    skill_dir = _write_skill(tmp_path, name, body, allowed_tools=list(allowed_tools) if allowed_tools is not None else None)
    return Skill(
        name=name,
        description=f"Frozen {name} skill",
        license="MIT",
        skill_dir=skill_dir,
        skill_file=skill_dir / "SKILL.md",
        relative_path=Path(name),
        category=SkillCategory.CUSTOM,
        allowed_tools=allowed_tools,
        enabled=True,
    )


def _app_config(tmp_path: Path, *, deferred_discovery: bool = False) -> AppConfig:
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
        skills=SkillsConfig(
            path=str(_make_flat_skills_root(tmp_path)),
            container_path="/mnt/skills",
            deferred_discovery=deferred_discovery,
        ),
    )


def _patch_prompt_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(prompt_module, "get_deferred_tools_prompt_section", lambda **kwargs: "")
    monkeypatch.setattr(prompt_module, "_build_acp_section", lambda **kwargs: "")
    monkeypatch.setattr(prompt_module, "_get_memory_context", lambda agent_name=None, **kwargs: "")
    monkeypatch.setattr(prompt_module, "get_agent_soul", lambda agent_name=None, **kwargs: "")
    monkeypatch.setattr(
        "deerflow.config.get_app_config",
        lambda: SimpleNamespace(
            sandbox=SimpleNamespace(mounts=[]),
            skills=SimpleNamespace(container_path="/mnt/skills"),
            skill_evolution=SimpleNamespace(enabled=False),
            memory=SimpleNamespace(enabled=False, injection_enabled=False),
            acp_agents={},
        ),
    )


# ── Runtime adapter adaptation ───────────────────────────────────────────────


def test_runtime_adapter_converts_canonical_skill_to_run_view_path(tmp_path: Path, monkeypatch) -> None:
    canonical = _canonical_skill(tmp_path, "data-report", allowed_tools=["read_file", "bash"])
    captured: dict = {}

    def fake_assemble(config, *, app_config=None, frozen=None):
        captured["frozen"] = frozen
        return SimpleNamespace(graph="graph")

    monkeypatch.setattr("app.agentplatform.runtime_adapter.assemble_lead_agent", fake_assemble)
    definition = SimpleNamespace(
        resource_id="agent-1",
        version=1,
        content_hash="hash",
        path=tmp_path,
        config=AgentConfig(name="data-analysis"),
        soul="soul",
    )

    factory = build_canonical_agent_factory(
        definition,
        [canonical],
        runner_tool_groups=None,
        requested_skill_name="data-report",
    )
    factory({"configurable": {}})

    frozen = captured["frozen"]
    assert frozen.requested_skill_name == "data-report"
    converted = frozen.skills[0]
    assert isinstance(converted, Skill)
    # D1 run-skill view exposes the frozen bytes under /mnt/skills/custom/<alias>.
    assert converted.get_container_file_path("/mnt/skills") == "/mnt/skills/custom/data-report/SKILL.md"
    assert converted.allowed_tools == ("read_file", "bash")
    assert converted.enabled is True
    assert converted.skill_file == canonical.skill_file


def test_runtime_adapter_keeps_non_skill_test_doubles_untouched(monkeypatch) -> None:
    marker = object()
    captured: dict = {}

    def fake_assemble(config, *, app_config=None, frozen=None):
        captured["frozen"] = frozen
        return SimpleNamespace(graph="graph")

    monkeypatch.setattr("app.agentplatform.runtime_adapter.assemble_lead_agent", fake_assemble)
    definition = SimpleNamespace(resource_id="agent", version=1, content_hash="h", path=Path("/tmp"), config=object(), soul="")
    factory = build_canonical_agent_factory(definition, [marker], runner_tool_groups=None)
    factory({"configurable": {}})
    assert captured["frozen"].skills == [marker]


# ── Prompt rendering over a flat legacy layout ───────────────────────────────


def test_flat_legacy_storage_discovers_public_skills(tmp_path: Path) -> None:
    flat_root = _make_flat_skills_root(tmp_path)
    storage = LocalSkillStorage(host_path=str(flat_root), container_path="/mnt/skills")
    skills = storage.load_skills(enabled_only=False)
    assert [skill.name for skill in skills] == ["data-analysis", "data-report", "unbound-skill"]
    assert all(skill.category == SkillCategory.PUBLIC for skill in skills)
    assert skills[0].get_container_file_path("/mnt/skills") == "/mnt/skills/public/data-analysis/SKILL.md"


def test_frozen_skills_render_only_closure_without_legacy_storage(tmp_path: Path, monkeypatch) -> None:
    report = _harness_skill(tmp_path, "data-report")
    analysis = _harness_skill(tmp_path, "data-analysis")
    # Any legacy storage access would return an unrelated skill or explode; the
    # frozen override must not consult it at all.
    monkeypatch.setattr(prompt_module, "get_or_new_skill_storage", lambda **kwargs: (_ for _ in ()).throw(AssertionError("legacy storage must not load")))
    monkeypatch.setattr(prompt_module, "get_or_new_user_skill_storage", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("legacy storage must not load")))
    config = _app_config(tmp_path)

    result = get_skills_prompt_section(
        available_skills={"data-report", "data-analysis"},
        app_config=config,
        skills_override=[report, analysis],
    )

    assert "<available_skills>" in result
    assert "data-report" in result
    assert "data-analysis" in result
    assert "/mnt/skills/custom/data-report/SKILL.md" in result
    assert "/mnt/skills/custom/data-analysis/SKILL.md" in result
    assert "unbound-skill" not in result

    # An empty frozen closure renders no legacy skill section at all.
    assert get_skills_prompt_section(available_skills=None, app_config=config, skills_override=[]) == ""


def test_frozen_prompt_includes_requested_skill_and_respects_allowlist(tmp_path: Path, monkeypatch) -> None:
    _patch_prompt_helpers(monkeypatch)
    config = _app_config(tmp_path)
    report = _harness_skill(tmp_path, "data-report")
    analysis = _harness_skill(tmp_path, "data-analysis")

    prompt = apply_prompt_template(
        available_skills={"data-report", "data-analysis"},
        app_config=config,
        skill_names=None,
        requested_skill_name="data-report",
        skills_override=[report, analysis],
    )

    assert "data-report" in prompt
    assert "/mnt/skills/custom/data-report/SKILL.md" in prompt
    assert "<requested_skill>" in prompt
    assert "**data-report**" in prompt
    assert "<available_skills>" in prompt
    assert "unbound-skill" not in prompt

    # The closure filter still hides skills outside the agent's allowlist.
    filtered = apply_prompt_template(
        available_skills={"data-report"},
        app_config=config,
        skill_names=None,
        skills_override=[report, analysis],
    )
    assert "data-report" in filtered
    assert "data-analysis" not in filtered


def test_frozen_deferred_discovery_index_and_describe_location(tmp_path: Path) -> None:
    config = _app_config(tmp_path, deferred_discovery=True)
    report = _harness_skill(tmp_path, "data-report")
    setup = build_skill_search_setup([report], enabled=True, container_base_path=config.skills.container_path)

    assert setup.skill_names == frozenset({"data-report"})
    assert setup.describe_skill_tool is not None
    command = setup.describe_skill_tool.func("select:data-report", "call-1")
    content = command.update["messages"][0].content
    assert "## Skill: data-report" in content
    assert "/mnt/skills/custom/data-report/SKILL.md" in content


# ── Slash activation and tool policy ─────────────────────────────────────────


def _model_request(messages: list[HumanMessage], *, context: dict | None = None) -> ModelRequest:
    return ModelRequest(
        model=object(),
        messages=messages,
        state={"messages": list(messages)},
        runtime=SimpleNamespace(context={} if context is None else context),
    )


def test_slash_activation_resolves_frozen_skill_without_legacy_storage(tmp_path: Path, monkeypatch) -> None:
    from deerflow.agents.middlewares import skill_activation_middleware as activation_module

    skill = _harness_skill(tmp_path, "data-report", body="# Data Report\n\nRun xlsx_reader.py first.\n")
    monkeypatch.setattr(
        activation_module,
        "get_or_new_skill_storage",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("legacy storage must not be consulted")),
    )
    middleware = SkillActivationMiddleware(
        available_skills={"data-report"},
        app_config=_app_config(tmp_path),
        slash_source_owner_token=_SLASH_OWNER_TOKEN,
        skills_override=[skill],
    )
    captured: list = []

    def handler(request: ModelRequest):
        captured.append(request)
        return AIMessage(content="ok")

    result = middleware.wrap_model_call(
        _model_request([HumanMessage(content="/data-report 生成报告", id="msg-1")]),
        handler,
    )

    assert isinstance(result, AIMessage)
    reminder, user_message = captured[0].messages
    assert is_slash_skill_activation_reminder(reminder)
    assert "Run xlsx_reader.py first." in reminder.content
    assert 'path="/mnt/skills/custom/data-report/SKILL.md"' in reminder.content
    assert user_message.content == "/data-report 生成报告"


def test_slash_activation_rejects_unbound_and_missing_frozen_skills(tmp_path: Path) -> None:
    skill = _harness_skill(tmp_path, "data-report")
    middleware = SkillActivationMiddleware(
        available_skills={"data-report"},
        app_config=_app_config(tmp_path),
        slash_source_owner_token=_SLASH_OWNER_TOKEN,
        skills_override=[skill],
    )

    missing = middleware.wrap_model_call(
        _model_request([HumanMessage(content="/not-bound do work", id="msg-1")]),
        lambda request: AIMessage(content="unexpected"),
    )
    assert isinstance(missing, AIMessage)
    assert "Skill `/not-bound` is not installed." in missing.content

    # A skill present in the flat legacy catalog but outside the frozen closure
    # is still reported as not installed rather than resolved from storage.
    unbound = middleware.wrap_model_call(
        _model_request([HumanMessage(content="/unbound-skill do work", id="msg-2")]),
        lambda request: AIMessage(content="unexpected"),
    )
    assert isinstance(unbound, AIMessage)
    assert "Skill `/unbound-skill` is not installed." in unbound.content

    # A closure skill outside the agent's allowlist reports the distinct error.
    disallowed_middleware = SkillActivationMiddleware(
        available_skills={"data-analysis"},
        app_config=_app_config(tmp_path),
        slash_source_owner_token=_SLASH_OWNER_TOKEN,
        skills_override=[skill],
    )
    disallowed = disallowed_middleware.wrap_model_call(
        _model_request([HumanMessage(content="/data-report do work", id="msg-3")]),
        lambda request: AIMessage(content="unexpected"),
    )
    assert isinstance(disallowed, AIMessage)
    assert "is not available for this agent" in disallowed.content


def test_slash_policy_middleware_uses_frozen_skills_and_keeps_allowed_tools(tmp_path: Path, monkeypatch) -> None:
    from deerflow.agents.middlewares import skill_tool_policy_middleware as policy_module

    skill = _harness_skill(tmp_path, "data-report", allowed_tools=("read_file", "bash"))
    monkeypatch.setattr(
        policy_module,
        "get_or_new_skill_storage",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("legacy storage must not be consulted")),
    )
    middleware = SkillToolPolicyMiddleware(
        available_skills={"data-report"},
        app_config=_app_config(tmp_path),
        slash_source_owner_token=_SLASH_OWNER_TOKEN,
        skills_override=[skill],
    )
    context = {}
    write_slash_skill_source_path(
        context,
        "/mnt/skills/custom/data-report/SKILL.md",
        owner_token=_SLASH_OWNER_TOKEN,
    )
    tools = [SimpleNamespace(name="read_file"), SimpleNamespace(name="bash"), SimpleNamespace(name="web_search")]

    class RequestStub:
        def __init__(self):
            self.tools = tools
            self.state = {"messages": []}
            self.runtime = SimpleNamespace(context=context)
            self.messages = []

        def override(self, **updates):
            clone = RequestStub()
            clone.tools = updates.get("tools", self.tools)
            return clone

    filtered = middleware.wrap_model_call(RequestStub(), lambda request: request)

    assert [tool.name for tool in filtered.tools] == ["read_file", "bash"]

    # Root-alias reads also resolve to the same frozen skill (both D1 paths exist).
    root_request = RequestStub()
    root_request.state = {"messages": [], "skill_context": [{"name": "data-report", "path": "/mnt/skills/data-report/SKILL.md", "description": ""}]}
    root_request.runtime = SimpleNamespace(context={})
    filtered_root = middleware.wrap_model_call(root_request, lambda req: req)
    assert [tool.name for tool in filtered_root.tools] == ["read_file", "bash"]


# ── Assembly wiring ──────────────────────────────────────────────────────────


def test_assemble_lead_agent_renders_frozen_prompt_and_wires_slash_over_flat_layout(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from deerflow.agents.lead_agent import agent as lead_agent_module
    from deerflow.agents.lead_agent.agent import FrozenAgentInputs, assemble_lead_agent

    config = _app_config(tmp_path)
    report = _harness_skill(tmp_path, "data-report", body="# Data Report\n\nRun xlsx_reader.py first.\n")
    # The frozen override must resolve the closure without consulting legacy
    # filesystem storage (which may hold unrelated flat skills).
    monkeypatch.setattr(prompt_module, "get_or_new_skill_storage", lambda **kwargs: (_ for _ in ()).throw(AssertionError("legacy prompt storage must not load")))
    monkeypatch.setattr(prompt_module, "get_or_new_user_skill_storage", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("legacy prompt storage must not load")))

    captured_agent: dict = {}
    monkeypatch.setattr(lead_agent_module, "create_chat_model", lambda **kwargs: object())
    monkeypatch.setattr(lead_agent_module, "create_agent", lambda **kwargs: captured_agent.update(kwargs) or {})
    monkeypatch.setattr("deerflow.tools.get_available_tools", lambda **kwargs: [])

    frozen = FrozenAgentInputs(
        agent_name="data-analysis-agent",
        config=AgentConfig(name="data-analysis", skills=["data-report"]),
        soul="frozen soul",
        skills=[report],
        runner_tool_groups=None,
        requested_skill_name="data-report",
    )
    assemble_lead_agent({"configurable": {}}, app_config=config, frozen=frozen)

    prompt = captured_agent["system_prompt"]
    assert "<available_skills>" in prompt
    assert "data-report" in prompt
    assert "/mnt/skills/custom/data-report/SKILL.md" in prompt
    assert "<requested_skill>" in prompt
    assert "**data-report**" in prompt
    assert "unbound-skill" not in prompt

    middlewares = captured_agent["middleware"]
    activation = next(middleware for middleware in middlewares if isinstance(middleware, SkillActivationMiddleware))
    assert activation._skills_override == [report]
    policy = next(middleware for middleware in middlewares if isinstance(middleware, SkillToolPolicyMiddleware))
    assert policy._skills_override == [report]

    captured_messages: list = []

    def handler(request: ModelRequest):
        captured_messages.append(request)
        return AIMessage(content="ok")

    request = _model_request([HumanMessage(content="/data-report 生成报告", id="msg-assembled")])
    result = activation.wrap_model_call(request, handler)
    assert isinstance(result, AIMessage)
    reminder, _user = captured_messages[0].messages
    assert is_slash_skill_activation_reminder(reminder)
    assert "Run xlsx_reader.py first." in reminder.content
    assert 'path="/mnt/skills/custom/data-report/SKILL.md"' in reminder.content


def test_legacy_slash_activation_resolves_flat_catalog_and_hides_offline_skills(tmp_path: Path, monkeypatch) -> None:
    from deerflow.agents.middlewares import skill_activation_middleware as activation_module

    flat_root = tmp_path / "flat-skills"
    for name, extra in (("data-report", ""), ("image-generation", "requires-internet: true\n")):
        skill_dir = flat_root / name
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: Flat layout {name}\n{extra}---\n\n# {name}\n",
            encoding="utf-8",
        )
    storage = LocalSkillStorage(host_path=str(flat_root), container_path="/mnt/skills")
    monkeypatch.setattr(activation_module, "get_or_new_skill_storage", lambda **kwargs: storage)
    monkeypatch.setattr("deerflow.skills.storage.skill_storage.skill_network_is_offline", lambda: False)
    middleware = SkillActivationMiddleware(
        app_config=_app_config(tmp_path),
        slash_source_owner_token=_SLASH_OWNER_TOKEN,
    )
    online = middleware._resolve_activation("/data-report 生成报告")
    assert online is not None and online.activation is not None
    assert online.activation.skill_name == "data-report"

    monkeypatch.setattr("deerflow.skills.storage.skill_storage.skill_network_is_offline", lambda: True)
    blocked = middleware._resolve_activation("/image-generation 生成图片")
    assert blocked is not None and blocked.failure_message is not None
    assert "not installed" in blocked.failure_message
