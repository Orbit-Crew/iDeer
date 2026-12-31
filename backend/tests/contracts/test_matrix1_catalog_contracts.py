"""Matrix 1 catalog contracts (Issue #263, Slice 2).

Dynamic, filesystem-driven checks only: no hard-coded skill / MCP counts and
no database seeding. The helpers below are the single implementation used by
both the real catalog scans and the synthetic mutation-teeth tests, so the
teeth exercise exactly the gate that ships.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import yaml

from app.agentplatform.resources.bundled import load_bundled_manifest
from deerflow.config.app_config import AppConfig
from deerflow.config.extensions_config import ExtensionsConfig
from deerflow.mcp.client import build_servers_config
from deerflow.skills.frontmatter import split_skill_markdown
from deerflow.skills.storage.skill_storage import apply_offline_skill_policy
from deerflow.skills.types import Skill, SkillCategory

REPO_ROOT = Path(__file__).resolve().parents[3]
SKILLS_ROOT = REPO_ROOT / "resources" / "skills"
SCRIPT_SUFFIXES = {".py", ".sh", ".js", ".mjs"}


def _parse_bundled_skills_txt() -> list[str]:
    entries: list[str] = []
    for line in (REPO_ROOT / "bundled-skills.txt").read_text(encoding="utf-8").splitlines():
        slug = line.split("#", 1)[0].strip()
        if slug:
            entries.append(slug)
    return entries


def _bundled_skill_slugs() -> set[str]:
    manifest = load_bundled_manifest(REPO_ROOT / "bundled-resources.json")
    return {resource.slug for resource in manifest.resources if resource.type == "skill"}


def _runtime_skill_slugs() -> set[str]:
    return {path.parent.name for path in SKILLS_ROOT.glob("*/SKILL.md")}


def _frontmatter_metadata(skill_md: Path) -> dict:
    parts, error = split_skill_markdown(skill_md.read_text(encoding="utf-8"))
    assert error is None and parts is not None, f"Invalid frontmatter in {skill_md}: {error}"
    return parts.metadata


def _constant_string(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(part.value for part in node.values if isinstance(part, ast.Constant) and isinstance(part.value, str))
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _constant_string(node.left), _constant_string(node.right)
        return f"{left}{right}" if left is not None and right is not None else None
    return None


def _command_tokens(call: ast.Call) -> list[str]:
    if not call.args:
        return []
    first = call.args[0]
    if isinstance(first, (ast.List, ast.Tuple)):
        tokens = [_constant_string(elt) for elt in first.elts]
        return [token for token in tokens if token is not None]
    text = _constant_string(first)
    return text.split() if text is not None else []


def _is_pip_command(tokens: list[str]) -> bool:
    if not tokens:
        return False
    if Path(tokens[0]).name in {"pip", "pip3"}:
        return True
    return any(tokens[i] == "-m" and i + 1 < len(tokens) and Path(tokens[i + 1]).name in {"pip", "pip3"} for i in range(len(tokens)))


def _dotted_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _dotted_name(node.value)
        return f"{parent}.{node.attr}" if parent else None
    return None


def _python_violations(code: str) -> list[str]:
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [f"unparseable Python: {exc}"]
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in {"requests", "httpx"} or alias.name == "urllib.request" or alias.name.startswith("urllib.request."):
                    violations.append(f"line {node.lineno}: import of egress module {alias.name!r}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[0] in {"requests", "httpx"} or node.module == "urllib.request" or node.module.startswith("urllib.request."):
                violations.append(f"line {node.lineno}: import of egress module {node.module!r}")
            elif node.module == "socket" and any(alias.name == "create_connection" for alias in node.names):
                violations.append(f"line {node.lineno}: import of socket.create_connection")
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "subprocess" and _is_pip_command(_command_tokens(node)):
                violations.append(f"line {node.lineno}: subprocess call executing pip")
            elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and func.value.id == "os" and func.attr in {"system", "popen"} and _is_pip_command(_command_tokens(node)):
                violations.append(f"line {node.lineno}: os.{func.attr} executing pip")
            dotted = _dotted_name(func)
            if dotted and (dotted.startswith(("requests.", "httpx.")) or dotted.startswith("urllib.request.") or dotted == "socket.create_connection"):
                violations.append(f"line {node.lineno}: outbound network call {dotted}()")
            elif isinstance(func, ast.Name) and func.id == "urlopen":
                violations.append(f"line {node.lineno}: outbound network call urlopen()")
    return violations


_JS_EGRESS_PATTERNS = (
    re.compile(r"\b(?:requests|httpx)\s*\.[A-Za-z_]\w*\s*\("),
    re.compile(r"\burllib\.request\b"),
    re.compile(r"\burlopen\s*\("),
    re.compile(r"\bsocket\.create_connection\s*\("),
    re.compile(r"\bfetch\s*\("),
    re.compile(r"\bXMLHttpRequest\b"),
    re.compile(r"\baxios\s*\.[A-Za-z_]\w*\s*\("),
)


def _find_offline_violations(code: str, suffix: str) -> list[str]:
    """Return runtime ``pip`` / egress violations in *code* for *suffix*.

    Python is checked through the AST, so ``pip install`` text in comments or
    error-message strings is not mistaken for an executed install; shell and
    script files are checked line-by-line, ignoring shell comment lines.
    """
    if not suffix.startswith("."):
        suffix = f".{suffix}"
    if suffix == ".py":
        return _python_violations(code)
    if suffix == ".sh":
        executable = "\n".join(line for line in code.splitlines() if not line.lstrip().startswith("#"))
        return [f"executable {match.group(0)} command in shell script" for match in re.finditer(r"\b(?:curl|wget)\b", executable)]
    if suffix in {".js", ".mjs"}:
        return [f"outbound network call matching {pattern.pattern!r}" for pattern in _JS_EGRESS_PATTERNS if pattern.search(code)]
    return []


def _find_enabled_mcp_servers(cfg: ExtensionsConfig) -> list[str]:
    """Return names of MCP servers whose ``enabled`` flag is truthy."""
    return [name for name, server in cfg.mcp_servers.items() if server.enabled]


def _load_extensions_config() -> ExtensionsConfig:
    raw = json.loads((REPO_ROOT / "extensions_config.example.json").read_text(encoding="utf-8"))
    return ExtensionsConfig.model_validate(raw)


def test_bundled_skill_manifests_agree_dynamically() -> None:
    entries = _parse_bundled_skills_txt()
    assert entries, "bundled-skills.txt declares no skills"
    assert len(entries) == len(set(entries)), f"bundled-skills.txt repeats slugs: {[slug for slug in entries if entries.count(slug) > 1]}"

    manifest_slugs = _bundled_skill_slugs()
    assert set(entries) == manifest_slugs, "bundled-skills.txt and bundled-resources.json skill sets differ"
    assert manifest_slugs <= _runtime_skill_slugs(), "bundled skills must all exist under resources/skills/*/SKILL.md"


def test_all_bundled_skills_ship_no_runtime_pip_or_egress() -> None:
    script_files = sorted(path for slug in _bundled_skill_slugs() for path in (SKILLS_ROOT / slug).rglob("*") if path.is_file() and path.suffix in SCRIPT_SUFFIXES)
    assert script_files, "no bundled skill scripts discovered"

    violations: list[str] = []
    for path in script_files:
        for violation in _find_offline_violations(path.read_text(encoding="utf-8", errors="ignore"), path.suffix):
            violations.append(f"{path.relative_to(REPO_ROOT)}: {violation}")
    assert violations == [], "bundled skills must not install at runtime or reach the network: " + "; ".join(violations)


def test_offline_policy_hides_every_internet_skill_and_keeps_every_bundled_skill() -> None:
    skills: list[Skill] = []
    requires_internet: set[str] = set()
    for skill_md in sorted(SKILLS_ROOT.glob("*/SKILL.md")):
        slug = skill_md.parent.name
        metadata = _frontmatter_metadata(skill_md)
        if metadata.get("requires-internet") is True:
            requires_internet.add(slug)
        license_value = metadata.get("license")
        skills.append(
            Skill(
                name=str(metadata.get("name") or slug),
                description=str(metadata.get("description") or ""),
                license=license_value if isinstance(license_value, str) else None,
                skill_dir=skill_md.parent,
                skill_file=skill_md,
                relative_path=Path(slug),
                category=SkillCategory.PUBLIC,
                enabled=True,
            )
        )

    assert requires_internet, "expected at least one requires-internet skill in the runtime catalog"
    assert apply_offline_skill_policy(skills, offline=False) == skills

    kept_slugs = {Path(skill.skill_file).parent.name for skill in apply_offline_skill_policy(skills, offline=True)}
    assert kept_slugs == _runtime_skill_slugs() - requires_internet, "offline policy must drop exactly the requires-internet skills"
    assert requires_internet.isdisjoint(kept_slugs), f"internet-only skills leaked offline: {sorted(requires_internet & kept_slugs)}"
    assert _bundled_skill_slugs() <= kept_slugs, "every bundled skill must remain available offline"


def test_mcp_template_is_nonempty_all_disabled_and_builds_no_servers() -> None:
    cfg = _load_extensions_config()
    assert cfg.mcp_servers, "extensions_config.example.json declares no MCP server templates"
    assert _find_enabled_mcp_servers(cfg) == [], "every MCP template must ship disabled"
    assert build_servers_config(cfg) == {}, "disabled MCP templates must build no servers"
    for name, server in cfg.mcp_servers.items():
        assert server.enabled is False, f"MCP template {name!r} must ship disabled"
        transport = server.type or "stdio"
        if transport == "stdio":
            assert server.command, f"stdio MCP template {name!r} must declare a command"
        elif transport in {"http", "sse"}:
            assert server.url, f"{transport} MCP template {name!r} must declare a url"
        else:
            raise AssertionError(f"MCP template {name!r} declares unknown transport {transport!r}")


def test_intranet_tool_freq_overrides_reference_declared_tools() -> None:
    raw = yaml.safe_load((REPO_ROOT / "config.intranet.yaml").read_text(encoding="utf-8"))
    app_config = AppConfig.model_validate(raw)  # validates loop_detection / ToolFreqOverride bounds

    overrides = app_config.loop_detection.tool_freq_overrides
    assert overrides, "config.intranet.yaml declares no tool_freq_overrides"
    declared_tools = {tool.name for tool in app_config.tools}
    assert declared_tools, "config.intranet.yaml declares no tools"
    unknown = sorted(set(overrides) - declared_tools)
    assert not unknown, f"tool_freq_overrides keys not declared as intranet tools: {unknown}"
    for tool, override in overrides.items():
        assert override.warn <= override.hard_limit, f"tool_freq_overrides[{tool!r}] warn exceeds hard_limit"


def test_offline_violation_helper_flags_subprocess_pip_install() -> None:
    assert _find_offline_violations('import subprocess\nsubprocess.run(["pip", "install", "foo"])\n', ".py")
    assert _find_offline_violations('import subprocess\nsubprocess.run(["python", "-m", "pip", "install", "foo"])\n', ".py")
    assert _find_offline_violations('import os\nos.system("pip install foo")\n', ".py")


def test_offline_violation_helper_ignores_pip_install_in_comments_and_messages() -> None:
    code = '# pip install --no-index is only guidance for the operator\nimport subprocess\nsubprocess.run(["soffice", "--headless"])\nprint("If the dependency is missing, run: pip install --no-index foo")\n'
    assert _find_offline_violations(code, ".py") == []


def test_offline_violation_helper_flags_egress_calls() -> None:
    assert _find_offline_violations("import requests\nrequests.get('https://example.invalid')\n", ".py")
    assert _find_offline_violations("import urllib.request\nurllib.request.urlopen('https://example.invalid')\n", ".py")
    assert _find_offline_violations("import httpx\nhttpx.get('https://example.invalid')\n", ".py")
    assert _find_offline_violations("import socket\nsocket.create_connection(('example.invalid', 443))\n", ".py")
    assert _find_offline_violations("#!/bin/sh\ncurl -fsSL https://example.invalid\n", ".sh")
    assert _find_offline_violations("await fetch('https://example.invalid')\n", ".js")


def test_enabled_mcp_helper_flags_an_enabled_server() -> None:
    cfg = _load_extensions_config()
    assert _find_enabled_mcp_servers(cfg) == []

    mutated = cfg.model_copy(deep=True)
    first_name = next(iter(mutated.mcp_servers))
    mutated.mcp_servers[first_name].enabled = True
    assert _find_enabled_mcp_servers(mutated) == [first_name]
    assert cfg.mcp_servers[first_name].enabled is False, "mutation must not leak into the real template config"
