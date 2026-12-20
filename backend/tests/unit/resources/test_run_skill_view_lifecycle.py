"""Run-scoped Skill view lifecycle: status classification, decisions, cleanup.

Covers the T2 lifecycle module surface: the pure chat/workflow status
classification tables, the ``decide_action`` decision matrix (active,
recoverable, terminal, unknown, grace, sandbox-bound, orphan and staging),
the fail-closed sandbox binding guard, and :class:`RunSkillViewLifecycle`
immediate compensation (``discard_prepared``), thread-deletion reclamation
(``cleanup_thread``) and the terminal-event cleanup seam
(``cleanup_terminal_run``). The periodic TTL sweeper (``sweep``) is T4.
"""

from __future__ import annotations

import os
import stat
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
import app.agentplatform.rbac_models  # noqa: F401 - register users_ext for audit FK
import deerflow.persistence.models  # noqa: F401 - register run/workflow tables
from app.agentplatform.resources.canonical_sandbox import canonical_run_key, canonical_sandbox_scope, chat_canonical_sandbox_scope
from app.agentplatform.resources.run_skill_views import (
    CHAT_RUN_KIND,
    WORKFLOW_RUN_KIND,
    AlwaysBoundGuard,
    ProviderSandboxBindingGuard,
    RunSkillViewGcSettings,
    RunSkillViewLifecycle,
    RunStatusClass,
    ViewAction,
    ViewStats,
    classify_chat_status,
    classify_workflow_status,
    decide_action,
    guard_is_bound,
    view_path,
    view_root,
)
from app.agentplatform.resources.storage import ResourceStorage
from deerflow.persistence.base import Base
from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow
from deerflow.persistence.run.model import RunRow

_FIXED_NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
_OLD_TERMINAL_AT = _FIXED_NOW - timedelta(days=2)
_RECENT_TERMINAL_AT = _FIXED_NOW - timedelta(minutes=5)


def _fixed_clock() -> datetime:
    return _FIXED_NOW


def _settings(**overrides: float) -> RunSkillViewGcSettings:
    defaults = {"grace_seconds": 86400.0, "orphan_grace_seconds": 86400.0, "staging_grace_seconds": 3600.0}
    defaults.update(overrides)
    return RunSkillViewGcSettings(**defaults)


