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
"""

from __future__ import annotations

import errno
import logging
import os
import re
import shutil
import stat
import uuid
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from app.agentplatform.resources.canonical_sandbox import canonical_run_key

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
