"""Filesystem primitives for canonical run-scoped Skill views.

Frozen Skill versions live under ``resources/skills/<uuid>/versions/<v>/``.
Each Run materializes a read-only view under ``resources/run-skill-views/``
with one directory per alias path (``custom/<uuid>``, ``custom/<alias>`` and
``<alias>``). Files in those views are hard links to the frozen source inodes
when the filesystem supports them and the source is read-only; otherwise they
fall back to regular read-only copies.

Hard links share an inode with the frozen source, so nothing in this module may
chmod a view file after linking: that would mutate the frozen source inode's
permissions. Only directories are made read-only or writable during creation
and removal.

This module is also the single owner of the run-skill-view **lifecycle** (item
10 T2): the pure status classification / decision table, the fail-closed
sandbox binding guard protocol, and :class:`RunSkillViewLifecycle` which wires
immediate compensation (``discard_prepared``), thread-deletion reclamation
(``cleanup_thread``) and the terminal-event cleanup seam (``cleanup_terminal_run``)
onto the safe file primitives above. The periodic TTL sweeper (``sweep``) is
planned for T4.
"""

from __future__ import annotations

import asyncio
import errno
import logging
import os
import re
import shutil
import stat
import uuid
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from app.agentplatform.resources.canonical_sandbox import (
    canonical_run_key,
    canonical_sandbox_scope,
    chat_canonical_sandbox_scope,
)

logger = logging.getLogger(__name__)

VIEW_DIRECTORY_NAME = "run-skill-views"

# Permission bits that make a source file writable by some class; frozen
# Skill versions are 0444, so anything without write bits is safe to hard link.
_WRITE_BITS = 0o222
_FALLBACK_LINK_ERRNOS = frozenset(
    {
        errno.EXDEV,
        errno.EPERM,
        errno.EOPNOTSUPP,
        getattr(errno, "ENOTSUP", errno.EOPNOTSUPP),
        errno.ENOSYS,
        errno.EMLINK,
        errno.EACCES,
    }
)
_STAGING_NAME_PATTERN = re.compile(r"^\.[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}-[A-Za-z0-9_]+$")


class LinkMode(StrEnum):
    HARDLINK = "hardlink"
    COPY = "copy"


@dataclass(frozen=True)
class ViewStats:
    files: int = 0
    dirs: int = 0
    apparent_bytes: int = 0
    reclaimed_bytes: int = 0


def view_root(base_dir: str | Path) -> Path:
    """Return the directory holding all run-scoped Skill views."""

    return Path(base_dir) / "resources" / VIEW_DIRECTORY_NAME


def view_path(base_dir: str | Path, run_id: str) -> Path:
    """Return the canonical view directory for one Run."""

    return view_root(base_dir) / canonical_run_key(run_id)


def is_view_entry_name(name: str) -> bool:
    """Return whether ``name`` is a canonical (normalized lowercase UUID) view name."""

    if not isinstance(name, str):
        return False
    try:
        parsed = uuid.UUID(name)
    except (AttributeError, TypeError, ValueError):
        return False
    return str(parsed) == name


def is_staging_name(name: str) -> bool:
    """Return whether ``name`` is a run-skill-view staging directory name.

    Staging directories are created with
    ``tempfile.mkdtemp(prefix=f".{canonical_key}-", dir=view_root)``, so they
    live beside the final view as ``.<canonical_key>-<suffix>``; there is no
    fixed ``.staging`` subdirectory.
    """

    return isinstance(name, str) and _STAGING_NAME_PATTERN.fullmatch(name) is not None


def is_staging_name_for_key(name: str, canonical_key: str) -> bool:
    """Return whether ``name`` is a staging directory belonging to ``canonical_key``."""

    if not is_view_entry_name(canonical_key):
        return False
    return is_staging_name(name) and name.startswith(f".{canonical_key}-")


def link_or_copy_file(source: str | Path, destination: str | Path) -> LinkMode:
    """Populate ``destination`` from ``source`` as a read-only view file.

    Read-only regular sources on the same filesystem are hard-linked to the
    frozen source inode. Writable sources, cross-device destinations, or
    filesystems that reject hard links fall back to a regular copy whose new
    inode is chmodded 0444. Hard-linked destinations are never chmodded because
    they share the source inode.
    """

    source_path = Path(source)
    destination_path = Path(destination)
    source_stat = source_path.lstat()
    if not stat.S_ISREG(source_stat.st_mode):
        raise ValueError(f"Run skill view source is not a regular file: {source_path}")
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    source_is_read_only = (stat.S_IMODE(source_stat.st_mode) & _WRITE_BITS) == 0
    if source_is_read_only and _same_device(source_stat, destination_path.parent):
        try:
            os.link(source_path, destination_path)
        except OSError as exc:
            if exc.errno not in _FALLBACK_LINK_ERRNOS:
                raise
            logger.debug(
                "Falling back to copy for run skill view file %s (errno=%s)",
                source_path,
                exc.errno,
            )
        else:
            return LinkMode.HARDLINK
    _copy_as_read_only(source_path, destination_path)
    return LinkMode.COPY