class _RecordingGuard:
    """Fake :class:`SandboxBindingGuard` that records every scope queried."""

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
async def session_factory(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'lifecycle.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _make_view(base_dir: Path, run_id: str) -> Path:
    """Create a read-only view directory tree mimicking ``create_run_skill_view`` output."""

    view = view_path(base_dir, run_id)
    (view / "custom").mkdir(parents=True)
    (view / "SKILL.md").write_text("# frozen skill\n")
    (view / "custom" / "guide.md").write_text("guide\n")
    os.chmod(view / "SKILL.md", 0o444)
    os.chmod(view / "custom" / "guide.md", 0o444)
    os.chmod(view / "custom", 0o555)
    os.chmod(view, 0o555)
    return view


def _make_staging(base_dir: Path, run_id: str, suffix: str = "abcd1234") -> Path:
    key = canonical_run_key(run_id)
    staging = view_root(base_dir) / f".{key}-{suffix}"
    staging.mkdir(parents=True)
    (staging / "partial.md").write_text("partial\n")
    os.chmod(staging / "partial.md", 0o444)
    os.chmod(staging, 0o555)
    return staging


def _publish_skill(storage: ResourceStorage, root: Path, *, text: str = "# Skill\n", version: int = 1):
    resource_id = str(uuid.uuid4())
    source = root / f"source-{resource_id[:8]}"
    source.mkdir()
    (source / "SKILL.md").write_text(text)
    published = storage.publish_staged(storage.stage_directory("skill", resource_id, source), version=version)
    return resource_id, published


def _lifecycle(
    tmp_path: Path,
    session: async_sessionmaker[AsyncSession] | None,
    **overrides: object,
) -> RunSkillViewLifecycle:
    kwargs: dict[str, object] = {
        "base_dir": tmp_path,
        "session_factory": session,
        "guard": _RecordingGuard(),
        "settings_getter": _settings,
        "clock": _fixed_clock,
    }
    kwargs.update(overrides)
    return RunSkillViewLifecycle(**kwargs)  # type: ignore[arg-type]


async def _seed_run(session: async_sessionmaker[AsyncSession], run_id: str, thread_id: str, status: str, **kwargs: object) -> None:
    async with session() as db:
        db.add(RunRow(run_id=run_id, thread_id=thread_id, status=status, **kwargs))  # type: ignore[arg-type]
        await db.commit()


async def _seed_workflow_run(session: async_sessionmaker[AsyncSession], run_id: str, status: str) -> None:
    async with session() as db:
        db.add(
            WorkflowV2RunRow(
                run_id=run_id,
                workflow_name="wf",
                definition_version=1,
                status=status,
                created_by="tester",
                checkpoint_thread_id=f"ckpt-{run_id}",
            )
        )
        await db.commit()


# ---------------------------------------------------------------------------
# Status classification tables (T2 ticket: chat/workflow status matrices)
# ---------------------------------------------------------------------------


def test_classify_chat_status_active_statuses() -> None:
    assert classify_chat_status("pending") is RunStatusClass.ACTIVE
    assert classify_chat_status("running") is RunStatusClass.ACTIVE
    # StrEnum values stay log-readable strings.
    assert classify_chat_status("pending") == "active"


def test_classify_chat_status_recoverable_statuses() -> None:
    assert classify_chat_status("interrupted") is RunStatusClass.RECOVERABLE
    assert classify_chat_status("interrupted") == "recoverable"


def test_classify_chat_status_terminal_statuses() -> None:
    for status in ("success", "error", "timeout"):
        assert classify_chat_status(status) is RunStatusClass.TERMINAL, status
        assert classify_chat_status(status) == "terminal"


def test_classify_chat_status_unknown_statuses() -> None:
    for status in ("paused", "queued", "completed", "", "SUCCESS", "Running", None, 123, object()):  # type: ignore[arg-type]
        assert classify_chat_status(status) is RunStatusClass.UNKNOWN, status  # type: ignore[arg-type]
        assert classify_chat_status(status) == "unknown"  # type: ignore[arg-type]


def test_classify_workflow_status_active_statuses() -> None:
    assert classify_workflow_status("queued") is RunStatusClass.ACTIVE
    assert classify_workflow_status("running") is RunStatusClass.ACTIVE


def test_classify_workflow_status_recoverable_statuses() -> None:
    assert classify_workflow_status("paused") is RunStatusClass.RECOVERABLE


def test_classify_workflow_status_terminal_statuses() -> None:
    for status in ("completed", "failed", "cancelled"):
        assert classify_workflow_status(status) is RunStatusClass.TERMINAL, status


def test_classify_workflow_status_unknown_statuses() -> None:
    for status in ("pending", "interrupted", "success", "error", "timeout", "", None, object()):  # type: ignore[arg-type]
        assert classify_workflow_status(status) is RunStatusClass.UNKNOWN, status  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# decide_action decision matrix
# ---------------------------------------------------------------------------


def test_decide_action_terminal_chat_statuses_remove_after_grace() -> None:
    settings = _settings()
    for status in ("success", "error", "timeout"):
        assert decide_action(kind=CHAT_RUN_KIND, status=status, age_seconds=86400.0, settings=settings) is ViewAction.REMOVE, status
        assert decide_action(kind=CHAT_RUN_KIND, status=status, age_seconds=86401.0, settings=settings) is ViewAction.REMOVE, status
        # Grace boundary: strictly younger than grace waits.
        assert decide_action(kind=CHAT_RUN_KIND, status=status, age_seconds=86399.0, settings=settings) is ViewAction.SKIP_GRACE, status
        # Unknown age is conservative: never remove.
        assert decide_action(kind=CHAT_RUN_KIND, status=status, age_seconds=None, settings=settings) is ViewAction.SKIP_GRACE, status


def test_decide_action_terminal_workflow_statuses_remove_after_grace() -> None:
    settings = _settings()
    for status in ("completed", "cancelled", "failed"):
        # TTL table treats every workflow terminal status uniformly. The event
        # path must not delete ``failed`` views (T3 caller policy); only the
        # TTL sweeper may reclaim them, and only after grace.
        assert decide_action(kind=WORKFLOW_RUN_KIND, status=status, age_seconds=86400.0, settings=settings) is ViewAction.REMOVE, status
        assert decide_action(kind=WORKFLOW_RUN_KIND, status=status, age_seconds=60.0, settings=settings) is ViewAction.SKIP_GRACE, status


def test_decide_action_active_statuses_skip() -> None:
    settings = _settings()
    for kind, status in (
        (CHAT_RUN_KIND, "pending"),
        (CHAT_RUN_KIND, "running"),
        (WORKFLOW_RUN_KIND, "queued"),
        (WORKFLOW_RUN_KIND, "running"),
    ):
        # Even far past grace, active runs are never reclaimed.
        assert decide_action(kind=kind, status=status, age_seconds=10_000_000.0, settings=settings) is ViewAction.SKIP_ACTIVE, (kind, status)


def test_decide_action_recoverable_statuses_skip() -> None:
    settings = _settings()
    for kind, status in ((CHAT_RUN_KIND, "interrupted"), (WORKFLOW_RUN_KIND, "paused")):
        assert decide_action(kind=kind, status=status, age_seconds=10_000_000.0, settings=settings) is ViewAction.SKIP_RECOVERABLE, (kind, status)


def test_decide_action_unknown_status_or_kind_skip() -> None:
    settings = _settings()
    assert decide_action(kind=CHAT_RUN_KIND, status=None, age_seconds=86400.0, settings=settings) is ViewAction.SKIP_UNKNOWN
    assert decide_action(kind=CHAT_RUN_KIND, status="paused", age_seconds=86400.0, settings=settings) is ViewAction.SKIP_UNKNOWN
    assert decide_action(kind="subagent", status="success", age_seconds=86400.0, settings=settings) is ViewAction.SKIP_UNKNOWN
    assert decide_action(kind=None, status=None, age_seconds=None, settings=settings) is ViewAction.SKIP_UNKNOWN  # type: ignore[arg-type]


def test_decide_action_orphan_after_grace() -> None:
    settings = _settings()
    # No DB record: orphan removal, even when the passed status is terminal.
    assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=86400.0, settings=settings, db_exists=False) is ViewAction.REMOVE_ORPHAN
    assert decide_action(kind=CHAT_RUN_KIND, status=None, age_seconds=86400.0, settings=settings, db_exists=False) is ViewAction.REMOVE_ORPHAN
    assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=86399.0, settings=settings, db_exists=False) is ViewAction.SKIP_GRACE
    assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=None, settings=settings, db_exists=False) is ViewAction.SKIP_GRACE


def test_decide_action_staging_after_grace() -> None:
    settings = _settings()
    assert decide_action(kind=CHAT_RUN_KIND, status=None, age_seconds=3600.0, settings=settings, is_staging=True) is ViewAction.REMOVE_STAGING
    assert decide_action(kind=CHAT_RUN_KIND, status=None, age_seconds=3599.0, settings=settings, is_staging=True) is ViewAction.SKIP_GRACE
    assert decide_action(kind=CHAT_RUN_KIND, status=None, age_seconds=None, settings=settings, is_staging=True) is ViewAction.SKIP_GRACE
    # Staging directories are never mounted into sandboxes, so a stale staging
    # entry is reclaimable even if some guard scope matches.
    assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=3600.0, settings=settings, is_staging=True, sandbox_bound=True) is ViewAction.REMOVE_STAGING


def test_decide_action_sandbox_bound_skips_removal() -> None:
    settings = _settings()
    # Bound views are never removed, however old they are.
    assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=10_000_000.0, settings=settings, sandbox_bound=True) is ViewAction.SKIP_SANDBOX_BOUND
    # Binding also wins over orphan reclamation (fail-closed).
    assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=10_000_000.0, settings=settings, db_exists=False, sandbox_bound=True) is ViewAction.SKIP_SANDBOX_BOUND


