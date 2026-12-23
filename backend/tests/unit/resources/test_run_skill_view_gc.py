"""T4: periodic run-skill-view TTL GC, configuration, locking and loop wiring.

Covers the config model (defaults/validation/hot-reload boundary), the
partitioned ``RunSkillViewLifecycle.sweep`` scanner/decision/removal path,
sandbox bindings for DB-less orphan views (fail-closed), the single-flight
locks (process-local + mocked Postgres advisory lock), structured reports and
logs, and the background loop lifecycle (disable, hot-reload, non-fatal errors,
bounded cancellation).
"""

from __future__ import annotations

import asyncio
import os
import stat
import threading
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
import yaml
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
import app.agentplatform.rbac_models  # noqa: F401 - register users_ext for audit FK
import deerflow.persistence.models  # noqa: F401 - register run/workflow tables
from app.agentplatform.config.enterprise_config import EnterpriseConfig, RunSkillViewsConfig
from app.agentplatform.resources import run_skill_views
from app.agentplatform.resources.canonical_sandbox import (
    canonical_run_key,
    canonical_sandbox_scope,
    chat_canonical_sandbox_scope,
)
from app.agentplatform.resources.run_skill_views import (
    SWEEP_SCOPE_GATEWAY,
    SWEEP_SCOPE_WORKFLOW,
    ProviderSandboxBindingGuard,
    RunSkillViewGcSettings,
    RunSkillViewLifecycle,
    RunSkillViewSweepReport,
    ViewStats,
    _coerce_utc_datetime,
    cancel_task_bounded,
    guard_run_is_bound,
    load_run_skill_view_gc_settings,
    run_skill_view_gc_loop,
    settings_from_enterprise_config,
    view_path,
    view_root,
)
from app.agentplatform.resources.storage import ResourceStorage
from deerflow.config.reload_boundary import STARTUP_ONLY_FIELDS, STARTUP_ONLY_PREFIX
from deerflow.persistence.base import Base
from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow
from deerflow.persistence.run.model import RunRow

_REPO_ROOT = Path(__file__).resolve().parents[4]
_FIXED_NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
_OLD = _FIXED_NOW - timedelta(days=2)
_GRACE = 86400.0
_ORPHAN_GRACE = 86400.0
_STAGING_GRACE = 3600.0


def _fixed_clock() -> datetime:
    return _FIXED_NOW


def _settings(**overrides: float) -> RunSkillViewGcSettings:
    values: dict[str, float] = {
        "gc_interval_seconds": 3600.0,
        "grace_seconds": _GRACE,
        "orphan_grace_seconds": _ORPHAN_GRACE,
        "staging_grace_seconds": _STAGING_GRACE,
    }
    values.update(overrides)
    return RunSkillViewGcSettings(**values)


class _RecordingGuard:
    def __init__(
        self,
        *,
        bound_scopes: frozenset[str] = frozenset(),
        bound_runs: frozenset[str] = frozenset(),
        raise_on_scope: bool = False,
        raise_on_run: bool = False,
    ) -> None:
        self.bound_scopes = bound_scopes
        self.bound_runs = bound_runs
        self.raise_on_scope = raise_on_scope
        self.raise_on_run = raise_on_run
        self.scope_calls: list[tuple[str, str | None]] = []
        self.run_calls: list[tuple[str, str | None]] = []

    def is_scope_bound(self, scope: str, user_id: str | None = None) -> bool:
        self.scope_calls.append((scope, user_id))
        if self.raise_on_scope:
            raise RuntimeError("scope guard unavailable")
        return scope in self.bound_scopes

    def is_run_bound(self, run_key: str, *, user_id: str | None = None) -> bool:
        self.run_calls.append((run_key, user_id))
        if self.raise_on_run:
            raise RuntimeError("run guard unavailable")
        return run_key in self.bound_runs


class _ScopeOnlyGuard:
    def __init__(self, bound_scopes: frozenset[str] = frozenset()) -> None:
        self.bound_scopes = bound_scopes
        self.calls: list[tuple[str, str | None]] = []

    def is_scope_bound(self, scope: str, user_id: str | None = None) -> bool:
        self.calls.append((scope, user_id))
        return scope in self.bound_scopes


@pytest_asyncio.fixture
async def session_factory(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'gc.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _make_view(base_dir: Path, run_id: str, *, mtime_age: float | None = None, payload: bytes = b"# frozen\n") -> Path:
    view = view_path(base_dir, run_id)
    (view / "custom").mkdir(parents=True)
    (view / "SKILL.md").write_bytes(payload)
    (view / "custom" / "guide.md").write_bytes(b"guide\n")
    os.chmod(view / "SKILL.md", 0o444)
    os.chmod(view / "custom" / "guide.md", 0o444)
    os.chmod(view / "custom", 0o555)
    os.chmod(view, 0o555)
    if mtime_age is not None:
        timestamp = _FIXED_NOW.timestamp() - mtime_age
        os.utime(view, (timestamp, timestamp))
    return view


def _make_staging(base_dir: Path, run_id: str, *, suffix: str = "abcd1234", mtime_age: float | None = None) -> Path:
    key = canonical_run_key(run_id)
    staging = view_root(base_dir) / f".{key}-{suffix}"
    staging.mkdir(parents=True)
    (staging / "partial.md").write_bytes(b"partial\n")
    os.chmod(staging / "partial.md", 0o444)
    os.chmod(staging, 0o555)
    if mtime_age is not None:
        timestamp = _FIXED_NOW.timestamp() - mtime_age
        os.utime(staging, (timestamp, timestamp))
    return staging


def _make_trash(base_dir: Path, *, name: str = ".trash-leftover-abcd", mtime_age: float | None = None) -> Path:
    root = view_root(base_dir)
    root.mkdir(parents=True, exist_ok=True)
    trash = root / name
    trash.mkdir()
    (trash / "left.md").write_bytes(b"leftover\n")
    os.chmod(trash / "left.md", 0o444)
    os.chmod(trash, 0o555)
    if mtime_age is not None:
        timestamp = _FIXED_NOW.timestamp() - mtime_age
        os.utime(trash, (timestamp, timestamp))
    return trash


async def _seed_run(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: str,
    thread_id: str,
    status: str,
    *,
    updated_at: datetime | None = _OLD,
    created_at: datetime | None = None,
    user_id: str | None = "user-1",
    operation_kind: str = "run",
) -> None:
    timestamp = updated_at if updated_at is not None else _OLD
    created = created_at if created_at is not None else timestamp
    async with session_factory() as session:
        session.add(
            RunRow(
                run_id=run_id,
                thread_id=thread_id,
                status=status,
                user_id=user_id,
                operation_kind=operation_kind,
                updated_at=timestamp,
                created_at=created,
            )
        )
        await session.commit()


async def _seed_workflow_run(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: str,
    status: str,
    *,
    updated_at: datetime | None = _OLD,
    created_at: datetime | None = None,
    created_by: str = "user-1",
) -> None:
    timestamp = updated_at if updated_at is not None else _OLD
    created = created_at if created_at is not None else timestamp
    async with session_factory() as session:
        session.add(
            WorkflowV2RunRow(
                run_id=run_id,
                workflow_name="wf",
                definition_version=1,
                status=status,
                created_by=created_by,
                checkpoint_thread_id=f"ckpt-{run_id}",
                updated_at=timestamp,
                created_at=created,
            )
        )
        await session.commit()


def _lifecycle(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession] | None,
    **overrides: object,
) -> RunSkillViewLifecycle:
    kwargs: dict[str, object] = {
        "base_dir": tmp_path,
        "session_factory": session_factory,
        "guard": _RecordingGuard(),
        "settings_getter": _settings,
        "clock": _fixed_clock,
    }
    kwargs.update(overrides)
    return RunSkillViewLifecycle(**kwargs)  # type: ignore[arg-type]


