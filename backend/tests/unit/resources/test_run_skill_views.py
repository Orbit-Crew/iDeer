"""Run-scoped Skill view primitives: hard links, read-only staging, safe removal."""

from __future__ import annotations

import errno
import hashlib
import os
import stat
import uuid
from pathlib import Path

import pytest

from app.agentplatform.resources import run_skill_views
from app.agentplatform.resources import storage as storage_module
from app.agentplatform.resources.canonical_sandbox import canonical_run_key
from app.agentplatform.resources.run_skill_views import (
    LinkMode,
    ViewStats,
    is_staging_name,
    is_staging_name_for_key,
    is_view_entry_name,
    link_or_copy_file,
    safe_remove_tree,
    set_staging_read_only,
    view_path,
    view_root,
    view_stats,
)
from app.agentplatform.resources.storage import ResourceStorage, StorageConflict, StorageValidationError


def _uuid() -> str:
    return str(uuid.uuid4())


def _skill_source(root: Path, name: str, text: str) -> Path:
    source = root / name
    source.mkdir()
    (source / "SKILL.md").write_text(text)
    references = source / "references"
    references.mkdir()
    (references / "guide.md").write_text(f"guide:{text}")
    return source


def _publish_skill(
    storage: ResourceStorage,
    root: Path,
    *,
    text: str = "# Skill\n",
    version: int = 1,
):
    resource_id = _uuid()
    source = _skill_source(root, f"source-{resource_id[:8]}", text)
    published = storage.publish_staged(storage.stage_directory("skill", resource_id, source), version=version)
    return resource_id, published


def _manifest(root: Path) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(root.rglob("*")) if path.is_file()}


def _fingerprint_tree(root: Path) -> list[tuple[str, int, int, str]]:
    """Capture content, modes, and mtimes (inode link counts change on link)."""

    fingerprint: list[tuple[str, int, int, str]] = []
    for path in sorted([root, *root.rglob("*")], key=lambda item: "" if item == root else item.relative_to(root).as_posix()):
        relative = "." if path == root else path.relative_to(root).as_posix()
        metadata = path.lstat()
        payload = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else ""
        fingerprint.append((relative, stat.S_IMODE(metadata.st_mode), metadata.st_mtime_ns, payload))
    return fingerprint