def test_decide_action_zero_grace_removes_immediately() -> None:
    settings = _settings(grace_seconds=0.0, orphan_grace_seconds=0.0, staging_grace_seconds=0.0)
    assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=0.0, settings=settings) is ViewAction.REMOVE
    assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=0.0, settings=settings, db_exists=False) is ViewAction.REMOVE_ORPHAN
    assert decide_action(kind=CHAT_RUN_KIND, status=None, age_seconds=0.0, settings=settings, is_staging=True) is ViewAction.REMOVE_STAGING


def test_decide_action_enforce_grace_false_skips_age_but_keeps_safety_gates() -> None:
    # Event-path immediate cleanup: a just-finished terminal view is removable
    # without waiting for the global grace, even when the age is unknown.
    settings = _settings()
    for age in (None, 0.0, 60.0):
        assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=age, settings=settings, enforce_grace=False) is ViewAction.REMOVE
        assert decide_action(kind=WORKFLOW_RUN_KIND, status="completed", age_seconds=age, settings=settings, enforce_grace=False) is ViewAction.REMOVE
        assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=age, settings=settings, db_exists=False, enforce_grace=False) is ViewAction.REMOVE_ORPHAN
    # Classification, bound-scope and unknown gates still win.
    assert decide_action(kind=CHAT_RUN_KIND, status="running", age_seconds=None, settings=settings, enforce_grace=False) is ViewAction.SKIP_ACTIVE
    assert decide_action(kind=CHAT_RUN_KIND, status="interrupted", age_seconds=None, settings=settings, enforce_grace=False) is ViewAction.SKIP_RECOVERABLE
    assert decide_action(kind=CHAT_RUN_KIND, status="paused", age_seconds=None, settings=settings, enforce_grace=False) is ViewAction.SKIP_UNKNOWN
    assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=0.0, settings=settings, sandbox_bound=True, enforce_grace=False) is ViewAction.SKIP_SANDBOX_BOUND
    # Staging still keeps its own grace.
    assert decide_action(kind=CHAT_RUN_KIND, status=None, age_seconds=0.0, settings=settings, is_staging=True, enforce_grace=False) is ViewAction.SKIP_GRACE
    # Default enforce_grace=True keeps the grace requirement.
    assert decide_action(kind=CHAT_RUN_KIND, status="success", age_seconds=0.0, settings=settings) is ViewAction.SKIP_GRACE


# ---------------------------------------------------------------------------
# Sandbox binding guard (fail-closed default)
# ---------------------------------------------------------------------------


def test_always_bound_guard_is_bound() -> None:
    guard = AlwaysBoundGuard()
    assert guard.is_scope_bound("anything") is True
    assert guard.is_scope_bound("anything", user_id="user-1") is True


def test_guard_is_bound_none_guard_fails_closed() -> None:
    assert guard_is_bound(None, "some-scope") is True


def test_guard_is_bound_exception_fails_closed(caplog: pytest.LogCaptureFixture) -> None:
    guard = _RecordingGuard(raise_on_call=True)
    with caplog.at_level("WARNING"):
        assert guard_is_bound(guard, "some-scope", user_id="user-1") is True
    assert any("some-scope" in record.getMessage() for record in caplog.records)


def test_guard_is_bound_delegates_to_guard() -> None:
    guard = _RecordingGuard(bound_scopes=frozenset({"bound-scope"}))
    assert guard_is_bound(guard, "bound-scope") is True
    assert guard_is_bound(guard, "other-scope") is False
    assert guard_is_bound(guard, "other-scope", user_id="user-1") is False
    assert guard.calls == [("bound-scope", None), ("other-scope", None), ("other-scope", "user-1")]


# ---------------------------------------------------------------------------
# RunSkillViewLifecycle construction
# ---------------------------------------------------------------------------


def test_lifecycle_defaults_and_paths(tmp_path: Path) -> None:
    lifecycle = RunSkillViewLifecycle(base_dir=tmp_path)
    assert lifecycle.base_dir == tmp_path
    assert lifecycle.views_root == tmp_path / "resources" / "run-skill-views"


def test_lifecycle_gc_settings_defaults() -> None:
    settings = RunSkillViewGcSettings()
    assert settings.grace_seconds == 86400.0
    assert settings.orphan_grace_seconds == 86400.0
    assert settings.staging_grace_seconds == 3600.0


@pytest.mark.asyncio
async def test_lifecycle_settings_getter_overrides_defaults(tmp_path: Path, session_factory: async_sessionmaker[AsyncSession]) -> None:
    # With default settings a missing row and a recent terminal_at would wait
    # for the orphan grace; a zero orphan grace reclaims it immediately, which
    # proves the injected settings getter is consulted.
    custom = _settings(grace_seconds=0.0, orphan_grace_seconds=0.0)
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory, settings_getter=lambda: custom)

    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", terminal_at=_RECENT_TERMINAL_AT)

    assert result.action is ViewAction.REMOVE_ORPHAN
    assert not view_path(tmp_path, run_id).exists()


# ---------------------------------------------------------------------------
# discard_prepared: immediate compensation
# ---------------------------------------------------------------------------


def test_discard_prepared_removes_real_view_and_staging(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    resource_id, published = _publish_skill(storage, tmp_path)
    run_id = str(uuid.uuid4())
    view = storage.create_run_skill_view(run_id, [(resource_id, 1, published.content_hash)])
    assert view.exists()
    staging = _make_staging(tmp_path, run_id)
    source_version = published.path
    source_file = source_version / "SKILL.md"
    source_mode_before = stat.S_IMODE(source_file.stat().st_mode)

    lifecycle = RunSkillViewLifecycle(base_dir=tmp_path, guard=_RecordingGuard())
    stats = lifecycle.discard_prepared(run_id)

    assert not view.exists()
    assert not staging.exists()
    assert stats.files >= 2
    assert stats.dirs >= 1
    # Frozen sources and their read-only modes are untouched.
    assert source_version.exists()
    assert stat.S_IMODE(source_file.stat().st_mode) == source_mode_before == 0o444


def test_discard_prepared_is_idempotent(tmp_path: Path) -> None:
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id)
    _make_staging(tmp_path, run_id)
    lifecycle = RunSkillViewLifecycle(base_dir=tmp_path, guard=_RecordingGuard())

    first = lifecycle.discard_prepared(run_id)
    second = lifecycle.discard_prepared(run_id)

    assert first.files > 0
    assert second == ViewStats()
    assert not view_path(tmp_path, run_id).exists()


