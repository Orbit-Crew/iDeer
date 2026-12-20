"""Regression anchors: run-skill-view GC sweeps must keep filesystem I/O off the loop.

The sweep scans ``resources/run-skill-views``, re-stats orphan candidates and
removes trees (``safe_remove_tree``); the terminal-event cleanup path likewise
offloads removal. Running the real sweep under the strict Blockbuster gate
proves no synchronous filesystem call runs on the asyncio event loop.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import pytest
from blockbuster import BlockingError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from support.detectors.blocking_io_runtime import detect_blocking_io_strict

from app.agentplatform.resources import run_skill_views
from app.agentplatform.resources.canonical_sandbox import canonical_run_key
from app.agentplatform.resources.run_skill_views import (
    RunSkillViewGcSettings,
    RunSkillViewLifecycle,
    view_path,
    view_root,
)
from deerflow.persistence.base import Base

pytestmark = [pytest.mark.asyncio, pytest.mark.allow_blocking_io]

_NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)


def _make_view(base_dir, run_id: str, age_seconds: float) -> None:
    view = view_path(base_dir, run_id)
    (view / "custom").mkdir(parents=True)
    (view / "SKILL.md").write_bytes(b"# frozen\n")
    os.chmod(view / "SKILL.md", 0o444)
    os.chmod(view / "custom", 0o555)
    os.chmod(view, 0o555)
    timestamp = _NOW.timestamp() - age_seconds
    os.utime(view, (timestamp, timestamp))


def _make_staging(base_dir, run_id: str, age_seconds: float) -> None:
    staging = view_root(base_dir) / f".{canonical_run_key(run_id)}-abcd"
    staging.mkdir(parents=True)
    (staging / "partial.md").write_bytes(b"partial\n")
    os.chmod(staging, 0o555)
    timestamp = _NOW.timestamp() - age_seconds
    os.utime(staging, (timestamp, timestamp))


@pytest.mark.asyncio
async def test_run_skill_view_sweep_offloads_filesystem_io(tmp_path) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'gc.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    orphan_id = str(uuid.uuid4())
    _make_view(tmp_path, orphan_id, 2 * 86400)
    _make_staging(tmp_path, str(uuid.uuid4()), 2 * 3600)

    class _UnboundGuard:
        def is_scope_bound(self, scope: str, user_id: str | None = None) -> bool:
            return False

        def is_run_bound(self, run_key: str, *, user_id: str | None = None) -> bool:
            return False

    lifecycle = RunSkillViewLifecycle(
        base_dir=tmp_path,
        session_factory=session_factory,
        guard=_UnboundGuard(),
        settings_getter=lambda: RunSkillViewGcSettings(),
        clock=lambda: _NOW,
    )
    try:
        with detect_blocking_io_strict():
            report = await lifecycle.sweep()
        assert report.removed_orphans == 1
        assert report.removed_staging == 1
        assert not view_path(tmp_path, orphan_id).exists()
        assert not any(name.startswith(".") for name in os.listdir(view_root(tmp_path)))
    finally:
        await engine.dispose()


async def test_run_skill_view_scan_helper_is_blocking_io_when_called_on_loop(tmp_path) -> None:
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id, 86400)
    root = view_root(tmp_path)
    with pytest.raises(BlockingError):
        with detect_blocking_io_strict():
            run_skill_views._scan_view_root(root, _NOW.timestamp())


@pytest.mark.asyncio
async def test_run_skill_view_cleanup_thread_offloads_removal(tmp_path) -> None:
    import app.agentplatform.audit_model  # noqa: F401
    import app.agentplatform.rbac_models  # noqa: F401
    import deerflow.persistence.models  # noqa: F401
    from deerflow.persistence.run.model import RunRow

    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'thread.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    run_id = str(uuid.uuid4())
    async with session_factory() as session:
        session.add(RunRow(run_id=run_id, thread_id="thread-1", status="success", user_id="user-1", operation_kind="run"))
        await session.commit()
    _make_view(tmp_path, run_id, 60)

    class _UnboundGuard:
        def is_scope_bound(self, scope: str, user_id: str | None = None) -> bool:
            return False

    lifecycle = RunSkillViewLifecycle(
        base_dir=tmp_path,
        session_factory=session_factory,
        guard=_UnboundGuard(),
        settings_getter=lambda: RunSkillViewGcSettings(),
        clock=lambda: _NOW,
    )
    try:
        with detect_blocking_io_strict():
            report = await lifecycle.cleanup_thread("thread-1")
        assert report.removed_run_ids == (run_id,)
        assert not view_path(tmp_path, run_id).exists()
    finally:
        await engine.dispose()