def _publish_hardlinked_view(storage: ResourceStorage, base_dir: Path, run_id: str) -> tuple[Path, Path]:
    resource_id = str(uuid.uuid4())
    source = base_dir / f"source-{resource_id[:8]}"
    source.mkdir()
    (source / "SKILL.md").write_text("# Skill\n", encoding="utf-8")
    published = storage.publish_staged(storage.stage_directory("skill", resource_id, source), version=1)
    view = storage.create_run_skill_view(run_id, [(resource_id, 1, published.content_hash)], aliases={resource_id: "alias"})
    return view, published.path


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


def test_run_skill_views_config_defaults_match_lifecycle_settings() -> None:
    config = RunSkillViewsConfig()
    settings = RunSkillViewGcSettings()
    assert config.gc_interval_seconds == 3600
    assert config.grace_seconds == 86400
    assert config.orphan_grace_seconds == 86400
    assert config.staging_grace_seconds == 3600
    assert settings.gc_interval_seconds == float(config.gc_interval_seconds)
    assert settings.grace_seconds == float(config.grace_seconds)
    assert settings.orphan_grace_seconds == float(config.orphan_grace_seconds)
    assert settings.staging_grace_seconds == float(config.staging_grace_seconds)


@pytest.mark.parametrize("field", ["gc_interval_seconds", "grace_seconds", "orphan_grace_seconds", "staging_grace_seconds"])
def test_run_skill_views_config_rejects_negative_values(field: str) -> None:
    with pytest.raises(ValidationError):
        RunSkillViewsConfig(**{field: -1})


def test_enterprise_config_run_skill_views_default_and_hot_reload() -> None:
    """Item 71: the section defaults live on the enterprise config loader.

    ``run_skill_views`` is no longer an ``AppConfig`` field (PATCH-004/023
    retirement); the GC loop hot-reloads it through the loader instead, so it
    must stay outside the harness startup-only registry.
    """
    assert EnterpriseConfig().run_skill_views == RunSkillViewsConfig()
    assert "run_skill_views" not in STARTUP_ONLY_FIELDS
    for field_name in ("gc_interval_seconds", "grace_seconds", "orphan_grace_seconds", "staging_grace_seconds"):
        field_description = RunSkillViewsConfig.model_fields[field_name].description or ""
        assert not field_description.startswith(STARTUP_ONLY_PREFIX)


def test_repository_configs_include_matching_run_skill_views_defaults() -> None:
    expected = RunSkillViewsConfig().model_dump()
    for name in ("config.example.yaml", "config.intranet.yaml"):
        data = yaml.safe_load((_REPO_ROOT / name).read_text(encoding="utf-8"))
        assert data["run_skill_views"] == expected, name
    example = yaml.safe_load((_REPO_ROOT / "config.example.yaml").read_text(encoding="utf-8"))
    assert example["config_version"] >= 46


def test_settings_from_enterprise_config_and_reload_reading() -> None:
    defaults = RunSkillViewGcSettings()
    assert settings_from_enterprise_config(SimpleNamespace()) == defaults
    assert settings_from_enterprise_config(SimpleNamespace(run_skill_views=SimpleNamespace(gc_interval_seconds="bad", grace_seconds=True))) == defaults
    custom = SimpleNamespace(
        run_skill_views=SimpleNamespace(
            gc_interval_seconds=120,
            grace_seconds=60,
            orphan_grace_seconds=30,
            staging_grace_seconds=10,
        )
    )
    assert settings_from_enterprise_config(custom) == RunSkillViewGcSettings(
        gc_interval_seconds=120.0,
        grace_seconds=60.0,
        orphan_grace_seconds=30.0,
        staging_grace_seconds=10.0,
    )
    responses = [custom, SimpleNamespace(run_skill_views=SimpleNamespace(gc_interval_seconds=0, grace_seconds=1, orphan_grace_seconds=1, staging_grace_seconds=1))]
    calls = 0

    def getter() -> object:
        nonlocal calls
        value = responses[min(calls, len(responses) - 1)]
        calls += 1
        return value

    first = load_run_skill_view_gc_settings(getter)
    second = load_run_skill_view_gc_settings(getter)
    assert first.gc_interval_seconds == 120.0
    assert second.gc_interval_seconds == 0.0
    assert calls == 2


def test_load_settings_uses_defaults_when_config_getter_fails(caplog: pytest.LogCaptureFixture) -> None:
    def broken() -> object:
        raise RuntimeError("config unreadable")

    with caplog.at_level("WARNING", logger="app.agentplatform.resources.run_skill_views"):
        settings = load_run_skill_view_gc_settings(broken)
    assert settings == RunSkillViewGcSettings()
    assert any("using default GC settings" in record.getMessage() for record in caplog.records)


def test_coerce_utc_datetime_normalizes_naive_and_rejects_garbage() -> None:
    naive = datetime(2026, 1, 1, 12, 0, 0)
    coerced = _coerce_utc_datetime(naive)
    assert coerced == datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    assert coerced is not None and coerced.tzinfo is UTC
    assert _coerce_utc_datetime("2026-01-01T12:00:00") == coerced
    assert _coerce_utc_datetime("not-a-date") is None
    assert _coerce_utc_datetime(None) is None
    assert _coerce_utc_datetime(123) is None


