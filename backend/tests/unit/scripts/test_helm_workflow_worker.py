"""Contract tests for the Helm workflow-worker Deployment workload (Issue #256)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
CHART = REPO_ROOT / "deploy" / "helm" / "deer-flow"
VALUES_PATH = CHART / "values.yaml"
TEMPLATE_PATH = CHART / "templates" / "workflow-worker-deployment.yaml"


def _render_chart_if_available(*settings: str) -> list[dict] | None:
    helm = shutil.which("helm")
    if helm is None:
        return None
    command = [helm, "template", "deer-flow", str(CHART)]
    for setting in settings:
        command.extend(["--set", setting])
    rendered = subprocess.run(command, check=True, capture_output=True, text=True).stdout
    return [doc for doc in yaml.safe_load_all(rendered) if isinstance(doc, dict)]


def test_helm_values_declare_workflow_worker_defaults() -> None:
    values = yaml.safe_load(VALUES_PATH.read_text(encoding="utf-8"))
    worker = values.get("workflowWorker")
    assert isinstance(worker, dict), "values.yaml must configure workflowWorker"
    assert worker.get("enabled") is True
    assert worker.get("replicas") == 1
    assert worker.get("terminationGracePeriodSeconds", 0) >= 30
    assert "requests" in worker["resources"]
    assert "limits" in worker["resources"]


def test_helm_workflow_worker_template_defines_safe_replica_workload() -> None:
    assert TEMPLATE_PATH.is_file(), f"missing Helm workflow-worker template: {TEMPLATE_PATH}"
    text = TEMPLATE_PATH.read_text(encoding="utf-8")

    assert ".Values.workflowWorker.enabled" in text
    assert "kind: Deployment" in text
    assert "app.kubernetes.io/component: workflow-worker" in text
    assert "exec uv run --no-sync python -m app.workflow_worker" in text
    # Unique per-replica lease owner via Pod name Downward API (no static collision).
    assert "name: WORKFLOW_WORKER_ID" in text
    assert "fieldPath: metadata.name" in text
    assert 'value: "workflow-worker"' not in text
    # Process-level probes without external binaries (no pgrep/curl in runtime image).
    non_comment_text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert "readinessProbe:" in non_comment_text
    assert "livenessProbe:" in non_comment_text
    assert "pgrep" not in non_comment_text
    assert "app.workflow_worker" in non_comment_text
    assert "\x00" not in non_comment_text
    assert 'b"-m" + bytes([0]) + b"app.workflow_worker"' in non_comment_text
    # Non-root security context and config/extensions/home/skills mounts.
    assert "runAsNonRoot: true" in text
    assert "allowPrivilegeEscalation: false" in text
    assert "init-extensions" in text
    assert "DEER_FLOW_EXTENSIONS_CONFIG_PATH" in text
    assert "DATABASE_URL" in text
    assert "DEER_FLOW_STREAM_BRIDGE_REDIS_URL" in text
    assert "PROVISIONER_API_KEY" in text
    assert "resources:" in text


def test_helm_rendered_workflow_worker_when_helm_available() -> None:
    documents = _render_chart_if_available()
    if documents is None:
        return
    deployments = [d for d in documents if d.get("kind") == "Deployment" and d["metadata"]["name"].endswith("-workflow-worker")]
    assert len(deployments) == 1
    pod_spec = deployments[0]["spec"]["template"]["spec"]
    container = next(c for c in pod_spec["containers"] if c["name"] == "workflow-worker")
    env = {item["name"]: item for item in container["env"]}
    assert env["WORKFLOW_WORKER_ID"]["valueFrom"]["fieldRef"]["fieldPath"] == "metadata.name"
    assert "exec uv run --no-sync python -m app.workflow_worker" in " ".join(container["args"])
    assert "readinessProbe" in container
    assert "livenessProbe" in container
