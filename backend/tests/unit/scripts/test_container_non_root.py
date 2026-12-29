"""Contract: production and intranet containers run non-root (08-M5, issue #83).

The non-root evaluation (docs/deployment/container-non-root-evaluation.md)
recorded three blockers that kept the backend image running as root: the CLI
credential mounts were pinned to ``/root``, the ``IDEER_HOME`` bind mount kept
root-owned data, and the DooD socket had no non-root access story. This file
pins the deploy-chain fix for all three:

1. The runtime image ships a dedicated non-root user (default uid/gid 10001)
   with a parameterized ``HOME``; caches redirect to ``/tmp`` so any runtime
   uid works. The dev stage keeps running as root (startup ``uv sync``).
2. The prod and intranet compose services start as
   ``${IDEER_UID:-10001}:${IDEER_GID:-10001}``, and the default CLI credential
   mounts leave the prod base compose — they exist only through the opt-in
   ``docker-compose.cli-auth.yaml`` overlay, re-targeted at the non-root home
   so the credential loader (``$HOME/.claude/.credentials.json``,
   ``$HOME/.codex/auth.json``) and in-container ACP CLIs keep resolving them.
3. The deploy scripts migrate the data-dir ownership to the runtime identity
   (adopting an existing non-root owner, chown otherwise) and hand the host
   Docker socket GID to the DooD overlay's ``group_add``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

_REPO_ROOT = Path(__file__).resolve().parents[4]
_DOCKER_DIR = _REPO_ROOT / "docker"
_SCRIPTS_DIR = _REPO_ROOT / "scripts"
_DOCKERFILE = _REPO_ROOT / "backend" / "Dockerfile"

_PROD_COMPOSE = _DOCKER_DIR / "docker-compose.yaml"
_INTRANET_COMPOSE = _DOCKER_DIR / "docker-compose.intranet.yaml"
_CLI_AUTH_OVERLAY = _DOCKER_DIR / "docker-compose.cli-auth.yaml"
_DOOD_OVERLAY = _DOCKER_DIR / "docker-compose.dood.yaml"

_NON_ROOT_USER_SPEC = "${IDEER_UID:-10001}:${IDEER_GID:-10001}"


def _load_compose(path: Path) -> dict:
    assert path.is_file(), f"expected compose file to exist: {path}"
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def _service_user(compose_path: Path, service: str) -> str:
    services = (_load_compose(compose_path).get("services") or {}).get(service) or {}
    user = services.get("user")
    assert user, f"{compose_path.name}: service {service} must declare a non-root user, got none"
    return str(user)


# ── Runtime image identity ───────────────────────────────────────────────────


def test_runtime_image_declares_dedicated_non_root_user() -> None:
    """The runtime stage must create and switch to a dedicated non-root user."""
    source = _DOCKERFILE.read_text(encoding="utf-8")
    assert "Stage 3" in source, "backend/Dockerfile must keep the runtime stage marker this contract anchors on"
    runtime_stage = source.split("Stage 3", 1)[-1]
    assert "ARG IDEER_UID=10001" in runtime_stage and "ARG IDEER_GID=10001" in runtime_stage, "the runtime stage must default the runtime identity to uid/gid 10001 via build args"
    assert "useradd" in runtime_stage and "groupadd" in runtime_stage, "the runtime stage must create a dedicated non-root user/group instead of running as root"
    assert "ENV HOME=/home/ideer" in runtime_stage, "the runtime stage must move HOME off /root so credential mounts and CLI tools resolve the non-root home"
    user_directives = [line.strip() for line in runtime_stage.splitlines() if line.strip().startswith("USER ")]
    assert user_directives == ["USER ideer"], f"the runtime stage must end with exactly one 'USER ideer' directive, got {user_directives!r}"


def test_dev_stage_stays_root_for_startup_uv_sync() -> None:
    """The dev stage must NOT switch users: startup-time `uv sync` writes the mounted .venv."""
    source = _DOCKERFILE.read_text(encoding="utf-8")
    dev_stage = source.split("Stage 2", 1)[-1].split("Stage 3", 1)[0]
    assert dev_stage, "backend/Dockerfile must keep the dev stage marker this contract anchors on"
    assert not [line for line in dev_stage.splitlines() if line.strip().startswith("USER ")], "the dev stage must keep running as root: its entrypoint runs `uv sync` at startup into the mounted .venv"


def test_runtime_stage_redirects_caches_to_tmp() -> None:
    """uv/npm caches must not target $HOME so any compose-level runtime uid works."""
    runtime_stage = _DOCKERFILE.read_text(encoding="utf-8").split("Stage 3", 1)[-1]
    assert "UV_CACHE_DIR" in runtime_stage, "the runtime stage must set UV_CACHE_DIR to a world-writable path (/tmp)"
    assert "NPM_CONFIG_CACHE" in runtime_stage, "the runtime stage must set NPM_CONFIG_CACHE to a world-writable path (/tmp)"


# ── Compose services run non-root ────────────────────────────────────────────


def test_prod_and_intranet_gateway_and_worker_run_non_root() -> None:
    """gateway and workflow-worker must start as the deployable runtime identity, not root."""
    for compose_path in (_PROD_COMPOSE, _INTRANET_COMPOSE):
        for service in ("gateway", "workflow-worker"):
            user = _service_user(compose_path, service)
            assert user == _NON_ROOT_USER_SPEC, f"{compose_path.name}: {service} must run as {_NON_ROOT_USER_SPEC} (deploy scripts resolve IDEER_UID/IDEER_GID; unset falls back to the image default 10001), got {user!r}"


# ── CLI credentials: default-off, opt-in overlay re-targeted ─────────────────


def test_prod_base_compose_mounts_no_cli_credentials() -> None:
    """The prod base compose must not mount ~/.claude or ~/.codex by default."""
    doc = _load_compose(_PROD_COMPOSE)
    for service, config in (doc.get("services") or {}).items():
        for volume in (config or {}).get("volumes") or []:
            text = str(volume)
            assert "/.claude" not in text and "/.codex" not in text, (
                f"{_PROD_COMPOSE.name}: {service} mounts CLI credentials by default ({text!r}); the default "
                "mount exposes the entire host CLI config dirs into the container and pins them to /root, "
                "which blocks non-root — credentials join only via the opt-in docker-compose.cli-auth.yaml "
                "overlay (issue #83 / 08-M5 remainder)"
            )


def test_only_the_cli_auth_overlay_mounts_cli_credentials() -> None:
    """Across docker/, only the opt-in overlay may mount .claude/.codex — into the non-root home."""
    offenders: dict[str, list[str]] = {}
    for path in sorted(_DOCKER_DIR.glob("docker-compose*.yaml")):
        doc = _load_compose(path)
        for service, config in (doc.get("services") or {}).items():
            for volume in (config or {}).get("volumes") or []:
                text = str(volume)
                if "/.claude" in text or "/.codex" in text:
                    offenders.setdefault(path.name, []).append(f"{service}: {text}")
    assert set(offenders) == {_CLI_AUTH_OVERLAY.name}, f"only {_CLI_AUTH_OVERLAY.name} may mount CLI credentials, found {offenders}"
    doc = _load_compose(_CLI_AUTH_OVERLAY)
    targets = [str(volume.get("target", "")) for volume in doc["services"]["gateway"]["volumes"]]
    assert any(target.endswith("/.claude") for target in targets), f"overlay must mount .claude, got {targets}"
    assert any(target.endswith("/.codex") for target in targets), f"overlay must mount .codex, got {targets}"
    for volume in doc["services"]["gateway"]["volumes"]:
        assert "/root" not in str(volume.get("target", "")), f"the credential target must leave /root (non-root HOME), got {volume!r}"
        assert volume.get("read_only") is True, f"credential mounts must stay read-only, got {volume!r}"
    header = _CLI_AUTH_OVERLAY.read_text(encoding="utf-8")
    assert "OPT-IN" in header, "the cli-auth overlay header must keep the OPT-IN declaration"


# ── DooD socket group access for non-root ────────────────────────────────────


def test_dood_overlay_grants_socket_group_access() -> None:
    """The DooD overlay must inject the host docker GID so a non-root process can read the socket."""
    doc = _load_compose(_DOOD_OVERLAY)
    expected_group = "${DEER_FLOW_DOCKER_GID:-0}"
    for service in ("gateway", "workflow-worker"):
        group_add = (doc.get("services") or {}).get(service, {}).get("group_add")
        assert group_add == [expected_group], f"{_DOOD_OVERLAY.name}: {service} must add the host docker group ({expected_group}) so the non-root runtime can read the mounted socket, got {group_add!r}"


# ── Deploy scripts: identity resolution + ownership migration ────────────────


def test_deploy_sh_resolves_runtime_identity_and_migrates_ownership() -> None:
    """deploy.sh must resolve IDEER_UID/IDEER_GID (adopt non-root owner, else 10001) and chown the data dir."""
    script = (_SCRIPTS_DIR / "deploy.sh").read_text(encoding="utf-8")
    assert "IDEER_UID" in script and "IDEER_GID" in script, "deploy.sh must resolve the runtime identity"
    assert "stat -c '" in script, "deploy.sh must read the current IDEER_HOME owner via stat"
    assert "10001" in script, "deploy.sh must fall back to the image default identity (10001)"
    assert "chown -R" in script, "deploy.sh must migrate IDEER_HOME ownership to the runtime identity"
    assert '"$IDEER_EXTENSIONS_CONFIG_PATH"' in script, "deploy.sh must include the extensions config file in the ownership migration (the gateway writes it)"


def test_deploy_intranet_seeds_runtime_identity_into_env_file() -> None:
    """deploy-intranet.sh must pin IDEER_UID/IDEER_GID into env.intranet so every command interpolates the same identity."""
    script = (_SCRIPTS_DIR / "deploy-intranet.sh").read_text(encoding="utf-8")
    assert "IDEER_UID" in script and "IDEER_GID" in script, "deploy-intranet.sh must resolve the runtime identity"
    assert 'set_env_value "IDEER_UID"' in script and 'set_env_value "IDEER_GID"' in script, (
        "deploy-intranet.sh must persist IDEER_UID/IDEER_GID into env.intranet through the upsert helper (status/logs/stop never re-resolve, and an explicit override must stick)"
    )
    assert "chown -R" in script, "deploy-intranet.sh must migrate the runtime data dir ownership"
    assert "stat -c '" in script, "deploy-intranet.sh must read the current data-dir owner via stat"


def test_deploy_scripts_detect_the_docker_socket_gid_for_the_dood_overlay() -> None:
    """Every script that appends the DooD overlay must export DEER_FLOW_DOCKER_GID in its aio branch."""
    for name, aio_gate in (
        ("deploy.sh", 'if [ "$sandbox_mode" = "aio" ]; then'),
        ("docker.sh", 'if [ "$sandbox_mode" = "aio" ]; then'),
        ("deploy-intranet.sh", '"$(detect_sandbox_mode)" = "aio" ]'),
    ):
        script = (_SCRIPTS_DIR / name).read_text(encoding="utf-8")
        assert "DEER_FLOW_DOCKER_GID" in script, f"{name} must resolve the host docker GID for the DooD overlay's group_add"
        assert "stat -c %g" in script, f"{name} must read the socket GID via stat"
        # Both index() calls search from the aio gate: the GID export and the
        # overlay append must live inside that branch — a group-less overlay
        # would silently deny the non-root runtime socket access.
        gate = script.index(aio_gate)
        script.index("docker-compose.dood.yaml", gate)
        script.index("DEER_FLOW_DOCKER_GID", gate)


# ── Real `docker compose config` assertion (issue #83 acceptance criterion) ──
# The YAML-parse tests above pin the source files; this test pins the MERGED
# result — base + overlay interpolation and volume merging are exactly the
# transformations raw-file parsing cannot see. Skipped where the docker
# compose CLI is unavailable (it needs no daemon).

_COMPOSE_BIN = shutil.which("docker")
_compose_config_skipif = pytest.mark.skipif(
    _COMPOSE_BIN is None,
    reason="docker compose CLI not available",
)

_PROD_ENV = {
    "IDEER_HOME": "/tmp/ideer-non-root-contract/.deer-flow",
    "IDEER_CONFIG_PATH": "/tmp/ideer-non-root-contract/config.yaml",
    "IDEER_EXTENSIONS_CONFIG_PATH": "/tmp/ideer-non-root-contract/extensions_config.json",
    "IDEER_REPO_ROOT": str(_REPO_ROOT),
    "BETTER_AUTH_SECRET": "contract-placeholder",
    "IDEER_INTERNAL_AUTH_TOKEN": "contract-placeholder",
}


def _stage_compose_project(tmp_path: Path) -> Path:
    """Copy the compose set into a temp checkout with the local env files it requires.

    ``docker-compose.yaml`` declares ``env_file: ../.env`` and ``../frontend/.env``;
    those files are untracked local configuration, so a clean checkout (CI included)
    has neither and ``docker compose config`` refuses to run. Staging a throwaway
    project keeps the merged-config assertions executable without writing into the
    repository root.
    """
    root = tmp_path / "compose-project"
    (root / "docker").mkdir(parents=True)
    (root / "frontend").mkdir()
    for name in (
        "docker-compose.yaml",
        "docker-compose.intranet.yaml",
        "docker-compose.dood.yaml",
        "docker-compose.cli-auth.yaml",
    ):
        shutil.copy2(_DOCKER_DIR / name, root / "docker" / name)
    (root / ".env").write_text("# contract placeholder\n", encoding="utf-8")
    (root / "frontend" / ".env").write_text("# contract placeholder\n", encoding="utf-8")
    return root


def _merged_config(
    *compose_files: str,
    extra_env: dict[str, str] | None = None,
    project_root: Path | None = None,
) -> dict:
    env = {**os.environ, **_PROD_ENV, **(extra_env or {})}
    docker_dir = project_root / "docker" if project_root is not None else _DOCKER_DIR
    command = [_COMPOSE_BIN, "compose", "-p", "ideer-contract"]
    for name in compose_files:
        command += ["-f", str(docker_dir / name)]
    result = subprocess.run(
        [*command, "config"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, f"docker compose config failed: {result.stderr}"
    return yaml.safe_load(result.stdout)


@_compose_config_skipif
def test_compose_config_merged_prod_runs_gateway_and_worker_non_root(tmp_path: Path) -> None:
    """Merged prod compose (no overlays) starts both services as 10001:10001 with no credential mounts."""
    doc = _merged_config("docker-compose.yaml", project_root=_stage_compose_project(tmp_path))
    for service in ("gateway", "workflow-worker"):
        assert doc["services"][service]["user"] == "10001:10001", f"merged prod config must run {service} as the image-default non-root identity"
        for volume in doc["services"][service]["volumes"]:
            text = str(volume.get("target", "") if isinstance(volume, dict) else volume)
            assert "/root" not in text, f"merged prod config must not mount anything under /root, got {text}"


@_compose_config_skipif
def test_compose_config_merged_dood_overlay_carries_the_socket_group(tmp_path: Path) -> None:
    """With the DooD overlay, gateway/workflow-worker gain the socket group and keep the non-root user."""
    doc = _merged_config(
        "docker-compose.yaml",
        "docker-compose.dood.yaml",
        extra_env={"DEER_FLOW_DOCKER_GID": "998"},
        project_root=_stage_compose_project(tmp_path),
    )
    for service in ("gateway", "workflow-worker"):
        service_config = doc["services"][service]
        assert service_config["user"] == "10001:10001"
        assert service_config["group_add"] == ["998"], f"merged DooD config must pass DEER_FLOW_DOCKER_GID to {service} group_add, got {service_config.get('group_add')!r}"


@_compose_config_skipif
def test_compose_config_merged_cli_auth_overlay_targets_the_non_root_home(tmp_path: Path) -> None:
    """With the cli-auth overlay, credentials land under /home/ideer (read-only), never /root."""
    doc = _merged_config(
        "docker-compose.yaml",
        "docker-compose.cli-auth.yaml",
        project_root=_stage_compose_project(tmp_path),
    )
    mounts = [volume for volume in doc["services"]["gateway"]["volumes"] if isinstance(volume, dict)]
    cred_targets = [volume["target"] for volume in mounts if volume["target"].endswith(("/.claude", "/.codex"))]
    assert sorted(cred_targets) == ["/home/ideer/.claude", "/home/ideer/.codex"], f"merged cli-auth config must mount credentials at the non-root home, got {cred_targets}"


@_compose_config_skipif
def test_compose_config_merged_intranet_resolves_the_runtime_identity(tmp_path: Path) -> None:
    """The intranet compose interpolates user from the env-file environment like deploy-intranet.sh runs it."""
    runtime_dir = tmp_path / "runtime"
    runtime_dir.mkdir()
    for name in ("config.yaml", "extensions_config.json", ".env", "frontend.env"):
        (runtime_dir / name).touch()
    intranet_env = {
        **_PROD_ENV,
        "PORT": "2026",
        "IDEER_HOME": str(runtime_dir / "data"),
        "IDEER_CONFIG_PATH": str(runtime_dir / "config.yaml"),
        "IDEER_EXTENSIONS_CONFIG_PATH": str(runtime_dir / "extensions_config.json"),
        "IDEER_ENV_FILE": str(runtime_dir / ".env"),
        "IDEER_FRONTEND_ENV_FILE": str(runtime_dir / "frontend.env"),
        "IDEER_GATEWAY_IMAGE": "ideer-gateway:contract",
        "IDEER_FRONTEND_IMAGE": "ideer-frontend:contract",
        "NGINX_IMAGE": "nginx:1.31.2-alpine",
        "IDEER_UID": "4321",
        "IDEER_GID": "4321",
    }
    doc = _merged_config("docker-compose.intranet.yaml", extra_env=intranet_env)
    for service in ("gateway", "workflow-worker"):
        assert doc["services"][service]["user"] == "4321:4321", f"merged intranet config must run {service} as the env-resolved runtime identity"
