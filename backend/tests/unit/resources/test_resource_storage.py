"""Filesystem safety and publication contracts for canonical resources."""

from __future__ import annotations

import os
import stat
import uuid
import zipfile
from pathlib import Path

import pytest

from app.agentplatform.resource_models import ResourceType
from app.agentplatform.resources.storage import ResourceStorage, StorageLimits, StorageValidationError


def _uuid() -> str:
    return str(uuid.uuid4())


def _skill_source(root: Path, text: str = "# Example\n") -> Path:
    source = root / "source"
    source.mkdir()
    (source / "SKILL.md").write_text(text)
    support = source / "references"
    support.mkdir()
    (support / "guide.md").write_text("guide\n")
    return source


class _InjectedLockFailureStorage(ResourceStorage):
    """Storage seam with an injectable read-only lock failure.

    ``fail_lock_on`` names a path segment whose read-only lock fails: the
    root first becomes read-only (like a partially completed real lock
    leaves it), then the lock raises. ``None`` disables the injection.
    """

    def __init__(self, base_dir: str | Path, **kwargs) -> None:
        super().__init__(base_dir, **kwargs)
        self.fail_lock_on: str | None = None

    def _make_read_only(self, root: Path) -> None:
        if self.fail_lock_on is not None and self.fail_lock_on in root.parts:
            root.chmod(0o555)
            raise OSError(13, "Permission denied", str(root))
        super()._make_read_only(root)


def test_stage_and_publish_use_uuid_layout_hash_and_read_only_versions(tmp_path: Path) -> None:
    resource_id = _uuid()
    storage = ResourceStorage(tmp_path)
    source = _skill_source(tmp_path)

    staged = storage.stage_directory(ResourceType.SKILL, resource_id, source)
    published = storage.publish_staged(staged, version=1)

    assert staged.content_hash == published.content_hash
    assert published.path == tmp_path / "resources" / "skills" / resource_id / "versions" / "1"
    assert (published.path / "SKILL.md").read_text() == "# Example\n"
    assert stat.S_IMODE(published.path.stat().st_mode) == 0o555
    assert stat.S_IMODE((published.path / "SKILL.md").stat().st_mode) == 0o444
    assert not staged.path.exists()


def test_publish_staged_lock_failure_leaves_no_orphan_version_directory(tmp_path: Path) -> None:
    """A read-only lock that fails after the move must not leave an unregistered version directory.

    An orphan would collide with the next publish at the same version number
    (the #167 retry block), so the half-published directory must be discarded
    before the failure surfaces.
    """
    storage = _InjectedLockFailureStorage(tmp_path)
    resource_id = _uuid()
    source = _skill_source(tmp_path)
    version_dir = tmp_path / "resources" / "skills" / resource_id / "versions" / "1"

    storage.fail_lock_on = "versions"
    staged = storage.stage_directory(ResourceType.SKILL, resource_id, source)
    with pytest.raises(OSError):
        storage.publish_staged(staged, version=1)

    # The half-published directory is gone and the consumed staging path is not recreated.
    assert not version_dir.exists()
    assert not staged.path.exists()

    # The same version number stays publishable: the retry is not blocked.
    storage.fail_lock_on = None
    restaged = storage.stage_directory(ResourceType.SKILL, resource_id, source)
    published = storage.publish_staged(restaged, version=1)
    assert published.path.is_dir()
    assert stat.S_IMODE(published.path.stat().st_mode) == 0o555


def test_same_content_has_stable_hash_and_fork_is_an_independent_copy(tmp_path: Path) -> None:
    source_id = _uuid()
    target_id = _uuid()
    storage = ResourceStorage(tmp_path)
    source = _skill_source(tmp_path)
    published = storage.publish_staged(storage.stage_directory("skill", source_id, source), version=1)

    forked = storage.copy_published_version("skill", source_id, 1, target_id, 1)

    assert forked.content_hash == published.content_hash
    assert forked.path != published.path
    assert os.stat(forked.path / "SKILL.md").st_ino != os.stat(published.path / "SKILL.md").st_ino


@pytest.mark.parametrize("unsafe_kind", ["symlink", "executable"])
def test_stage_rejects_links_and_unscanned_executable_content(tmp_path: Path, unsafe_kind: str) -> None:
    source = _skill_source(tmp_path)
    if unsafe_kind == "symlink":
        (source / "linked.md").symlink_to(source / "SKILL.md")
    else:
        script = source / "run.sh"
        script.write_text("#!/bin/sh\nexit 0\n")
        script.chmod(0o755)

    with pytest.raises(StorageValidationError, match="symlink|executable"):
        ResourceStorage(tmp_path).stage_directory("skill", _uuid(), source)


def test_stage_enforces_file_count_and_total_size_limits(tmp_path: Path) -> None:
    source = _skill_source(tmp_path)
    (source / "extra.md").write_text("extra")
    storage = ResourceStorage(tmp_path, limits=StorageLimits(max_files=2, max_total_bytes=1024, max_file_bytes=1024))

    with pytest.raises(StorageValidationError, match="file count"):
        storage.stage_directory("skill", _uuid(), source)


