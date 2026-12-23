"""T3: workflow terminal-event single-path run-skill-view cleanup."""

from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
import app.agentplatform.rbac_models  # noqa: F401 - register users_ext for audit FK
import deerflow.persistence.models  # noqa: F401 - register run/workflow tables
from app.agentplatform.resources.canonical_sandbox import canonical_sandbox_scope
from app.agentplatform.resources.run_skill_views import (
    WORKFLOW_RUN_KIND,
    RunSkillViewGcSettings,
    RunSkillViewLifecycle,
    view_path,
)
from app.agentplatform.workflows.v2.store import WorkflowV2Store
from app.workflow_worker import entrypoint
from deerflow.persistence.base import Base
from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow


class _RecordingGuard:
    def __init__(self, *, bound_scopes: frozenset[str] = frozenset()) -> None:
        self.bound_scopes = bound_scopes
        self.calls: list[tuple[str, str | None]] = []

    def is_scope_bound(self, scope: str, user_id: str | None = None) -> bool:
        self.calls.append((scope, user_id))
        return scope in self.bound_scopes


@pytest_asyncio.fixture
async def session_factory(tmp_path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'workflow-events.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
def store(session_factory) -> WorkflowV2Store:
    return WorkflowV2Store(session_factory)


def _make_view(base_dir, run_id: str):
    view = view_path(base_dir, run_id)
    (view / "custom").mkdir(parents=True)
    (view / "SKILL.md").write_text("# frozen workflow skill\n", encoding="utf-8")
    os.chmod(view / "SKILL.md", 0o444)
    os.chmod(view / "custom", 0o555)
    os.chmod(view, 0o555)
    return view


async def _seed_workflow_run(session_factory, run_id: str, status: str, created_by: str = "user-1") -> None:
    async with session_factory() as db:
        db.add(
            WorkflowV2RunRow(
                run_id=run_id,
                workflow_name="wf",
                definition_version=1,
                status=status,
                created_by=created_by,
                checkpoint_thread_id=f"wf-{run_id}",
            )
        )
        await db.commit()


def _lifecycle(tmp_path, session_factory, *, guard=None) -> RunSkillViewLifecycle:
    return RunSkillViewLifecycle(
        base_dir=tmp_path,
        session_factory=session_factory,
        guard=guard if guard is not None else _RecordingGuard(),
        settings_getter=lambda: RunSkillViewGcSettings(),
    )


class _FakeWriter:
    instances: list[_FakeWriter] = []

    def __init__(self, resolver, log_root) -> None:
        self.resolver = resolver
        self.log_root = log_root
        self.events: list[object] = []
        self.finalized: list[str] = []
        type(self).instances.append(self)

    async def on_event(self, event) -> None:
        self.events.append(event)

    async def finalize(self, store, run) -> None:
        self.finalized.append(run.run_id)


@pytest.fixture(autouse=True)
def _patch_writer(monkeypatch):
    _FakeWriter.instances.clear()
    monkeypatch.setattr(entrypoint, "RunRecordWriter", _FakeWriter)
    monkeypatch.setattr(entrypoint, "make_host_resolver", lambda *args, **kwargs: object())


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["completed", "cancelled"])
async def test_record_sink_reclaims_completed_and_cancelled_workflow_views(
    tmp_path,
    session_factory,
    store,
    status: str,
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_workflow_run(session_factory, run_id, status)
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)
    sink = entrypoint.build_record_sink(store, lifecycle)
    run = SimpleNamespace(run_id=run_id, status=status, created_by="user-1")

    await sink(run, None)

    assert not view_path(tmp_path, run_id).exists()
    assert _FakeWriter.instances
    assert _FakeWriter.instances[0].finalized == [run_id]


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["failed", "paused", "queued", "running"])
async def test_record_sink_keeps_non_reclaimable_workflow_views(
    tmp_path,
    session_factory,
    store,
    status: str,
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_workflow_run(session_factory, run_id, status)
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)
    sink = entrypoint.build_record_sink(store, lifecycle)
    run = SimpleNamespace(run_id=run_id, status=status, created_by="user-1")

    await sink(run, None)

    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_record_sink_cleanup_observes_provider_guard(tmp_path, session_factory, store) -> None:
    run_id = str(uuid.uuid4())
    await _seed_workflow_run(session_factory, run_id, "completed")
    _make_view(tmp_path, run_id)
    bound_scope = canonical_sandbox_scope(run_id, run_id)
    guard = _RecordingGuard(bound_scopes=frozenset({bound_scope}))
    lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)
    sink = entrypoint.build_record_sink(store, lifecycle)
    run = SimpleNamespace(run_id=run_id, status="completed", created_by="user-1")

    await sink(run, None)

    assert view_path(tmp_path, run_id).exists()
    assert bound_scope in {scope for scope, _user in guard.calls}


