"""Contract tests pinning deployment template tool-group alignment and workflow validity.

Ensures config.intranet.yaml, config.example.yaml, and deploy/helm/deer-flow/values.yaml
expose every non-exempt tool group declared by bundled agents and workflows, avoid
unexplained empty tool groups, keep data_analyzer accessible outside the opt-in
knowledge group, and ship no legacy v1 or dangling-agent workflow templates.
"""

from __future__ import annotations

import copy
import importlib
import re
from collections.abc import Container, Iterable, Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.agentplatform.rbac_models import UserRole
from app.agentplatform.workflows.v2.file_roots import render_template, workflow_state_path
from app.agentplatform.workflows.v2.parser import parse_workflow_v2_file
from deerflow.config.app_config import AppConfig
from deerflow.tools.tools import get_available_tools

REPO_ROOT = Path(__file__).resolve().parents[3]
INTRANET_CONFIG = REPO_ROOT / "config.intranet.yaml"
EXAMPLE_CONFIG = REPO_ROOT / "config.example.yaml"
HELM_VALUES = REPO_ROOT / "deploy" / "helm" / "deer-flow" / "values.yaml"
BUNDLED_AGENTS_DIR = REPO_ROOT / "resources" / "agents"
SKILLS_ROOT = REPO_ROOT / "resources" / "skills"
ACTIVE_WORKFLOW_DIRS = (REPO_ROOT / "workflows", REPO_ROOT / "resources" / "workflows")

# Offline intranet deployments intentionally disable outbound web tools (Decision 8).
INTRANET_EXEMPT_GROUPS = frozenset({"web"})

ENTERPRISE_TOOL_GROUPS = {
    "document": {"read_document"},
    "fault-zeroing": {"start_zeroing_run", "confirm_zeroing_run", "check_zeroing_run"},
    "code": {"analyze_code_evidence", "read_binary_hex", "code_interpreter", "data_analyzer"},
    "telemetry": {"read_dat", "parse_dat"},
}

# ``/mnt/skills/<slug>/<path>`` as written in workflow YAML. The character
# classes stop at prose punctuation (e.g. a trailing CJK bracket) while still
# matching dots, dashes and underscores in real file names.
_MNT_SKILLS_PATH = re.compile(r"/mnt/skills/([A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*)")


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


def _find_missing_template_groups(
    raw_cfg: dict[str, Any],
    declared_by_agent: Mapping[str, set[str]],
    exempt: Container[str] = frozenset(),
) -> dict[str, set[str]]:
    """Map each bundled agent to its tool groups absent from a template.

    A group counts as present only when the template declares it (via
    ``tool_groups`` or a tool assigned to it); ``exempt`` groups (``web``
    for the offline intranet template) are never required. Only agents
    with at least one missing group are returned, so an aligned template
    yields ``{}``. This single helper backs both the real template checks
    and the synthetic mutation-teeth tests, so the teeth exercise the exact
    check used in gating rather than a parallel copy.
    """
    grouped = _tools_by_group(raw_cfg)
    missing_by_agent: dict[str, set[str]] = {}
    for agent_slug in sorted(declared_by_agent):
        missing = (set(declared_by_agent[agent_slug]) - set(exempt)) - set(grouped)
        if missing:
            missing_by_agent[agent_slug] = missing
    return missing_by_agent


def test_intranet_template_exposes_required_enterprise_groups_and_disables_web() -> None:
    raw = _load_template("intranet")
    grouped = _tools_by_group(raw)

    assert "web" not in grouped
    assert "browser" not in grouped
    for group_name, expected_tools in ENTERPRISE_TOOL_GROUPS.items():
        assert group_name in grouped, f"config.intranet.yaml missing tool group {group_name!r}"
        assert expected_tools <= grouped[group_name], f"config.intranet.yaml group {group_name!r} missing tools: {sorted(expected_tools - grouped[group_name])}"

    missing = _find_missing_template_groups(raw, _declared_groups_by_agent(), INTRANET_EXEMPT_GROUPS)
    assert missing == {}, f"config.intranet.yaml missing tool groups for bundled agents: {missing}"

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

    missing = _find_missing_template_groups(raw, _declared_groups_by_agent())
    assert missing == {}, f"{template_name} template missing tool groups for bundled agents: {missing}"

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