def test_discard_prepared_leaves_other_runs_and_sources_untouched(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    resource_id, published = _publish_skill(storage, tmp_path, text="# Keep me\n")
    target_run = str(uuid.uuid4())
    other_run = str(uuid.uuid4())
    target_view = storage.create_run_skill_view(target_run, [(resource_id, 1, published.content_hash)])
    other_view = _make_view(tmp_path, other_run)
    other_staging = _make_staging(tmp_path, other_run)
    target_staging = _make_staging(tmp_path, target_run)

    lifecycle = RunSkillViewLifecycle(base_dir=tmp_path, guard=_RecordingGuard())
    lifecycle.discard_prepared(target_run)

    assert not target_view.exists()
    assert not target_staging.exists()
    assert other_view.exists()
    assert other_staging.exists()
    assert published.path.exists()


def test_discard_prepared_handles_non_uuid_run_ids(tmp_path: Path) -> None:
    run_id = "workflow-template-run-42"
    _make_view(tmp_path, run_id)
    _make_staging(tmp_path, run_id)
    lifecycle = RunSkillViewLifecycle(base_dir=tmp_path, guard=_RecordingGuard())

    stats = lifecycle.discard_prepared(run_id)

    assert stats.files > 0
    assert not view_path(tmp_path, run_id).exists()
    assert not view_root(tmp_path).joinpath(f".{canonical_run_key(run_id)}-abcd1234").exists()


def test_discard_prepared_without_existing_root_is_noop(tmp_path: Path) -> None:
    lifecycle = RunSkillViewLifecycle(base_dir=tmp_path, guard=_RecordingGuard())
    stats = lifecycle.discard_prepared(str(uuid.uuid4()))
    assert stats == ViewStats()


# ---------------------------------------------------------------------------
# cleanup_thread: thread-deletion reclamation (terminal chat views only)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cleanup_thread_removes_only_terminal_chat_views_of_the_thread(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    terminal_run = str(uuid.uuid4())
    interrupted_run = str(uuid.uuid4())
    other_thread_run = str(uuid.uuid4())
    non_run_kind = str(uuid.uuid4())
    await _seed_run(session_factory, terminal_run, "thread-1", "success")
    await _seed_run(session_factory, interrupted_run, "thread-1", "interrupted")
    await _seed_run(session_factory, other_thread_run, "thread-2", "running")
    await _seed_run(session_factory, non_run_kind, "thread-1", "success", operation_kind="workflow")
    for run_id in (terminal_run, interrupted_run, other_thread_run, non_run_kind):
        _make_view(tmp_path, run_id)

    lifecycle = _lifecycle(tmp_path, session_factory)
    report = await lifecycle.cleanup_thread("thread-1")

    assert report.thread_id == "thread-1"
    assert report.removed_run_ids == (terminal_run,)
    assert report.skipped_run_ids == (interrupted_run,)
    assert report.stats.files >= 2
    assert not view_path(tmp_path, terminal_run).exists()
    # Interrupted runs, other threads and non-chat operation kinds are kept.
    assert view_path(tmp_path, interrupted_run).exists()
    assert view_path(tmp_path, other_thread_run).exists()
    assert view_path(tmp_path, non_run_kind).exists()


@pytest.mark.asyncio
async def test_cleanup_thread_keeps_pending_and_running_runs(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    pending_run = str(uuid.uuid4())
    running_run = str(uuid.uuid4())
    await _seed_run(session_factory, pending_run, "thread-pending", "pending")
    await _seed_run(session_factory, running_run, "thread-running", "running")
    _make_view(tmp_path, pending_run)
    _make_view(tmp_path, running_run)

    lifecycle = _lifecycle(tmp_path, session_factory)
    pending_report = await lifecycle.cleanup_thread("thread-pending")
    running_report = await lifecycle.cleanup_thread("thread-running")

    assert pending_report.removed_run_ids == ()
    assert pending_report.skipped_run_ids == (pending_run,)
    assert running_report.removed_run_ids == ()
    assert running_report.skipped_run_ids == (running_run,)
    assert view_path(tmp_path, pending_run).exists()
    assert view_path(tmp_path, running_run).exists()


@pytest.mark.asyncio
async def test_cleanup_thread_does_not_filter_by_user_id(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # Thread deletion is owner-authorized at the route level; once authorized,
    # every terminal chat view of the thread is reclaimed regardless of the
    # run's user_id (the deleting caller may differ from the run owner).
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "error", user_id="other-user")
    _make_view(tmp_path, run_id)

    lifecycle = _lifecycle(tmp_path, session_factory)
    report = await lifecycle.cleanup_thread("thread-1", user_id="deleting-user")

    assert report.removed_run_ids == (run_id,)
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_thread_without_session_factory_is_noop(tmp_path: Path) -> None:
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, None)

    report = await lifecycle.cleanup_thread("thread-1")

    assert report.removed_run_ids == ()
    assert report.skipped_run_ids == ()
    assert report.stats == ViewStats()
    # No database, no file removal: the view stays for the TTL sweeper.
    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_thread_unknown_thread_is_empty_report(tmp_path: Path, session_factory: async_sessionmaker[AsyncSession]) -> None:
    lifecycle = _lifecycle(tmp_path, session_factory)
    report = await lifecycle.cleanup_thread("thread-does-not-exist")
    assert report.removed_run_ids == ()
    assert report.skipped_run_ids == ()
    assert report.stats == ViewStats()


@pytest.mark.asyncio
async def test_cleanup_thread_unbound_guard_removes_and_queries_all_scopes(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # An unbound guard lets the terminal view go, and the guard is asked about
    # every sandbox identity that may hold it (bare run/thread ids and both
    # canonical scopes).
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "success")
    _make_view(tmp_path, run_id)
    guard = _RecordingGuard()
    lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)

    report = await lifecycle.cleanup_thread("thread-1", user_id="user-1")

    assert report.removed_run_ids == (run_id,)
    assert report.skipped_run_ids == ()
    assert report.stats.files >= 2
    assert not view_path(tmp_path, run_id).exists()
    queried_scopes = {scope for scope, _user in guard.calls}
    assert queried_scopes == {
        run_id,
        "thread-1",
        canonical_sandbox_scope(run_id, run_id),
        canonical_sandbox_scope("thread-1", run_id),
        chat_canonical_sandbox_scope("thread-1", run_id),
    }
    assert {user for _scope, user in guard.calls} == {"user-1"}