# ---------------------------------------------------------------------------
# Sweep scanning and entry classification
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sweep_skips_non_uuid_symlink_and_non_directory_entries(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    root = view_root(tmp_path)
    root.mkdir(parents=True)
    (root / "not-a-uuid").mkdir()
    (root / ".staging").mkdir()
    (root / "README.md").write_text("keep", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("outside", encoding="utf-8")
    symlink_name = str(uuid.uuid4())
    os.symlink(outside, root / symlink_name)
    uuid_file = str(uuid.uuid4())
    (root / uuid_file).write_text("not a dir", encoding="utf-8")
    legacy_id = "run-legacy"
    legacy_dir = root / canonical_run_key(legacy_id)
    legacy_dir.mkdir()
    timestamp = _FIXED_NOW.timestamp() - _ORPHAN_GRACE - 100
    os.utime(legacy_dir, (timestamp, timestamp))

    lifecycle = _lifecycle(tmp_path, session_factory)
    with caplog.at_level("DEBUG", logger="app.agentplatform.resources.run_skill_views"):
        report = await lifecycle.sweep()

    assert report.scanned == 6
    assert report.removed == 0
    assert report.errors == 0
    assert report.skipped_count("non_uuid") == 2
    assert report.skipped_count("not_directory") == 2
    assert report.skipped_count("symlink") == 1
    assert report.skipped_count("legacy_key") == 1
    assert (root / "not-a-uuid").exists()
    assert (root / ".staging").exists()
    assert (root / "README.md").exists()
    assert (root / symlink_name).is_symlink()
    assert (root / uuid_file).is_file()
    assert legacy_dir.exists()
    assert (outside / "keep.txt").exists()
    assert any("removed=0" in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_sweep_refuses_symlinked_view_root(tmp_path: Path) -> None:
    root = view_root(tmp_path)
    root.parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep", encoding="utf-8")
    os.symlink(outside, root)
    lifecycle = _lifecycle(tmp_path, None)

    report = await lifecycle.sweep()

    assert report.errors == 1
    assert report.removed == 0
    assert (outside / "keep.txt").exists()


# ---------------------------------------------------------------------------
# DB-backed terminal / grace / status matrix
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sweep_gateway_terminal_matrix_and_skips(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    terminal_ids = [str(uuid.uuid4()) for _ in range(3)]
    for run_id, status in zip(terminal_ids, ("success", "error", "timeout"), strict=True):
        await _seed_run(session_factory, run_id, f"thread-{run_id[:4]}", status)
        _make_view(tmp_path, run_id)

    skipped_ids: dict[str, str] = {}
    for label, status in (
        ("pending", "pending"),
        ("running", "running"),
        ("interrupted", "interrupted"),
        ("weird", "paused"),
    ):
        run_id = str(uuid.uuid4())
        skipped_ids[label] = run_id
        await _seed_run(session_factory, run_id, f"thread-{label}", status)
        _make_view(tmp_path, run_id)
    reservation_id = str(uuid.uuid4())
    await _seed_run(session_factory, reservation_id, "thread-op", "success", operation_kind="checkpoint_write")
    _make_view(tmp_path, reservation_id)

    lifecycle = _lifecycle(tmp_path, session_factory)
    report = await lifecycle.sweep()

    assert report.removed_views == 3
    assert report.removed_orphans == 0
    assert report.removed == 3
    assert report.skipped_count("active") == 2
    assert report.skipped_count("recoverable") == 1
    assert report.skipped_count("unknown") == 2
    assert report.files > 0 and report.dirs > 0
    for run_id in terminal_ids:
        assert not view_path(tmp_path, run_id).exists()
    for run_id in [*skipped_ids.values(), reservation_id]:
        assert view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_sweep_terminal_grace_boundaries_use_db_updated_at(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    exact = str(uuid.uuid4())
    before = str(uuid.uuid4())
    after = str(uuid.uuid4())
    for run_id, age in ((exact, _GRACE), (before, _GRACE - 1), (after, _GRACE + 1)):
        await _seed_run(session_factory, run_id, "thread-1", "success", updated_at=_FIXED_NOW - timedelta(seconds=age))
        _make_view(tmp_path, run_id)

    lifecycle = _lifecycle(tmp_path, session_factory)
    report = await lifecycle.sweep()

    assert report.removed_views == 2
    assert report.skipped_count("grace") == 1
    assert not view_path(tmp_path, exact).exists()
    assert not view_path(tmp_path, after).exists()
    assert view_path(tmp_path, before).exists()


@pytest.mark.asyncio
async def test_sweep_naive_sqlite_timestamp_is_treated_as_utc_and_unknown_age_waits(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    naive_old = str(uuid.uuid4())
    await _seed_run(
        session_factory,
        naive_old,
        "thread-naive",
        "success",
        updated_at=(datetime(2026, 1, 1, 12, 0, 0) - timedelta(days=2)),
    )
    _make_view(tmp_path, naive_old)
    lifecycle = _lifecycle(tmp_path, session_factory)
    report = await lifecycle.sweep()
    assert report.removed_views == 1
    assert not view_path(tmp_path, naive_old).exists()

    unknown_id = str(uuid.uuid4())
    _make_view(tmp_path, unknown_id, mtime_age=_ORPHAN_GRACE + 100)

    async def _states_with_missing_times(keys: list[str]) -> dict[str, object]:
        return {
            unknown_id: run_skill_views._DbViewState(
                chat=run_skill_views._ChatRunState(
                    status="success",
                    thread_id="thread-1",
                    user_id="user-1",
                    operation_kind="run",
                    updated_at=None,
                    created_at=None,
                )
            )
        }

    lifecycle2 = _lifecycle(tmp_path, session_factory)
    lifecycle2._load_run_states = _states_with_missing_times  # type: ignore[method-assign]
    report2 = await lifecycle2.sweep()
    assert report2.removed_views == 0
    assert report2.skipped_count("grace") == 1
    assert view_path(tmp_path, unknown_id).exists()


@pytest.mark.asyncio
async def test_sweep_falls_back_to_created_at_when_updated_at_missing(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id)

    async def _states(keys: list[str]) -> dict[str, object]:
        return {
            run_id: run_skill_views._DbViewState(
                chat=run_skill_views._ChatRunState(
                    status="success",
                    thread_id="thread-1",
                    user_id="user-1",
                    operation_kind="run",
                    updated_at=None,
                    created_at=_OLD,
                )
            )
        }

    lifecycle = _lifecycle(tmp_path, session_factory)
    lifecycle._load_run_states = _states  # type: ignore[method-assign]
    report = await lifecycle.sweep()
    # The age used created_at (old) to pass the terminal filter; the cleanup
    # DB recheck then sees no real row for this synthetic state and reports
    # orphan removal, proving the fallback age was applied.
    assert report.removed == 1
    assert report.removed_orphans == 1
    assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_sweep_workflow_matrix_and_failed_ttl_grace(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    terminal_ids: dict[str, str] = {}
    for status in ("completed", "cancelled", "failed"):
        run_id = str(uuid.uuid4())
        terminal_ids[status] = run_id
        await _seed_workflow_run(session_factory, run_id, status)
        _make_view(tmp_path, run_id)
    recent_id = str(uuid.uuid4())
    await _seed_workflow_run(session_factory, recent_id, "failed", updated_at=_FIXED_NOW - timedelta(seconds=60))
    _make_view(tmp_path, recent_id)

    skipped_ids: dict[str, str] = {}
    for status in ("paused", "queued", "running", "unknown-status"):
        run_id = str(uuid.uuid4())
        skipped_ids[status] = run_id
        await _seed_workflow_run(session_factory, run_id, status)
        _make_view(tmp_path, run_id)

    lifecycle = _lifecycle(tmp_path, session_factory)
    report = await lifecycle.sweep(SWEEP_SCOPE_WORKFLOW)

    assert report.scope == "workflow"
    assert report.removed_views == 3
    assert report.removed_orphans == 0
    assert report.skipped_count("grace") == 1
    assert report.skipped_count("recoverable") == 1
    assert report.skipped_count("active") == 2
    assert report.skipped_count("unknown") == 1
    for run_id in terminal_ids.values():
        assert not view_path(tmp_path, run_id).exists()
    assert view_path(tmp_path, recent_id).exists()
    for run_id in skipped_ids.values():
        assert view_path(tmp_path, run_id).exists()


# ---------------------------------------------------------------------------
# Orphans, staging and trash
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sweep_gateway_orphan_grace_boundaries_and_bytes(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    exact = str(uuid.uuid4())
    before = str(uuid.uuid4())
    after = str(uuid.uuid4())
    for run_id, age in ((exact, _ORPHAN_GRACE), (before, _ORPHAN_GRACE - 1), (after, _ORPHAN_GRACE + 1)):
        _make_view(tmp_path, run_id, mtime_age=age, payload=b"0123456789")

    lifecycle = _lifecycle(tmp_path, session_factory)
    report = await lifecycle.sweep(SWEEP_SCOPE_GATEWAY)

    assert report.removed_orphans == 2
    assert report.removed_views == 0
    assert report.skipped_count("grace") == 1
    assert not view_path(tmp_path, exact).exists()
    assert not view_path(tmp_path, after).exists()
    assert view_path(tmp_path, before).exists()
    # Two views: each has 2 files (10 + 6 bytes) and 3 dirs; all nlink==1.
    assert report.files == 4
    assert report.apparent_bytes == 2 * (10 + 6)
    assert report.reclaimed_bytes == report.apparent_bytes


@pytest.mark.asyncio
async def test_sweep_staging_and_trash_grace_permissions_and_worker_partition(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    old_staging = _make_staging(tmp_path, str(uuid.uuid4()), suffix="old1", mtime_age=_STAGING_GRACE + 1)
    exact_staging = _make_staging(tmp_path, str(uuid.uuid4()), suffix="exact", mtime_age=_STAGING_GRACE)
    fresh_staging = _make_staging(tmp_path, str(uuid.uuid4()), suffix="fresh", mtime_age=_STAGING_GRACE - 1)
    old_trash = _make_trash(tmp_path, name=".trash-old", mtime_age=_STAGING_GRACE + 1)
    fresh_trash = _make_trash(tmp_path, name=".trash-fresh", mtime_age=_STAGING_GRACE - 1)

    # Worker sweep owns only workflow run views: staging/trash are the
    # gateway's partition and stay untouched.
    worker_lifecycle = _lifecycle(tmp_path, session_factory)
    worker_report = await worker_lifecycle.sweep(SWEEP_SCOPE_WORKFLOW)
    assert worker_report.removed == 0
    assert worker_report.skipped_count("other_partition") == 5
    assert old_staging.exists() and old_trash.exists()

    lifecycle = _lifecycle(tmp_path, session_factory)
    report = await lifecycle.sweep(SWEEP_SCOPE_GATEWAY)

    assert report.removed_staging == 2
    assert report.removed_trash == 1
    assert report.removed == 3
    assert report.skipped_count("grace") == 2
    assert not old_staging.exists()
    assert not exact_staging.exists()
    assert not old_trash.exists()
    assert fresh_staging.exists()
    assert fresh_trash.exists()
    assert not any(name.startswith(".trash-") and name not in {".trash-fresh"} for name in os.listdir(view_root(tmp_path)))


@pytest.mark.asyncio
async def test_sweep_without_session_factory_skips_views_but_cleans_staging_and_trash(tmp_path: Path) -> None:
    run_id = str(uuid.uuid4())
    view = _make_view(tmp_path, run_id, mtime_age=_ORPHAN_GRACE + 100)
    staging = _make_staging(tmp_path, run_id, mtime_age=_STAGING_GRACE + 1)
    trash = _make_trash(tmp_path, mtime_age=_STAGING_GRACE + 1)

    lifecycle = _lifecycle(tmp_path, None)
    report = await lifecycle.sweep(SWEEP_SCOPE_GATEWAY)

    assert report.removed_staging == 1
    assert report.removed_trash == 1
    assert report.skipped_count("no_session") == 1
    assert view.exists()
    assert not staging.exists()
    assert not trash.exists()


@pytest.mark.asyncio
async def test_sweep_legacy_uuid5_directory_is_kept_even_without_db_row(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    legacy_key = canonical_run_key("run-1")
    assert uuid.UUID(legacy_key).version == 5
    legacy_dir = view_root(tmp_path) / legacy_key
    legacy_dir.mkdir(parents=True)
    timestamp = _FIXED_NOW.timestamp() - _ORPHAN_GRACE - 100
    os.utime(legacy_dir, (timestamp, timestamp))

    lifecycle = _lifecycle(tmp_path, session_factory)
    report = await lifecycle.sweep()

    assert report.removed_orphans == 0
    assert report.skipped_count("legacy_key") == 1
    assert legacy_dir.exists()


# ---------------------------------------------------------------------------
# Sandbox binding guards (fail-closed + provider run-dimension query)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sweep_orphan_guard_bound_and_fail_closed(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id, mtime_age=_ORPHAN_GRACE + 100)
    guard = _RecordingGuard(bound_runs=frozenset({run_id}))
    lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)

    report = await lifecycle.sweep()
    assert report.removed_orphans == 0
    assert report.skipped_count("sandbox_bound") == 1
    assert view_path(tmp_path, run_id).exists()
    assert guard.run_calls and guard.run_calls[0][0] == run_id

    raising_guard = _RecordingGuard(raise_on_run=True)
    lifecycle = _lifecycle(tmp_path, session_factory, guard=raising_guard)
    with caplog.at_level("WARNING", logger="app.agentplatform.resources.run_skill_views"):
        report = await lifecycle.sweep()
    assert report.removed_orphans == 0
    assert report.skipped_count("sandbox_bound") == 1
    assert view_path(tmp_path, run_id).exists()
    assert any("run run key" in record.getMessage() or run_id in record.getMessage() for record in caplog.records)

    # Default AlwaysBoundGuard fails closed too.
    lifecycle = _lifecycle(tmp_path, session_factory, guard=None)
    report = await lifecycle.sweep()
    assert report.removed_orphans == 0
    assert report.skipped_count("sandbox_bound") == 1
    assert view_path(tmp_path, run_id).exists()

    # Once the binding clears, the next pass reclaims the orphan.
    lifecycle = _lifecycle(tmp_path, session_factory, guard=_RecordingGuard())
    report = await lifecycle.sweep()
    assert report.removed_orphans == 1
    assert not view_path(tmp_path, run_id).exists()


def test_guard_run_helpers_fallback_and_provider_fail_closed() -> None:
    run_id = str(uuid.uuid4())
    scope_only = _ScopeOnlyGuard(bound_scopes=frozenset({canonical_sandbox_scope(run_id, run_id)}))
    assert guard_run_is_bound(scope_only, run_id) is True
    assert guard_run_is_bound(_ScopeOnlyGuard(), run_id) is False
    assert guard_run_is_bound(None, run_id) is True

    class _NoRunMethodProvider:
        def is_thread_bound(self, identity: str, *, user_id: str | None = None) -> bool:
            return False

    provider_guard = ProviderSandboxBindingGuard(provider_getter=lambda: _NoRunMethodProvider())
    assert provider_guard.is_run_bound(run_id) is True
    assert guard_run_is_bound(provider_guard, run_id) is True


@pytest.mark.asyncio
async def test_sweep_real_local_provider_guard_protects_d1_chat_and_workflow_orphans(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from collections import OrderedDict

    from deerflow.sandbox.local.local_sandbox_provider import LocalSandboxProvider

    provider = LocalSandboxProvider.__new__(LocalSandboxProvider)
    provider._lock = threading.Lock()
    provider._thread_sandboxes = OrderedDict()
    guard = ProviderSandboxBindingGuard(provider_getter=lambda: provider)

    chat_run = str(uuid.uuid4())
    chat_scope = chat_canonical_sandbox_scope("thread-chat", chat_run)
    provider._thread_sandboxes[("alice", chat_scope)] = SimpleNamespace(id=f"local:alice:{chat_scope}")
    _make_view(tmp_path, chat_run, mtime_age=_ORPHAN_GRACE + 100)

    workflow_run = str(uuid.uuid4())
    workflow_scope = canonical_sandbox_scope(workflow_run, workflow_run)
    provider._thread_sandboxes[("alice", workflow_scope)] = SimpleNamespace(id=f"local:alice:{workflow_scope}")
    _make_view(tmp_path, workflow_run, mtime_age=_ORPHAN_GRACE + 100)

    raw_run = str(uuid.uuid4())
    provider._thread_sandboxes[("alice", raw_run)] = SimpleNamespace(id=f"local:alice:{raw_run}")
    _make_view(tmp_path, raw_run, mtime_age=_ORPHAN_GRACE + 100)

    assert provider.is_run_bound(chat_run) is True
    assert provider.is_run_bound(workflow_run) is True
    assert provider.is_run_bound(raw_run) is True
    assert provider.is_run_bound(str(uuid.uuid4())) is False
    assert provider.is_run_bound("") is True

    lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)
    report = await lifecycle.sweep()
    assert report.removed_orphans == 0
    assert report.skipped_count("sandbox_bound") == 3
    for run_id in (chat_run, workflow_run, raw_run):
        assert view_path(tmp_path, run_id).exists()

    provider._thread_sandboxes.pop(("alice", chat_scope))
    report = await lifecycle.sweep()
    assert report.removed_orphans == 1
    assert report.skipped_count("sandbox_bound") == 2
    assert not view_path(tmp_path, chat_run).exists()


@pytest.mark.asyncio
async def test_sweep_real_aio_provider_guard_protects_teardown_and_workflow_deterministic_ids(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    from deerflow.community.aio_sandbox.aio_sandbox_provider import AioSandboxProvider

    provider = AioSandboxProvider.__new__(AioSandboxProvider)
    provider._lock = threading.Lock()
    provider._thread_sandboxes = {}
    provider._active_sandbox_identity = {}
    provider._warm_pool_identity = {}
    provider._sandboxes = {}
    provider._sandbox_infos = {}
    provider._warm_pool = {}
    provider._local_teardown = set()
    provider._acquire_inflight = {}
    provider._ownership = None

    chat_run = str(uuid.uuid4())
    chat_scope = chat_canonical_sandbox_scope("thread-chat", chat_run)
    provider._thread_sandboxes[("alice", chat_scope)] = "sbx-chat"
    provider._active_sandbox_identity["sbx-chat"] = ("alice", chat_scope)
    _make_view(tmp_path, chat_run, mtime_age=_ORPHAN_GRACE + 100)

    teardown_run = str(uuid.uuid4())
    teardown_id = AioSandboxProvider._deterministic_sandbox_id(teardown_run, "alice")
    provider._local_teardown.add(teardown_id)
    _make_view(tmp_path, teardown_run, mtime_age=_ORPHAN_GRACE + 100)

    workflow_run = str(uuid.uuid4())
    workflow_scope = canonical_sandbox_scope(workflow_run, workflow_run)
    workflow_sandbox_id = AioSandboxProvider._deterministic_sandbox_id(workflow_scope, "alice")
    provider._sandbox_infos[workflow_sandbox_id] = object()
    _make_view(tmp_path, workflow_run, mtime_age=_ORPHAN_GRACE + 100)

    guard = ProviderSandboxBindingGuard(provider_getter=lambda: provider)
    lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)

    report = await lifecycle.sweep()
    assert report.removed_orphans == 0
    assert report.skipped_count("sandbox_bound") == 3
    for run_id in (chat_run, teardown_run, workflow_run):
        assert view_path(tmp_path, run_id).exists()

    # Clearing the in-memory binding/teardown state lets the next pass reclaim.
    provider._thread_sandboxes.clear()
    provider._active_sandbox_identity.clear()
    provider._local_teardown.clear()
    provider._sandbox_infos.clear()
    report = await lifecycle.sweep()
    assert report.removed_orphans == 3
    for run_id in (chat_run, teardown_run, workflow_run):
        assert not view_path(tmp_path, run_id).exists()


@pytest.mark.asyncio
async def test_sweep_db_backed_terminal_guard_uses_d1_chat_scope(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    thread_id = "thread-d1"
    await _seed_run(session_factory, run_id, thread_id, "success")
    _make_view(tmp_path, run_id)
    bound_scope = chat_canonical_sandbox_scope(thread_id, run_id)
    guard = _RecordingGuard(bound_scopes=frozenset({bound_scope}))
    lifecycle = _lifecycle(tmp_path, session_factory, guard=guard)

    report = await lifecycle.sweep()
    assert report.removed_views == 0
    assert report.skipped_count("sandbox_bound") == 1
    assert view_path(tmp_path, run_id).exists()

    unbound = _lifecycle(tmp_path, session_factory, guard=_RecordingGuard())
    report = await unbound.sweep()
    assert report.removed_views == 1
    assert not view_path(tmp_path, run_id).exists()


# ---------------------------------------------------------------------------
# Partitioning
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sweep_partitions_gateway_and_workflow_worker(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    chat_run = str(uuid.uuid4())
    workflow_run = str(uuid.uuid4())
    await _seed_run(session_factory, chat_run, "thread-1", "success")
    await _seed_workflow_run(session_factory, workflow_run, "completed")
    _make_view(tmp_path, chat_run)
    _make_view(tmp_path, workflow_run)
    orphan = str(uuid.uuid4())
    _make_view(tmp_path, orphan, mtime_age=_ORPHAN_GRACE + 100)
    staging = _make_staging(tmp_path, str(uuid.uuid4()), mtime_age=_STAGING_GRACE + 1)
    trash = _make_trash(tmp_path, mtime_age=_STAGING_GRACE + 1)

    gateway = _lifecycle(tmp_path, session_factory)
    gateway_report = await gateway.sweep(SWEEP_SCOPE_GATEWAY)
    assert gateway_report.removed_views == 1
    assert gateway_report.removed_orphans == 1
    assert gateway_report.removed_staging == 1
    assert gateway_report.removed_trash == 1
    assert gateway_report.skipped_count("other_partition") == 1
    assert not view_path(tmp_path, chat_run).exists()
    assert view_path(tmp_path, workflow_run).exists()
    assert not view_path(tmp_path, orphan).exists()
    assert not staging.exists() and not trash.exists()

    # Worker partition: only the workflow view is reclaimed; a fresh chat run,
    # orphan and staging entry are not the worker's responsibility.
    chat_two = str(uuid.uuid4())
    await _seed_run(session_factory, chat_two, "thread-2", "success")
    _make_view(tmp_path, chat_two)
    orphan_two = str(uuid.uuid4())
    _make_view(tmp_path, orphan_two, mtime_age=_ORPHAN_GRACE + 100)
    staging_two = _make_staging(tmp_path, str(uuid.uuid4()), mtime_age=_STAGING_GRACE + 1)

    worker = _lifecycle(tmp_path, session_factory)
    worker_report = await worker.sweep(SWEEP_SCOPE_WORKFLOW)
    assert worker_report.removed_views == 1
    assert worker_report.removed_orphans == 0
    assert worker_report.removed_staging == 0
    assert worker_report.skipped_count("other_partition") == 3
    assert not view_path(tmp_path, workflow_run).exists()
    assert view_path(tmp_path, chat_two).exists()
    assert view_path(tmp_path, orphan_two).exists()
    assert staging_two.exists()


# ---------------------------------------------------------------------------
# Reports, logs, errors, hardlink byte accounting and idempotence
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sweep_report_fields_logs_and_hardlink_space_accounting(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    storage = ResourceStorage(tmp_path)
    run_id = str(uuid.uuid4())
    view, source_version = _publish_hardlinked_view(storage, tmp_path, run_id)
    await _seed_run(session_factory, run_id, "thread-1", "success")
    lifecycle = _lifecycle(tmp_path, session_factory)

    with caplog.at_level("INFO", logger="app.agentplatform.resources.run_skill_views"):
        report = await lifecycle.sweep()

    assert isinstance(report, RunSkillViewSweepReport)
    assert report.scope == "gateway"
    assert report.scanned == 1
    assert report.removed == 1
    assert report.removed_views == 1
    assert report.errors == 0
    assert report.lock_acquired is True
    assert report.files > 0
    assert report.apparent_bytes > 0
    # Every file in the view is a hard link to the frozen source; unlinking
    # the view frees directory entries only, no data blocks.
    assert report.reclaimed_bytes == 0
    assert not view.exists()
    assert source_version.exists()
    assert stat.S_IMODE((source_version / "SKILL.md").stat().st_mode) == 0o444
    info_messages = [record.getMessage() for record in caplog.records if record.levelname == "INFO"]
    assert any("Run skill view sweep (scope=gateway)" in message and "removed=1" in message and "reclaimed_bytes=0" in message for message in info_messages)

    caplog.clear()
    with caplog.at_level("DEBUG", logger="app.agentplatform.resources.run_skill_views"):
        quiet = await lifecycle.sweep()
    assert quiet.removed == 0
    assert quiet.skipped == {}
    assert any("removed=0" in record.getMessage() for record in caplog.records)
    assert not any(record.levelname == "INFO" and "Run skill view sweep" in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_sweep_isolates_entry_failures_with_warnings(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    failing_staging = _make_staging(tmp_path, str(uuid.uuid4()), suffix="fail", mtime_age=_STAGING_GRACE + 1)
    good_staging = _make_staging(tmp_path, str(uuid.uuid4()), suffix="good", mtime_age=_STAGING_GRACE + 1)
    failing_view = str(uuid.uuid4())
    good_view = str(uuid.uuid4())
    for run_id in (failing_view, good_view):
        await _seed_run(session_factory, run_id, "thread-1", "success")
        _make_view(tmp_path, run_id)

    original_remove = run_skill_views.safe_remove_tree

    def remove(path: Path, root: Path) -> ViewStats:
        name = path.name
        if Path(path) == failing_staging or name == failing_view:
            raise RuntimeError("simulated removal failure")
        return original_remove(path, root)

    monkeypatch.setattr(run_skill_views, "safe_remove_tree", remove)
    lifecycle = _lifecycle(tmp_path, session_factory)
    with caplog.at_level("WARNING", logger="app.agentplatform.resources.run_skill_views"):
        report = await lifecycle.sweep()

    assert report.errors == 2
    assert report.removed_staging == 1
    assert report.removed_views == 1
    assert failing_staging.exists()
    assert view_path(tmp_path, failing_view).exists()
    assert not good_staging.exists()
    assert not view_path(tmp_path, good_view).exists()
    warning_text = "\n".join(record.getMessage() for record in caplog.records if record.levelname == "WARNING")
    assert failing_staging.name in warning_text
    assert failing_view in warning_text
    assert report.removed == 2


@pytest.mark.asyncio
async def test_sweep_bulk_db_error_skips_views_but_cleans_staging(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id)
    staging = _make_staging(tmp_path, str(uuid.uuid4()), mtime_age=_STAGING_GRACE + 1)
    lifecycle = _lifecycle(tmp_path, session_factory)

    async def broken(keys: list[str]) -> dict[str, object]:
        raise RuntimeError("db unavailable")

    monkeypatch.setattr(lifecycle, "_load_run_states", broken)
    report = await lifecycle.sweep()

    assert report.errors == 1
    assert report.skipped_count("db_error") == 1
    assert report.removed_staging == 1
    assert view_path(tmp_path, run_id).exists()
    assert not staging.exists()


@pytest.mark.asyncio
async def test_sweep_is_idempotent_and_single_flight_in_process(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id, mtime_age=_ORPHAN_GRACE + 100)
    lifecycle = _lifecycle(tmp_path, session_factory)

    first, second = await asyncio.gather(lifecycle.sweep(), lifecycle.sweep())

    assert sorted([first.lock_acquired, second.lock_acquired]) == [False, True]
    busy = first if not first.lock_acquired else second
    assert busy.skipped_count("lock_busy") == 1
    assert busy.removed == 0
    winner = second if first is busy else first
    assert winner.removed_orphans == 1
    assert not view_path(tmp_path, run_id).exists()

    third = await lifecycle.sweep()
    assert third.removed == 0
    assert third.scanned == 0
    assert third.lock_acquired is True


@pytest.mark.asyncio
async def test_concurrent_sweeps_atomic_rename_reports_single_winner(
    tmp_path: Path,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_id = str(uuid.uuid4())
    _make_view(tmp_path, run_id, mtime_age=_ORPHAN_GRACE + 100)
    original_remove = run_skill_views.safe_remove_tree
    barrier = threading.Barrier(2, timeout=10)

    def raced_remove(path: Path, root: Path) -> ViewStats:
        if Path(path).name == run_id:
            barrier.wait()
        return original_remove(path, root)

    monkeypatch.setattr(run_skill_views, "safe_remove_tree", raced_remove)
    lifecycle_a = _lifecycle(tmp_path, session_factory)
    lifecycle_b = _lifecycle(tmp_path, session_factory)

    report_a, report_b = await asyncio.gather(lifecycle_a.sweep(), lifecycle_b.sweep())

    assert report_a.removed_orphans + report_b.removed_orphans == 1
    assert min(report_a.removed_orphans, report_b.removed_orphans) == 0
    assert not view_path(tmp_path, run_id).exists()
    assert not any(name.startswith(".trash-") for name in view_root(tmp_path).iterdir())


# ---------------------------------------------------------------------------
# Postgres advisory-lock single-flight branch (mocked session)
# ---------------------------------------------------------------------------


class _FakeResult:
    def __init__(self, value: object) -> None:
        self._value = value

    def scalar(self) -> object:
        return self._value


class _FakeAdvisorySession:
    def __init__(self, *, acquire: bool = True, acquire_raises: bool = False, unlock_raises: bool = False) -> None:
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
        self.acquire = acquire
        self.acquire_raises = acquire_raises
        self.unlock_raises = unlock_raises
        self.statements: list[tuple[str, object]] = []
        self.closed = False

    async def execute(self, statement: object, params: object = None) -> _FakeResult:
        sql = str(statement)
        self.statements.append((sql, params))
        if "pg_try_advisory_lock" in sql:
            if self.acquire_raises:
                raise RuntimeError("advisory lock failed")
            return _FakeResult(self.acquire)
        if "pg_advisory_unlock" in sql:
            if self.unlock_raises:
                raise RuntimeError("advisory unlock failed")
            return _FakeResult(True)
        raise AssertionError(f"unexpected SQL in lock-only sweep test: {sql}")


class _FakeSessionCM:
    def __init__(self, session: _FakeAdvisorySession | None) -> None:
        self.session = session
        self.entered = False
        self.exited = False

    async def __aenter__(self) -> _FakeAdvisorySession:
        if self.session is None:
            raise RuntimeError("session enter failed")
        self.entered = True
        return self.session

    async def __aexit__(self, *_args: object) -> bool:
        self.exited = True
        if self.session is not None:
            self.session.closed = True
        return False


class _FakeSessionFactory:
    def __init__(self, session: _FakeAdvisorySession | None = None, *, raise_on_open: bool = False) -> None:
        self.session = session
        self.raise_on_open = raise_on_open
        self.created: list[_FakeSessionCM] = []

    def __call__(self) -> _FakeSessionCM:
        if self.raise_on_open:
            raise RuntimeError("cannot open session")
        cm = _FakeSessionCM(self.session)
        self.created.append(cm)
        return cm


@pytest.mark.asyncio
async def test_sweep_postgres_advisory_lock_acquired_and_released(tmp_path: Path) -> None:
    staging = _make_staging(tmp_path, str(uuid.uuid4()), mtime_age=_STAGING_GRACE + 1)
    session = _FakeAdvisorySession(acquire=True)
    factory = _FakeSessionFactory(session)
    lifecycle = _lifecycle(tmp_path, factory)  # type: ignore[arg-type]

    report = await lifecycle.sweep()

    assert report.lock_acquired is True
    assert report.removed_staging == 1
    assert not staging.exists()
    acquire_calls = [params for sql, params in session.statements if "pg_try_advisory_lock" in sql]
    unlock_calls = [params for sql, params in session.statements if "pg_advisory_unlock" in sql]
    assert acquire_calls == [{"lock_key": run_skill_views.SWEEP_ADVISORY_LOCK_KEY}]
    assert unlock_calls == [{"lock_key": run_skill_views.SWEEP_ADVISORY_LOCK_KEY}]
    assert factory.created[0].exited is True
    assert session.closed is True


@pytest.mark.asyncio
async def test_sweep_postgres_advisory_lock_busy_skips_round(tmp_path: Path) -> None:
    staging = _make_staging(tmp_path, str(uuid.uuid4()), mtime_age=_STAGING_GRACE + 1)
    session = _FakeAdvisorySession(acquire=False)
    factory = _FakeSessionFactory(session)
    lifecycle = _lifecycle(tmp_path, factory)  # type: ignore[arg-type]

    report = await lifecycle.sweep()

    assert report.lock_acquired is False
    assert report.skipped_count("lock_busy") == 1
    assert report.removed == 0
    assert staging.exists()
    assert not any("pg_advisory_unlock" in sql for sql, _ in session.statements)
    assert factory.created[0].exited is True
    assert lifecycle._sweep_lock.locked() is False


@pytest.mark.asyncio
async def test_sweep_postgres_advisory_lock_failures_do_not_leak(tmp_path: Path) -> None:
    staging = _make_staging(tmp_path, str(uuid.uuid4()), mtime_age=_STAGING_GRACE + 1)

    acquire_failure = _FakeAdvisorySession(acquire_raises=True)
    factory = _FakeSessionFactory(acquire_failure)
    lifecycle = _lifecycle(tmp_path, factory)  # type: ignore[arg-type]
    report = await lifecycle.sweep()
    assert report.errors == 1
    assert report.skipped_count("lock_error") == 1
    assert report.lock_acquired is False
    assert staging.exists()
    assert factory.created[0].exited is True
    assert lifecycle._sweep_lock.locked() is False

    open_failure_factory = _FakeSessionFactory(raise_on_open=True)
    lifecycle2 = _lifecycle(tmp_path, open_failure_factory)  # type: ignore[arg-type]
    report2 = await lifecycle2.sweep()
    assert report2.errors == 1
    assert report2.skipped_count("lock_error") == 1
    assert lifecycle2._sweep_lock.locked() is False

    enter_failure_factory = _FakeSessionFactory(None)
    lifecycle3 = _lifecycle(tmp_path, enter_failure_factory)  # type: ignore[arg-type]
    report3 = await lifecycle3.sweep()
    assert report3.errors == 1
    assert report3.skipped_count("lock_error") == 1
    assert lifecycle3._sweep_lock.locked() is False
    assert staging.exists()

    # Unlock failure is logged but does not fail a completed sweep.
    unlock_failure = _FakeAdvisorySession(acquire=True, unlock_raises=True)
    unlock_factory = _FakeSessionFactory(unlock_failure)
    lifecycle4 = _lifecycle(tmp_path, unlock_factory)  # type: ignore[arg-type]
    report4 = await lifecycle4.sweep()
    assert report4.removed_staging == 1
    assert report4.errors == 0
    assert not staging.exists()
    assert unlock_factory.created[0].exited is True
    assert lifecycle4._sweep_lock.locked() is False


# ---------------------------------------------------------------------------
# Background loop lifecycle and wiring
# ---------------------------------------------------------------------------


class _StopLoop(Exception):
    pass


def _interval_config(interval: float) -> SimpleNamespace:
    return SimpleNamespace(
        run_skill_views=SimpleNamespace(
            gc_interval_seconds=interval,
            grace_seconds=_GRACE,
            orphan_grace_seconds=_ORPHAN_GRACE,
            staging_grace_seconds=_STAGING_GRACE,
        )
    )


@pytest.mark.asyncio
async def test_gc_loop_interval_zero_disables_sweep_and_polls() -> None:
    delays: list[float] = []
    sweeps: list[object] = []

    class _Lifecycle:
        async def sweep(self, scope: object) -> None:
            sweeps.append(scope)

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)
        if len(delays) >= 2:
            raise _StopLoop

    with pytest.raises(_StopLoop):
        await run_skill_view_gc_loop(
            scope=SWEEP_SCOPE_GATEWAY,
            lifecycle_provider=lambda: _Lifecycle(),  # type: ignore[return-value]
            config_getter=lambda: _interval_config(0),
            disabled_poll_seconds=7.0,
            sleep=fake_sleep,
        )
    assert sweeps == []
    assert delays == [7.0, 7.0]


@pytest.mark.asyncio
async def test_gc_loop_hot_reads_interval_each_iteration() -> None:
    delays: list[float] = []
    sweeps: list[str] = []
    configs = [_interval_config(interval) for interval in (3600, 5, 0, 7)]

    class _Lifecycle:
        async def sweep(self, scope: object) -> None:
            sweeps.append(str(scope))

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)
        if len(delays) >= 4:
            raise _StopLoop

    def config_getter() -> object:
        return configs[min(len(delays), len(configs) - 1)]

    with pytest.raises(_StopLoop):
        await run_skill_view_gc_loop(
            scope=SWEEP_SCOPE_GATEWAY,
            lifecycle_provider=lambda: _Lifecycle(),  # type: ignore[return-value]
            config_getter=config_getter,
            initial_delay_seconds=0.5,
            disabled_poll_seconds=0.25,
            sleep=fake_sleep,
        )
    # First enabled pass uses the short initial delay; later passes use the
    # freshly read interval; 0 disables the pass but polls; re-enabling uses
    # the new interval again.
    assert delays == [0.5, 5.0, 0.25, 7.0]
    assert sweeps == ["gateway", "gateway"]


@pytest.mark.asyncio
async def test_gc_loop_sweep_failure_is_non_fatal_and_logged(caplog: pytest.LogCaptureFixture) -> None:
    delays: list[float] = []
    attempts = 0

    class _Lifecycle:
        async def sweep(self, scope: object) -> None:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("sweep exploded")

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)
        if len(delays) >= 3:
            raise _StopLoop

    with caplog.at_level("ERROR", logger="app.agentplatform.resources.run_skill_views"):
        with pytest.raises(_StopLoop):
            await run_skill_view_gc_loop(
                scope=SWEEP_SCOPE_WORKFLOW,
                lifecycle_provider=lambda: _Lifecycle(),  # type: ignore[return-value]
                config_getter=lambda: _interval_config(5),
                sleep=fake_sleep,
            )
    assert attempts == 2
    assert delays == [5.0, 5.0, 5.0]
    assert any("Run skill view GC sweep failed" in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_gc_loop_config_read_failure_is_non_fatal_and_retries(caplog: pytest.LogCaptureFixture) -> None:
    delays: list[float] = []
    sweeps: list[str] = []
    calls = 0

    class _Lifecycle:
        async def sweep(self, scope: object) -> None:
            sweeps.append(str(scope))

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)
        if len(delays) >= 3:
            raise _StopLoop

    def config_getter() -> object:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("config unavailable")
        return _interval_config(6)

    with caplog.at_level("WARNING", logger="app.agentplatform.resources.run_skill_views"):
        with pytest.raises(_StopLoop):
            await run_skill_view_gc_loop(
                scope=SWEEP_SCOPE_GATEWAY,
                lifecycle_provider=lambda: _Lifecycle(),  # type: ignore[return-value]
                config_getter=config_getter,
                initial_delay_seconds=0.5,
                disabled_poll_seconds=0.25,
                sleep=fake_sleep,
            )
    assert delays == [0.25, 0.5, 6.0]
    assert sweeps == ["gateway"]
    assert any("could not read config" in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_cancel_task_bounded_cancels_and_consumes_done_tasks(caplog: pytest.LogCaptureFixture) -> None:
    sleeper = asyncio.create_task(asyncio.sleep(3600))
    await asyncio.sleep(0)
    await cancel_task_bounded(sleeper, label="sleeper", timeout=1.0)
    assert sleeper.cancelled()

    async def boom() -> None:
        raise RuntimeError("task exploded")

    failing = asyncio.create_task(boom())
    await asyncio.sleep(0)
    with caplog.at_level("WARNING", logger="app.agentplatform.resources.run_skill_views"):
        await cancel_task_bounded(failing, label="failing loop", timeout=1.0)
    assert any("failing loop ended with an unexpected error" in record.getMessage() for record in caplog.records)


@pytest.mark.asyncio
async def test_gateway_gc_loop_wrapper_uses_gateway_scope_and_app_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.gateway import app as gateway_app

    captured: dict[str, object] = {}
    lifecycle = object()

    async def fake_loop(**kwargs: object) -> None:
        captured.update(kwargs)

    monkeypatch.setattr(run_skill_views, "run_skill_view_gc_loop", fake_loop)
    app = SimpleNamespace(state=SimpleNamespace(run_skill_view_lifecycle=lifecycle))
    resolved: list[object] = []

    def resolve(target: object) -> object:
        resolved.append(target)
        return target.state.run_skill_view_lifecycle  # type: ignore[attr-defined]

    monkeypatch.setattr("app.gateway.deps._resolve_run_skill_view_lifecycle", resolve)
    await gateway_app._run_skill_view_gc_loop(app)  # type: ignore[arg-type]

    assert captured["scope"] == SWEEP_SCOPE_GATEWAY
    provider = captured["lifecycle_provider"]
    assert callable(provider)
    assert provider() is lifecycle  # type: ignore[operator]
    assert resolved == [app]
    # The wrapper no longer injects a config getter: the loop defaults to the
    # AgentPlatform enterprise config loader, which hot-reloads config.yaml.
    assert "config_getter" not in captured


@pytest.mark.asyncio
async def test_workflow_worker_starts_and_cancels_gc_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.workflow_worker import entrypoint

    captured: dict[str, object] = {}
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def fake_loop(**kwargs: object) -> None:
        captured.update(kwargs)
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    class _FakeStore:
        def __init__(self, _sf: object) -> None:
            self.event_sink = None

    class _FakeWorker:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        async def run_forever(self) -> None:
            await started.wait()

    config = SimpleNamespace(database=SimpleNamespace(backend="sqlite"))
    monkeypatch.setattr(entrypoint, "run_skill_view_gc_loop", fake_loop)
    monkeypatch.setattr(entrypoint, "get_app_config", lambda: config)
    monkeypatch.setattr(
        entrypoint,
        "get_workflow_runtime_config",
        lambda: SimpleNamespace(lease_seconds=30, heartbeat_seconds=10, max_attempts=3),
    )
    monkeypatch.setattr(entrypoint, "init_engine_from_config", AsyncMock())
    monkeypatch.setattr(entrypoint, "get_session_factory", lambda: object())
    monkeypatch.setattr(entrypoint, "close_engine", AsyncMock())
    monkeypatch.setattr(entrypoint, "WorkflowV2Store", _FakeStore)
    monkeypatch.setattr(entrypoint, "WorkflowWorker", _FakeWorker)
    monkeypatch.setattr("deerflow.config.paths.get_paths", lambda: SimpleNamespace(base_dir=tmp_path))

    await asyncio.wait_for(entrypoint.run_worker(), timeout=5.0)

    assert captured["scope"] == SWEEP_SCOPE_WORKFLOW
    provider = captured["lifecycle_provider"]
    assert callable(provider)
    lifecycle = provider()  # type: ignore[operator]
    assert isinstance(lifecycle, RunSkillViewLifecycle)
    # The sweep loop uses the default enterprise config getter (no injection).
    assert "config_getter" not in captured
    assert cancelled.is_set()


@pytest.mark.asyncio
async def test_gateway_lifespan_starts_and_cancels_run_skill_view_gc_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import asynccontextmanager
    from unittest.mock import MagicMock, patch

    from fastapi import FastAPI

    from app.gateway import app as gateway_app

    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def fake_loop(_app: object) -> None:
        started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            cancelled.set()
            raise

    @asynccontextmanager
    async def noop_runtime(_app: object, _config: object):
        yield

    monkeypatch.setattr(gateway_app, "_run_skill_view_gc_loop", fake_loop)
    app = FastAPI()
    startup_config = SimpleNamespace(
        log_level="INFO",
        memory=SimpleNamespace(token_counting="char", enabled=False, shutdown_flush_timeout_seconds=30.0),
    )
    fake_service = MagicMock()
    fake_service.get_status.return_value = {}

    async def fake_start(_startup_config: object, **_kwargs: object) -> object:
        return fake_service

    with (
        patch("app.gateway.app.get_app_config", return_value=startup_config),
        patch("app.gateway.app.get_gateway_config", return_value=MagicMock(host="x", port=0)),
        patch("app.gateway.app.langgraph_runtime", noop_runtime),
        patch("deerflow.skills.projection.ensure_public_skill_projection"),
        patch("app.gateway.app.auth.close_oidc_service", AsyncMock(), create=True),
        patch("app.channels.service.start_channel_service", side_effect=fake_start),
        patch("app.channels.service.stop_channel_service", AsyncMock()),
    ):
        async with gateway_app.lifespan(app):
            await asyncio.wait_for(started.wait(), timeout=2.0)
            assert app.state.run_skill_view_gc_task is not None

    assert cancelled.is_set()
    assert app.state.run_skill_view_gc_task.done()
