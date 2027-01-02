from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app import workflow_worker
from app.workflow_worker.entrypoint import enforce_workflow_worker_sqlite_gate


def test_workflow_worker_uses_deerflow_runtime_config():
    """Workflow execution receives the shared DeerFlow runtime schema."""

    assert workflow_worker.get_app_config.__module__ == "deerflow.config.app_config"


def _sqlite_config():
    return SimpleNamespace(database=SimpleNamespace(backend="sqlite"))


def test_sqlite_gate_rejects_container_without_allow_flag(monkeypatch):
    monkeypatch.delenv("DEER_FLOW_ALLOW_SHARED_SQLITE", raising=False)
    with patch("app.workflow_worker.entrypoint._in_container_or_production", return_value=True), pytest.raises(RuntimeError, match="DEER_FLOW_ALLOW_SHARED_SQLITE=1"):
        enforce_workflow_worker_sqlite_gate(_sqlite_config())


def test_sqlite_gate_allows_container_with_allow_flag(monkeypatch):
    monkeypatch.setenv("DEER_FLOW_ALLOW_SHARED_SQLITE", "1")
    with patch("app.workflow_worker.entrypoint._in_container_or_production", return_value=True):
        enforce_workflow_worker_sqlite_gate(_sqlite_config())


def test_sqlite_gate_allows_local_dev():
    with patch("app.workflow_worker.entrypoint._in_container_or_production", return_value=False):
        enforce_workflow_worker_sqlite_gate(_sqlite_config())


def test_sqlite_gate_ignores_postgres_in_container():
    with patch("app.workflow_worker.entrypoint._in_container_or_production", return_value=True):
        enforce_workflow_worker_sqlite_gate(SimpleNamespace(database=SimpleNamespace(backend="postgres")))
