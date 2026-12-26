"""Regression tests for intranet offline mode and trusted-proxy rate limiting (P0-4, P0-7).

1. ``deploy-intranet.sh`` writes ``IDEER_NETWORK_MODE=offline`` into
   ``env.intranet`` (Compose's ``--env-file``), which only feeds YAML
   interpolation unless explicitly forwarded in ``service.environment``.
   Without that entry, ``gateway`` and ``workflow-worker`` run in ``online``
   mode and stop hiding ``requires-internet: true`` skills.
2. ``docker-compose.intranet.yaml`` must forward ``AUTH_TRUSTED_PROXIES`` on
   ``gateway`` only (not ``workflow-worker``), with no duplicate env keys, so
   ``auth.py`` resolves the ``nginx`` hostname and tracks failed logins per
   forwarded client IP instead of locking out every user behind nginx.
"""

from __future__ import annotations

import asyncio
import socket
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import yaml
from fastapi import FastAPI
from support.compose import render_intranet_compose, requires_docker_compose

from app.agentplatform.config.network_mode import is_offline
from app.gateway.auth import login_throttle
from app.gateway.routers import auth as auth_router
from deerflow.config.auth_config import LocalAuthConfig
from deerflow.persistence.login_throttle.memory import MemoryLoginThrottleStore
from deerflow.skills.storage.skill_storage import apply_offline_skill_policy

REPO_ROOT = Path(__file__).resolve().parents[4]
INTRANET_COMPOSE = REPO_ROOT / "docker" / "docker-compose.intranet.yaml"
EXPECTED_NETWORK_MODE_ENTRY = "IDEER_NETWORK_MODE=${IDEER_NETWORK_MODE:-offline}"
EXPECTED_TRUSTED_PROXY_ENTRY = "AUTH_TRUSTED_PROXIES=${AUTH_TRUSTED_PROXIES:-nginx}"


def _service_env_entries(service: str) -> list[str]:
    compose = yaml.safe_load(INTRANET_COMPOSE.read_text(encoding="utf-8"))
    env = compose["services"][service]["environment"]
    if isinstance(env, dict):
        return [f"{k}={v}" for k, v in env.items()]
    return [str(entry) for entry in env]


def _service_env_keys(service: str) -> list[str]:
    return [entry.split("=", 1)[0].strip() for entry in _service_env_entries(service)]


@pytest.mark.parametrize("service", ["gateway", "workflow-worker"])
def test_intranet_compose_forwards_offline_network_mode_once(service: str) -> None:
    entries = _service_env_entries(service)
    keys = _service_env_keys(service)

    assert entries.count(EXPECTED_NETWORK_MODE_ENTRY) == 1
    assert keys.count("IDEER_NETWORK_MODE") == 1
    duplicates = sorted({key for key in keys if keys.count(key) > 1})
    assert duplicates == [], f"{service}.environment contains duplicate keys: {duplicates}"


def test_intranet_compose_sets_trusted_proxies_only_on_gateway() -> None:
    assert _service_env_entries("gateway").count(EXPECTED_TRUSTED_PROXY_ENTRY) == 1
    assert _service_env_keys("gateway").count("AUTH_TRUSTED_PROXIES") == 1
    assert "AUTH_TRUSTED_PROXIES" not in _service_env_keys("workflow-worker")


@requires_docker_compose
@pytest.mark.parametrize(
    ("env_file", "expected"),
    [
        (None, "offline"),
        ("IDEER_NETWORK_MODE=\n", "offline"),
        ("IDEER_NETWORK_MODE=offline\n", "offline"),
        ("IDEER_NETWORK_MODE=online\n", "online"),
    ],
    ids=["default", "empty", "explicit-offline", "explicit-online"],
)
def test_rendered_intranet_compose_propagates_network_mode_to_gateway_and_worker(tmp_path: Path, env_file: str | None, expected: str) -> None:
    services = render_intranet_compose(
        tmp_path,
        INTRANET_COMPOSE,
        env_file,
        repo_root=REPO_ROOT,
        project_name="ideer-offline-mode-test",
    )
    for service in ("gateway", "workflow-worker"):
        assert services[service]["environment"]["IDEER_NETWORK_MODE"] == expected


def test_offline_network_mode_filters_internet_requiring_skills(monkeypatch: pytest.MonkeyPatch) -> None:
    # Drive the policy with the rendered intranet default ("offline").
    default_value = EXPECTED_NETWORK_MODE_ENTRY.split(":-", 1)[1].rstrip("}")
    monkeypatch.setenv("IDEER_NETWORK_MODE", default_value)

    assert is_offline() is True
    internet_skill = SimpleNamespace(name="web-research", requires_internet=True, skill_file=None)
    offline_skill = SimpleNamespace(name="doc-writer", requires_internet=False, skill_file=None)

    kept = apply_offline_skill_policy([internet_skill, offline_skill])
    assert [skill.name for skill in kept] == ["doc-writer"]


@pytest.mark.asyncio
async def test_trusted_proxy_hostname_keeps_independent_login_rate_limit_counters(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise the real login route + hostname DNS resolution seam for AUTH_TRUSTED_PROXIES=nginx."""
    assert _service_env_entries("gateway").count(EXPECTED_TRUSTED_PROXY_ENTRY) == 1

    nginx_peer_ip = "172.18.0.10"
    loop = asyncio.get_running_loop()
    real_getaddrinfo = loop.getaddrinfo

    async def _fake_getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
        if host == "nginx":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (nginx_peer_ip, 0))]
        return await real_getaddrinfo(host, port, family, type, proto, flags)

    class _RejectingLocalProvider:
        async def authenticate(self, _credentials: dict[str, str]):
            return None

    monkeypatch.setenv("AUTH_TRUSTED_PROXIES", "nginx")
    monkeypatch.setattr(loop, "getaddrinfo", _fake_getaddrinfo)
    monkeypatch.setattr(auth_router, "get_local_provider", lambda: _RejectingLocalProvider())
    monkeypatch.setattr(auth_router, "_trusted_proxy_host_cache", {})
    monkeypatch.setattr(auth_router, "_trusted_proxy_host_inflight", {})

    login_throttle.install_login_throttle_store(MemoryLoginThrottleStore())
    try:
        app = FastAPI()
        app.include_router(auth_router.router)
        transport = httpx.ASGITransport(app=app, client=(nginx_peer_ip, 54321))
        max_attempts = LocalAuthConfig().max_login_attempts

        async with httpx.AsyncClient(transport=transport, base_url="http://ideer.internal") as client:
            for _ in range(max_attempts):
                resp = await client.post(
                    "/api/v1/auth/login/local",
                    data={"username": "alice@example.com", "password": "wrong"},
                    headers={"X-Real-IP": "10.0.0.11"},
                )
                assert resp.status_code == 401

            locked = await client.post(
                "/api/v1/auth/login/local",
                data={"username": "alice@example.com", "password": "wrong"},
                headers={"X-Real-IP": "10.0.0.11"},
            )
            assert locked.status_code == 429

            # A different forwarded client behind the same resolved nginx IP must remain unlocked.
            other_client = await client.post(
                "/api/v1/auth/login/local",
                data={"username": "bob@example.com", "password": "wrong"},
                headers={"X-Real-IP": "10.0.0.22"},
            )
            assert other_client.status_code == 401
    finally:
        login_throttle.reset_login_throttle_store()
