"""Contract tests for bundled skill allowed-tools and frozen agent assembly (Issue #257 / P0-10)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

import deerflow.tools.tools as tools_module
from app.agentplatform.resources.skill_parser import parse_skill_file
from app.agentplatform.resources.skill_types import SkillCategory
from app.agentplatform.runtime_adapter import _frozen_skill_for_assembly
from deerflow.agents.lead_agent import agent as lead_agent_module
from deerflow.agents.lead_agent.agent import FrozenAgentInputs, assemble_lead_agent
from deerflow.config.agents_config import AgentConfig
from deerflow.config.app_config import AppConfig
from deerflow.config.loop_detection_config import LoopDetectionConfig
from deerflow.config.model_config import ModelConfig
from deerflow.config.sandbox_config import SandboxConfig
from deerflow.config.tool_config import ToolConfig, ToolGroupConfig
from deerflow.skills.frontmatter import split_skill_markdown
from deerflow.skills.parser import _PORTABLE_TOOL_ALIASES, _split_portable_allowed_tools

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILLS_ROOT = REPO_ROOT / "resources" / "skills"
AGENTS_ROOT = REPO_ROOT / "resources" / "agents"

ALL_RUNTIME_TOOLS: list[tuple[str, str]] = [
    ("ls", "file:read"),
    ("read_file", "file:read"),
    ("glob", "file:read"),
    ("grep", "file:read"),
    ("write_file", "file:write"),
    ("str_replace", "file:write"),
    ("bash", "bash"),
    ("read_document", "document"),
    ("analyze_code_evidence", "code"),
    ("read_binary_hex", "code"),
    ("code_interpreter", "code"),
    ("read_dat", "telemetry"),
    ("parse_dat", "telemetry"),
    ("start_zeroing_run", "fault-zeroing"),
    ("confirm_zeroing_run", "fault-zeroing"),
    ("check_zeroing_run", "fault-zeroing"),
]

KNOWN_TOOL_NAMES = frozenset(name for name, _ in ALL_RUNTIME_TOOLS) | frozenset(
    {
        "present_files",
        "ask_clarification",
        "review_skill_package",
        "task",
        "list_uploaded_files",
        "inspect_run_status",
        "view_image",
        "describe_skill",
        "tool_search",
        "web_search",
        "web_fetch",
    }
)

AFFECTED_AGENT_REQUIRED_TOOLS: dict[str, set[str]] = {
    "document-writing": {
        "read_file",
        "write_file",
        "str_replace",
        "bash",
        "ls",
        "glob",
        "grep",
        "read_document",
        "present_files",
        "ask_clarification",
    },
    "summarize": {
        "read_file",
        "write_file",
        "str_replace",
        "bash",
        "ls",
        "glob",
        "grep",
        "read_document",
        "present_files",
        "ask_clarification",
        "list_uploaded_files",
    },
    "office-docs": {
        "read_file",
        "write_file",
        "str_replace",
        "bash",
        "ls",
        "glob",
        "grep",
        "read_document",
        "present_files",
        "ask_clarification",
    },
    "ppt-web": {
        "read_file",
        "write_file",
        "str_replace",
        "bash",
        "ls",
        "glob",
        "grep",
        "read_document",
        "present_files",
        "ask_clarification",
    },
    "translation": {
        "read_file",
        "write_file",
        "str_replace",
        "bash",
        "ls",
        "glob",
        "grep",
        "read_document",
        "present_files",
        "ask_clarification",
    },
    "creative-play": {
        "read_file",
        "write_file",
        "str_replace",
        "bash",
        "ls",
        "glob",
        "grep",
        "read_document",
        "present_files",
        "ask_clarification",
    },
    "fault-zeroing": {
        "ls",
        "glob",
        "grep",
        "read_file",
        "read_document",
        "write_file",
        "str_replace",
        "present_files",
        "task",
        "ask_clarification",
        "list_uploaded_files",
        "analyze_code_evidence",
        "read_binary_hex",
        "code_interpreter",
        "read_dat",
        "parse_dat",
        "start_zeroing_run",
        "confirm_zeroing_run",
        "check_zeroing_run",
    },
}


def _read_raw_allowed_tools(skill_md: Path) -> list[str] | str | None:
    text = skill_md.read_text(encoding="utf-8")
    parts, error = split_skill_markdown(text)
    assert error is None and parts is not None, f"Invalid frontmatter in {skill_md}: {error}"
    return parts.metadata.get("allowed-tools")


def _raw_allowed_tool_entries(raw: object, skill_md: Path) -> list[str]:
    if isinstance(raw, str):
        items: list[object] = _split_portable_allowed_tools(raw, skill_md)
    elif isinstance(raw, list):
        items = raw
    else:
        raise AssertionError(f"allowed-tools in {skill_md} must be a string or list of strings, got {type(raw).__name__}")

    entries: list[str] = []
    for item in items:
        assert isinstance(item, str), f"allowed-tools entry in {skill_md} must be a string, got {type(item).__name__}"
        entry = item.strip()
        assert entry, f"allowed-tools entry in {skill_md} cannot be empty"
        entries.append(entry)
    return entries


def _make_app_config() -> AppConfig:
    group_names = sorted({group for _, group in ALL_RUNTIME_TOOLS} | {"web"})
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
        tool_groups=[ToolGroupConfig(name=name) for name in group_names],
        tools=[ToolConfig(name=name, group=group, use=f"stub:{name}") for name, group in ALL_RUNTIME_TOOLS],
    )


def _patch_assembly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lead_agent_module, "build_middlewares", lambda config, **kwargs: [])
    monkeypatch.setattr(lead_agent_module, "apply_prompt_template", lambda **kwargs: "system prompt")
    monkeypatch.setattr(lead_agent_module, "create_chat_model", lambda **kwargs: object())
    monkeypatch.setattr(lead_agent_module, "create_agent", lambda **kwargs: kwargs)
    monkeypatch.setattr(lead_agent_module, "build_tracing_callbacks", lambda: [])
    monkeypatch.setattr(tools_module, "is_host_bash_allowed", lambda app_config: True)
    monkeypatch.setattr(
        tools_module,
        "resolve_variable",
        lambda use, base: type("T", (), {"name": use.split(":", 1)[1]})(),
    )
    monkeypatch.setattr(
        tools_module,
        "BUILTIN_TOOLS",
        [type("T", (), {"name": name})() for name in ("present_files", "ask_clarification", "review_skill_package")],
    )
    monkeypatch.setattr(tools_module, "SUBAGENT_TOOLS", [type("T", (), {"name": "task"})()])
    monkeypatch.setattr(tools_module, "is_mcp_task_runtime_available", lambda: False)
    monkeypatch.setattr(tools_module, "is_subagent_batch_runtime_available", lambda: False)


def test_no_bundled_skill_declares_uppercase_aliases_or_invalid_tool_names() -> None:
    uppercase_hits: list[tuple[str, str]] = []
    unknown_hits: list[tuple[str, str]] = []

    for skill_md in sorted(SKILLS_ROOT.glob("*/SKILL.md")):
        raw = _read_raw_allowed_tools(skill_md)
        if raw is None:
            continue
        entries = _raw_allowed_tool_entries(raw, skill_md)
        slug = skill_md.parent.name
        for entry in entries:
            if entry in _PORTABLE_TOOL_ALIASES:
                uppercase_hits.append((slug, entry))
            if entry not in KNOWN_TOOL_NAMES:
                unknown_hits.append((slug, entry))

    assert uppercase_hits == [], f"Bundled skills still declare legacy uppercase aliases: {uppercase_hits}"
    assert unknown_hits == [], f"Bundled skills declare unknown tool names: {unknown_hits}"


def test_repaired_skill_frontmatter_declarations() -> None:
    expected_lowercase = ["read_file", "grep", "glob", "bash", "write_file", "str_replace"]
    for slug in ("wps-gongwen", "wps-proofread"):
        assert _read_raw_allowed_tools(SKILLS_ROOT / slug / "SKILL.md") == expected_lowercase

    summarize_tools = _read_raw_allowed_tools(SKILLS_ROOT / "summarize" / "SKILL.md")
    assert isinstance(summarize_tools, list)
    assert set(expected_lowercase) | {"ls", "read_document", "present_files", "ask_clarification", "list_uploaded_files"} <= set(summarize_tools)

    officecli_tools = _read_raw_allowed_tools(SKILLS_ROOT / "officecli" / "SKILL.md")
    assert isinstance(officecli_tools, list)
    assert "list_dir" not in officecli_tools
    assert {"ls", "write_file", "present_files", "read_document"} <= set(officecli_tools)
    assert len(officecli_tools) == len(set(officecli_tools)), f"Duplicate entries in officecli allowed-tools: {officecli_tools}"

    fault_zeroing_tools = _read_raw_allowed_tools(SKILLS_ROOT / "fault-zeroing" / "SKILL.md")
    assert isinstance(fault_zeroing_tools, list)
    assert {"ls", "str_replace", "list_uploaded_files"} <= set(fault_zeroing_tools)


@pytest.mark.parametrize("agent_name", sorted(AFFECTED_AGENT_REQUIRED_TOOLS))
def test_affected_bundled_agents_assemble_complete_tool_sets_under_frozen_execution(
    agent_name: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_assembly(monkeypatch)
    agent_cfg_raw = yaml.safe_load((AGENTS_ROOT / agent_name / "config.yaml").read_text(encoding="utf-8"))
    bound_skills = []
    for slug in agent_cfg_raw["skills"]:
        canonical = parse_skill_file(SKILLS_ROOT / slug / "SKILL.md", category=SkillCategory.PUBLIC)
        assert canonical is not None, f"Failed to parse bundled skill {slug}"
        bound_skills.append(_frozen_skill_for_assembly(canonical))

    tool_groups = list(agent_cfg_raw["tool_groups"])
    frozen = FrozenAgentInputs(
        agent_name=agent_name,
        config=AgentConfig(name=agent_name, tool_groups=tool_groups),
        soul=f"frozen soul for {agent_name}",
        skills=bound_skills,
        runner_tool_groups=frozenset(tool_groups),
        resource={"resource_id": agent_name, "version": 1, "content_hash": "hash"},
    )

    result = assemble_lead_agent(
        {"configurable": {"subagent_enabled": agent_name == "fault-zeroing"}},
        app_config=_make_app_config(),
        frozen=frozen,
    )
    tool_names = {tool.name for tool in result.graph["tools"]}
    required = AFFECTED_AGENT_REQUIRED_TOOLS[agent_name]

    assert tool_names, f"{agent_name} assembled with zero tools"
    missing = required - tool_names
    assert not missing, f"{agent_name} missing required tools under frozen execution: {sorted(missing)}"