def set_staging_read_only(root: str | Path) -> None:
    """Make every staging directory 0555 without touching file modes.

    Files already carry their final read-only mode from :func:`link_or_copy_file`
    (either inherited from the frozen source or chmodded on the private copy).
    Chmodding linked files here would mutate the shared frozen source inode.
    """

    root_path = Path(root)
    if root_path.is_symlink() or not root_path.is_dir():
        raise ValueError("Run skill view staging root must be a real directory")
    directories = [root_path]
    for path in root_path.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"Run skill view staging contains symlink: {path}")
        if path.is_dir():
            directories.append(path)
    for directory in sorted(directories, key=lambda value: len(value.parts), reverse=True):
        directory.chmod(0o555)


def view_stats(path: str | Path) -> ViewStats:
    """Return file/directory counts and byte accounting for a view directory tree.

    ``apparent_bytes`` sums every regular file's logical size. ``reclaimed_bytes``
    only counts bytes of files with ``st_nlink == 1``, because deleting hard
    links that still reference the frozen source inode does not free data blocks.
    """

    target = Path(path)
    metadata = target.lstat()
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        raise ValueError(f"Run skill view path must be a real directory: {target}")
    return _scan_tree(target)


TRASH_ENTRY_PREFIX = ".trash-"


def is_trash_name(name: str) -> bool:
    """Return whether ``name`` is a leftover atomic-rename trash entry."""

    return isinstance(name, str) and name.startswith(TRASH_ENTRY_PREFIX) and len(name) > len(TRASH_ENTRY_PREFIX)


def safe_remove_tree(path: str | Path, root: str | Path) -> ViewStats:
    """Remove a view/staging directory tree below ``root`` safely and idempotently.

    The target must be strictly inside ``root``, must not be reached through a
    symlink, and must be a real directory tree containing no symlinks or
    non-regular entries. Removal first atomically renames the validated target
    to a unique ``.trash-*`` sibling under ``root`` before chmodding directories
    (0755) and deleting it: concurrent removers of the same path therefore race
    on one atomic rename, and only the winner reports the removed stats while
    the loser sees an already-removed entry. File modes are untouched so hard
    links never mutate frozen source inodes. A missing target is treated as
    already removed and returns zero stats.
    """

    target = Path(path)
    root_path = Path(root)
    _validate_removal_target(target, root_path)
    try:
        target_metadata = target.lstat()
    except FileNotFoundError:
        return ViewStats()
    if stat.S_ISLNK(target_metadata.st_mode) or not stat.S_ISDIR(target_metadata.st_mode):
        raise ValueError(f"Refusing to remove non-directory run skill view entry: {target}")
    try:
        stats = _scan_tree(target)
    except FileNotFoundError:
        return ViewStats()
    trash_target = root_path / f"{TRASH_ENTRY_PREFIX}{target.name}-{uuid.uuid4().hex}"
    try:
        os.rename(target, trash_target)
    except FileNotFoundError:
        return ViewStats()
    try:
        for dirpath, _dirnames, _filenames in os.walk(trash_target, topdown=True, followlinks=False):
            os.chmod(dirpath, 0o755)
        shutil.rmtree(trash_target)
    except FileNotFoundError:
        # Another remover observed the same atomic rename boundary first; the
        # trash entry is either already gone or being removed right now.
        return ViewStats()
    return stats


def _same_device(source_stat: os.stat_result, destination_parent: Path) -> bool:
    try:
        destination_stat = destination_parent.stat()
    except OSError:
        return False
    return source_stat.st_dev == destination_stat.st_dev


