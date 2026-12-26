"""Regression tests for intranet offline mode and trusted-proxy rate limiting (P0-4, P0-7).

1. ``deploy-intranet.sh`` writes ``IDEER_NETWORK_MODE=offline`` into
   ``env.intranet`` (Compose's ``--env-file``), which only feeds YAML
   interpolation unless explicitly forwarded in ``service.environment``.
   Without that entry, ``gateway`` and ``workflow-worker`` run in ``online``
   mode and stop hiding ``requires-internet: true`` skills.
2. ``docker-compose.intranet.yaml`` must forward ``AUTH_TRUSTED_PROXIES`` so
   ``auth.py`` tracks failed logins per forwarded client IP instead of locking
   out every user behind the shared ``nginx`` container IP.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
import yaml
from fastapi import HTTPException
from support.compose import DOCKER, requires_docker_compose

from app.agentplatform.config.network_mode import is_offline
from app.gateway.routers import auth as auth_router
from deerflow.skills.storage.skill_storage import apply_offline_skill_policy

REPO_ROOT = Path(__file__).resolve().parents[4]
INTRANET_COMPOSE = REPO_ROOT / "docker" / "docker-compose.intranet.yaml"
EXPECTED_NETWORK_MODE_ENTRY = "IDEER_NETWORK_MODE=${IDEER_NETWORK_MODE:-offline}"


def _service_env_list(service: str) -> list[str]:
    compose = yaml.safe_load(INTRANET_COMPOSE.read_text(encoding="utf-8"))
    env = compose["services"][service]["environment"]
    if isinstance(env, dict):
        return [f"{k}={v}" for k, v in env.items()]
    return [str(entry) for entry in env]


@pytest.mark.parametrize("service", ["gateway", "workflow-worker"])
def test_intranet_compose_forwards_offline_network_mode(service: str) -> None:
    assert EXPECTED_NETWORK_MODE_ENTRY in _service_env_list(service)


def _render_intranet_compose(tmp_path: Path, env_file: str | None) -> dict:
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    for filename in ("config.yaml", "extensions_config.json", ".env", "frontend.env"):
        (runtime_dir / filename).write_text("", encoding="utf-8")
    env = {key: value for key, value in os.environ.items() if not key.startswith(("DEER_FLOW_", "IDEER_", "COMPOSE_", "AUTH_"))}
    env.update(
        IDEER_REPO_ROOT=str(REPO_ROOT),
        IDEER_HOME=str(runtime_dir / "data"),
        IDEER_CONFIG_PATH=str(runtime_dir / "config.yaml"),
        IDEER_EXTENSIONS_CONFIG_PATH=str(runtime_dir / "extensions_config.json"),
        IDEER_ENV_FILE=str(runtime_dir / ".env"),
        IDEER_FRONTEND_ENV_FILE=str(runtime_dir / "frontend.env"),
        BETTER_AUTH_SECRET="test-secret",
        IDEER_INTERNAL_AUTH_TOKEN="test-token",
    )
    command = [DOCKER, "compose"]
    if env_file is not None:
        compose_env = tmp_path / "env.intranet"
        compose_env.write_text(env_file, encoding="utf-8")
        command += ["--env-file", str(compose_env)]
    command += ["-p", "ideer-offline-mode-test", "-f", str(INTRANET_COMPOSE), "config", "--format", "json"]
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=120, check=False)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["services"]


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
    services = _render_intranet_compose(tmp_path, env_file)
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
async def test_trusted_proxy_keeps_independent_login_rate_limit_counters(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two distinct X-Real-IP clients behind the trusted proxy get separate buckets."""
    # Ensure the intranet compose declares AUTH_TRUSTED_PROXIES before exercising the seam.
    assert "AUTH_TRUSTED_PROXIES=${AUTH_TRUSTED_PROXIES:-nginx}" in _service_env_list("gateway")

    monkeypatch.setenv("AUTH_TRUSTED_PROXIES", "172.18.0.10")
    from deerflow.config.auth_config import LocalAuthConfig
    from deerflow.persistence.login_throttle.memory import MemoryLoginThrottleStore

    store = MemoryLoginThrottleStore()

    async def _fake_store() -> MemoryLoginThrottleStore:
        return store

    policy = LocalAuthConfig()
    monkeypatch.setattr(auth_router, "_login_throttle_store", _fake_store)
    monkeypatch.setattr(auth_router, "_login_throttle_policy", lambda: (policy.max_login_attempts, policy.lockout_seconds))

    def _req(real_ip: str) -> MagicMock:
        req = MagicMock()
        req.client.host = "172.18.0.10"
        req.headers = {"x-real-ip": real_ip}
        return req

    ip_a = await auth_router._get_client_ip(_req("10.0.0.11"))
    ip_b = await auth_router._get_client_ip(_req("10.0.0.22"))
    assert ip_a == "10.0.0.11"
    assert ip_b == "10.0.0.22"

    for _ in range(policy.max_login_attempts):
        await auth_router._record_login_failure(ip_a)

    with pytest.raises(HTTPException) as exc_info:
        await auth_router._check_rate_limit(ip_a)
    assert exc_info.value.status_code == 429

    # A different client behind the same nginx IP must not be locked out.
    await auth_router._check_rate_limit(ip_b)
