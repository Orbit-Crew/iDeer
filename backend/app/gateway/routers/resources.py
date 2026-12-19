"""UUID-first facade for canonical Skill, Agent, Workflow, and KnowledgeBase resources."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import uuid
import zipfile
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Annotated, Any

import yaml
from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from starlette.background import BackgroundTask

from app.agentplatform.code_evidence import CodeEvidencePackageError, PackageManifest, accept_package
from app.agentplatform.fault_zeroing.intake import INTERRUPT_TYPE, assess_evidence_intake
from app.agentplatform.fault_zeroing.kernel import (
    ConfirmationStaleError,
    EvidenceIntakeRejected,
    FaultZeroingKernel,
)
from app.agentplatform.knowledge import models as knowledge_models  # noqa: F401 - register knowledge tables
from app.agentplatform.knowledge.facade import KnowledgeFacade
from app.agentplatform.rbac_models import UserModel, UserRole
from app.agentplatform.resource_models import Resource, ResourceFavorite, ResourceNotification, ResourceVersion, RunResourceSnapshot
from app.agentplatform.resource_runtime import (
    ResourcePublisher,
    ResourceStorage,
    StorageValidationError,
    build_retention_report,
    load_validated_agent_definition,
    write_agent_draft_source,
)
from app.agentplatform.resource_service import (
    ResourceActor,
    ResourceConflict,
    ResourceNotFound,
    ResourcePermissionDenied,
    ResourceService,
)
from app.agentplatform.resources import skill_environment, skill_package, skill_script_execution
from app.agentplatform.resources.actors import actor_from_user
from app.agentplatform.resources.canonical_sandbox import canonical_sandbox_scope
from app.agentplatform.resources.skill_validation import _validate_skill_frontmatter
from app.agentplatform.resources.storage import StorageError
from app.agentplatform.workflow_runtime import (
    WorkflowConcurrencyExceeded,
    WorkflowV2Store,
    collect_artifacts,
    make_host_resolver,
    parse_workflow_v2,
    render_roots,
    workflow_record_path,
)
from app.gateway.audit import record_audit
from app.gateway.authz import get_current_rbac_user
from app.gateway.knowledge_seam import knowledge_facade, translate_resource_errors
from app.gateway.knowledge_seam import persistence_factory as _factory
from app.gateway.skill_script import SkillScriptAuthorizationRepository, script_sha256
from deerflow.config.app_config import get_app_config
from deerflow.config.paths import get_paths
from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow
from deerflow.uploads.manager import claim_unique_filename, normalize_filename, open_upload_file_no_symlink

router = APIRouter(prefix="/api/resources", tags=["resources"])

_skill_description_cache: dict[str, str | None] = {}


def _skill_description(
    resource: Resource,
    storage: ResourceStorage,
) -> str | None:
    """Stable display summary from published Expert or Skill source.

    Prefers the ``description_zh`` metadata field (kept in the source file
    alongside the English ``description`` used by agents) and falls back to
    ``description``. Cached per published version.
    """
    if resource.type not in {"skill", "agent"} or resource.latest_version is None:
        return None
    key = f"{resource.id}:{resource.latest_version}"
    if key in _skill_description_cache:
        return _skill_description_cache[key]
    directory = "skills" if resource.type == "skill" else "agents"
    filename = "SKILL.md" if resource.type == "skill" else "config.yaml"
    source = storage.resources_root / f"{directory}/{resource.id}/versions/{resource.latest_version}/{filename}"
    if not source.is_file():
        _skill_description_cache[key] = None
        return None
    source_text = source.read_text(encoding="utf-8")
    if resource.type == "agent":
        try:
            config = yaml.safe_load(source_text)
        except yaml.YAMLError:
            config = None
        description = config.get("description") if isinstance(config, dict) else None
        if not isinstance(description, str) or not description.strip():
            soul_path = source.with_name("SOUL.md")
            description = (
                next(
                    (line.strip() for line in soul_path.read_text(encoding="utf-8").splitlines() if line.strip()),
                    None,
                )
                if soul_path.is_file()
                else None
            )
        _skill_description_cache[key] = description.strip() if isinstance(description, str) and description.strip() else None
        return _skill_description_cache[key]
    front_matter_match = re.match(r"\A---\s*\n(.*?)\n---", source_text, re.DOTALL)
    metadata: object = None
    if front_matter_match is not None:
        try:
            metadata = yaml.safe_load(front_matter_match.group(1))
        except yaml.YAMLError:
            _skill_description_cache[key] = None
            return None
    description = None
    if isinstance(metadata, dict):
        description_zh = metadata.get("description_zh")
        if isinstance(description_zh, str) and description_zh.strip():
            description = description_zh.strip()
        else:
            fallback = metadata.get("description")
            if isinstance(fallback, str) and fallback.strip():
                description = fallback.strip()
    if description is None:
        body = source_text[front_matter_match.end() :] if front_matter_match else source_text
        description = next(
            (line.strip() for line in body.splitlines() if line.strip() and not line.lstrip().startswith("#")),
            None,
        )
    _skill_description_cache[key] = description
    return description


def _skill_description_zh(
    resource: Resource,
    storage: ResourceStorage,
) -> str | None:
    """Return only the authored Chinese Skill summary, without fallbacks."""
    if resource.type != "skill" or resource.latest_version is None:
        return None
    source = storage.resources_root / (f"skills/{resource.id}/versions/{resource.latest_version}/SKILL.md")
    if not source.is_file():
        return None
    match = re.match(r"\A---\s*\n(.*?)\n---", source.read_text(encoding="utf-8"), re.DOTALL)
    if match is None:
        return None
    try:
        metadata = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return None
    description = metadata.get("description_zh") if isinstance(metadata, dict) else None
    return description.strip() if isinstance(description, str) and description.strip() else None


class ResourceCreateRequest(BaseModel):
    type: str = Field(pattern="^(skill|agent|workflow|knowledge_base)$")
    slug: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=255)
    storage_kind: str = Field(pattern="^(filesystem|database)$")


class DependencyDeclarationRequest(BaseModel):
    resource_id: str = Field(min_length=1)
    dependency_mode: str = Field(default="live", pattern="^(live|pinned)$")
    revision_id: str | None = None
    required: bool = True
    purpose: str | None = Field(default=None, max_length=256)


class WorkflowDraftRequest(BaseModel):
    content: dict[str, Any] | str
    expected_revision: int = Field(ge=0)
    dependencies: list[DependencyDeclarationRequest] = Field(default_factory=list)


class AgentDraftRequest(BaseModel):
    config: dict[str, Any]
    soul: str = ""
    expected_revision: int = Field(ge=0)
    knowledge_dependencies: list[DependencyDeclarationRequest] = Field(default_factory=list)


class SkillDraftRequest(BaseModel):
    content: str = Field(min_length=1)
    expected_revision: int = Field(ge=0)


class PublishRequest(BaseModel):
    expected_draft_revision: int = Field(ge=1)
    scan_result: dict[str, Any] = Field(default_factory=dict)


class DependencyRequest(BaseModel):
    resource_ids: list[str] = Field(default_factory=list)
    dependencies: list[DependencyDeclarationRequest] | None = None


class ForkRequest(BaseModel):
    slug: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=255)


class VisibilityRequest(BaseModel):
    visibility: str = Field(pattern="^(private|department|public)$")
    scope_department_id: str | None = None


class VisibilityApplicationRequest(BaseModel):
    target_visibility: str = Field(pattern="^(department|public)$")
    scope_department_id: str | None = None
    reason: str = Field(min_length=1, max_length=2000)


class VisibilityReviewRequest(BaseModel):
    approve: bool
    comment: str = Field(default="", max_length=2000)
    version: int = Field(ge=1)


class TransferRequest(BaseModel):
    target_owner_id: str = Field(min_length=1)
    new_slug: str | None = Field(default=None, min_length=1, max_length=128)


class WorkflowRunRequest(BaseModel):
    inputs: dict[str, Any] = Field(default_factory=dict)
    model_name: str | None = Field(default=None, min_length=1, max_length=128)


class KnowledgeBindingRequest(BaseModel):
    provider_dataset_id: str = Field(min_length=1, max_length=128)
    provider_type: str = Field(default="ragflow", min_length=1, max_length=32)


class KnowledgeDraftRequest(BaseModel):
    content: dict[str, Any]
    expected_revision: int = Field(ge=0)


class KnowledgeDocumentUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    metadata: dict[str, Any] | None = None


class LocalImportDocumentRequest(BaseModel):
    """Device-side document identity for one explicit local import (#112).

    Only identity metadata crosses the seam: the original file and the
    device-side index stay on the device that imported them.
    """

    filename: str
    content_hash: str
    size_bytes: int
    mime_type: str | None = None


class LocalImportRequest(BaseModel):
    documents: list[LocalImportDocumentRequest] = Field(min_length=1)
    device_id: str | None = Field(default=None, max_length=128)


class LocalPublicationConfirmRequest(BaseModel):
    confirmed: bool = False


# Frozen document ids are platform UUIDs; the scoped graph surface (#117)
# validates the shape here and the membership against the manifest inside
# the service, so a mistyped id never widens into a whole-revision query.
ScopedDocumentId = Annotated[str, StringConstraints(pattern=r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")]


class KnowledgeGraphQueryRequest(BaseModel):
    """Selected-document scope for entity/relation retrieval (#117)."""

    query: str = Field(default="", max_length=512)
    document_ids: list[ScopedDocumentId] = Field(min_length=1, max_length=50)


class KnowledgeGraphAskRequest(BaseModel):
    """Selected-document scope for a scoped question (#117)."""

    question: str = Field(min_length=1, max_length=4000)
    document_ids: list[ScopedDocumentId] = Field(min_length=1, max_length=50)


class EvalCaseCreateRequest(BaseModel):
    question: str
    expected_document_ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class EvalCaseUpdateRequest(BaseModel):
    question: str | None = None
    expected_document_ids: list[str] | None = None
    tags: list[str] | None = None


def _cleanup_run_user_data(run_id: str, user_id: str) -> None:
    """Remove data written before a Run was persisted."""
    scope = canonical_sandbox_scope(run_id, run_id)
    shutil.rmtree(get_paths().thread_dir(scope, user_id=user_id) / "user-data", ignore_errors=True)


async def _store_workflow_run_files(*, run_id: str, user_id: str, files: list[UploadFile]) -> tuple[PackageManifest | None, list[str]]:
    """Store one source ZIP and ordinary evidence under a not-yet-created Run."""
    source_files = [file for file in files if file.filename and file.filename.lower().endswith(".zip")]
    if len(source_files) > 1:
        raise HTTPException(400, "Only one source ZIP may be attached to a workflow Run")

    scope = canonical_sandbox_scope(run_id, run_id)
    uploads_dir = get_paths().sandbox_uploads_dir(scope, user_id=user_id)
    uploads_dir.mkdir(parents=True, exist_ok=True)
    stored_names: list[str] = []
    total_size = 0
    source_manifest: PackageManifest | None = None
    limits = get_app_config().workflow_runtime
    seen_names: set[str] = set()
    try:
        for file in files:
            if not file.filename:
                continue
            original_name = normalize_filename(file.filename)
            if source_files and file is source_files[0]:
                try:
                    source_manifest, _ = await asyncio.to_thread(
                        accept_package,
                        file.file,
                        thread_id=scope,
                        original_filename=original_name,
                        max_compressed_size=limits.upload_max_file_size,
                    )
                except CodeEvidencePackageError as exc:
                    raise HTTPException(400, str(exc)) from exc
                except (OSError, zipfile.BadZipFile) as exc:
                    raise HTTPException(400, f"Invalid code evidence package: {exc}") from exc
                total_size += source_manifest.compressed_size
                if total_size > limits.upload_max_total_size:
                    raise HTTPException(413, "Total upload size too large")
                continue

            filename = claim_unique_filename(original_name, seen_names)
            path, handle = open_upload_file_no_symlink(uploads_dir, filename)
            size = 0
            try:
                while chunk := await file.read(8192):
                    size += len(chunk)
                    total_size += len(chunk)
                    if size > limits.upload_max_file_size:
                        raise HTTPException(413, f"File too large: {filename}")
                    if total_size > limits.upload_max_total_size:
                        raise HTTPException(413, "Total upload size too large")
                    handle.write(chunk)
            except Exception:
                handle.close()
                path.unlink(missing_ok=True)
                raise
            else:
                handle.close()
                path.chmod(0o644)
                stored_names.append(filename)
    except Exception:
        _cleanup_run_user_data(run_id, user_id)
        raise
    return source_manifest, stored_names


class WorkflowCommandRequest(BaseModel):
    command_id: str = Field(min_length=1)
    type: str = Field(pattern="^(resume|cancel)$")
    payload: dict[str, Any] = Field(default_factory=dict)


def _resource_actor(user: UserModel) -> ResourceActor:
    """Delegate to the shared role ladder — the single permission-map home."""
    return actor_from_user(user)


def _resource_payload(
    resource: Resource,
    *,
    current_user: UserModel | None = None,
    is_favorited: bool = False,
) -> dict[str, Any]:
    """Serialize a resource row into its API response payload, deriving can_modify for the acting user."""
    can_modify = bool(
        current_user is not None
        and str(resource.owner_id) == str(current_user.id)
        and not resource.system_owned
        and resource.lifecycle_status == "active"
        and current_user.role in {UserRole.USER, UserRole.DEPARTMENT_ADMIN, UserRole.SUPER_ADMIN}
    )
    return {
        "id": resource.id,
        "type": resource.type,
        "slug": resource.slug,
        "display_name": resource.display_name,
        "owner_id": resource.owner_id,
        "visibility": resource.visibility,
        "scope_department_id": resource.scope_department_id,
        "lifecycle_status": resource.lifecycle_status,
        "latest_version": resource.latest_version,
        "draft_revision": resource.draft_revision,
        "storage_kind": resource.storage_kind,
        "provenance": resource.provenance,
        "system_owned": resource.system_owned,
        "authz_revision": resource.authz_revision,
        "can_modify": can_modify,
        "is_favorited": is_favorited,
        "created_at": resource.created_at.isoformat() if resource.created_at else None,
        "updated_at": resource.updated_at.isoformat() if resource.updated_at else None,
    }


def _version_payload(version: ResourceVersion) -> dict[str, Any]:
    return {
        "revision_id": version.id,
        "resource_id": version.resource_id,
        "version": version.version,
        "content_hash": version.content_hash,
        "scan_result": version.scan_result,
        "published_at": version.published_at.isoformat() if version.published_at else None,
        "source_resource_id": version.source_resource_id,
        "source_version": version.source_version,
    }


def _visibility_application_payload(application: Any) -> dict[str, Any]:
    return {
        "id": application.id,
        "resource_type": application.resource_type,
        "resource_id": application.canonical_resource_id or application.resource_id,
        "applicant_id": application.applicant_id,
        "current_visibility": application.current_visibility,
        "target_visibility": application.target_visibility,
        "department_id": application.department_id,
        "reason": application.reason,
        "status": application.status,
        "submitted_at": application.submitted_at.isoformat() if application.submitted_at else None,
        "reviewed_by": application.reviewed_by,
        "reviewed_at": application.reviewed_at.isoformat() if application.reviewed_at else None,
        "review_comment": application.review_comment,
        "version": application.version,
        "requested_version": application.requested_version,
        "requested_hash": application.requested_hash,
    }


async def _favorite_ids(session: Any, user_id: str, resource_ids: list[str]) -> set[str]:
    if not resource_ids:
        return set()
    return set(
        (
            await session.execute(
                select(ResourceFavorite.resource_id).where(
                    ResourceFavorite.user_id == user_id,
                    ResourceFavorite.resource_id.in_(resource_ids),
                )
            )
        ).scalars()
    )


def _archive_directory(source: Path, destination: Path) -> None:
    with zipfile.ZipFile(destination, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(source).as_posix())


def _extract_resource_archive(
    archive_path: Path,
    destination: Path,
    storage: ResourceStorage,
) -> None:
    try:
        with zipfile.ZipFile(archive_path) as archive:
            members = [item for item in archive.infolist() if not item.is_dir()]
            if len(members) > storage.limits.max_files:
                raise StorageValidationError("Archive file count exceeds limit")
            total_size = 0
            for item in members:
                relative = storage._validate_archive_member(item)
                if item.file_size > storage.limits.max_file_bytes:
                    raise StorageValidationError(f"Archive member exceeds size limit: {relative.as_posix()}")
                total_size += item.file_size
                if total_size > storage.limits.max_total_bytes:
                    raise StorageValidationError("Archive expanded size exceeds limit")
                target = destination.joinpath(*relative.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, target.open("xb") as output:
                    while chunk := source.read(1024 * 1024):
                        output.write(chunk)
                target.chmod(0o644)
    except zipfile.BadZipFile as exc:
        raise StorageValidationError("Resource archive is not a valid ZIP file") from exc


def _run_payload(run: WorkflowV2RunRow, resource_id: str) -> dict[str, Any]:
    snapshot = run.snapshot
    if isinstance(snapshot, dict):
        evidence = snapshot.get("run_evidence")
        if isinstance(evidence, dict):
            scope = evidence.get("knowledge_scope")
            if isinstance(scope, dict) and "bindings" in scope:
                # Provider dataset IDs stay backend-only; users see the KB
                # UUIDs and frozen revision identities instead.
                sanitized = {key: value for key, value in scope.items() if key != "bindings"}
                snapshot = {**snapshot, "run_evidence": {**evidence, "knowledge_scope": sanitized}}
    return {
        "run_id": run.run_id,
        "workflow": resource_id,
        "workflow_resource_id": run.workflow_resource_id,
        "status": run.status,
        "last_event_seq": run.event_seq or 0,
        "model_name": run.model_name,
        "definition_version": run.definition_version,
        "snapshot": snapshot,
        "error": run.error,
    }


def _can_access_run(user: UserModel, run: WorkflowV2RunRow) -> bool:
    return user.role == UserRole.SUPER_ADMIN or str(user.id) == str(run.created_by)


def _required_canonical_resume_roles(
    run: WorkflowV2RunRow,
    definition: dict[str, Any],
) -> set[str]:
    interrupt_value = run.snapshot.get("interrupt") if isinstance(run.snapshot, dict) else None
    if isinstance(interrupt_value, list) and interrupt_value:
        first = interrupt_value[0]
        interrupt_node = first.get("node_id") if isinstance(first, dict) else None
    elif isinstance(interrupt_value, dict):
        interrupt_node = interrupt_value.get("node_id")
    else:
        interrupt_node = None
    return {role for node in definition.get("nodes", []) if isinstance(node, dict) and node.get("id") == interrupt_node for role in node.get("roles", []) if isinstance(role, str)}


def _agent_summary(resource: Resource, storage: ResourceStorage) -> dict[str, Any]:
    """Small published-config summary for agent list rows.

    The list payload intentionally carries no full config or soul, so cards need
    these fields to render badges without fetching each agent's published detail.
    Missing or malformed published configs degrade to null values.
    """
    summary: dict[str, Any] = {"model": None, "tool_groups": None, "skills": None}
    if resource.type != "agent" or not resource.latest_version:
        return summary
    source = storage.resources_root / f"agents/{resource.id}/versions/{resource.latest_version}/config.yaml"
    if not source.is_file():
        return summary
    try:
        config = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return summary
    if not isinstance(config, dict):
        return summary
    model = config.get("model")
    if isinstance(model, str):
        summary["model"] = model
    for key in ("tool_groups", "skills"):
        value = config.get(key)
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            summary[key] = value
    return summary


@router.get("")
@translate_resource_errors
async def list_resources(
    resource_type: str | None = Query(default=None, alias="type", pattern="^(skill|agent|workflow|knowledge_base)$"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """List visible resources across skill/agent/workflow/knowledge_base types."""
    async with _factory()() as session:
        page = await ResourceService(session, _resource_actor(current_user)).list_visible(
            resource_type=resource_type,
            offset=offset,
            limit=limit,
        )
        favorites = await _favorite_ids(session, str(current_user.id), [item.id for item in page.items])
        storage = ResourceStorage(get_paths().base_dir)
        descriptions = await asyncio.to_thread(lambda: {item.id: _skill_description(item, storage) for item in page.items})
        agent_summaries = await asyncio.to_thread(lambda: {item.id: _agent_summary(item, storage) for item in page.items if item.type == "agent"})
        knowledge_ids = [item.id for item in page.items if item.type == "knowledge_base"]
        knowledge_status: dict[str, dict[str, Any]] = {}
        if knowledge_ids:
            bindings = list((await session.execute(select(knowledge_models.KnowledgeBase).where(knowledge_models.KnowledgeBase.resource_id.in_(knowledge_ids)))).scalars())
            counts = dict(
                (
                    await session.execute(
                        select(knowledge_models.KnowledgeDocument.resource_id, func.count())
                        .where(knowledge_models.KnowledgeDocument.resource_id.in_(knowledge_ids), knowledge_models.KnowledgeDocument.status != "deleted")
                        .group_by(knowledge_models.KnowledgeDocument.resource_id)
                    )
                ).all()
            )
            knowledge_status = {
                item.resource_id: {
                    "knowledge_initialization_status": item.initialization_status,
                    "knowledge_initialization_error": item.initialization_error,
                    "knowledge_document_count": int(counts.get(item.resource_id, 0)),
                }
                for item in bindings
            }
        return {
            "items": [
                {
                    **_resource_payload(
                        item,
                        current_user=current_user,
                        is_favorited=item.id in favorites,
                    ),
                    "description": descriptions.get(item.id),
                    **agent_summaries.get(item.id, {}),
                    **knowledge_status.get(item.id, {}),
                }
                for item in page.items
            ],
            "total": page.total,
            "offset": page.offset,
            "limit": page.limit,
        }


@router.get("/notifications")
async def list_resource_notifications(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """Report case applicability for one knowledge revision."""
    async with _factory()() as session:
        condition = ResourceNotification.recipient_id == str(current_user.id)
        total = int((await session.execute(select(func.count()).select_from(ResourceNotification).where(condition))).scalar_one())
        unread = int((await session.execute(select(func.count()).select_from(ResourceNotification).where(condition, ResourceNotification.read_at.is_(None)))).scalar_one())
        rows = list(
            (
                await session.execute(
                    select(ResourceNotification)
                    .where(condition)
                    .order_by(
                        ResourceNotification.created_at.desc(),
                        ResourceNotification.id.desc(),
                    )
                    .offset(offset)
                    .limit(limit)
                )
            ).scalars()
        )
        return {
            "items": [
                {
                    "id": item.id,
                    "resource_id": item.resource_id,
                    "event": item.event,
                    "detail": item.detail,
                    "read_at": item.read_at.isoformat() if item.read_at else None,
                    "created_at": item.created_at.isoformat() if item.created_at else None,
                }
                for item in rows
            ],
            "total": total,
            "offset": offset,
            "limit": limit,
            "unread_count": unread,
        }


@router.put("/notifications/{notification_id}/read", status_code=204)
async def mark_resource_notification_read(
    notification_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> Response:
    async with _factory()() as session:
        notification = (
            await session.execute(
                select(ResourceNotification).where(
                    ResourceNotification.id == notification_id,
                    ResourceNotification.recipient_id == str(current_user.id),
                )
            )
        ).scalar_one_or_none()
        if notification is None:
            raise HTTPException(404, "Notification not found")
        if notification.read_at is None:
            notification.read_at = datetime.now(UTC)
            await session.commit()
        return Response(status_code=204)


@router.put("/notifications/read-all", status_code=204)
async def mark_all_resource_notifications_read(
    current_user: UserModel = Depends(get_current_rbac_user),
) -> Response:
    async with _factory()() as session:
        await session.execute(
            update(ResourceNotification)
            .where(
                ResourceNotification.recipient_id == str(current_user.id),
                ResourceNotification.read_at.is_(None),
            )
            .values(read_at=datetime.now(UTC))
        )
        await session.commit()
        return Response(status_code=204)


@router.post("/import/agent", status_code=201)
@translate_resource_errors
async def import_agent_resource(
    archive: UploadFile = File(...),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """Import a validated .zip agent archive into the canonical catalog with resolved skill dependencies."""
    storage = ResourceStorage(get_paths().base_dir)
    archive_path: Path | None = None
    try:
        with NamedTemporaryFile(suffix=".zip", delete=False) as temporary:
            archive_path = Path(temporary.name)
            compressed_size = 0
            while chunk := await archive.read(1024 * 1024):
                compressed_size += len(chunk)
                if compressed_size > storage.limits.max_archive_bytes:
                    raise StorageValidationError("Archive exceeds compressed size limit")
                temporary.write(chunk)
        with TemporaryDirectory(prefix="ideer-agent-import-") as extracted:
            source = Path(extracted)
            await asyncio.to_thread(
                _extract_resource_archive,
                archive_path,
                source,
                storage,
            )
            config, soul = await asyncio.to_thread(
                load_validated_agent_definition,
                source,
                fallback_name="imported-agent",
            )
            async with _factory()() as session:
                service = ResourceService(session, _resource_actor(current_user))
                dependencies: list[str] = []
                for identity in config.skills or []:
                    target = await session.get(Resource, identity)
                    if target is None:
                        target = await service.resolve_legacy_alias(
                            "skill",
                            identity,
                        )
                    if target.type != "skill":
                        raise ValueError(f"Agent dependency {identity} is not a Skill")
                    dependencies.append(target.id)
                dependencies = list(dict.fromkeys(dependencies))
                write_agent_draft_source(
                    source,
                    slug=config.name,
                    config={
                        **config.model_dump(mode="json"),
                        "skills": dependencies,
                    },
                    soul=soul,
                )
                resource = await service.create_resource(
                    resource_type="agent",
                    slug=config.name,
                    display_name=config.name,
                    storage_kind="filesystem",
                )
                await service.replace_dependencies(resource.id, dependencies)
                publisher = ResourcePublisher(service, storage)
                draft = await publisher.save_filesystem_draft(
                    resource.id,
                    source_dir=source,
                    expected_revision=0,
                )
                try:
                    version = await publisher.publish_filesystem(
                        resource.id,
                        expected_draft_revision=draft.revision,
                        scan_result={"status": "validated_import"},
                    )
                except BaseException:
                    await service.archive(resource.id)
                    await session.commit()
                    raise
                await record_audit(
                    str(current_user.id),
                    "resource_imported",
                    "agent",
                    resource.id,
                    {
                        "version": version.version,
                        "content_hash": version.content_hash,
                    },
                )
                return _resource_payload(resource, current_user=current_user)
    finally:
        await archive.close()
        if archive_path is not None:
            archive_path.unlink(missing_ok=True)


@router.post("/import/skill", status_code=201)
@translate_resource_errors
async def import_skill_resource(
    archive: UploadFile = File(...),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """Import a validated .skill archive into the canonical catalog."""
    from deerflow.skills.parser import parse_skill_file
    from deerflow.skills.types import SkillCategory

    storage = ResourceStorage(get_paths().base_dir)
    archive_path: Path | None = None
    try:
        with NamedTemporaryFile(suffix=".skill", delete=False) as temporary:
            archive_path = Path(temporary.name)
            total = 0
            while chunk := await archive.read(1024 * 1024):
                total += len(chunk)
                if total > storage.limits.max_archive_bytes:
                    raise StorageValidationError("Archive exceeds compressed size limit")
                temporary.write(chunk)
        with TemporaryDirectory(prefix="ideer-skill-import-") as extracted:
            source = Path(extracted)
            await asyncio.to_thread(_extract_resource_archive, archive_path, source, storage)
            skill = await asyncio.to_thread(
                parse_skill_file,
                source / "SKILL.md",
                category=SkillCategory.CUSTOM,
                relative_path=Path("import"),
            )
            if skill is None:
                raise StorageValidationError("Skill archive is missing a valid SKILL.md")
            async with _factory()() as session:
                service = ResourceService(session, _resource_actor(current_user))
                resource = await service.create_resource(
                    resource_type="skill",
                    slug=skill.name,
                    display_name=skill.name,
                    storage_kind="filesystem",
                )
                publisher = ResourcePublisher(service, storage)
                draft = await publisher.save_filesystem_draft(resource.id, source_dir=source, expected_revision=0)
                try:
                    version = await publisher.publish_filesystem(
                        resource.id,
                        expected_draft_revision=draft.revision,
                        scan_result={"status": "validated_import"},
                    )
                except BaseException:
                    await service.archive(resource.id)
                    await session.commit()
                    raise
                await record_audit(
                    str(current_user.id),
                    "resource_imported",
                    "skill",
                    resource.id,
                    {"version": version.version, "content_hash": version.content_hash},
                )
                return _resource_payload(resource, current_user=current_user)
    finally:
        await archive.close()
        if archive_path is not None:
            archive_path.unlink(missing_ok=True)


async def _write_bounded_skill_package_upload(
    archive: UploadFile,
    storage: ResourceStorage,
    origin: str,
) -> Path:
    """Drain one package upload into a temporary file under the origin's cap."""
    if origin not in skill_package.SKILL_PACKAGE_ORIGINS:
        raise StorageValidationError(f"Unsupported Skill package origin: {origin}")
    limit = storage.limits.max_file_bytes if origin == "markdown" else storage.limits.max_archive_bytes
    with NamedTemporaryFile(suffix=".md" if origin == "markdown" else ".zip", delete=False) as temporary:
        package_path = Path(temporary.name)
        try:
            total = 0
            while chunk := await archive.read(1024 * 1024):
                total += len(chunk)
                if total > limit:
                    raise StorageValidationError("Skill package exceeds size limit")
                temporary.write(chunk)
        except BaseException:
            package_path.unlink(missing_ok=True)
            raise
    return package_path


@router.post("/import/skill/preview")
@translate_resource_errors
async def preview_skill_import(
    archive: UploadFile = File(...),
    origin: str = Form(...),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """Read-only Skill package preview (#120).

    Projects exactly what a confirmed import would upload — body, scripts,
    references, per-file and package hashes, and the private destination —
    while persisting nothing: no resource, draft, or version row is created
    and no content is stored, so an unconfirmed package never uploads into
    the catalog.
    """
    storage = ResourceStorage(get_paths().base_dir)
    package_path: Path | None = None
    try:
        package_path = await _write_bounded_skill_package_upload(archive, storage, origin)
        with TemporaryDirectory(prefix="ideer-skill-preview-") as extracted:
            source = Path(extracted) / "package"
            await asyncio.to_thread(skill_package.materialize, origin, package_path, source, storage)
            preview = await asyncio.to_thread(skill_package.build_preview, source, origin=origin, storage=storage)
        preview["destination"] = {
            "resource_type": "skill",
            "visibility": "private",
            "owner_id": str(current_user.id),
        }
        return preview
    finally:
        await archive.close()
        if package_path is not None:
            package_path.unlink(missing_ok=True)


@router.post("/import/skill/confirm", status_code=201)
@translate_resource_errors
async def confirm_skill_import(
    archive: UploadFile = File(...),
    origin: str = Form(...),
    expected_package_hash: str = Form(pattern="^[0-9a-f]{64}$"),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """Confirmed Skill import (#120).

    Re-validates the package, binds it to the confirmed preview through the
    package hash, and lands it as the importing account's private draft. No
    version is published here: publication rides the existing draft/publish
    flow, and the local package never becomes an executable channel — it only
    ever becomes catalog content served to Server-orchestrated Runs.
    """
    storage = ResourceStorage(get_paths().base_dir)
    package_path: Path | None = None
    try:
        package_path = await _write_bounded_skill_package_upload(archive, storage, origin)
        with TemporaryDirectory(prefix="ideer-skill-confirm-") as extracted:
            source = Path(extracted) / "package"
            await asyncio.to_thread(skill_package.materialize, origin, package_path, source, storage)
            preview = await asyncio.to_thread(skill_package.build_preview, source, origin=origin, storage=storage)
            if preview["package_hash"] != expected_package_hash:
                raise StorageValidationError("Skill package does not match the confirmed preview hash")
            async with _factory()() as session:
                service = ResourceService(session, _resource_actor(current_user))
                collision = (
                    await session.execute(
                        select(Resource.id).where(
                            Resource.type == "skill",
                            Resource.owner_id == str(current_user.id),
                            Resource.slug == preview["name"],
                        )
                    )
                ).scalar_one_or_none()
                if collision is not None:
                    raise ResourceConflict(f"Current owner already has skill slug '{preview['name']}'")
                resource = await service.create_resource(
                    resource_type="skill",
                    slug=preview["name"],
                    display_name=preview["name"],
                    storage_kind="filesystem",
                )
                publisher = ResourcePublisher(service, storage)
                try:
                    draft = await publisher.save_filesystem_draft(resource.id, source_dir=source, expected_revision=0)
                except BaseException:
                    # The publisher's rollback already removed the rows; only
                    # the staged draft directory can linger, and reconciliation
                    # reports orphans. Nothing partial may present as imported.
                    try:
                        storage.discard_draft("skill", resource.id, revision=1)
                    except (OSError, StorageError):
                        pass
                    raise
                await record_audit(
                    str(current_user.id),
                    "skill_import_confirmed",
                    "skill",
                    resource.id,
                    {"origin": origin, "revision": draft.revision, "content_hash": draft.content_hash},
                )
                return {
                    **_resource_payload(resource, current_user=current_user),
                    "draft": {"revision": draft.revision, "content_hash": draft.content_hash},
                }
    finally:
        await archive.close()
        if package_path is not None:
            package_path.unlink(missing_ok=True)


class SkillScriptAuthorizeRequest(BaseModel):
    """One content-bound script approval (#122 AC2): exact version + script bytes."""

    version: int = Field(ge=1)
    script_path: str = Field(min_length=1, max_length=512)
    expected_script_sha256: str = Field(pattern="^[0-9a-f]{64}$")


class SkillScriptExecuteRequest(BaseModel):
    version: int = Field(ge=1)
    script_path: str = Field(min_length=1, max_length=512)


def _skill_script_sandbox(user_id: str):
    """The platform sandbox a SERVER-leg script runs in (injectable for tests)."""
    from deerflow.sandbox.sandbox_provider import get_sandbox_provider

    provider = get_sandbox_provider()
    sandbox_id = provider.acquire(None, user_id=user_id)
    sandbox = provider.get(sandbox_id)
    if sandbox is None:
        raise skill_script_execution.SkillScriptRefusal(skill_script_execution.EXECUTION_FAILED)
    return sandbox


_SKILL_SCRIPT_REFUSAL_STATUS = {
    skill_script_execution.PACKAGE_CORRUPTED: 409,
    skill_script_execution.ENVIRONMENT_UNDECLARED: 409,
    skill_script_execution.ENVIRONMENT_MISMATCH: 403,
    skill_script_execution.SCRIPT_NOT_FOUND: 404,
    "SCRIPT_APPROVAL_REQUIRED": 403,
    "SCRIPT_REAUTHORIZATION_REQUIRED": 403,
    "SCRIPT_AUTHORIZATION_REVOKED": 403,
    skill_script_execution.EXECUTION_FAILED: 409,
}


def _refuse_script(refusal: skill_script_execution.SkillScriptRefusal) -> None:
    raise HTTPException(
        status_code=_SKILL_SCRIPT_REFUSAL_STATUS.get(refusal.category, 409),
        detail={"code": refusal.category, "message": "skill script execution refused"},
    )


@router.post("/{resource_id}/scripts/authorize")
@translate_resource_errors
async def authorize_skill_script(
    resource_id: str,
    payload: SkillScriptAuthorizeRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """Approve and remember one exact Skill script content (#122 AC2).

    The grant binds the owning account, the SERVER leg, the frozen version's
    declared environment fingerprint, and the exact script SHA-256 the user
    confirmed. A device-declared Skill refuses here: its approvals live on
    the device, never on the Server (AC1, no cross-environment downgrade).
    """
    storage = ResourceStorage(get_paths().base_dir)
    async with _factory()() as session:
        service = ResourceService(session, _resource_actor(current_user))
        resource = await service.get_visible(resource_id)
        if resource.type != "skill":
            raise ResourceNotFound(f"Resource {resource_id} is not a Skill")
        published = await service.get_published_content(resource_id, version=payload.version)
        expected_key = f"skills/{resource.id}/versions/{published.version}"
        if published.storage_key != expected_key:
            raise StorageValidationError("Published resource has an invalid storage key")
        slug = resource.slug
        skill_id = str(resource.id)
        content_hash = str(published.content_hash)
        frozen_version = int(published.version)
    version_dir = storage.resources_root / expected_key
    try:
        declaration = await asyncio.to_thread(skill_environment.declaration_from_directory, version_dir)
    except skill_environment.SkillEnvironmentError as exc:
        raise StorageValidationError(f"Skill environment rejected: {exc}") from exc
    if declaration is None:
        raise StorageValidationError("Skill declares no execution environment")
    if declaration["target"] != "server":
        raise StorageValidationError("Skill scripts are declared for the user device; authorize them there")
    requirements_hash = skill_environment.requirements_fingerprint(declaration)
    script_path = skill_environment.normalize_script_path(payload.script_path)
    try:
        data = (version_dir / script_path).read_bytes()
    except OSError as exc:
        raise StorageValidationError("Script not found in the frozen Skill version") from exc
    digest = script_sha256(data)
    if digest != payload.expected_script_sha256:
        raise StorageValidationError("Script does not match the confirmed content digest")
    repository = SkillScriptAuthorizationRepository(_factory())
    grant = await repository.grant(
        str(current_user.id),
        skill_id,
        execution_target="server",
        device_id="",
        slug=slug,
        skill_version=frozen_version,
        skill_content_hash=content_hash,
        script_path=script_path,
        script_digest=digest,
        requirements_hash=requirements_hash,
    )
    await record_audit(
        str(current_user.id),
        "skill_script_authorized",
        "skill",
        skill_id,
        {
            "authorization_id": grant["authorization_id"],
            "version": frozen_version,
            "script_sha256": digest,
            "requirements_hash": requirements_hash,
        },
    )
    return grant


@router.get("/{resource_id}/scripts/authorizations")
async def list_skill_script_authorizations(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """The owning account's remembered script grants for one Skill (#122)."""
    repository = SkillScriptAuthorizationRepository(_factory())
    rows = await repository.list(str(current_user.id), resource_id)
    return {"authorizations": rows}


@router.delete("/{resource_id}/scripts/authorizations/{authorization_id}")
async def revoke_skill_script_authorization(
    resource_id: str,
    authorization_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """Revoke one owned script grant; later executions need a new approval."""
    repository = SkillScriptAuthorizationRepository(_factory())
    revoked = await repository.revoke(str(current_user.id), authorization_id)
    if not revoked:
        raise HTTPException(status_code=404, detail={"code": "AUTHORIZATION_NOT_FOUND", "message": "script authorization is unknown"})
    await record_audit(
        str(current_user.id),
        "skill_script_authorization_revoked",
        "skill",
        resource_id,
        {"authorization_id": authorization_id},
    )
    return {"revoked": True}


@router.post("/{resource_id}/scripts/execute")
@translate_resource_errors
async def execute_skill_script(
    resource_id: str,
    payload: SkillScriptExecuteRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """Execute one frozen Skill script on the Server leg (#122).

    Custom scripts are off by default: without the caller's own content-bound
    grant the request refuses with ``SCRIPT_APPROVAL_REQUIRED`` and nothing
    runs. The gate re-derives package integrity, the declared environment,
    and the exact script digest from the frozen bytes before the platform
    sandbox runs it; the receipt binds version, digests, and the
    authorization basis (AC3).
    """
    storage = ResourceStorage(get_paths().base_dir)
    async with _factory()() as session:
        service = ResourceService(session, _resource_actor(current_user))
        resource = await service.get_visible(resource_id)
        if resource.type != "skill":
            raise ResourceNotFound(f"Resource {resource_id} is not a Skill")
        published = await service.get_published_content(resource_id, version=payload.version)
        expected_key = f"skills/{resource.id}/versions/{published.version}"
        if published.storage_key != expected_key:
            raise StorageValidationError("Published resource has an invalid storage key")
        skill_id = str(resource.id)
        slug = resource.slug
        frozen_version = int(published.version)
        content_hash = str(published.content_hash)
    version_dir = storage.resources_root / expected_key
    repository = SkillScriptAuthorizationRepository(_factory())
    grant = await repository.active(
        str(current_user.id),
        skill_id,
        execution_target="server",
        device_id="",
        script_path=skill_environment.normalize_script_path(payload.script_path),
    )
    try:
        receipt = await asyncio.to_thread(
            skill_script_execution.execute_server_skill_script,
            storage,
            _skill_script_sandbox(str(current_user.id)),
            grant,
            version_dir=version_dir,
            script_path=payload.script_path,
            skill_resource_id=skill_id,
            slug=slug,
            skill_version=frozen_version,
            expected_content_hash=content_hash,
        )
    except skill_script_execution.SkillScriptRefusal as refusal:
        _refuse_script(refusal)
        raise  # pragma: no cover - _refuse_script always raises
    await record_audit(
        str(current_user.id),
        "skill_script_executed",
        "skill",
        skill_id,
        {
            "authorization_basis": receipt["authorization_basis"],
            "version": receipt["skill_version"],
            "script_sha256": receipt["script_sha256"],
            "stdout_sha256": receipt["stdout_sha256"],
        },
    )
    return receipt


class SkillTriggerPreferenceUpsert(BaseModel):
    """One Skill trigger preference document (#121).

    Bounds are the fixed protocol constants from ``app.gateway.skill_trigger``
    (pinned by contract tests), not negotiated with any client.
    """

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    keywords: list[Annotated[str, StringConstraints(min_length=1, max_length=64)]] = Field(default_factory=list, max_length=16)
    always_inject: bool = False
    applicable_agent_ids: list[Annotated[str, StringConstraints(pattern="^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")]] = Field(default_factory=list, max_length=32)
    priority: int = Field(default=0, ge=-1000, le=1000)


@router.get("/skill-trigger-preferences")
@translate_resource_errors
async def list_skill_trigger_preferences(
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """The caller's own Skill trigger preferences (#121).

    User isolation is the composite (user, skill) key: only the calling
    account's rows come back. The joined Skill facts are identity and
    availability (slug, display name, published version) — never content, and
    the projection confers no rights by itself.
    """
    from app.gateway.skill_trigger import SkillTriggerPreferenceRepository

    repository = SkillTriggerPreferenceRepository(_factory)
    preferences = await repository.list(str(current_user.id))
    skill_ids = [item["skill_resource_id"] for item in preferences]
    skills: dict[str, Resource] = {}
    if skill_ids:
        async with _factory()() as session:
            rows = (await session.execute(select(Resource).where(Resource.id.in_(skill_ids)))).scalars()
            skills = {row.id: row for row in rows}
    items = []
    for item in preferences:
        resource = skills.get(item["skill_resource_id"])
        items.append(
            {
                **item,
                "skill": {
                    "slug": resource.slug if resource else "",
                    "display_name": resource.display_name if resource else "",
                    "latest_version": int(resource.latest_version or 0) if resource else 0,
                    # Availability mirrors the catalog rule: active lifecycle and
                    # a published version. Full run-time authority (visibility,
                    # closure) is re-validated at Run preparation either way.
                    "available": bool(resource is not None and resource.lifecycle_status == "active" and (resource.latest_version or 0) >= 1),
                },
            }
        )
    return {"items": items, "total": len(items)}


@router.put("/skills/{resource_id}/trigger-preference", status_code=204)
@translate_resource_errors
async def put_skill_trigger_preference(
    resource_id: str,
    body: SkillTriggerPreferenceUpsert,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> Response:
    """Upsert the caller's own trigger preference for one Skill (#121).

    Configuring a preference is not an activation and grants no rights: the
    Skill must be visible to the caller (USE authorization, read parity with
    the catalog), and the preference only ever feeds Server-side matching that
    re-validates visibility, published availability, and the dependency
    closure at Run preparation. It never touches the Skill's content.
    """
    from app.gateway.skill_trigger import (
        MAX_PREFERENCES_PER_USER,
        SkillTriggerPreferenceRepository,
        validate_preference_document,
    )

    keywords, applicable_agent_ids, priority = validate_preference_document(
        keywords=body.keywords,
        applicable_agent_ids=body.applicable_agent_ids,
        priority=body.priority,
    )
    user_id = str(current_user.id)
    async with _factory()() as session:
        service = ResourceService(session, _resource_actor(current_user))
        resource = await service.resolve_for_use(resource_id)
        if resource.type != "skill":
            raise ResourceConflict("Skill trigger preferences apply to Skill resources only")
        repository = SkillTriggerPreferenceRepository(_factory)
        existing = await repository.get(user_id, resource.id)
        if existing is None and await repository.count(user_id) >= MAX_PREFERENCES_PER_USER:
            raise ResourceConflict(f"At most {MAX_PREFERENCES_PER_USER} Skill trigger preferences per account")
        await repository.upsert(
            user_id,
            resource.id,
            enabled=body.enabled,
            keywords=keywords,
            always_inject=body.always_inject,
            applicable_agent_ids=applicable_agent_ids,
            priority=priority,
        )
        await session.commit()
    await record_audit(
        user_id,
        "skill_trigger_preference_updated",
        "skill",
        resource.id,
        {
            "enabled": body.enabled,
            "keywords": keywords,
            "always_inject": body.always_inject,
            "applicable_agent_ids": applicable_agent_ids,
            "priority": priority,
        },
    )
    return Response(status_code=204)


@router.delete("/skills/{resource_id}/trigger-preference", status_code=204)
@translate_resource_errors
async def delete_skill_trigger_preference(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> Response:
    """Remove the caller's own trigger preference for one Skill (#121); idempotent."""

    from app.gateway.skill_trigger import SkillTriggerPreferenceRepository

    user_id = str(current_user.id)
    removed = await SkillTriggerPreferenceRepository(_factory).delete(user_id, resource_id)
    if removed:
        await record_audit(user_id, "skill_trigger_preference_removed", "skill", resource_id, {})
    return Response(status_code=204)


@router.post("", status_code=201)
@translate_resource_errors
async def create_resource(
    body: ResourceCreateRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        try:
            resource = await ResourceService(
                session,
                _resource_actor(current_user),
            ).create_resource(
                resource_type=body.type,
                slug=body.slug,
                display_name=body.display_name,
                storage_kind=body.storage_kind,
            )
            await session.commit()
        except IntegrityError as exc:
            await session.rollback()
            message = str(exc.orig or exc).lower()
            if "uq_resources_type_owner_slug" not in message and "resources.type, resources.owner_id, resources.slug" not in message:
                raise
            raise ResourceConflict(f"A {body.type} with slug '{body.slug}' already exists for this owner") from exc
        await record_audit(
            str(current_user.id),
            "resource_created",
            resource.type,
            resource.id,
            {"slug": resource.slug, "visibility": resource.visibility},
        )
        payload = _resource_payload(resource, current_user=current_user)
        if resource.type == "knowledge_base":
            binding = await session.get(knowledge_models.KnowledgeBase, resource.id)
            if binding is not None:
                payload.update(
                    knowledge_initialization_status=binding.initialization_status,
                    knowledge_initialization_error=binding.initialization_error,
                    knowledge_document_count=0,
                )
        return payload


@router.get("/{resource_id}/knowledge")
@translate_resource_errors
async def get_knowledge_binding(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        binding = await ResourceService(session, _resource_actor(current_user)).get_knowledge_binding(resource_id)
        return {
            "resource_id": binding.resource_id,
            "provider_type": binding.provider_type,
            "bound": binding.provider_dataset_id is not None,
            "sync_status": binding.sync_status,
            "initialization_status": binding.initialization_status,
            "initialization_error": binding.initialization_error,
        }


@router.get("/{resource_id}/documents")
@translate_resource_errors
async def list_knowledge_documents(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.list_documents(_resource_actor(current_user), resource_id)


@router.post("/{resource_id}/documents", status_code=201)
@translate_resource_errors
async def upload_knowledge_document(
    resource_id: str,
    file: UploadFile = File(...),
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.upload_document(_resource_actor(current_user), resource_id, file)


@router.get("/{resource_id}/documents/{document_id}")
@translate_resource_errors
async def get_knowledge_document(
    resource_id: str,
    document_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.get_document(_resource_actor(current_user), resource_id, document_id)


@router.patch("/{resource_id}/documents/{document_id}")
@translate_resource_errors
async def update_knowledge_document(
    resource_id: str,
    document_id: str,
    body: KnowledgeDocumentUpdateRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.update_document(
        _resource_actor(current_user),
        resource_id,
        document_id,
        title=body.title,
        metadata=body.metadata,
    )


@router.post("/{resource_id}/documents/{document_id}/retry")
@translate_resource_errors
async def retry_knowledge_document(
    resource_id: str,
    document_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.request_document_retry(_resource_actor(current_user), resource_id, document_id)


@router.post("/{resource_id}/documents/{document_id}/rebuild-index")
@translate_resource_errors
async def rebuild_knowledge_document_index(
    resource_id: str,
    document_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.request_document_rebuild(_resource_actor(current_user), resource_id, document_id)


@router.delete("/{resource_id}/documents/{document_id}")
@translate_resource_errors
async def delete_knowledge_document(
    resource_id: str,
    document_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.request_document_delete(_resource_actor(current_user), resource_id, document_id)


@router.post("/{resource_id}/knowledge-revisions", status_code=201)
@translate_resource_errors
async def create_knowledge_revision(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.create_revision(_resource_actor(current_user), resource_id)


@router.post("/{resource_id}/knowledge-revisions/{revision_id}/prepare")
@translate_resource_errors
async def prepare_knowledge_revision(
    resource_id: str,
    revision_id: str,
    background_tasks: BackgroundTasks,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Prepare an isolated candidate index without changing the published pointer."""
    return await knowledge.prepare_revision(
        _resource_actor(current_user),
        resource_id,
        revision_id,
        schedule=background_tasks.add_task,
    )


@router.get("/{resource_id}/knowledge-revisions")
@translate_resource_errors
async def list_knowledge_revisions(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.list_revisions(_resource_actor(current_user), resource_id)


@router.get("/{resource_id}/knowledge-revisions/{revision_id}")
@translate_resource_errors
async def get_knowledge_revision(
    resource_id: str,
    revision_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.get_revision(_resource_actor(current_user), resource_id, revision_id)


@router.post("/{resource_id}/knowledge-revisions/{revision_id}/publish")
@translate_resource_errors
async def publish_knowledge_revision(
    resource_id: str,
    revision_id: str,
    background_tasks: BackgroundTasks,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.publish_revision(
        _resource_actor(current_user),
        resource_id,
        revision_id,
        schedule=background_tasks.add_task,
    )


@router.post("/{resource_id}/knowledge-revisions/local-imports", status_code=201)
@translate_resource_errors
async def register_knowledge_local_import(
    resource_id: str,
    body: LocalImportRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Register one explicit Desktop local import as an immutable draft revision (#112).

    The device keeps the original files and its index; only document
    identities, sizes, MIME types, and content hashes reach the platform, so
    the frozen manifest is the governance record for a KB that never uploads.
    """
    return await knowledge.register_local_import(
        _resource_actor(current_user),
        resource_id,
        documents=[document.model_dump() for document in body.documents],
        device_id=body.device_id,
    )


@router.post("/{resource_id}/knowledge-revisions/{revision_id}/activate-local")
@translate_resource_errors
async def activate_knowledge_local_revision(
    resource_id: str,
    revision_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Anchor a device-local KnowledgeBase on one registered local import (#113).

    Activation moves only the LIVE pointer so Run closure resolution can
    freeze this revision; the device keeps the original files and no provider
    dataset is created. A KB without an activated local revision stays
    un-runnable instead of falling back to current device content.
    """
    return await knowledge.activate_local_revision(_resource_actor(current_user), resource_id, revision_id)


@router.get("/{resource_id}/knowledge-revisions/{revision_id}/local-publication/preview")
@translate_resource_errors
async def preview_knowledge_local_publication(
    resource_id: str,
    revision_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Explain where an explicit publication would upload, before any upload (#115).

    Read-only: the frozen document identities and the destination server copy
    are described, but nothing is created and no content leaves the device
    until the owner explicitly confirms the publication.
    """
    return await knowledge.preview_local_publication(_resource_actor(current_user), resource_id, revision_id)


@router.post("/{resource_id}/knowledge-revisions/{revision_id}/local-publication")
@translate_resource_errors
async def confirm_knowledge_local_publication(
    resource_id: str,
    revision_id: str,
    body: LocalPublicationConfirmRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Explicitly confirm the server-side publication of one local revision (#115).

    A call without ``confirmed=true`` is refused as a fixed category and
    creates nothing: an unconfirmed preview never uploads the library and
    never fabricates a published state. With confirmation, the private server
    copy is created (idempotently) and the device KB stays untouched.
    """
    return await knowledge.confirm_local_publication(
        _resource_actor(current_user),
        resource_id,
        revision_id,
        confirmed=body.confirmed,
    )


@router.post("/{resource_id}/knowledge-revisions/{revision_id}/local-publication/complete")
@translate_resource_errors
async def complete_knowledge_local_publication(
    resource_id: str,
    revision_id: str,
    background_tasks: BackgroundTasks,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Verify uploaded content against the frozen manifest and publish the copy (#115).

    Content reaches the copy only through the platform's own document upload
    endpoint; completion re-checks every hash against the frozen manifest,
    freezes the copy's revision with the managed-origin provenance, and runs
    the standard provider build. The source KB's revisions and LIVE pointer
    are never modified.
    """
    return await knowledge.complete_local_publication(
        _resource_actor(current_user),
        resource_id,
        revision_id,
        schedule=background_tasks.add_task,
    )


@router.get("/{resource_id}/knowledge-revisions/{revision_id}/local-publication")
@translate_resource_errors
async def get_knowledge_local_publication(
    resource_id: str,
    revision_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Publication status, permission, and failure visibility for one revision (#115).

    The state is derived from the copy resource on every read, so an
    interrupted upload, a failed build, and the copy's current visibility are
    always current. There is no auto two-way sync to report: later device
    revisions only ever publish as new explicit publications.
    """
    return await knowledge.get_local_publication(_resource_actor(current_user), resource_id, revision_id)


@router.post("/{resource_id}/knowledge-revisions/{revision_id}/graph")
@translate_resource_errors
async def generate_knowledge_revision_graph(
    resource_id: str,
    revision_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Orchestrate controlled graph generation for one frozen revision (#116).

    Every model call runs on the Server's own configuration; a device-local
    revision's material is requested one frozen document at a time through
    the authorized broker dispatch, so the device never bulk-uploads its
    library. Each document records its own success or fixed-category failure.
    """
    return await knowledge.generate_graph(_resource_actor(current_user), resource_id, revision_id)


@router.get("/{resource_id}/knowledge-revisions/{revision_id}/graph")
@translate_resource_errors
async def get_knowledge_revision_graph(
    resource_id: str,
    revision_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Read one revision's controlled graph with its sources and status (#116).

    Entities, relations, and document sources are bound to the frozen
    KB/Revision identity and the caller's visibility: a caller without
    access reads a 404, and another revision's graph never bleeds in.
    """
    return await knowledge.graph_view(_resource_actor(current_user), resource_id, revision_id)


@router.post("/{resource_id}/knowledge-revisions/{revision_id}/graph/query")
@translate_resource_errors
async def query_knowledge_revision_graph(
    resource_id: str,
    revision_id: str,
    body: KnowledgeGraphQueryRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Retrieve entities and relations inside the selected document scope (#117).

    The selected ids must be frozen in this revision — anything else is a
    refused scope, not a widened query. Visibility is the KB's own, exactly
    like knowledge retrieval: no tag filter or label stands in for
    authorization, and every result row names its frozen document source.
    """
    return await knowledge.graph_query(_resource_actor(current_user), resource_id, revision_id, body.document_ids, body.query)


@router.post("/{resource_id}/knowledge-revisions/{revision_id}/graph/ask")
@translate_resource_errors
async def ask_knowledge_revision_graph(
    resource_id: str,
    revision_id: str,
    body: KnowledgeGraphAskRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Answer one question strictly from the selected frozen documents (#117).

    Material is read through the same execution chain as graph generation
    and the model call is the Server's own. A gapped scope — missing
    material, an unavailable device, a partial failure — refuses with
    per-document fixed categories and never reaches the model, so no
    unfounded conclusion forms.
    """
    return await knowledge.graph_ask(_resource_actor(current_user), resource_id, revision_id, body.document_ids, body.question)


@router.post("/{resource_id}/knowledge-revisions/{revision_id}/wiki")
@translate_resource_errors
async def generate_knowledge_revision_wiki(
    resource_id: str,
    revision_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Orchestrate controlled wiki generation for one frozen revision (#118).

    Every model call runs on the Server's own configuration; a device-local
    revision's material is requested one frozen document at a time through
    the authorized broker dispatch, so the device never bulk-uploads its
    library. Each page records its own outcome — completed, skipped with its
    fixed category, or failed — and the frozen revision itself is never
    modified, so a retry cannot override the Run's frozen basis.
    """
    return await knowledge.generate_wiki(_resource_actor(current_user), resource_id, revision_id)


@router.get("/{resource_id}/knowledge-revisions/{revision_id}/wiki")
@translate_resource_errors
async def get_knowledge_revision_wiki(
    resource_id: str,
    revision_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Read one revision's wiki page list with its progress and sources (#118).

    Pages are bound to the frozen KB/Revision identity and the caller's
    visibility: a caller without access reads a 404, another revision's
    pages never bleed in, and progress, skips, and partial failures are
    honest per-page records.
    """
    return await knowledge.wiki_view(_resource_actor(current_user), resource_id, revision_id)


@router.get("/{resource_id}/knowledge-revisions/{revision_id}/wiki/pages/{document_id}")
@translate_resource_errors
async def get_knowledge_revision_wiki_page(
    resource_id: str,
    revision_id: str,
    document_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Read one wiki page with its body and frozen source binding (#118).

    The document id must be frozen in this revision — anything else reads as
    not-found, so an unauthorized or out-of-scope page never leaks a title
    or a body. A skipped or failed page names its fixed category instead of
    a body.
    """
    return await knowledge.wiki_page(_resource_actor(current_user), resource_id, revision_id, document_id)


@router.get("/{resource_id}/knowledge-revisions/{revision_id}/wiki/navigation")
@translate_resource_errors
async def get_knowledge_revision_wiki_navigation(
    resource_id: str,
    revision_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    """Read one revision's wiki index with links, backlinks, and graph (#119).

    A read-only navigation projection of artifacts that already exist for
    exactly this frozen revision: the #118 page list, the links its completed
    bodies declare (resolved only inside this revision's manifest, so a
    missing target stays an explicit missing entry), the inverted backlinks,
    and the #116 graph rows as the association graph. Visibility is the KB's
    own — a caller without access reads a 404, and no other revision's or
    account's titles, links, or relations can appear here.
    """
    return await knowledge.wiki_navigation(_resource_actor(current_user), resource_id, revision_id)


@router.get("/{resource_id}/knowledge-scope")
@translate_resource_errors
async def get_agent_knowledge_scope(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """The caller-authorized KB sources behind one Agent (#114).

    The Web selection surface reads this to offer exactly what a Run would
    bind for this caller: server provider KBs and the caller's own device
    KBs with live availability. Authorization and freeze are the Run's own
    closure resolution; a selection made against this view rides
    ``runtime_knowledge_scope`` and can only narrow the frozen scope.
    """
    from app.gateway.hybrid_knowledge import knowledge_scope_view

    async with _factory()() as session:
        return await knowledge_scope_view(session, _resource_actor(current_user), resource_id)


@router.post("/{resource_id}/eval-cases", status_code=201)
@translate_resource_errors
async def create_eval_case(
    resource_id: str,
    body: EvalCaseCreateRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.create_eval_case(
        _resource_actor(current_user),
        resource_id,
        question=body.question,
        expected_document_ids=body.expected_document_ids,
        tags=body.tags,
    )


@router.get("/{resource_id}/eval-cases")
@translate_resource_errors
async def list_eval_cases(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.list_eval_cases(_resource_actor(current_user), resource_id)


@router.get("/{resource_id}/eval-cases/revisions/{revision_id}/applicability")
@translate_resource_errors
async def get_eval_case_revision_applicability(
    resource_id: str,
    revision_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.eval_case_revision_applicability(_resource_actor(current_user), resource_id, revision_id)


@router.get("/{resource_id}/eval-cases/{case_id}")
@translate_resource_errors
async def get_eval_case(
    resource_id: str,
    case_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.get_eval_case(_resource_actor(current_user), resource_id, case_id)


@router.patch("/{resource_id}/eval-cases/{case_id}")
@translate_resource_errors
async def update_eval_case(
    resource_id: str,
    case_id: str,
    body: EvalCaseUpdateRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.update_eval_case(
        _resource_actor(current_user),
        resource_id,
        case_id,
        question=body.question,
        expected_document_ids=body.expected_document_ids,
        tags=body.tags,
    )


@router.delete("/{resource_id}/eval-cases/{case_id}", status_code=204)
@translate_resource_errors
async def delete_eval_case(
    resource_id: str,
    case_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> Response:
    """Delete one knowledge regression case."""
    await knowledge.delete_eval_case(_resource_actor(current_user), resource_id, case_id)
    return Response(status_code=204)


@router.put("/{resource_id}/knowledge-draft")
@translate_resource_errors
async def save_knowledge_draft(
    resource_id: str,
    body: KnowledgeDraftRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        draft = await ResourcePublisher(
            ResourceService(session, _resource_actor(current_user)),
            ResourceStorage(get_paths().base_dir),
        ).save_database_draft(
            resource_id,
            content=body.content,
            expected_revision=body.expected_revision,
        )
        return {
            "resource_id": draft.resource_id,
            "revision": draft.revision,
            "content_hash": draft.content_hash,
        }


@router.post("/{resource_id}/knowledge/initialize", status_code=202)
@translate_resource_errors
async def initialize_knowledge(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
    knowledge: KnowledgeFacade = Depends(knowledge_facade),
) -> dict[str, Any]:
    return await knowledge.request_initialization(_resource_actor(current_user), resource_id)


@router.post("/{resource_id}/knowledge", status_code=200)
@translate_resource_errors
async def bind_knowledge_dataset(
    resource_id: str,
    body: KnowledgeBindingRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        binding = await ResourceService(session, _resource_actor(current_user)).bind_knowledge_dataset(
            resource_id,
            provider_dataset_id=body.provider_dataset_id,
            provider_type=body.provider_type,
        )
        await session.commit()
        await record_audit(
            str(current_user.id),
            "knowledge_dataset_bound",
            "knowledge_base",
            resource_id,
            {"provider_type": binding.provider_type, "bound": True},
        )
        return {
            "resource_id": binding.resource_id,
            "provider_type": binding.provider_type,
            "bound": True,
            "sync_status": binding.sync_status,
        }


@router.delete("/{resource_id}/knowledge", status_code=200)
@translate_resource_errors
async def unbind_knowledge_dataset(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        binding = await ResourceService(session, _resource_actor(current_user)).unbind_knowledge_dataset(resource_id)
        await session.commit()
        await record_audit(
            str(current_user.id),
            "knowledge_dataset_unbound",
            "knowledge_base",
            resource_id,
            {"provider_type": binding.provider_type, "bound": False},
        )
        return {
            "resource_id": binding.resource_id,
            "provider_type": binding.provider_type,
            "bound": False,
            "sync_status": binding.sync_status,
        }


@router.get("/aliases/{resource_type}/{slug}")
@translate_resource_errors
async def resolve_resource_alias(
    resource_type: str,
    slug: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        resource = await ResourceService(session, _resource_actor(current_user)).resolve_legacy_alias(
            resource_type,
            slug,
        )
        return _resource_payload(resource, current_user=current_user)


@router.get("/{resource_id}")
@translate_resource_errors
async def get_resource(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        service = ResourceService(session, _resource_actor(current_user))
        resource = await service.get_visible(resource_id)
        dependency_rows = await service.list_dependencies(resource_id)
        favorites = await _favorite_ids(session, str(current_user.id), [resource.id])
        payload = {
            **_resource_payload(
                resource,
                current_user=current_user,
                is_favorited=resource.id in favorites,
            ),
            "description": await asyncio.to_thread(
                _skill_description,
                resource,
                ResourceStorage(get_paths().base_dir),
            ),
            "dependencies": [
                {
                    "resource_id": target.id,
                    "type": target.type,
                    "slug": target.slug,
                    "display_name": target.display_name,
                    "dependency_mode": dependency.dependency_mode or "live",
                    "revision_id": dependency.revision_id,
                    "required": dependency.required is not False,
                    "purpose": dependency.purpose,
                }
                for dependency, target in dependency_rows
            ],
        }
        if resource.type == "knowledge_base":
            binding = await session.get(knowledge_models.KnowledgeBase, resource.id)
            if binding is not None:
                count = await session.scalar(
                    select(func.count())
                    .select_from(knowledge_models.KnowledgeDocument)
                    .where(
                        knowledge_models.KnowledgeDocument.resource_id == resource.id,
                        knowledge_models.KnowledgeDocument.status != "deleted",
                    )
                )
                payload.update(
                    knowledge_initialization_status=binding.initialization_status,
                    knowledge_initialization_error=binding.initialization_error,
                    knowledge_document_count=int(count or 0),
                )
        return payload


@router.get("/{resource_id}/dependencies")
@translate_resource_errors
async def get_resource_dependencies(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        rows = await ResourceService(session, _resource_actor(current_user)).list_dependencies(resource_id)
        return {
            "resource_id": resource_id,
            "dependencies": [
                {
                    "resource_id": target.id,
                    "type": target.type,
                    "slug": target.slug,
                    "display_name": target.display_name,
                    "dependency_mode": dependency.dependency_mode or "live",
                    "revision_id": dependency.revision_id,
                    "required": dependency.required is not False,
                    "purpose": dependency.purpose,
                }
                for dependency, target in rows
            ],
        }


@router.get("/{resource_id}/versions")
@translate_resource_errors
async def list_resource_versions(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """List published revisions visible to the caller for PINNED selection."""
    async with _factory()() as session:
        service = ResourceService(session, _resource_actor(current_user))
        await service.get_visible(resource_id)
        versions = list((await session.execute(select(ResourceVersion).where(ResourceVersion.resource_id == resource_id).order_by(ResourceVersion.version.desc()))).scalars())
        return {"resource_id": resource_id, "versions": [_version_payload(version) for version in versions]}


@router.get("/{resource_id}/published")
@translate_resource_errors
async def get_published_resource(
    resource_id: str,
    version: int | None = Query(default=None, ge=1),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        service = ResourceService(session, _resource_actor(current_user))
        resource = await service.get_visible(resource_id)
        published = await service.get_published_content(resource_id, version=version)
        dependency_rows = await service.list_dependencies(resource_id)
        payload: dict[str, Any] = {
            "resource": _resource_payload(resource, current_user=current_user),
            "version": _version_payload(published),
            "content": published.content,
            "dependencies": [
                {
                    "resource_id": target.id,
                    "type": target.type,
                    "slug": target.slug,
                    "display_name": target.display_name,
                    "dependency_mode": dependency.dependency_mode or "live",
                    "revision_id": dependency.revision_id,
                    "required": dependency.required is not False,
                    "purpose": dependency.purpose,
                }
                for dependency, target in dependency_rows
            ],
        }
        if resource.type in {"workflow", "knowledge_base"}:
            payload["yaml_content"] = yaml.safe_dump(published.content, sort_keys=False, allow_unicode=True)
            return payload
        expected_key = f"{'skills' if resource.type == 'skill' else 'agents'}/{resource.id}/versions/{published.version}"
        if published.storage_key != expected_key:
            raise StorageValidationError("Published resource has an invalid storage key")
        storage = ResourceStorage(get_paths().base_dir)
        source = storage.resources_root / expected_key
        inspected = await asyncio.to_thread(storage.inspect_directory, resource.type, source)
        if inspected.content_hash != published.content_hash:
            raise StorageValidationError("Published resource content hash mismatch")
        if resource.type == "agent":
            config, soul = await asyncio.to_thread(
                load_validated_agent_definition,
                source,
                fallback_name=resource.slug,
            )
            payload["content"] = {"config": config.model_dump(mode="json"), "soul": soul}
        else:
            # Enterprise parser: the canonical Skill carries requires_internet
            # and the governance fields the payload below exposes.
            from app.agentplatform.resources.skill_parser import parse_skill_file
            from app.agentplatform.resources.skill_types import SkillCategory

            skill = await asyncio.to_thread(
                parse_skill_file,
                source / "SKILL.md",
                category=SkillCategory.CUSTOM,
                relative_path=Path(resource.id),
            )
            if skill is None:
                raise StorageValidationError("Published Skill definition is invalid")
            payload["content"] = {
                "name": skill.name,
                "description": skill.description,
                "description_zh": await asyncio.to_thread(
                    _skill_description_zh,
                    resource,
                    storage,
                ),
                "license": skill.license,
                "allowed_tools": skill.allowed_tools,
                "requires_internet": skill.requires_internet,
            }
            payload["skill_md"] = await asyncio.to_thread(
                (source / "SKILL.md").read_text,
                encoding="utf-8",
            )
        return payload


@router.get("/{resource_id}/export")
@translate_resource_errors
async def export_resource(
    resource_id: str,
    version: int | None = Query(default=None, ge=1),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> Response:
    async with _factory()() as session:
        service = ResourceService(session, _resource_actor(current_user))
        resource = await service.get_visible(resource_id)
        published = await service.get_published_content(resource_id, version=version)
        if resource.type in {"workflow", "knowledge_base"}:
            body = yaml.safe_dump(published.content, sort_keys=False, allow_unicode=True)
            return Response(
                body,
                media_type="application/yaml",
                headers={"Content-Disposition": f'attachment; filename="{resource.slug}-v{published.version}.yaml"'},
            )
        expected_key = f"{'skills' if resource.type == 'skill' else 'agents'}/{resource.id}/versions/{published.version}"
        if published.storage_key != expected_key:
            raise StorageValidationError("Published resource has an invalid storage key")
        source = ResourceStorage(get_paths().base_dir).resources_root / expected_key
        temporary = NamedTemporaryFile(suffix=".zip", delete=False)
        temporary_path = Path(temporary.name)
        temporary.close()
        try:
            await asyncio.to_thread(_archive_directory, source, temporary_path)
        except BaseException:
            temporary_path.unlink(missing_ok=True)
            raise
        return FileResponse(
            temporary_path,
            media_type="application/zip",
            filename=f"{resource.slug}-v{published.version}.zip",
            background=BackgroundTask(temporary_path.unlink, missing_ok=True),
        )


@router.put("/{resource_id}/workflow-draft")
@translate_resource_errors
async def save_workflow_draft(
    resource_id: str,
    body: WorkflowDraftRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    content = body.content
    if isinstance(content, str):
        content = yaml.safe_load(content)
        if not isinstance(content, dict):
            raise ValueError("Workflow draft must contain a mapping")
    async with _factory()() as session:
        service = ResourceService(session, _resource_actor(current_user))
        workflow = parse_workflow_v2(yaml.safe_dump(content, sort_keys=False, allow_unicode=True))
        dependencies: list[str] = []
        for node in workflow.nodes:
            if node.type != "action" or node.action is None or node.action.kind != "agent":
                continue
            identity = node.action.name
            target = await session.get(Resource, identity)
            if target is None:
                target = await service.resolve_legacy_alias("agent", identity)
            if target.type != "agent":
                raise ValueError(f"Workflow dependency {identity} is not an Agent")
            node.action.name = target.id
            dependencies.append(target.id)
        dependencies = list(dict.fromkeys(dependencies))
        dependencies.extend(item.model_dump() for item in body.dependencies if item.resource_id not in dependencies)
        content = workflow.model_dump(mode="json", by_alias=True)
        await service.replace_dependencies(resource_id, dependencies)
        draft = await ResourcePublisher(service, ResourceStorage(get_paths().base_dir)).save_database_draft(
            resource_id,
            content=content,
            expected_revision=body.expected_revision,
        )
        return {
            "resource_id": draft.resource_id,
            "revision": draft.revision,
            "content_hash": draft.content_hash,
        }


@router.put("/{resource_id}/agent-draft")
@translate_resource_errors
async def save_agent_draft(
    resource_id: str,
    body: AgentDraftRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    with TemporaryDirectory(prefix="ideer-agent-draft-") as temporary:
        source = Path(temporary)
        async with _factory()() as session:
            service = ResourceService(session, _resource_actor(current_user))
            resource = await service.get_visible(resource_id)
            if resource.type != "agent" or resource.storage_kind != "filesystem":
                raise ValueError("Only filesystem-backed Agent resources accept Agent drafts")
            dependencies: list[str] = []
            skills = body.config.get("skills")
            if skills is not None:
                if not isinstance(skills, list) or not all(isinstance(item, str) and item for item in skills):
                    raise ValueError("Agent skills must be a list of resource UUIDs or aliases")
                for identity in skills:
                    target = await session.get(Resource, identity)
                    if target is None:
                        target = await service.resolve_legacy_alias("skill", identity)
                    if target.type != "skill":
                        raise ValueError(f"Agent dependency {identity} is not a Skill")
                    dependencies.append(target.id)
            skill_dependencies = list(dict.fromkeys(dependencies))
            knowledge_dependencies = [item.model_dump() for item in body.knowledge_dependencies if item.resource_id not in skill_dependencies]
            config = dict(body.config)
            if skills is not None:
                config["skills"] = skill_dependencies
            await asyncio.to_thread(
                write_agent_draft_source,
                source,
                slug=resource.slug,
                config=config,
                soul=body.soul,
            )
            await service.replace_dependencies(resource.id, [*skill_dependencies, *knowledge_dependencies])
            draft = await ResourcePublisher(
                service,
                ResourceStorage(get_paths().base_dir),
            ).save_filesystem_draft(
                resource.id,
                source_dir=source,
                expected_revision=body.expected_revision,
            )
            return {
                "resource_id": draft.resource_id,
                "revision": draft.revision,
                "content_hash": draft.content_hash,
            }


@router.put("/{resource_id}/skill-draft")
@translate_resource_errors
async def save_skill_draft(
    resource_id: str,
    body: SkillDraftRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """Save only SKILL.md while carrying the published resource attachments forward."""
    with TemporaryDirectory(prefix="ideer-skill-draft-") as temporary:
        source = Path(temporary)
        async with _factory()() as session:
            service = ResourceService(session, _resource_actor(current_user))
            resource = await service.get_visible(resource_id)
            service.assert_modify(resource)
            if resource.type != "skill" or resource.storage_kind != "filesystem":
                raise ValueError("Only filesystem-backed Skill resources accept Skill drafts")
            published = await service.get_published_content(resource.id)
            storage = ResourceStorage(get_paths().base_dir)
            published_dir = storage.resources_root / published.storage_key
            await asyncio.to_thread(
                shutil.copytree,
                published_dir,
                source,
                dirs_exist_ok=True,
                copy_function=shutil.copyfile,
            )
            (source / "SKILL.md").write_text(body.content, encoding="utf-8")
            valid, message, _name = await asyncio.to_thread(_validate_skill_frontmatter, source)
            if not valid:
                raise ValueError(message)
            draft = await ResourcePublisher(service, storage).save_filesystem_draft(
                resource.id,
                source_dir=source,
                expected_revision=body.expected_revision,
            )
            return {
                "resource_id": draft.resource_id,
                "revision": draft.revision,
                "content_hash": draft.content_hash,
            }


@router.put("/{resource_id}/archive-draft")
@translate_resource_errors
async def save_archive_draft(
    resource_id: str,
    archive: UploadFile = File(...),
    expected_revision: int = Query(ge=0),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    storage = ResourceStorage(get_paths().base_dir)
    temporary_path: Path | None = None
    try:
        with NamedTemporaryFile(suffix=".zip", delete=False) as temporary:
            temporary_path = Path(temporary.name)
            total = 0
            while chunk := await archive.read(1024 * 1024):
                total += len(chunk)
                if total > storage.limits.max_archive_bytes:
                    raise StorageValidationError("Archive exceeds compressed size limit")
                temporary.write(chunk)
        async with _factory()() as session:
            draft = await ResourcePublisher(
                ResourceService(session, _resource_actor(current_user)),
                storage,
            ).save_archive_draft(
                resource_id,
                archive_path=temporary_path,
                expected_revision=expected_revision,
            )
            return {
                "resource_id": draft.resource_id,
                "revision": draft.revision,
                "content_hash": draft.content_hash,
            }
    finally:
        await archive.close()
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


@router.post("/{resource_id}/publish")
@translate_resource_errors
async def publish_resource(
    resource_id: str,
    body: PublishRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        service = ResourceService(session, _resource_actor(current_user))
        resource = await service.get_visible(resource_id)
        publisher = ResourcePublisher(service, ResourceStorage(get_paths().base_dir))
        if resource.storage_kind == "database":
            version = await publisher.publish_database(
                resource_id,
                expected_draft_revision=body.expected_draft_revision,
                scan_result=body.scan_result,
            )
        else:
            version = await publisher.publish_filesystem(
                resource_id,
                expected_draft_revision=body.expected_draft_revision,
                scan_result=body.scan_result,
            )
        await record_audit(
            str(current_user.id),
            "resource_published",
            resource.type,
            resource.id,
            {
                "version": version.version,
                "content_hash": version.content_hash,
            },
        )
        return _version_payload(version)


@router.put("/{resource_id}/dependencies")
@translate_resource_errors
async def replace_dependencies(
    resource_id: str,
    body: DependencyRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        declarations = body.dependencies if body.dependencies is not None else body.resource_ids
        dependencies = await ResourceService(session, _resource_actor(current_user)).replace_dependencies(
            resource_id,
            [item.model_dump() if isinstance(item, DependencyDeclarationRequest) else item for item in declarations],
        )
        await session.commit()
        return {
            "resource_id": resource_id,
            "resource_ids": [item.target_resource_id for item in dependencies],
            "dependencies": [
                {
                    "resource_id": item.target_resource_id,
                    "dependency_mode": item.dependency_mode or "live",
                    "revision_id": item.revision_id,
                    "required": item.required is not False,
                    "purpose": item.purpose,
                }
                for item in dependencies
            ],
        }


@router.post("/{resource_id}/fork", status_code=201)
@translate_resource_errors
async def fork_resource(
    resource_id: str,
    body: ForkRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        resource = await ResourcePublisher(
            ResourceService(session, _resource_actor(current_user)),
            ResourceStorage(get_paths().base_dir),
        ).fork(
            resource_id,
            slug=body.slug,
            display_name=body.display_name,
        )
        await record_audit(
            str(current_user.id),
            "resource_forked",
            resource.type,
            resource.id,
            {"source_resource_id": resource_id, "version": resource.latest_version},
        )
        return _resource_payload(resource, current_user=current_user)


@router.post("/{resource_id}/visibility-applications", status_code=201)
@translate_resource_errors
async def request_visibility(
    resource_id: str,
    body: VisibilityApplicationRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        application = await ResourceService(session, _resource_actor(current_user)).request_visibility(
            resource_id,
            target_visibility=body.target_visibility,
            scope_department_id=(body.scope_department_id or (str(current_user.department_id) if body.target_visibility == "department" and current_user.department_id is not None else None)),
            reason=body.reason,
        )
        await session.commit()
        await record_audit(
            str(current_user.id),
            "resource_visibility_requested",
            application.resource_type,
            resource_id,
            {
                "application_id": application.id,
                "target_visibility": application.target_visibility,
                "requested_version": application.requested_version,
                "requested_hash": application.requested_hash,
            },
        )
        return _visibility_application_payload(application)


@router.get("/{resource_id}/visibility-impact")
@translate_resource_errors
async def get_visibility_impact(
    resource_id: str,
    target_visibility: str = Query(pattern="^(private|department|public)$"),
    scope_department_id: str | None = Query(default=None),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        return await ResourceService(session, _resource_actor(current_user)).visibility_reduction_impact(
            resource_id,
            target_visibility,
            scope_department_id=scope_department_id,
        )


@router.put("/{resource_id}/visibility")
@translate_resource_errors
async def change_visibility(
    resource_id: str,
    body: VisibilityRequest,
    cascade: bool = Query(default=False),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        resource = await ResourceService(session, _resource_actor(current_user)).change_visibility(
            resource_id,
            body.visibility,
            scope_department_id=body.scope_department_id,
            cascade=cascade,
        )
        await session.commit()
        await record_audit(
            str(current_user.id),
            "resource_visibility_changed",
            resource.type,
            resource.id,
            {
                "visibility": resource.visibility,
                "scope_department_id": resource.scope_department_id,
                "authz_revision": resource.authz_revision,
                "cascade": cascade,
            },
        )
        return _resource_payload(resource, current_user=current_user)


@router.post("/{resource_id}/archive")
@translate_resource_errors
async def archive_resource(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        resource = await ResourceService(session, _resource_actor(current_user)).archive(resource_id)
        await session.commit()
        await record_audit(
            str(current_user.id),
            "resource_archived",
            resource.type,
            resource.id,
        )
        return _resource_payload(resource, current_user=current_user)


@router.post("/{resource_id}/suspend")
@translate_resource_errors
async def suspend_resource(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        resource = await ResourceService(session, _resource_actor(current_user)).suspend(resource_id)
        await session.commit()
        await record_audit(
            str(current_user.id),
            "resource_suspended",
            resource.type,
            resource.id,
            {"authz_revision": resource.authz_revision},
        )
        return _resource_payload(resource, current_user=current_user)


@router.post("/{resource_id}/restore")
@translate_resource_errors
async def restore_resource(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        resource = await ResourceService(session, _resource_actor(current_user)).restore(resource_id)
        await session.commit()
        await record_audit(
            str(current_user.id),
            "resource_restored",
            resource.type,
            resource.id,
            {"authz_revision": resource.authz_revision},
        )
        return _resource_payload(resource, current_user=current_user)


@router.post("/{resource_id}/transfer")
@translate_resource_errors
async def transfer_resource(
    resource_id: str,
    body: TransferRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        resource = await ResourceService(session, _resource_actor(current_user)).transfer_owner(
            resource_id,
            body.target_owner_id,
            new_slug=body.new_slug,
        )
        await session.commit()
        await record_audit(
            str(current_user.id),
            "resource_transferred",
            resource.type,
            resource.id,
            {
                "target_owner_id": resource.owner_id,
                "slug": resource.slug,
                "visibility": resource.visibility,
            },
        )
        return _resource_payload(resource, current_user=current_user)


@router.post("/{resource_id}/favorite", status_code=204)
@translate_resource_errors
async def favorite_resource(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> None:
    async with _factory()() as session:
        await ResourceService(session, _resource_actor(current_user)).favorite(resource_id)
        await session.commit()


@router.delete("/{resource_id}/favorite", status_code=204)
@translate_resource_errors
async def unfavorite_resource(
    resource_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> None:
    async with _factory()() as session:
        await ResourceService(session, _resource_actor(current_user)).unfavorite(resource_id)
        await session.commit()


def _is_evidence_confirmation_pause(run: WorkflowV2RunRow) -> bool:
    """Whether the run is parked by the kernel's hybrid evidence intake.

    Graph-driven pauses carry a langgraph interrupt value; the kernel pause
    carries the ``evidence_confirmation`` interrupt payload written at
    creation time.
    """

    if run.status != "paused":
        return False
    interrupt = run.snapshot.get("interrupt") if isinstance(run.snapshot, dict) else None
    return isinstance(interrupt, list) and bool(interrupt) and isinstance(interrupt[0], dict) and interrupt[0].get("type") == INTERRUPT_TYPE


async def _resolve_launch_workflow(resource_id: str, actor) -> tuple[Resource, dict[str, Any] | None]:
    """RBAC-checked workflow lookup for the launch endpoints.

    Reuses the gateway's existing use-permission chain (``resolve_for_use``)
    — routing to the kernel must not bypass or weaken RBAC.  Returns the
    resource and its latest published definition (``None`` when the version
    has no readable content).
    """

    async with _factory()() as session:
        resource = await ResourceService(session, actor).resolve_for_use(resource_id)
        if resource.type != "workflow":
            raise ValueError("Resource is not a Workflow")
        version = (
            await session.execute(
                select(ResourceVersion).where(
                    ResourceVersion.resource_id == resource.id,
                    ResourceVersion.version == resource.latest_version,
                )
            )
        ).scalar_one_or_none()
        content = version.content if version is not None else None
        return resource, content if isinstance(content, dict) else None


def _kernel_launch_response(resource_id: str, result, model_name: str | None) -> dict[str, Any]:
    """Response payload for a kernel-routed launch: run identity plus the
    intake decision (missing-side information for the paused path)."""

    return {
        "run_id": result.run_id,
        "status": result.status,
        "workflow_resource_id": resource_id,
        "model_name": model_name,
        "evidence_mode": result.intake.evidence_mode,
        "missing_evidence_sides": list(result.intake.missing),
        "reason_code": result.reason_code,
    }


def _intake_rejection(exc: EvidenceIntakeRejected) -> HTTPException:
    """Double-missing evidence: 4xx with the reason code, no Run created."""

    sides = "、".join(exc.decision.missing)
    return HTTPException(
        422,
        detail={
            "code": exc.reason_code,
            "message": f"缺少全部证据侧（{sides}），无法发起归零工作流 Run；请至少提供一侧证据。",
            "missing_evidence_sides": list(exc.decision.missing),
        },
    )


@router.post("/{resource_id}/workflow-runs", status_code=201)
@translate_resource_errors
async def create_workflow_run(
    resource_id: str,
    body: WorkflowRunRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    runtime = get_app_config().workflow_runtime
    config = get_app_config()
    if body.model_name is not None and config.get_model_config(body.model_name) is None:
        raise HTTPException(400, f"Model {body.model_name!r} is not in the configured model allowlist")
    # evidence_mode is a derived system result, never a user input: drop any
    # client-supplied value so the definition's derived default applies.
    body.inputs.pop("evidence_mode", None)
    actor = _resource_actor(current_user)
    workflow, definition = await _resolve_launch_workflow(resource_id, actor)
    if definition is not None and definition.get("result_contract") is not None:
        # Contract-declared (fault-zeroing) workflow: the launch goes through
        # the shared kernel's canonical creation path — hybrid evidence
        # intake decides queue vs pause vs reject before any Run is usable.
        try:
            result = await FaultZeroingKernel(WorkflowV2Store(_factory())).start_run(
                workflow_name=workflow.slug,
                definition_version=workflow.latest_version,
                inputs=body.inputs,
                created_by=str(current_user.id),
                workflow_resource_id=resource_id,
                actor=actor,
                entry="workflow",
                model_name=body.model_name,
                user_concurrency=runtime.user_concurrency,
                department_concurrency=runtime.department_concurrency,
            )
        except EvidenceIntakeRejected as exc:
            raise _intake_rejection(exc) from exc
        except WorkflowConcurrencyExceeded as exc:
            raise HTTPException(429, str(exc)) from exc
        return _kernel_launch_response(resource_id, result, body.model_name)
    try:
        run = await WorkflowV2Store(_factory()).create_canonical_run(
            str(uuid.uuid4()),
            resource_id,
            body.inputs,
            actor,
            model_name=body.model_name,
            user_concurrency=runtime.user_concurrency,
            department_concurrency=runtime.department_concurrency,
        )
    except WorkflowConcurrencyExceeded as exc:
        raise HTTPException(429, str(exc)) from exc
    return {
        "run_id": run.run_id,
        "status": run.status,
        "workflow_resource_id": run.workflow_resource_id,
        "model_name": run.model_name,
    }


@router.post("/{resource_id}/workflow-runs/with-files", status_code=201)
@translate_resource_errors
async def create_workflow_run_with_files(
    resource_id: str,
    inputs: str = Form("{}"),
    model_name: str | None = Form(default=None),
    files: list[UploadFile] = File(default=[]),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    """Create a canonical Workflow Run with files private to its generated id."""
    try:
        submitted = json.loads(inputs)
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "inputs must be a JSON object") from exc
    if not isinstance(submitted, dict):
        raise HTTPException(400, "inputs must be a JSON object")
    protected = {"code_package_source", "code_package_id", "code_evidence_source", "code_analysis_source", "upload_dir"}
    if protected.intersection(submitted):
        raise HTTPException(400, "Code and upload paths are assigned by the server")
    if not files:
        raise HTTPException(400, "Attach at least one source ZIP or evidence file")
    if model_name is not None and get_app_config().get_model_config(model_name) is None:
        raise HTTPException(400, f"Model {model_name!r} is not in the configured model allowlist")

    actor = _resource_actor(current_user)
    async with _factory()() as session:
        resource = await ResourceService(session, actor).resolve_for_use(resource_id)
        if resource.type != "workflow":
            raise ValueError("Resource is not a Workflow")

    run_id = str(uuid.uuid4())
    user_id = str(current_user.id)
    source_manifest, _stored_names = await _store_workflow_run_files(run_id=run_id, user_id=user_id, files=files)
    if source_manifest is not None:
        submitted["code_package_source"] = source_manifest.source_virtual_path
        submitted["code_analysis_source"] = source_manifest.analysis_virtual_path
    submitted["upload_dir"] = "/mnt/user-data/uploads"
    # The evidence mode is a derived system result (Hybrid Evidence Intake):
    # a client-supplied value is overwritten, never honored.
    submitted["evidence_mode"] = assess_evidence_intake(
        problem_description=submitted.get("problem_description"),
        upload_dir=submitted.get("upload_dir"),
        code_package_source=submitted.get("code_package_source"),
    ).evidence_mode

    runtime = get_app_config().workflow_runtime
    workflow, definition = await _resolve_launch_workflow(resource_id, actor)
    if definition is not None and definition.get("result_contract") is not None:
        # Contract-declared (fault-zeroing) workflow: the launch goes through
        # the shared kernel's canonical creation path.  The kernel derives the
        # evidence mode itself from the three evidence fields, so the
        # pre-computed value above stays a plain-path concern only.
        kernel_inputs = {key: value for key, value in submitted.items() if key != "evidence_mode"}
        try:
            result = await FaultZeroingKernel(WorkflowV2Store(_factory())).start_run(
                workflow_name=workflow.slug,
                definition_version=workflow.latest_version,
                inputs=kernel_inputs,
                created_by=user_id,
                # The uploads and the code package were materialized under this
                # pre-generated id's workspace bucket; the kernel must create
                # the Run under the same id or the evidence is orphaned.
                run_id=run_id,
                workflow_resource_id=resource_id,
                actor=actor,
                entry="workflow",
                model_name=model_name,
                user_concurrency=runtime.user_concurrency,
                department_concurrency=runtime.department_concurrency,
            )
        except EvidenceIntakeRejected as exc:
            _cleanup_run_user_data(run_id, user_id)
            raise _intake_rejection(exc) from exc
        except Exception as exc:
            # Any failure after materialization leaves the pre-created upload
            # workspace behind: clean it first, then keep the established
            # error mapping (429 only for the concurrency limits).
            _cleanup_run_user_data(run_id, user_id)
            if isinstance(exc, WorkflowConcurrencyExceeded):
                raise HTTPException(429, str(exc)) from exc
            raise
        # Same response shape as the plain with-files path: the stored code
        # package manifest rides along so the upload flow can render it.
        response = _kernel_launch_response(resource_id, result, model_name)
        response["code_package"] = source_manifest.as_dict() if source_manifest is not None else None
        return response
    try:
        run = await WorkflowV2Store(_factory()).create_canonical_run(
            run_id,
            resource_id,
            submitted,
            actor,
            model_name=model_name,
            user_concurrency=runtime.user_concurrency,
            department_concurrency=runtime.department_concurrency,
        )
    except Exception:
        _cleanup_run_user_data(run_id, user_id)
        raise
    return {
        "run_id": run.run_id,
        "status": run.status,
        "workflow_resource_id": run.workflow_resource_id,
        "model_name": run.model_name,
        "code_package": source_manifest.as_dict() if source_manifest is not None else None,
    }


@router.get("/{resource_id}/workflow-runs")
@translate_resource_errors
async def list_canonical_workflow_runs(
    resource_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        resource = await ResourceService(session, _resource_actor(current_user)).get_visible(resource_id)
        if resource.type != "workflow":
            raise ValueError("Resource is not a Workflow")
        query = select(WorkflowV2RunRow).where(WorkflowV2RunRow.workflow_resource_id == resource_id)
        if current_user.role != UserRole.SUPER_ADMIN:
            query = query.where(WorkflowV2RunRow.created_by == str(current_user.id))
        total = int((await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one())
        runs = list((await session.execute(query.order_by(WorkflowV2RunRow.created_at.desc()).offset(offset).limit(limit))).scalars())
        return {
            "runs": [_run_payload(run, resource_id) for run in runs],
            "total": total,
            "offset": offset,
            "limit": limit,
        }


async def _get_canonical_run(
    resource_id: str,
    run_id: str,
    current_user: UserModel,
) -> WorkflowV2RunRow:
    async with _factory()() as session:
        resource = await ResourceService(session, _resource_actor(current_user)).get_visible(resource_id)
        if resource.type != "workflow":
            raise ValueError("Resource is not a Workflow")
        run = await session.get(WorkflowV2RunRow, run_id)
        if run is None or run.workflow_resource_id != resource_id or not _can_access_run(current_user, run):
            raise ResourceNotFound(f"Workflow Run {run_id} not found")
        return run


@router.get("/{resource_id}/workflow-runs/{run_id}")
@translate_resource_errors
async def get_canonical_workflow_run(
    resource_id: str,
    run_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    return _run_payload(await _get_canonical_run(resource_id, run_id, current_user), resource_id)


@router.get("/{resource_id}/workflow-runs/{run_id}/events")
@translate_resource_errors
async def stream_canonical_workflow_events(
    resource_id: str,
    run_id: str,
    after_seq: int = Query(default=0, ge=0),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> StreamingResponse:
    await _get_canonical_run(resource_id, run_id, current_user)

    return StreamingResponse(
        workflow_event_stream(WorkflowV2Store(_factory()), run_id, after_seq),
        media_type="text/event-stream",
    )


async def workflow_event_stream(
    store: WorkflowV2Store,
    run_id: str,
    after_seq: int,
    *,
    poll_seconds: float = 0.25,
) -> AsyncIterator[str]:
    """Replay and then tail the durable, run-local event sequence."""
    cursor = after_seq
    terminal = {"completed", "failed", "cancelled"}
    while True:
        events = await store.list_events(run_id, cursor)
        for event in events:
            cursor = event.seq
            yield f"id: {event.seq}\nevent: {event.event_type}\ndata: {json.dumps(event.payload, ensure_ascii=False)}\n\n"
        run = await store.get_run(run_id)
        if run is None or run.status in terminal:
            return
        await asyncio.sleep(poll_seconds)


def _run_write_roots(nodes: list[dict]) -> list[str]:
    """Collect every declared write root across a definition's nodes."""
    roots: list[str] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        action = node.get("action") or {}
        if not isinstance(action, dict):
            continue
        file_access = action.get("file_access") or {}
        if not isinstance(file_access, dict):
            continue
        roots.extend(file_access.get("write") or [])
    return roots


async def _run_definition(store: WorkflowV2Store, run) -> dict | None:
    """Resolve the definition a Run actually executed.

    Canonical Runs execute from the frozen resource snapshot taken at
    creation (the same closure the worker loads), so their definition is
    read from the resource catalog — the legacy workflow_definition_versions
    table never tracks resource versions. Legacy Runs fall back to the
    definition store, tolerating a missing exact version.
    """
    workflow_resource_id = getattr(run, "workflow_resource_id", None)
    if workflow_resource_id:
        async with store.session_factory() as session:
            snapshot = (
                await session.execute(
                    select(RunResourceSnapshot).where(
                        RunResourceSnapshot.run_id == run.run_id,
                        RunResourceSnapshot.resource_id == workflow_resource_id,
                    )
                )
            ).scalar_one_or_none()
            if snapshot is not None:
                version = (
                    await session.execute(
                        select(ResourceVersion).where(
                            ResourceVersion.resource_id == workflow_resource_id,
                            ResourceVersion.version == snapshot.version,
                        )
                    )
                ).scalar_one_or_none()
                if version is not None and isinstance(version.content, dict):
                    return version.content
    definition = await store.get_definition(run.workflow_name, run.definition_version)
    if definition is None:
        definition = await store.get_latest_definition(run.workflow_name)
    if definition is None:
        return None
    return definition.definition if isinstance(definition.definition, dict) else None


async def _run_artifacts(store: WorkflowV2Store, run) -> list[dict]:
    """List the files a run produced under its declared write roots.

    Roots are rendered against the persisted snapshot state so a run's
    artifacts can be browsed after completion; virtual paths are returned so
    host paths never leak to the client.
    """
    definition = await _run_definition(store, run)
    if definition is None:
        return []
    nodes = definition.get("nodes", []) if isinstance(definition, dict) else []
    write_roots = _run_write_roots(nodes)
    if not write_roots:
        return []
    snapshot = run.snapshot if isinstance(run.snapshot, dict) else {}
    state = {
        "inputs": run.inputs or {},
        "state": snapshot.get("state", {}),
        "outputs": snapshot.get("outputs", {}),
    }
    rendered = render_roots({"write": write_roots}, state)
    resolver = make_host_resolver(
        run.run_id,
        str(run.created_by),
        sandbox_scope=canonical_sandbox_scope(run.run_id, run.run_id),
    )
    artifacts = collect_artifacts(rendered.get("write", []), resolver)
    if artifacts:
        return artifacts

    # Runs created before canonical sandbox scoping wrote into the run-id
    # workspace. Keep their completed artifacts readable after the migration.
    legacy_resolver = make_host_resolver(run.run_id, str(run.created_by))
    return collect_artifacts(rendered.get("write", []), legacy_resolver)


@router.get("/{resource_id}/workflow-runs/{run_id}/artifacts")
@translate_resource_errors
async def list_canonical_run_artifacts(
    resource_id: str,
    run_id: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    run = await _get_canonical_run(resource_id, run_id, current_user)

    artifacts = await _run_artifacts(WorkflowV2Store(_factory()), run)
    return {"run_id": run_id, "workflow": resource_id, "artifacts": artifacts}


@router.get("/{resource_id}/workflow-runs/{run_id}/artifacts/content")
@translate_resource_errors
async def get_canonical_run_artifact_content(
    resource_id: str,
    run_id: str,
    path: str,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> FileResponse:
    run = await _get_canonical_run(resource_id, run_id, current_user)

    artifacts = await _run_artifacts(WorkflowV2Store(_factory()), run)
    if not any(item["path"] == path for item in artifacts):
        raise ResourceNotFound(f"Artifact {path} not found for Run {run_id}")
    host = make_host_resolver(
        run.run_id,
        str(run.created_by),
        sandbox_scope=canonical_sandbox_scope(run.run_id, run.run_id),
    )(path)
    if host is None or not Path(host).is_file():
        raise ResourceNotFound(f"Artifact {path} not found for Run {run_id}")
    return FileResponse(host, media_type="application/octet-stream", filename=Path(host).name)


@router.get("/{resource_id}/workflow-runs/{run_id}/record")
@translate_resource_errors
async def download_canonical_run_record(
    resource_id: str,
    run_id: str,
    format: str = "md",
    current_user: UserModel = Depends(get_current_rbac_user),
) -> FileResponse:
    """Download the persisted run record (jsonl event log or markdown summary)."""
    if format not in {"jsonl", "md"}:
        raise ValueError("format must be 'jsonl' or 'md'")
    run = await _get_canonical_run(resource_id, run_id, current_user)
    host = make_host_resolver(
        run.run_id,
        str(run.created_by),
        sandbox_scope=canonical_sandbox_scope(run.run_id, run.run_id),
    )(workflow_record_path(format))
    if host is None or not Path(host).is_file():
        # Records written before canonical sandbox scoping live under the
        # original run-id workspace. Preserve read access to those Runs.
        host = make_host_resolver(run.run_id, str(run.created_by))(workflow_record_path(format))
    if host is None or not Path(host).is_file():
        raise ResourceNotFound(f"Run record for run '{run_id}' is not available")
    media_types = {"jsonl": "application/x-ndjson", "md": "text/markdown"}
    return FileResponse(host, media_type=media_types[format], filename=f"run_{run.run_id}.{format}")


@router.post("/{resource_id}/workflow-runs/{run_id}/commands")
@translate_resource_errors
async def submit_canonical_workflow_command(
    resource_id: str,
    run_id: str,
    body: WorkflowCommandRequest,
    request: Request,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    run = await _get_canonical_run(resource_id, run_id, current_user)
    if body.type == "resume" and _is_evidence_confirmation_pause(run):
        # Evidence-intake pause (unified-kernel ticket 03): the resume command
        # is validated and submitted by the kernel — bound to the input
        # snapshot hash the confirmer saw — through the same command chain.
        try:
            confirmation = await FaultZeroingKernel(WorkflowV2Store(_factory())).confirm_evidence(
                run_id,
                payload=body.payload,
                confirmed_by=str(current_user.id),
                command_id=body.command_id,
            )
        except ConfirmationStaleError as exc:
            raise HTTPException(409, detail={"code": exc.reason_code, "message": str(exc)}) from exc
        return {
            "command_id": confirmation["command_id"],
            "run_id": run_id,
            "type": body.type,
            "accepted": True,
            "missing_evidence_sides": confirmation["missing_evidence_sides"],
            "input_snapshot_hash": confirmation["input_snapshot_hash"],
        }
    if body.type == "resume" and run.status == "failed":
        checkpointer = getattr(request.app.state, "checkpointer", None)
        if checkpointer is not None:
            checkpoint = await checkpointer.aget_tuple({"configurable": {"thread_id": run.checkpoint_thread_id}})
            if checkpoint is None:
                raise ResourceConflict("Run has no checkpoint to resume from")
    elif body.type == "resume" and current_user.role != UserRole.SUPER_ADMIN:
        async with _factory()() as session:
            version = (
                await session.execute(
                    select(ResourceVersion).where(
                        ResourceVersion.resource_id == resource_id,
                        ResourceVersion.version == run.definition_version,
                    )
                )
            ).scalar_one_or_none()
        if version is None or not isinstance(version.content, dict):
            raise ResourceConflict("Frozen Workflow definition is unavailable")
        required_roles = _required_canonical_resume_roles(run, version.content)
        if required_roles and current_user.role.value not in required_roles:
            raise ResourcePermissionDenied("You do not have permission to resume this Workflow")
    command = await WorkflowV2Store(_factory()).submit_command(
        body.command_id,
        run_id,
        body.type,
        body.payload,
        str(current_user.id),
    )
    return {
        "command_id": command.command_id,
        "run_id": command.run_id,
        "type": command.command_type,
        "accepted": True,
    }


@router.get("/admin/visibility-applications")
@translate_resource_errors
async def list_visibility_applications(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        page = await ResourceService(
            session,
            _resource_actor(current_user),
        ).list_visibility_applications(
            status="pending",
            canonical_only=True,
            offset=offset,
            limit=limit,
            order="asc",
        )
        return {
            "items": [_visibility_application_payload(item) for item in page.items],
            "total": page.total,
            "offset": page.offset,
            "limit": page.limit,
        }


@router.get("/admin/retention-report")
@translate_resource_errors
async def get_retention_report(
    retention_days: int = Query(default=90, ge=1, le=3650),
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    if current_user.role != UserRole.SUPER_ADMIN:
        raise ResourcePermissionDenied("Only super admin may inspect physical cleanup eligibility")
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    async with _factory()() as session:
        versions = await build_retention_report(session, cutoff=cutoff)
    return {
        "retention_days": retention_days,
        "cutoff": cutoff.isoformat(),
        "eligible_count": sum(item.eligible for item in versions),
        "blocked_count": sum(not item.eligible for item in versions),
        "versions": [item.payload() for item in versions],
        "destructive_action_performed": False,
    }


@router.post("/admin/visibility-applications/{application_id}/review")
@translate_resource_errors
async def review_visibility_application(
    application_id: str,
    body: VisibilityReviewRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict[str, Any]:
    async with _factory()() as session:
        application = await ResourceService(
            session,
            _resource_actor(current_user),
        ).review_visibility_application(
            application_id,
            approve=body.approve,
            comment=body.comment,
            expected_version=body.version,
        )
        await session.commit()
        return _visibility_application_payload(application)
