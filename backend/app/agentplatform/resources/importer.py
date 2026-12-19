"""Single-transaction import of resource packages into the canonical catalog.

The importer owns the full import lifecycle for a package upload: bounded
intake, archive extraction, validation, dependency resolution, and one
committed publication. Callers (the gateway router today) stay thin adapters
that supply storage, the session factory, and an audit sink.
"""

from __future__ import annotations

import asyncio
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agentplatform.resource_models import Resource, ResourceDraft, ResourceVersion
from app.agentplatform.resources.publisher import ResourcePublisher, write_agent_draft_source
from app.agentplatform.resources.runtime import load_validated_agent_definition
from app.agentplatform.resources.service import ResourceActor, ResourceService
from app.agentplatform.resources.storage import ResourceStorage, StorageValidationError

AuditSink = Callable[..., Awaitable[None]]


@dataclass(frozen=True)
class ImportReceipt:
    """Outcome of an import: the created resource and its publication result.

    Publish-mode imports carry ``version``; draft-mode imports (a later
    ticket) carry ``draft`` instead. Exactly one of the two is set for a
    successful import.
    """

    resource: Resource
    version: ResourceVersion | None = None
    draft: ResourceDraft | None = None


def _extract_import_archive(
    archive_path: Path,
    destination: Path,
    storage: ResourceStorage,
) -> None:
    """Extract a bounded ZIP archive, rejecting illegal members fail-closed.

    The member rules, limits, and exclusive creation are the shared
    ``ResourceStorage.extract_archive`` primitive (also used by archive
    staging and Skill package materialization); the import path keeps its own
    invalid-ZIP translation.
    """
    try:
        storage.extract_archive(archive_path, destination)
    except zipfile.BadZipFile as exc:
        raise StorageValidationError("Resource archive is not a valid ZIP file") from exc