@pytest.mark.asyncio
async def test_record_sink_isolates_cleanup_failures(tmp_path, session_factory, store) -> None:
    run_id = str(uuid.uuid4())
    await _seed_workflow_run(session_factory, run_id, "completed")
    _make_view(tmp_path, run_id)
    lifecycle = SimpleNamespace(cleanup_terminal_run=AsyncMock(side_effect=RuntimeError("cleanup failed")))
    sink = entrypoint.build_record_sink(store, lifecycle)
    run = SimpleNamespace(run_id=run_id, status="completed", created_by="user-1")

    await sink(run, None)

    lifecycle.cleanup_terminal_run.assert_awaited_once()


@pytest.mark.asyncio
async def test_submit_command_cancel_notifies_store_sink(session_factory, store) -> None:
    await store.create_run("run-cancel-cmd", "wf", 1, {}, "user-1")
    notifications: list[tuple[str, str | None]] = []

    async def sink(run, event) -> None:
        notifications.append((run.status, None if event is None else event.event_type))

    store.event_sink = sink
    await store.submit_command("cmd-cancel", "run-cancel-cmd", "cancel", {}, "user-1")

    assert notifications == [("cancelled", None)]


@pytest.mark.asyncio
async def test_cancel_legacy_run_notifies_store_sink(session_factory, store) -> None:
    await store.create_paused_run("run-cancel-legacy", "wf", 1, {}, "user-1")
    notifications: list[str] = []

    async def sink(run, _event) -> None:
        notifications.append(run.status)

    store.event_sink = sink
    assert await store.cancel_legacy_run("run-cancel-legacy", status="cancelled", reason_code="legacy_run_terminated") is True

    assert notifications == ["cancelled"]


@pytest.mark.asyncio
async def test_run_worker_wires_provider_guarded_lifecycle_into_event_sink(
    tmp_path,
    session_factory,
    monkeypatch,
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_workflow_run(session_factory, run_id, "completed")
    _make_view(tmp_path, run_id)

    config = SimpleNamespace(
        database=SimpleNamespace(backend="sqlite"),
    )
    store = WorkflowV2Store(session_factory)

    class _RecordingWorker:
        def __init__(self, worker_store, execute, worker_id, **kwargs) -> None:
            self.store = worker_store

        async def run_forever(self) -> None:
            await self.store.event_sink(SimpleNamespace(run_id=run_id, status="completed", created_by="user-1"), None)

    monkeypatch.setattr(entrypoint, "get_app_config", lambda: config)
    # Item 71 (PATCH-004 retirement): the worker reads the durable-workflow
    # lease limits through the enterprise config loader; patch the seam.
    monkeypatch.setattr(
        entrypoint,
        "get_workflow_runtime_config",
        lambda: SimpleNamespace(lease_seconds=30, heartbeat_seconds=10, max_attempts=3),
    )
    monkeypatch.setattr(entrypoint, "init_engine_from_config", AsyncMock())
    monkeypatch.setattr(entrypoint, "get_session_factory", lambda: session_factory)
    monkeypatch.setattr(entrypoint, "close_engine", AsyncMock())
    monkeypatch.setattr(entrypoint, "WorkflowV2Store", lambda _sf: store)
    monkeypatch.setattr(entrypoint, "WorkflowWorker", _RecordingWorker)
    monkeypatch.setattr("deerflow.config.paths.get_paths", lambda: SimpleNamespace(base_dir=tmp_path))
    bound_scope = canonical_sandbox_scope(run_id, run_id)
    provider = SimpleNamespace(is_thread_bound=lambda identity, user_id=None: identity == bound_scope)
    monkeypatch.setattr("deerflow.sandbox.sandbox_provider.get_initialized_sandbox_provider", lambda: provider)

    await entrypoint.run_worker()

    # The worker process's provider owns a live binding for this workflow scope,
    # so the completed run's view is retained (fail-closed guard).
    assert view_path(tmp_path, run_id).exists()
    assert store.event_sink is not None


@pytest.mark.asyncio
async def test_workflow_lifecycle_enforce_grace_false_removes_cancelled_view(
    tmp_path,
    session_factory,
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_workflow_run(session_factory, run_id, "cancelled")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    result = await lifecycle.cleanup_terminal_run(run_id, WORKFLOW_RUN_KIND, "cancelled", enforce_grace=False)

    assert result.action.value == "remove"
    assert not view_path(tmp_path, run_id).exists()
