"""Unit tests for scripts/precheck_fast.py using temp fixture trees."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
SCRIPT_PATH = REPO_ROOT / "scripts" / "precheck_fast.py"

_spec = importlib.util.spec_from_file_location("precheck_fast", SCRIPT_PATH)
assert _spec is not None and _spec.loader is not None
precheck_fast = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("precheck_fast", precheck_fast)
_spec.loader.exec_module(precheck_fast)


def _write(root: Path, rel: str, content: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


VALID_WORKFLOW = """\
state:
  summary:
    type: object
    default: {}
nodes:
  - id: review
    type: interrupt
    roles:
      - department_admin
      - super_admin
  - id: report
    type: action
    action:
      params:
        prompt: "Summary: {{state.summary}}"
    writes:
      - "$.state.summary"
"""

GOOD_NGINX = """\
http {
    location /api/ {
        proxy_pass http://gateway:8001;
        proxy_set_header X-Forwarded-Proto $forwarded_proto;
        proxy_buffering off;
        client_max_body_size 20M;
    }
}
"""

GOOD_COMPOSE = "services:\n  frontend:\n    image: ${IDEER_FRONTEND_IMAGE:-ideer-frontend:1.2.3}\n"


def _policy(**overrides: dict) -> dict:
    policy: dict = {
        "inventory": {"count": 1, "files": [{"path": "AGENTS.md"}]},
        "supplements": {"count": 1, "files": [{"path": "LEDGER.md"}]},
        "protected_files": {"count": 1, "fingerprints": [{"path": "AGENTS.md"}]},
        "exclusions": {
            "excluded_count": 2,
            "categories": [{"id": "a", "count": 1}, {"id": "b", "count": 1}],
        },
    }
    policy.update(overrides)
    return policy


def make_root(tmp_path: Path) -> Path:
    _write(tmp_path, "workflows/good.yaml", VALID_WORKFLOW)
    _write(tmp_path, "scripts/ok.sh", "#!/usr/bin/env bash\necho ok\n")
    _write(
        tmp_path,
        "docs/governance/document-policy.json",
        json.dumps(_policy()),
    )
    _write(tmp_path, "frontend/src/core/i18n/locales/en-US.ts", 'export const enUS = { hello: "Hello" };\n')
    _write(tmp_path, "docker/nginx/nginx.conf", GOOD_NGINX)
    _write(tmp_path, "deploy/helm/deer-flow/templates/configmap-nginx.yaml", GOOD_NGINX)
    _write(tmp_path, "docker/docker-compose.intranet.yaml", GOOD_COMPOSE)
    return tmp_path


def test_workflow_valid_passes(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    assert precheck_fast.check_workflow_rbac(root) == []


def test_workflow_invalid_role_fails(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "workflows/bad.yaml", VALID_WORKFLOW.replace("department_admin", "root"))
    findings = precheck_fast.check_workflow_rbac(root)
    assert findings and "root" in findings[0]


def test_workflow_undeclared_state_fails(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "workflows/bad.yaml", VALID_WORKFLOW.replace("{{state.summary}}", "{{state.missing}}"))
    findings = precheck_fast.check_workflow_rbac(root)
    assert findings and "missing" in findings[0]


def test_workflow_no_workflows_dir_passes(tmp_path: Path) -> None:
    assert precheck_fast.check_workflow_rbac(tmp_path) == []


def test_exec_check_flags_non_exec_shebang(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "scripts/bad.sh", "#!/bin/sh\necho bad\n")
    _write(root, "scripts/_lib.sh", "#!/bin/sh\n# library helper, exempt\n")
    _write(root, "scripts/plain.sh", "echo no shebang\n")
    entries = [
        ("100755", "scripts/ok.sh"),
        ("100644", "scripts/bad.sh"),
        ("100644", "scripts/_lib.sh"),
        ("100644", "scripts/plain.sh"),
    ]
    findings = precheck_fast.check_script_exec(root, entries=entries)
    assert len(findings) == 1 and "bad.sh" in findings[0]


def test_exec_check_allow_non_exec_suppresses(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "scripts/bad.sh", "#!/bin/sh\necho bad\n")
    entries = [("100644", "scripts/bad.sh")]
    assert precheck_fast.check_script_exec(root, entries=entries, allow_non_exec=True) == []


def test_exec_check_allowlists_test_config_version_script(tmp_path: Path) -> None:
    # Always invoked via ``bash`` (Makefile RUN_SHELL_SCRIPT), never directly,
    # so its intentional 100644 mode must not be flagged -- but the
    # allowlist must stay narrow.
    root = make_root(tmp_path)
    _write(root, "scripts/test-config-version.sh", "#!/usr/bin/env bash\necho wrapper\n")
    _write(root, "scripts/bad.sh", "#!/bin/sh\necho bad\n")
    entries = [
        ("100644", "scripts/test-config-version.sh"),
        ("100644", "scripts/bad.sh"),
    ]
    findings = precheck_fast.check_script_exec(root, entries=entries)
    assert len(findings) == 1 and "bad.sh" in findings[0]
    assert "test-config-version.sh" not in findings[0]


def test_document_policy_valid_passes(tmp_path: Path) -> None:
    assert precheck_fast.check_document_policy(make_root(tmp_path)) == []


@pytest.mark.parametrize("section", ["inventory", "supplements", "protected_files"])
def test_document_policy_count_mismatch_fails(tmp_path: Path, section: str) -> None:
    root = make_root(tmp_path)
    policy = _policy()
    policy[section]["count"] = 99
    _write(root, "docs/governance/document-policy.json", json.dumps(policy))
    findings = precheck_fast.check_document_policy(root)
    assert findings and section in findings[0]


def test_document_policy_exclusions_sum_mismatch_fails(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    policy = _policy()
    policy["exclusions"]["excluded_count"] = 5
    _write(root, "docs/governance/document-policy.json", json.dumps(policy))
    findings = precheck_fast.check_document_policy(root)
    assert findings and "exclusions" in findings[0]


def test_en_us_cjk_fails(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "frontend/src/core/i18n/locales/en-US.ts", 'export const enUS = { hello: "你好" };\n')
    findings = precheck_fast.check_en_us(root)
    assert findings and "en-US.ts" in findings[0]


def test_en_us_clean_passes(tmp_path: Path) -> None:
    assert precheck_fast.check_en_us(make_root(tmp_path)) == []


def test_external_link_flagged_outside_content(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "frontend/src/components/widget.tsx", 'const url = "https://example.vercel.app/x";\n')
    _write(root, "frontend/src/content/page.md", 'const url = "https://example.vercel.app/y";\n')
    findings = precheck_fast.check_external_links(root)
    assert len(findings) == 1 and "widget.tsx" in findings[0]


def test_nginx_valid_passes(tmp_path: Path) -> None:
    assert precheck_fast.check_nginx_topology(make_root(tmp_path)) == []


def test_nginx_missing_forwarded_proto_fails(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "docker/nginx/nginx.conf", GOOD_NGINX.replace("$forwarded_proto", "$scheme"))
    findings = precheck_fast.check_nginx_topology(root)
    assert findings and "nginx.conf" in findings[0]


def test_nginx_missing_buffering_off_fails(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "deploy/helm/deer-flow/templates/configmap-nginx.yaml", GOOD_NGINX.replace("        proxy_buffering off;\n", ""))
    findings = precheck_fast.check_nginx_topology(root)
    assert findings and "configmap-nginx.yaml" in findings[0]


def test_nginx_misaligned_client_max_body_size_fails(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "deploy/helm/deer-flow/templates/configmap-nginx.yaml", GOOD_NGINX.replace("20M", "99M"))
    findings = precheck_fast.check_nginx_topology(root)
    assert findings and "client_max_body_size" in findings[0]


def test_compose_latest_fallback_fails(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "docker/docker-compose.intranet.yaml", "services:\n  gateway:\n    image: ${IMG:-ideer-gateway:latest}\n")
    findings = precheck_fast.check_compose_tags(root)
    assert findings and "latest" in findings[0]


def test_compose_pinned_passes(tmp_path: Path) -> None:
    assert precheck_fast.check_compose_tags(make_root(tmp_path)) == []


def test_compose_versioned_fallback_passes(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(
        root,
        "docker/docker-compose.intranet.yaml",
        "services:\n  frontend:\n    image: ${IDEER_FRONTEND_IMAGE:-ideer-frontend:${IDEER_VERSION:-v2.2.0}}\n  gateway:\n    image: ${IDEER_GATEWAY_IMAGE:-ideer-gateway:${IDEER_VERSION:-v2.2.0}}\n",
    )
    assert precheck_fast.check_compose_tags(root) == []
    assert precheck_fast.main(["--root", str(root)]) == 0


def test_real_intranet_compose_has_no_latest_fallback() -> None:
    assert precheck_fast.check_compose_tags(REPO_ROOT) == []


def test_main_clean_tree_exits_zero(tmp_path: Path) -> None:
    assert precheck_fast.main(["--root", str(make_root(tmp_path))]) == 0


def test_main_external_links_fail_by_default_and_with_strict_links(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "frontend/src/components/widget.tsx", 'const url = "https://x.deerflow.tech";\n')
    assert precheck_fast.main(["--root", str(root)]) == 1
    assert precheck_fast.main(["--root", str(root), "--strict-links"]) == 1


def test_main_compose_latest_fails_by_default(tmp_path: Path) -> None:
    root = make_root(tmp_path)
    _write(root, "docker/docker-compose.intranet.yaml", "services:\n  gateway:\n    image: ${IMG:-ideer-gateway:latest}\n")
    assert precheck_fast.main(["--root", str(root)]) == 1
    assert precheck_fast.main(["--root", str(root), "--strict-compose-tags"]) == 1