_TEMPLATE_REF = re.compile(r"{{\s*((?:\$\.)?(?:inputs|state|state_files|outputs)(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\s*}}")


def _active_workflow_files() -> list[Path]:
    return sorted(path for directory in ACTIVE_WORKFLOW_DIRS for path in directory.glob("*.yaml"))


def _iter_strings(value: Any) -> Any:
    if isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_strings(item)
    elif isinstance(value, str):
        yield value


def _node_template_values(node: Any) -> list[Any]:
    """Every value a node's runtime renders through ``render_template``."""
    values: list[Any] = []
    if node.action is not None:
        values.append(node.action.params)
        if node.action.file_access is not None:
            values.append(node.action.file_access.model_dump())
    values.extend(precondition.file for precondition in node.preconditions)
    values.extend([schema.file, schema.schema_file] for schema in node.schemas)
    return values


def _template_paths(value: Any) -> set[str]:
    return {match.removeprefix("$.") for text in _iter_strings(value) for match in _TEMPLATE_REF.findall(text)}


def _writers_by_state_key(workflow: Any) -> dict[str, set[str]]:
    """State keys actually written at runtime, mapped to writing action nodes.

    Only action nodes may declare ``writes`` (schema rejects it elsewhere)
    and the compiler applies exactly one ``$.state.<key>`` write per action
    node; interrupt/control nodes write no state, so a declared-but-never-
    written key (e.g. one an interrupt node was imagined to populate) is
    never populated.
    """
    writers: dict[str, set[str]] = {}
    for node in workflow.nodes:
        if node.type != "action":
            continue
        for write in node.writes:
            parts = write.split(".")
            if len(parts) == 3 and parts[:2] == ["$", "state"]:
                writers.setdefault(parts[2], set()).add(node.id)
    return writers


def _upstream_node_ids(workflow: Any, target_id: str) -> set[str]:
    """Node ids that can run before ``target_id`` along the edge graph."""
    incoming: dict[str, set[str]] = {}
    for edge in workflow.edges:
        incoming.setdefault(edge.to, set()).add(edge.from_)
    upstream: set[str] = set()
    pending = list(incoming.get(target_id, ()))
    while pending:
        current = pending.pop()
        if current == target_id or current in upstream:
            continue
        upstream.add(current)
        pending.extend(incoming.get(current, ()))
    return upstream


def test_workflow_state_template_refs_are_written_by_upstream_action_nodes() -> None:
    # render_template() returns early on the first placeholder whose lookup
    # returns None, leaving every later placeholder in the string unrendered.
    # A {{state.*}} / {{state_files.*}} reference is therefore only safe when
    # an upstream action node writes that key; declaring it under ``state:``
    # (or an interrupt node) does not populate it at runtime.
    for workflow_path in _active_workflow_files():
        workflow = parse_workflow_v2_file(workflow_path)
        writers = _writers_by_state_key(workflow)
        for node in workflow.nodes:
            upstream = _upstream_node_ids(workflow, node.id)
            for value in _node_template_values(node):
                for path in _template_paths(value):
                    root, key = path.split(".")[:2]
                    if root not in {"state", "state_files"}:
                        continue
                    assert writers.get(key, set()) & upstream, f"{workflow_path.relative_to(REPO_ROOT)} node {node.id!r} references {{{{{path}}}}} but no upstream action node writes $.state.{key} (writers: {sorted(writers.get(key, ()))})"


