"""Single-transaction import of resource packages into the canonical catalog.

The importer owns the full import lifecycle for a package upload: bounded
intake, archive extraction, validation, dependency resolution, and one
committed publication — plus the bundled seed manifest leg, which keeps the
catalog's batched single-transaction seeding semantics. Callers (the gateway
router and the bundled seeder today) stay thin adapters that supply storage,
the session factory, and an audit sink.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import uuid
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Any

import yaml
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agentplatform.resource_models import (
    Resource,
    ResourceDependency,
    ResourceDraft,
    ResourceProvenance,
    ResourceVersion,
)
from app.agentplatform.resources import skill_package
from app.agentplatform.resources.bundled import BundledResource, BundledSeedReport, load_bundled_manifest
from app.agentplatform.resources.content_hash import canonical_json_hash
from app.agentplatform.resources.publisher import ResourcePublisher, write_agent_draft_source
from app.agentplatform.resources.runtime import load_validated_agent_definition
from app.agentplatform.resources.service import ResourceActor, ResourceService
from app.agentplatform.resources.skill_validation import _validate_skill_frontmatter
from app.agentplatform.resources.storage import (
    PublishedResource,
    ResourceStorage,
    StorageConflict,
    StorageError,
    StorageValidationError,
)
from app.agentplatform.workflows.v2.parser import parse_workflow_v2_file

logger = logging.getLogger(__name__)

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


def _allows_dependency(source: BundledResource, target: BundledResource) -> bool:
    if source.visibility == "public":
        return target.visibility == "public"
    return True


def _resolve_reference(
    identity: str,
    *,
    expected_type: str,
    by_id: dict[str, BundledResource],
    by_identity: dict[tuple[str, str], BundledResource],
) -> BundledResource:
    target = by_id.get(identity) or by_identity.get((expected_type, identity))
    if target is None or target.type != expected_type:
        raise ValueError(f"Missing bundled {expected_type} dependency: {identity}")
    return target


def _prepare_agent(
    item: BundledResource,
    source: Path,
    *,
    by_id: dict[str, BundledResource],
    by_identity: dict[tuple[str, str], BundledResource],
) -> tuple[TemporaryDirectory[str], Path, list[str]]:
    temporary = TemporaryDirectory(prefix="bundled-agent-")
    target_root = Path(temporary.name)
    shutil.copytree(source, target_root, dirs_exist_ok=True, copy_function=shutil.copy2)
    config_path = target_root / "config.yaml"
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        temporary.cleanup()
        raise ValueError(f"Bundled Agent config must be a mapping: {item.slug}")
    dependencies: list[str] = []
    raw_skills = raw.get("skills") or []
    if not isinstance(raw_skills, list) or any(not isinstance(value, str) or not value for value in raw_skills):
        temporary.cleanup()
        raise ValueError(f"Bundled Agent skills must be a string list: {item.slug}")
    for identity in raw_skills:
        dependency = _resolve_reference(
            identity,
            expected_type="skill",
            by_id=by_id,
            by_identity=by_identity,
        )
        if not _allows_dependency(item, dependency):
            temporary.cleanup()
            raise ValueError(f"Bundled visibility closure rejects {item.slug} -> {dependency.slug}")
        dependencies.append(dependency.id)
    raw["name"] = item.slug
    if raw_skills:
        raw["skills"] = dependencies
    config_path.write_text(
        yaml.safe_dump(raw, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return temporary, target_root, dependencies


def _prepare_workflow(
    item: BundledResource,
    source: Path,
    *,
    by_id: dict[str, BundledResource],
    by_identity: dict[tuple[str, str], BundledResource],
) -> tuple[dict, list[str]]:
    workflow = parse_workflow_v2_file(source)
    dependencies: list[str] = []
    for node in workflow.nodes:
        if node.type != "action" or node.action is None or node.action.kind != "agent":
            continue
        dependency = _resolve_reference(
            node.action.name,
            expected_type="agent",
            by_id=by_id,
            by_identity=by_identity,
        )
        if not _allows_dependency(item, dependency):
            raise ValueError(f"Bundled visibility closure rejects {item.slug} -> {dependency.slug}")
        node.action.name = dependency.id
        dependencies.append(dependency.id)
    return workflow.model_dump(mode="json", by_alias=True), dependencies


def _assert_acyclic(edges: dict[str, list[str]]) -> None:
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(resource_id: str) -> None:
        if resource_id in visiting:
            raise ValueError("Bundled resource dependency cycle detected")
        if resource_id in visited:
            return
        visiting.add(resource_id)
        for target_id in edges.get(resource_id, []):
            visit(target_id)
        visiting.remove(resource_id)
        visited.add(resource_id)

    for resource_id in edges:
        visit(resource_id)


class ResourceImporter:
    """Import resource packages through one committed catalog transaction.

    T1 landed the agent publish path; T2 added the skill publish path; T3
    added the read-only Skill package preview and the skill draft-mode import
    (the #120 confirm leg); T4 folds in the bundled seed manifest, which
    keeps the catalog's batched single-transaction seeding semantics. The
    ``kind``/``mode`` dispatch is the extension point later tickets widen
    without changing the intake, extraction, or audit contracts.
    """

    def __init__(
        self,
        storage: ResourceStorage,
        *,
        # The session factory is optional so the read-only Skill preview can be
        # constructed without a persistence factory (preview writes nothing).
        # Every persistence path (import_package / seed_manifest) requires it;
        # the gateway routes resolve a real factory and 503 before constructing
        # an importer for those paths, so None only ever reaches preview.
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        audit: AuditSink | None = None,
    ) -> None:
        self.storage = storage
        self.session_factory = session_factory
        self.audit = audit

    def _require_session_factory(self) -> async_sessionmaker[AsyncSession]:
        if self.session_factory is None:
            raise RuntimeError("Resource persistence is unavailable")
        return self.session_factory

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
        if kind == "skill" and mode == "draft":
            return await self._import_skill_draft(actor, upload, origin=origin, expected_package_hash=expected_package_hash)
        raise ValueError(f"Unsupported import kind/mode combination: {kind}/{mode}")

    async def preview_package(
        self,
        actor: ResourceActor,
        upload: Any,
        *,
        origin: str,
    ) -> dict[str, Any]:
        """Read-only Skill package preview (#120): project the confirmed-import shape.

        The preview covers body, scripts, references, per-file and package
        hashes, and the private destination — while persisting nothing: no
        resource, draft, or version row is created and no content is stored,
        so an unconfirmed package never uploads into the catalog. The intake
        is the same bounded drain the import paths ride, under the origin's
        cap and with the Skill package's historical overflow wording.
        """
        package_path = await self._drain_bounded_skill_package_upload(upload, origin=origin)
        try:
            with TemporaryDirectory(prefix="ideer-skill-preview-") as extracted:
                source = Path(extracted) / "package"
                await asyncio.to_thread(skill_package.materialize, origin, package_path, source, self.storage)
                preview = await asyncio.to_thread(skill_package.build_preview, source, origin=origin, storage=self.storage)
            preview["destination"] = {
                "resource_type": "skill",
                "visibility": "private",
                "owner_id": str(actor.user_id),
            }
            return preview
        finally:
            package_path.unlink(missing_ok=True)

    async def seed_manifest(
        self,
        *,
        manifest_path: str | Path,
        source_root: str | Path,
        owner_id: str,
        conflict_policy: str = "keep",
    ) -> BundledSeedReport:
        """Publish one immutable canonical version for every manifest entry.

        Bundled seeding keeps its batched catalog semantics: every source is
        prepared and the dependency graph is acyclicity-checked before any
        row is written, then all resources, versions, and dependency edges
        land in one session with one commit — stable manifest UUIDs written
        directly into the catalog, deliberately not per-entry Service or
        Publisher calls.

        conflict_policy controls what happens when a bundled resource was
        modified after install (its latest version is no longer the bundled
        original): "keep" skips the bundled update, "override" publishes the
        bundled content as a new version.

        Failure handling follows the shared rule: a deterministic pre-commit
        rejection rolls the transaction back and discards the version
        directories this run published — directories reused from an earlier
        run with a matching hash survive, so a retry recovers cleanly. An
        uncertain commit keeps the directories for reconciliation (#167).
        """
        if conflict_policy not in {"keep", "override"}:
            raise ValueError(f"Invalid bundled conflict policy: {conflict_policy}")

        manifest = load_bundled_manifest(manifest_path)
        root = Path(source_root).resolve()
        by_id = {item.id: item for item in manifest.resources}
        by_identity = {(item.type, item.slug): item for item in manifest.resources}
        prepared: dict[str, tuple[str, object, list[str], object | None]] = {}
        for item in manifest.resources:
            source = root.joinpath(*PurePosixPath(item.source).parts).resolve()
            if not source.is_relative_to(root) or not source.exists():
                raise ValueError(f"Bundled resource source is missing: {item.source}")
            if item.type == "workflow":
                content, dependencies = _prepare_workflow(
                    item,
                    source,
                    by_id=by_id,
                    by_identity=by_identity,
                )
                prepared[item.id] = (
                    canonical_json_hash(content),
                    content,
                    dependencies,
                    None,
                )
                continue
            cleanup: object | None = None
            definition_source = source
            dependencies: list[str] = []
            if item.type == "agent":
                cleanup, definition_source, dependencies = _prepare_agent(
                    item,
                    source,
                    by_id=by_id,
                    by_identity=by_identity,
                )
            try:
                inspected = self.storage.inspect_directory(item.type, definition_source)
                prepared[item.id] = (
                    inspected.content_hash,
                    definition_source,
                    dependencies,
                    cleanup,
                )
            except BaseException:
                if cleanup is not None:
                    cleanup.cleanup()
                raise
        _assert_acyclic({resource_id: value[2] for resource_id, value in prepared.items()})

        created = updated = unchanged = skipped = 0
        skipped_ids: set[str] = set()
        published_new: list[PublishedResource] = []
        committing = False
        try:
            factory = self._require_session_factory()
            async with factory() as session:
                try:
                    for item in manifest.resources:
                        content_hash, content_or_source, _dependencies, _cleanup = prepared[item.id]
                        resource = await session.get(Resource, item.id)
                        if resource is None:
                            collision = await session.scalar(
                                select(Resource.id).where(
                                    Resource.type == item.type,
                                    Resource.owner_id == owner_id,
                                    Resource.slug == item.slug,
                                )
                            )
                            if collision is not None:
                                raise StorageConflict(f"Bundled identity {item.type}/{item.slug} conflicts with {collision}")
                            directory = "workflows" if item.type == "workflow" else f"{item.type}s"
                            resource = Resource(
                                id=item.id,
                                type=item.type,
                                slug=item.slug,
                                display_name=item.display_name,
                                owner_id=owner_id,
                                visibility=item.visibility,
                                lifecycle_status="active",
                                latest_version=0,
                                draft_revision=0,
                                storage_kind="database" if item.type == "workflow" else "filesystem",
                                storage_key=f"{directory}/{item.id}",
                                provenance=ResourceProvenance.BUNDLED.value,
                                system_owned=item.system_owned,
                                authz_revision=1,
                            )
                            session.add(resource)
                            await session.flush()
                            created += 1
                        elif resource.type != item.type or resource.slug != item.slug or resource.provenance != ResourceProvenance.BUNDLED.value:
                            raise StorageConflict(f"Bundled UUID {item.id} is occupied by incompatible resource")
                        if resource.system_owned != item.system_owned:
                            resource.system_owned = item.system_owned
                        if resource.display_name != item.display_name:
                            resource.display_name = item.display_name
                        latest = None
                        if resource.latest_version:
                            latest = await session.scalar(
                                select(ResourceVersion).where(
                                    ResourceVersion.resource_id == item.id,
                                    ResourceVersion.version == resource.latest_version,
                                )
                            )
                        if latest is not None and latest.content_hash == content_hash:
                            unchanged += 1
                            continue
                        if latest is not None and conflict_policy == "keep" and ((latest.scan_result or {}).get("status") != "trusted_bundled_manifest"):
                            skipped += 1
                            skipped_ids.add(item.id)
                            continue
                        version_number = resource.latest_version + 1
                        if item.type == "workflow":
                            storage_key = f"workflows/{item.id}/versions/{version_number}"
                            version_content = content_or_source
                        else:
                            expected_path = self.storage.resources_root / f"{item.type}s" / item.id / "versions" / str(version_number)
                            if expected_path.exists():
                                inspected = self.storage.inspect_directory(item.type, expected_path)
                                if inspected.content_hash != content_hash:
                                    raise StorageConflict(f"Bundled version path conflict: {item.id}@{version_number}")
                                storage_key = expected_path.relative_to(self.storage.resources_root).as_posix()
                            else:
                                staged = self.storage.stage_directory(
                                    item.type,
                                    item.id,
                                    content_or_source,
                                )
                                published = self.storage.publish_staged(
                                    staged,
                                    version=version_number,
                                )
                                published_new.append(published)
                                storage_key = published.storage_key
                            version_content = None
                        session.add(
                            ResourceVersion(
                                id=str(uuid.uuid4()),
                                resource_id=item.id,
                                version=version_number,
                                content_hash=content_hash,
                                storage_key=storage_key,
                                scan_result={
                                    "status": "trusted_bundled_manifest",
                                    "manifest_schema": manifest.schema_version,
                                },
                                content=version_content,
                                created_by=owner_id,
                            )
                        )
                        resource.latest_version = version_number
                        if version_number > 1:
                            updated += 1

                    resource_ids = [resource_id for resource_id in prepared if resource_id not in skipped_ids]
                    await session.execute(delete(ResourceDependency).where(ResourceDependency.source_resource_id.in_(resource_ids)))
                    for source_id, (_hash, _content, target_ids, _cleanup) in prepared.items():
                        if source_id in skipped_ids:
                            continue
                        for target_id in dict.fromkeys(target_ids):
                            session.add(
                                ResourceDependency(
                                    id=str(uuid.uuid4()),
                                    source_resource_id=source_id,
                                    target_resource_id=target_id,
                                )
                            )
                    committing = True
                    await session.commit()
                except BaseException:
                    await session.rollback()
                    if not committing:
                        # Deterministic pre-commit rejection: the rolled-back
                        # transaction left these version directories
                        # unreferenced, and they would block the retry's
                        # publish_staged at the same version number (#167).
                        # Reused directories were not published this run and
                        # survive for retry recovery; an uncertain commit
                        # keeps everything (the row may exist there).
                        for published in published_new:
                            try:
                                self.storage.discard_published_version(
                                    published.resource_type,
                                    published.resource_id,
                                    version=published.version,
                                )
                            except (OSError, StorageError):
                                logger.warning(
                                    "Failed to discard unreferenced bundled version %s",
                                    published.storage_key,
                                    exc_info=True,
                                )
                    raise
        finally:
            for _hash, _content, _dependencies, cleanup in prepared.values():
                if cleanup is not None:
                    cleanup.cleanup()
        return BundledSeedReport(created=created, updated=updated, unchanged=unchanged, skipped=skipped)

    async def _drain_bounded_upload(
        self,
        upload: Any,
        *,
        limit: int | None = None,
        suffix: str = ".zip",
        limit_message: str | None = None,
    ) -> Path:
        """Stream a chunked upload to a temporary file under the size limit.

        The returned path belongs to the caller, which must unlink it. On any
        failure the partial file is removed before the exception propagates.
        The defaults bound the upload at the storage's compressed-archive
        limit; the Skill package preview/confirm flows pass their own limit,
        suffix, and overflow wording through the same seam.
        """
        if limit is None:
            limit = self.storage.limits.max_archive_bytes
        overflow_message = "Archive exceeds compressed size limit" if limit_message is None else limit_message
        with NamedTemporaryFile(suffix=suffix, delete=False) as temporary:
            archive_path = Path(temporary.name)
        compressed_size = 0
        try:
            with archive_path.open("wb") as destination:
                while chunk := await upload.read(1024 * 1024):
                    compressed_size += len(chunk)
                    if compressed_size > limit:
                        raise StorageValidationError(overflow_message)
                    destination.write(chunk)
        except BaseException:
            archive_path.unlink(missing_ok=True)
            raise
        return archive_path

    async def _drain_bounded_skill_package_upload(self, upload: Any, *, origin: str) -> Path:
        """Drain one Skill package upload into a temporary file under the origin's cap.

        The origin vocabulary, the per-origin limit and suffix, and the
        overflow wording are the ones the Skill package preview/confirm flow
        has always carried; this is the same bounded-intake seam the publish
        paths use. The returned path belongs to the caller.
        """
        if origin not in skill_package.SKILL_PACKAGE_ORIGINS:
            raise StorageValidationError(f"Unsupported Skill package origin: {origin}")
        limit = self.storage.limits.max_file_bytes if origin == "markdown" else self.storage.limits.max_archive_bytes
        suffix = ".md" if origin == "markdown" else ".zip"
        return await self._drain_bounded_upload(upload, limit=limit, suffix=suffix, limit_message="Skill package exceeds size limit")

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
                factory = self._require_session_factory()
                async with factory() as session:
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

    async def _import_skill_draft(
        self,
        actor: ResourceActor,
        upload: Any,
        *,
        origin: str | None,
        expected_package_hash: str | None,
    ) -> ImportReceipt:
        """Import a Skill package as the actor's private draft (the #120 confirm leg).

        The package is re-validated and bound to the confirmed preview through
        the package hash, then lands as a stored draft in one committed
        transaction — no version is published here: publication rides the
        existing draft/publish flow, and the local package never becomes an
        executable channel. A rejected transaction rolls back its rows and
        discards the staged/stored artifacts it created (the stored cleanup
        is revision-agnostic); an uncertain commit keeps the directories
        because the row may exist there (the #167 rule shared with the
        publish primitive).
        """
        if origin is None or expected_package_hash is None:
            raise ValueError("Skill draft import requires origin and expected_package_hash")
        package_path = await self._drain_bounded_skill_package_upload(upload, origin=origin)
        try:
            with TemporaryDirectory(prefix="ideer-skill-confirm-") as extracted:
                source = Path(extracted) / "package"
                await asyncio.to_thread(skill_package.materialize, origin, package_path, source, self.storage)
                preview = await asyncio.to_thread(skill_package.build_preview, source, origin=origin, storage=self.storage)
                if preview["package_hash"] != expected_package_hash:
                    raise StorageValidationError("Skill package does not match the confirmed preview hash")
                factory = self._require_session_factory()
                async with factory() as session:
                    service = ResourceService(session, actor)
                    publisher = ResourcePublisher(service, self.storage)
                    imported = await publisher.import_draft_filesystem(
                        resource_type="skill",
                        slug=preview["name"],
                        display_name=preview["name"],
                        source_dir=source,
                    )
                    # The audit event mirrors the pre-importer router: one
                    # event, after the draft committed, inside the request's
                    # session scope.
                    if self.audit is not None:
                        await self.audit(
                            str(actor.user_id),
                            "skill_import_confirmed",
                            "skill",
                            imported.resource.id,
                            {
                                "origin": origin,
                                "revision": imported.draft.revision,
                                "content_hash": imported.draft.content_hash,
                            },
                        )
                    return ImportReceipt(resource=imported.resource, draft=imported.draft)
        finally:
            package_path.unlink(missing_ok=True)

    async def _import_skill_archive(self, actor: ResourceActor, upload: Any) -> ImportReceipt:
        """Import a Skill archive and publish it as its first version.

        Front-matter validation rides the enterprise ``_validate_skill_frontmatter``
        shared with the preview/confirm legs (ticket 42): the three import
        entry points refuse the same packages with the same field-level
        messages. The product decision accepted the tightening — packages the
        harness parser once accepted (unexpected front-matter keys,
        non-hyphen-case names, scalar ``allowed-tools``) are now refused here
        too. Publication rides the same single-commit import primitive as the
        agent path, so the duplicate-slug 409 and failure-cleanup rules are
        shared.
        """
        archive_path = await self._drain_bounded_upload(upload, suffix=".skill")
        try:
            with TemporaryDirectory(prefix="ideer-skill-import-") as extracted:
                source = Path(extracted)
                await asyncio.to_thread(_extract_import_archive, archive_path, source, self.storage)
                valid, message, name = await asyncio.to_thread(_validate_skill_frontmatter, source)
                if not valid:
                    raise StorageValidationError(f"Skill archive rejected: {message}")
                assert name is not None  # A valid front-matter always carries its name.
                factory = self._require_session_factory()
                async with factory() as session:
                    service = ResourceService(session, actor)
                    publisher = ResourcePublisher(service, self.storage)
                    publication = await publisher.publish_import_filesystem(
                        resource_type="skill",
                        slug=name,
                        display_name=name,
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
