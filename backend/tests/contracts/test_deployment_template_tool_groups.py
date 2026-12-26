"""Contract tests pinning deployment template tool-group alignment and workflow validity.

Ensures config.intranet.yaml, config.example.yaml, and deploy/helm/deer-flow/values.yaml
expose every non-exempt tool group declared by bundled agents and workflows, avoid
unexplained empty tool groups, keep data_analyzer accessible outside the opt-in
knowledge group, and ship no legacy v1 or dangling-agent workflow templates.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from app.agentplatform.workflows.v2.parser import parse_workflow_v2_file
from deerflow.config.app_config import AppConfig
from deerflow.tools.tools import get_available_tools

REPO_ROOT = Path(__file__).resolve().parents[3]
INTRANET_CONFIG = REPO_ROOT / "config.intranet.yaml"
EXAMPLE_CONFIG = REPO_ROOT / "config.example.yaml"
HELM_VALUES = REPO_ROOT / "deploy" / "helm" / "deer-flow" / "values.yaml"
BUNDLED_AGENTS_DIR = REPO_ROOT / "resources" / "agents"
ACTIVE_WORKFLOW_DIRS = (REPO_ROOT / "workflows", REPO_ROOT / "resources" / "workflows")

# Offline intranet deployments intentionally disable outbound web tools (Decision 8).
INTRANET_EXEMPT_GROUPS = frozenset({"web"})

ENTERPRISE_TOOL_GROUPS = {
    "document": {"read_document"},
    "fault-zeroing": {"start_zeroing_run", "confirm_zeroing_run", "check_zeroing_run"},
    "code": {"analyze_code_evidence", "read_binary_hex", "code_interpreter", "data_analyzer"},
    "telemetry": {"read_dat", "parse_dat"},
}


def _load_template(name: str) -> dict[str, Any]:
    if name == "intranet":
        return yaml.safe_load(INTRANET_CONFIG.read_text(encoding="utf-8"))
    if name == "example":
        return yaml.safe_load(EXAMPLE_CONFIG.read_text(encoding="utf-8"))
    if name == "helm":
        values = yaml.safe_load(HELM_VALUES.read_text(encoding="utf-8"))
        return yaml.safe_load(values["config"])
    raise ValueError(f"unknown template {name!r}")


def _bundled_agent_slugs() -> set[str]:
    return {path.parent.name for path in BUNDLED_AGENTS_DIR.glob("*/config.yaml")}


def _declared_groups_by_agent() -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    for path in sorted(BUNDLED_AGENTS_DIR.glob("*/config.yaml")):
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        result[path.parent.name] = set(config.get("tool_groups") or [])
    return result


def _tools_by_group(raw_config: dict[str, Any]) -> dict[str, set[str]]:
    grouped: dict[str, set[str]] = {group["name"]: set() for group in (raw_config.get("tool_groups") or []) if isinstance(group, dict) and group.get("name")}
    for tool in raw_config.get("tools") or []:
        if isinstance(tool, dict) and tool.get("group") and tool.get("name"):
            grouped.setdefault(tool["group"], set()).add(tool["name"])
    return grouped


def test_intranet_template_exposes_required_enterprise_groups_and_disables_web() -> None:
    raw = _load_template("intranet")
    grouped = _tools_by_group(raw)

    assert "web" not in grouped
    assert "browser" not in grouped
    for group_name, expected_tools in ENTERPRISE_TOOL_GROUPS.items():
        assert group_name in grouped, f"config.intranet.yaml missing tool group {group_name!r}"
        assert expected_tools <= grouped[group_name], f"config.intranet.yaml group {group_name!r} missing tools: {sorted(expected_tools - grouped[group_name])}"

    for agent_slug, required_groups in _declared_groups_by_agent().items():
        missing = (required_groups - INTRANET_EXEMPT_GROUPS) - set(grouped)
        assert not missing, f"config.intranet.yaml missing tool groups for bundled agent {agent_slug!r}: {sorted(missing)}"

    app_config = AppConfig.model_validate(raw)
    loaded_names = {tool.name for tool in get_available_tools(include_mcp=False, app_config=app_config)}
    assert set().union(*ENTERPRISE_TOOL_GROUPS.values()) <= loaded_names
    assert not ({"web_search", "web_fetch", "image_search"} & loaded_names)


@pytest.mark.parametrize("template_name", ["example", "helm"])
def test_example_and_helm_templates_cover_all_bundled_agent_tool_groups(template_name: str) -> None:
    raw = _load_template(template_name)
    grouped = _tools_by_group(raw)

    for group_name, expected_tools in ENTERPRISE_TOOL_GROUPS.items():
        assert group_name in grouped, f"{template_name} template missing tool group {group_name!r}"
        assert expected_tools <= grouped[group_name], f"{template_name} template group {group_name!r} missing tools: {sorted(expected_tools - grouped[group_name])}"

    for agent_slug, required_groups in _declared_groups_by_agent().items():
        missing = required_groups - set(grouped)
        assert not missing, f"{template_name} template missing tool groups for bundled agent {agent_slug!r}: {sorted(missing)}"

    app_config = AppConfig.model_validate(raw)
    loaded_names = {tool.name for tool in get_available_tools(include_mcp=False, app_config=app_config)}
    assert set().union(*ENTERPRISE_TOOL_GROUPS.values()) <= loaded_names


@pytest.mark.parametrize("template_name", ["intranet", "example", "helm"])
def test_data_analyzer_lives_in_code_group_and_loads_without_knowledge_base(template_name: str) -> None:
    raw = _load_template(template_name)
    app_config = AppConfig.model_validate(raw)
    assert app_config.knowledge_base.enabled is False

    matching = [tool for tool in app_config.tools if tool.name == "data_analyzer"]
    assert len(matching) == 1, f"{template_name} template must declare data_analyzer exactly once"
    assert matching[0].group == "code", f"{template_name} template places data_analyzer in {matching[0].group!r}, expected 'code'"

    loaded = get_available_tools(groups=["code"], include_mcp=False, app_config=app_config)
    assert "data_analyzer" in {tool.name for tool in loaded}


@pytest.mark.parametrize("template_name", ["intranet", "example", "helm"])
def test_templates_ship_no_empty_or_undeclared_tool_groups(template_name: str) -> None:
    raw = _load_template(template_name)
    declared = {group["name"] for group in (raw.get("tool_groups") or []) if isinstance(group, dict) and group.get("name")}
    grouped = _tools_by_group(raw)

    empty_groups = sorted(name for name in declared if not grouped.get(name))
    assert not empty_groups, f"{template_name} template declares empty tool groups: {empty_groups}"

    undeclared_groups = sorted(set(grouped) - declared)
    assert not undeclared_groups, f"{template_name} template assigns tools to undeclared groups: {undeclared_groups}"


def test_all_active_workflow_templates_are_valid_v2_with_existing_agents() -> None:
    agent_slugs = _bundled_agent_slugs()
    workflow_files = sorted(path for directory in ACTIVE_WORKFLOW_DIRS for path in directory.glob("*.yaml"))
    assert workflow_files, "expected active workflow YAML files"

    for workflow_path in workflow_files:
        workflow = parse_workflow_v2_file(workflow_path)
        for node in workflow.nodes:
            if node.type == "action" and node.action is not None and node.action.kind == "agent":
                assert node.action.name in agent_slugs, f"{workflow_path.relative_to(REPO_ROOT)} node {node.id!r} references nonexistent agent {node.action.name!r}"