def test_workflow_interrupt_roles_exist_in_user_role() -> None:
    # Resume authorization compares the caller's UserRole value against the
    # interrupt node's declared roles (super_admin bypass aside), so a role
    # that does not exist in UserRole rejects every non-super_admin resume.
    valid_roles = {role.value for role in UserRole}
    for workflow_path in _active_workflow_files():
        workflow = parse_workflow_v2_file(workflow_path)
        for node in workflow.nodes:
            if node.type != "interrupt":
                continue
            invalid = sorted(set(node.roles) - valid_roles)
            assert not invalid, f"{workflow_path.relative_to(REPO_ROOT)} interrupt node {node.id!r} declares roles that do not exist in UserRole: {invalid} (valid: {sorted(valid_roles)})"


def test_workflow_action_templates_render_fully_with_written_state() -> None:
    # Simulate a runtime that has populated only what upstream action nodes
    # write (plus the run's inputs) and render every templated surface with
    # the production render_template(). No placeholder may survive: an
    # unwritten state reference aborts rendering and leaves later
    # {{inputs.*}} placeholders (e.g. a write path) literal.
    for workflow_path in _active_workflow_files():
        workflow = parse_workflow_v2_file(workflow_path)
        writers = _writers_by_state_key(workflow)
        inputs = {key: (spec.default if spec.default is not None else "sample") for key, spec in workflow.inputs.items()}
        written_state = {key: {"sentinel": key} for key in writers}
        render_state: dict[str, Any] = {
            "inputs": inputs,
            "state": written_state,
            "state_files": {key: workflow_state_path(key, structured=True) for key in written_state},
            "outputs": {},
        }
        for node in workflow.nodes:
            for value in _node_template_values(node):
                rendered = render_template(value, render_state)
                for text in _iter_strings(rendered):
                    assert "{{" not in text and "}}" not in text, f"{workflow_path.relative_to(REPO_ROOT)} node {node.id!r} leaves an unrendered placeholder after rendering with written state only: {text!r}"


def _mentioned_known_tools(text: str, known_tools: Iterable[str]) -> set[str]:
    """Known tool names mentioned in ``text`` as whole words.

    Word boundaries keep e.g. ``ls`` from matching inside other words and
    ``read_file`` from matching a longer identifier.
    """
    return {tool for tool in known_tools if re.search(rf"\b{re.escape(tool)}\b", text)}


def test_workflow_skill_paths_schema_files_and_validators_resolve() -> None:
    # A ``/mnt/skills/<slug>/...`` reference only works at runtime when the
    # bundled skill ships that path, and a ``result_contract.validator`` only
    # gates a run when it imports to a callable. parse_workflow_v2_file
    # already checks the validator, but the skill paths (prompts, file
    # access roots and schema gates) need this filesystem closure.
    for workflow_path in _active_workflow_files():
        workflow = parse_workflow_v2_file(workflow_path)
        relative_paths: set[str] = set()
        for text in _iter_strings(workflow.model_dump()):
            relative_paths.update(_MNT_SKILLS_PATH.findall(text))
        # Schema gates explicitly: a schema_file under /mnt/skills/ must
        # resolve even if a future prompt scan stops covering node.schemas.
        for node in workflow.nodes:
            for schema in node.schemas:
                if schema.schema_file.startswith("/mnt/skills/"):
                    relative_paths.add(schema.schema_file.removeprefix("/mnt/skills/"))
        for relative_path in sorted(relative_paths):
            assert (SKILLS_ROOT / relative_path).exists(), f"{workflow_path.relative_to(REPO_ROOT)} references missing skill path /mnt/skills/{relative_path}"
        if workflow.result_contract is not None:
            validator = workflow.result_contract.validator
            module_name, separator, attr = validator.partition(":")
            assert separator and module_name and attr, f"{workflow_path.relative_to(REPO_ROOT)} declares malformed result_contract.validator {validator!r} (expected 'module:attr')"
            module = importlib.import_module(module_name)
            assert callable(getattr(module, attr, None)), f"{workflow_path.relative_to(REPO_ROOT)} result_contract.validator {validator!r} is not callable"


