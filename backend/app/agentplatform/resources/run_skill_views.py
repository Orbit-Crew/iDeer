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
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from app.agentplatform.resources.canonical_sandbox import canonical_run_key, canonical_sandbox_scope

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


def safe_remove_tree(path: str | Path, root: str | Path) -> ViewStats:
    """Remove a view/staging directory tree below ``root`` safely and idempotently.

    The target must be strictly inside ``root``, must not be reached through a
    symlink, and must be a real directory tree containing no symlinks or
    non-regular entries. Only directories are chmodded (0755) before deletion;
    file modes are untouched so hard links never mutate frozen source inodes.
    A missing target is treated as already removed and returns zero stats.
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
    stats = _scan_tree(target)
    for dirpath, _dirnames, _filenames in os.walk(target, topdown=True, followlinks=False):
        os.chmod(dirpath, 0o755)
    shutil.rmtree(target)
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

    Until T3 injects a real provider-backed guard, no event-driven or
    background cleanup may assume a scope is unbound.
    """

    def is_scope_bound(self, scope: str, user_id: str | None = None) -> bool:
        return True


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
        terminal_at: datetime | None = None,
        enforce_grace: bool = True,
    ) -> TerminalRunCleanupResult:
        """Terminal-event cleanup seam for one run (call sites land in T3).

        The passed ``status`` is classified first: active, recoverable and
        unknown statuses skip immediately without touching the database or
        the guard. Terminal candidates then go through the same fail-closed
        gates as the TTL sweeper:

        - a database recheck re-reads the run row, so a run resumed between
          the event and the cleanup is never deleted;
        - the sandbox binding guard is consulted over the full candidate
          scope set (bare run id, chat thread id when present, and both the
          workflow and chat canonical sandbox scopes; fail-closed on guard
          errors);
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
          ``failed`` as terminal. Per-run locking and atomic rename-to-trash
          are deferred to T3/T4.
        """

        classification = _classify_kind_status(kind, status)
        if classification is not RunStatusClass.TERMINAL:
            action = _skip_action_for_classification(classification)
            logger.debug("Skipping run skill view cleanup for run %s: %s", run_id, action)
            return TerminalRunCleanupResult(run_id=run_id, action=action)
        db_exists, effective_status, thread_id = await self._recheck_run(run_id, kind)
        age_seconds = self._age_seconds(terminal_at)
        sandbox_bound = self._is_scope_bound(run_id, thread_id, user_id)
        action = decide_action(
            kind=kind,
            status=effective_status,
            age_seconds=age_seconds,
            settings=self._settings(),
            db_exists=db_exists,
            sandbox_bound=sandbox_bound,
            enforce_grace=enforce_grace,
        )
        if action in (ViewAction.REMOVE, ViewAction.REMOVE_ORPHAN):
            stats = await asyncio.to_thread(self.discard_prepared, run_id)
            logger.info("Removed run skill view for terminal run %s (%s): %s", run_id, effective_status, stats)
            return TerminalRunCleanupResult(run_id=run_id, action=action, stats=stats)
        logger.debug("Skipping run skill view cleanup for run %s: %s", run_id, action)
        return TerminalRunCleanupResult(run_id=run_id, action=action)

    async def _recheck_run(self, run_id: str, kind: str) -> tuple[bool, str | None, str | None]:
        """Re-read the run row; return ``(db_exists, status, thread_id)``.

        Without a session factory the row cannot be verified, which is
        treated as a missing record (orphan semantics); the grace and guard
        gates still apply downstream.
        """

        if self._session_factory is None:
            return False, None, None
        from sqlalchemy import select

        if kind == CHAT_RUN_KIND:
            from deerflow.persistence.run.model import RunRow

            statement = select(RunRow.status, RunRow.thread_id).where(RunRow.run_id == run_id)
        elif kind == WORKFLOW_RUN_KIND:
            from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow

            statement = select(WorkflowV2RunRow.status).where(WorkflowV2RunRow.run_id == run_id)
        else:
            return False, None, None
        async with self._session_factory() as session:
            row = (await session.execute(statement)).first()
        if row is None:
            return False, None, None
        if kind == CHAT_RUN_KIND:
            return True, row[0], row[1]
        return True, row[0], None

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

        Chat sandboxes are keyed by ``thread_id`` today, workflow tool nodes
        by the bare ``run_id`` and the workflow run session by
        ``canonical_sandbox_scope(run_id, run_id)``; a run-level chat scope
        ``canonical_sandbox_scope(thread_id, run_id)`` is also checked for
        providers (and the D1 direction) that key chat sandboxes on the frozen
        run. Duplicates are collapsed while preserving order.
        """

        scopes = [run_id, canonical_sandbox_scope(run_id, run_id)]
        if thread_id:
            scopes.append(thread_id)
            scopes.append(canonical_sandbox_scope(thread_id, run_id))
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
