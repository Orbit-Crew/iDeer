"""T3: Chat terminal-event and orphan-recovery run-skill-view cleanup."""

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
from app.agentplatform.resources.run_skill_views import (
    CHAT_RUN_KIND,
    RunSkillViewGcSettings,
    RunSkillViewLifecycle,
    view_path,
)
from app.gateway import deps
from deerflow.persistence.base import Base
from deerflow.persistence.run.model import RunRow
from deerflow.runtime import RunStatus, ThreadOperationKind


class _RecordingGuard:
    def __init__(self, *, bound_scopes: frozenset[str] = frozenset(), raise_on_call: bool = False) -> None:
        self.bound_scopes = bound_scopes
        self.raise_on_call = raise_on_call
        self.calls: list[tuple[str, str | None]] = []

    def is_scope_bound(self, scope: str, user_id: str | None = None) -> bool:
        self.calls.append((scope, user_id))
        if self.raise_on_call:
            raise RuntimeError("sandbox guard unavailable")
        return scope in self.bound_scopes


@pytest_asyncio.fixture
async def session_factory(tmp_path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'events.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _make_view(base_dir, run_id: str):
    view = view_path(base_dir, run_id)
    (view / "custom").mkdir(parents=True)
    (view / "SKILL.md").write_text("# frozen skill\n", encoding="utf-8")
    os.chmod(view / "SKILL.md", 0o444)
    os.chmod(view / "custom", 0o555)
    os.chmod(view, 0o555)
    return view


async def _seed_run(session_factory, run_id: str, thread_id: str, status: str, *, operation_kind: str = "run") -> None:
    async with session_factory() as db:
        db.add(RunRow(run_id=run_id, thread_id=thread_id, status=status, user_id="user-1", operation_kind=operation_kind))
        await db.commit()


def _lifecycle(tmp_path, session_factory, *, guard=None) -> RunSkillViewLifecycle:
    return RunSkillViewLifecycle(
        base_dir=tmp_path,
        session_factory=session_factory,
        guard=guard if guard is not None else _RecordingGuard(),
        settings_getter=lambda: RunSkillViewGcSettings(),
    )


def _request_with_state(tmp_path, session_factory, monkeypatch, *, scheduled=None, lifecycle=None):
    state = SimpleNamespace(
        run_events_config=None,
        checkpoint_channel_mode="full",
        checkpoint_snapshot_frequency=None,
        extensions=None,
        mcp_task_repo=None,
        scheduled_task_service=scheduled,
        run_skill_view_lifecycle=lifecycle if lifecycle is not None else _lifecycle(tmp_path, session_factory),
    )
    request = SimpleNamespace(app=SimpleNamespace(state=state))
    monkeypatch.setattr(deps, "get_checkpointer", lambda _request: SimpleNamespace())
    monkeypatch.setattr(deps, "get_store", lambda _request: None)
    monkeypatch.setattr(deps, "get_run_event_store", lambda _request: None)
    monkeypatch.setattr(deps, "get_thread_store", lambda _request: SimpleNamespace())
    monkeypatch.setattr(deps, "get_config", lambda: SimpleNamespace())
    return request


def _record(run_id: str, thread_id: str, status: RunStatus, *, operation_kind: ThreadOperationKind = ThreadOperationKind.run):
    return SimpleNamespace(
        run_id=run_id,
        thread_id=thread_id,
        status=status,
        operation_kind=operation_kind,
        user_id="user-1",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [RunStatus.success, RunStatus.error, RunStatus.timeout])
async def test_on_run_completed_reclaims_terminal_chat_view(
    tmp_path,
    session_factory,
    monkeypatch,
    status: RunStatus,
) -> None:
    run_id = str(uuid.uuid4())
    thread_id = "thread-event"
    await _seed_run(session_factory, run_id, thread_id, status.value)
    _make_view(tmp_path, run_id)
    scheduled = SimpleNamespace(handle_run_completion=AsyncMock())
    request = _request_with_state(tmp_path, session_factory, monkeypatch, scheduled=scheduled)

    ctx = deps.get_run_context(request)
    await ctx.on_run_completed(_record(run_id, thread_id, status))

    scheduled.handle_run_completion.assert_awaited_once()
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [RunStatus.interrupted, RunStatus.running, RunStatus.pending])
async def test_on_run_completed_keeps_interrupted_and_active_views(
    tmp_path,
    session_factory,
    monkeypatch,
    status: RunStatus,
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-keep", status.value)
    _make_view(tmp_path, run_id)
    scheduled = SimpleNamespace(handle_run_completion=AsyncMock())
    request = _request_with_state(tmp_path, session_factory, monkeypatch, scheduled=scheduled)

    ctx = deps.get_run_context(request)
    await ctx.on_run_completed(_record(run_id, "thread-keep", status))

    scheduled.handle_run_completion.assert_awaited_once()
    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_on_run_completed_skips_non_run_operation_kinds(tmp_path, session_factory, monkeypatch) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-op", "success", operation_kind="checkpoint_write")
    _make_view(tmp_path, run_id)
    scheduled = SimpleNamespace(handle_run_completion=AsyncMock())
    request = _request_with_state(tmp_path, session_factory, monkeypatch, scheduled=scheduled)

    ctx = deps.get_run_context(request)
    await ctx.on_run_completed(_record(run_id, "thread-op", RunStatus.success, operation_kind=ThreadOperationKind.checkpoint_write))

    scheduled.handle_run_completion.assert_awaited_once()
    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_on_run_completed_scheduler_failure_does_not_block_cleanup(tmp_path, session_factory, monkeypatch) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-fail-handler", "success")
    _make_view(tmp_path, run_id)
    scheduled = SimpleNamespace(handle_run_completion=AsyncMock(side_effect=RuntimeError("scheduler down")))
    request = _request_with_state(tmp_path, session_factory, monkeypatch, scheduled=scheduled)

    ctx = deps.get_run_context(request)
    await ctx.on_run_completed(_record(run_id, "thread-fail-handler", RunStatus.success))

    scheduled.handle_run_completion.assert_awaited_once()
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_on_run_completed_cleanup_failure_does_not_break_scheduler(tmp_path, session_factory, monkeypatch) -> None:
    run_id = str(uuid.uuid4())
    scheduled = SimpleNamespace(handle_run_completion=AsyncMock())
    broken_lifecycle = SimpleNamespace(cleanup_terminal_run=AsyncMock(side_effect=RuntimeError("cleanup down")))
    request = _request_with_state(tmp_path, session_factory, monkeypatch, scheduled=scheduled, lifecycle=broken_lifecycle)

    ctx = deps.get_run_context(request)
    await ctx.on_run_completed(_record(run_id, "thread-cleanup-fail", RunStatus.success))

    scheduled.handle_run_completion.assert_awaited_once()
    broken_lifecycle.cleanup_terminal_run.assert_awaited_once()


@pytest.mark.asyncio
async def test_orphan_recovery_error_records_trigger_view_cleanup(tmp_path, session_factory) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-recovered", "error")
    _make_view(tmp_path, run_id)
    app = SimpleNamespace(state=SimpleNamespace(run_skill_view_lifecycle=_lifecycle(tmp_path, session_factory)))

    await deps._cleanup_terminal_recovered_run_skill_views(
        app,
        [
            _record(run_id, "thread-recovered", RunStatus.error),
            SimpleNamespace(run_id="missing-status", thread_id="thread-x"),
        ],
    )

    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_orphan_recovery_respects_sandbox_guard(tmp_path, session_factory) -> None:
    from app.agentplatform.resources.canonical_sandbox import chat_canonical_sandbox_scope

    run_id = str(uuid.uuid4())
    thread_id = "thread-recovered-bound"
    await _seed_run(session_factory, run_id, thread_id, "error")
    _make_view(tmp_path, run_id)
    bound_scope = chat_canonical_sandbox_scope(thread_id, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory, guard=_RecordingGuard(bound_scopes=frozenset({bound_scope})))
    app = SimpleNamespace(state=SimpleNamespace(run_skill_view_lifecycle=lifecycle))

    await deps._cleanup_terminal_recovered_run_skill_views(app, [_record(run_id, thread_id, RunStatus.error)])

    assert view_path(tmp_path, run_id).exists()
    assert bound_scope in {scope for scope, _user in lifecycle._guard.calls}


def test_chat_run_kind_constant_is_stable() -> None:
    assert CHAT_RUN_KIND == "chat"