@pytest.mark.asyncio
async def test_cleanup_thread_skips_terminal_views_bound_to_any_scope(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # A terminal run still bound to a live/warm sandbox must not lose its view,
    # whichever identity (chat thread id, raw run id, workflow or chat
    # canonical scope) the sandbox provider reports as bound.
    scope_builders = (
        lambda run_id, _thread_id: run_id,
        lambda _run_id, thread_id: thread_id,
        lambda run_id, _thread_id: canonical_sandbox_scope(run_id, run_id),
        lambda run_id, thread_id: canonical_sandbox_scope(thread_id, run_id),
        lambda run_id, thread_id: chat_canonical_sandbox_scope(thread_id, run_id),
    )
    for index, build_scope in enumerate(scope_builders):
        run_id = str(uuid.uuid4())
        thread_id = f"thread-bound-{index}"
        await _seed_run(session_factory, run_id, thread_id, "success")
        _make_view(tmp_path, run_id)
        guard = _RecordingGuard(bound_scopes=frozenset({build_scope(run_id, thread_id)}))
        lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)

        report = await lifecycle.cleanup_thread(thread_id)

        assert report.removed_run_ids == (), index
        assert report.skipped_run_ids == (run_id,), index
        assert report.stats == ViewStats(), index
        assert view_path(tmp_path, run_id).exists(), index


@pytest.mark.asyncio
async def test_cleanup_thread_guard_exception_fails_closed(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "success")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory, guard=_RecordingGuard(raise_on_call=True))

    report = await lifecycle.cleanup_thread("thread-1")

    assert report.removed_run_ids == ()
    assert report.skipped_run_ids == (run_id,)
    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_thread_default_guard_skips_terminal_views(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # Without an injected provider guard the fail-closed default skips every
    # terminal view; T3 wires the real provider guard.
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "success")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory, guard=None)

    report = await lifecycle.cleanup_thread("thread-1")

    assert report.removed_run_ids == ()
    assert report.skipped_run_ids == (run_id,)
    assert report.stats == ViewStats()
    assert view_path(tmp_path, run_id).exists()


