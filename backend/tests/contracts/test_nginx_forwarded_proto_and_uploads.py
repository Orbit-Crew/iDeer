"""Regression tests for Nginx TLS forwarding, upload limits, and SSE parity (P0-5, P0-6).

Covers three drift classes across ``docker/nginx/nginx.conf``,
``docker/nginx/nginx.local.conf``, ``deploy/helm/deer-flow/templates/configmap-nginx.yaml``,
and ``deploy/helm/deer-flow/values.yaml`` (plus rendered Helm templates when
``helm`` is available):

1. ``X-Forwarded-Proto $forwarded_proto`` must be sent on every proxied
   location so external HTTPS termination preserves CSRF origin checks and
   ``Secure`` session cookies instead of returning 403 on login.
2. Upload, import, archive-draft, device-artifact, and workflow-with-files
   routes must have dedicated Nginx locations with ``client_max_body_size``
   matching the Gateway limits (not falling through to the 1m ``/api/``
   default), and Helm Ingress annotations must allow the largest upload.
3. SSE locations must disable request buffering and use clean ``Connection``
   header semantics (``''`` for SSE, ``$connection_upgrade`` for ``/``).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from support.nginx_conf import NGINX_CONFIGS, extract_location_block, iter_proxied_locations, parse_body_size_bytes, parse_read_timeout_seconds, read_config

from app.gateway.auth.session_cookie import resolve_session_cookie_policy
from app.gateway.csrf_middleware import CSRFMiddleware

REPO_ROOT = Path(__file__).resolve().parents[3]
HELM_CHART = REPO_ROOT / "deploy" / "helm" / "deer-flow"
HELM_VALUES = HELM_CHART / "values.yaml"

MIB = 1024 * 1024

EXPECTED_UPLOAD_LOCATIONS: dict[str, tuple[int, list[str], list[str]]] = {
    r"~ ^/api/resources/[^/]+/documents(/|$)": (
        100 * MIB,
        [
            "/api/resources/kb-1/documents",
            "/api/resources/kb-1/documents/doc-2",
            "/api/resources/kb-1/documents/doc-2/retry",
        ],
        [
            "/api/resources/kb-1",
            "/api/resources/kb-1/documents-extra",
            "/api/resources/import/skill",
        ],
    ),
    r"~ ^/api/resources/import/(agent|skill(/preview|/confirm)?)$": (
        101 * MIB,
        [
            "/api/resources/import/agent",
            "/api/resources/import/skill",
            "/api/resources/import/skill/preview",
            "/api/resources/import/skill/confirm",
        ],
        [
            "/api/resources/import/other",
            "/api/resources/import/skill/delete",
            "/api/resources/kb-1/documents",
        ],
    ),
    r"~ ^/api/resources/[^/]+/archive-draft$": (
        101 * MIB,
        ["/api/resources/res-1/archive-draft"],
        ["/api/resources/res-1/archive-draft/extra", "/api/resources/res-1/publish"],
    ),
    r"~ ^/api/devices/[^/]+/artifacts/upload$": (
        101 * MIB,
        ["/api/devices/dev-1/artifacts/upload"],
        ["/api/devices/ws", "/api/devices/dev-1/artifacts"],
    ),
    r"~ ^/api/resources/[^/]+/workflow-runs/with-files$": (
        210 * MIB,
        ["/api/resources/wf-1/workflow-runs/with-files"],
        ["/api/resources/wf-1/workflow-runs"],
    ),
}


def _extract_forwarded_proto_map(content: str) -> str:
    match = re.search(r"map\s+\$http_x_forwarded_proto\s+\$forwarded_proto\s*\{([^}]*)\}", content)
    assert match, "missing `map $http_x_forwarded_proto $forwarded_proto` block"
    return "\n".join(line.strip() for line in match.group(1).splitlines() if line.strip() and not line.strip().startswith("#"))


def _assert_forwarded_proto_and_sse(content: str, label: str) -> None:
    _extract_forwarded_proto_map(content)

    locations = iter_proxied_locations(content)
    assert len(locations) >= 15, f"{label}: expected >=15 proxied locations, found {len(locations)}"

    not_using_forwarded_proto = [selector for selector, block in locations if not re.search(r"^\s*proxy_set_header\s+X-Forwarded-Proto\s+\$forwarded_proto\s*;", block, re.MULTILINE)]
    assert not_using_forwarded_proto == [], f"{label}: locations not forwarding $forwarded_proto: {not_using_forwarded_proto}"

    hardcoded_scheme = [selector for selector, block in locations if re.search(r"^\s*proxy_set_header\s+X-Forwarded-Proto\s+\$scheme\s*;", block, re.MULTILINE)]
    assert hardcoded_scheme == [], f"{label}: locations still hardcoding X-Forwarded-Proto $scheme: {hardcoded_scheme}"

    for sse_selector in ("/api/langgraph/", "~ ^/api/threads"):
        block = extract_location_block(content, sse_selector)
        assert "proxy_request_buffering off;" in block, f"{label}: {sse_selector} must disable proxy_request_buffering"
        assert re.search(r"^\s*proxy_set_header\s+Connection\s+''\s*;", block, re.MULTILINE), f"{label}: {sse_selector} must clear Connection header for SSE"
        assert re.search(r"^\s*proxy_set_header\s+X-Accel-Buffering\s+no\s*;", block, re.MULTILINE), f"{label}: {sse_selector} must set X-Accel-Buffering no"
        assert "chunked_transfer_encoding on;" in block, f"{label}: {sse_selector} must enable chunked_transfer_encoding"

    assert re.search(r"map\s+\$http_upgrade\s+\$connection_upgrade\s*\{", content), f"{label}: missing $connection_upgrade map"
    root_block = extract_location_block(content, "/")
    assert re.search(r"^\s*proxy_set_header\s+Connection\s+\$connection_upgrade\s*;", root_block, re.MULTILINE), f"{label}: location / must use $connection_upgrade instead of hardcoding 'upgrade'"


def _assert_upload_location(content: str, label: str, selector: str) -> None:
    min_bytes, matching_paths, non_matching_paths = EXPECTED_UPLOAD_LOCATIONS[selector]
    block = extract_location_block(content, selector)

    assert parse_body_size_bytes(block) >= min_bytes, f"{label}: {selector} body size too small"
    assert "proxy_request_buffering off;" in block, f"{label}: {selector} must disable proxy_request_buffering"
    assert parse_read_timeout_seconds(block) >= 600, f"{label}: {selector} must allow at least 600s read timeout"
    assert re.search(r"^\s*proxy_set_header\s+X-Real-IP\s+\$remote_addr\s*;", block, re.MULTILINE)
    assert re.search(r"^\s*proxy_set_header\s+X-Forwarded-Proto\s+\$forwarded_proto\s*;", block, re.MULTILINE)

    pattern = re.compile(selector[2:])
    for route_path in matching_paths:
        assert pattern.search(route_path), f"{selector} failed to match {route_path}"
    for other_path in non_matching_paths:
        assert not pattern.search(other_path), f"{selector} unexpectedly matched {other_path}"


def _parse_size_bytes(raw_size: object) -> int:
    match = re.fullmatch(r"(\d+)([kKmMgG]?)", str(raw_size))
    assert match, f"unparseable proxy-body-size: {raw_size!r}"
    value, unit = match.groups()
    multiplier = {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}[unit.lower()]
    return int(value) * multiplier


@pytest.mark.parametrize("path", NGINX_CONFIGS)
def test_every_proxied_location_uses_forwarded_proto_and_sse_directives(path: str) -> None:
    _assert_forwarded_proto_and_sse(read_config(path), path)


def test_forwarded_proto_map_is_identical_across_nginx_configs() -> None:
    maps = {path: _extract_forwarded_proto_map(read_config(path)) for path in NGINX_CONFIGS}
    assert len(set(maps.values())) == 1, f"forwarded_proto maps drifted across configs: {maps}"


def test_external_https_login_passes_csrf_and_sets_secure_cookie() -> None:
    """When nginx forwards ``X-Forwarded-Proto: https``, login avoids CSRF 403 and keeps Secure cookies."""
    for path in NGINX_CONFIGS:
        api_block = extract_location_block(read_config(path), "/api/")
        assert re.search(r"^\s*proxy_set_header\s+X-Forwarded-Proto\s+\$forwarded_proto\s*;", api_block, re.MULTILINE), path

    observed: dict[str, object] = {}

    app_cookie = FastAPI()
    app_cookie.add_middleware(CSRFMiddleware)

    @app_cookie.post("/api/v1/auth/login/local")
    async def login_with_policy(request: Request) -> dict[str, object]:
        policy = resolve_session_cookie_policy(request, remember_me=True)
        observed["secure"] = policy.secure
        observed["reason"] = policy.reason
        return {"ok": True}

    client = TestClient(app_cookie, base_url="http://ideer.example.com")
    https_resp = client.post(
        "/api/v1/auth/login/local",
        headers={
            "Origin": "https://ideer.example.com",
            "X-Forwarded-Proto": "https",
        },
    )
    assert https_resp.status_code == 200, https_resp.text
    assert observed["secure"] is True
    assert observed["reason"] == "secure_persistent"

    http_resp = client.post(
        "/api/v1/auth/login/local",
        headers={
            "Origin": "https://ideer.example.com",
            "X-Forwarded-Proto": "http",
        },
    )
    assert http_resp.status_code == 403


@pytest.mark.parametrize("path", NGINX_CONFIGS)
@pytest.mark.parametrize("selector", sorted(EXPECTED_UPLOAD_LOCATIONS))
def test_upload_routes_allow_large_bodies_and_disable_request_buffering(path: str, selector: str) -> None:
    _assert_upload_location(read_config(path), path, selector)


def test_helm_ingress_proxy_body_size_matches_largest_upload_route() -> None:
    values = yaml.safe_load(HELM_VALUES.read_text(encoding="utf-8"))
    raw_size = values["ingress"]["annotations"]["nginx.ingress.kubernetes.io/proxy-body-size"]
    assert _parse_size_bytes(raw_size) >= 210 * MIB, f"Helm Ingress proxy-body-size {raw_size!r} is below workflow-runs/with-files 210M"


@pytest.mark.parametrize("provisioner_enabled", [True, False])
def test_rendered_helm_nginx_and_ingress_parity(provisioner_enabled: bool) -> None:
    helm = shutil.which("helm")
    if helm is None:
        pytest.skip("helm is unavailable")
    cmd = [
        helm,
        "template",
        "deer-flow",
        str(HELM_CHART),
        "--show-only",
        "templates/configmap-nginx.yaml",
        "--show-only",
        "templates/ingress.yaml",
        "--set",
        f"provisioner.enabled={str(provisioner_enabled).lower()}",
    ]
    rendered = subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf-8").stdout
    docs = [doc for doc in yaml.safe_load_all(rendered) if doc]
    config_map = next(doc for doc in docs if doc["kind"] == "ConfigMap")
    ingress = next(doc for doc in docs if doc["kind"] == "Ingress")

    nginx_conf = config_map["data"]["nginx.conf"]
    _assert_forwarded_proto_and_sse(nginx_conf, f"helm(provisioner={provisioner_enabled})")
    for selector in sorted(EXPECTED_UPLOAD_LOCATIONS):
        _assert_upload_location(nginx_conf, f"helm(provisioner={provisioner_enabled})", selector)

    raw_size = ingress["metadata"]["annotations"]["nginx.ingress.kubernetes.io/proxy-body-size"]
    assert _parse_size_bytes(raw_size) >= 210 * MIB
