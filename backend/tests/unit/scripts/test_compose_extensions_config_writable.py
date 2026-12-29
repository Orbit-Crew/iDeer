"""Regression test for the writability of the mounted extensions config.

``AGENTS.md`` states that ``config.yaml`` / ``extensions_config.json`` "may be
edited at runtime via the Gateway API", and the Gateway implements exactly that
for the latter: ``PUT``/``PATCH /api/mcp/config``, the MCP enable/disable switch
in the settings UI, and the skill update route all funnel into
``atomic_write_extensions_config``.

The production compose file mounted that path read-only, so every one of those
writes failed against the shipped artifact. Two independent kernel behaviours
were involved and both are covered here plus in
``test_extensions_config_atomic_write.py``:

1. A read-only bind mount rejects the write outright.
2. Even read-write, the destination is its own mount point, and Linux refuses
   ``rename()`` over a mount point with ``EBUSY``. That half is handled by the
   in-place fallback in ``atomic_write_extensions_config``.

``config.yaml`` deliberately stays read-only: no API writes it, and the
top-level ``plugins:`` list it carries causes code to be imported, so it is
kept out of the API-writable surface on purpose.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
PROD_COMPOSE = REPO_ROOT / "docker" / "docker-compose.yaml"
INTRANET_COMPOSE = REPO_ROOT / "docker" / "docker-compose.intranet.yaml"

EXTENSIONS_CONFIG_TARGET = "/app/backend/extensions_config.json"
APP_CONFIG_TARGET = "/app/backend/config.yaml"
RUNTIME_EXTENSIONS_CONFIG_TARGET = "/app/backend/.deer-flow/extensions-config/extensions_config.json"


def _gateway_volume_for(target: str, compose_path: Path = PROD_COMPOSE) -> str:
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    volumes = compose["services"]["gateway"]["volumes"]
    matches = [str(entry) for entry in volumes if str(entry).split(":")[1:2] == [target]]
    assert len(matches) == 1, f"expected exactly one gateway mount for {target} in {compose_path.name}, got {matches}"
    return matches[0]


def _service_volumes(service: dict) -> list[str]:
    return [str(volume) for volume in service.get("volumes") or []]


def _env_map(service: dict) -> dict[str, str]:
    env: dict[str, str] = {}
    for entry in service.get("environment") or []:
        if isinstance(entry, str) and "=" in entry:
            key, value = entry.split("=", 1)
            env[key] = value
    return env


def _mount_options(volume: str) -> set[str]:
    """Return the option flags of a short-syntax ``source:target[:options]`` mount.

    Options are comma-separated, so ``ro`` can legally appear as ``ro,z`` or
    ``z,ro``. Testing the raw string for a ``:ro`` suffix would read those as
    writable and let a read-only regression through.
    """
    parts = volume.split(":")
    if len(parts) < 3:
        return set()
    return {option.strip() for option in parts[2].split(",") if option.strip()}


@pytest.mark.parametrize(
    ("volume", "expected"),
    [
        ("./src:/dst", set()),
        ("./src:/dst:ro", {"ro"}),
        ("./src:/dst:ro,z", {"ro", "z"}),
        ("./src:/dst:z,ro", {"z", "ro"}),
        ("./src:/dst:rw", {"rw"}),
    ],
)
def test_mount_options_parses_comma_separated_flags(volume: str, expected: set[str]) -> None:
    assert _mount_options(volume) == expected


def test_extensions_config_is_mounted_writable() -> None:
    # Production keeps the single-file mount at /app/backend; intranet moved
    # the config under the runtime-owned home (see
    # test_intranet_extensions_config_lives_in_runtime_owned_home).
    mount = _gateway_volume_for(EXTENSIONS_CONFIG_TARGET, PROD_COMPOSE)
    assert "ro" not in _mount_options(mount), f"the Gateway writes {EXTENSIONS_CONFIG_TARGET} at runtime, so it must not be mounted read-only: {mount}"


@pytest.mark.parametrize("compose_path", [PROD_COMPOSE, INTRANET_COMPOSE], ids=["prod", "intranet"])
def test_app_config_stays_read_only(compose_path: Path) -> None:
    mount = _gateway_volume_for(APP_CONFIG_TARGET, compose_path)
    assert "ro" in _mount_options(mount), f"no API writes {APP_CONFIG_TARGET}; it must stay read-only in {compose_path.name}: {mount}"


@pytest.mark.parametrize("service_name", ["gateway", "workflow-worker"], ids=["gateway", "workflow-worker"])
def test_intranet_extensions_config_lives_in_runtime_owned_home(service_name: str) -> None:
    """Intranet services must not mount a single file at /app/backend.

    The image owns /app/backend as 10001:10001 0755, so a non-10001 runtime
    UID cannot create the .extensions_config.json.lock file or the atomic-write
    temp file next to it. The config must instead live under the runtime-owned
    IDEER_HOME volume (like the Helm chart), where the recursive data-dir
    ownership migration covers its parent directory.
    """
    compose = yaml.safe_load(INTRANET_COMPOSE.read_text(encoding="utf-8"))
    service = compose["services"][service_name]
    volumes = _service_volumes(service)
    assert not any(volume.split(":")[1:2] == [EXTENSIONS_CONFIG_TARGET] for volume in volumes), f"intranet {service_name} must not single-file mount {EXTENSIONS_CONFIG_TARGET}: {volumes}"
    home_mounts = [volume for volume in volumes if volume.split(":")[1:2] == ["/app/backend/.deer-flow"]]
    assert len(home_mounts) == 1, f"intranet {service_name} must mount IDEER_HOME at /app/backend/.deer-flow, got {volumes}"
    assert "ro" not in _mount_options(home_mounts[0]), f"intranet {service_name} home mount must be writable: {home_mounts[0]}"
    assert home_mounts[0].split(":", 1)[0] == "${IDEER_HOME}", f"intranet {service_name} home mount must be the runtime-owned IDEER_HOME: {home_mounts[0]}"
    env = _env_map(service)
    assert env.get("DEER_FLOW_EXTENSIONS_CONFIG_PATH") == RUNTIME_EXTENSIONS_CONFIG_TARGET, f"intranet {service_name} DEER_FLOW_EXTENSIONS_CONFIG_PATH must point under the runtime home: {env}"
    assert env.get("IDEER_EXTENSIONS_CONFIG_PATH") == RUNTIME_EXTENSIONS_CONFIG_TARGET, f"intranet {service_name} IDEER_EXTENSIONS_CONFIG_PATH must point under the runtime home: {env}"


def test_deploy_intranet_migrates_extensions_config_ownership() -> None:
    script = (REPO_ROOT / "scripts" / "deploy-intranet.sh").read_text(encoding="utf-8")
    # The config now lives under the runtime data dir, so the recursive
    # migration covers its parent directory (lock + temp files); there must
    # be no separate single-file migration for the old /app/backend location.
    assert 'migrate_data_dir_ownership "$RUNTIME_DIR/data" recursive' in script
    assert 'migrate_data_dir_ownership "$RUNTIME_DIR/extensions_config.json"' not in script
    assert 'migrate_data_dir_ownership "$RUNTIME_DIR/data/extensions-config' not in script
    assert "IDEER_EXTENSIONS_CONFIG_PATH=$RUNTIME_DIR/data/extensions-config/extensions_config.json" in script
    assert '"$RUNTIME_DIR/data/extensions-config/extensions_config.json"' in script