def test_archive_rejects_path_traversal_before_extraction(tmp_path: Path) -> None:
    archive = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(archive, "w") as value:
        value.writestr("SKILL.md", "# Safe looking")
        value.writestr("../escape.txt", "escape")

    storage = ResourceStorage(tmp_path)
    with pytest.raises(StorageValidationError, match="path traversal"):
        storage.stage_archive("skill", _uuid(), archive)

    assert not (tmp_path / "escape.txt").exists()


def test_reconcile_reports_missing_mismatched_unreferenced_and_staging_orphans(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    referenced_id = _uuid()
    unreferenced_id = _uuid()
    staged_id = _uuid()
    missing_id = _uuid()
    source = _skill_source(tmp_path)
    referenced = storage.publish_staged(storage.stage_directory("skill", referenced_id, source), version=1)
    unreferenced = storage.publish_staged(storage.stage_directory("skill", unreferenced_id, source), version=1)
    staged = storage.stage_directory("skill", staged_id, source)

    referenced.path.chmod(0o755)
    (referenced.path / "SKILL.md").chmod(0o644)
    (referenced.path / "SKILL.md").write_text("tampered\n")
    report = storage.reconcile(
        {
            referenced.storage_key: referenced.content_hash,
            f"skills/{missing_id}/versions/1": "m" * 64,
        }
    )

    assert report.missing_versions == [f"skills/{missing_id}/versions/1"]
    assert report.hash_mismatches == [referenced.storage_key]
    assert report.unreferenced_versions == [unreferenced.storage_key]
    assert report.orphan_staging == [staged.path.relative_to(storage.resources_root).as_posix()]


def test_discard_staged_is_idempotent(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    staged = storage.stage_directory("skill", _uuid(), _skill_source(tmp_path))

    assert storage.discard_staged(staged) is True
    assert storage.discard_staged(staged) is False


def test_draft_is_canonical_and_publication_stages_an_independent_copy(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    resource_id = _uuid()
    staged = storage.stage_directory("skill", resource_id, _skill_source(tmp_path))

    draft = storage.store_draft(staged, revision=1)
    publication_staging = storage.stage_draft("skill", resource_id, revision=1)

    assert draft.storage_key == f"skills/{resource_id}/draft/1"
    assert draft.content_hash == staged.content_hash
    assert publication_staging.content_hash == draft.content_hash
    assert publication_staging.path != draft.path
    assert draft.path.is_dir()


def test_store_draft_lock_failure_leaves_no_orphan_draft_directory(tmp_path: Path) -> None:
    """The draft counterpart of the version lock failure: no orphan draft directory.

    The same os.replace-then-lock sequence powers ``store_draft``; a failed
    lock must not leave an unregistered draft directory that would collide
    with the next attempt at the same revision.
    """
    storage = _InjectedLockFailureStorage(tmp_path)
    resource_id = _uuid()
    source = _skill_source(tmp_path)
    draft_dir = tmp_path / "resources" / "skills" / resource_id / "draft" / "1"

    storage.fail_lock_on = "draft"
    staged = storage.stage_directory(ResourceType.SKILL, resource_id, source)
    with pytest.raises(OSError):
        storage.store_draft(staged, revision=1)

    assert not draft_dir.exists()
    assert not staged.path.exists()

    storage.fail_lock_on = None
    restaged = storage.stage_directory(ResourceType.SKILL, resource_id, source)
    draft = storage.store_draft(restaged, revision=1)
    assert draft.path.is_dir()


def test_reconcile_reports_draft_consistency_without_deleting_any_content(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    resource_id = _uuid()
    orphan_id = _uuid()
    source = _skill_source(tmp_path)
    draft = storage.store_draft(storage.stage_directory("skill", resource_id, source), revision=1)
    orphan = storage.store_draft(storage.stage_directory("skill", orphan_id, source), revision=1)

    draft.path.chmod(0o755)
    (draft.path / "SKILL.md").chmod(0o644)
    (draft.path / "SKILL.md").write_text("changed")
    report = storage.reconcile({}, expected_drafts={draft.storage_key: draft.content_hash})

    assert report.draft_hash_mismatches == [draft.storage_key]
    assert report.orphan_drafts == [orphan.storage_key]
    assert draft.path.exists()
    assert orphan.path.exists()


def test_inspection_is_read_only_and_agent_runtime_state_is_rejected(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    source = tmp_path / "agent-source"
    source.mkdir()
    (source / "config.yaml").write_text("name: example\n")

    inspected = storage.inspect_directory("agent", source)

    assert len(inspected.content_hash) == 64
    assert not storage.resources_root.exists()
    (source / "memory.json").write_text("{}")
    with pytest.raises(StorageValidationError, match="runtime state"):
        storage.inspect_directory("agent", source)


def _write_archive(tmp_path: Path, name: str, members: list[tuple[str, bytes]]) -> Path:
    archive = tmp_path / name
    with zipfile.ZipFile(archive, "w") as value:
        for member, data in members:
            value.writestr(member, data)
    return archive


def test_extract_archive_extracts_members_with_canonical_rules(tmp_path: Path) -> None:
    """The shared primitive lays members out under the destination with exclusive 0644 files."""
    storage = ResourceStorage(tmp_path)
    archive = _write_archive(tmp_path, "package.zip", [("SKILL.md", b"# Skill\n"), ("scripts/run.py", b"print(1)\n")])
    destination = tmp_path / "extracted"

    storage.extract_archive(archive, destination)

    assert (destination / "SKILL.md").read_bytes() == b"# Skill\n"
    assert (destination / "scripts" / "run.py").read_bytes() == b"print(1)\n"
    assert stat.S_IMODE((destination / "SKILL.md").stat().st_mode) == 0o644


@pytest.mark.parametrize(
    ("member_name", "expected_message"),
    [
        ("../escape.txt", "Archive member contains path traversal"),
        ("nested/../../escape.txt", "Archive member contains path traversal"),
        ("/absolute.txt", "Archive member contains path traversal"),
        ("back\\slash.txt", "Archive member contains path traversal separator"),
    ],
)
def test_extract_archive_rejects_traversal_members(tmp_path: Path, member_name: str, expected_message: str) -> None:
    storage = ResourceStorage(tmp_path)
    archive = _write_archive(tmp_path, "unsafe.zip", [("SKILL.md", b"# Safe\n"), (member_name, b"evil")])

    with pytest.raises(StorageValidationError, match=expected_message):
        storage.extract_archive(archive, tmp_path / "extracted")

    assert not (tmp_path / "escape.txt").exists()
    assert not (tmp_path / "absolute.txt").exists()


def test_extract_archive_rejects_symlink_members(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path)
    archive = tmp_path / "link.zip"
    with zipfile.ZipFile(archive, "w") as value:
        info = zipfile.ZipInfo("link.txt")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        value.writestr(info, "target")

    with pytest.raises(StorageValidationError, match="Archive contains symlink"):
        storage.extract_archive(archive, tmp_path / "extracted")


def test_extract_archive_enforces_file_count_limit_without_embedding_it(tmp_path: Path) -> None:
    """The unified count message is shared verbatim with the importer and skill-package entries."""
    storage = ResourceStorage(tmp_path, limits=StorageLimits(max_files=1))
    archive = _write_archive(tmp_path, "many.zip", [("a.md", b"1"), ("b.md", b"2")])

    with pytest.raises(StorageValidationError, match="^Archive file count exceeds limit$"):
        storage.extract_archive(archive, tmp_path / "extracted")


def test_extract_archive_enforces_member_and_expanded_size_limits(tmp_path: Path) -> None:
    oversized = ResourceStorage(tmp_path, limits=StorageLimits(max_file_bytes=4))
    archive = _write_archive(tmp_path, "big.zip", [("big.txt", b"12345")])
    with pytest.raises(StorageValidationError, match=r"^Archive member exceeds size limit: big\.txt$"):
        oversized.extract_archive(archive, tmp_path / "extracted-big")

    expanded = ResourceStorage(tmp_path, limits=StorageLimits(max_total_bytes=4))
    archive = _write_archive(tmp_path, "total.zip", [("a.txt", b"123"), ("b.txt", b"456")])
    with pytest.raises(StorageValidationError, match="^Archive expanded size exceeds limit$"):
        expanded.extract_archive(archive, tmp_path / "extracted-total")


def test_extract_archive_propagates_bad_zip_for_the_caller_to_translate(tmp_path: Path) -> None:
    """The primitive leaves the invalid-ZIP translation to its callers, which keep their own wording."""
    storage = ResourceStorage(tmp_path)
    archive = tmp_path / "broken.zip"
    archive.write_bytes(b"not a zip file")

    with pytest.raises(zipfile.BadZipFile):
        storage.extract_archive(archive, tmp_path / "extracted")


def test_stage_archive_reuses_the_shared_extraction_rules(tmp_path: Path) -> None:
    """stage_archive keeps its compressed-size pre-check and gains the shared member rules."""
    storage = ResourceStorage(tmp_path)
    resource_id = _uuid()
    archive = _write_archive(tmp_path, "skill.zip", [("SKILL.md", b"# Example\n")])

    staged = storage.stage_archive("skill", resource_id, archive)

    assert (staged.path / "SKILL.md").read_bytes() == b"# Example\n"

    oversized = ResourceStorage(tmp_path, limits=StorageLimits(max_archive_bytes=4))
    with pytest.raises(StorageValidationError, match="Archive exceeds compressed size limit"):
        oversized.stage_archive("skill", _uuid(), archive)

    many = ResourceStorage(tmp_path, limits=StorageLimits(max_files=0))
    with pytest.raises(StorageValidationError, match="^Archive file count exceeds limit$"):
        many.stage_archive("skill", _uuid(), archive)