def _copy_as_read_only(source: Path, destination: Path) -> None:
    source_fd = os.open(source, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    destination_fd = -1
    created = False
    try:
        metadata = os.fstat(source_fd)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError(f"Run skill view source is not a regular file: {source}")
        destination_fd = os.open(
            destination,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        created = True
        with os.fdopen(source_fd, "rb", closefd=False) as source_file, os.fdopen(destination_fd, "wb", closefd=False) as destination_file:
            shutil.copyfileobj(source_file, destination_file)
        os.close(destination_fd)
        destination_fd = -1
        os.chmod(destination, 0o444)
    except BaseException:
        if destination_fd >= 0:
            try:
                os.close(destination_fd)
            except OSError:
                pass
        if created:
            try:
                destination.unlink()
            except OSError:
                pass
        raise
    finally:
        os.close(source_fd)


def _scan_tree(root: Path) -> ViewStats:
    files = 0
    dirs = 0
    apparent_bytes = 0
    reclaimed_bytes = 0
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        directory = Path(dirpath)
        directory_metadata = directory.lstat()
        if stat.S_ISLNK(directory_metadata.st_mode) or not stat.S_ISDIR(directory_metadata.st_mode):
            raise ValueError(f"Run skill view tree contains a non-directory entry: {directory}")
        dirs += 1
        for name in dirnames:
            entry = directory / name
            entry_metadata = entry.lstat()
            if stat.S_ISLNK(entry_metadata.st_mode):
                raise ValueError(f"Run skill view tree contains symlink: {entry}")
            if not stat.S_ISDIR(entry_metadata.st_mode):
                raise ValueError(f"Run skill view tree contains a non-directory entry: {entry}")
        for name in filenames:
            entry = directory / name
            entry_metadata = entry.lstat()
            if stat.S_ISLNK(entry_metadata.st_mode):
                raise ValueError(f"Run skill view tree contains symlink: {entry}")
            if not stat.S_ISREG(entry_metadata.st_mode):
                raise ValueError(f"Run skill view tree contains a non-regular file entry: {entry}")
            files += 1
            apparent_bytes += entry_metadata.st_size
            if entry_metadata.st_nlink == 1:
                reclaimed_bytes += entry_metadata.st_size
    return ViewStats(
        files=files,
        dirs=dirs,
        apparent_bytes=apparent_bytes,
        reclaimed_bytes=reclaimed_bytes,
    )


def _validate_removal_target(target: Path, root: Path) -> None:
    root_abs = Path(os.path.abspath(root))
    root_resolved = root_abs.resolve(strict=False)
    target_abs = Path(os.path.abspath(target))
    if target_abs in {root_abs, root_resolved}:
        raise ValueError("Refusing to remove the run skill view root itself")
    try:
        relative = target_abs.relative_to(root_abs)
        base = root_abs
    except ValueError:
        try:
            relative = target_abs.relative_to(root_resolved)
            base = root_resolved
        except ValueError as exc:
            raise ValueError(f"Refusing to remove path outside run skill view root: {target}") from exc
    current = base
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"Refusing to follow symlink in removal path: {current}")
    target_resolved = target_abs.resolve(strict=False)
    if target_resolved != root_resolved and root_resolved not in target_resolved.parents:
        raise ValueError(f"Refusing to remove path that escapes run skill view root: {target}")


# ---------------------------------------------------------------------------
# Run skill view lifecycle (item 10 T2): status classification, decisions,
# fail-closed sandbox guard and the lifecycle owner. Event-driven terminal
# cleanup call sites land in T3; the periodic TTL sweeper lands in T4.
# ---------------------------------------------------------------------------

CHAT_RUN_KIND = "chat"
WORKFLOW_RUN_KIND = "workflow"


class RunStatusClass(StrEnum):
    """Coarse lifecycle class of one run status.

    Values are plain lowercase strings so they stay log-readable and can be
    compared to (or serialized as) their own value.
    """

    ACTIVE = "active"
    RECOVERABLE = "recoverable"
    TERMINAL = "terminal"
    UNKNOWN = "unknown"


_CHAT_ACTIVE_STATUSES = frozenset({"pending", "running"})
_CHAT_RECOVERABLE_STATUSES = frozenset({"interrupted"})
_CHAT_TERMINAL_STATUSES = frozenset({"success", "error", "timeout"})
_WORKFLOW_ACTIVE_STATUSES = frozenset({"queued", "running"})
_WORKFLOW_RECOVERABLE_STATUSES = frozenset({"paused"})
_WORKFLOW_TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})


def _classify_status(
    status: object,
    *,
    active: frozenset[str],
    recoverable: frozenset[str],
    terminal: frozenset[str],
) -> RunStatusClass:
    """Classify one raw status string against a kind-specific status table.

    Matching is exact and case-sensitive: statuses arrive from the persistence
    layer, never from user input, and an unrecognized value must degrade to
    :attr:`RunStatusClass.UNKNOWN` (never removal) rather than being silently
    normalized into a removable class.
    """

    if not isinstance(status, str):
        return RunStatusClass.UNKNOWN
    if status in active:
        return RunStatusClass.ACTIVE
    if status in recoverable:
        return RunStatusClass.RECOVERABLE
    if status in terminal:
        return RunStatusClass.TERMINAL
    return RunStatusClass.UNKNOWN


def classify_chat_status(status: object) -> RunStatusClass:
    """Classify a chat ``runs.status`` value.

    ``pending``/``running`` are active, ``interrupted`` is recoverable (a
    resumed run still needs its frozen view) and ``success``/``error``/
    ``timeout`` are terminal. Anything else is unknown.
    """

    return _classify_status(
        status,
        active=_CHAT_ACTIVE_STATUSES,
        recoverable=_CHAT_RECOVERABLE_STATUSES,
        terminal=_CHAT_TERMINAL_STATUSES,
    )


