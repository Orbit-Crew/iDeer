"""Locate a Docker CLI whose Compose plugin can render the repo's compose files.

Tests that hand a compose file to the real client prove what Compose itself
accepts, which a YAML-shape assertion cannot. They skip without a compatible client.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

MIN_COMPOSE_VERSION = (2, 24)


def render_intranet_compose(
    tmp_path: Path,
    compose_path: Path,
    env_file: str | None = None,
    *,
    repo_root: Path,
    project_name: str = "ideer-intranet-render-test",
    runtime_dotenv: str = "",
    extra_env: dict[str, str] | None = None,
) -> dict:
    """Render ``docker-compose.intranet.yaml`` with ``docker compose config --format json``."""
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    for filename in ("config.yaml", "extensions_config.json", "frontend.env"):
        (runtime_dir / filename).write_text("", encoding="utf-8")
    (runtime_dir / ".env").write_text(runtime_dotenv, encoding="utf-8")
    env = {key: value for key, value in os.environ.items() if not key.startswith(("DEER_FLOW_", "IDEER_", "COMPOSE_", "AUTH_"))}
    env.update(
        IDEER_REPO_ROOT=str(repo_root),
        IDEER_HOME=str(runtime_dir / "data"),
        IDEER_CONFIG_PATH=str(runtime_dir / "config.yaml"),
        IDEER_EXTENSIONS_CONFIG_PATH=str(runtime_dir / "extensions_config.json"),
        IDEER_ENV_FILE=str(runtime_dir / ".env"),
        IDEER_FRONTEND_ENV_FILE=str(runtime_dir / "frontend.env"),
        BETTER_AUTH_SECRET="test-secret",
        IDEER_INTERNAL_AUTH_TOKEN="test-token",
    )
    if extra_env:
        env.update(extra_env)
    command = [DOCKER, "compose"]
    if env_file is not None:
        compose_env = tmp_path / "env.intranet"
        compose_env.write_text(env_file, encoding="utf-8")
        command += ["--env-file", str(compose_env)]
    command += ["-p", project_name, "-f", str(compose_path), "config", "--format", "json"]
    result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=120, check=False)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["services"]


def find_docker_compose() -> tuple[str | None, str]:
    """Return a compatible ``docker`` executable and an empty or actionable skip reason."""
    docker = shutil.which("docker")
    if docker is None:
        return None, "no docker compose client installed"
    try:
        probe = subprocess.run([docker, "compose", "version", "--short"], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None, "no docker compose client installed"
    if probe.returncode != 0:
        return None, "no docker compose client installed"

    version = probe.stdout.strip()
    requirement = f"Compose {MIN_COMPOSE_VERSION[0]}.{MIN_COMPOSE_VERSION[1]}+ required"
    match = re.fullmatch(r"v?(\d+)\.(\d+)(?:\.\d+)?(?:[-+][a-zA-Z0-9.-]+)?", version)
    if match is None:
        return None, f"{requirement}, could not determine version from {version!r}"
    if tuple(int(part) for part in match.groups()) < MIN_COMPOSE_VERSION:
        return None, f"{requirement}, found {version}"
    return docker, ""


DOCKER, _skip_reason = find_docker_compose()
requires_docker_compose = pytest.mark.skipif(DOCKER is None, reason=_skip_reason)