def test_workflow_agent_prompts_only_reference_tools_in_declared_groups() -> None:
    # Prompts are instructions, not declarations: a prompt that tells the
    # agent to use a tool outside its declared tool_groups (and therefore
    # outside every deployment template) can never succeed. The vocabulary
    # is the full tool set of config.example.yaml, matched on word
    # boundaries; intranet's exempt ``web`` group is not required there.
    raw_example = _load_template("example")
    tool_group = {tool["name"]: tool["group"] for tool in raw_example.get("tools") or [] if isinstance(tool, dict) and tool.get("name") and tool.get("group")}
    declared = _declared_groups_by_agent()
    templates = {name: _tools_by_group(_load_template(name)) for name in ("example", "intranet")}
    for workflow_path in _active_workflow_files():
        workflow = parse_workflow_v2_file(workflow_path)
        for node in workflow.nodes:
            if node.type != "action" or node.action is None or node.action.kind != "agent":
                continue
            agent_slug = node.action.name
            assert agent_slug in declared, f"{workflow_path.relative_to(REPO_ROOT)} node {node.id!r} references undeclared agent {agent_slug!r}"
            mentioned: set[str] = set()
            for text in _iter_strings(node.action.params):
                mentioned.update(_mentioned_known_tools(text, tool_group))
            if not mentioned:
                continue
            for template_name, grouped in templates.items():
                exempt = INTRANET_EXEMPT_GROUPS if template_name == "intranet" else frozenset()
                exempt_tools = {name for name, group in tool_group.items() if group in exempt}
                available = set().union(*(grouped.get(group, set()) for group in declared[agent_slug])) if declared[agent_slug] else set()
                missing = mentioned - available - exempt_tools
                assert not missing, (
                    f"{workflow_path.relative_to(REPO_ROOT)} node {node.id!r} prompt for agent {agent_slug!r} mentions tools outside its declared tool groups in {template_name} template: {sorted(missing)} (mentioned: {sorted(mentioned)})"
                )


def _drop_tool_group(raw_cfg: dict[str, Any], group_name: str) -> dict[str, Any]:
    """In-memory copy of a template with one tool group removed entirely.

    Both the ``tool_groups`` declaration and every tool assigned to the
    group are dropped; removing only one would leave ``_tools_by_group``
    resurrecting the group from the other side.
    """
    dropped = copy.deepcopy(raw_cfg)
    dropped["tool_groups"] = [group for group in dropped.get("tool_groups") or [] if not (isinstance(group, dict) and group.get("name") == group_name)]
    dropped["tools"] = [tool for tool in dropped.get("tools") or [] if not (isinstance(tool, dict) and tool.get("group") == group_name)]
    return dropped


@pytest.mark.parametrize("template_name", ["intranet", "example"])
@pytest.mark.parametrize("group_name", ["fault-zeroing", "code"])
def test_missing_template_group_helper_flags_deleted_required_group(template_name: str, group_name: str) -> None:
    raw = _load_template(template_name)
    declared = _declared_groups_by_agent()
    exempt = INTRANET_EXEMPT_GROUPS if template_name == "intranet" else frozenset()
    # Control: the shipped template is aligned, so the helper is quiet.
    assert _find_missing_template_groups(raw, declared, exempt) == {}
    assert group_name not in exempt
    assert any(group_name in required for required in declared.values()), f"group {group_name!r} is not required by any bundled agent"
    missing = _find_missing_template_groups(_drop_tool_group(raw, group_name), declared, exempt)
    assert missing, f"helper silently accepted {template_name} template without required tool group {group_name!r}"
    assert any(group_name in absent for absent in missing.values()), f"helper did not report deleted group {group_name!r} in {missing}"
    assert group_name in missing.get("fault-zeroing", set()), f"helper did not report {group_name!r} missing for fault-zeroing agent: {missing}"