def classify_workflow_status(status: object) -> RunStatusClass:
    """Classify a workflow ``workflow_v2_runs.status`` value.

    ``queued``/``running`` are active, ``paused`` is recoverable and
    ``completed``/``failed``/``cancelled`` are terminal. Anything else is
    unknown. Note that this pure table treats ``failed`` as terminal: the
    event-path callers (T3) must not delete ``failed`` workflow views, but the
    TTL sweeper (T4) may reclaim them after grace.
    """

    return _classify_status(
        status,
        active=_WORKFLOW_ACTIVE_STATUSES,
        recoverable=_WORKFLOW_RECOVERABLE_STATUSES,
        terminal=_WORKFLOW_TERMINAL_STATUSES,
    )


class ViewAction(StrEnum):
    """The single decision one run-skill-view candidate can receive."""

    REMOVE = "remove"
    REMOVE_ORPHAN = "remove_orphan"
    REMOVE_STAGING = "remove_staging"
    SKIP_ACTIVE = "skip_active"
    SKIP_RECOVERABLE = "skip_recoverable"
    SKIP_GRACE = "skip_grace"
    SKIP_SANDBOX_BOUND = "skip_sandbox_bound"
    SKIP_UNKNOWN = "skip_unknown"


@dataclass(frozen=True)
class RunSkillViewGcSettings:
    """Grace thresholds for run-skill-view reclamation (defaults per item 10)."""

    grace_seconds: float = 86400.0
    orphan_grace_seconds: float = 86400.0
    staging_grace_seconds: float = 3600.0


def decide_action(
    *,
    kind: str | None,
    status: str | None,
    age_seconds: float | None,
    settings: RunSkillViewGcSettings,
    is_staging: bool = False,
    db_exists: bool = True,
    sandbox_bound: bool = False,
    enforce_grace: bool = True,
) -> ViewAction:
    """Decide what may happen to one run-skill-view candidate.

    This is the single decision table shared by the terminal-event seam
    (:meth:`RunSkillViewLifecycle.cleanup_terminal_run`) and the future TTL
    sweeper (T4). The evaluation order is deliberately fail-closed:

    1. Staging directories (``.<key>-*``) are never mounted into sandboxes,
       so they are judged only by the staging grace.
    2. A sandbox-bound scope is never removed, not even as an orphan.
    3. A view without its run record is an orphan, judged by the orphan grace.
    4. Unknown kinds, unknown statuses and unknown ages skip: only an exact
       terminal status with a known age at or past the grace is removed.

    ``enforce_grace=False`` is reserved for the terminal-event path whose
    caller has already rechecked the run row and passed the sandbox guard:
    it drops the terminal/orphan age requirement so a just-finished run can
    be reclaimed immediately. Classification, the unknown gates, the
    sandbox-bound gate and the staging grace still apply. The TTL sweeper
    and every default caller keep ``enforce_grace=True``.
    """

    if is_staging:
        if age_seconds is None or age_seconds < settings.staging_grace_seconds:
            return ViewAction.SKIP_GRACE
        return ViewAction.REMOVE_STAGING
    if sandbox_bound:
        return ViewAction.SKIP_SANDBOX_BOUND
    if not db_exists:
        if enforce_grace and (age_seconds is None or age_seconds < settings.orphan_grace_seconds):
            return ViewAction.SKIP_GRACE
        return ViewAction.REMOVE_ORPHAN
    if kind == CHAT_RUN_KIND:
        classification = classify_chat_status(status)
    elif kind == WORKFLOW_RUN_KIND:
        classification = classify_workflow_status(status)
    else:
        return ViewAction.SKIP_UNKNOWN
    if classification is RunStatusClass.ACTIVE:
        return ViewAction.SKIP_ACTIVE
    if classification is RunStatusClass.RECOVERABLE:
        return ViewAction.SKIP_RECOVERABLE
    if classification is not RunStatusClass.TERMINAL:
        return ViewAction.SKIP_UNKNOWN
    if enforce_grace and (age_seconds is None or age_seconds < settings.grace_seconds):
        return ViewAction.SKIP_GRACE
    return ViewAction.REMOVE


class SandboxBindingGuard(Protocol):
    """Read-only question asked before reclaiming a bound scope (T3 wires providers)."""

    def is_scope_bound(self, scope: str, user_id: str | None = None) -> bool: ...


class AlwaysBoundGuard:
    """Fail-closed default guard: every scope counts as bound.

    Used whenever no process-local sandbox provider is available; no
    event-driven or background cleanup may assume a scope is unbound.
    """

    def is_scope_bound(self, scope: str, user_id: str | None = None) -> bool:
        return True


def _default_provider_getter() -> object | None:
    """Return the current process's initialized sandbox provider, if any.

    The getter deliberately never initializes a provider: constructing an AIO
    provider has side effects (backend reconciliation, idle-checker threads)
    and a not-yet-initialized process cannot hold any in-memory sandbox
    binding yet.
    """

    from deerflow.sandbox.sandbox_provider import get_initialized_sandbox_provider

    return get_initialized_sandbox_provider()


