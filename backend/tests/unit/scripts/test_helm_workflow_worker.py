"""Contract tests for the Helm workflow-worker Deployment workload (Issue #256)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[4]
CHART = REPO_ROOT / "deploy" / "helm" / "deer-flow"
VALUES_PATH = CHART / "values.yaml"
TEMPLATE_PATH = CHART / "templates" / "workflow-worker-deployment.yaml"


def _render_chart(*settings: str) -> list[dict]:
    helm = shutil.which("helm")
    if helm is None:
        pytest.skip("helm is unavailable")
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
    # Scheduling knobs so operators on ReadWriteMany / multi-node clusters can
    # override the default RWO co-location affinity.
    assert worker.get("affinity") == {}
    assert worker.get("nodeSelector") == {}
    assert worker.get("tolerations") == []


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


def test_helm_workflow_worker_template_colocates_with_gateway_on_rwo_home() -> None:
    """Default-enabled workflow-worker shares the home PVC with gateway.

    With persistence.home.accessMode ReadWriteOnce (the default), the
    scheduler must co-locate the worker with a gateway Pod on the same node
    or the volume attach controller deadlocks the worker in ContainerCreating
    with Multi-Attach. An explicit workflowWorker.affinity overrides the
    default, and nodeSelector/tolerations must be renderable.
    """
    text = TEMPLATE_PATH.read_text(encoding="utf-8")
    assert ".Values.persistence.home.enabled" in text
    assert ".Values.persistence.home.accessMode" in text
    assert '"ReadWriteOnce"' in text
    assert "podAffinity:" in text
    assert "requiredDuringSchedulingIgnoredDuringExecution" in text
    assert "topologyKey: kubernetes.io/hostname" in text
    assert "app.kubernetes.io/component: gateway" in text
    assert ".Values.workflowWorker.affinity" in text
    assert ".Values.workflowWorker.nodeSelector" in text
    assert ".Values.workflowWorker.tolerations" in text


def _workflow_worker_deployment(documents: list[dict]) -> dict:
    deployments = [d for d in documents if d.get("kind") == "Deployment" and d["metadata"]["name"].endswith("-workflow-worker")]
    assert len(deployments) == 1
    return deployments[0]


def test_helm_rendered_workflow_worker() -> None:
    documents = _render_chart()
    deployments = [_workflow_worker_deployment(documents)]
    pod_spec = deployments[0]["spec"]["template"]["spec"]
    container = next(c for c in pod_spec["containers"] if c["name"] == "workflow-worker")
    env = {item["name"]: item for item in container["env"]}
    assert env["WORKFLOW_WORKER_ID"]["valueFrom"]["fieldRef"]["fieldPath"] == "metadata.name"
    assert "exec uv run --no-sync python -m app.workflow_worker" in " ".join(container["args"])
    assert "readinessProbe" in container
    assert "livenessProbe" in container


def test_helm_rendered_workflow_worker_colocates_with_gateway_by_default() -> None:
    pod_spec = _workflow_worker_deployment(_render_chart())["spec"]["template"]["spec"]
    pod_affinity = (pod_spec.get("affinity") or {}).get("podAffinity") or {}
    terms = pod_affinity.get("requiredDuringSchedulingIgnoredDuringExecution") or []
    assert len(terms) == 1, f"default RWO home must pin workflow-worker to a gateway node, got affinity={pod_spec.get('affinity')!r}"
    assert terms[0]["podAffinityTerm"]["topologyKey"] == "kubernetes.io/hostname"
    assert terms[0]["podAffinityTerm"]["labelSelector"]["matchLabels"]["app.kubernetes.io/component"] == "gateway"


def test_helm_rendered_workflow_worker_needs_no_affinity_on_rwx_home() -> None:
    pod_spec = _workflow_worker_deployment(_render_chart("persistence.home.accessMode=ReadWriteMany"))["spec"]["template"]["spec"]
    assert not (pod_spec.get("affinity") or {}).get("podAffinity"), "ReadWriteMany home attaches on any node, so no gateway co-location affinity is needed"