class ResourceImporter:
    """Import resource packages through one committed catalog transaction.

    T1 landed the agent publish path; T2 adds the skill publish path. The
    ``kind``/``mode`` dispatch is the extension point later tickets widen for
    draft-mode imports without changing the intake, extraction, or audit
    contracts.
    """

    def __init__(
        self,
        storage: ResourceStorage,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        audit: AuditSink | None = None,
    ) -> None:
        self.storage = storage
        self.session_factory = session_factory
        self.audit = audit

    async def import_package(
        self,
        actor: ResourceActor,
        upload: Any,
        *,
        kind: str,
        origin: str | None = None,
        mode: str = "publish",
        expected_package_hash: str | None = None,
    ) -> ImportReceipt:
        """Import one package upload as ``kind`` under ``mode``.

        ``origin`` and ``expected_package_hash`` are accepted for the intake
        contract shared with later import tickets; T1 does not consume them.
        Unsupported kind/mode combinations fail closed instead of silently
        dropping the upload.
        """
        if kind == "agent" and mode == "publish":
            return await self._import_agent_archive(actor, upload)
        if kind == "skill" and mode == "publish":
            return await self._import_skill_archive(actor, upload)
        raise ValueError(f"Unsupported import kind/mode combination: {kind}/{mode}")

    async def _drain_bounded_upload(
        self,
        upload: Any,
        *,
        limit: int | None = None,
        suffix: str = ".zip",
    ) -> Path:
        """Stream a chunked upload to a temporary file under the size limit.

        The returned path belongs to the caller, which must unlink it. On any
        failure the partial file is removed before the exception propagates.
        The defaults bound the upload at the storage's compressed-archive
        limit; later import flows (Skill packages) pass their own limit and
        suffix through the same seam.
        """
        if limit is None:
            limit = self.storage.limits.max_archive_bytes
        with NamedTemporaryFile(suffix=suffix, delete=False) as temporary:
            archive_path = Path(temporary.name)
        compressed_size = 0
        try:
            with archive_path.open("wb") as destination:
                while chunk := await upload.read(1024 * 1024):
                    compressed_size += len(chunk)
                    if compressed_size > limit:
                        raise StorageValidationError("Archive exceeds compressed size limit")
                    destination.write(chunk)
        except BaseException:
            archive_path.unlink(missing_ok=True)
            raise
        return archive_path

    async def _resolve_agent_skill_dependencies(
        self,
        session: AsyncSession,
        service: ResourceService,
        identities: list[str],
    ) -> list[str]:
        """Resolve declared skill identities to canonical skill resource ids.

        Each identity resolves as a resource UUID first and as a legacy skill
        slug second; anything that is not a Skill is a deterministic import
        rejection.
        """
        dependencies: list[str] = []
        for identity in identities:
            target = await session.get(Resource, identity)
            if target is None:
                target = await service.resolve_legacy_alias("skill", identity)
            if target.type != "skill":
                raise ValueError(f"Agent dependency {identity} is not a Skill")
            dependencies.append(target.id)
        return list(dict.fromkeys(dependencies))

    async def _import_agent_archive(self, actor: ResourceActor, upload: Any) -> ImportReceipt:
        archive_path = await self._drain_bounded_upload(upload)
        try:
            with TemporaryDirectory(prefix="ideer-agent-import-") as extracted:
                source = Path(extracted)
                await asyncio.to_thread(_extract_import_archive, archive_path, source, self.storage)
                config, soul = await asyncio.to_thread(load_validated_agent_definition, source, fallback_name="imported-agent")
                async with self.session_factory() as session:
                    service = ResourceService(session, actor)
                    dependencies = await self._resolve_agent_skill_dependencies(session, service, config.skills or [])
                    write_agent_draft_source(
                        source,
                        slug=config.name,
                        config={
                            **config.model_dump(mode="json"),
                            "skills": dependencies,
                        },
                        soul=soul,
                    )
                    publisher = ResourcePublisher(service, self.storage)
                    publication = await publisher.publish_import_filesystem(
                        resource_type="agent",
                        slug=config.name,
                        display_name=config.name,
                        source_dir=source,
                        dependency_ids=dependencies,
                        scan_result={"status": "validated_import"},
                    )
                    # The audit event mirrors the pre-importer router: one
                    # event, after the publication committed, inside the
                    # request's session scope.
                    if self.audit is not None:
                        await self.audit(
                            str(actor.user_id),
                            "resource_imported",
                            "agent",
                            publication.resource.id,
                            {
                                "version": publication.version.version,
                                "content_hash": publication.version.content_hash,
                            },
                        )
                    return ImportReceipt(resource=publication.resource, version=publication.version)
        finally:
            archive_path.unlink(missing_ok=True)

    async def _import_skill_archive(self, actor: ResourceActor, upload: Any) -> ImportReceipt:
        """Import a Skill archive and publish it as its first version.

        The archive keeps the harness parser (``deerflow.skills.parser``):
        switching to the enterprise front-matter validator would tighten what
        past imports accepted and is a separate decision. Publication rides
        the same single-commit import primitive as the agent path, so the
        duplicate-slug 409 and failure-cleanup rules are shared.
        """
        archive_path = await self._drain_bounded_upload(upload, suffix=".skill")
        try:
            with TemporaryDirectory(prefix="ideer-skill-import-") as extracted:
                source = Path(extracted)
                await asyncio.to_thread(_extract_import_archive, archive_path, source, self.storage)
                from deerflow.skills.parser import parse_skill_file
                from deerflow.skills.types import SkillCategory

                skill = await asyncio.to_thread(
                    parse_skill_file,
                    source / "SKILL.md",
                    category=SkillCategory.CUSTOM,
                    relative_path=Path("import"),
                )
                if skill is None:
                    raise StorageValidationError("Skill archive is missing a valid SKILL.md")
                async with self.session_factory() as session:
                    service = ResourceService(session, actor)
                    publisher = ResourcePublisher(service, self.storage)
                    publication = await publisher.publish_import_filesystem(
                        resource_type="skill",
                        slug=skill.name,
                        display_name=skill.name,
                        source_dir=source,
                        scan_result={"status": "validated_import"},
                    )
                    # The audit event mirrors the pre-importer router: one
                    # event, after the publication committed, inside the
                    # request's session scope.
                    if self.audit is not None:
                        await self.audit(
                            str(actor.user_id),
                            "resource_imported",
                            "skill",
                            publication.resource.id,
                            {
                                "version": publication.version.version,
                                "content_hash": publication.version.content_hash,
                            },
                        )
                    return ImportReceipt(resource=publication.resource, version=publication.version)
        finally:
            archive_path.unlink(missing_ok=True)
