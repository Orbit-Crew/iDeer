"""Authorization boundary for canonical Skill, Agent, and Workflow resources."""

from __future__ import annotations

import asyncio
import copy
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from sqlalchemy import Select, delete, func, or_, select, tuple_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agentplatform.knowledge.integrity import UNUSABLE_INTEGRITY
from app.agentplatform.knowledge.models import KnowledgeBase, KnowledgeRevision
from app.agentplatform.resource_models import (
    Resource,
    ResourceDependency,
    ResourceDraft,
    ResourceFavorite,
    ResourceNotification,
    ResourceProvenance,
    ResourceStorageKind,
    ResourceType,
    ResourceVersion,
    RunResourceSnapshot,
)
from app.agentplatform.visibility_audit import build_visibility_withdrawal_audit_row
from app.agentplatform.visibility_models import VisibilityApplication
from deerflow.persistence.models.workflow_v2 import WorkflowCommandRow, WorkflowTaskRow, WorkflowV2RunRow


class ResourceAction(StrEnum):
    READ = "resources:read"
    USE = "resources:use"
    WRITE = "resources:write"
    SUSPEND = "resources:suspend"
    TRANSFER = "resources:transfer"
    PURGE = "resources:purge"
    APPROVE = "resources:approve"


@dataclass(frozen=True)
class ResourceActor:
    user_id: str
    department_id: str | None
    role: str
    permissions: frozenset[str | ResourceAction]
    tool_groups: frozenset[str] | None = None

    def can(self, action: ResourceAction) -> bool:
        return action in self.permissions or action.value in self.permissions


@dataclass(frozen=True)
class ResourcePage:
    items: list[Resource]
    total: int
    offset: int
    limit: int


@dataclass(frozen=True)
class VisibilityApplicationPage:
    items: list[VisibilityApplication]
    total: int
    offset: int
    limit: int


@dataclass(frozen=True)
class ResolvedResource:
    resource: Resource
    version: ResourceVersion
    knowledge_revision: KnowledgeRevision | None = None


def _knowledge_profile_hash(profile: dict | None, provider_type: str | None) -> str:
    """Deterministic hash of the profile values in effect at freeze time."""

    import hashlib
    import json

    payload = {"provider_type": provider_type, "profile": profile or {}}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ResourceError(RuntimeError):
    """Base error for canonical resource operations."""


class ResourceNotFound(ResourceError):
    pass


class ResourcePermissionDenied(ResourceError):
    pass


class ResourceConflict(ResourceError):
    pass


class ResourceApprovalRequired(ResourceError):
    pass


class VisibilityClosureError(ResourceConflict):
    """Raised when a resource's dependencies violate the visibility closure invariant.

    Carries structured ``violations`` so gateways can surface actionable,
    localized errors instead of a bare message.
    """

    def __init__(self, message: str, violations: list[dict[str, object]]) -> None:
        super().__init__(message)
        self.violations = violations