class ProviderSandboxBindingGuard:
    """Sandbox binding guard backed by the current process's provider state.

    Calls the provider's read-only ``is_thread_bound(identity, user_id=...)``
    query. A provider that cannot answer (missing method) is treated as bound
    (fail closed); any exception from the provider or getter propagates to
    :func:`guard_is_bound`, which logs and also fails closed. When no provider
    has been initialized in this process there is no in-process active, warm or
    cached sandbox to protect, so the scope is reported unbound.
    """

    def __init__(self, provider_getter: Callable[[], object | None] | None = None) -> None:
        self._provider_getter = provider_getter or _default_provider_getter

    def is_scope_bound(self, scope: str, user_id: str | None = None) -> bool:
        provider = self._provider_getter()
        if provider is None:
            return False
        checker = getattr(provider, "is_thread_bound", None)
        if not callable(checker):
            return True
        return bool(checker(scope, user_id=user_id))


def guard_is_bound(guard: SandboxBindingGuard | None, scope: str, user_id: str | None = None) -> bool:
    """Ask ``guard`` whether ``scope`` is bound, failing closed on any doubt."""

    if guard is None:
        return True
    try:
        return bool(guard.is_scope_bound(scope, user_id=user_id))
    except Exception:
        logger.warning("Sandbox binding guard failed for scope %s; treating scope as bound (fail-closed)", scope, exc_info=True)
        return True


@dataclass(frozen=True)
class ThreadViewCleanupReport:
    """Outcome of reclaiming one thread's terminal chat views."""

    thread_id: str
    removed_run_ids: tuple[str, ...] = ()
    skipped_run_ids: tuple[str, ...] = ()
    stats: ViewStats = ViewStats()


@dataclass(frozen=True)
class TerminalRunCleanupResult:
    """Outcome of one :meth:`RunSkillViewLifecycle.cleanup_terminal_run` call."""

    run_id: str
    action: ViewAction
    stats: ViewStats = ViewStats()


def _session_dialect_name(session: Any) -> str:
    """Return a session's dialect name when inspectable, else an empty string."""

    bind = getattr(session, "bind", None)
    if bind is None:
        get_bind = getattr(session, "get_bind", None)
        if callable(get_bind):
            try:
                bind = get_bind()
            except Exception:
                bind = None
    dialect = getattr(bind, "dialect", None)
    name = getattr(dialect, "name", None)
    return name if isinstance(name, str) else ""


def _sum_stats(left: ViewStats, right: ViewStats) -> ViewStats:
    return ViewStats(
        files=left.files + right.files,
        dirs=left.dirs + right.dirs,
        apparent_bytes=left.apparent_bytes + right.apparent_bytes,
        reclaimed_bytes=left.reclaimed_bytes + right.reclaimed_bytes,
    )


def _skip_action_for_classification(classification: RunStatusClass) -> ViewAction:
    if classification is RunStatusClass.ACTIVE:
        return ViewAction.SKIP_ACTIVE
    if classification is RunStatusClass.RECOVERABLE:
        return ViewAction.SKIP_RECOVERABLE
    return ViewAction.SKIP_UNKNOWN