def test_create_run_skill_view_hardlinks_frozen_sources_for_all_alias_paths(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    first_id, first = _publish_skill(storage, tmp_path, text="# First\n")
    second_id, second = _publish_skill(storage, tmp_path, text="# Second\n", version=3)
    first_source = first.path
    second_source = second.path
    before_first = _fingerprint_tree(first_source)
    before_second = _fingerprint_tree(second_source)
    run_id = str(uuid.uuid4())

    view = storage.create_run_skill_view(
        run_id,
        [(first_id, 1, first.content_hash), (second_id, 3, second.content_hash)],
        aliases={first_id: "first", second_id: "second"},
    )

    assert view == view_path(tmp_path, run_id)
    assert view == tmp_path / "resources" / "run-skill-views" / run_id
    assert sorted(path.name for path in view_root(tmp_path).iterdir()) == [run_id]
    assert not view.is_symlink()
    assert stat.S_IMODE(view.stat().st_mode) == 0o555

    for relative_path in view.rglob("*"):
        assert not relative_path.is_symlink()
    for directory in [view, *(path for path in view.rglob("*") if path.is_dir())]:
        assert stat.S_IMODE(directory.stat().st_mode) == 0o555

    for resource_id, alias, source_version, expected_nlink in (
        (first_id, "first", first_source, 4),
        (second_id, "second", second_source, 4),
    ):
        source_manifest = _manifest(source_version)
        source_file = source_version / "SKILL.md"
        source_metadata = source_file.stat()
        for target_root in (
            view / "custom" / resource_id,
            view / "custom" / alias,
            view / alias,
        ):
            assert _manifest(target_root) == source_manifest
            target_file = target_root / "SKILL.md"
            target_metadata = target_file.stat()
            assert target_metadata.st_ino == source_metadata.st_ino
            assert target_metadata.st_nlink >= 2
            assert target_metadata.st_nlink == expected_nlink
            assert stat.S_IMODE(target_metadata.st_mode) == 0o444
            nested = target_root / "references" / "guide.md"
            assert nested.stat().st_ino == (source_version / "references" / "guide.md").stat().st_ino

    assert _fingerprint_tree(first_source) == before_first
    assert _fingerprint_tree(second_source) == before_second
    assert stat.S_IMODE((first_source / "SKILL.md").stat().st_mode) == 0o444
    assert stat.S_IMODE(first_source.stat().st_mode) == 0o555
    assert stat.S_IMODE((second_source / "SKILL.md").stat().st_mode) == 0o444
    assert stat.S_IMODE(second_source.stat().st_mode) == 0o555


@pytest.mark.parametrize(
    "errno_value",
    [
        errno.EXDEV,
        errno.EPERM,
        errno.EOPNOTSUPP,
        errno.ENOSYS,
        errno.EMLINK,
        errno.EACCES,
    ],
)
def test_link_or_copy_file_falls_back_to_copy_on_link_errors(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    errno_value: int,
) -> None:
    source = tmp_path / "source.md"
    source.write_text("frozen\n")
    source.chmod(0o444)
    source_metadata = source.stat()
    destination = tmp_path / "dest" / "view.md"

    def fail_link(*_args, **_kwargs):
        raise OSError(errno_value, os.strerror(errno_value))

    monkeypatch.setattr(os, "link", fail_link)

    mode = link_or_copy_file(source, destination)

    assert mode is LinkMode.COPY
    assert destination.read_text() == "frozen\n"
    destination_metadata = destination.stat()
    assert destination_metadata.st_ino != source_metadata.st_ino
    assert stat.S_IMODE(destination_metadata.st_mode) == 0o444
    assert source.stat().st_ino == source_metadata.st_ino
    assert source.stat().st_nlink == 1
    assert stat.S_IMODE(source.stat().st_mode) == 0o444


def test_create_run_skill_view_degrades_to_copies_when_hard_links_are_unsupported(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = ResourceStorage(tmp_path)
    resource_id, published = _publish_skill(storage, tmp_path, text="# Fallback\n")
    before = _fingerprint_tree(published.path)
    run_id = str(uuid.uuid4())

    def fail_link(*_args, **_kwargs):
        raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))

    monkeypatch.setattr(os, "link", fail_link)
    view = storage.create_run_skill_view(
        run_id,
        [(resource_id, 1, published.content_hash)],
        aliases={resource_id: "fallback"},
    )

    source_file = published.path / "SKILL.md"
    source_inode = source_file.stat().st_ino
    for target_root in (view / "custom" / resource_id, view / "custom" / "fallback", view / "fallback"):
        target_file = target_root / "SKILL.md"
        assert target_file.read_text() == "# Fallback\n"
        assert target_file.stat().st_ino != source_inode
        assert stat.S_IMODE(target_file.stat().st_mode) == 0o444
        assert _manifest(target_root) == _manifest(published.path)
    assert _fingerprint_tree(published.path) == before
    assert source_file.stat().st_nlink == 1
    assert stat.S_IMODE(source_file.stat().st_mode) == 0o444
    assert list(view_root(tmp_path).iterdir()) == [view]