class ResourceService:
    """Single authorization and lifecycle boundary for canonical resources."""

    def __init__(
        self,
        session: AsyncSession,
        actor: ResourceActor,
        *,
        storage_base_dir: str | Path | None = None,
    ) -> None:
        self.session = session
        self.actor = actor
        self._storage_base_dir = storage_base_dir

    def _resolve_storage_base_dir(self):
        if self._storage_base_dir is not None:
            return self._storage_base_dir
        from deerflow.config.paths import get_paths

        return get_paths().base_dir

    def _require_action(self, action: ResourceAction) -> None:
        if not self.actor.can(action):
            raise ResourcePermissionDenied(f"Permission denied: {action.value}")

    def _visible_query(self) -> Select[tuple[Resource]]:
        query = select(Resource)
        if self.actor.role == "super_admin":
            return query
        conditions = [
            Resource.owner_id == self.actor.user_id,
            Resource.visibility == "public",
        ]
        if self.actor.department_id is not None:
            conditions.append((Resource.visibility == "department") & (Resource.scope_department_id == self.actor.department_id))
        return query.where(or_(*conditions))

    async def create_resource(
        self,
        *,
        resource_type: str,
        slug: str,
        display_name: str,
        storage_kind: str,
    ) -> Resource:
        self._require_action(ResourceAction.WRITE)
        try:
            canonical_type = ResourceType(resource_type)
            canonical_storage = ResourceStorageKind(storage_kind)
        except ValueError as exc:
            raise ValueError("Invalid resource type or storage kind") from exc
        if not slug.strip():
            raise ValueError("slug cannot be empty")
        if not display_name.strip():
            raise ValueError("display_name cannot be empty")
        database_types = {ResourceType.WORKFLOW, ResourceType.KNOWLEDGE_BASE}
        if canonical_type in database_types and canonical_storage != ResourceStorageKind.DATABASE:
            raise ValueError(f"{canonical_type.value} resources require database storage")
        if canonical_type not in database_types and canonical_storage != ResourceStorageKind.FILESYSTEM:
            raise ValueError("Skill and Agent resources require filesystem storage")

        resource_id = str(uuid.uuid4())
        directory = {
            ResourceType.SKILL: "skills",
            ResourceType.AGENT: "agents",
            ResourceType.WORKFLOW: "workflows",
            ResourceType.KNOWLEDGE_BASE: "knowledge_bases",
        }[canonical_type]
        resource = Resource(
            id=resource_id,
            type=canonical_type.value,
            slug=slug,
            display_name=display_name,
            owner_id=self.actor.user_id,
            visibility="private",
            scope_department_id=None,
            lifecycle_status="active",
            latest_version=0,
            draft_revision=0,
            storage_kind=canonical_storage.value,
            storage_key=f"{directory}/{resource_id}",
            provenance=ResourceProvenance.USER.value,
            system_owned=False,
            authz_revision=1,
        )
        self.session.add(resource)
        await self.session.flush()
        if canonical_type == ResourceType.KNOWLEDGE_BASE:
            self.session.add(KnowledgeBase(resource_id=resource.id))
            await self.session.flush()
        return resource

    async def get_knowledge_binding(self, resource_id: str) -> KnowledgeBase:
        """Return a visible KB binding without creating a second identity boundary."""
        self._require_action(ResourceAction.READ)
        resource = await self._get_visible(resource_id)
        if resource.type != ResourceType.KNOWLEDGE_BASE.value:
            raise ResourceNotFound(f"KnowledgeBase {resource_id} not found")
        binding = await self.session.get(KnowledgeBase, resource.id)
        if binding is None:
            raise ResourceNotFound(f"KnowledgeBase binding {resource_id} not found")
        return binding

    async def bind_knowledge_dataset(
        self,
        resource_id: str,
        *,
        provider_dataset_id: str,
        provider_type: str = "ragflow",
    ) -> KnowledgeBase:
        """Bind an opaque provider dataset to an authorized canonical KB."""
        resource = await self._get_visible(resource_id)
        self.assert_modify(resource)
        if resource.type != ResourceType.KNOWLEDGE_BASE.value:
            raise ResourceNotFound(f"KnowledgeBase {resource_id} not found")
        if not provider_type.strip():
            raise ValueError("provider_type cannot be empty")
        if not provider_dataset_id.strip():
            raise ValueError("provider_dataset_id cannot be empty")
        binding = await self.session.get(KnowledgeBase, resource.id)
        if binding is None:
            raise ResourceNotFound(f"KnowledgeBase binding {resource_id} not found")
        existing = (
            await self.session.execute(
                select(KnowledgeBase.resource_id).where(
                    KnowledgeBase.provider_type == provider_type,
                    KnowledgeBase.provider_dataset_id == provider_dataset_id,
                    KnowledgeBase.resource_id != resource.id,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise ResourceConflict("Provider dataset is already bound to another KnowledgeBase")
        binding.provider_type = provider_type
        binding.provider_dataset_id = provider_dataset_id
        binding.sync_status = "ok"
        await self.session.flush()
        return binding

    async def unbind_knowledge_dataset(self, resource_id: str) -> KnowledgeBase:
        resource = await self._get_visible(resource_id)
        self.assert_modify(resource)
        if resource.type != ResourceType.KNOWLEDGE_BASE.value:
            raise ResourceNotFound(f"KnowledgeBase {resource_id} not found")
        binding = await self.session.get(KnowledgeBase, resource.id)
        if binding is None:
            raise ResourceNotFound(f"KnowledgeBase binding {resource_id} not found")
        binding.provider_dataset_id = None
        binding.sync_status = "ok"
        await self.session.flush()
        return binding

    async def list_visible(
        self,
        *,
        resource_type: str | None = None,
        offset: int = 0,
        limit: int = 50,
        include_archived: bool = False,
    ) -> ResourcePage:
        self._require_action(ResourceAction.READ)
        if offset < 0:
            raise ValueError("offset must be non-negative")
        if limit < 1 or limit > 200:
            raise ValueError("limit must be between 1 and 200")

        query = self._visible_query()
        if resource_type is not None:
            query = query.where(Resource.type == resource_type)
        if not include_archived:
            query = query.where(Resource.lifecycle_status == "active")

        from app.agentplatform.config.network_mode import is_offline

        if is_offline() and resource_type in {None, "skill"}:
            # Network-blocked Skills are filtered out of the catalog in offline
            # mode before pagination so ``total`` and page slicing stay exact.
            from app.agentplatform.resources.published_reader import PublishedResourceReader
            from app.agentplatform.resources.storage import ResourceStorage
            from app.agentplatform.skills.storage import is_skill_blocked_offline

            result = await self.session.execute(query.order_by(Resource.created_at, Resource.id))
            resources = list(result.scalars())
            reader = PublishedResourceReader(ResourceStorage(self._resolve_storage_base_dir()))
            skill_summaries = await asyncio.to_thread(
                lambda: {item.id: reader.summarize(item) for item in resources if item.type == "skill"},
            )
            filtered = [item for item in resources if not (item.type == "skill" and is_skill_blocked_offline(requires_internet=skill_summaries[item.id].requires_internet))]
            total = len(filtered)
            return ResourcePage(items=filtered[offset : offset + limit], total=total, offset=offset, limit=limit)

        count_query = select(func.count()).select_from(query.order_by(None).subquery())
        total = int((await self.session.execute(count_query)).scalar_one())
        result = await self.session.execute(query.order_by(Resource.created_at, Resource.id).offset(offset).limit(limit))
        return ResourcePage(items=list(result.scalars()), total=total, offset=offset, limit=limit)

    async def _get_visible(self, resource_id: str, *, include_inactive: bool = False) -> Resource:
        query = self._visible_query().where(Resource.id == resource_id)
        if not include_inactive:
            query = query.where(Resource.lifecycle_status == "active")
        resource = (await self.session.execute(query)).scalar_one_or_none()
        if resource is None:
            raise ResourceNotFound(f"Resource {resource_id} not found")
        return resource

    async def get_visible(self, resource_id: str) -> Resource:
        self._require_action(ResourceAction.READ)
        return await self._get_visible(resource_id)

    async def resolve_legacy_alias(self, resource_type: str, slug: str) -> Resource:
        """Resolve a legacy name without silently choosing between shared matches."""

        self._require_action(ResourceAction.READ)
        query = self._visible_query().where(
            Resource.type == resource_type,
            Resource.slug == slug,
            Resource.lifecycle_status == "active",
        )
        resources = list((await self.session.execute(query.order_by(Resource.id))).scalars())
        owned = [resource for resource in resources if resource.owner_id == self.actor.user_id]
        if owned:
            return owned[0]
        if not resources:
            raise ResourceNotFound(f"Resource alias {resource_type}/{slug} not found")
        if len(resources) > 1:
            raise ResourceConflict(f"Multiple visible {resource_type} resources use slug '{slug}'")
        return resources[0]

    async def resolve_for_use(self, resource_id: str) -> Resource:
        self._require_action(ResourceAction.USE)
        return await self._get_visible(resource_id)

    async def favorite(self, resource_id: str) -> ResourceFavorite:
        self._require_action(ResourceAction.READ)
        await self._get_visible(resource_id)
        favorite = await self.session.get(ResourceFavorite, (self.actor.user_id, resource_id))
        if favorite is None:
            favorite = ResourceFavorite(user_id=self.actor.user_id, resource_id=resource_id)
            self.session.add(favorite)
            await self.session.flush()
        return favorite

    async def unfavorite(self, resource_id: str) -> bool:
        self._require_action(ResourceAction.READ)
        favorite = await self.session.get(ResourceFavorite, (self.actor.user_id, resource_id))
        if favorite is None:
            return False
        await self.session.delete(favorite)
        await self.session.flush()
        return True

    def assert_modify(self, resource: Resource) -> None:
        self._require_action(ResourceAction.WRITE)
        if resource.system_owned or resource.owner_id != self.actor.user_id:
            raise ResourcePermissionDenied("Only the resource owner may modify owner content")

    async def _withdraw_pending_applications(self, resource_id: str, *, trigger: str = "resource_lifecycle") -> None:
        result = await self.session.execute(
            update(VisibilityApplication)
            .where(
                VisibilityApplication.canonical_resource_id == resource_id,
                VisibilityApplication.status == "pending",
            )
            .values(status="withdrawn", version=VisibilityApplication.version + 1)
            .returning(
                VisibilityApplication.id,
                VisibilityApplication.resource_type,
                VisibilityApplication.resource_id,
                VisibilityApplication.canonical_resource_id,
            )
        )
        for row in result.all():
            self.session.add(
                build_visibility_withdrawal_audit_row(
                    actor_id=self.actor.user_id,
                    application_id=row.id,
                    resource_type=row.resource_type,
                    resource_id=row.resource_id,
                    canonical_resource_id=row.canonical_resource_id,
                    trigger=trigger,
                )
            )

    async def _notify_dependent_owners(
        self,
        resource: Resource,
        *,
        event: str,
        detail: dict,
        exclude_resource_ids: set[str] | None = None,
    ) -> None:
        query = (
            select(Resource.owner_id, Resource.id, Resource.display_name)
            .join(
                ResourceDependency,
                ResourceDependency.source_resource_id == Resource.id,
            )
            .where(
                ResourceDependency.target_resource_id == resource.id,
                Resource.owner_id != self.actor.user_id,
            )
        )
        if exclude_resource_ids:
            query = query.where(Resource.id.not_in(exclude_resource_ids))
        rows = (await self.session.execute(query)).all()
        by_owner: dict[str, list[tuple[str, str]]] = {}
        for owner_id, dependent_resource_id, dependent_display_name in rows:
            by_owner.setdefault(owner_id, []).append((dependent_resource_id, dependent_display_name))
        for owner_id, dependents in by_owner.items():
            dependents = sorted(dependents)
            self.session.add(
                ResourceNotification(
                    id=str(uuid.uuid4()),
                    recipient_id=owner_id,
                    resource_id=resource.id,
                    event=event,
                    detail={
                        **detail,
                        "resource_slug": resource.slug,
                        "resource_display_name": resource.display_name,
                        "resource_type": resource.type,
                        "dependent_resource_ids": [item[0] for item in dependents],
                        "dependent_display_names": [item[1] for item in dependents],
                    },
                )
            )

    def _require_own_department_scope(self, scope_department_id: str) -> None:
        """Department scoping may only target a department the operator belongs to."""
        if scope_department_id != self.actor.department_id:
            raise ResourcePermissionDenied("scope_department_id must be the operator's own department")

    async def change_visibility(
        self,
        resource_id: str,
        visibility: str,
        *,
        scope_department_id: str | None = None,
        cascade: bool = False,
    ) -> Resource:
        resource = await self._get_visible(resource_id)
        self.assert_modify(resource)
        ranks = {"private": 0, "department": 1, "public": 2}
        if visibility not in ranks:
            raise ValueError(f"Invalid visibility: {visibility}")
        if visibility == "department" and scope_department_id is None:
            raise ValueError("scope_department_id is required for department visibility")
        if visibility == "department":
            self._require_own_department_scope(scope_department_id)

        changed = resource.visibility != visibility or (visibility == "department" and resource.scope_department_id != scope_department_id)
        if not changed:
            return resource
        if ranks[visibility] > ranks[resource.visibility]:
            raise ResourceApprovalRequired("Visibility expansion requires approval")
        if visibility == "department":
            # A same-level department re-point and a public→department narrowing
            # change who can see the resource just like an expansion does, so
            # they go through the approval flow instead of taking effect directly.
            raise ResourceApprovalRequired("Department scope change requires approval")

        previous_visibility = resource.visibility
        reduction = ranks[visibility] < ranks[resource.visibility]
        impact: dict[str, object] = {}
        repaired_ids: set[str] = set()
        if reduction:
            impact = await self.visibility_reduction_impact(
                resource.id,
                visibility,
                scope_department_id=scope_department_id,
            )
            if cascade:
                repaired_ids = await self._repair_cascade_dependents(resource.id, impact)

        resource.visibility = visibility
        resource.scope_department_id = scope_department_id if visibility == "department" else None
        resource.authz_revision += 1
        await self._withdraw_pending_applications(resource.id, trigger="visibility_reduced")
        await self._notify_dependent_owners(
            resource,
            event="visibility_reduced",
            detail={
                "visibility": visibility,
                "previous_visibility": previous_visibility,
                "scope_department_id": resource.scope_department_id,
            },
            exclude_resource_ids=repaired_ids,
        )
        if reduction:
            impacted = impact.get("impacted", [])
            if any(item.get("owner_id") != self.actor.user_id for item in impacted):
                await self._notify_super_admins(
                    resource.id,
                    event="admin_visibility_reduced",
                    detail={
                        "operator_id": self.actor.user_id,
                        "resource_slug": resource.slug,
                        "resource_type": resource.type,
                        "previous_visibility": previous_visibility,
                        "visibility": visibility,
                        "impacted_count": len(impacted),
                        "blocked_count": impact.get("blocked_count", 0),
                        "cascade": cascade,
                    },
                )
        await self.session.flush()
        return resource

    async def visibility_reduction_impact(
        self,
        resource_id: str,
        target_visibility: str,
        *,
        scope_department_id: str | None = None,
    ) -> dict[str, object]:
        """Preview which dependents would violate the visibility closure if the
        resource were reduced to *target_visibility*.

        Simulates the cascade: a dependent whose dependency edge would violate
        closure is treated as repaired to ``private``, so transitive dependents
        are reported as impacted only when they actually would be affected.
        System-owned (bundled) dependents cannot be auto-repaired and are
        marked ``blocked``.
        """
        resource = await self._get_visible(resource_id)
        self.assert_modify(resource)
        ranks = {"private": 0, "department": 1, "public": 2}
        if target_visibility not in ranks:
            raise ValueError(f"Invalid visibility: {target_visibility}")
        if target_visibility == "department" and scope_department_id is None:
            raise ValueError("scope_department_id is required for department visibility")
        return await self._compute_reduction_impact(resource, target_visibility, scope_department_id=scope_department_id)

    async def _compute_reduction_impact(
        self,
        resource: Resource,
        target_visibility: str,
        *,
        scope_department_id: str | None,
    ) -> dict[str, object]:
        """Simulation core of ``visibility_reduction_impact`` without the
        owner-only guards, so governance flows that legitimately move a
        resource they do not own (visibility application review) reuse it."""
        ranks = {"private": 0, "department": 1, "public": 2}
        empty = {"resource_id": resource.id, "target_visibility": target_visibility, "direct": [], "transitive": [], "impacted": [], "total": 0, "blocked_count": 0}
        # A department re-point keeps the rank but changes who can see the
        # resource, so dependents may violate the closure just like after a
        # rank reduction (report 02-M3).
        rescope = target_visibility == "department" and resource.visibility == "department" and scope_department_id != resource.scope_department_id
        if ranks[target_visibility] >= ranks[resource.visibility] and not rescope:
            return empty

        resources_by_id: dict[str, Resource] = {resource.id: resource}
        edges: list[tuple[Resource, str]] = []
        visited: set[str] = set()
        queue: list[str] = [resource.id]
        while queue:
            current_id = queue.pop(0)
            if current_id in visited:
                continue
            visited.add(current_id)
            dependents = list((await self.session.execute(select(Resource).join(ResourceDependency, ResourceDependency.source_resource_id == Resource.id).where(ResourceDependency.target_resource_id == current_id))).scalars())
            for dependent in dependents:
                edges.append((dependent, current_id))
                resources_by_id[dependent.id] = dependent
                if dependent.id not in visited:
                    queue.append(dependent.id)

        planned_visibility: dict[str, str] = {resource.id: target_visibility}
        planned_department: dict[str, str | None] = {resource.id: scope_department_id}
        impacted: dict[str, dict[str, object]] = {}
        changed = True
        while changed:
            changed = False
            for dependent, parent_id in edges:
                if dependent.id in impacted or parent_id not in planned_visibility:
                    continue
                parent = resources_by_id[parent_id]
                violation = self._visibility_closure_violation(
                    dependent,
                    parent,
                    source_visibility=dependent.visibility,
                    source_department_id=dependent.scope_department_id,
                    target_visibility=planned_visibility[parent_id],
                    target_department_id=planned_department.get(parent_id),
                    actor_user_id=self.actor.user_id,
                )
                if violation is None:
                    continue
                blocked = dependent.system_owned
                impacted[dependent.id] = {
                    "resource_id": dependent.id,
                    "slug": dependent.slug,
                    "display_name": dependent.display_name,
                    "type": dependent.type,
                    "owner_id": dependent.owner_id,
                    "current_visibility": dependent.visibility,
                    "proposed_visibility": dependent.visibility if blocked else "private",
                    "system_owned": blocked,
                    "blocked": blocked,
                    "owned_by_actor": dependent.owner_id == self.actor.user_id,
                }
                if not blocked:
                    planned_visibility[dependent.id] = "private"
                    planned_department[dependent.id] = None
                changed = True

        direct_ids = {dependent.id for dependent, parent_id in edges if parent_id == resource.id}
        direct = [impacted[item] for item in direct_ids if item in impacted]
        transitive = [impacted[item] for item in impacted if item not in direct_ids]
        return {
            "resource_id": resource.id,
            "target_visibility": target_visibility,
            "direct": direct,
            "transitive": transitive,
            "impacted": direct + transitive,
            "total": len(direct) + len(transitive),
            "blocked_count": sum(1 for item in impacted.values() if item.get("blocked")),
        }

    async def _repair_cascade_dependents(self, resource_id: str, impact: dict[str, object]) -> set[str]:
        """Reduce every non-system-owned impacted dependent to ``private`` so
        the visibility closure invariant holds again. Each repaired resource
        notifies its own dependents with ``visibility_reduced_cascade``."""
        root = await self.session.get(Resource, resource_id)
        if root is None:
            return set()
        repaired_ids: set[str] = set()
        repaired_rows: list[tuple[Resource, str]] = []
        for item in impact.get("impacted", []):
            if item.get("blocked"):
                continue
            dependent = await self.session.get(Resource, item["resource_id"])
            if dependent is None or dependent.lifecycle_status != "active":
                continue
            if dependent.visibility == "private" and dependent.scope_department_id is None:
                continue
            previous_visibility = dependent.visibility
            dependent.visibility = "private"
            dependent.scope_department_id = None
            dependent.authz_revision += 1
            await self._withdraw_pending_applications(dependent.id, trigger="visibility_reduced_cascade")
            repaired_ids.add(dependent.id)
            repaired_rows.append((dependent, previous_visibility))
        for dependent, previous_visibility in repaired_rows:
            cause = {
                "source_resource_id": root.id,
                "source_slug": root.slug,
                "source_type": root.type,
                "visibility": "private",
                "previous_visibility": previous_visibility,
            }
            if dependent.owner_id != self.actor.user_id:
                self.session.add(
                    ResourceNotification(
                        id=str(uuid.uuid4()),
                        recipient_id=dependent.owner_id,
                        resource_id=dependent.id,
                        event="visibility_reduced_cascade",
                        detail={
                            **cause,
                            "resource_slug": dependent.slug,
                            "resource_display_name": dependent.display_name,
                            "resource_type": dependent.type,
                        },
                    )
                )
            await self._notify_dependent_owners(
                dependent,
                event="visibility_reduced_cascade",
                detail=cause,
            )
        return repaired_ids

    async def _notify_super_admins(self, resource_id: str, *, event: str, detail: dict) -> None:
        from app.agentplatform.rbac_models import UserModel, UserRole

        admins = list((await self.session.execute(select(UserModel.id).where(UserModel.role == UserRole.SUPER_ADMIN.value))).scalars())
        for admin_id in admins:
            if admin_id == self.actor.user_id:
                continue
            self.session.add(
                ResourceNotification(
                    id=str(uuid.uuid4()),
                    recipient_id=admin_id,
                    resource_id=resource_id,
                    event=event,
                    detail=dict(detail),
                )
            )

    async def request_visibility(
        self,
        resource_id: str,
        *,
        target_visibility: str,
        scope_department_id: str | None,
        reason: str,
    ) -> VisibilityApplication:
        resource = await self._get_visible(resource_id)
        self.assert_modify(resource)
        ranks = {"private": 0, "department": 1, "public": 2}
        if target_visibility not in ranks:
            raise ValueError(f"Invalid visibility: {target_visibility}")
        if target_visibility == "department" and scope_department_id is None:
            raise ValueError("scope_department_id is required for department visibility")
        if target_visibility == "department":
            self._require_own_department_scope(scope_department_id)
        rescope = target_visibility == "department" and scope_department_id != resource.scope_department_id
        if ranks[target_visibility] <= ranks[resource.visibility] and not rescope:
            raise ValueError("Visibility application must expand access")
        published_version: ResourceVersion | None = None
        published_knowledge_revision: KnowledgeRevision | None = None
        if resource.latest_version >= 1:
            published_version = (
                await self.session.execute(
                    select(ResourceVersion).where(
                        ResourceVersion.resource_id == resource.id,
                        ResourceVersion.version == resource.latest_version,
                    )
                )
            ).scalar_one_or_none()
        elif resource.type == ResourceType.KNOWLEDGE_BASE.value:
            knowledge_base = await self.session.get(KnowledgeBase, resource.id)
            if knowledge_base is not None and knowledge_base.active_revision_id:
                published_knowledge_revision = (
                    await self.session.execute(
                        select(KnowledgeRevision).where(
                            KnowledgeRevision.id == knowledge_base.active_revision_id,
                            KnowledgeRevision.knowledge_base_id == resource.id,
                            KnowledgeRevision.status.in_(("published", "superseded")),
                        )
                    )
                ).scalar_one_or_none()
        if published_version is None and published_knowledge_revision is None:
            raise ResourceConflict("Only a published resource may expand visibility")
        pending = (
            await self.session.execute(
                select(VisibilityApplication.id).where(
                    VisibilityApplication.canonical_resource_id == resource.id,
                    VisibilityApplication.status == "pending",
                )
            )
        ).scalar_one_or_none()
        if pending is not None:
            raise ResourceConflict("Resource already has a pending visibility application")
        # Pre-governance (legacy) rows carry no canonical binding, so the
        # canonical pre-check above cannot see them; a same-(type, slug,
        # applicant) legacy pending row still trips the legacy unique index
        # at insert time. Surface that collision as a stable conflict here.
        legacy_pending = (
            await self.session.execute(
                select(VisibilityApplication.id).where(
                    VisibilityApplication.canonical_resource_id.is_(None),
                    VisibilityApplication.resource_type == resource.type,
                    VisibilityApplication.resource_id == resource.slug,
                    VisibilityApplication.applicant_id == self.actor.user_id,
                    VisibilityApplication.status == "pending",
                )
            )
        ).scalar_one_or_none()
        if legacy_pending is not None:
            raise ResourceConflict("A pending application already exists for this resource")
        requested_version = published_version.version if published_version is not None else published_knowledge_revision.revision_no
        requested_hash = published_version.content_hash if published_version is not None else published_knowledge_revision.manifest_hash
        violations = await self._visibility_closure_violations_for(
            resource,
            source_visibility=target_visibility,
            source_department_id=scope_department_id if target_visibility == "department" else self.actor.department_id,
        )
        if violations:
            raise VisibilityClosureError(
                self._visibility_closure_message(
                    resource,
                    source_visibility=target_visibility,
                    violations=violations,
                ),
                violations,
            )
        application = VisibilityApplication(
            id=str(uuid.uuid4()),
            resource_type=resource.type,
            resource_id=resource.slug,
            canonical_resource_id=resource.id,
            requested_version=requested_version,
            requested_hash=requested_hash,
            applicant_id=self.actor.user_id,
            current_visibility=resource.visibility,
            target_visibility=target_visibility,
            department_id=scope_department_id if target_visibility == "department" else self.actor.department_id,
            reason=reason,
            status="pending",
            version=1,
        )
        # A concurrent submitter can slip past both pre-checks; the unique
        # indexes then reject the insert. Translate that race into the same
        # stable conflict instead of leaking a raw IntegrityError (500), and
        # keep the outer session usable via a savepoint rollback.
        try:
            async with self.session.begin_nested():
                self.session.add(application)
                await self.session.flush()
        except IntegrityError as exc:
            if "unique" in str(getattr(exc, "orig", exc)).lower():
                raise ResourceConflict("A pending application already exists for this resource") from exc
            raise
        return application

    async def withdraw_visibility_application(
        self,
        application_id: str,
        *,
        expected_version: int,
    ) -> VisibilityApplication:
        """Withdraw a pending visibility application as its applicant.

        Legacy rows without a canonical binding stay withdrawable so the
        compatibility cleanup path can retire pre-governance applications.
        Super admins may withdraw any applicant's pending application; every
        other actor only their own.

        The transition is an atomic conditional UPDATE on (status, version),
        so a concurrent review or withdraw loses with ResourceConflict
        instead of silently overwriting the committed outcome.
        """

        application = await self.session.get(VisibilityApplication, application_id)
        if application is None:
            raise ResourceNotFound(f"Visibility application {application_id} not found")
        if application.applicant_id != self.actor.user_id and self.actor.role != "super_admin":
            raise ResourcePermissionDenied("You can only withdraw your own applications")
        claim = await self.session.execute(
            update(VisibilityApplication)
            .where(
                VisibilityApplication.id == application_id,
                VisibilityApplication.status == "pending",
                VisibilityApplication.version == expected_version,
            )
            .values(status="withdrawn", version=VisibilityApplication.version + 1)
        )
        if claim.rowcount == 0:
            # The pending row moved underneath us (concurrent review or
            # withdraw, or a stale version): classify the committed outcome.
            await self.session.refresh(application)
            if application.version != expected_version:
                raise ResourceConflict(f"Version mismatch: expected {application.version}, got {expected_version}")
            if application.status != "pending":
                raise ValueError("Only pending applications can be withdrawn")
            raise ResourceConflict(f"Visibility application {application_id} cannot be withdrawn")
        await self.session.refresh(application)
        return application

    async def list_visibility_applications(
        self,
        *,
        status: str | None = None,
        include_all_statuses: bool = False,
        resource_type: str | None = None,
        target_visibility: str | None = None,
        applicant_id: str | None = None,
        canonical_only: bool = True,
        offset: int = 0,
        limit: int = 50,
        order: str = "asc",
    ) -> VisibilityApplicationPage:
        """List visibility applications for admin views.

        Owns the admin scoping rules: super admins see every application,
        department admins only their own department's (a department admin
        without a department only sees department-less applications, matching
        the compatibility route history). ``status`` defaults to ``pending``
        unless ``include_all_statuses`` is set; the ``status="all"`` caller
        convention maps onto that flag. ``canonical_only`` keeps pre-governance
        rows (no canonical binding) out of canonical admin views.
        """

        self._require_action(ResourceAction.APPROVE)
        if offset < 0:
            raise ValueError("offset must be non-negative")
        if limit < 1:
            raise ValueError("limit must be at least 1")
        if order not in ("asc", "desc"):
            raise ValueError("order must be 'asc' or 'desc'")
        query = select(VisibilityApplication)
        if canonical_only:
            query = query.where(VisibilityApplication.canonical_resource_id.is_not(None))
        if self.actor.role == "super_admin":
            pass
        elif self.actor.role == "department_admin":
            if self.actor.department_id is None:
                query = query.where(VisibilityApplication.department_id.is_(None))
            else:
                query = query.where(VisibilityApplication.department_id == self.actor.department_id)
        else:
            raise ResourcePermissionDenied("Only an authorized admin may list visibility applications")
        if not include_all_statuses:
            query = query.where(VisibilityApplication.status == (status or "pending"))
        if resource_type:
            query = query.where(VisibilityApplication.resource_type == resource_type)
        if target_visibility:
            query = query.where(VisibilityApplication.target_visibility == target_visibility)
        if applicant_id:
            query = query.where(VisibilityApplication.applicant_id == applicant_id)
        total = int((await self.session.execute(select(func.count()).select_from(query.subquery()))).scalar_one())
        if order == "desc":
            query = query.order_by(VisibilityApplication.submitted_at.desc(), VisibilityApplication.id.desc())
        else:
            query = query.order_by(VisibilityApplication.submitted_at, VisibilityApplication.id)
        applications = list((await self.session.execute(query.offset(offset).limit(limit))).scalars())
        return VisibilityApplicationPage(items=applications, total=total, offset=offset, limit=limit)

    async def list_pending_visibility_applications(
        self,
        *,
        offset: int = 0,
        limit: int = 50,
    ) -> VisibilityApplicationPage:
        """Pending-only canonical listing kept for existing admin callers."""

        return await self.list_visibility_applications(
            status="pending",
            canonical_only=True,
            offset=offset,
            limit=limit,
            order="asc",
        )

    async def review_visibility_application(
        self,
        application_id: str,
        *,
        approve: bool,
        comment: str,
        expected_version: int | None = None,
    ) -> VisibilityApplication:
        self._require_action(ResourceAction.APPROVE)
        application = await self.session.get(VisibilityApplication, application_id)
        if application is None:
            raise ResourceNotFound(f"Visibility application {application_id} not found")
        if application.canonical_resource_id is None:
            # Pre-governance rows have no canonical resource to mutate; the
            # compatibility routes still surface them for withdraw/cleanup but
            # review fails closed instead of writing legacy metadata.
            raise ResourceNotFound(f"Visibility application {application_id} is not linked to a canonical resource and cannot be reviewed")
        if self.actor.role == "department_admin":
            if application.applicant_id == self.actor.user_id:
                raise ResourcePermissionDenied("Cannot review your own application")
            # Fail closed: a department admin without a department has no
            # department to compare against, so nothing is reviewable.
            if self.actor.department_id is None or application.department_id != self.actor.department_id:
                raise ResourcePermissionDenied("You can only review applications from your own department")
        if application.target_visibility == "public" and self.actor.role != "super_admin":
            # Public-level review is super_admin only (docs/permission-matrix.md);
            # the guard covers reject as well as approve.
            raise ResourcePermissionDenied("Only a super admin may review applications targeting public visibility")
        if application.status != "pending":
            # Duplicate review of an already-committed outcome must classify as
            # the shared invalid-state error (400 at the HTTP boundary), matching
            # duplicate reject/withdraw semantics. This runs before the approve
            # staleness check below on purpose: an approved application's
            # resource visibility already differs from the frozen submission
            # anchor by design, which would otherwise misreport as a 409 stale
            # conflict. Mirror the claim-path order for optimistic locking: a
            # stale expected_version is still a 409 version conflict.
            if expected_version is not None and application.version != expected_version:
                raise ResourceConflict(f"Visibility application version changed from {expected_version}")
            raise ValueError("Application is not pending")
        resource = await self.session.get(Resource, application.canonical_resource_id)
        if resource is None or resource.lifecycle_status != "active":
            raise ResourceConflict("Visibility application resource is not active")

        if approve:
            version = (
                await self.session.execute(
                    select(ResourceVersion).where(
                        ResourceVersion.resource_id == resource.id,
                        ResourceVersion.version == application.requested_version,
                    )
                )
            ).scalar_one_or_none()
            knowledge_revision = None
            if version is None and resource.type == ResourceType.KNOWLEDGE_BASE.value:
                knowledge_base = await self.session.get(KnowledgeBase, resource.id)
                if knowledge_base is not None and knowledge_base.active_revision_id:
                    knowledge_revision = (
                        await self.session.execute(
                            select(KnowledgeRevision).where(
                                KnowledgeRevision.id == knowledge_base.active_revision_id,
                                KnowledgeRevision.knowledge_base_id == resource.id,
                                KnowledgeRevision.status.in_(("published", "superseded")),
                            )
                        )
                    ).scalar_one_or_none()
            anchor_matches = (version is not None and resource.latest_version == application.requested_version and version.content_hash == application.requested_hash) or (
                knowledge_revision is not None and knowledge_revision.revision_no == application.requested_version and knowledge_revision.manifest_hash == application.requested_hash
            )
            if not anchor_matches or resource.visibility != application.current_visibility:
                raise ResourceConflict("Visibility application is stale")
            violations = await self._visibility_closure_violations_for(
                resource,
                source_visibility=application.target_visibility,
                source_department_id=application.department_id,
            )
            if violations:
                raise VisibilityClosureError(
                    self._visibility_closure_message(
                        resource,
                        source_visibility=application.target_visibility,
                        violations=violations,
                    ),
                    violations,
                )
            ranks = {"private": 0, "department": 1, "public": 2}
            reduction = ranks[application.target_visibility] < ranks[resource.visibility]
            rescope = application.target_visibility == "department" and resource.scope_department_id != application.department_id

        # Atomic claim: the conditional UPDATE is the single arbiter for
        # concurrent transitions (review-vs-review, review-vs-withdraw). A
        # stale in-memory view can no longer overwrite a committed outcome.
        claim_statement = update(VisibilityApplication).where(
            VisibilityApplication.id == application_id,
            VisibilityApplication.status == "pending",
        )
        if expected_version is not None:
            claim_statement = claim_statement.where(VisibilityApplication.version == expected_version)
        claim = await self.session.execute(
            claim_statement.values(
                status="approved" if approve else "rejected",
                reviewed_by=self.actor.user_id,
                reviewed_at=datetime.now(UTC),
                review_comment=comment,
                version=VisibilityApplication.version + 1,
            )
        )
        if claim.rowcount == 0:
            # The pending row moved underneath us (concurrent review or
            # withdraw, or a stale version): classify the committed outcome.
            await self.session.refresh(application)
            if expected_version is not None and application.version != expected_version:
                raise ResourceConflict(f"Visibility application version changed from {expected_version}")
            if application.status != "pending":
                raise ValueError("Application is not pending")
            raise ResourceConflict(f"Visibility application {application_id} cannot be reviewed")

        if approve:
            repaired_ids: set[str] = set()
            if reduction or rescope:
                # An approved narrowing or department re-point changes who can
                # see the resource just like a direct reduction: cascade-repair
                # the impacted dependents so the visibility closure invariant
                # survives the write path (report 02-M3).
                impact = await self._compute_reduction_impact(
                    resource,
                    application.target_visibility,
                    scope_department_id=application.department_id,
                )
                repaired_ids = await self._repair_cascade_dependents(resource.id, impact)
            resource.visibility = application.target_visibility
            resource.scope_department_id = application.department_id if application.target_visibility == "department" else None
            resource.authz_revision += 1
            if reduction or rescope:
                await self._notify_dependent_owners(
                    resource,
                    event="visibility_reduced",
                    detail={
                        "visibility": application.target_visibility,
                        "previous_visibility": application.current_visibility,
                        "scope_department_id": resource.scope_department_id,
                    },
                    exclude_resource_ids=repaired_ids,
                )
        await self.session.refresh(application)
        return application

    async def archive(self, resource_id: str) -> Resource:
        resource = await self._get_visible(resource_id)
        self.assert_modify(resource)
        if resource.lifecycle_status != "archived":
            resource.lifecycle_status = "archived"
            resource.authz_revision += 1
            await self._withdraw_pending_applications(resource.id, trigger="resource_archived")
            await self._notify_dependent_owners(
                resource,
                event="resource_archived",
                detail={},
            )
            await self.session.flush()
        return resource

    async def suspend(self, resource_id: str) -> Resource:
        self._require_action(ResourceAction.SUSPEND)
        if self.actor.role != "super_admin":
            raise ResourcePermissionDenied("Only a super admin may suspend a resource")
        resource = await self.session.get(Resource, resource_id)
        if resource is None:
            raise ResourceNotFound(f"Resource {resource_id} not found")
        if resource.lifecycle_status != "suspended":
            resource.lifecycle_status = "suspended"
            resource.authz_revision += 1
            await self._withdraw_pending_applications(resource.id, trigger="resource_suspended")
            await self._cancel_snapshotted_workflow_runs(resource.id)
            await self._notify_dependent_owners(
                resource,
                event="resource_suspended",
                detail={},
            )
            await self.session.flush()
        return resource

    async def _cancel_snapshotted_workflow_runs(self, resource_id: str) -> None:
        run_ids = list((await self.session.execute(select(RunResourceSnapshot.run_id).where(RunResourceSnapshot.resource_id == resource_id).distinct())).scalars())
        if not run_ids:
            return
        tasks = list(
            (
                await self.session.execute(
                    select(WorkflowTaskRow).where(
                        WorkflowTaskRow.run_id.in_(run_ids),
                        WorkflowTaskRow.status.in_(["queued", "running", "paused"]),
                    )
                )
            ).scalars()
        )
        for task in tasks:
            run = await self.session.get(WorkflowV2RunRow, task.run_id)
            if run is None or run.status not in {"queued", "running", "paused"}:
                continue
            self.session.add(
                WorkflowCommandRow(
                    command_id=str(uuid.uuid4()),
                    run_id=task.run_id,
                    command_type="cancel",
                    payload={"reason": "resource_suspended", "resource_id": resource_id},
                    created_by=self.actor.user_id,
                )
            )
            if task.status in {"queued", "paused"}:
                task.status = "cancelled"
                run.status = "cancelled"
            else:
                task.cancel_requested = True

    async def restore(self, resource_id: str) -> Resource:
        self._require_action(ResourceAction.SUSPEND)
        if self.actor.role != "super_admin":
            raise ResourcePermissionDenied("Only a super admin may restore a suspended resource")
        resource = await self.session.get(Resource, resource_id)
        if resource is None:
            raise ResourceNotFound(f"Resource {resource_id} not found")
        if resource.lifecycle_status != "suspended":
            raise ResourceConflict("Only a suspended resource may be restored")
        resource.lifecycle_status = "active"
        resource.authz_revision += 1
        await self.session.flush()
        return resource

    async def transfer_owner(
        self,
        resource_id: str,
        target_owner_id: str,
        *,
        new_slug: str | None = None,
    ) -> Resource:
        self._require_action(ResourceAction.TRANSFER)
        if self.actor.role != "super_admin":
            raise ResourcePermissionDenied("Only a super admin may transfer a resource")
        resource = await self.session.get(Resource, resource_id)
        if resource is None:
            raise ResourceNotFound(f"Resource {resource_id} not found")
        target_slug = new_slug or resource.slug
        if not target_slug.strip():
            raise ValueError("slug cannot be empty")
        collision = (
            await self.session.execute(
                select(Resource.id).where(
                    Resource.type == resource.type,
                    Resource.owner_id == target_owner_id,
                    Resource.slug == target_slug,
                    Resource.id != resource.id,
                )
            )
        ).scalar_one_or_none()
        if collision is not None:
            raise ResourceConflict(f"Target owner already has {resource.type} slug '{target_slug}'")

        previous_owner_id = resource.owner_id
        resource.owner_id = target_owner_id
        resource.slug = target_slug
        resource.visibility = "private"
        resource.scope_department_id = None
        resource.authz_revision += 1
        await self._withdraw_pending_applications(resource.id, trigger="ownership_transferred")
        await self._notify_dependent_owners(
            resource,
            event="ownership_transferred",
            detail={
                "previous_owner_id": previous_owner_id,
                "target_owner_id": target_owner_id,
                "visibility": "private",
            },
        )
        await self.session.flush()
        return resource

    async def govern_owner_deletion(
        self,
        owner_id: str,
        *,
        strategy: str,
        target_owner_id: str | None = None,
    ) -> list[Resource]:
        """Apply account deletion policy without hard-deleting catalog history."""

        self._require_action(ResourceAction.PURGE)
        if self.actor.role != "super_admin":
            raise ResourcePermissionDenied("Only a super admin may govern deleted-owner resources")
        if strategy not in {"transfer", "archive"}:
            raise ValueError("Owner deletion strategy must be transfer or archive")
        if strategy == "transfer":
            self._require_action(ResourceAction.TRANSFER)
            if target_owner_id is None:
                raise ValueError("target_owner_id is required for transfer")

        resources = list((await self.session.execute(select(Resource).where(Resource.owner_id == owner_id).order_by(Resource.id))).scalars())
        if strategy == "transfer":
            collisions = (
                list(
                    (
                        await self.session.execute(
                            select(Resource.type, Resource.slug).where(
                                Resource.owner_id == target_owner_id,
                                tuple_(Resource.type, Resource.slug).in_([(resource.type, resource.slug) for resource in resources]),
                            )
                        )
                    ).all()
                )
                if resources
                else []
            )
            if collisions:
                resource_type, slug = collisions[0]
                raise ResourceConflict(f"Target owner already has {resource_type} slug '{slug}'")
            for resource in resources:
                resource.owner_id = target_owner_id
                resource.visibility = "private"
                resource.scope_department_id = None
                resource.authz_revision += 1
                await self._withdraw_pending_applications(resource.id, trigger="owner_deleted_resource_transferred")
                await self._notify_dependent_owners(
                    resource,
                    event="owner_deleted_resource_transferred",
                    detail={
                        "previous_owner_id": owner_id,
                        "target_owner_id": target_owner_id,
                        "visibility": "private",
                    },
                )
        else:
            for resource in resources:
                if resource.lifecycle_status != "archived":
                    resource.lifecycle_status = "archived"
                    resource.authz_revision += 1
                await self._withdraw_pending_applications(resource.id, trigger="owner_deleted_resource_archived")
                await self._notify_dependent_owners(
                    resource,
                    event="owner_deleted_resource_archived",
                    detail={"previous_owner_id": owner_id},
                )
        await self.session.flush()
        return resources

    async def govern_department_deletion(
        self,
        department_id: str,
        *,
        target_department_id: str | None,
    ) -> list[Resource]:
        """Move department scope or immediately narrow it before department deletion."""

        self._require_action(ResourceAction.PURGE)
        if self.actor.role != "super_admin":
            raise ResourcePermissionDenied("Only a super admin may govern deleted-department resources")
        resources = list((await self.session.execute(select(Resource).where(Resource.scope_department_id == department_id).order_by(Resource.id))).scalars())
        for resource in resources:
            if target_department_id is None:
                resource.visibility = "private"
                resource.scope_department_id = None
            else:
                resource.scope_department_id = target_department_id
            resource.authz_revision += 1
            await self._withdraw_pending_applications(resource.id, trigger="department_scope_changed")
            await self._notify_dependent_owners(
                resource,
                event="department_scope_changed",
                detail={
                    "previous_department_id": department_id,
                    "target_department_id": target_department_id,
                    "visibility": resource.visibility,
                },
            )
        await self.session.flush()
        return resources

    async def get_owner_draft(self, resource_id: str) -> ResourceDraft:
        self._require_action(ResourceAction.READ)
        resource = await self.session.get(Resource, resource_id)
        if resource is None or resource.owner_id != self.actor.user_id:
            raise ResourceNotFound(f"Resource {resource_id} not found")
        draft = await self.session.get(ResourceDraft, resource_id)
        if draft is None:
            raise ResourceNotFound(f"Draft for resource {resource_id} not found")
        return draft

    async def save_draft(
        self,
        resource_id: str,
        *,
        expected_revision: int,
        content_hash: str,
        storage_key: str,
        content: dict | None = None,
    ) -> ResourceDraft:
        resource = await self._get_visible(resource_id)
        self.assert_modify(resource)
        if resource.draft_revision != expected_revision:
            raise ResourceConflict(f"Expected draft revision {expected_revision}, current draft revision is {resource.draft_revision}")
        revision = expected_revision + 1
        draft = await self.session.get(ResourceDraft, resource_id)
        if draft is None:
            draft = ResourceDraft(
                resource_id=resource.id,
                revision=revision,
                content_hash=content_hash,
                storage_key=storage_key,
                content=copy.deepcopy(content),
                modified_by=self.actor.user_id,
            )
            self.session.add(draft)
        else:
            draft.revision = revision
            draft.content_hash = content_hash
            draft.storage_key = storage_key
            draft.content = copy.deepcopy(content)
            draft.modified_by = self.actor.user_id
        resource.draft_revision = revision
        await self.session.flush()
        return draft

    async def publish(
        self,
        resource_id: str,
        *,
        expected_draft_revision: int,
        scan_result: dict,
    ) -> ResourceVersion:
        resource = await self._get_visible(resource_id)
        self.assert_modify(resource)
        draft = await self.session.get(ResourceDraft, resource_id)
        if draft is None or draft.revision != expected_draft_revision or resource.draft_revision != expected_draft_revision:
            raise ResourceConflict("Draft revision changed before publication")
        await self.assert_required_dependencies_ready(resource)
        version = ResourceVersion(
            id=str(uuid.uuid4()),
            resource_id=resource.id,
            version=resource.latest_version + 1,
            content_hash=draft.content_hash,
            storage_key=draft.storage_key,
            scan_result=dict(scan_result),
            content=copy.deepcopy(draft.content),
            created_by=self.actor.user_id,
        )
        self.session.add(version)
        resource.latest_version = version.version
        await self.session.delete(draft)
        await self.session.flush()
        return version

    async def get_published_content(self, resource_id: str, *, version: int | None = None) -> ResourceVersion:
        self._require_action(ResourceAction.READ)
        resource = await self._get_visible(resource_id)
        requested_version = resource.latest_version if version is None else version
        if requested_version < 1:
            raise ResourceNotFound(f"Published resource {resource_id} not found")
        published = (
            await self.session.execute(
                select(ResourceVersion).where(
                    ResourceVersion.resource_id == resource.id,
                    ResourceVersion.version == requested_version,
                )
            )
        ).scalar_one_or_none()
        if published is None:
            raise ResourceNotFound(f"Published resource {resource_id}@{requested_version} not found")
        return published

    async def rollback(
        self,
        resource_id: str,
        *,
        source_version: int,
        copied_storage_key: str | None = None,
    ) -> ResourceVersion:
        resource = await self._get_visible(resource_id)
        self.assert_modify(resource)
        source = (
            await self.session.execute(
                select(ResourceVersion).where(
                    ResourceVersion.resource_id == resource.id,
                    ResourceVersion.version == source_version,
                )
            )
        ).scalar_one_or_none()
        if source is None:
            raise ResourceNotFound(f"Published resource {resource_id}@{source_version} not found")
        version = ResourceVersion(
            id=str(uuid.uuid4()),
            resource_id=resource.id,
            version=resource.latest_version + 1,
            content_hash=source.content_hash,
            storage_key=copied_storage_key or source.storage_key,
            scan_result=dict(source.scan_result),
            content=copy.deepcopy(source.content),
            created_by=self.actor.user_id,
            source_resource_id=resource.id,
            source_version=source.version,
        )
        self.session.add(version)
        resource.latest_version = version.version
        await self.session.flush()
        return version

    @staticmethod
    def _assert_dependency_type(source: Resource, target: Resource) -> None:
        allowed_targets = {
            "skill": set(),
            "agent": {"skill", "knowledge_base"},
            "workflow": {"agent", "skill", "knowledge_base"},
            "knowledge_base": set(),
        }
        if target.type not in allowed_targets[source.type]:
            raise ResourceConflict(f"{source.type} resources cannot depend on {target.type} resources")

    @staticmethod
    def _visibility_closure_violation(
        source: Resource,
        target: Resource,
        *,
        source_visibility: str | None = None,
        source_department_id: str | None = None,
        target_visibility: str | None = None,
        target_department_id: str | None = None,
        actor_user_id: str | None = None,
    ) -> dict[str, object] | None:
        visibility = source.visibility if source_visibility is None else source_visibility
        department_id = source.scope_department_id if source_department_id is None else source_department_id
        resolved_target_visibility = target.visibility if target_visibility is None else target_visibility
        resolved_target_department_id = target.scope_department_id if target_department_id is None else target_department_id

        def _violation(required_visibility: str) -> dict[str, object]:
            violation: dict[str, object] = {
                "source": {"slug": source.slug, "display_name": source.display_name, "type": source.type},
                "target": {
                    "slug": target.slug,
                    "display_name": target.display_name,
                    "type": target.type,
                    "visibility": resolved_target_visibility,
                },
                "required_visibility": required_visibility,
            }
            if actor_user_id is not None:
                violation["owned_by_actor"] = target.owner_id == actor_user_id
            return violation

        if visibility == "public" and resolved_target_visibility != "public":
            return _violation("public")
        if visibility == "department":
            valid_department = resolved_target_visibility == "department" and resolved_target_department_id == department_id
            if resolved_target_visibility != "public" and not valid_department:
                return _violation("department")
        return None

    @staticmethod
    def _visibility_closure_message(
        source: Resource,
        *,
        source_visibility: str,
        violations: list[dict[str, object]],
    ) -> str:
        if source_visibility == "public":
            allowed = "public"
        else:
            allowed = "public or in the same department"
        deps = "; ".join(f'{v["target"]["type"]} "{v["target"]["slug"]}" (visibility {v["target"]["visibility"]})' for v in violations)
        guidance = "Publish the dependency first or remove it." if len(violations) == 1 else "Publish the dependencies first or remove them."
        return (
            f'Dependency violates visibility closure: {source.type} "{source.slug}" cannot be made {source_visibility} because it depends on {deps}; a {source_visibility} resource may only depend on resources that are {allowed}. {guidance}'
        )

    @staticmethod
    def _assert_visibility_closure(
        source: Resource,
        target: Resource,
        *,
        source_visibility: str | None = None,
        source_department_id: str | None = None,
        actor_user_id: str | None = None,
    ) -> None:
        violation = ResourceService._visibility_closure_violation(
            source,
            target,
            source_visibility=source_visibility,
            source_department_id=source_department_id,
            actor_user_id=actor_user_id,
        )
        if violation is None:
            return
        visibility = source.visibility if source_visibility is None else source_visibility
        raise VisibilityClosureError(
            ResourceService._visibility_closure_message(
                source,
                source_visibility=visibility,
                violations=[violation],
            ),
            [violation],
        )

    async def _visibility_closure_violations_for(
        self,
        source: Resource,
        *,
        source_visibility: str,
        source_department_id: str | None,
    ) -> list[dict[str, object]]:
        targets = list((await self.session.execute(select(Resource).join(ResourceDependency, ResourceDependency.target_resource_id == Resource.id).where(ResourceDependency.source_resource_id == source.id))).scalars())
        return [
            violation
            for violation in (
                self._visibility_closure_violation(
                    source,
                    target,
                    source_visibility=source_visibility,
                    source_department_id=source_department_id,
                    actor_user_id=self.actor.user_id,
                )
                for target in targets
            )
            if violation is not None
        ]

    async def assert_required_dependencies_ready(self, source: Resource) -> None:
        dependencies = list((await self.session.execute(select(ResourceDependency, Resource).join(Resource, Resource.id == ResourceDependency.target_resource_id).where(ResourceDependency.source_resource_id == source.id))).all())
        missing: list[str] = []
        for dependency, target in dependencies:
            if dependency.required is False or target.lifecycle_status != "active":
                if dependency.required is not False and target.lifecycle_status != "active":
                    missing.append(target.slug)
                continue
            if target.latest_version >= 1:
                continue
            if target.type == ResourceType.KNOWLEDGE_BASE.value:
                try:
                    await self._resolve_published_revision(target.id, None)
                except ResourceConflict:
                    missing.append(target.slug)
                continue
            missing.append(target.slug)
        if missing:
            raise ResourceConflict(f"Required resource dependencies are not published: {', '.join(missing)}")

    @staticmethod
    def _normalize_dependency_declaration(declaration: str | dict[str, object]) -> tuple[str, dict[str, object]]:
        if isinstance(declaration, str):
            return declaration, {}
        if not isinstance(declaration, dict):
            raise ResourceConflict("Resource dependency declaration must be a resource ID or mapping")
        resource_id = declaration.get("resource_id", declaration.get("target_resource_id"))
        if not isinstance(resource_id, str) or not resource_id:
            raise ResourceConflict("Resource dependency declaration requires resource_id")
        return resource_id, declaration

    async def _validate_dependency_declaration(
        self,
        target: Resource,
        options: dict[str, object],
    ) -> dict[str, object]:
        explicit = bool(options)
        mode = options.get("dependency_mode", "live")
        revision_id = options.get("revision_id")
        required = options.get("required", True)
        purpose = options.get("purpose")
        if mode not in {"live", "pinned"}:
            raise ResourceConflict("dependency_mode must be live or pinned")
        if not isinstance(required, bool):
            raise ResourceConflict("required must be a boolean")
        if purpose is not None and (not isinstance(purpose, str) or len(purpose) > 256):
            raise ResourceConflict("purpose must be at most 256 characters")
        if target.type != "knowledge_base" and (mode != "live" or revision_id is not None):
            raise ResourceConflict("Only KnowledgeBase dependencies support LIVE/PINNED revisions")
        if mode == "pinned":
            if not isinstance(revision_id, str) or not revision_id:
                raise ResourceConflict("revision_id is required for pinned dependencies")
            revision = (
                await self.session.execute(
                    select(KnowledgeRevision).where(
                        KnowledgeRevision.id == revision_id,
                        KnowledgeRevision.knowledge_base_id == target.id,
                    )
                )
            ).scalar_one_or_none()
            if revision is None:
                raise ResourceConflict("revision_id does not belong to the KnowledgeBase")
            if revision.status not in {"published", "superseded"}:
                raise ResourceConflict("revision_id must reference a published Knowledge Revision")
            if revision.integrity_status in UNUSABLE_INTEGRITY:
                raise ResourceConflict("revision_id is not usable: reconciliation flagged this revision as drifted")
        elif revision_id is not None:
            raise ResourceConflict("revision_id must be empty for live dependencies")
        if not explicit:
            return {
                "dependency_mode": None,
                "revision_id": None,
                "required": None,
                "purpose": None,
            }
        return {
            "dependency_mode": mode,
            "revision_id": revision_id,
            "required": required,
            "purpose": purpose,
        }

    async def replace_dependencies(self, resource_id: str, target_resource_ids: list[str | dict[str, object]]) -> list[ResourceDependency]:
        self._require_action(ResourceAction.USE)
        source = await self._get_visible(resource_id)
        self.assert_modify(source)
        declarations = [self._normalize_dependency_declaration(item) for item in target_resource_ids]
        target_ids = [target_id for target_id, _options in declarations]
        if len(target_ids) != len(set(target_ids)):
            raise ResourceConflict("Duplicate resource dependency")

        targets: list[tuple[Resource, dict[str, object]]] = []
        for target_id, options in declarations:
            if target_id == source.id:
                raise ResourceConflict("Resource dependency cycle: self dependency")
            target = await self._get_visible(target_id)
            self._assert_dependency_type(source, target)
            self._assert_visibility_closure(source, target, actor_user_id=self.actor.user_id)
            validated = await self._validate_dependency_declaration(target, options)
            targets.append((target, validated))

        await self.session.execute(delete(ResourceDependency).where(ResourceDependency.source_resource_id == source.id))
        dependencies = [
            ResourceDependency(
                id=str(uuid.uuid4()),
                source_resource_id=source.id,
                target_resource_id=target.id,
                **options,
            )
            for target, options in targets
        ]
        self.session.add_all(dependencies)
        await self.session.flush()
        return dependencies

    async def list_dependencies(self, resource_id: str) -> list[tuple[ResourceDependency, Resource]]:
        self._require_action(ResourceAction.READ)
        source = await self._get_visible(resource_id)
        rows = list(
            (
                await self.session.execute(
                    select(ResourceDependency, Resource).join(Resource, Resource.id == ResourceDependency.target_resource_id).where(ResourceDependency.source_resource_id == source.id).order_by(ResourceDependency.target_resource_id)
                )
            ).all()
        )
        for _dependency, target in rows:
            await self._get_visible(target.id, include_inactive=True)
        return rows

    async def _resolve_published_revision(self, resource_id: str, forced_revision_id: str | None) -> KnowledgeRevision:
        """Resolve the frozen knowledge revision a Run must use.

        LIVE dependencies take the KB's current published revision; a pinned
        dependency anchors on one explicit revision ID. Both reject when no
        usable published revision exists — a run never falls back to draft
        content or the mutable provider binding.

        A device-local import revision (#113) has no provider content, so it
        stays ``draft`` forever; it is runnable exactly when it is anchored —
        the LIVE pointer or an explicit PIN — and never otherwise.
        """

        kb_row = await self.session.get(KnowledgeBase, resource_id)
        if forced_revision_id is not None:
            query = select(KnowledgeRevision).where(
                KnowledgeRevision.id == forced_revision_id,
                KnowledgeRevision.knowledge_base_id == resource_id,
            )
        else:
            if kb_row is None or not kb_row.active_revision_id:
                raise ResourceConflict(f"KnowledgeBase {resource_id} has no published revision to run against")
            query = select(KnowledgeRevision).where(KnowledgeRevision.id == kb_row.active_revision_id)
        revision = (await self.session.execute(query)).scalar_one_or_none()
        # Imported lazily: knowledge.revisions imports this module for its
        # service types, so a module-level import would be circular.
        from app.agentplatform.knowledge.revisions import is_local_import_revision

        anchored = forced_revision_id is not None or (kb_row is not None and revision is not None and kb_row.active_revision_id == revision.id)
        local_statuses = {"draft"} if anchored and revision is not None and is_local_import_revision(revision) else set()
        if revision is None or revision.status not in {"published", "superseded"} | local_statuses:
            raise ResourceConflict(f"KnowledgeBase {resource_id} has no published revision to run against")
        if revision.integrity_status in UNUSABLE_INTEGRITY:
            raise ResourceConflict(f"KnowledgeBase {resource_id} active revision is drifted; reconciliation flagged it as {revision.integrity_status}")
        return revision

    async def resolve_dependency_closure(self, root_resource_id: str) -> list[ResolvedResource]:
        self._require_action(ResourceAction.USE)
        resolved: list[ResolvedResource] = []
        visited: set[str] = set()
        visiting: set[str] = set()

        from app.agentplatform.config.network_mode import is_offline

        offline_reader = None
        if is_offline():
            from app.agentplatform.resources.published_reader import PublishedResourceReader
            from app.agentplatform.resources.storage import ResourceStorage

            offline_reader = PublishedResourceReader(ResourceStorage(self._resolve_storage_base_dir()))

        async def visit(resource_id: str, forced_revision_id: str | None = None) -> None:
            if resource_id in visiting:
                raise ResourceConflict(f"Resource dependency cycle includes {resource_id}")
            if resource_id in visited:
                return
            visiting.add(resource_id)
            resource = await self._get_visible(resource_id)
            if resource.latest_version < 1:
                if resource.type != ResourceType.KNOWLEDGE_BASE.value:
                    raise ResourceConflict(f"Resource {resource_id} has no published version")
            knowledge_revision = None
            if resource.type == "knowledge_base":
                knowledge_revision = await self._resolve_published_revision(resource.id, forced_revision_id)
            if forced_revision_id is not None and resource.type != "knowledge_base":
                version = (
                    await self.session.execute(
                        select(ResourceVersion).where(
                            ResourceVersion.id == forced_revision_id,
                            ResourceVersion.resource_id == resource.id,
                        )
                    )
                ).scalar_one_or_none()
            else:
                version = (
                    await self.session.execute(
                        select(ResourceVersion).where(
                            ResourceVersion.resource_id == resource.id,
                            ResourceVersion.version == resource.latest_version,
                        )
                    )
                ).scalar_one_or_none()
            if version is None and knowledge_revision is not None:
                # Knowledge revisions are the canonical version source. Older
                # databases do not have a legacy ResourceVersion row for them;
                # snapshots still need the immutable revision number/hash pair.
                version = ResourceVersion(
                    id=knowledge_revision.id,
                    resource_id=resource.id,
                    version=knowledge_revision.revision_no,
                    content_hash=knowledge_revision.manifest_hash,
                    storage_key=f"knowledge-revisions/{knowledge_revision.id}",
                    scan_result={},
                    content=None,
                    created_by=knowledge_revision.created_by,
                )
            if version is None:
                raise ResourceConflict(f"Resource {resource_id} latest version is missing")
            if offline_reader is not None and resource.type == "skill":
                from app.agentplatform.skills.storage import is_skill_blocked_offline

                summary = await asyncio.to_thread(offline_reader.summarize_version, "skill", resource.id, version.version)
                if is_skill_blocked_offline(requires_internet=summary.requires_internet):
                    visiting.remove(resource_id)
                    visited.add(resource_id)
                    return
            resolved.append(ResolvedResource(resource=resource, version=version, knowledge_revision=knowledge_revision))
            edges = list((await self.session.execute(select(ResourceDependency).where(ResourceDependency.source_resource_id == resource.id).order_by(ResourceDependency.target_resource_id))).scalars())
            for edge in edges:
                try:
                    target = await self._get_visible(edge.target_resource_id)
                except ResourceNotFound:
                    if edge.required is False:
                        continue
                    raise
                self._assert_visibility_closure(resource, target, actor_user_id=self.actor.user_id)
                if edge.required is False and target.latest_version < 1:
                    continue
                await visit(edge.target_resource_id, edge.revision_id if edge.dependency_mode == "pinned" else None)
            visiting.remove(resource_id)
            visited.add(resource_id)

        await visit(root_resource_id)
        return resolved

    async def create_run_snapshot(
        self,
        run_id: str,
        root_resource_id: str,
        *,
        selected_resource_id: str | None = None,
        closure: list[ResolvedResource] | None = None,
    ) -> list[RunResourceSnapshot]:
        existing = (await self.session.execute(select(RunResourceSnapshot.id).where(RunResourceSnapshot.run_id == run_id).limit(1))).scalar_one_or_none()
        if existing is not None:
            raise ResourceConflict(f"Run {run_id} already has a resource snapshot")
        # T3: callers that already resolved the closure (e.g. for a Skill
        # check) pass it in so the graph is walked exactly once per Run.
        if closure is None:
            closure = await self.resolve_dependency_closure(root_resource_id)
        if selected_resource_id is not None:
            selected = next((item.resource for item in closure if item.resource.id == selected_resource_id), None)
            if selected is None or selected.type != "skill":
                raise ResourceConflict(f"Selected Skill {selected_resource_id} is outside the resource closure")
        knowledge_rows: dict[str, KnowledgeBase] = {}
        kb_ids = [item.resource.id for item in closure if item.resource.type == "knowledge_base" and item.knowledge_revision is not None]
        if kb_ids:
            rows = await self.session.execute(select(KnowledgeBase).where(KnowledgeBase.resource_id.in_(kb_ids)))
            knowledge_rows = {row.resource_id: row for row in rows.scalars()}
        snapshots = []
        for item in closure:
            revision = item.knowledge_revision
            kb_row = knowledge_rows.get(item.resource.id)
            frozen_profiles = (
                next(
                    (entry.get("knowledge_profiles") for entry in (revision.manifest_json or []) if isinstance(entry, dict) and isinstance(entry.get("knowledge_profiles"), dict)),
                    {},
                )
                if revision is not None
                else {}
            )
            # Revisions created before profile freezing have no historical
            # values; preserve their legacy snapshot behavior while new
            # candidates always carry an explicit frozen profile projection.
            if not frozen_profiles and kb_row is not None:
                frozen_profiles = {
                    "retrieval": dict(kb_row.retrieval_profile_json or {}),
                    "embedding": dict(kb_row.embedding_profile_json or {}),
                }
            retrieval_profile = frozen_profiles.get("retrieval", {}) if isinstance(frozen_profiles, dict) else {}
            embedding_profile = frozen_profiles.get("embedding", {}) if isinstance(frozen_profiles, dict) else {}
            snapshots.append(
                RunResourceSnapshot(
                    id=str(uuid.uuid4()),
                    run_id=run_id,
                    root_resource_id=root_resource_id,
                    resource_id=item.resource.id,
                    version=item.version.version,
                    content_hash=item.version.content_hash,
                    authz_revision=item.resource.authz_revision,
                    selection_role=("root" if item.resource.id == root_resource_id else "preferred" if item.resource.id == selected_resource_id else "resolved"),
                    knowledge_revision_id=revision.id if revision is not None else None,
                    knowledge_revision_no=revision.revision_no if revision is not None else None,
                    manifest_hash=revision.manifest_hash if revision is not None else None,
                    provider_type=kb_row.provider_type if revision is not None and kb_row is not None else None,
                    provider_dataset_id=revision.provider_dataset_id if revision is not None else None,
                    retrieval_profile_hash=_knowledge_profile_hash(retrieval_profile, kb_row.provider_type) if kb_row is not None else None,
                    embedding_profile_hash=_knowledge_profile_hash(embedding_profile, kb_row.provider_type) if kb_row is not None else None,
                    retrieval_profile_json=retrieval_profile if kb_row is not None else None,
                    embedding_profile_json=embedding_profile if kb_row is not None else None,
                )
            )
        self.session.add_all(snapshots)
        await self.session.flush()
        return snapshots

    async def fork(
        self,
        source_resource_id: str,
        *,
        slug: str,
        display_name: str,
        copied_storage_key: str,
        target_resource_id: str | None = None,
    ) -> Resource:
        self._require_action(ResourceAction.WRITE)
        source = await self.resolve_for_use(source_resource_id)
        source_version = await self.get_published_content(source.id)
        collision = (
            await self.session.execute(
                select(Resource.id).where(
                    Resource.type == source.type,
                    Resource.owner_id == self.actor.user_id,
                    Resource.slug == slug,
                )
            )
        ).scalar_one_or_none()
        if collision is not None:
            raise ResourceConflict(f"Current owner already has {source.type} slug '{slug}'")

        edges = list((await self.session.execute(select(ResourceDependency).where(ResourceDependency.source_resource_id == source.id))).scalars())
        for edge in edges:
            await self._get_visible(edge.target_resource_id)

        resource = Resource(
            id=target_resource_id or str(uuid.uuid4()),
            type=source.type,
            slug=slug,
            display_name=display_name,
            owner_id=self.actor.user_id,
            visibility="private",
            scope_department_id=None,
            lifecycle_status="active",
            latest_version=1,
            draft_revision=0,
            storage_kind=source.storage_kind,
            storage_key=copied_storage_key,
            provenance=ResourceProvenance.USER.value,
            system_owned=False,
            authz_revision=1,
        )
        self.session.add(resource)
        self.session.add(
            ResourceVersion(
                id=str(uuid.uuid4()),
                resource_id=resource.id,
                version=1,
                content_hash=source_version.content_hash,
                storage_key=copied_storage_key,
                scan_result=dict(source_version.scan_result),
                content=copy.deepcopy(source_version.content),
                created_by=self.actor.user_id,
                source_resource_id=source.id,
                source_version=source_version.version,
            )
        )
        self.session.add_all(
            [
                ResourceDependency(
                    id=str(uuid.uuid4()),
                    source_resource_id=resource.id,
                    target_resource_id=edge.target_resource_id,
                    # Carry the declaration options so a pinned (revision-
                    # anchored) dependency does not silently become live and
                    # drift with the target's latest revision after the fork.
                    dependency_mode=edge.dependency_mode,
                    revision_id=edge.revision_id,
                    required=edge.required,
                    purpose=edge.purpose,
                )
                for edge in edges
            ]
        )
        await self.session.flush()
        return resource
