"""Contract tests for container release build, resource/log bounds, and sandbox tag pinning (Issue #256)."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
PINNED_SANDBOX_IMAGE = "enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox:1.11.0"


def test_release_container_workflow_builds_with_postgres_extra() -> None:
    workflow = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "container.yaml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["backend-container"]["steps"]
    build_step = next(step for step in steps if str(step.get("uses", "")).startswith("docker/build-push-action@"))
    build_args = str(build_step.get("with", {}).get("build-args", ""))
    assert "UV_EXTRAS=" in build_args
    extras_line = next(line.strip() for line in build_args.splitlines() if line.strip().startswith("UV_EXTRAS="))
    extras = {item.strip() for item in extras_line.split("=", 1)[1].split(",") if item.strip()}
    assert "postgres" in extras, f"backend release image must include postgres extra, got {build_args!r}"


@pytest.mark.parametrize(
    "compose_rel",
    [
        "docker/docker-compose.yaml",
        "docker/docker-compose.intranet.yaml",
        "docker/docker-compose-dev.yaml",
    ],
)
def test_compose_services_define_memory_and_log_rotation_bounds(compose_rel: str) -> None:
    doc = yaml.safe_load((REPO_ROOT / compose_rel).read_text(encoding="utf-8"))
    services = doc.get("services") or {}
    assert services
    for name, service in services.items():
        assert service.get("mem_limit"), f"{compose_rel}: service {name} must set mem_limit"
        logging = service.get("logging") or {}
        assert logging.get("driver") == "json-file", f"{compose_rel}: service {name} must use json-file logging driver"
        options = logging.get("options") or {}
        assert options.get("max-size"), f"{compose_rel}: service {name} must set logging.options.max-size"
        assert options.get("max-file"), f"{compose_rel}: service {name} must set logging.options.max-file"


def test_aio_sandbox_image_tag_is_pinned_consistently() -> None:
    for compose_rel in ("docker/docker-compose.yaml", "docker/docker-compose-dev.yaml"):
        doc = yaml.safe_load((REPO_ROOT / compose_rel).read_text(encoding="utf-8"))
        env = doc["services"]["provisioner"]["environment"]
        sandbox_entries = [entry for entry in env if str(entry).startswith("SANDBOX_IMAGE=")]
        assert sandbox_entries == [f"SANDBOX_IMAGE={PINNED_SANDBOX_IMAGE}"], f"{compose_rel} must pin SANDBOX_IMAGE to {PINNED_SANDBOX_IMAGE}, got {sandbox_entries}"

    provisioner_app = (REPO_ROOT / "docker" / "provisioner" / "app.py").read_text(encoding="utf-8")
    assert f'"{PINNED_SANDBOX_IMAGE}"' in provisioner_app
    assert "all-in-one-sandbox:latest" not in provisioner_app

    helm_values = yaml.safe_load((REPO_ROOT / "deploy" / "helm" / "deer-flow" / "values.yaml").read_text(encoding="utf-8"))
    assert helm_values["provisioner"]["sandboxImage"] == PINNED_SANDBOX_IMAGE
    helm_config = yaml.safe_load(helm_values["config"])
    assert helm_config["sandbox"]["image"] == PINNED_SANDBOX_IMAGE