def test_link_or_copy_file_copies_writable_source_without_trying_a_hard_link(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "writable.md"
    source.write_text("draft\n")
    source.chmod(0o644)
    destination = tmp_path / "dest" / "view.md"
    link_calls: list[tuple[object, object]] = []
    real_link = os.link

    def spy_link(src, dst):
        link_calls.append((src, dst))
        return real_link(src, dst)

    monkeypatch.setattr(os, "link", spy_link)

    mode = link_or_copy_file(source, destination)

    assert mode is LinkMode.COPY
    assert link_calls == []
    assert destination.read_text() == "draft\n"
    assert destination.stat().st_ino != source.stat().st_ino
    assert stat.S_IMODE(destination.stat().st_mode) == 0o444
    assert stat.S_IMODE(source.stat().st_mode) == 0o644
    assert source.stat().st_nlink == 1


def test_set_staging_read_only_chmods_only_directories(tmp_path: Path) -> None:
    staging = tmp_path / "staging"
    skill_root = staging / "custom" / "skill"
    skill_root.mkdir(parents=True)
    source = tmp_path / "frozen.md"
    source.write_text("frozen\n")
    source.chmod(0o444)
    linked = skill_root / "frozen.md"
    os.link(source, linked)
    writable = skill_root / "other.md"
    writable.write_text("other\n")
    writable.chmod(0o600)

    set_staging_read_only(staging)

    for directory in (staging, staging / "custom", skill_root):
        assert stat.S_IMODE(directory.stat().st_mode) == 0o555
    assert stat.S_IMODE(linked.stat().st_mode) == 0o444
    assert stat.S_IMODE(source.stat().st_mode) == 0o444
    assert stat.S_IMODE(writable.stat().st_mode) == 0o600


def test_safe_remove_tree_removes_read_only_view_without_mutating_hardlinked_source(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    resource_id, published = _publish_skill(storage, tmp_path, text="# Remove me\n")
    before = _fingerprint_tree(published.path)
    run_id = str(uuid.uuid4())
    view = storage.create_run_skill_view(
        run_id,
        [(resource_id, 1, published.content_hash)],
        aliases={resource_id: "remove-me"},
    )

    stats = safe_remove_tree(view, view_root(tmp_path))

    assert not view.exists()
    assert stats.files == 6
    assert stats.dirs == 8
    assert stats.reclaimed_bytes == 0
    assert stats.apparent_bytes > 0
    assert sorted(path.name for path in view_root(tmp_path).iterdir()) == []
    assert _fingerprint_tree(published.path) == before
    assert stat.S_IMODE((published.path / "SKILL.md").stat().st_mode) == 0o444
    assert stat.S_IMODE(published.path.stat().st_mode) == 0o555
    assert (published.path / "SKILL.md").stat().st_nlink == 1
    assert safe_remove_tree(view, view_root(tmp_path)) == ViewStats()


def test_safe_remove_tree_rejects_outside_root_self_and_symlinks(tmp_path: Path) -> None:
    root = tmp_path / "resources" / "run-skill-views"
    root.mkdir(parents=True)
    view = root / str(uuid.uuid4())
    view.mkdir()
    (view / "file.md").write_text("keep\n")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.md").write_text("outside\n")

    with pytest.raises(ValueError, match="outside|outside run skill view root"):
        safe_remove_tree(outside, root)
    with pytest.raises(ValueError, match="root itself"):
        safe_remove_tree(root, root)
    with pytest.raises(ValueError, match="outside"):
        safe_remove_tree(root / ".." / "outside", root)

    escaping_link = root / str(uuid.uuid4())
    escaping_link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        safe_remove_tree(escaping_link, root)
    with pytest.raises(ValueError, match="symlink"):
        safe_remove_tree(escaping_link / "noop", root)

    nested = root / str(uuid.uuid4())
    nested.mkdir()
    (nested / "escape").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        safe_remove_tree(nested, root)

    assert outside.exists()
    assert (outside / "keep.md").read_text() == "outside\n"
    assert escaping_link.is_symlink()
    assert nested.exists()
    assert view.exists()

    missing = root / str(uuid.uuid4())
    assert safe_remove_tree(missing, root) == ViewStats()


def test_view_stats_counts_only_exclusive_files_as_reclaimed(tmp_path: Path) -> None:
    tree = tmp_path / "view"
    nested = tree / "nested"
    nested.mkdir(parents=True)
    exclusive = nested / "exclusive.bin"
    exclusive.write_bytes(b"a" * 10)
    shared_source = tmp_path / "shared.bin"
    shared_source.write_bytes(b"b" * 20)
    shared_source.chmod(0o444)
    os.link(shared_source, tree / "linked-a.bin")
    os.link(shared_source, nested / "linked-b.bin")

    stats = view_stats(tree)

    assert stats == ViewStats(files=3, dirs=2, apparent_bytes=50, reclaimed_bytes=10)
    assert shared_source.stat().st_nlink == 3

    removed = safe_remove_tree(tree, tmp_path)

    assert removed == stats
    assert not tree.exists()
    assert shared_source.read_bytes() == b"b" * 20
    assert stat.S_IMODE(shared_source.stat().st_mode) == 0o444
    assert shared_source.stat().st_nlink == 1

    with pytest.raises(ValueError, match="directory"):
        view_stats(shared_source)
    with pytest.raises(FileNotFoundError):
        view_stats(tmp_path / "missing")


def test_create_run_skill_view_cleans_read_only_staging_when_replace_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = ResourceStorage(tmp_path)
    resource_id, published = _publish_skill(storage, tmp_path, text="# Replace\n")
    before = _fingerprint_tree(published.path)

    def fail_replace(src, dst):
        assert stat.S_IMODE(os.stat(src).st_mode) == 0o555
        raise OSError(errno.EIO, "simulated replace failure")

    monkeypatch.setattr(os, "replace", fail_replace)
    run_id = str(uuid.uuid4())

    with pytest.raises(OSError, match="simulated replace failure"):
        storage.create_run_skill_view(
            run_id,
            [(resource_id, 1, published.content_hash)],
            aliases={resource_id: "replace"},
        )

    views_root = view_root(tmp_path)
    assert views_root.is_dir()
    assert list(views_root.iterdir()) == []
    assert not (views_root / run_id).exists()
    assert _fingerprint_tree(published.path) == before
    assert (published.path / "SKILL.md").stat().st_nlink == 1


def test_create_run_skill_view_cleanup_failure_does_not_mask_original_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = ResourceStorage(tmp_path)
    resource_id, published = _publish_skill(storage, tmp_path, text="# Cleanup\n")

    def fail_replace(src, dst):
        raise OSError(errno.EIO, "replace error wins")

    def fail_cleanup(*_args, **_kwargs):
        raise RuntimeError("cleanup error")

    monkeypatch.setattr(os, "replace", fail_replace)
    monkeypatch.setattr(storage_module, "safe_remove_tree", fail_cleanup)
    run_id = str(uuid.uuid4())

    with pytest.raises(OSError, match="replace error wins"):
        storage.create_run_skill_view(
            run_id,
            [(resource_id, 1, published.content_hash)],
            aliases={resource_id: "cleanup"},
        )

    views_root = view_root(tmp_path)
    orphans = list(views_root.iterdir())
    assert len(orphans) == 1
    assert run_skill_views.safe_remove_tree(orphans[0], views_root) == ViewStats(
        files=6,
        dirs=8,
        apparent_bytes=sum((published.path / relative).stat().st_size for relative in ("SKILL.md", "references/guide.md")) * 3,
        reclaimed_bytes=0,
    )
    assert list(views_root.iterdir()) == []


def test_create_run_skill_view_cleans_staging_on_validation_failure(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    first_id, first = _publish_skill(storage, tmp_path, text="# First\n")
    second_id, second = _publish_skill(storage, tmp_path, text="# Second\n")
    before_first = _fingerprint_tree(first.path)
    run_id = str(uuid.uuid4())

    with pytest.raises(StorageValidationError, match="Frozen Skill hash mismatch"):
        storage.create_run_skill_view(
            run_id,
            [
                (first_id, 1, first.content_hash),
                (second_id, 1, "0" * 64),
            ],
        )

    views_root = view_root(tmp_path)
    assert list(views_root.iterdir()) == []
    assert _fingerprint_tree(first.path) == before_first
    assert (first.path / "SKILL.md").stat().st_nlink == 1


def test_create_run_skill_view_is_idempotent_and_keeps_conflict_semantics(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    resource_id, published = _publish_skill(storage, tmp_path, text="# Idempotent\n")
    before = _fingerprint_tree(published.path)
    run_id = _uuid()
    versions = [(resource_id, 1, published.content_hash)]
    aliases = {resource_id: "idempotent"}

    first_view = storage.create_run_skill_view(run_id, versions, aliases=aliases)
    second_view = storage.create_run_skill_view(run_id, versions, aliases=aliases)

    assert second_view == first_view
    assert sorted(path.name for path in view_root(tmp_path).iterdir()) == [run_id]
    assert _fingerprint_tree(published.path) == before

    with pytest.raises(StorageConflict, match="different resources"):
        storage.create_run_skill_view(run_id, versions, aliases={resource_id: "renamed"})
    with pytest.raises(StorageConflict, match="hash mismatch"):
        storage.create_run_skill_view(run_id, [(resource_id, 1, "f" * 64)], aliases=aliases)


def test_view_paths_and_entry_name_predicates(tmp_path: Path) -> None:
    run_id = str(uuid.uuid4()).upper()
    canonical = str(uuid.UUID(run_id))

    assert view_root(tmp_path) == tmp_path / "resources" / "run-skill-views"
    assert view_path(tmp_path, run_id) == view_root(tmp_path) / canonical
    assert view_path(tmp_path, "run-1") == view_root(tmp_path) / canonical_run_key("run-1")

    assert is_view_entry_name(canonical)
    assert not is_view_entry_name(canonical.upper())
    assert not is_view_entry_name("run-1")
    assert not is_view_entry_name("custom")
    assert not is_view_entry_name(".staging")

    staging = f".{canonical}-abc_123"
    assert is_staging_name(staging)
    assert is_staging_name_for_key(staging, canonical)
    assert not is_staging_name_for_key(staging, str(uuid.uuid4()))
    assert not is_staging_name(".staging")
    assert not is_staging_name(".STAGING")
    assert not is_staging_name(f".{canonical}-")
    assert not is_staging_name(f".{canonical}-bad-suffix")
    assert not is_staging_name(f".{canonical}")
    assert not is_staging_name(f"{canonical}-abc")
