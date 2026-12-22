"""ResourceImporter contracts: one-transaction import publication (T1 agent, T2 skill, T3 draft, T4 seed).

Real SQLite + temporary ``ResourceStorage``. The importer owns bounded
intake, extraction, validation, dependency rewriting, and the single commit;
these tests pin the success path, the #167 ordering/cleanup rules reached
through the importer, the duplicate-slug 409 alignment, and the canonical
JSON hash digest that the shared ``content_hash`` helper must preserve. T2
adds the skill publish path and the shared safe-extraction wording contract
across every extraction entry point. T3 adds the read-only Skill package
preview and the skill draft-mode import (the #120 confirm leg), including
the revision-agnostic stored-draft cleanup on rejected transactions. T4
adds the bundled seed manifest leg: single-transaction catalog writes,
deterministic-failure cleanup of the version directories this run published
(reused existing directories survive for retry recovery), and the uncertain
commit keeps directories for reconciliation.
"""

from __future__ import annotations

import hashlib
import io
import json
import stat
import uuid
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
import app.agentplatform.rbac_models  # noqa: F401 - register users_ext
import app.agentplatform.resource_models  # noqa: F401 - register resource tables
import app.agentplatform.visibility_models  # noqa: F401 - register visibility tables
from app.agentplatform.resource_models import Resource, ResourceDependency, ResourceDraft, ResourceProvenance, ResourceVersion
from app.agentplatform.resources import bundled
from app.agentplatform.resources.content_hash import canonical_json_hash
from app.agentplatform.resources.importer import ImportReceipt, ResourceImporter, _assert_acyclic, _extract_import_archive
from app.agentplatform.resources.publisher import ResourcePublisher
from app.agentplatform.resources.runtime import _json_hash
from app.agentplatform.resources.service import ResourceAction, ResourceActor, ResourceConflict, ResourceService
from app.agentplatform.resources.skill_package import _extract_archive as _extract_skill_package_archive
from app.agentplatform.resources.storage import ResourceStorage, StorageConflict, StorageLimits, StorageValidationError
from deerflow.persistence.base import Base


