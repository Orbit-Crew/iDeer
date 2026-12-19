"""Transaction boundary for filesystem-backed resource drafts and versions."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import yaml
from sqlalchemy.exc import IntegrityError

from app.agentplatform.resource_models import Resource, ResourceDraft, ResourceVersion
from app.agentplatform.resources.content_hash import canonical_json_hash
from app.agentplatform.resources.publish_policy import SkillPublishPolicy
from app.agentplatform.resources.runtime import load_validated_agent_definition
from app.agentplatform.resources.service import ResourceConflict, ResourceService
from app.agentplatform.resources.storage import (
    DraftResource,
    PublishedResource,
    ResourceStorage,
    StagedResource,
    StorageError,
    StorageValidationError,
)
from app.agentplatform.workflows.v2.parser import parse_workflow_v2

logger = logging.getLogger(__name__)


def _is_slug_constraint_violation(exc: IntegrityError) -> bool:
    """True when the unique (type, owner, slug) constraint is what fired.

    Backends report the constraint differently (the named constraint vs the
    column list in the SQLite message), so both forms are recognized; any
    other integrity failure stays opaque instead of masquerading as a slug
    conflict.
    """
    message = str(exc)
    return "uq_resources_type_owner_slug" in message or "resources.type, resources.owner_id, resources.slug" in message


def write_agent_draft_source(
    source: Path,
    *,
    slug: str,
    config: dict,
    soul: str,
) -> None:
    """Materialize an agent draft directory from a config mapping and SOUL."""
    definition = {key: value for key, value in config.items() if key not in {"name", "owner_id", "department_id", "visibility"}}
    definition["name"] = slug
    (source / "config.yaml").write_text(
        yaml.safe_dump(definition, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    (source / "SOUL.md").write_text(soul, encoding="utf-8")


@dataclass(frozen=True)
class ImportedPublication:
    """Outcome of a filesystem import: the created resource and its first version."""

    resource: Resource
    version: ResourceVersion


@dataclass(frozen=True)
class ImportedDraft:
    """Outcome of a draft-mode filesystem import: the created resource and its first draft."""

    resource: Resource
    draft: ResourceDraft


class ResourcePublisher:
    """Order filesystem publication before committing its database pointer."""

    def __init__(self, service: ResourceService, storage: ResourceStorage) -> None:
        self.service = service
        self.storage = storage
        self.skill_publish_policy = SkillPublishPolicy()

    def _assert_publishable(self, resource: Resource, scan_result: dict) -> None:
        if resource.type == "skill":
            self.skill_publish_policy.assert_publishable(scan_result)

    async def save_filesystem_draft(
        self,
        resource_id: str,
        *,
        source_dir: str | Path,
        expected_revision: int,
    ) -> ResourceDraft:
        resource = await self.service.get_visible(resource_id)
        self.service.assert_modify(resource)
        previous = await self.service.session.get(ResourceDraft, resource.id)
        previous_revision = previous.revision if previous is not None else None
        staged = self.storage.stage_directory(resource.type, resource.id, source_dir)
        stored = self.storage.store_draft(staged, revision=expected_revision + 1)
        try:
            draft = await self.service.save_draft(
                resource.id,
                expected_revision=expected_revision,
                content_hash=stored.content_hash,
                storage_key=stored.storage_key,
            )
            await self.service.session.commit()
        except BaseException:
            await self.service.session.rollback()
            raise
        if previous_revision is not None and previous_revision != draft.revision:
            try:
                self.storage.discard_draft(resource.type, resource.id, revision=previous_revision)
            except (OSError, StorageError):
                logger.warning("Failed to remove replaced resource draft %s@%s", resource.id, previous_revision, exc_info=True)
        return draft

    async def save_archive_draft(
        self,
        resource_id: str,
        *,
        archive_path: str | Path,
        expected_revision: int,
    ) -> ResourceDraft:
        resource = await self.service.get_visible(resource_id)
        self.service.assert_modify(resource)
        staged = self.storage.stage_archive(resource.type, resource.id, archive_path)
        stored = self.storage.store_draft(staged, revision=expected_revision + 1)
        try:
            draft = await self.service.save_draft(
                resource.id,
                expected_revision=expected_revision,
                content_hash=stored.content_hash,
                storage_key=stored.storage_key,
            )
            await self.service.session.commit()
        except BaseException:
            await self.service.session.rollback()
            raise
        return draft

    async def fork(
        self,
        source_resource_id: str,
        *,
        slug: str,
        display_name: str,
    ) -> Resource:
        source = await self.service.resolve_for_use(source_resource_id)
        source_version = await self.service.get_published_content(source.id)
        target_resource_id = str(uuid.uuid4())
        if source.storage_kind == "filesystem":
            copied = self.storage.copy_published_version(
                source.type,
                source.id,
                source_version.version,
                target_resource_id,
                1,
            )
            storage_key = copied.storage_key
        else:
            storage_key = f"workflows/{target_resource_id}/versions/1"
        try:
            resource = await self.service.fork(
                source.id,
                slug=slug,
                display_name=display_name,
                copied_storage_key=storage_key,
                target_resource_id=target_resource_id,
            )
            await self.service.session.commit()
        except BaseException:
            await self.service.session.rollback()
            raise
        return resource

    async def publish_filesystem(
        self,
        resource_id: str,
        *,
        expected_draft_revision: int,
        scan_result: dict,
    ) -> ResourceVersion:
        resource = await self.service.get_visible(resource_id)
        self.service.assert_modify(resource)
        self._assert_publishable(resource, scan_result)
        draft = await self.service.session.get(ResourceDraft, resource.id)
        if draft is None or draft.revision != expected_draft_revision:
            raise ResourceConflict("Draft revision changed before filesystem publication")
        # Dependency conflicts are deterministic rejections and must surface
        # before any version directory is published: a conflict raised after
        # publish_staged blocks the retry unless the best-effort discard
        # below happens to succeed (#167). service.publish re-checks inside
        # the transaction; this early call only decides whether storage may
        # be touched at all.
        await self.service.assert_required_dependencies_ready(resource)

        staged = self.storage.stage_draft(resource.type, resource.id, revision=draft.revision)
        if staged.content_hash != draft.content_hash:
            self.storage.discard_staged(staged)
            raise StorageValidationError("Resource draft hash does not match the catalog")
        if resource.type == "agent":
            try:
                load_validated_agent_definition(staged.path, fallback_name=resource.slug)
            except BaseException:
                self.storage.discard_staged(staged)
                raise
        published = self.storage.publish_staged(staged, version=resource.latest_version + 1)
        draft.storage_key = published.storage_key
        draft.content_hash = published.content_hash
        try:
            version = await self.service.publish(
                resource.id,
                expected_draft_revision=expected_draft_revision,
                scan_result=scan_result,
            )
        except BaseException:
            # Any rejected catalog transaction — dependency conflicts and
            # every other in-transaction failure — rolls back its rows, so
            # the just-published directory is unreferenced and would block
            # the next publish_staged at the same version number (#167).
            # Commit failures below keep the directory: the row may exist
            # there and deleting it could destroy a published version; a
            # leftover orphan surfaces as a storage conflict or a
            # reconciliation gap instead.
            await self.service.session.rollback()
            try:
                self.storage.discard_published_version(published.resource_type, published.resource_id, version=published.version)
            except (OSError, StorageError):
                logger.warning("Failed to discard unreferenced version %s", published.storage_key, exc_info=True)
            raise
        try:
            await self.service.session.commit()
        except BaseException:
            await self.service.session.rollback()
            raise
        try:
            self.storage.discard_draft(resource.type, resource.id, revision=expected_draft_revision)
        except (OSError, StorageError):
            logger.warning("Failed to remove published resource draft %s@%s", resource.id, expected_draft_revision, exc_info=True)
        return version

    async def publish_import_filesystem(
        self,
        *,
        resource_type: str,
        slug: str,
        display_name: str,
        source_dir: str | Path,
        dependency_ids: Sequence[str] = (),
        scan_result: dict,
    ) -> ImportedPublication:
        """Create a resource and publish its first version in one transaction.

        This is the import primitive: the catalog rows for the resource, its
        dependency edges, and its first version are created and committed
        together, and every storage artifact is accounted for before the
        commit becomes observable. A rejected transaction rolls back its rows
        and discards the staged, stored-draft, and published artifacts it
        created; a failed commit keeps the directories because the row may
        exist there (the #167 uncertainty rule shared with publish_filesystem).
        """
        resource: Resource | None = None
        staged: StagedResource | None = None
        stored: DraftResource | None = None
        published: PublishedResource | None = None
        version: ResourceVersion | None = None
        committing = False
        try:
            resource = await self.service.create_resource(
                resource_type=resource_type,
                slug=slug,
                display_name=display_name,
                storage_kind="filesystem",
            )
            self._assert_publishable(resource, scan_result)
            await self.service.replace_dependencies(resource.id, list(dependency_ids))
            # Deterministic dependency rejections must surface before any
            # version directory is published (#167); service.publish
            # re-checks inside the transaction.
            await self.service.assert_required_dependencies_ready(resource)
            staged = self.storage.stage_directory(resource.type, resource.id, source_dir)
            stored = self.storage.store_draft(staged, revision=1)
            staged = None  # the staged directory was consumed by store_draft
            draft = await self.service.save_draft(
                resource.id,
                expected_revision=0,
                content_hash=stored.content_hash,
                storage_key=stored.storage_key,
            )
            staged = self.storage.stage_draft(resource.type, resource.id, revision=draft.revision)
            if staged.content_hash != draft.content_hash:
                self.storage.discard_staged(staged)
                staged = None
                raise StorageValidationError("Resource draft hash does not match the catalog")
            if resource.type == "agent":
                try:
                    load_validated_agent_definition(staged.path, fallback_name=resource.slug)
                except BaseException:
                    self.storage.discard_staged(staged)
                    staged = None
                    raise
            published = self.storage.publish_staged(staged, version=resource.latest_version + 1)
            staged = None
            draft.storage_key = published.storage_key
            draft.content_hash = published.content_hash
            version = await self.service.publish(
                resource.id,
                expected_draft_revision=draft.revision,
                scan_result=scan_result,
            )
            committing = True
            await self.service.session.commit()
        except BaseException as exc:
            await self.service.session.rollback()
            if isinstance(exc, IntegrityError):
                # The unique slug constraint is the deterministic duplicate
                # rejection; every other integrity failure stays opaque.
                self._discard_import_artifacts(staged, stored, published)
                if _is_slug_constraint_violation(exc):
                    raise ResourceConflict(f"A {resource_type} with slug '{slug}' already exists for this owner") from exc
                raise
            if not committing:
                # The transaction is gone; anything it left on disk is
                # unreferenced and would block the next attempt (#167).
                self._discard_import_artifacts(staged, stored, published)
            raise
        # The catalog row for the draft is gone after publication; the draft
        # directory must not outlive it.
        if stored is not None:
            self.discard_stored_draft(stored)
        return ImportedPublication(resource=resource, version=version)

    def discard_stored_draft(self, stored: DraftResource) -> None:
        """Best-effort removal of a stored draft directory, whatever revision it holds.

        The revision comes from the stored artifact itself, so callers that
        created the draft at a non-obvious revision (imports, draft-mode
        flows) still clean up correctly.
        """
        try:
            self.storage.discard_draft(stored.resource_type, stored.resource_id, revision=stored.revision)
        except (OSError, StorageError):
            logger.warning("Failed to remove stored resource draft %s@%s", stored.resource_id, stored.revision, exc_info=True)

    async def import_draft_filesystem(
        self,
        *,
        resource_type: str,
        slug: str,
        display_name: str,
        source_dir: str | Path,
    ) -> ImportedDraft:
        """Create a resource and land its first stored draft in one transaction.

        The draft-mode counterpart of :meth:`publish_import_filesystem`: the
        stored draft directory is the committed content and stays on disk
        because the draft row references it — publication later rides the
        existing draft/publish flow. A rejected transaction rolls back its
        rows and discards the staged and stored artifacts it created (the
        stored cleanup derives the revision from the stored artifact, never
        from a caller guess); a failed commit keeps the directories because
        the row may exist there (the #167 uncertainty rule shared with the
        publish primitive).
        """
        resource: Resource | None = None
        staged: StagedResource | None = None
        stored: DraftResource | None = None
        committing = False
        try:
            resource = await self.service.create_resource(
                resource_type=resource_type,
                slug=slug,
                display_name=display_name,
                storage_kind="filesystem",
            )
            staged = self.storage.stage_directory(resource.type, resource.id, source_dir)
            stored = self.storage.store_draft(staged, revision=1)
            staged = None  # the staged directory was consumed by store_draft
            draft = await self.service.save_draft(
                resource.id,
                expected_revision=0,
                content_hash=stored.content_hash,
                storage_key=stored.storage_key,
            )
            committing = True
            await self.service.session.commit()
        except BaseException as exc:
            await self.service.session.rollback()
            if isinstance(exc, IntegrityError):
                # The unique slug constraint is the deterministic duplicate
                # rejection; every other integrity failure stays opaque.
                self._discard_import_artifacts(staged, stored, None)
                if _is_slug_constraint_violation(exc):
                    raise ResourceConflict(f"A {resource_type} with slug '{slug}' already exists for this owner") from exc
                raise
            if not committing:
                # The transaction is gone; anything it left on disk is
                # unreferenced and would block the next attempt (#167).
                self._discard_import_artifacts(staged, stored, None)
            raise
        return ImportedDraft(resource=resource, draft=draft)

    def _discard_import_artifacts(
        self,
        staged: StagedResource | None,
        stored: DraftResource | None,
        published: PublishedResource | None,
    ) -> None:
        """Best-effort cleanup of every storage artifact a failed import created."""
        if staged is not None:
            try:
                self.storage.discard_staged(staged)
            except (OSError, StorageError):
                logger.warning("Failed to discard staged import artifact %s", staged.path, exc_info=True)
        if stored is not None:
            # The generic T1 primitive is the single stored-draft cleanup:
            # it derives the revision from the stored artifact itself.
            self.discard_stored_draft(stored)
        if published is not None:
            try:
                self.storage.discard_published_version(published.resource_type, published.resource_id, version=published.version)
            except (OSError, StorageError):
                logger.warning("Failed to discard published version %s", published.storage_key, exc_info=True)

    @staticmethod
    def _database_hash(content: dict) -> str:
        return canonical_json_hash(content)

    @staticmethod
    def _assert_knowledge_content_safe(content: dict) -> None:
        def forbidden_key(key: object) -> bool:
            normalized = re.sub(r"[^a-z0-9]", "", str(key).lower())
            return "dataset" in normalized or "apikey" in normalized or "credential" in normalized or "password" in normalized or "secret" in normalized or normalized.endswith("token")

        def walk(value: object) -> bool:
            if isinstance(value, dict):
                if any(forbidden_key(key) for key in value):
                    return False
                return all(walk(item) for item in value.values())
            if isinstance(value, list):
                return all(walk(item) for item in value)
            return True

        if not walk(content):
            raise ValueError("KnowledgeBase content cannot contain provider credentials or dataset IDs")

    async def save_database_draft(
        self,
        resource_id: str,
        *,
        content: dict,
        expected_revision: int,
    ) -> ResourceDraft:
        resource = await self.service.get_visible(resource_id)
        self.service.assert_modify(resource)
        if resource.type not in {"workflow", "knowledge_base"} or resource.storage_kind != "database":
            raise ResourceConflict("Only database-backed Workflow and KnowledgeBase resources accept database drafts")
        if resource.type == "knowledge_base":
            self._assert_knowledge_content_safe(content)
        revision = expected_revision + 1
        try:
            draft = await self.service.save_draft(
                resource.id,
                expected_revision=expected_revision,
                content_hash=self._database_hash(content),
                storage_key=f"{resource.type}s/{resource.id}/draft/{revision}",
                content=content,
            )
            await self.service.session.commit()
        except BaseException:
            await self.service.session.rollback()
            raise
        return draft

    async def publish_database(
        self,
        resource_id: str,
        *,
        expected_draft_revision: int,
        scan_result: dict,
    ) -> ResourceVersion:
        resource = await self.service.get_visible(resource_id)
        self.service.assert_modify(resource)
        self._assert_publishable(resource, scan_result)
        if resource.type not in {"workflow", "knowledge_base"} or resource.storage_kind != "database":
            raise ResourceConflict("Only database-backed Workflow and KnowledgeBase resources accept database publication")
        draft = await self.service.session.get(ResourceDraft, resource.id)
        if draft is None or draft.revision != expected_draft_revision or draft.content is None:
            raise ResourceConflict("Database resource draft revision changed before publication")
        if self._database_hash(draft.content) != draft.content_hash:
            raise ResourceConflict("Database resource draft hash does not match its content")
        if resource.type == "workflow":
            parse_workflow_v2(yaml.safe_dump(draft.content, sort_keys=False, allow_unicode=True))
        else:
            self._assert_knowledge_content_safe(draft.content)
        draft.storage_key = f"{resource.type}s/{resource.id}/versions/{resource.latest_version + 1}"
        try:
            version = await self.service.publish(
                resource.id,
                expected_draft_revision=expected_draft_revision,
                scan_result=scan_result,
            )
            await self.service.session.commit()
        except BaseException:
            await self.service.session.rollback()
            raise
        return version

    async def rollback_filesystem(self, resource_id: str, *, source_version: int) -> ResourceVersion:
        resource = await self.service.get_visible(resource_id)
        self.service.assert_modify(resource)
        if resource.type == "workflow" or resource.storage_kind != "filesystem":
            raise ResourceConflict("Only filesystem-backed Skill and Agent resources use filesystem rollback")
        source = await self.service.get_published_content(resource.id, version=source_version)
        copied = self.storage.copy_published_version(
            resource.type,
            resource.id,
            source.version,
            resource.id,
            resource.latest_version + 1,
        )
        try:
            version = await self.service.rollback(
                resource.id,
                source_version=source.version,
                copied_storage_key=copied.storage_key,
            )
            await self.service.session.commit()
        except BaseException:
            await self.service.session.rollback()
            raise
        return version

    async def rollback_database(self, resource_id: str, *, source_version: int) -> ResourceVersion:
        resource = await self.service.get_visible(resource_id)
        self.service.assert_modify(resource)
        if resource.type != "workflow" or resource.storage_kind != "database":
            raise ResourceConflict("Only database-backed Workflow resources use database rollback")
        storage_key = f"workflows/{resource.id}/versions/{resource.latest_version + 1}"
        try:
            version = await self.service.rollback(
                resource.id,
                source_version=source_version,
                copied_storage_key=storage_key,
            )
            await self.service.session.commit()
        except BaseException:
            await self.service.session.rollback()
            raise
        return version