class RunSkillViewLifecycle:
    """Owns run-skill-view reclamation for one DeerFlow base directory.

    The lifecycle is the single owner of view removal outside
    :func:`app.agentplatform.resources.storage.create_run_skill_view`'s own
    failure rollback. It never touches frozen source versions
    (``resources/skills/<uuid>/versions/*``): every removal goes through
    :func:`safe_remove_tree` confined to the run-skill-views root.
    """

    def __init__(
        self,
        *,
        base_dir: str | Path,
        session_factory: Callable[[], Any] | None = None,
        guard: SandboxBindingGuard | None = None,
        settings_getter: Callable[[], RunSkillViewGcSettings] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._base_dir = Path(base_dir)
        self._session_factory = session_factory
        self._guard: SandboxBindingGuard | None = guard if guard is not None else AlwaysBoundGuard()
        self._settings_getter = settings_getter
        self._clock: Callable[[], datetime] = clock if clock is not None else (lambda: datetime.now(UTC))
        # In-process per-run serialization for terminal cleanup; the DB
        # recheck transaction supplies the cross-process lock on Postgres and
        # SQLite (see ``_open_terminal_recheck``).
        self._run_lock_entries: dict[str, list[Any]] = {}

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    @property
    def views_root(self) -> Path:
        return view_root(self._base_dir)

    def _settings(self) -> RunSkillViewGcSettings:
        if self._settings_getter is None:
            return RunSkillViewGcSettings()
        return self._settings_getter()

    def discard_prepared(self, run_id: str) -> ViewStats:
        """Remove the view and any staging directories prepared for ``run_id``.

        This is the immediate-compensation primitive: it is called when a
        canonical run preparation fails (or its snapshot is discarded), where
        the run record is being deleted anyway. It deletes only this run's
        final view directory and every ``.<key>-*`` staging entry; frozen
        source versions, other runs' views and other runs' staging are never
        touched. Removal is idempotent: a missing view/staging yields zero
        stats instead of an error. Synchronous by design so callers can run it
        on a worker thread (``asyncio.to_thread``).
        """

        canonical_key = canonical_run_key(run_id)
        root = view_root(self._base_dir)
        stats = safe_remove_tree(view_path(self._base_dir, run_id), root)
        try:
            entries = sorted(root.iterdir())
        except (FileNotFoundError, NotADirectoryError):
            entries = []
        for entry in entries:
            if is_staging_name_for_key(entry.name, canonical_key):
                stats = _sum_stats(stats, safe_remove_tree(entry, root))
        if stats.files or stats.dirs:
            logger.info("Discarded prepared run skill view for run %s: %s", run_id, stats)
        return stats

    async def cleanup_thread(self, thread_id: str, user_id: str | None = None) -> ThreadViewCleanupReport:
        """Reclaim the terminal chat views of one thread before its rows are deleted.

        Only chat runs (``operation_kind == "run"``) in a terminal status
        (``success``/``error``/``timeout``) are candidates; ``interrupted`` and
        active runs keep their frozen views, and no other thread is touched.
        Every terminal candidate is first checked against the sandbox binding
        guard over the full candidate scope set (bare run/thread ids and both
        canonical scopes, fail-closed); a bound or unreadable scope is skipped
        rather than removed, so a sandbox still serving or pooling the run's
        frozen view keeps it. With the default fail-closed guard every
        terminal candidate is skipped until T3 injects a provider-backed guard.
        ``user_id`` also feeds the guard query, but it does not filter rows:
        thread deletion is already owner-authorized by the caller, and
        filtering by the deleting user could miss terminal views owned by
        other users of the same thread. Without a session factory there is no
        way to enumerate runs, so this is a no-op report and the views stay
        for the TTL sweeper.
        """

        if self._session_factory is None:
            logger.debug("No session factory configured; skipping run skill view cleanup for thread %s", thread_id)
            return ThreadViewCleanupReport(thread_id=thread_id)
        from sqlalchemy import select

        from deerflow.persistence.run.model import RunRow

        async with self._session_factory() as session:
            result = await session.execute(select(RunRow.run_id, RunRow.status).where(RunRow.thread_id == thread_id, RunRow.operation_kind == "run"))
            rows = sorted(result.all())
        removed: list[str] = []
        skipped: list[str] = []
        stats = ViewStats()
        for run_id, status in rows:
            if classify_chat_status(status) is not RunStatusClass.TERMINAL:
                skipped.append(run_id)
                continue
            if self._is_scope_bound(run_id, thread_id, user_id):
                skipped.append(run_id)
                continue
            stats = _sum_stats(stats, await asyncio.to_thread(self.discard_prepared, run_id))
            removed.append(run_id)
        logger.info(
            "Run skill view cleanup for thread %s (user_id=%s): removed=%d skipped=%d files=%d",
            thread_id,
            user_id,
            len(removed),
            len(skipped),
            stats.files,
        )
        return ThreadViewCleanupReport(thread_id=thread_id, removed_run_ids=tuple(removed), skipped_run_ids=tuple(skipped), stats=stats)

    async def cleanup_terminal_run(
        self,
        run_id: str,
        kind: str,
        status: str | None,
        user_id: str | None = None,
        *,
        thread_id: str | None = None,
        terminal_at: datetime | None = None,
        enforce_grace: bool = True,
    ) -> TerminalRunCleanupResult:
        """Terminal-event cleanup entry for one run.

        The passed ``status`` is classified first: active, recoverable and
        unknown statuses skip immediately without touching the database or
        the guard. Terminal candidates are then serialized per run and through
        a database transaction lock:

        - an in-process per-run ``asyncio.Lock`` serializes concurrent cleanups
          in this lifecycle instance;
        - the database recheck opens a transaction that holds a row lock
          (``SELECT ... FOR UPDATE``) on PostgreSQL or a write lock
          (``BEGIN IMMEDIATE``) on SQLite across the guard, second recheck and
          atomic removal, so a concurrent resume/status write cannot slip
          between the check and the delete. The same row is re-read once more
          immediately before removal (also catching fault-injected/fake
          sessions); a status that became active/recoverable/unknown skips;
        - the sandbox binding guard is consulted over the full candidate scope
          set (bare run id, chat thread id when present, the workflow/chat
          canonical sandbox scopes, and the D1 ``chat_run_<run>:<thread>``
          scope; fail-closed on guard errors);
        - :func:`decide_action` applies the grace thresholds. With the default
          ``enforce_grace=True``, ``terminal_at`` is the only source of the
          view age: without it (or with a naive timestamp that cannot be aged
          against the clock) the age is unknown and the candidate
          conservatively waits (``SKIP_GRACE``). Event-path callers pass
          ``enforce_grace=False`` to reclaim a just-finished run immediately
          after the DB recheck and guard above; active/recoverable/unknown
          statuses, bound scopes and resumed rows still skip. A
          ``REMOVE_ORPHAN`` decision reclaims the view too (the run record is
          already gone, so the view would otherwise leak until the T4 sweep).
          Workflow ``failed`` runs must not be routed here by event callers
          (post-mortem retention is a T3 caller policy — only the T4 TTL
          sweeper may reclaim them); the pure classification still treats
          ``failed`` as terminal.
        """

        classification = _classify_kind_status(kind, status)
        if classification is not RunStatusClass.TERMINAL:
            action = _skip_action_for_classification(classification)
            logger.debug("Skipping run skill view cleanup for run %s: %s", run_id, action)
            return TerminalRunCleanupResult(run_id=run_id, action=action)
        async with self._run_lock(kind, run_id):
            return await self._cleanup_terminal_run_locked(
                run_id,
                kind,
                user_id=user_id,
                thread_id=thread_id,
                terminal_at=terminal_at,
                enforce_grace=enforce_grace,
            )

    async def _cleanup_terminal_run_locked(
        self,
        run_id: str,
        kind: str,
        *,
        user_id: str | None,
        thread_id: str | None,
        terminal_at: datetime | None,
        enforce_grace: bool,
    ) -> TerminalRunCleanupResult:
        settings = self._settings()
        age_seconds = self._age_seconds(terminal_at)
        state, session, session_cm = await self._open_locked_recheck(run_id, kind)
        try:
            db_exists, effective_status, row_thread_id, row_user_id = state
            effective_thread_id = row_thread_id or thread_id
            effective_user_id = row_user_id or user_id
            sandbox_bound = self._is_scope_bound(run_id, effective_thread_id, effective_user_id)
            action = decide_action(
                kind=kind,
                status=effective_status,
                age_seconds=age_seconds,
                settings=settings,
                db_exists=db_exists,
                sandbox_bound=sandbox_bound,
                enforce_grace=enforce_grace,
            )
            if action not in (ViewAction.REMOVE, ViewAction.REMOVE_ORPHAN):
                logger.debug("Skipping run skill view cleanup for run %s: %s", run_id, action)
                return TerminalRunCleanupResult(run_id=run_id, action=action)
            # Re-read the row inside the same locked transaction immediately
            # before the destructive step. On real engines the row/write lock
            # keeps this stable; on fake sessions injected by tests it proves a
            # resume that landed after the first recheck still wins.
            verified = await self._read_run_state(session, run_id, kind) if session is not None else state
            v_exists, v_status, v_thread_id, v_user_id = verified
            v_thread_effective = v_thread_id or thread_id
            if v_thread_effective != effective_thread_id or (v_user_id and v_user_id != effective_user_id):
                effective_thread_id = v_thread_effective
                if v_user_id:
                    effective_user_id = v_user_id
                sandbox_bound = self._is_scope_bound(run_id, effective_thread_id, effective_user_id)
            effective_status = v_status
            action = decide_action(
                kind=kind,
                status=v_status,
                age_seconds=age_seconds,
                settings=settings,
                db_exists=v_exists,
                sandbox_bound=sandbox_bound,
                enforce_grace=enforce_grace,
            )
            if action in (ViewAction.REMOVE, ViewAction.REMOVE_ORPHAN):
                stats = await asyncio.to_thread(self.discard_prepared, run_id)
                logger.info("Removed run skill view for terminal run %s (%s): %s", run_id, effective_status, stats)
                return TerminalRunCleanupResult(run_id=run_id, action=action, stats=stats)
            logger.debug("Skipping run skill view cleanup for run %s: %s", run_id, action)
            return TerminalRunCleanupResult(run_id=run_id, action=action)
        finally:
            if session_cm is not None:
                try:
                    await session_cm.__aexit__(None, None, None)
                except Exception:
                    logger.warning("Failed to close run skill view recheck session for run %s (non-fatal)", run_id, exc_info=True)

    @asynccontextmanager
    async def _run_lock(self, kind: str, run_id: str):
        """Serialize cleanup of one run inside this lifecycle instance."""

        key = f"{kind}:{run_id}"
        entry = self._run_lock_entries.get(key)
        if entry is None:
            entry = [asyncio.Lock(), 0]
            self._run_lock_entries[key] = entry
        entry[1] += 1
        try:
            async with entry[0]:
                yield
        finally:
            entry[1] -= 1
            if entry[1] == 0 and self._run_lock_entries.get(key) is entry:
                del self._run_lock_entries[key]

    async def _open_locked_recheck(
        self,
        run_id: str,
        kind: str,
    ) -> tuple[tuple[bool, str | None, str | None, str | None], Any, Any]:
        """Open a transaction that locks the run row across the cleanup."""

        if self._session_factory is None:
            return (False, None, None, None), None, None
        session_cm = self._session_factory()
        session = await session_cm.__aenter__()
        try:
            dialect = _session_dialect_name(session)
            if dialect == "sqlite":
                from sqlalchemy import text

                # BEGIN IMMEDIATE takes SQLite's write lock before the recheck,
                # so a concurrent resume/status write cannot commit between
                # the recheck and the atomic rename/delete.
                await session.execute(text("BEGIN IMMEDIATE"))
            state = await self._read_run_state(session, run_id, kind, for_update=dialect in {"postgresql", "postgres"})
        except BaseException:
            try:
                await session_cm.__aexit__(None, None, None)
            except Exception:
                pass
            raise
        return state, session, session_cm

    async def _read_run_state(
        self,
        session: Any,
        run_id: str,
        kind: str,
        *,
        for_update: bool = False,
    ) -> tuple[bool, str | None, str | None, str | None]:
        """Read one run row; return ``(exists, status, thread_id, user_id)``."""

        from sqlalchemy import select

        if kind == CHAT_RUN_KIND:
            from deerflow.persistence.run.model import RunRow

            statement = select(RunRow.status, RunRow.thread_id, RunRow.user_id, RunRow.operation_kind).where(RunRow.run_id == run_id)
        elif kind == WORKFLOW_RUN_KIND:
            from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow

            statement = select(WorkflowV2RunRow.status, WorkflowV2RunRow.created_by).where(WorkflowV2RunRow.run_id == run_id)
        else:
            return False, None, None, None
        if for_update:
            statement = statement.with_for_update()
        row = (await session.execute(statement)).first()
        if row is None:
            return False, None, None, None
        if kind == CHAT_RUN_KIND:
            operation_kind = row[3] if len(row) > 3 else "run"
            if operation_kind is not None and operation_kind != "run":
                return True, None, row[1], row[2]
            return True, row[0], row[1], row[2]
        return True, row[0], None, row[1] if len(row) > 1 else None

    async def _recheck_run(self, run_id: str, kind: str) -> tuple[bool, str | None, str | None]:
        """Re-read the run row; return ``(db_exists, status, thread_id)``.

        Without a session factory the row cannot be verified, which is
        treated as a missing record (orphan semantics); the grace and guard
        gates still apply downstream.
        """

        if self._session_factory is None:
            return False, None, None
        async with self._session_factory() as session:
            db_exists, status, thread_id, _user_id = await self._read_run_state(session, run_id, kind)
        return db_exists, status, thread_id

    def _age_seconds(self, terminal_at: datetime | None) -> float | None:
        if terminal_at is None:
            return None
        try:
            return (self._clock() - terminal_at).total_seconds()
        except TypeError:
            # A naive terminal_at cannot be aged against a timezone-aware
            # clock; an unknown age must never turn into removal.
            return None

    def _candidate_scopes(self, run_id: str, thread_id: str | None) -> tuple[str, ...]:
        """Return every sandbox identity that may hold this run's frozen view.

        Legacy Chat sandboxes are keyed by ``thread_id``, canonical Chat runs
        use the D1 ``chat_canonical_sandbox_scope(thread_id, run_id)`` sweep,
        workflow tool nodes use the bare ``run_id`` and the workflow run
        session uses ``canonical_sandbox_scope(run_id, run_id)``. The older
        run-level chat scope ``canonical_sandbox_scope(thread_id, run_id)`` is
        retained for compatibility. Invalid/legacy thread ids cannot form a
        chat canonical scope (the D1 resolver never emits one for them) and
        simply skip that candidate. Duplicates are collapsed while preserving
        order.
        """

        scopes = [run_id, canonical_sandbox_scope(run_id, run_id)]
        if thread_id:
            scopes.append(thread_id)
            scopes.append(canonical_sandbox_scope(thread_id, run_id))
            try:
                scopes.append(chat_canonical_sandbox_scope(thread_id, run_id))
            except ValueError:
                pass
        return tuple(dict.fromkeys(scopes))

    def _is_scope_bound(self, run_id: str, thread_id: str | None, user_id: str | None) -> bool:
        """Return whether any candidate scope is sandbox-bound (fail-closed)."""

        return any(guard_is_bound(self._guard, scope, user_id) for scope in self._candidate_scopes(run_id, thread_id))

    async def sweep(self, *args: Any, **kwargs: Any) -> None:
        """Periodic TTL sweep — planned for T4 (item 10 T4)."""

        raise NotImplementedError("Run skill view TTL sweep is planned for T4")


def _classify_kind_status(kind: str | None, status: object) -> RunStatusClass:
    if kind == CHAT_RUN_KIND:
        return classify_chat_status(status)
    if kind == WORKFLOW_RUN_KIND:
        return classify_workflow_status(status)
    return RunStatusClass.UNKNOWN
