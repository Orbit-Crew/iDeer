"""Contract tests for automatic workflow-worker startup."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]


def _read(relative_path: str) -> str:
    return (REPO_ROOT / relative_path).read_text(encoding="utf-8")


def _compose(relative_path: str) -> dict:
    return yaml.safe_load(_read(relative_path))


def _env_map(service: dict) -> dict[str, str]:
    env: dict[str, str] = {}
    for entry in service.get("environment") or []:
        if isinstance(entry, str) and "=" in entry:
            key, value = entry.split("=", 1)
            env[key] = value
    return env


def test_docker_dev_declares_a_workflow_worker_service() -> None:
    compose = _read("docker/docker-compose-dev.yaml")

    assert "  workflow-worker:" in compose
    assert 'dev-entrypoint.sh", "worker"' in compose
    assert "restart: unless-stopped" in compose


def test_intranet_compose_declares_a_workflow_worker_service() -> None:
    compose = _read("docker/docker-compose.intranet.yaml")

    assert "  workflow-worker:" in compose
    assert "python -m app.workflow_worker" in compose
    assert "restart: unless-stopped" in compose


def test_production_worker_has_the_same_runtime_inputs_as_gateway() -> None:
    compose = _compose("docker/docker-compose.yaml")
    gateway = compose["services"]["gateway"]
    worker = compose["services"]["workflow-worker"]

    # Build inputs: a restricted-mirror build must not fail (and must not
    # rebuild the backend image a second time) for the worker alone.
    assert worker["build"]["args"]["NPM_REGISTRY"] == gateway["build"]["args"]["NPM_REGISTRY"]
    assert worker["build"]["args"]["LARK_CLI_NPM_VERSION"] == gateway["build"]["args"]["LARK_CLI_NPM_VERSION"]
    # DooD/aio sandbox reachability: host.docker.internal must resolve and
    # the worker must point sandbox traffic at it, exactly like gateway.
    assert worker["extra_hosts"] == gateway["extra_hosts"] == ["host.docker.internal:host-gateway"]
    worker_env = _env_map(worker)
    gateway_env = _env_map(gateway)
    assert worker_env["DEER_FLOW_SANDBOX_HOST"] == gateway_env["DEER_FLOW_SANDBOX_HOST"] == "host.docker.internal"
    assert worker_env["IDEER_SANDBOX_HOST"] == gateway_env["IDEER_SANDBOX_HOST"] == "host.docker.internal"
    # Proxy exemption and internal-auth-token parity with gateway.
    for key in ("NO_PROXY", "no_proxy"):
        assert key in worker_env, f"workflow-worker must set {key} like gateway"
        assert "host.docker.internal" in worker_env[key]
        assert "provisioner" in worker_env[key]
    # Gateway-only secret: the worker must not receive the credentials key
    # (tests/test_compose_credentials_key.py pins this for both stacks).
    assert "DEER_FLOW_CREDENTIALS_KEY" not in worker_env
    assert "DEER_FLOW_INTERNAL_AUTH_TOKEN" in worker_env
    assert "IDEER_INTERNAL_AUTH_TOKEN" in worker_env
    # Pre-existing startup invariants.
    assert any("extensions_config.json" in str(volume) for volume in worker["volumes"])
    assert "../resources/skills:/app/skills:ro" in [str(volume) for volume in worker["volumes"]]
    assert "exec uv run --no-sync python -m app.workflow_worker" in worker["command"]
    assert worker["init"] is True
    assert "${WORKFLOW_WORKER_ID:-workflow-worker}" not in str(worker)


def test_intranet_worker_uses_no_sync_exec_init_and_no_static_worker_id() -> None:
    compose = _read("docker/docker-compose.intranet.yaml")

    worker = compose.split("  workflow-worker:", 1)[1].split("\nnetworks:", 1)[0]
    assert "exec uv run --no-sync python -m app.workflow_worker" in worker
    assert "init: true" in worker
    assert "${WORKFLOW_WORKER_ID:-workflow-worker}" not in worker


def test_production_deploy_script_starts_workflow_worker() -> None:
    script = _read("scripts/deploy.sh")

    assert 'services="frontend gateway workflow-worker nginx"' in script


def test_workflow_worker_default_id_is_unique_across_containers(monkeypatch) -> None:
    import os
    import socket

    from app.workflow_worker import entrypoint

    monkeypatch.delenv("WORKFLOW_WORKER_ID", raising=False)
    monkeypatch.setattr(socket, "gethostname", lambda: "replica-a")
    monkeypatch.setattr(os, "getpid", lambda: 1)
    id_a = entrypoint.default_worker_id()

    monkeypatch.setattr(socket, "gethostname", lambda: "replica-b")
    id_b = entrypoint.default_worker_id()

    assert id_a != id_b
    assert "replica-a" in id_a
    assert "replica-b" in id_b


def test_production_workflow_worker_uses_no_sync_exec_and_init() -> None:
    """Match gateway shutdown and offline-runtime contract (exec, --no-sync, init: true)."""
    import yaml

    doc = yaml.safe_load(_read("docker/docker-compose.yaml"))
    worker = doc["services"]["workflow-worker"]
    command = worker["command"]
    if isinstance(command, list):
        command = " ".join(str(part) for part in command)

    assert worker.get("init") is True, "workflow-worker must set init: true so SIGTERM reaches python"
    assert "exec " in command, f"workflow-worker command must exec uv so sh does not swallow SIGTERM: {command!r}"
    assert "uv run --no-sync" in command, f"workflow-worker command must use uv run --no-sync: {command!r}"


def test_intranet_gateway_and_worker_use_exec_and_init() -> None:
    """Intranet compose must match the production shutdown contract
    (exec, --no-sync, init: true) for both long-running Python services."""
    import yaml

    doc = yaml.safe_load(_read("docker/docker-compose.intranet.yaml"))
    for service in ("gateway", "workflow-worker"):
        entry = doc["services"][service]
        command = entry["command"]
        if isinstance(command, list):
            command = " ".join(str(part) for part in command)
        assert entry.get("init") is True, f"{service} must set init: true so SIGTERM reaches the process"
        assert "exec " in command, f"{service} command must exec uv so sh does not swallow SIGTERM: {command!r}"
        assert "uv run --no-sync" in command, f"{service} command must use uv run --no-sync: {command!r}"


def test_docker_dev_launcher_starts_the_core_dev_stack() -> None:
    """The Docker dev launcher boots the core stack; the workflow worker is
    provisioned separately through the compose service + dev-entrypoint."""
    script = _read("scripts/docker.sh")

    assert 'services="redis frontend gateway nginx"' in script
    assert 'services="redis frontend gateway provisioner nginx"' in script


def test_makefile_exposes_workflow_worker_logs() -> None:
    makefile = _read("Makefile")

    assert "docker-logs-workflow-worker" in makefile


def test_local_browser_launcher_manages_a_workflow_worker_session() -> None:
    script = _read("scripts/run-local-services.sh")

    assert 'WORKFLOW_WORKER_SESSION="ideer-workflow-worker"' in script
    assert "python -m app.workflow_worker" in script
    assert "WORKFLOW_WORKER_SESSION" in script.split("stop_services()", 1)[1]


def test_unified_local_launcher_manages_gateway_frontend_nginx() -> None:
    """serve.sh owns the Gateway/Frontend/nginx lifecycle; the workflow worker
    is managed by run-local-services.sh (see the session test above)."""
    script = _read("scripts/serve.sh")

    assert "uvicorn app.gateway.app:app" in script
    assert "nginx -c" in script
    assert "python -m app.workflow_worker" not in script


def test_dev_entrypoint_can_run_the_workflow_worker_after_sync() -> None:
    script = _read("docker/dev-entrypoint.sh")

    assert '"${1:-gateway}"' in script
    assert "python -m app.workflow_worker" in script