@pytest_asyncio.fixture
async def session_factory(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'importer.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _actor(user_id: str = "owner") -> ResourceActor:
    return ResourceActor(
        user_id=user_id,
        department_id="dept-a",
        role="user",
        permissions=frozenset({ResourceAction.READ, ResourceAction.USE, ResourceAction.WRITE}),
    )


class _FakeUpload:
    """The minimal chunked-read surface the importer intake consumes."""

    def __init__(self, data: bytes) -> None:
        self._stream = io.BytesIO(data)

    async def read(self, size: int = -1) -> bytes:
        return self._stream.read(size)


def _agent_archive_bytes(config_text: str, soul: str = "Review carefully.\n") -> bytes:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("config.yaml", config_text)
        bundle.writestr("SOUL.md", soul)
    return archive.getvalue()


def _skill_archive_bytes(body: str | None = None) -> bytes:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(
            "SKILL.md",
            body if body is not None else "---\nname: imported-skill\ndescription: Imported skill.\n---\n\nReview carefully.\n",
        )
    return archive.getvalue()


def _skill_source(tmp_path: Path) -> Path:
    source = tmp_path / "skill-source"
    source.mkdir(exist_ok=True)
    (source / "SKILL.md").write_text("---\nname: review-skill\n---\n\nReview skill body.\n")
    return source


async def _create_skill(factory: async_sessionmaker[AsyncSession], slug: str = "review-skill") -> str:
    async with factory() as session:
        skill = await ResourceService(session, _actor()).create_resource(
            resource_type="skill",
            slug=slug,
            display_name="Review Skill",
            storage_kind="filesystem",
        )
        await session.commit()
        return skill.id


async def _publish_skill_dependency(
    factory: async_sessionmaker[AsyncSession],
    storage: ResourceStorage,
    tmp_path: Path,
    slug: str = "review-skill",
) -> str:
    skill_id = await _create_skill(factory, slug=slug)
    async with factory() as session:
        publisher = ResourcePublisher(ResourceService(session, _actor()), storage)
        draft = await publisher.save_filesystem_draft(skill_id, source_dir=_skill_source(tmp_path), expected_revision=0)
        await publisher.publish_filesystem(skill_id, expected_draft_revision=draft.revision, scan_result={"status": "clean"})
    return skill_id


def _assert_no_import_residue(storage: ResourceStorage, resource_type: str = "agent") -> None:
    """No files and no draft/version/staging content may survive a failed import.

    Empty ``staging``/``versions`` parents may remain (the existing #167
    best-effort discard leaves them too); their content may not.
    """
    type_root = storage.resources_root / f"{resource_type}s"
    if not type_root.exists():
        return
    for path in type_root.rglob("*"):
        if path.is_file():
            pytest.fail(f"residual file after failed import: {path}")
        if path.name in {"draft", "versions"} and any(path.iterdir()):
            pytest.fail(f"residual draft/version content after failed import: {path}")
        if path.name == "staging" and any(path.iterdir()):
            pytest.fail(f"residual staging content after failed import: {path}")


async def _resource_rows(factory: async_sessionmaker[AsyncSession], resource_type: str = "agent", slug: str | None = None) -> list[Resource]:
    async with factory() as session:
        query = select(Resource).where(Resource.type == resource_type)
        if slug is not None:
            query = query.where(Resource.slug == slug)
        return list((await session.execute(query)).scalars())


async def _agent_rows(factory: async_sessionmaker[AsyncSession], slug: str | None = None) -> list[Resource]:
    return await _resource_rows(factory, "agent", slug)


@pytest.mark.asyncio
async def test_agent_import_publishes_in_one_transaction_with_rewritten_dependencies(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    storage = ResourceStorage(tmp_path)
    skill_id = await _publish_skill_dependency(session_factory, storage, tmp_path)
    audit_events: list[tuple] = []

    async def _collect(*args) -> None:
        audit_events.append(args)

    importer = ResourceImporter(storage, session_factory=session_factory, audit=_collect)
    archive = _agent_archive_bytes(
        "name: imported-agent\ndescription: Imported\nskills:\n  - review-skill\n",
    )
    receipt = await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="publish")

    assert isinstance(receipt, ImportReceipt)
    resource = receipt.resource
    assert receipt.version is not None and receipt.draft is None
    assert resource.type == "agent"
    assert resource.slug == "imported-agent"
    assert resource.visibility == "private"
    assert resource.provenance == "user"
    assert resource.lifecycle_status == "active"
    assert resource.latest_version == 1
    # Publication does not reset the draft revision marker (existing contract).
    assert resource.draft_revision == 1
    uuid.UUID(resource.id)  # canonical UUID identity

    version = receipt.version
    assert version.version == 1
    assert version.scan_result == {"status": "validated_import"}
    version_dir = storage.resources_root / version.storage_key
    assert (version_dir / "config.yaml").is_file()
    assert (version_dir / "SOUL.md").is_file()
    # Disk and catalog agree on the content hash.
    assert version.content_hash == storage.inspect_directory("agent", version_dir).content_hash

    published_config = yaml.safe_load((version_dir / "config.yaml").read_text())
    assert published_config["name"] == "imported-agent"
    # The declared skill alias was rewritten to its canonical UUID.
    assert published_config["skills"] == [skill_id]
    assert "visibility" not in published_config and "owner_id" not in published_config

    async with session_factory() as verification:
        dependency = (await verification.execute(select(ResourceDependency).where(ResourceDependency.source_resource_id == resource.id))).scalar_one()
        assert dependency.target_resource_id == skill_id
        persisted_version = await verification.get(ResourceVersion, version.id)
        assert persisted_version is not None and persisted_version.scan_result == {"status": "validated_import"}
        assert await verification.get(ResourceDraft, resource.id) is None
    assert not (storage.resources_root / f"agents/{resource.id}/draft/1").exists()

    # The audit event is unchanged: one event after the successful commit.
    assert audit_events == [
        (
            "owner",
            "resource_imported",
            "agent",
            resource.id,
            {"version": 1, "content_hash": version.content_hash},
        )
    ]


@pytest.mark.asyncio
async def test_agent_import_resolves_dependency_uuid_directly_without_audit(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    storage = ResourceStorage(tmp_path)
    skill_id = await _publish_skill_dependency(session_factory, storage, tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _agent_archive_bytes(f"name: uuid-agent\nskills:\n  - {skill_id}\n")
    receipt = await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="publish")

    version_dir = storage.resources_root / receipt.version.storage_key
    published_config = yaml.safe_load((version_dir / "config.yaml").read_text())
    assert published_config["skills"] == [skill_id]
    async with session_factory() as verification:
        dependencies = list((await verification.execute(select(ResourceDependency).where(ResourceDependency.source_resource_id == receipt.resource.id))).scalars())
        assert [item.target_resource_id for item in dependencies] == [skill_id]


@pytest.mark.asyncio
async def test_agent_import_commits_exactly_once(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = ResourceStorage(tmp_path)
    await _publish_skill_dependency(session_factory, storage, tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _agent_archive_bytes("name: once-agent\nskills:\n  - review-skill\n")

    real_commit = AsyncSession.commit
    commits = {"count": 0}

    async def _counting_commit(self, *args, **kwargs):
        commits["count"] += 1
        return await real_commit(self, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "commit", _counting_commit)
    await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="publish")
    assert commits["count"] == 1


@pytest.mark.asyncio
async def test_import_publication_checks_dependency_readiness_before_touching_storage(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#167 ordering on the import primitive: the readiness check precedes any publish_staged."""
    storage = ResourceStorage(tmp_path)
    await _create_skill(session_factory)  # active but unpublished (latest_version == 0)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _agent_archive_bytes("name: blocked-agent\nskills:\n  - review-skill\n")

    events: list[str] = []
    real_ready = ResourceService.assert_required_dependencies_ready

    async def _tracking_ready(self, source):
        events.append("deps_ready")
        return await real_ready(self, source)

    real_publish_staged = ResourceStorage.publish_staged

    def _tracking_publish_staged(self, staged, *, version):
        events.append("publish_staged")
        return real_publish_staged(self, staged, version=version)

    monkeypatch.setattr(ResourceService, "assert_required_dependencies_ready", _tracking_ready)
    monkeypatch.setattr(ResourceStorage, "publish_staged", _tracking_publish_staged)

    with pytest.raises(ResourceConflict, match="Required resource dependencies are not published"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="publish")

    assert events == ["deps_ready"]
    assert await _agent_rows(session_factory) == []
    _assert_no_import_residue(storage)


@pytest.mark.asyncio
async def test_agent_import_rejects_oversized_compressed_archive(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    storage = ResourceStorage(tmp_path, limits=StorageLimits(max_archive_bytes=64))
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _agent_archive_bytes("name: huge-agent\n")
    assert len(archive) > 64

    with pytest.raises(StorageValidationError, match="Archive exceeds compressed size limit"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="publish")

    assert await _agent_rows(session_factory) == []
    _assert_no_import_residue(storage)


@pytest.mark.asyncio
async def test_agent_import_rejects_invalid_zip_package(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)

    with pytest.raises(StorageValidationError, match="Resource archive is not a valid ZIP file"):
        await importer.import_package(_actor(), _FakeUpload(b"this is not a zip file"), kind="agent", mode="publish")

    assert await _agent_rows(session_factory) == []
    _assert_no_import_residue(storage)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("member_name", "expected_message", "symlink"),
    [
        ("../evil.txt", "Archive member contains path traversal", False),
        ("nested\\evil.txt", "Archive member contains path traversal separator", False),
        ("link.txt", "Archive contains symlink", True),
    ],
)
async def test_agent_import_rejects_illegal_archive_members(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    member_name: str,
    expected_message: str,
    symlink: bool,
) -> None:
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        info = zipfile.ZipInfo(member_name)
        if symlink:
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
        bundle.writestr(info, "payload")
        bundle.writestr("config.yaml", "name: evil-agent\n")
    archive.seek(0)

    with pytest.raises(StorageValidationError, match=expected_message):
        await importer.import_package(_actor(), _FakeUpload(archive.getvalue()), kind="agent", mode="publish")

    assert await _agent_rows(session_factory) == []
    _assert_no_import_residue(storage)


@pytest.mark.asyncio
async def test_agent_import_rejects_non_skill_dependency(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    storage = ResourceStorage(tmp_path)
    async with session_factory() as session:
        other = await ResourceService(session, _actor()).create_resource(
            resource_type="agent",
            slug="other-agent",
            display_name="Other Agent",
            storage_kind="filesystem",
        )
        await session.commit()
        other_id = other.id
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _agent_archive_bytes(f"name: dependent-agent\nskills:\n  - {other_id}\n")

    with pytest.raises(ValueError, match="is not a Skill"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="publish")

    # Only the pre-created dependency resource exists; the import added nothing.
    agents = await _agent_rows(session_factory)
    assert [item.slug for item in agents] == ["other-agent"]
    _assert_no_import_residue(storage)


@pytest.mark.asyncio
async def test_import_publication_service_failure_leaves_no_rows_or_directories(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = ResourceStorage(tmp_path)
    skill_id = await _publish_skill_dependency(session_factory, storage, tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _agent_archive_bytes("name: doomed-agent\nskills:\n  - review-skill\n")

    async def _exploding_publish(self, resource_id, *, expected_draft_revision, scan_result):
        raise RuntimeError("publish exploded")

    monkeypatch.setattr(ResourceService, "publish", _exploding_publish)

    with pytest.raises(RuntimeError, match="publish exploded"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="publish")

    assert await _agent_rows(session_factory) == []
    async with session_factory() as verification:
        versions = list((await verification.execute(select(ResourceVersion))).scalars())
        drafts = list((await verification.execute(select(ResourceDraft))).scalars())
    # The dependency skill's published version is the only version: the
    # failed import added none and left no draft rows behind.
    assert [item.resource_id for item in versions] == [skill_id]
    assert drafts == []
    _assert_no_import_residue(storage)


@pytest.mark.asyncio
async def test_import_publication_discards_new_draft_directory_when_database_fails_after_store_draft(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The generic draft-cleanup rule: a DB failure after store_draft drops the new draft directory."""
    storage = ResourceStorage(tmp_path)
    await _publish_skill_dependency(session_factory, storage, tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _agent_archive_bytes("name: orphan-agent\nskills:\n  - review-skill\n")

    async def _exploding_save_draft(self, resource_id, **kwargs):
        raise RuntimeError("save draft exploded")

    monkeypatch.setattr(ResourceService, "save_draft", _exploding_save_draft)

    with pytest.raises(RuntimeError, match="save draft exploded"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="publish")

    assert await _agent_rows(session_factory) == []
    _assert_no_import_residue(storage)


@pytest.mark.asyncio
async def test_import_publication_commit_failure_keeps_published_directory_for_reconciliation(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An uncertain commit keeps the published version directory (#167 semantics)."""
    storage = ResourceStorage(tmp_path)
    await _publish_skill_dependency(session_factory, storage, tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _agent_archive_bytes("name: uncertain-agent\nskills:\n  - review-skill\n")

    async def _broken_commit(self, *args, **kwargs):
        raise RuntimeError("commit exploded")

    monkeypatch.setattr(AsyncSession, "commit", _broken_commit)

    with pytest.raises(RuntimeError, match="commit exploded"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="publish")

    agents_root = storage.resources_root / "agents"
    kept_versions = [path for path in agents_root.glob("*/versions/1") if path.is_dir()]
    kept_drafts = [path for path in agents_root.glob("*/draft/1") if path.is_dir()]
    assert len(kept_versions) == 1 and (kept_versions[0] / "config.yaml").is_file()
    # The draft directory is conservatively kept when the commit outcome is uncertain.
    assert len(kept_drafts) == 1
    # The rolled-back session leaves no catalog rows behind in this deterministic test.
    assert await _agent_rows(session_factory) == []


@pytest.mark.asyncio
async def test_agent_import_duplicate_slug_returns_conflict(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    storage = ResourceStorage(tmp_path)
    async with session_factory() as session:
        await ResourceService(session, _actor()).create_resource(
            resource_type="agent",
            slug="imported-agent",
            display_name="Imported Agent",
            storage_kind="filesystem",
        )
        await session.commit()
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _agent_archive_bytes("name: imported-agent\n")

    with pytest.raises(ResourceConflict, match="already exists for this owner"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="publish")

    agents = await _agent_rows(session_factory, slug="imported-agent")
    assert len(agents) == 1
    _assert_no_import_residue(storage)


@pytest.mark.asyncio
async def test_skill_import_publishes_in_one_transaction(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """T2: the skill archive publishes through the same single-transaction primitive."""
    storage = ResourceStorage(tmp_path)
    audit_events: list[tuple] = []

    async def _collect(*args) -> None:
        audit_events.append(args)

    importer = ResourceImporter(storage, session_factory=session_factory, audit=_collect)
    receipt = await importer.import_package(_actor(), _FakeUpload(_skill_archive_bytes()), kind="skill", mode="publish")

    assert isinstance(receipt, ImportReceipt)
    resource = receipt.resource
    assert receipt.version is not None and receipt.draft is None
    assert resource.type == "skill"
    assert resource.slug == "imported-skill"
    assert resource.visibility == "private"
    assert resource.provenance == "user"
    assert resource.lifecycle_status == "active"
    assert resource.latest_version == 1
    # Publication does not reset the draft revision marker (existing contract).
    assert resource.draft_revision == 1
    uuid.UUID(resource.id)  # canonical UUID identity

    version = receipt.version
    assert version.version == 1
    assert version.scan_result == {"status": "validated_import"}
    version_dir = storage.resources_root / version.storage_key
    assert (version_dir / "SKILL.md").is_file()
    # Disk and catalog agree on the content hash.
    assert version.content_hash == storage.inspect_directory("skill", version_dir).content_hash

    async with session_factory() as verification:
        persisted_version = await verification.get(ResourceVersion, version.id)
        assert persisted_version is not None and persisted_version.scan_result == {"status": "validated_import"}
        assert await verification.get(ResourceDraft, resource.id) is None
        dependencies = list((await verification.execute(select(ResourceDependency).where(ResourceDependency.source_resource_id == resource.id))).scalars())
        assert dependencies == []
    assert not (storage.resources_root / f"skills/{resource.id}/draft/1").exists()

    # The audit event is unchanged: one event after the successful commit.
    assert audit_events == [
        (
            "owner",
            "resource_imported",
            "skill",
            resource.id,
            {"version": 1, "content_hash": version.content_hash},
        )
    ]


@pytest.mark.asyncio
async def test_skill_import_commits_exactly_once(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    real_commit = AsyncSession.commit
    commits = {"count": 0}

    async def _counting_commit(self, *args, **kwargs):
        commits["count"] += 1
        return await real_commit(self, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "commit", _counting_commit)
    await importer.import_package(_actor(), _FakeUpload(_skill_archive_bytes()), kind="skill", mode="publish")
    assert commits["count"] == 1


@pytest.mark.asyncio
async def test_skill_import_duplicate_slug_returns_conflict(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """T2 alignment: the skill import surfaces duplicate slugs as ResourceConflict, not IntegrityError."""
    storage = ResourceStorage(tmp_path)
    async with session_factory() as session:
        await ResourceService(session, _actor()).create_resource(
            resource_type="skill",
            slug="imported-skill",
            display_name="Imported Skill",
            storage_kind="filesystem",
        )
        await session.commit()
    importer = ResourceImporter(storage, session_factory=session_factory)

    with pytest.raises(ResourceConflict, match="already exists for this owner"):
        await importer.import_package(_actor(), _FakeUpload(_skill_archive_bytes()), kind="skill", mode="publish")

    skills = await _resource_rows(session_factory, "skill", slug="imported-skill")
    assert len(skills) == 1
    _assert_no_import_residue(storage, "skill")


@pytest.mark.asyncio
async def test_skill_import_rejects_oversized_compressed_archive(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    storage = ResourceStorage(tmp_path, limits=StorageLimits(max_archive_bytes=64))
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _skill_archive_bytes()
    assert len(archive) > 64

    with pytest.raises(StorageValidationError, match="Archive exceeds compressed size limit"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="skill", mode="publish")

    assert await _resource_rows(session_factory, "skill") == []
    _assert_no_import_residue(storage, "skill")


@pytest.mark.asyncio
async def test_skill_import_rejects_invalid_zip_package(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)

    with pytest.raises(StorageValidationError, match="Resource archive is not a valid ZIP file"):
        await importer.import_package(_actor(), _FakeUpload(b"this is not a zip file"), kind="skill", mode="publish")

    assert await _resource_rows(session_factory, "skill") == []
    _assert_no_import_residue(storage, "skill")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("member_name", "expected_message", "symlink"),
    [
        ("../evil.txt", "Archive member contains path traversal", False),
        ("nested\\evil.txt", "Archive member contains path traversal separator", False),
        ("link.txt", "Archive contains symlink", True),
    ],
)
async def test_skill_import_rejects_illegal_archive_members(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    member_name: str,
    expected_message: str,
    symlink: bool,
) -> None:
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        info = zipfile.ZipInfo(member_name)
        if symlink:
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
        bundle.writestr(info, "payload")
        bundle.writestr("SKILL.md", "---\nname: imported-skill\ndescription: Imported skill.\n---\n")
    archive.seek(0)

    with pytest.raises(StorageValidationError, match=expected_message):
        await importer.import_package(_actor(), _FakeUpload(archive.getvalue()), kind="skill", mode="publish")

    assert await _resource_rows(session_factory, "skill") == []
    _assert_no_import_residue(storage, "skill")


@pytest.mark.asyncio
async def test_skill_import_rejects_archive_without_valid_skill_md(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("README.md", "no skill here\n")
    archive.seek(0)

    # Ticket 42: the shared enterprise validator refuses the package, so the
    # wording follows the validator's field-level message.
    with pytest.raises(StorageValidationError, match="Skill archive rejected: SKILL.md not found"):
        await importer.import_package(_actor(), _FakeUpload(archive.getvalue()), kind="skill", mode="publish")

    assert await _resource_rows(session_factory, "skill") == []
    _assert_no_import_residue(storage, "skill")


@pytest.mark.parametrize(
    ("member_name", "symlink", "expected_message"),
    [
        ("../escape.txt", False, "Archive member contains path traversal"),
        ("nested\\escape.txt", False, "Archive member contains path traversal separator"),
        ("/absolute.txt", False, "Archive member contains path traversal"),
        ("link.txt", True, "Archive contains symlink"),
    ],
)
def test_archive_extraction_entry_points_share_member_wording(
    tmp_path: Path,
    member_name: str,
    symlink: bool,
    expected_message: str,
) -> None:
    """The three extraction entries refuse the same illegal member with the same wording.

    Entry points: the shared ``ResourceStorage.extract_archive`` primitive
    (used by ``stage_archive``), the skill package extractor behind
    preview/confirm, and the importer's bounded intake extractor.
    """
    storage = ResourceStorage(tmp_path)
    archive = tmp_path / "illegal.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        info = zipfile.ZipInfo(member_name)
        if symlink:
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
        bundle.writestr(info, "payload")

    entries = (
        ("storage", lambda destination: storage.extract_archive(archive, destination)),
        ("skill_package", lambda destination: _extract_skill_package_archive(archive, destination, storage)),
        ("importer", lambda destination: _extract_import_archive(archive, destination, storage)),
    )
    messages = []
    for index, (_, extract) in enumerate(entries):
        with pytest.raises(StorageValidationError) as caught:
            extract(tmp_path / f"dest-{index}")
        messages.append(str(caught.value))
    assert messages == [expected_message] * len(entries)


def test_archive_extraction_bad_zip_wording_stays_per_caller(tmp_path: Path) -> None:
    """The invalid-ZIP translation keeps each caller's historical wording verbatim."""
    storage = ResourceStorage(tmp_path)
    archive = tmp_path / "broken.zip"
    archive.write_bytes(b"not a zip file")

    # stage_archive shares the primitive's propagation; the archive-draft flow
    # has always let BadZipFile surface unwrapped.
    with pytest.raises(zipfile.BadZipFile):
        storage.extract_archive(archive, tmp_path / "dest-storage")

    with pytest.raises(StorageValidationError, match="Skill package is not a valid ZIP file"):
        _extract_skill_package_archive(archive, tmp_path / "dest-skill", storage)

    with pytest.raises(StorageValidationError, match="Resource archive is not a valid ZIP file"):
        _extract_import_archive(archive, tmp_path / "dest-import", storage)


@pytest.mark.asyncio
async def test_import_package_rejects_unimplemented_kind_mode_combinations(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """T3 lands the skill draft path; agent drafts and unknown kinds still fail closed."""
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _agent_archive_bytes("name: anything-agent\n")

    with pytest.raises(ValueError, match="Unsupported import kind/mode"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="draft")
    with pytest.raises(ValueError, match="Unsupported import kind/mode"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="workflow", mode="publish")


def test_canonical_json_hash_digest_is_unchanged_across_delegates() -> None:
    fixture = {"b": 1, "a": [1, 2, {"z": "é"}], "nested": {"x": None, "y": True}, "empty": {}}
    expected = hashlib.sha256(json.dumps(fixture, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()).hexdigest()

    assert canonical_json_hash(fixture) == expected
    # The three former copies now delegate and must keep the exact digest.
    assert ResourcePublisher._database_hash(fixture) == expected
    assert bundled._database_hash(fixture) == expected
    assert _json_hash(fixture) == expected


# --- T3: read-only Skill package preview -----------------------------------


def _skill_package_zip_bytes() -> bytes:
    """A three-member Skill package (body, script, reference) for preview/draft."""
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("SKILL.md", "---\nname: preview-skill\ndescription: Preview target.\n---\n\n# Preview\n")
        bundle.writestr("scripts/analyze.py", "print('analyze')\n")
        bundle.writestr("references/notes.md", "# Notes\n")
    return archive.getvalue()


@pytest.mark.asyncio
async def test_preview_package_projects_scope_and_persists_nothing(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """The preview projects exactly what a confirmed import would upload — and persists nothing."""
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)

    preview = await importer.preview_package(_actor("previewer"), _FakeUpload(_skill_package_zip_bytes()), origin="zip")

    assert preview["origin"] == "zip"
    assert preview["name"] == "preview-skill"
    assert preview["description"] == "Preview target."
    assert preview["destination"] == {"resource_type": "skill", "visibility": "private", "owner_id": "previewer"}
    assert [(item["path"], item["role"]) for item in preview["files"]] == [
        ("SKILL.md", "body"),
        ("references/notes.md", "reference"),
        ("scripts/analyze.py", "script"),
    ]
    assert preview["file_count"] == 3
    assert preview["body_truncated"] is False
    assert len(preview["package_hash"]) == 64

    assert await _resource_rows(session_factory, "skill") == []
    _assert_no_import_residue(storage, "skill")


@pytest.mark.asyncio
async def test_preview_package_wraps_markdown_origin_as_skill_body(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    markdown = "---\nname: md-skill\ndescription: Markdown origin.\n---\n\n# Md\n"

    preview = await importer.preview_package(_actor(), _FakeUpload(markdown.encode()), origin="markdown")

    assert preview["origin"] == "markdown"
    assert preview["name"] == "md-skill"
    assert [(item["path"], item["role"]) for item in preview["files"]] == [("SKILL.md", "body")]
    assert preview["destination"]["owner_id"] == "owner"


@pytest.mark.asyncio
async def test_preview_package_rejects_unsupported_origin(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)

    with pytest.raises(StorageValidationError, match="Unsupported Skill package origin: exe"):
        await importer.preview_package(_actor(), _FakeUpload(_skill_package_zip_bytes()), origin="exe")

    assert await _resource_rows(session_factory, "skill") == []
    _assert_no_import_residue(storage, "skill")


@pytest.mark.asyncio
async def test_preview_package_rejects_oversized_upload_with_skill_wording(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """The preview/confirm intake keeps its historical overflow wording, not the archive default."""
    storage = ResourceStorage(tmp_path, limits=StorageLimits(max_archive_bytes=64))
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _skill_package_zip_bytes()
    assert len(archive) > 64

    with pytest.raises(StorageValidationError, match="Skill package exceeds size limit"):
        await importer.preview_package(_actor(), _FakeUpload(archive), origin="zip")

    _assert_no_import_residue(storage, "skill")


# --- T3: Skill draft-mode import (the #120 confirm leg) ---------------------


@pytest.mark.asyncio
async def test_skill_draft_import_lands_private_draft_without_publishing(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """The confirmed import lands as the owner's private draft and never publishes by itself."""
    storage = ResourceStorage(tmp_path)
    audit_calls: list[tuple] = []

    async def _audit(actor_id, action, resource_type=None, resource_id=None, detail=None, **kwargs) -> None:
        audit_calls.append((actor_id, action, resource_type, resource_id, detail))

    importer = ResourceImporter(storage, session_factory=session_factory, audit=_audit)
    archive = _skill_package_zip_bytes()
    preview = await importer.preview_package(_actor(), _FakeUpload(archive), origin="zip")

    receipt = await importer.import_package(
        _actor(),
        _FakeUpload(archive),
        kind="skill",
        mode="draft",
        origin="zip",
        expected_package_hash=preview["package_hash"],
    )

    assert receipt.version is None
    assert receipt.draft is not None and receipt.draft.revision == 1
    assert receipt.draft.content_hash == preview["package_hash"]
    assert receipt.resource.visibility == "private"

    async with session_factory() as session:
        resource = await session.get(Resource, receipt.resource.id)
        assert resource is not None
        assert resource.latest_version == 0 and resource.draft_revision == 1
        assert (await session.execute(select(ResourceVersion))).scalars().all() == []
        draft = await session.get(ResourceDraft, resource.id)
        assert draft is not None and draft.revision == 1 and draft.content_hash == preview["package_hash"]

    draft_dir = storage.resources_root / "skills" / receipt.resource.id / "draft" / "1"
    assert (draft_dir / "SKILL.md").is_file()
    assert (draft_dir / "scripts" / "analyze.py").is_file()
    assert (draft_dir / "references" / "notes.md").is_file()

    assert [(call[1], call[2]) for call in audit_calls] == [("skill_import_confirmed", "skill")]
    assert audit_calls[0][0] == "owner"
    assert audit_calls[0][4] == {"origin": "zip", "revision": 1, "content_hash": preview["package_hash"]}


@pytest.mark.asyncio
async def test_skill_draft_import_rejects_hash_mismatch_without_residue(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """Content that does not match the confirmed preview hash is refused before anything persists."""
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)

    with pytest.raises(StorageValidationError, match="Skill package does not match the confirmed preview hash"):
        await importer.import_package(
            _actor(),
            _FakeUpload(_skill_package_zip_bytes()),
            kind="skill",
            mode="draft",
            origin="zip",
            expected_package_hash="0" * 64,
        )

    assert await _resource_rows(session_factory, "skill") == []
    _assert_no_import_residue(storage, "skill")


@pytest.mark.asyncio
async def test_skill_draft_import_duplicate_slug_returns_conflict(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """A repeated confirm slug is a 409 conflict; the first draft survives."""
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _skill_package_zip_bytes()
    preview = await importer.preview_package(_actor(), _FakeUpload(archive), origin="zip")
    await importer.import_package(
        _actor(),
        _FakeUpload(archive),
        kind="skill",
        mode="draft",
        origin="zip",
        expected_package_hash=preview["package_hash"],
    )

    with pytest.raises(ResourceConflict):
        await importer.import_package(
            _actor(),
            _FakeUpload(archive),
            kind="skill",
            mode="draft",
            origin="zip",
            expected_package_hash=preview["package_hash"],
        )

    skills = await _resource_rows(session_factory, "skill")
    assert len(skills) == 1
    draft_dir = storage.resources_root / "skills" / skills[0].id / "draft" / "1"
    assert (draft_dir / "SKILL.md").is_file()


@pytest.mark.asyncio
async def test_skill_draft_import_failure_after_store_draft_leaves_no_residue(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The T3 cleanup replacement: a DB failure after store_draft drops the stored draft at its own revision."""
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _skill_package_zip_bytes()
    preview = await importer.preview_package(_actor(), _FakeUpload(archive), origin="zip")

    async def _exploding_save_draft(self, resource_id, **kwargs):
        raise RuntimeError("save draft exploded")

    monkeypatch.setattr(ResourceService, "save_draft", _exploding_save_draft)

    with pytest.raises(RuntimeError, match="save draft exploded"):
        await importer.import_package(
            _actor(),
            _FakeUpload(archive),
            kind="skill",
            mode="draft",
            origin="zip",
            expected_package_hash=preview["package_hash"],
        )

    assert await _resource_rows(session_factory, "skill") == []
    _assert_no_import_residue(storage, "skill")


@pytest.mark.asyncio
async def test_skill_draft_import_commit_failure_keeps_draft_directory_for_reconciliation(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An uncertain commit keeps the draft directory (#167 semantics, draft-mode mirror of the publish rule)."""
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _skill_package_zip_bytes()
    preview = await importer.preview_package(_actor(), _FakeUpload(archive), origin="zip")

    async def _broken_commit(self, *args, **kwargs):
        raise RuntimeError("commit exploded")

    monkeypatch.setattr(AsyncSession, "commit", _broken_commit)

    with pytest.raises(RuntimeError, match="commit exploded"):
        await importer.import_package(
            _actor(),
            _FakeUpload(archive),
            kind="skill",
            mode="draft",
            origin="zip",
            expected_package_hash=preview["package_hash"],
        )

    skills_root = storage.resources_root / "skills"
    kept_drafts = [path for path in skills_root.glob("*/draft/1") if path.is_dir()]
    assert len(kept_drafts) == 1 and (kept_drafts[0] / "SKILL.md").is_file()
    assert await _resource_rows(session_factory, "skill") == []


@pytest.mark.asyncio
async def test_skill_draft_import_requires_origin_and_expected_hash(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """Draft mode fails closed when the preview-binding inputs are missing."""
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _skill_package_zip_bytes()

    with pytest.raises(ValueError, match="requires origin and expected_package_hash"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="skill", mode="draft")
    with pytest.raises(ValueError, match="requires origin and expected_package_hash"):
        await importer.import_package(
            _actor(),
            _FakeUpload(archive),
            kind="skill",
            mode="draft",
            origin="zip",
            expected_package_hash=None,
        )


# --- T4: seed_manifest (bundled seeding folded into the importer seam) ------


SEED_SKILL_ID = "11111111-1111-5111-8111-111111111111"
SEED_AGENT_ID = "22222222-2222-5222-8222-222222222222"
SEED_SQUATTER_ID = "99999999-9999-5999-8999-999999999999"


def _write_seed_source_root(tmp_path: Path) -> Path:
    source_root = tmp_path / "bundle-source"
    skill_dir = source_root / "skills" / "review"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: review\ndescription: Review\n---\nReview carefully.\n",
        encoding="utf-8",
    )
    agent_dir = source_root / "agents" / "reviewer"
    agent_dir.mkdir(parents=True)
    (agent_dir / "config.yaml").write_text(
        "name: reviewer\ndescription: Reviewer\nskills:\n  - review\n",
        encoding="utf-8",
    )
    (agent_dir / "SOUL.md").write_text("Review carefully.\n", encoding="utf-8")
    return source_root


def _write_seed_manifest(source_root: Path, *, skill_visibility: str = "public", agent_visibility: str = "public", with_agent: bool = True) -> Path:
    resources: list[dict] = [
        {
            "id": SEED_SKILL_ID,
            "type": "skill",
            "slug": "review",
            "display_name": "评审",
            "visibility": skill_visibility,
            "source": "skills/review",
        }
    ]
    if with_agent:
        resources.append(
            {
                "id": SEED_AGENT_ID,
                "type": "agent",
                "slug": "reviewer",
                "display_name": "评审智能体",
                "visibility": agent_visibility,
                "source": "agents/reviewer",
            }
        )
    manifest_path = source_root / "bundled-resources.json"
    manifest_path.write_text(
        json.dumps({"schema_version": 1, "resources": resources}),
        encoding="utf-8",
    )
    return manifest_path


async def _add_seed_squatter(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """A foreign resource already occupies the manifest agent's (type, owner, slug)."""
    async with session_factory() as session:
        session.add(
            Resource(
                id=SEED_SQUATTER_ID,
                type="agent",
                slug="reviewer",
                display_name="Squatter",
                owner_id="system-owner",
                visibility="public",
                lifecycle_status="active",
                latest_version=0,
                draft_revision=0,
                storage_kind="filesystem",
                storage_key=f"agents/{SEED_SQUATTER_ID}",
                provenance=ResourceProvenance.USER.value,
                system_owned=False,
                authz_revision=1,
            )
        )
        await session.commit()


async def _remove_seed_squatter(session_factory: async_sessionmaker[AsyncSession]) -> None:
    """Clear the planted identity collision so a retry can proceed."""
    async with session_factory() as session:
        squatter = await session.get(Resource, SEED_SQUATTER_ID)
        if squatter is not None:
            await session.delete(squatter)
            await session.commit()


@pytest.mark.asyncio
async def test_seed_manifest_publishes_one_transaction_and_wrapper_matches(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """seed_manifest keeps batched single-commit semantics and the bundled wrapper reports identically."""
    source_root = _write_seed_source_root(tmp_path)
    manifest_path = _write_seed_manifest(source_root)
    storage = ResourceStorage(tmp_path / "seed-runtime")
    importer = ResourceImporter(storage, session_factory=session_factory)

    first = await importer.seed_manifest(
        manifest_path=manifest_path,
        source_root=source_root,
        owner_id="system-owner",
    )
    assert (first.created, first.updated, first.unchanged, first.skipped) == (2, 0, 0, 0)

    second = await importer.seed_manifest(
        manifest_path=manifest_path,
        source_root=source_root,
        owner_id="system-owner",
    )
    assert (second.created, second.updated, second.unchanged, second.skipped) == (0, 0, 2, 0)

    async with session_factory() as session:
        resources = {resource.id: resource for resource in (await session.execute(select(Resource))).scalars()}
        assert set(resources) == {SEED_SKILL_ID, SEED_AGENT_ID}
        assert all(resource.provenance == ResourceProvenance.BUNDLED.value for resource in resources.values())
        assert all(resource.latest_version == 1 for resource in resources.values())
        dependencies = {(item.source_resource_id, item.target_resource_id) for item in (await session.execute(select(ResourceDependency))).scalars()}
        assert dependencies == {(SEED_AGENT_ID, SEED_SKILL_ID)}
        agent_version = await session.scalar(select(ResourceVersion).where(ResourceVersion.resource_id == SEED_AGENT_ID))
        assert agent_version is not None
        assert agent_version.scan_result == {"status": "trusted_bundled_manifest", "manifest_schema": 1}
        agent_config = yaml.safe_load((storage.resources_root / agent_version.storage_key / "config.yaml").read_text(encoding="utf-8"))
        assert agent_config["skills"] == [SEED_SKILL_ID]

    # The compatibility wrapper delegates to the same pipeline: a re-seed
    # through it reports unchanged and touches neither rows nor directories.
    wrapper_report = await bundled.seed_bundled_resources(
        session_factory,
        storage,
        manifest_path=manifest_path,
        source_root=source_root,
        owner_id="system-owner",
    )
    assert (wrapper_report.created, wrapper_report.updated, wrapper_report.unchanged, wrapper_report.skipped) == (0, 0, 2, 0)


@pytest.mark.asyncio
async def test_seed_manifest_deterministic_failure_discards_new_version_directories(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """A rejected seed transaction rolls back and discards the version directories this run published."""
    source_root = _write_seed_source_root(tmp_path)
    manifest_path = _write_seed_manifest(source_root)
    await _add_seed_squatter(session_factory)
    storage = ResourceStorage(tmp_path / "seed-runtime")
    importer = ResourceImporter(storage, session_factory=session_factory)

    with pytest.raises(StorageConflict, match="Bundled identity agent/reviewer conflicts with"):
        await importer.seed_manifest(
            manifest_path=manifest_path,
            source_root=source_root,
            owner_id="system-owner",
        )

    # The skill entry published its first version directory before the agent
    # identity collision; the rollback leaves it unreferenced, so the run
    # must discard it (a retry re-creates the same path cleanly).
    assert not (storage.resources_root / "skills" / SEED_SKILL_ID / "versions" / "1").exists()
    _assert_no_import_residue(storage, "skill")
    _assert_no_import_residue(storage, "agent")
    async with session_factory() as session:
        rows = list((await session.execute(select(Resource))).scalars())
        assert [resource.id for resource in rows] == [SEED_SQUATTER_ID]


@pytest.mark.asyncio
async def test_seed_manifest_failure_keeps_existing_matching_version_directories(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """Retry recovery: a versions/N directory a prior run published but never
    committed is hash-verified and reused on the retry, and a later manifest
    failure never discards it.

    The rerun must reach the ``expected_path.exists()`` reuse branch, so the
    stored latest hash has to differ from the manifest hash (otherwise the
    unchanged-skill ``continue`` short-circuits before the reuse check). The
    skill source therefore moves to content B while versions/2 already holds B.
    """
    source_root = _write_seed_source_root(tmp_path)
    storage = ResourceStorage(tmp_path / "seed-runtime")
    importer = ResourceImporter(storage, session_factory=session_factory)

    # Seed the skill alone (content A) so v1 exists and latest_version=1.
    skill_only = _write_seed_manifest(source_root, with_agent=False)
    first = await importer.seed_manifest(
        manifest_path=skill_only,
        source_root=source_root,
        owner_id="system-owner",
    )
    assert first.created == 1
    skill_version_dir = storage.resources_root / "skills" / SEED_SKILL_ID / "versions" / "1"
    assert skill_version_dir.is_dir()

    # The skill source now ships content B, so the manifest hashes to B — which
    # differs from the stored v1 (A) and keeps the rerun off the unchanged path.
    skill_dir = source_root / "skills" / "review"
    (skill_dir / "SKILL.md").write_text(
        "---\nname: review\ndescription: Review\n---\nReview thoroughly (revised).\n",
        encoding="utf-8",
    )

    # Simulate the uncertain-commit residue: a prior run published versions/2
    # (content B) to disk but never committed its ResourceVersion row. The
    # reuse branch must hash-verify and adopt that directory, not re-publish it.
    staged = storage.stage_directory("skill", SEED_SKILL_ID, skill_dir)
    storage.publish_staged(staged, version=2)
    reused_version_dir = storage.resources_root / "skills" / SEED_SKILL_ID / "versions" / "2"
    assert reused_version_dir.is_dir()

    # Widen the manifest and plant the identity collision: the rerun reuses the
    # existing versions/2 for the skill, then fails on the agent entry.
    manifest_path = _write_seed_manifest(source_root)
    await _add_seed_squatter(session_factory)

    with pytest.raises(StorageConflict, match="Bundled identity agent/reviewer conflicts with"):
        await importer.seed_manifest(
            manifest_path=manifest_path,
            source_root=source_root,
            owner_id="system-owner",
        )

    # The reused versions/2 was not published this run, so the rolled-back
    # transaction leaves it intact (content B, untouched); the skill row stays
    # at v1 because the v2 row never committed.
    assert reused_version_dir.is_dir()
    assert (reused_version_dir / "SKILL.md").read_text(encoding="utf-8").endswith("Review thoroughly (revised).\n")
    async with session_factory() as session:
        rows = {resource.id for resource in (await session.execute(select(Resource))).scalars()}
        assert rows == {SEED_SKILL_ID, SEED_SQUATTER_ID}
        skill = await session.get(Resource, SEED_SKILL_ID)
        assert skill.latest_version == 1
        v2_rows = list(
            (
                await session.execute(
                    select(ResourceVersion).where(
                        ResourceVersion.resource_id == SEED_SKILL_ID,
                        ResourceVersion.version == 2,
                    )
                )
            ).scalars()
        )
        assert v2_rows == []

    # Clearing the collision lets the retry land: the skill reuses versions/2
    # (updated=1) and the agent publishes fresh (created=1).
    await _remove_seed_squatter(session_factory)
    second = await importer.seed_manifest(
        manifest_path=manifest_path,
        source_root=source_root,
        owner_id="system-owner",
    )
    assert (second.created, second.updated, second.unchanged, second.skipped) == (1, 1, 0, 0)
    async with session_factory() as session:
        skill = await session.get(Resource, SEED_SKILL_ID)
        assert skill.latest_version == 2
        agent = await session.get(Resource, SEED_AGENT_ID)
        assert agent is not None and agent.latest_version == 1


@pytest.mark.asyncio
async def test_seed_manifest_version_path_hash_conflict_is_kept_not_discarded(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """A versions/N directory whose hash contradicts the manifest is a hard
    StorageConflict; the existing directory is neither adopted nor deleted.
    """
    source_root = _write_seed_source_root(tmp_path)
    storage = ResourceStorage(tmp_path / "seed-runtime")
    importer = ResourceImporter(storage, session_factory=session_factory)

    # Seed the skill alone (content A) so v1 exists and latest_version=1.
    skill_only = _write_seed_manifest(source_root, with_agent=False)
    first = await importer.seed_manifest(
        manifest_path=skill_only,
        source_root=source_root,
        owner_id="system-owner",
    )
    assert first.created == 1

    # A prior run left versions/2 holding content A. The skill source then moves
    # to content B, so the retry's manifest hash (B) contradicts versions/2 (A).
    skill_dir = source_root / "skills" / "review"
    staged = storage.stage_directory("skill", SEED_SKILL_ID, skill_dir)
    storage.publish_staged(staged, version=2)
    conflict_dir = storage.resources_root / "skills" / SEED_SKILL_ID / "versions" / "2"
    assert conflict_dir.is_dir()
    (skill_dir / "SKILL.md").write_text(
        "---\nname: review\ndescription: Review\n---\nReview thoroughly (revised).\n",
        encoding="utf-8",
    )

    with pytest.raises(StorageConflict, match=f"Bundled version path conflict: {SEED_SKILL_ID}@2"):
        await importer.seed_manifest(
            manifest_path=skill_only,
            source_root=source_root,
            owner_id="system-owner",
        )

    # The mismatched directory is a conflict, not garbage: it survives with its
    # original content, and the catalog stays at v1.
    assert conflict_dir.is_dir()
    assert "Review carefully." in (conflict_dir / "SKILL.md").read_text(encoding="utf-8")
    async with session_factory() as session:
        skill = await session.get(Resource, SEED_SKILL_ID)
        assert skill.latest_version == 1


def test_bundled_dependency_cycle_guard_detects_cycles() -> None:
    """The seed graph guard rejects dependency cycles and self-loops.

    The bundled manifest schema has no generic dependency field (dependencies
    only flow workflow -> agent -> skill, and skills are leaves), so a cycle
    cannot be expressed through ``seed_manifest``; this pins ``_assert_acyclic``
    directly as the guard's last line of defense.
    """
    with pytest.raises(ValueError, match="Bundled resource dependency cycle detected"):
        _assert_acyclic({"a": ["b"], "b": ["a"]})
    with pytest.raises(ValueError, match="Bundled resource dependency cycle detected"):
        _assert_acyclic({"a": ["a"]})
    # Acyclic controls: a simple chain and a diamond both pass.
    _assert_acyclic({"a": ["b"], "b": []})
    _assert_acyclic({"a": ["b", "c"], "b": ["d"], "c": ["d"], "d": []})


@pytest.mark.asyncio
async def test_seed_manifest_commit_failure_keeps_published_directories(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An uncertain commit keeps the published directories for reconciliation (#167 semantics)."""
    source_root = _write_seed_source_root(tmp_path)
    manifest_path = _write_seed_manifest(source_root, agent_visibility="public")
    storage = ResourceStorage(tmp_path / "seed-runtime")
    importer = ResourceImporter(storage, session_factory=session_factory)

    async def _broken_commit(self, *args, **kwargs):
        raise RuntimeError("commit exploded")

    monkeypatch.setattr(AsyncSession, "commit", _broken_commit)

    with pytest.raises(RuntimeError, match="commit exploded"):
        await importer.seed_manifest(
            manifest_path=manifest_path,
            source_root=source_root,
            owner_id="system-owner",
        )

    monkeypatch.undo()
    skill_version_dir = storage.resources_root / "skills" / SEED_SKILL_ID / "versions" / "1"
    agent_version_dir = storage.resources_root / "agents" / SEED_AGENT_ID / "versions" / "1"
    assert skill_version_dir.is_dir() and agent_version_dir.is_dir()
    assert await _resource_rows(session_factory, "skill") == []
    assert await _resource_rows(session_factory, "agent") == []


@pytest.mark.asyncio
async def test_seed_manifest_rejects_invalid_conflict_policy(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    source_root = _write_seed_source_root(tmp_path)
    manifest_path = _write_seed_manifest(source_root)
    importer = ResourceImporter(ResourceStorage(tmp_path / "seed-runtime"), session_factory=session_factory)

    with pytest.raises(ValueError, match="conflict policy"):
        await importer.seed_manifest(
            manifest_path=manifest_path,
            source_root=source_root,
            owner_id="system-owner",
            conflict_policy="force",
        )


@pytest.mark.asyncio
async def test_seed_manifest_rejects_invalid_manifest_schema(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    source_root = _write_seed_source_root(tmp_path)
    manifest_path = source_root / "bundled-resources.json"
    manifest_path.write_text(json.dumps({"schema_version": 2, "resources": []}), encoding="utf-8")
    importer = ResourceImporter(ResourceStorage(tmp_path / "seed-runtime"), session_factory=session_factory)

    with pytest.raises(ValueError, match="schema_version 1"):
        await importer.seed_manifest(
            manifest_path=manifest_path,
            source_root=source_root,
            owner_id="system-owner",
        )


@pytest.mark.asyncio
async def test_seed_manifest_rejects_visibility_closure(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    """A public agent may not depend on a private bundled skill (closure rule)."""
    source_root = _write_seed_source_root(tmp_path)
    manifest_path = _write_seed_manifest(source_root, skill_visibility="private", agent_visibility="public")
    storage = ResourceStorage(tmp_path / "seed-runtime")
    importer = ResourceImporter(storage, session_factory=session_factory)

    with pytest.raises(ValueError, match="visibility closure rejects"):
        await importer.seed_manifest(
            manifest_path=manifest_path,
            source_root=source_root,
            owner_id="system-owner",
        )

    assert await _resource_rows(session_factory, "skill") == []
    assert await _resource_rows(session_factory, "agent") == []
    _assert_no_import_residue(storage, "skill")
    _assert_no_import_residue(storage, "agent")
