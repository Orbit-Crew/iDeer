"""ResourceImporter contracts: one-transaction import publication (T1 agent, T2 skill).

Real SQLite + temporary ``ResourceStorage``. The importer owns bounded
intake, extraction, validation, dependency rewriting, and the single commit;
these tests pin the success path, the #167 ordering/cleanup rules reached
through the importer, the duplicate-slug 409 alignment, and the canonical
JSON hash digest that the shared ``content_hash`` helper must preserve. T2
adds the skill publish path and the shared safe-extraction wording contract
across every extraction entry point.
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
from app.agentplatform.resource_models import Resource, ResourceDependency, ResourceDraft, ResourceVersion
from app.agentplatform.resources import bundled
from app.agentplatform.resources.content_hash import canonical_json_hash
from app.agentplatform.resources.importer import ImportReceipt, ResourceImporter, _extract_import_archive
from app.agentplatform.resources.publisher import ResourcePublisher
from app.agentplatform.resources.runtime import _json_hash
from app.agentplatform.resources.service import ResourceAction, ResourceActor, ResourceConflict, ResourceService
from app.agentplatform.resources.skill_package import _extract_archive as _extract_skill_package_archive
from app.agentplatform.resources.storage import ResourceStorage, StorageLimits, StorageValidationError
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

    with pytest.raises(StorageValidationError, match="Skill archive is missing a valid SKILL.md"):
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
    """T2 lands the skill publish path; draft mode (T3) and other kinds still fail closed."""
    storage = ResourceStorage(tmp_path)
    importer = ResourceImporter(storage, session_factory=session_factory)
    archive = _agent_archive_bytes("name: anything-agent\n")

    with pytest.raises(ValueError, match="Unsupported import kind/mode"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="skill", mode="draft")
    with pytest.raises(ValueError, match="Unsupported import kind/mode"):
        await importer.import_package(_actor(), _FakeUpload(archive), kind="agent", mode="draft")


def test_canonical_json_hash_digest_is_unchanged_across_delegates() -> None:
    fixture = {"b": 1, "a": [1, 2, {"z": "é"}], "nested": {"x": None, "y": True}, "empty": {}}
    expected = hashlib.sha256(json.dumps(fixture, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()).hexdigest()

    assert canonical_json_hash(fixture) == expected
    # The three former copies now delegate and must keep the exact digest.
    assert ResourcePublisher._database_hash(fixture) == expected
    assert bundled._database_hash(fixture) == expected
    assert _json_hash(fixture) == expected
