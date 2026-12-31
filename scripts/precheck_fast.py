#!/usr/bin/env python3
"""Fast local static precheck (<5s, stdlib + PyYAML, zero network).

Subchecks (each returns a list of finding strings; empty means pass):
  1. Workflow YAML: interrupt ``roles`` must be valid ``UserRole`` values and
     every referenced state variable must be declared in ``state:``.
  2. ``scripts/*.sh`` tracked at mode ``100644`` with a shebang must be
     executable (``_*.sh`` library helpers are exempt).
  3. ``docs/governance/document-policy.json`` count self-consistency.
  4. ``frontend/src/core/i18n/locales/en-US.ts`` must contain no CJK chars;
     banned external links across ``frontend/src/`` (excluding ``content/``)
     are always enforced.
   5. Nginx / Helm nginx topology invariants and no ``:latest`` image fallback
      in ``docker/docker-compose.intranet.yaml`` (always enforced).

Exit codes: 0 clean, 1 findings, 2 operational error.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

VALID_ROLES = frozenset({"viewer", "user", "department_admin", "super_admin"})
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
BANNED_LINK_MARKERS = ("vercel.app", "deerflow.tech", "ideer.tech", "github.com/bytedance/deer-flow")
LATEST_FALLBACK_RE = re.compile(r":-[^}]*:latest\s*\}|:\s*[^#\s]*:latest\b")
STATE_REF_RES = (
    re.compile(r"\{\{\s*state\.([A-Za-z_][\w]*)\s*\}\}"),
    re.compile(r"\$\.state\.([A-Za-z_][\w]*)"),
)
CLIENT_MAX_BODY_RE = re.compile(r"client_max_body_size\s+([^;\s]+)\s*;")
FORWARDED_PROTO = "X-Forwarded-Proto $forwarded_proto"

NGINX_FILES = (
    "docker/nginx/nginx.conf",
    "deploy/helm/deer-flow/templates/configmap-nginx.yaml",
)
# Tracked at 100644 with a shebang on purpose: always invoked via ``bash``
# (Makefile ``RUN_SHELL_SCRIPT``), never executed directly, so the exec-bit
# check must not flag it.
NON_EXEC_ALLOWLIST = frozenset({"scripts/test-config-version.sh"})


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def check_workflow_rbac(root: Path) -> list[str]:
    """Validate interrupt roles and state references in ``workflows/*.yaml``."""
    workflows_dir = root / "workflows"
    if not workflows_dir.is_dir():
        return []
    try:
        import yaml
    except ImportError:  # pragma: no cover - PyYAML is a declared dependency
        return ["workflows: PyYAML is not available"]

    findings: list[str] = []
    for path in sorted(workflows_dir.glob("*.yaml")) + sorted(workflows_dir.glob("*.yml")):
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            findings.append(f"{path.relative_to(root)}: invalid YAML: {exc}")
            continue
        if not isinstance(doc, dict):
            continue
        declared = set(doc.get("state") or {}) if isinstance(doc.get("state"), dict) else set()
        for node in doc.get("nodes") or []:
            if not isinstance(node, dict) or node.get("type") != "interrupt":
                continue
            for role in node.get("roles") or []:
                if role not in VALID_ROLES:
                    findings.append(
                        f"{path.relative_to(root)}: interrupt node {node.get('id')!r} "
                        f"has invalid role {role!r}; valid roles: {sorted(VALID_ROLES)}"
                    )
        text = path.read_text(encoding="utf-8")
        for pattern in STATE_REF_RES:
            for ref in pattern.findall(text):
                if ref not in declared:
                    findings.append(
                        f"{path.relative_to(root)}: references undeclared state variable {ref!r}"
                    )
    return findings


def _git_script_modes(root: Path) -> list[tuple[str, str]]:
    result = subprocess.run(
        ["git", "ls-files", "-s", "scripts/*.sh"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    if result.returncode != 0:
        return []
    entries: list[tuple[str, str]] = []
    for line in result.stdout.splitlines():
        parts = line.split("\t", 1)
        if len(parts) != 2:
            continue
        mode = parts[0].split()[0] if parts[0].split() else ""
        entries.append((mode, parts[1]))
    return entries


def check_script_exec(
    root: Path,
    *,
    entries: Iterable[tuple[str, str]] | None = None,
    allow_non_exec: bool = False,
) -> list[str]:
    """Flag tracked ``100644`` shell scripts that carry a shebang."""
    if allow_non_exec:
        return []
    if entries is None:
        entries = _git_script_modes(root)
    findings: list[str] = []
    for mode, rel in entries:
        name = Path(rel).name
        if mode != "100644" or name.startswith("_") or rel in NON_EXEC_ALLOWLIST:
            continue
        text = _read(root / rel)
        if text is not None and text.startswith("#!"):
            findings.append(
                f"{rel}: tracked at mode 100644 but starts with a shebang; "
                "make it executable (git update-index --chmod=+x) or pass --allow-non-exec"
            )
    return findings


def check_document_policy(root: Path) -> list[str]:
    path = root / "docs" / "governance" / "document-policy.json"
    text = _read(path)
    if text is None:
        return [f"{path.relative_to(root)}: missing or unreadable"]
    try:
        policy = json.loads(text)
    except json.JSONDecodeError as exc:
        return [f"{path.relative_to(root)}: invalid JSON: {exc}"]
    findings: list[str] = []

    def _check_count(section: str, key: str) -> None:
        data = policy.get(section)
        if not isinstance(data, dict) or "count" not in data:
            findings.append(f"document-policy: {section} missing or has no count")
            return
        items = data.get(key) or []
        if data["count"] != len(items):
            findings.append(
                f"document-policy: {section}.count={data['count']} != len({key})={len(items)}"
            )

    _check_count("inventory", "files")
    _check_count("supplements", "files")
    _check_count("protected_files", "files" if "files" in (policy.get("protected_files") or {}) else "fingerprints")

    exclusions = policy.get("exclusions") or {}
    categories = exclusions.get("categories") or []
    total = sum(c.get("count", 0) for c in categories if isinstance(c, dict))
    if exclusions.get("excluded_count") != total:
        findings.append(
            f"document-policy: exclusions.excluded_count={exclusions.get('excluded_count')} "
            f"!= sum(categories[*].count)={total}"
        )
    return findings


def check_en_us(root: Path) -> list[str]:
    path = root / "frontend" / "src" / "core" / "i18n" / "locales" / "en-US.ts"
    text = _read(path)
    if text is None:
        return [f"{path.relative_to(root)}: missing or unreadable"]
    match = CJK_RE.search(text)
    if match:
        return [f"{path.relative_to(root)}: contains CJK character {match.group()!r} (en-US copy must be English only)"]
    return []


def check_external_links(root: Path) -> list[str]:
    src = root / "frontend" / "src"
    if not src.is_dir():
        return []
    findings: list[str] = []
    for path in sorted(src.rglob("*")):
        if not path.is_file() or path.suffix not in {".ts", ".tsx", ".js", ".jsx", ".md", ".mdx"}:
            continue
        if "content" in path.relative_to(src).parts:
            continue
        text = _read(path)
        if text is None:
            continue
        for marker in BANNED_LINK_MARKERS:
            if marker in text:
                findings.append(f"{path.relative_to(root)}: contains banned external link marker {marker!r}")
                break
    return findings


def check_nginx_topology(root: Path) -> list[str]:
    findings: list[str] = []
    body_sizes: dict[str, set[str]] = {}
    for rel in NGINX_FILES:
        path = root / rel
        text = _read(path)
        if text is None:
            findings.append(f"{rel}: missing or unreadable")
            continue
        if FORWARDED_PROTO not in text:
            findings.append(f"{rel}: missing 'proxy_set_header {FORWARDED_PROTO}'")
        if "proxy_buffering off;" not in text:
            findings.append(f"{rel}: missing 'proxy_buffering off;' for streaming locations")
        body_sizes[rel] = set(CLIENT_MAX_BODY_RE.findall(text))
    if len(body_sizes) == len(NGINX_FILES) and len({frozenset(v) for v in body_sizes.values()}) > 1:
        detail = ", ".join(f"{rel}={sorted(v)}" for rel, v in body_sizes.items())
        findings.append(f"client_max_body_size sets are not aligned: {detail}")
    return findings


def check_compose_tags(root: Path) -> list[str]:
    path = root / "docker" / "docker-compose.intranet.yaml"
    text = _read(path)
    if text is None:
        return [f"{path.relative_to(root)}: missing or unreadable"]
    return [
        f"{path.relative_to(root)}:{i}: :latest image fallback: {line.strip()}"
        for i, line in enumerate(text.splitlines(), start=1)
        if LATEST_FALLBACK_RE.search(line)
    ]


def run_checks(root: Path, *, args: argparse.Namespace) -> list[str]:
    findings: list[str] = []
    findings += check_workflow_rbac(root)
    findings += check_script_exec(root, allow_non_exec=args.allow_non_exec)
    findings += check_document_policy(root)
    findings += check_en_us(root)
    findings += check_external_links(root)
    findings += check_nginx_topology(root)
    findings += check_compose_tags(root)
    return findings


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fast local static precheck (<5s, no network).")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--allow-non-exec", action="store_true", help="Skip the script +x check.")
    parser.add_argument("--skip-exec-check", action="store_true", help="Alias for --allow-non-exec.")
    parser.add_argument(
        "--strict-links",
        action="store_true",
        help="Retained for compatibility; the banned external-link check is always enabled.",
    )
    parser.add_argument(
        "--strict-compose-tags",
        action="store_true",
        help="Retained for compatibility; the no-:latest compose check is always enabled.",
    )
    args = parser.parse_args(argv)
    if args.skip_exec_check:
        args.allow_non_exec = True
    if not args.root.is_dir():
        print(f"error: root not found: {args.root}", file=sys.stderr)
        return 2
    findings = run_checks(args.root, args=args)
    for finding in findings:
        print(f"FAIL: {finding}")
    print(f"precheck_fast: {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