# ---------------------------------------------------------------------------
# cleanup_terminal_run: terminal-event cleanup seam (skeleton wired for T3)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cleanup_terminal_run_removes_terminal_unbound_view_past_grace(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "success")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", terminal_at=_OLD_TERMINAL_AT)

    assert result.action is ViewAction.REMOVE
    assert result.stats.files > 0
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_skips_active_and_recoverable_and_unknown(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    active_run = str(uuid.uuid4())
    recoverable_run = str(uuid.uuid4())
    unknown_run = str(uuid.uuid4())
    for run_id, status in ((active_run, "running"), (recoverable_run, "interrupted"), (unknown_run, "paused")):
        await _seed_run(session_factory, run_id, f"thread-{run_id[:4]}", status)
        _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    active = await lifecycle.cleanup_terminal_run(active_run, CHAT_RUN_KIND, "running", terminal_at=_OLD_TERMINAL_AT)
    recoverable = await lifecycle.cleanup_terminal_run(recoverable_run, CHAT_RUN_KIND, "interrupted", terminal_at=_OLD_TERMINAL_AT)
    unknown = await lifecycle.cleanup_terminal_run(unknown_run, CHAT_RUN_KIND, "paused", terminal_at=_OLD_TERMINAL_AT)
    wrong_kind = await lifecycle.cleanup_terminal_run(active_run, "subagent", "success", terminal_at=_OLD_TERMINAL_AT)

    assert active.action is ViewAction.SKIP_ACTIVE
    assert recoverable.action is ViewAction.SKIP_RECOVERABLE
    assert unknown.action is ViewAction.SKIP_UNKNOWN
    assert wrong_kind.action is ViewAction.SKIP_UNKNOWN
    for run_id in (active_run, recoverable_run, unknown_run):
        assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_skips_within_grace_and_without_terminal_at(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "success")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    recent = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", terminal_at=_RECENT_TERMINAL_AT)
    no_terminal_at = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success")

    assert recent.action is ViewAction.SKIP_GRACE
    assert no_terminal_at.action is ViewAction.SKIP_GRACE
    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_skips_when_sandbox_bound(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # Chat sandboxes are keyed by thread_id today; the bare run id and the
    # run-level canonical chat scope may also hold the frozen view. Any bound
    # candidate scope must skip the cleanup.
    scope_builders = (
        lambda run_id, _thread_id: run_id,
        lambda _run_id, thread_id: thread_id,
        lambda run_id, thread_id: canonical_sandbox_scope(thread_id, run_id),
        lambda run_id, _thread_id: canonical_sandbox_scope(run_id, run_id),
        lambda run_id, thread_id: chat_canonical_sandbox_scope(thread_id, run_id),
    )
    for index, build_scope in enumerate(scope_builders):
        run_id = str(uuid.uuid4())
        thread_id = f"thread-bound-{index}"
        await _seed_run(session_factory, run_id, thread_id, "success")
        _make_view(tmp_path, run_id)
        bound_scope = build_scope(run_id, thread_id)
        guard = _RecordingGuard(bound_scopes=frozenset({bound_scope}))
        lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)

        result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", terminal_at=_OLD_TERMINAL_AT, user_id="user-1")

        assert result.action is ViewAction.SKIP_SANDBOX_BOUND, bound_scope
        assert view_path(tmp_path, run_id).exists(), bound_scope
        queried_scopes = {scope for scope, _user in guard.calls}
        assert run_id in queried_scopes, bound_scope
        assert bound_scope in queried_scopes
        assert {user for _scope, user in guard.calls} == {"user-1"}


@pytest.mark.asyncio
async def test_cleanup_terminal_run_skips_when_bare_or_workflow_canonical_scope_bound(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # Workflow tool nodes use the raw run id and the workflow run session uses
    # canonical_sandbox_scope(run_id, run_id); both must be consulted.
    scope_builders = (
        lambda run_id: run_id,
        lambda run_id: canonical_sandbox_scope(run_id, run_id),
    )
    for build_scope in scope_builders:
        run_id = str(uuid.uuid4())
        await _seed_workflow_run(session_factory, run_id, "completed")
        _make_view(tmp_path, run_id)
        bound_scope = build_scope(run_id)
        guard = _RecordingGuard(bound_scopes=frozenset({bound_scope}))
        lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)

        result = await lifecycle.cleanup_terminal_run(run_id, WORKFLOW_RUN_KIND, "completed", terminal_at=_OLD_TERMINAL_AT)

        assert result.action is ViewAction.SKIP_SANDBOX_BOUND, bound_scope
        assert view_path(tmp_path, run_id).exists(), bound_scope
        queried_scopes = {scope for scope, _user in guard.calls}
        assert bound_scope in queried_scopes
        assert build_scope(run_id) in queried_scopes
        if bound_scope == canonical_sandbox_scope(run_id, run_id):
            assert queried_scopes == {run_id, canonical_sandbox_scope(run_id, run_id)}


@pytest.mark.asyncio
async def test_cleanup_terminal_run_default_guard_fails_closed(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "success")
    _make_view(tmp_path, run_id)
    # No guard injected: AlwaysBoundGuard keeps every view until T3 wires a
    # real provider.
    lifecycle = RunSkillViewLifecycle(
        base_dir=tmp_path,
        session_factory=session_factory,
        settings_getter=_settings,
        clock=_fixed_clock,
    )

    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", terminal_at=_OLD_TERMINAL_AT)

    assert result.action is ViewAction.SKIP_SANDBOX_BOUND
    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_guard_exception_fails_closed(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "success")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory, guard=_RecordingGuard(raise_on_call=True))

    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", terminal_at=_OLD_TERMINAL_AT)

    assert result.action is ViewAction.SKIP_SANDBOX_BOUND
    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_db_recheck_race_skips_when_resumed(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # The event said "success", but the row was resumed to "running" before
    # cleanup ran: the DB recheck must win and the view must survive.
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "running")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", terminal_at=_OLD_TERMINAL_AT)

    assert result.action is ViewAction.SKIP_ACTIVE
    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_missing_row_is_orphan_reclaim(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", terminal_at=_OLD_TERMINAL_AT)

    assert result.action is ViewAction.REMOVE_ORPHAN
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_without_session_factory_uses_orphan_semantics(
    tmp_path: Path,
) -> None:
    # File-only deployments have no session factory; the event still carries
    # the terminal status, so cleanup falls back to orphan semantics guarded
    # by grace and the fail-closed sandbox guard.
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, None)

    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", terminal_at=_OLD_TERMINAL_AT)

    assert result.action is ViewAction.REMOVE_ORPHAN
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_workflow_terminal_statuses(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    completed_run = str(uuid.uuid4())
    failed_run = str(uuid.uuid4())
    for run_id, status in ((completed_run, "completed"), (failed_run, "failed")):
        await _seed_workflow_run(session_factory, run_id, status)
        _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    completed = await lifecycle.cleanup_terminal_run(completed_run, WORKFLOW_RUN_KIND, "completed", terminal_at=_OLD_TERMINAL_AT)
    failed = await lifecycle.cleanup_terminal_run(failed_run, WORKFLOW_RUN_KIND, "failed", terminal_at=_OLD_TERMINAL_AT)

    # The pure decision table reclaims every workflow terminal status past
    # grace. T3's event path must not call this seam for ``failed`` runs
    # (post-mortem retention); only the T4 TTL sweeper may reclaim them.
    assert completed.action is ViewAction.REMOVE
    assert failed.action is ViewAction.REMOVE
    assert not view_path(tmp_path, completed_run).exists()
    assert not view_path(tmp_path, failed_run).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_naive_terminal_at_is_conservative(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "success")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    naive = datetime(2020, 1, 1)  # naive timestamp: cannot be aged against the UTC clock
    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", terminal_at=naive)

    assert result.action is ViewAction.SKIP_GRACE
    assert view_path(tmp_path, run_id).exists()


# ---------------------------------------------------------------------------
# cleanup_terminal_run: enforce_grace=False event-path immediate cleanup
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cleanup_terminal_run_enforce_grace_false_removes_immediately(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # With the default 24h grace a just-finished run still waits when grace is
    # enforced; the event-path flag removes it immediately after the DB
    # recheck and guard, whether or not a terminal_at age is supplied.
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "success")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    result = await lifecycle.cleanup_terminal_run(
        run_id,
        CHAT_RUN_KIND,
        "success",
        terminal_at=_FIXED_NOW,
        enforce_grace=False,
    )

    assert result.action is ViewAction.REMOVE
    assert result.stats.files > 0
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_enforce_grace_false_without_terminal_at_removes(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "error")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "error", enforce_grace=False)

    assert result.action is ViewAction.REMOVE
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_enforce_grace_false_missing_row_is_immediate_orphan(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", enforce_grace=False)

    assert result.action is ViewAction.REMOVE_ORPHAN
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_enforce_grace_false_still_skips_non_terminal(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    active_run = str(uuid.uuid4())
    recoverable_run = str(uuid.uuid4())
    unknown_run = str(uuid.uuid4())
    for run_id, status in ((active_run, "running"), (recoverable_run, "interrupted"), (unknown_run, "paused")):
        await _seed_run(session_factory, run_id, f"thread-{run_id[:4]}", status)
        _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    active = await lifecycle.cleanup_terminal_run(active_run, CHAT_RUN_KIND, "running", enforce_grace=False)
    recoverable = await lifecycle.cleanup_terminal_run(recoverable_run, CHAT_RUN_KIND, "interrupted", enforce_grace=False)
    unknown = await lifecycle.cleanup_terminal_run(unknown_run, CHAT_RUN_KIND, "paused", enforce_grace=False)
    wrong_kind = await lifecycle.cleanup_terminal_run(active_run, "subagent", "success", enforce_grace=False)

    assert active.action is ViewAction.SKIP_ACTIVE
    assert recoverable.action is ViewAction.SKIP_RECOVERABLE
    assert unknown.action is ViewAction.SKIP_UNKNOWN
    assert wrong_kind.action is ViewAction.SKIP_UNKNOWN
    for run_id in (active_run, recoverable_run, unknown_run):
        assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_enforce_grace_false_still_skips_resumed_row(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # The DB recheck wins over the event payload even on the immediate path.
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "running")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    result = await lifecycle.cleanup_terminal_run(
        run_id,
        CHAT_RUN_KIND,
        "success",
        terminal_at=_FIXED_NOW,
        enforce_grace=False,
    )

    assert result.action is ViewAction.SKIP_ACTIVE
    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_enforce_grace_false_still_skips_bound_scope(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "success")
    _make_view(tmp_path, run_id)
    # Bind the actual chat sandbox identity (thread_id).
    guard = _RecordingGuard(bound_scopes=frozenset({"thread-1"}))
    lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)

    result = await lifecycle.cleanup_terminal_run(
        run_id,
        CHAT_RUN_KIND,
        "success",
        terminal_at=_FIXED_NOW,
        enforce_grace=False,
    )

    assert result.action is ViewAction.SKIP_SANDBOX_BOUND
    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_enforce_grace_false_workflow_terminal_statuses(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # ``failed`` stays terminal in the pure classification table, so the
    # immediate seam would remove it if called. T3's event path must not call
    # this seam for workflow ``failed`` runs (post-mortem retention); only the
    # T4 TTL sweeper may reclaim them after grace.
    assert classify_workflow_status("failed") is RunStatusClass.TERMINAL
    for status in ("completed", "cancelled", "failed"):
        run_id = str(uuid.uuid4())
        await _seed_workflow_run(session_factory, run_id, status)
        _make_view(tmp_path, run_id)
        lifecycle = _lifecycle(tmp_path, session_factory)

        result = await lifecycle.cleanup_terminal_run(
            run_id,
            WORKFLOW_RUN_KIND,
            status,
            terminal_at=_FIXED_NOW,
            enforce_grace=False,
        )

        assert result.action is ViewAction.REMOVE, status
        assert not view_path(tmp_path, run_id).exists(), status


# ---------------------------------------------------------------------------
# sweep: T4 implemented in test_run_skill_view_gc.py
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sweep_missing_view_root_is_empty_report(tmp_path: Path) -> None:
    lifecycle = RunSkillViewLifecycle(base_dir=tmp_path)
    report = await lifecycle.sweep()
    assert report.scope == "gateway"
    assert report.scanned == 0
    assert report.removed == 0
    assert report.errors == 0
    assert report.skipped == {}
    assert report.lock_acquired is True


# ---------------------------------------------------------------------------
# T3: provider-backed guard, D1 chat scope, per-run locking and races
# ---------------------------------------------------------------------------


def test_provider_guard_delegates_to_initialized_provider() -> None:
    calls: list[tuple[str, str | None]] = []

    class _Provider:
        def is_thread_bound(self, identity: str, *, user_id: str | None = None) -> bool:
            calls.append((identity, user_id))
            return identity == "bound-scope"

    guard = ProviderSandboxBindingGuard(provider_getter=lambda: _Provider())
    assert guard.is_scope_bound("bound-scope", user_id="user-1") is True
    assert guard.is_scope_bound("free-scope", user_id="user-1") is False
    assert calls == [("bound-scope", "user-1"), ("free-scope", "user-1")]


def test_provider_guard_without_provider_reports_unbound() -> None:
    assert ProviderSandboxBindingGuard(provider_getter=lambda: None).is_scope_bound("scope") is False


def test_provider_guard_unsupported_provider_fails_closed() -> None:
    guard = ProviderSandboxBindingGuard(provider_getter=lambda: object())
    assert guard.is_scope_bound("scope") is True


def test_provider_guard_exception_propagates_to_fail_closed_guard(caplog: pytest.LogCaptureFixture) -> None:
    class _BrokenProvider:
        def is_thread_bound(self, identity: str, *, user_id: str | None = None) -> bool:
            raise RuntimeError("provider unavailable")

    guard = ProviderSandboxBindingGuard(provider_getter=lambda: _BrokenProvider())
    with caplog.at_level("WARNING"):
        assert guard_is_bound(guard, "scope") is True
    assert any("provider unavailable" in record.getMessage() or "scope" in record.getMessage() for record in caplog.records)

    def _broken_getter():
        raise RuntimeError("getter unavailable")

    getter_guard = ProviderSandboxBindingGuard(provider_getter=_broken_getter)
    with caplog.at_level("WARNING"):
        assert guard_is_bound(getter_guard, "scope") is True


@pytest.mark.asyncio
async def test_cleanup_thread_d1_chat_scope_bound_skips_removal(tmp_path: Path, session_factory: async_sessionmaker[AsyncSession]) -> None:
    run_id = str(uuid.uuid4())
    thread_id = "thread-chat"
    await _seed_run(session_factory, run_id, thread_id, "success")
    _make_view(tmp_path, run_id)
    bound = chat_canonical_sandbox_scope(thread_id, run_id)
    guard = _RecordingGuard(bound_scopes=frozenset({bound}))
    lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)

    report = await lifecycle.cleanup_thread(thread_id)

    assert report.removed_run_ids == ()
    assert report.skipped_run_ids == (run_id,)
    assert view_path(tmp_path, run_id).exists()
    assert bound in {scope for scope, _user in guard.calls}


@pytest.mark.asyncio
async def test_cleanup_terminal_run_provider_guard_skips_bound_then_removes_unbound(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    thread_id = "thread-provider"
    await _seed_run(session_factory, run_id, thread_id, "success")
    _make_view(tmp_path, run_id)
    bound_scope = chat_canonical_sandbox_scope(thread_id, run_id)
    provider_state = {"bound": {bound_scope}}

    class _Provider:
        def is_thread_bound(self, identity: str, *, user_id: str | None = None) -> bool:
            return identity in provider_state["bound"]

    lifecycle = _lifecycle(
        tmp_path,
        session_factory,
        guard=ProviderSandboxBindingGuard(provider_getter=lambda: _Provider()),
    )

    bound = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", user_id="user-1", thread_id=thread_id, enforce_grace=False)
    assert bound.action is ViewAction.SKIP_SANDBOX_BOUND
    assert view_path(tmp_path, run_id).exists()

    provider_state["bound"].clear()
    unbound = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", user_id="user-1", thread_id=thread_id, enforce_grace=False)
    assert unbound.action is ViewAction.REMOVE
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_skips_when_state_changes_between_rechecks(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """A resume/queued transition landing after the first DB recheck must win.

    A fake session returns a terminal row on the first read and an active row
    on the second read performed immediately before removal. The view must
    survive even though the event said success.
    """

    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id)
    first_row = ("success", "thread-1", "user-1", "run")
    second_row = ("running", "thread-1", "user-1", "run")

    class _Result:
        def __init__(self, row):
            self._row = row

        def first(self):
            return self._row

    class _Session:
        def __init__(self):
            self._rows = [first_row, second_row]
            self.execute_calls = 0

        async def execute(self, *_args, **_kwargs):
            row = self._rows[min(self.execute_calls, len(self._rows) - 1)]
            self.execute_calls += 1
            return _Result(row)

    class _SessionCM:
        def __init__(self, session):
            self._session = session

        async def __aenter__(self):
            return self._session

        async def __aexit__(self, *_args):
            return False

    session = _Session()
    lifecycle = _lifecycle(
        tmp_path,
        lambda: _SessionCM(session),
        guard=_RecordingGuard(),
    )

    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", enforce_grace=False)

    assert result.action is ViewAction.SKIP_ACTIVE
    assert session.execute_calls == 2
    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_concurrent_calls_are_idempotent(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "thread-1", "success")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)

    import asyncio

    first, second = await asyncio.gather(
        lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", enforce_grace=False),
        lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", enforce_grace=False),
    )

    assert first.action in (ViewAction.REMOVE, ViewAction.SKIP_ACTIVE)
    assert second.action in (ViewAction.REMOVE, ViewAction.SKIP_ACTIVE)
    assert {first.action, second.action} == {ViewAction.REMOVE}
    assert first.stats.files + second.stats.files > 0
    assert first.stats.files == 0 or second.stats.files == 0
    assert not view_path(tmp_path, run_id).exists()
    assert not any(name.startswith(".trash-") for name in view_root(tmp_path).iterdir())


def test_discard_prepared_concurrent_calls_leave_single_winner(tmp_path: Path) -> None:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id)
    lifecycle = RunSkillViewLifecycle(base_dir=tmp_path, guard=_RecordingGuard())
    barrier = threading.Barrier(2)

    def _remove() -> ViewStats:
        barrier.wait()
        return lifecycle.discard_prepared(run_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = list(pool.map(lambda _index: _remove(), range(2)))

    assert (first.files > 0) ^ (second.files > 0)
    assert not view_path(tmp_path, run_id).exists()
    assert not any(name.startswith(".trash-") for name in view_root(tmp_path).iterdir())


@pytest.mark.asyncio
async def test_cleanup_terminal_run_workflow_failed_is_removable_only_by_decision(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    """The lifecycle seam keeps ``failed`` terminal; T3 event callers skip it."""
    from app.workflow_worker.entrypoint import _cleanup_terminal_workflow_view

    run_id = str(uuid.uuid4())
    await _seed_workflow_run(session_factory, run_id, "failed")
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)
    run = type("_Run", (), {"run_id": run_id, "status": "failed", "created_by": "user-1"})()

    await _cleanup_terminal_workflow_view(lifecycle, run)

    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["completed", "cancelled"])
