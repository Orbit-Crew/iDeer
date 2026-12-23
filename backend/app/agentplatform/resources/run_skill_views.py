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
10 T2/T4): the pure status classification / decision table, the fail-closed
sandbox binding guard protocol, :class:`RunSkillViewLifecycle` which wires
immediate compensation (``discard_prepared``), thread-deletion reclamation
(``cleanup_thread``), the terminal-event cleanup seam
(``cleanup_terminal_run``) and the periodic TTL ``sweep`` (terminal grace,
DB-less orphans, staging/trash, single-flight locking and structured reports)
onto the safe file primitives above.
"""

from __future__ import annotations

import asyncio
import errno
import logging
import os
import re
import shutil
import stat
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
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
    """TTL GC thresholds for run-skill-view reclamation (defaults per item 10).

    Values match :class:`app.agentplatform.config.enterprise_config.RunSkillViewsConfig`
    defaults; callers inject a getter backed by the enterprise config loader
    so each sweep reads a fresh hot-reloaded section.
    """

    gc_interval_seconds: float = 3600.0
    grace_seconds: float = 86400.0
    orphan_grace_seconds: float = 86400.0
    staging_grace_seconds: float = 3600.0


def settings_from_enterprise_config(config: Any) -> RunSkillViewGcSettings:
    """Build lifecycle settings from a hot-loaded config object.

    *config* is the enterprise config (:class:`app.agentplatform.config.
    enterprise_config.EnterpriseConfig`, which carries the validated
    ``run_skill_views`` section) or an injected test double exposing the same
    attribute. Missing or malformed ``run_skill_views`` values fall back to
    the conservative defaults (24h terminal/orphan grace, 1h staging grace,
    1h interval) instead of raising from a background cleanup path.
    """

    defaults = RunSkillViewGcSettings()
    section = getattr(config, "run_skill_views", None)
    if section is None:
        return defaults

    def _seconds(name: str, default: float) -> float:
        raw = getattr(section, name, default)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            return default
        return max(0.0, float(raw))

    return RunSkillViewGcSettings(
        gc_interval_seconds=_seconds("gc_interval_seconds", defaults.gc_interval_seconds),
        grace_seconds=_seconds("grace_seconds", defaults.grace_seconds),
        orphan_grace_seconds=_seconds("orphan_grace_seconds", defaults.orphan_grace_seconds),
        staging_grace_seconds=_seconds("staging_grace_seconds", defaults.staging_grace_seconds),
    )


def load_run_skill_view_gc_settings(config_getter: Callable[[], Any] | None = None) -> RunSkillViewGcSettings:
    """Load settings through ``config_getter`` (default: the enterprise config loader).

    A config read failure is non-fatal for background cleanup and falls back
    to the default thresholds.
    """

    try:
        if config_getter is None:
            from app.agentplatform.config.enterprise_config import get_enterprise_config

            config = get_enterprise_config()
        else:
            config = config_getter()
    except Exception:
        logger.warning("Could not read run_skill_views config; using default GC settings (non-fatal)", exc_info=True)
        return RunSkillViewGcSettings()
    return settings_from_enterprise_config(config)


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

    def is_run_bound(self, run_key: str, *, user_id: str | None = None) -> bool:
        """Yes if provider binds this run key (orphan view; no DB/thread identity).

        Delegates to the provider's read-only ``is_run_bound`` query (which
        scans in-process active/warm/cached/teardown identities for raw run ids,
        Workflow canonical scopes and D1 Chat canonical scopes). A provider
        that exists but cannot answer the run-dimension query fails closed
        (treated as bound); with no initialized provider there is no
        in-process binding to protect. When the provider answers unbound the
        computable per-scope queries (raw run key and workflow canonical
        scope) are also consulted so deterministic sandbox ids are covered.
        """

        provider = self._provider_getter()
        if provider is None:
            return False
        checker = getattr(provider, "is_run_bound", None)
        if not callable(checker):
            return True
        if bool(checker(run_key, user_id=user_id)):
            return True
        return any(self.is_scope_bound(scope, user_id=user_id) for scope in dict.fromkeys((run_key, canonical_sandbox_scope(run_key, run_key))))


def guard_is_bound(guard: SandboxBindingGuard | None, scope: str, user_id: str | None = None) -> bool:
    """Ask ``guard`` whether ``scope`` is bound, failing closed on any doubt."""

    if guard is None:
        return True
    try:
        return bool(guard.is_scope_bound(scope, user_id=user_id))
    except Exception:
        logger.warning("Sandbox binding guard failed for scope %s; treating scope as bound (fail-closed)", scope, exc_info=True)
        return True


def guard_run_is_bound(guard: SandboxBindingGuard | None, run_key: str, user_id: str | None = None) -> bool:
    """Ask ``guard`` whether any binding references canonical run key *run_key*.

    Used for orphan views, which have no DB row or thread id. A guard that
    offers ``is_run_bound`` is used directly; guards implementing only the
    per-scope query are consulted for the computable scopes (bare run key and
    workflow canonical scope). Missing guards and exceptions fail closed.
    """

    if guard is None:
        return True
    checker = getattr(guard, "is_run_bound", None)
    if callable(checker):
        try:
            return bool(checker(run_key, user_id=user_id))
        except Exception:
            logger.warning("Sandbox run-binding guard failed for run key %s; treating run as bound (fail-closed)", run_key, exc_info=True)
            return True
    scopes = tuple(dict.fromkeys((run_key, canonical_sandbox_scope(run_key, run_key))))
    return any(guard_is_bound(guard, scope, user_id) for scope in scopes)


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


SWEEP_SCOPE_GATEWAY = "gateway"
SWEEP_SCOPE_WORKFLOW = "workflow"
SWEEP_ADVISORY_LOCK_KEY = "ideer.run_skill_view_gc"
_SWEEP_INITIAL_DELAY_SECONDS = 30.0
_SWEEP_DISABLED_POLL_SECONDS = 60.0
_BULK_QUERY_CHUNK_SIZE = 400


class RunSkillViewSweepScope(StrEnum):
    """Process partition owning one periodic run-skill-view sweep."""

    GATEWAY = SWEEP_SCOPE_GATEWAY
    WORKFLOW = SWEEP_SCOPE_WORKFLOW


@dataclass(frozen=True)
class RunSkillViewSweepReport:
    """Structured outcome of one :meth:`RunSkillViewLifecycle.sweep` pass.

    ``removed`` is the total number of removed directories (``removed_views`` +
    ``removed_orphans`` + ``removed_staging`` + ``removed_trash``). ``skipped``
    maps each skip reason to its count. ``files``/``dirs``/``apparent_bytes``
    and ``reclaimed_bytes`` aggregate only actually removed trees;
    ``reclaimed_bytes`` counts bytes of files whose ``st_nlink == 1`` (hard
    links to frozen Skill sources free no data blocks when unlinked).
    """

    scope: str
    scanned: int = 0
    removed: int = 0
    removed_views: int = 0
    removed_orphans: int = 0
    removed_staging: int = 0
    removed_trash: int = 0
    skipped: Mapping[str, int] = field(default_factory=dict)
    errors: int = 0
    files: int = 0
    dirs: int = 0
    apparent_bytes: int = 0
    reclaimed_bytes: int = 0
    elapsed_ms: float = 0.0
    lock_acquired: bool = True

    def skipped_count(self, reason: str) -> int:
        return int(self.skipped.get(reason, 0))


_ENTRY_VIEW = "view"
_ENTRY_STAGING = "staging"
_ENTRY_TRASH = "trash"
_ENTRY_OTHER = "other"
_ENTRY_SYMLINK = "symlink"
_ENTRY_NOT_DIRECTORY = "not_directory"


@dataclass(frozen=True)
class _ScannedViewEntry:
    name: str
    path: Path
    kind: str
    age_seconds: float | None
    inode: int | None = None
    uuid_version: int | None = None


@dataclass(frozen=True)
class _ChatRunState:
    status: object
    thread_id: object
    user_id: object
    operation_kind: object
    updated_at: object
    created_at: object


@dataclass(frozen=True)
class _WorkflowRunState:
    status: object
    user_id: object
    updated_at: object
    created_at: object


@dataclass(frozen=True)
class _DbViewState:
    chat: _ChatRunState | None = None
    workflow: _WorkflowRunState | None = None


@dataclass
class _SweepAccumulator:
    scanned: int = 0
    removed_views: int = 0
    removed_orphans: int = 0
    removed_staging: int = 0
    removed_trash: int = 0
    errors: int = 0
    files: int = 0
    dirs: int = 0
    apparent_bytes: int = 0
    reclaimed_bytes: int = 0
    skipped: dict[str, int] = field(default_factory=dict)

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1

    def add_stats(self, stats: ViewStats) -> None:
        self.files += stats.files
        self.dirs += stats.dirs
        self.apparent_bytes += stats.apparent_bytes
        self.reclaimed_bytes += stats.reclaimed_bytes


def _coerce_utc_datetime(value: Any) -> datetime | None:
    """Normalize a DB/clock datetime to UTC; tz-naive values are treated as UTC.

    SQLite returns naive datetimes for ``DateTime(timezone=True)`` columns while
    the ORM writes UTC; treating naive values as UTC keeps the TTL sweep usable
    on SQLite. Unparseable/missing values stay ``None`` (unknown age waits).
    """

    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        try:
            return value.astimezone(UTC)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
        return _coerce_utc_datetime(parsed)
    return None


def _skip_reason_for_action(action: ViewAction) -> str:
    if action is ViewAction.SKIP_ACTIVE:
        return "active"
    if action is ViewAction.SKIP_RECOVERABLE:
        return "recoverable"
    if action is ViewAction.SKIP_GRACE:
        return "grace"
    if action is ViewAction.SKIP_SANDBOX_BOUND:
        return "sandbox_bound"
    if action is ViewAction.SKIP_UNKNOWN:
        return "unknown"
    return "other"


def _scan_view_root(root: Path, now_ts: float) -> tuple[list[_ScannedViewEntry], list[tuple[str, str]]]:
    """List ``root`` entries without deleting anything (runs off the event loop)."""

    entries: list[_ScannedViewEntry] = []
    failures: list[tuple[str, str]] = []
    try:
        root_metadata = root.lstat()
    except FileNotFoundError:
        return entries, failures
    except OSError as exc:
        return entries, [(str(root.name or root), f"view root stat failed: {exc}")]
    if stat.S_ISLNK(root_metadata.st_mode):
        return entries, [(str(root.name or root), "view root is a symlink; refusing to scan")]
    if not stat.S_ISDIR(root_metadata.st_mode):
        return entries, [(str(root.name or root), "view root is not a directory; refusing to scan")]
    try:
        paths = sorted(root.iterdir(), key=lambda path: path.name)
    except FileNotFoundError:
        return entries, failures
    except OSError as exc:
        return entries, [(str(root.name or root), f"view root listing failed: {exc}")]

    for path in paths:
        name = path.name
        try:
            metadata = path.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            failures.append((name, f"lstat failed: {exc}"))
            continue
        if stat.S_ISLNK(metadata.st_mode):
            entries.append(_ScannedViewEntry(name=name, path=path, kind=_ENTRY_SYMLINK, age_seconds=None, inode=metadata.st_ino))
            continue
        if not stat.S_ISDIR(metadata.st_mode):
            entries.append(_ScannedViewEntry(name=name, path=path, kind=_ENTRY_NOT_DIRECTORY, age_seconds=None, inode=metadata.st_ino))
            continue
        if is_trash_name(name):
            kind = _ENTRY_TRASH
        elif is_staging_name(name):
            kind = _ENTRY_STAGING
        elif is_view_entry_name(name):
            kind = _ENTRY_VIEW
        else:
            kind = _ENTRY_OTHER
        uuid_version = None
        if kind == _ENTRY_VIEW:
            try:
                uuid_version = uuid.UUID(name).version
            except ValueError:
                uuid_version = None
        entries.append(
            _ScannedViewEntry(
                name=name,
                path=path,
                kind=kind,
                age_seconds=now_ts - metadata.st_mtime,
                inode=metadata.st_ino,
                uuid_version=uuid_version,
            )
        )
    return entries, failures


def _recheck_directory_entry(path: Path, now_ts: float) -> tuple[bool, bool, int | None, float | None]:
    """Re-stat one orphan candidate immediately before removal (off-loop)."""

    try:
        metadata = path.lstat()
    except FileNotFoundError:
        return False, False, None, None
    if stat.S_ISLNK(metadata.st_mode) or not stat.S_ISDIR(metadata.st_mode):
        return True, False, metadata.st_ino, None
    return True, True, metadata.st_ino, now_ts - metadata.st_mtime


def _chunks(values: Sequence[str], size: int) -> list[list[str]]:
    return [list(values[index : index + size]) for index in range(0, len(values), size)]


async def _close_session_quietly(session_cm: Any, label: str) -> None:
    if session_cm is None:
        return
    try:
        await session_cm.__aexit__(None, None, None)
    except Exception:
        logger.warning("%s close failed (non-fatal)", label, exc_info=True)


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
        # Process-local single-flight guard for periodic sweeps; Postgres
        # deployments additionally hold a session advisory lock.
        self._sweep_lock = asyncio.Lock()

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
        now: datetime | None = None,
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
                now=now,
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
        now: datetime | None = None,
    ) -> TerminalRunCleanupResult:
        settings = self._settings()
        age_seconds = self._age_seconds(terminal_at, now)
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

    def _age_seconds(self, terminal_at: datetime | None, reference_now: datetime | None = None) -> float | None:
        if terminal_at is None:
            return None
        reference = reference_now if reference_now is not None else self._clock()
        try:
            return (reference - terminal_at).total_seconds()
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

    async def sweep(
        self,
        scope: str | RunSkillViewSweepScope = RunSkillViewSweepScope.GATEWAY,
        *,
        now: datetime | None = None,
    ) -> RunSkillViewSweepReport:
        """Scan, plan and apply one TTL sweep pass for a process partition.

        ``gateway`` reclaims terminal Chat run views, DB-less orphan views,
        abandoned staging directories and leftover trash entries; ``workflow``
        reclaims terminal Workflow run views (including ``failed`` only once
        past the terminal grace) and skips everything else. Each partition
        skips the other partition's run views, so the gateway never deletes a
        workflow view and the workflow-worker never deletes a chat view or an
        orphan/staging/trash entry.

        Single-flight: an in-process ``asyncio.Lock`` skips overlapping passes
        (``skipped["lock_busy"]``); PostgreSQL deployments also take a
        non-blocking session advisory lock
        (``pg_try_advisory_lock(hashtext('ideer.run_skill_view_gc'))``) held for
        the whole pass and released in ``finally``. SQLite relies on the
        process-local lock plus the atomic-rename removal primitive.

        Terminal-run age is the DB row's ``updated_at`` (``created_at``
        fallback); orphan/staging/trash age is the directory mtime. Missing or
        unparseable times are unknown and wait conservatively. Without a
        session factory (memory database), view directories are skipped
        (fail-closed, ``skipped["no_session"]``) while staging/trash entries
        are still reclaimed. Every entry is isolated: a failure is counted in
        ``errors`` and logged with its key and reason without aborting the
        pass.
        """

        started = time.monotonic()
        scope_value = RunSkillViewSweepScope(scope)
        settings = self._settings()
        now_dt = _coerce_utc_datetime(now) if now is not None else _coerce_utc_datetime(self._clock())
        if now_dt is None:
            now_dt = datetime.now(UTC)
        acc = _SweepAccumulator()
        lock_acquired = True

        def finish() -> RunSkillViewSweepReport:
            report = RunSkillViewSweepReport(
                scope=scope_value.value,
                scanned=acc.scanned,
                removed=acc.removed_views + acc.removed_orphans + acc.removed_staging + acc.removed_trash,
                removed_views=acc.removed_views,
                removed_orphans=acc.removed_orphans,
                removed_staging=acc.removed_staging,
                removed_trash=acc.removed_trash,
                skipped=dict(acc.skipped),
                errors=acc.errors,
                files=acc.files,
                dirs=acc.dirs,
                apparent_bytes=acc.apparent_bytes,
                reclaimed_bytes=acc.reclaimed_bytes,
                elapsed_ms=(time.monotonic() - started) * 1000.0,
                lock_acquired=lock_acquired,
            )
            self._log_sweep_report(report)
            return report

        if self._sweep_lock.locked():
            acc.skip("lock_busy")
            lock_acquired = False
            return finish()
        await self._sweep_lock.acquire()
        lock_session_cm: Any = None
        lock_session: Any = None
        pg_lock_held = False
        try:
            if self._session_factory is not None:
                try:
                    lock_session_cm = self._session_factory()
                    try:
                        lock_session = await lock_session_cm.__aenter__()
                    except BaseException:
                        lock_session_cm = None
                        raise
                    dialect = _session_dialect_name(lock_session)
                except Exception:
                    logger.warning("Run skill view sweep could not open a DB session for single-flight locking (non-fatal)", exc_info=True)
                    lock_session_cm = None
                    lock_session = None
                    acc.errors += 1
                    acc.skip("lock_error")
                    lock_acquired = False
                    return finish()
                if dialect in {"postgresql", "postgres"}:
                    try:
                        from sqlalchemy import text

                        outcome = await lock_session.execute(
                            text("SELECT pg_try_advisory_lock(hashtext(:lock_key))"),
                            {"lock_key": SWEEP_ADVISORY_LOCK_KEY},
                        )
                        pg_lock_held = bool(outcome.scalar())
                    except Exception:
                        logger.warning("Run skill view sweep failed to acquire Postgres advisory lock (non-fatal)", exc_info=True)
                        acc.errors += 1
                        acc.skip("lock_error")
                        lock_acquired = False
                        return finish()
                    if not pg_lock_held:
                        acc.skip("lock_busy")
                        lock_acquired = False
                        return finish()
                else:
                    # SQLite / unknown dialect: the process-local lock is the
                    # single-flight guard; no cross-process session is held.
                    await _close_session_quietly(lock_session_cm, "Run skill view sweep lock session")
                    lock_session_cm = None
                    lock_session = None

            await self._sweep_locked(scope_value, now_dt, settings, acc)
            return finish()
        finally:
            if pg_lock_held and lock_session is not None:
                try:
                    from sqlalchemy import text

                    await lock_session.execute(
                        text("SELECT pg_advisory_unlock(hashtext(:lock_key))"),
                        {"lock_key": SWEEP_ADVISORY_LOCK_KEY},
                    )
                except Exception:
                    logger.warning("Run skill view sweep failed to release Postgres advisory lock (non-fatal)", exc_info=True)
            if lock_session_cm is not None:
                await _close_session_quietly(lock_session_cm, "Run skill view sweep lock session")
            self._sweep_lock.release()

    def _log_sweep_report(self, report: RunSkillViewSweepReport) -> None:
        if report.removed or report.errors:
            logger.info(
                "Run skill view sweep (scope=%s): scanned=%d removed=%d (views=%d orphans=%d staging=%d trash=%d) skipped=%s errors=%d files=%d dirs=%d apparent_bytes=%d reclaimed_bytes=%d elapsed_ms=%.1f",
                report.scope,
                report.scanned,
                report.removed,
                report.removed_views,
                report.removed_orphans,
                report.removed_staging,
                report.removed_trash,
                dict(report.skipped),
                report.errors,
                report.files,
                report.dirs,
                report.apparent_bytes,
                report.reclaimed_bytes,
                report.elapsed_ms,
            )
        else:
            logger.debug(
                "Run skill view sweep (scope=%s): scanned=%d removed=0 skipped=%s errors=0 elapsed_ms=%.1f",
                report.scope,
                report.scanned,
                dict(report.skipped),
                report.elapsed_ms,
            )

    async def _sweep_locked(
        self,
        scope: RunSkillViewSweepScope,
        now_dt: datetime,
        settings: RunSkillViewGcSettings,
        acc: _SweepAccumulator,
    ) -> None:
        root = self.views_root
        now_ts = now_dt.timestamp()
        entries, failures = await asyncio.to_thread(_scan_view_root, root, now_ts)
        acc.scanned = len(entries)
        for key, reason in failures:
            acc.errors += 1
            logger.warning("Run skill view sweep scan failed for %s: %s", key, reason)
        if not entries:
            return

        view_entries: list[_ScannedViewEntry] = []
        for entry in entries:
            if entry.kind == _ENTRY_VIEW:
                view_entries.append(entry)
            elif entry.kind in (_ENTRY_STAGING, _ENTRY_TRASH):
                if scope is RunSkillViewSweepScope.WORKFLOW:
                    acc.skip("other_partition")
                    continue
                await self._sweep_staging_or_trash_entry(entry, settings, acc)
            elif entry.kind == _ENTRY_SYMLINK:
                acc.skip("symlink")
            elif entry.kind == _ENTRY_NOT_DIRECTORY:
                acc.skip("not_directory")
            else:
                acc.skip("non_uuid")
        if not view_entries:
            return
        if self._session_factory is None:
            for _entry in view_entries:
                acc.skip("no_session")
            return
        try:
            states = await self._load_run_states([entry.name for entry in view_entries])
        except Exception:
            logger.warning("Run skill view sweep failed to load run states; skipping %d view directories (non-fatal)", len(view_entries), exc_info=True)
            acc.errors += 1
            for _entry in view_entries:
                acc.skip("db_error")
            return
        for entry in view_entries:
            try:
                await self._sweep_view_entry(entry, scope, states.get(entry.name), settings, now_dt, acc)
            except Exception as exc:
                acc.errors += 1
                logger.warning("Run skill view sweep failed for entry %s: %s", entry.name, exc, exc_info=True)

    async def _sweep_staging_or_trash_entry(
        self,
        entry: _ScannedViewEntry,
        settings: RunSkillViewGcSettings,
        acc: _SweepAccumulator,
    ) -> None:
        action = decide_action(
            kind=None,
            status=None,
            age_seconds=entry.age_seconds,
            settings=settings,
            is_staging=True,
        )
        if action is not ViewAction.REMOVE_STAGING:
            acc.skip(_skip_reason_for_action(action))
            return
        try:
            stats = await asyncio.to_thread(safe_remove_tree, entry.path, self.views_root)
        except Exception as exc:
            acc.errors += 1
            logger.warning("Run skill view sweep failed to remove %s entry %s: %s", entry.kind, entry.name, exc, exc_info=True)
            return
        if not (stats.files or stats.dirs):
            acc.skip("vanished")
            return
        if entry.kind == _ENTRY_TRASH:
            acc.removed_trash += 1
        else:
            acc.removed_staging += 1
        acc.add_stats(stats)
        logger.debug("Run skill view sweep removed %s entry %s: %s", entry.kind, entry.name, stats)

    async def _sweep_view_entry(
        self,
        entry: _ScannedViewEntry,
        scope: RunSkillViewSweepScope,
        state: _DbViewState | None,
        settings: RunSkillViewGcSettings,
        now_dt: datetime,
        acc: _SweepAccumulator,
    ) -> None:
        if state is None or (state.chat is None and state.workflow is None):
            await self._sweep_orphan_view_entry(entry, scope, settings, now_dt, acc)
            return

        if scope is RunSkillViewSweepScope.GATEWAY:
            if state.workflow is not None:
                # Workflow views are owned by the workflow-worker process; the
                # gateway must never delete them even when terminal.
                acc.skip("other_partition")
                return
            chat = state.chat
            if chat is None or chat.operation_kind not in (None, "run"):
                acc.skip("unknown")
                return
            kind = CHAT_RUN_KIND
            status = chat.status
            user_id = chat.user_id if isinstance(chat.user_id, str) else None
            thread_id = chat.thread_id if isinstance(chat.thread_id, str) else None
            terminal_at = _coerce_utc_datetime(chat.updated_at) or _coerce_utc_datetime(chat.created_at)
        else:
            if state.chat is not None:
                acc.skip("other_partition")
                return
            workflow = state.workflow
            if workflow is None:
                acc.skip("unknown")
                return
            kind = WORKFLOW_RUN_KIND
            status = workflow.status
            user_id = workflow.user_id if isinstance(workflow.user_id, str) else None
            thread_id = None
            terminal_at = _coerce_utc_datetime(workflow.updated_at) or _coerce_utc_datetime(workflow.created_at)

        age_seconds = (now_dt - terminal_at).total_seconds() if terminal_at is not None else None
        action = decide_action(
            kind=kind,
            status=status if isinstance(status, str) else None,
            age_seconds=age_seconds,
            settings=settings,
            db_exists=True,
            sandbox_bound=False,
            enforce_grace=True,
        )
        if action is not ViewAction.REMOVE:
            acc.skip(_skip_reason_for_action(action))
            return

        result = await self.cleanup_terminal_run(
            entry.name,
            kind,
            status if isinstance(status, str) else None,
            user_id=user_id,
            thread_id=thread_id,
            terminal_at=terminal_at,
            enforce_grace=True,
            now=now_dt,
        )
        if result.action in (ViewAction.REMOVE, ViewAction.REMOVE_ORPHAN):
            if not (result.stats.files or result.stats.dirs):
                acc.skip("vanished")
                return
            if result.action is ViewAction.REMOVE_ORPHAN:
                acc.removed_orphans += 1
            else:
                acc.removed_views += 1
            acc.add_stats(result.stats)
            return
        acc.skip(_skip_reason_for_action(result.action))

    async def _sweep_orphan_view_entry(
        self,
        entry: _ScannedViewEntry,
        scope: RunSkillViewSweepScope,
        settings: RunSkillViewGcSettings,
        now_dt: datetime,
        acc: _SweepAccumulator,
    ) -> None:
        if scope is not RunSkillViewSweepScope.GATEWAY:
            acc.skip("other_partition")
            return
        if entry.uuid_version == 5:
            # A non-UUID run id maps to a one-way UUID5 key; an unmatched v5
            # directory cannot be proven DB-less, so never remove it.
            acc.skip("legacy_key")
            return
        action = decide_action(
            kind=None,
            status=None,
            age_seconds=entry.age_seconds,
            settings=settings,
            db_exists=False,
            sandbox_bound=False,
            enforce_grace=True,
        )
        if action is not ViewAction.REMOVE_ORPHAN:
            acc.skip(_skip_reason_for_action(action))
            return
        if guard_run_is_bound(self._guard, entry.name):
            acc.skip("sandbox_bound")
            return
        async with self._run_lock("orphan", entry.name):
            if not await self._run_identity_absent(entry.name):
                acc.skip("db_present")
                return
            now_ts = now_dt.timestamp()
            fresh_exists, fresh_is_dir, fresh_inode, fresh_age = await asyncio.to_thread(_recheck_directory_entry, entry.path, now_ts)
            if not fresh_exists:
                acc.skip("vanished")
                return
            if not fresh_is_dir or fresh_inode != entry.inode:
                acc.skip("replaced")
                return
            if fresh_age is None or fresh_age < settings.orphan_grace_seconds:
                acc.skip("grace")
                return
            if guard_run_is_bound(self._guard, entry.name):
                acc.skip("sandbox_bound")
                return
            try:
                stats = await asyncio.to_thread(safe_remove_tree, entry.path, self.views_root)
            except Exception as exc:
                acc.errors += 1
                logger.warning("Run skill view sweep failed to remove orphan view %s: %s", entry.name, exc, exc_info=True)
                return
            if not (stats.files or stats.dirs):
                acc.skip("vanished")
                return
            acc.removed_orphans += 1
            acc.add_stats(stats)
            logger.debug("Run skill view sweep removed orphan view %s: %s", entry.name, stats)

    async def _run_identity_absent(self, run_key: str) -> bool:
        """Re-verify that no chat/workflow run row exists for ``run_key``."""

        if self._session_factory is None:
            return False
        try:
            from sqlalchemy import select

            from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow
            from deerflow.persistence.run.model import RunRow

            async with self._session_factory() as session:
                chat = (await session.execute(select(RunRow.run_id).where(RunRow.run_id == run_key))).first()
                if chat is not None:
                    return False
                workflow = (await session.execute(select(WorkflowV2RunRow.run_id).where(WorkflowV2RunRow.run_id == run_key))).first()
                return workflow is None
        except Exception:
            logger.warning("Run skill view sweep orphan recheck failed for %s; treating as present (fail-closed)", run_key, exc_info=True)
            return False

    async def _load_run_states(self, keys: Sequence[str]) -> dict[str, _DbViewState]:
        """Bulk-load chat and workflow run rows for the scanned view keys."""

        if self._session_factory is None:
            return {}
        unique = sorted(set(keys))
        if not unique:
            return {}
        from sqlalchemy import select

        from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow
        from deerflow.persistence.run.model import RunRow

        chat_rows: dict[str, _ChatRunState] = {}
        workflow_rows: dict[str, _WorkflowRunState] = {}
        async with self._session_factory() as session:
            for chunk in _chunks(unique, _BULK_QUERY_CHUNK_SIZE):
                chat_result = await session.execute(
                    select(
                        RunRow.run_id,
                        RunRow.status,
                        RunRow.thread_id,
                        RunRow.user_id,
                        RunRow.operation_kind,
                        RunRow.updated_at,
                        RunRow.created_at,
                    ).where(RunRow.run_id.in_(chunk))
                )
                for run_id, status, thread_id, user_id, operation_kind, updated_at, created_at in chat_result.all():
                    chat_rows[run_id] = _ChatRunState(
                        status=status,
                        thread_id=thread_id,
                        user_id=user_id,
                        operation_kind=operation_kind,
                        updated_at=updated_at,
                        created_at=created_at,
                    )
                workflow_result = await session.execute(
                    select(
                        WorkflowV2RunRow.run_id,
                        WorkflowV2RunRow.status,
                        WorkflowV2RunRow.created_by,
                        WorkflowV2RunRow.updated_at,
                        WorkflowV2RunRow.created_at,
                    ).where(WorkflowV2RunRow.run_id.in_(chunk))
                )
                for run_id, status, created_by, updated_at, created_at in workflow_result.all():
                    workflow_rows[run_id] = _WorkflowRunState(
                        status=status,
                        user_id=created_by,
                        updated_at=updated_at,
                        created_at=created_at,
                    )
        return {key: _DbViewState(chat=chat_rows.get(key), workflow=workflow_rows.get(key)) for key in (set(chat_rows) | set(workflow_rows))}


def _classify_kind_status(kind: str | None, status: object) -> RunStatusClass:
    if kind == CHAT_RUN_KIND:
        return classify_chat_status(status)
    if kind == WORKFLOW_RUN_KIND:
        return classify_workflow_status(status)
    return RunStatusClass.UNKNOWN


def _read_enterprise_config() -> Any:
    from app.agentplatform.config.enterprise_config import get_enterprise_config

    return get_enterprise_config()


async def run_skill_view_gc_loop(
    *,
    scope: str | RunSkillViewSweepScope,
    lifecycle_provider: Callable[[], RunSkillViewLifecycle | None],
    config_getter: Callable[[], Any] | None = None,
    initial_delay_seconds: float = _SWEEP_INITIAL_DELAY_SECONDS,
    disabled_poll_seconds: float = _SWEEP_DISABLED_POLL_SECONDS,
    sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
) -> None:
    """Run the periodic TTL sweep loop for one process partition.

    Every iteration reads ``run_skill_views.gc_interval_seconds`` through
    ``config_getter`` (default: the enterprise config loader), so ``config.yaml``
    edits apply without a restart: ``0`` disables the periodic sweep and the
    loop polls every ``disabled_poll_seconds``. The first enabled pass runs
    after ``min(initial_delay_seconds, interval)`` so a freshly started process
    does not wait a full interval; later passes wait the configured interval.
    Sweep exceptions are logged with ``logger.exception`` and never terminate
    the loop; cancellation propagates so shutdown can await the task.
    """

    scope_value = RunSkillViewSweepScope(scope)
    first_pass = True
    while True:
        try:
            config = config_getter() if config_getter is not None else _read_enterprise_config()
            interval = settings_from_enterprise_config(config).gc_interval_seconds
        except Exception:
            logger.warning("Run skill view GC loop could not read config; skipping pass (non-fatal)", exc_info=True)
            interval = 0.0
        if interval <= 0:
            await sleep(disabled_poll_seconds)
            continue
        delay = min(initial_delay_seconds, interval) if first_pass else interval
        first_pass = False
        await sleep(delay)
        try:
            lifecycle = lifecycle_provider()
            if lifecycle is None:
                logger.debug("Run skill view GC loop has no lifecycle (scope=%s); skipping pass", scope_value.value)
                continue
            await lifecycle.sweep(scope_value)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Run skill view GC sweep failed (scope=%s, non-fatal)", scope_value.value)


def _consume_background_task(task: asyncio.Task[Any], label: str) -> None:
    if task.cancelled():
        return
    try:
        error = task.exception()
    except asyncio.CancelledError:
        return
    if error is not None:
        logger.warning("%s ended with an unexpected error: %s", label, error)


async def cancel_task_bounded(task: asyncio.Task[Any], *, label: str, timeout: float = 5.0) -> None:
    """Cancel *task* and wait at most *timeout* seconds for it to stop.

    A task that finishes within the budget has its outcome consumed; one that
    overruns is left running (and its eventual exception consumed) with a
    warning so shutdown stays bounded.
    """

    if task.done():
        _consume_background_task(task, label)
        return
    task.cancel()
    done, _pending = await asyncio.wait({task}, timeout=max(0.0, timeout))
    if task in done:
        _consume_background_task(task, label)
        return
    logger.warning("%s did not stop within %.1fs during shutdown; continuing", label, timeout)
    task.add_done_callback(lambda finished: _consume_background_task(finished, label))
