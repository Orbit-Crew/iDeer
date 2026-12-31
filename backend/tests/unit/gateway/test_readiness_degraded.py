"""Route-level ``failure_class`` / ``background_task_errors`` for /health/ready: 503 separates ``startup_error`` (missing snapshot/bridge) from ``degraded_dependency``, and the supervisor's ``error_count`` is observability-only."""

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.gateway.health import PROBE_NOT_CONFIGURED, PROBE_OK, PROBE_UNREACHABLE, READINESS_CHECKPOINTER_CONFIG_ATTR, READINESS_PROVISIONER_URL_ATTR
from deerflow.config.checkpointer_config import CheckpointerConfig
from deerflow.runtime import MemoryStreamBridge
from deerflow.runtime.task_supervisor import BackgroundTaskSupervisor


class _FakeConnection:
    async def execute(self, *args, **kwargs):
        return None


class _FakeEngine:
    def __init__(self, *, unreachable: bool = False):
        self._unreachable = unreachable

    def connect(self):
        @asynccontextmanager
        async def _connect():
            if self._unreachable:
                raise RuntimeError("database is down")
            yield _FakeConnection()

        return _connect()


class _FakeBridge(MemoryStreamBridge):
    supports_cross_process = True

    def __init__(self, *, result: bool = True):
        super().__init__()
        self._result = result

    async def ping(self) -> bool:
        return self._result


def _defaults():
    return {"bridge": MemoryStreamBridge(), "config": CheckpointerConfig(type="memory"), "engine": _FakeEngine()}


def _client(monkeypatch, *, supervisor=None, **overrides):
    from app.gateway.app import create_app

    app = create_app()
    state = {**_defaults(), **overrides}
    setattr(app.state, READINESS_CHECKPOINTER_CONFIG_ATTR, state["config"])
    setattr(app.state, READINESS_PROVISIONER_URL_ATTR, None)
    app.state.stream_bridge = state["bridge"]
    if supervisor is not None:
        app.state.background_task_supervisor = supervisor
    monkeypatch.setattr("app.gateway.health.get_engine", lambda: state["engine"])
    return TestClient(app)


def test_ready_with_supervisor_reports_zero_background_task_errors(monkeypatch):
    response = _client(monkeypatch, supervisor=BackgroundTaskSupervisor()).get("/health/ready")
    assert response.status_code == 200
    assert response.json()["status"] == "ready"
    assert response.json()["background_task_errors"] == 0
    assert "failure_class" not in response.json()


def test_ready_without_supervisor_keeps_existing_payload_exactly(monkeypatch):
    response = _client(monkeypatch).get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "service": "deer-flow-gateway", "database": PROBE_OK, "checkpointer": PROBE_NOT_CONFIGURED, "stream_bridge": PROBE_NOT_CONFIGURED, "provisioner": PROBE_NOT_CONFIGURED}


@pytest.mark.parametrize("overrides, probe", [({"engine": _FakeEngine(unreachable=True)}, "database"), ({"bridge": _FakeBridge(result=False)}, "stream_bridge")], ids=["database", "stream_bridge"])
def test_unreachable_external_dependency_is_degraded_dependency(monkeypatch, overrides, probe):
    response = _client(monkeypatch, **overrides).get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["failure_class"] == "degraded_dependency"
    assert body[probe] == PROBE_UNREACHABLE


@pytest.mark.parametrize("overrides, probe", [({"config": None}, "checkpointer"), ({"bridge": None}, "stream_bridge")], ids=["missing-checkpointer-snapshot", "missing-stream-bridge"])
def test_missing_startup_wiring_is_startup_error(monkeypatch, overrides, probe):
    response = _client(monkeypatch, **overrides).get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["failure_class"] == "startup_error"
    assert body[probe] == PROBE_UNREACHABLE


def test_startup_error_takes_precedence_over_degraded_dependency(monkeypatch):
    response = _client(monkeypatch, bridge=None, config=None, engine=_FakeEngine(unreachable=True)).get("/health/ready")
    assert response.status_code == 503
    assert response.json()["failure_class"] == "startup_error"


def test_supervisor_error_count_is_observability_only(monkeypatch):
    async def _fail():
        raise RuntimeError("boom")

    async def _drive(supervisor):
        supervisor.spawn(_fail(), name="doomed")
        await asyncio.sleep(0.05)
        assert supervisor.error_count == 1

    supervisor = BackgroundTaskSupervisor()
    asyncio.run(_drive(supervisor))
    response = _client(monkeypatch, supervisor=supervisor).get("/health/ready")
    assert response.status_code == 200  # errors never flip the probe verdict
    assert response.json()["background_task_errors"] == 1


def test_supervisor_error_count_reported_alongside_degraded_dependency(monkeypatch):
    response = _client(monkeypatch, engine=_FakeEngine(unreachable=True), supervisor=SimpleNamespace(error_count=3)).get("/health/ready")
    assert response.status_code == 503
    assert response.json()["failure_class"] == "degraded_dependency"
    assert response.json()["background_task_errors"] == 3