async def test_cleanup_terminal_workflow_event_removes_completed_and_cancelled(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
    status: str,
) -> None:
    from app.workflow_worker.entrypoint import _cleanup_terminal_workflow_view

    run_id = str(uuid.uuid4())
    await _seed_workflow_run(session_factory, run_id, status)
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)
    run = type("_Run", (), {"run_id": run_id, "status": status, "created_by": "user-1"})()

    await _cleanup_terminal_workflow_view(lifecycle, run)

    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["paused", "queued", "running", "failed"])
async def test_cleanup_terminal_workflow_event_keeps_non_reclaimable_statuses(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
    status: str,
) -> None:
    from app.workflow_worker.entrypoint import _cleanup_terminal_workflow_view

    run_id = str(uuid.uuid4())
    await _seed_workflow_run(session_factory, run_id, status)
    _make_view(tmp_path, run_id)
    lifecycle = _lifecycle(tmp_path, session_factory)
    run = type("_Run", (), {"run_id": run_id, "status": status, "created_by": "user-1"})()

    await _cleanup_terminal_workflow_view(lifecycle, run)

    assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_uses_real_local_provider_guard_for_d1_chat_scope(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    import threading
    from collections import OrderedDict
    from types import SimpleNamespace

    from deerflow.sandbox.local.local_sandbox_provider import LocalSandboxProvider

    run_id = str(uuid.uuid4())
    thread_id = "thread-d1-provider"
    await _seed_run(session_factory, run_id, thread_id, "success")
    _make_view(tmp_path, run_id)
    chat_scope = chat_canonical_sandbox_scope(thread_id, run_id)

    provider = LocalSandboxProvider.__new__(LocalSandboxProvider)
    provider._lock = threading.Lock()
    provider._thread_sandboxes = OrderedDict({("user-1", chat_scope): SimpleNamespace(id=f"local:user-1:{chat_scope}")})
    lifecycle = _lifecycle(
        tmp_path,
        session_factory,
        guard=ProviderSandboxBindingGuard(provider_getter=lambda: provider),
    )

    bound = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", user_id="user-1", thread_id=thread_id, enforce_grace=False)
    assert bound.action is ViewAction.SKIP_SANDBOX_BOUND
    assert view_path(tmp_path, run_id).exists()

    provider._thread_sandboxes.clear()
    unbound = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", user_id="user-1", thread_id=thread_id, enforce_grace=False)
    assert unbound.action is ViewAction.REMOVE
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_cleanup_terminal_run_tolerates_legacy_invalid_thread_id_without_chat_scope(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    await _seed_run(session_factory, run_id, "legacy.thread-1", "success")
    _make_view(tmp_path, run_id)
    guard = _RecordingGuard()
    lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)

    result = await lifecycle.cleanup_terminal_run(run_id, CHAT_RUN_KIND, "success", enforce_grace=False)

    assert result.action is ViewAction.REMOVE
    assert not view_path(tmp_path, run_id).exists()
    queried = {scope for scope, _user in guard.calls}
    assert not any(scope.startswith("chat_run_") for scope in queried)
