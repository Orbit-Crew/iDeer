"""Creation, approval, favorite, and administrative lifecycle contracts."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
import app.agentplatform.rbac_models  # noqa: F401 - register users_ext
import app.agentplatform.resource_models  # noqa: F401 - register resource tables
import app.agentplatform.visibility_models  # noqa: F401 - register visibility tables
from app.agentplatform import rbac_models as _rbac_models  # noqa: F401
from app.agentplatform import resource_models as _resource_models  # noqa: F401
from app.agentplatform.audit_model import AuditLog
from app.agentplatform.knowledge.models import KnowledgeBase, KnowledgeRevision
from app.agentplatform.rbac_models import UserModel, UserRole
from app.agentplatform.resource_models import (
    Resource,
    ResourceDependency,
    ResourceFavorite,
    ResourceNotification,
    ResourceVersion,
    RunResourceSnapshot,
)
from app.agentplatform.resources.service import (
    ResourceAction,
    ResourceActor,
    ResourceConflict,
    ResourceNotFound,
    ResourcePermissionDenied,
    ResourceService,
)
from app.agentplatform.visibility_models import VisibilityApplication
from deerflow.persistence.base import Base
from deerflow.persistence.base import Base as DeerFlowBase
from deerflow.persistence.models.workflow_v2 import WorkflowCommandRow, WorkflowTaskRow, WorkflowV2RunRow


@pytest_asyncio.fixture
async def session(tmp_path) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'governance.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(DeerFlowBase.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()


def _actor(
    user_id: str,
    *,
    role: str = "user",
    department_id: str | None = "dept-a",
    permissions: set[ResourceAction] | None = None,
) -> ResourceActor:
    return ResourceActor(
        user_id=user_id,
        role=role,
        department_id=department_id,
        permissions=frozenset(
            permissions
            or {
                ResourceAction.READ,
                ResourceAction.USE,
                ResourceAction.WRITE,
            }
        ),
    )


def _resource(
    resource_id: str,
    *,
    owner_id: str = "owner",
    visibility: str = "private",
    department_id: str | None = None,
    lifecycle_status: str = "active",
) -> Resource:
    return Resource(
        id=resource_id,
        type="agent",
        slug=f"slug-{resource_id}",
        display_name=resource_id,
        owner_id=owner_id,
        visibility=visibility,
        scope_department_id=department_id,
        lifecycle_status=lifecycle_status,
        latest_version=1,
        draft_revision=0,
        storage_kind="filesystem",
        storage_key=f"agents/{resource_id}",
        system_owned=False,
        authz_revision=1,
    )


def _version(resource: Resource) -> ResourceVersion:
    return ResourceVersion(
        id=f"version-{resource.id}",
        resource_id=resource.id,
        version=1,
        content_hash="a" * 64,
        storage_key=f"agents/{resource.id}/versions/1",
        scan_result={"status": "clean"},
        created_by=resource.owner_id,
    )


@pytest.mark.asyncio
async def test_create_resource_uses_uuid_and_rejects_invalid_storage_pairing(session: AsyncSession) -> None:
    service = ResourceService(session, _actor("owner"))

    resource = await service.create_resource(
        resource_type="agent",
        slug="writer",
        display_name="Writer",
        storage_kind="filesystem",
    )

    assert resource.owner_id == "owner"
    assert resource.visibility == "private"
    assert resource.storage_key == f"agents/{resource.id}"
    assert len(resource.id) == 36
    with pytest.raises(ValueError, match="database storage"):
        await service.create_resource(
            resource_type="workflow",
            slug="bad-workflow",
            display_name="Bad",
            storage_kind="filesystem",
        )


@pytest.mark.asyncio
async def test_favorite_requires_visibility_and_is_idempotent(session: AsyncSession) -> None:
    visible = _resource("visible", owner_id="other", visibility="public")
    hidden = _resource("hidden", owner_id="other")
    session.add_all([visible, hidden])
    await session.commit()
    service = ResourceService(session, _actor("runner"))

    first = await service.favorite(visible.id)
    second = await service.favorite(visible.id)

    assert first.resource_id == second.resource_id == visible.id
    assert len(list((await session.execute(select(ResourceFavorite))).scalars())) == 1
    with pytest.raises(ResourceNotFound):
        await service.favorite(hidden.id)
    assert await service.unfavorite(visible.id) is True
    assert await service.unfavorite(visible.id) is False


@pytest.mark.asyncio
async def test_visibility_reduction_notifies_every_affected_upstream_owner(
    session: AsyncSession,
) -> None:
    target = _resource("shared", visibility="public")
    dependent = _resource("dependent", owner_id="upstream", visibility="public")
    session.add_all(
        [
            target,
            dependent,
            ResourceDependency(
                id="dependency",
                source_resource_id=dependent.id,
                target_resource_id=target.id,
            ),
        ]
    )
    await session.commit()

    await ResourceService(session, _actor("owner")).change_visibility(
        target.id,
        "private",
    )
    notification = (await session.execute(select(ResourceNotification))).scalar_one()

    assert notification.recipient_id == "upstream"
    assert notification.resource_id == target.id
    assert notification.event == "visibility_reduced"
    assert notification.detail["dependent_resource_ids"] == [dependent.id]


@pytest.mark.asyncio
async def test_visibility_application_freezes_version_and_hash_and_prevents_duplicate_pending(
    session: AsyncSession,
) -> None:
    resource = _resource("share")
    session.add_all([resource, _version(resource)])
    await session.commit()
    service = ResourceService(session, _actor("owner"))

    application = await service.request_visibility(
        resource.id,
        target_visibility="department",
        scope_department_id="dept-a",
        reason="share within department",
    )

    assert application.canonical_resource_id == resource.id
    assert application.requested_version == 1
    assert application.requested_hash == "a" * 64
    with pytest.raises(ResourceConflict, match="pending"):
        await service.request_visibility(
            resource.id,
            target_visibility="department",
            scope_department_id="dept-a",
            reason="duplicate",
        )


@pytest.mark.asyncio
async def test_knowledge_revision_is_publish_anchor_for_visibility_application(session: AsyncSession) -> None:
    resource = _resource("knowledge-share")
    resource.type = "knowledge_base"
    resource.storage_kind = "database"
    resource.storage_key = "knowledge_bases/knowledge-share"
    resource.latest_version = 0
    knowledge_base = KnowledgeBase(resource_id=resource.id, initialization_status="ready")
    revision = KnowledgeRevision(
        id="knowledge-revision-1",
        knowledge_base_id=resource.id,
        revision_no=1,
        status="published",
        manifest_hash="b" * 64,
        document_count=1,
        integrity_status="verified",
        created_by="owner",
    )
    knowledge_base.active_revision_id = revision.id
    session.add_all([resource, knowledge_base, revision])
    await session.commit()

    application = await ResourceService(session, _actor("owner")).request_visibility(
        resource.id,
        target_visibility="public",
        scope_department_id=None,
        reason="share published knowledge revision",
    )

    assert application.requested_version == revision.revision_no
    assert application.requested_hash == revision.manifest_hash

    reviewed = await ResourceService(
        session,
        _actor(
            "reviewer",
            role="super_admin",
            permissions={ResourceAction.READ, ResourceAction.APPROVE},
        ),
    ).review_visibility_application(
        application.id,
        approve=True,
        comment="approved published knowledge revision",
        expected_version=application.version,
    )

    assert reviewed.status == "approved"
    assert resource.visibility == "public"


@pytest.mark.asyncio
async def test_department_admin_queries_and_approves_only_own_department(session: AsyncSession) -> None:
    own = _resource("own-dept", department_id=None)
    other = _resource("other-dept", owner_id="other", department_id=None)
    session.add_all([own, other, _version(own), _version(other)])
    await session.commit()
    await ResourceService(session, _actor("owner", department_id="dept-a")).request_visibility(
        own.id,
        target_visibility="department",
        scope_department_id="dept-a",
        reason="own department",
    )
    await ResourceService(session, _actor("other", department_id="dept-b")).request_visibility(
        other.id,
        target_visibility="department",
        scope_department_id="dept-b",
        reason="other department",
    )
    reviewer = ResourceService(
        session,
        _actor(
            "reviewer",
            role="department_admin",
            department_id="dept-a",
            permissions={ResourceAction.READ, ResourceAction.APPROVE},
        ),
    )

    pending = await reviewer.list_pending_visibility_applications(offset=0, limit=20)

    assert [item.canonical_resource_id for item in pending.items] == [own.id]
    with pytest.raises(ResourceConflict, match="version changed"):
        await reviewer.review_visibility_application(
            pending.items[0].id,
            approve=True,
            comment="stale",
            expected_version=2,
        )
    approved = await reviewer.review_visibility_application(
        pending.items[0].id,
        approve=True,
        comment="ok",
        expected_version=1,
    )
    assert approved.status == "approved"
    assert approved.version == 2
    assert own.visibility == "department"
    assert own.scope_department_id == "dept-a"
    other_application = (await session.execute(select(VisibilityApplication).where(VisibilityApplication.canonical_resource_id == other.id))).scalar_one()
    with pytest.raises(ResourcePermissionDenied, match="department"):
        await reviewer.review_visibility_application(other_application.id, approve=True, comment="wrong scope")


@pytest.mark.asyncio
async def test_approved_department_rescope_triggers_closure_impact_and_repair(
    session: AsyncSession,
) -> None:
    """A department→department re-point keeps the rank but changes who can see
    the resource, so it must trigger the reduction impact analysis and cascade
    repair like any narrowing instead of silently breaking dependents
    (report 02-M3)."""
    resource = _resource("shared-agent", visibility="department", department_id="dept-a")
    dependent = _resource("dept-a-flow", owner_id="upstream", visibility="department", department_id="dept-a")
    session.add_all(
        [
            resource,
            dependent,
            _version(resource),
            ResourceDependency(id="dep-edge", source_resource_id=dependent.id, target_resource_id=resource.id),
        ]
    )
    await session.commit()

    owner = ResourceService(session, _actor("owner", department_id="dept-b"))
    impact = await owner.visibility_reduction_impact(resource.id, "department", scope_department_id="dept-b")
    assert impact["total"] == 1, "same-rank department re-point skipped the impact analysis"

    application = await owner.request_visibility(
        resource.id,
        target_visibility="department",
        scope_department_id="dept-b",
        reason="move to dept-b",
    )
    reviewer = ResourceService(
        session,
        _actor(
            "admin",
            role="super_admin",
            permissions={ResourceAction.READ, ResourceAction.APPROVE, ResourceAction.WRITE},
        ),
    )
    await reviewer.review_visibility_application(application.id, approve=True, comment="rescope", expected_version=application.version)

    repaired = await session.get(Resource, dependent.id)
    assert (repaired.visibility, repaired.scope_department_id) == ("private", None)
    notifications = list((await session.execute(select(ResourceNotification).where(ResourceNotification.recipient_id == "upstream"))).scalars())
    assert any(notification.event == "visibility_reduced_cascade" for notification in notifications)


@pytest.mark.asyncio
async def test_super_admin_can_restore_suspended_resource_without_editing_content(session: AsyncSession) -> None:
    resource = _resource("restore", lifecycle_status="suspended")
    session.add(resource)
    await session.commit()
    service = ResourceService(
        session,
        _actor(
            "admin",
            role="super_admin",
            permissions={ResourceAction.READ, ResourceAction.SUSPEND},
        ),
    )

    restored = await service.restore(resource.id)

    assert restored.lifecycle_status == "active"
    assert restored.authz_revision == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("task_status", ["queued", "paused", "running"])
async def test_emergency_suspend_cancels_active_snapshotted_workflow_runs(
    session: AsyncSession,
    task_status: str,
) -> None:
    resource = _resource("emergency", owner_id="owner", visibility="public")
    run_id = f"run-{task_status}"
    session.add_all(
        [
            resource,
            WorkflowV2RunRow(
                run_id=run_id,
                workflow_name="flow",
                definition_version=1,
                checkpoint_thread_id=f"thread-{task_status}",
                status=task_status,
                inputs={},
                snapshot={},
                event_seq=0,
                created_by="runner",
            ),
            WorkflowTaskRow(
                task_id=f"task-{task_status}",
                run_id=run_id,
                status=task_status,
                attempts=1,
                cancel_requested=False,
            ),
            RunResourceSnapshot(
                id=f"snapshot-{task_status}",
                run_id=run_id,
                root_resource_id=resource.id,
                resource_id=resource.id,
                version=1,
                content_hash="a" * 64,
                authz_revision=1,
            ),
        ]
    )
    await session.commit()
    service = ResourceService(
        session,
        _actor(
            "admin",
            role="super_admin",
            permissions={ResourceAction.READ, ResourceAction.SUSPEND},
        ),
    )

    await service.suspend(resource.id)

    task = (await session.execute(select(WorkflowTaskRow).where(WorkflowTaskRow.run_id == run_id))).scalar_one()
    run = await session.get(WorkflowV2RunRow, run_id)
    command = (await session.execute(select(WorkflowCommandRow).where(WorkflowCommandRow.run_id == run_id))).scalar_one()
    if task_status == "running":
        assert task.cancel_requested is True
        assert run is not None and run.status == "running"
    else:
        assert task.status == "cancelled"
        assert run is not None and run.status == "cancelled"
    assert command.command_type == "cancel"
    assert command.created_by == "admin"


@pytest.mark.asyncio
async def test_user_deletion_governance_transfers_or_archives_without_changing_uuid(session: AsyncSession) -> None:
    transferable = _resource("transferable", owner_id="deleted-user", visibility="public")
    archivable = _resource("archivable", owner_id="archive-user", visibility="department", department_id="dept-a")
    session.add_all([transferable, archivable])
    await session.commit()
    service = ResourceService(
        session,
        _actor(
            "admin",
            role="super_admin",
            permissions={ResourceAction.READ, ResourceAction.TRANSFER, ResourceAction.PURGE},
        ),
    )

    transferred = await service.govern_owner_deletion(
        "deleted-user",
        strategy="transfer",
        target_owner_id="target-user",
    )
    archived = await service.govern_owner_deletion("archive-user", strategy="archive")

    assert [(item.id, item.owner_id, item.visibility) for item in transferred] == [("transferable", "target-user", "private")]
    assert [(item.id, item.owner_id, item.lifecycle_status) for item in archived] == [("archivable", "archive-user", "archived")]


@pytest.mark.asyncio
async def test_department_deletion_governance_reassigns_or_downgrades_scope(session: AsyncSession) -> None:
    reassigned = _resource(
        "reassigned",
        owner_id="owner",
        visibility="department",
        department_id="deleted-dept",
    )
    downgraded = _resource(
        "downgraded",
        owner_id="owner",
        visibility="department",
        department_id="other-deleted-dept",
    )
    session.add_all([reassigned, downgraded])
    await session.commit()
    service = ResourceService(
        session,
        _actor(
            "admin",
            role="super_admin",
            permissions={ResourceAction.READ, ResourceAction.TRANSFER, ResourceAction.PURGE},
        ),
    )

    await service.govern_department_deletion("deleted-dept", target_department_id="target-dept")
    await service.govern_department_deletion("other-deleted-dept", target_department_id=None)

    assert (reassigned.visibility, reassigned.scope_department_id, reassigned.authz_revision) == (
        "department",
        "target-dept",
        2,
    )
    assert (downgraded.visibility, downgraded.scope_department_id, downgraded.authz_revision) == (
        "private",
        None,
        2,
    )


def _skill_resource(
    resource_id: str,
    *,
    owner_id: str = "owner",
    visibility: str = "private",
    department_id: str | None = None,
    system_owned: bool = False,
) -> Resource:
    return Resource(
        id=resource_id,
        type="skill",
        slug=f"slug-{resource_id}",
        display_name=resource_id,
        owner_id=owner_id,
        visibility=visibility,
        scope_department_id=department_id,
        lifecycle_status="active",
        latest_version=1,
        draft_revision=0,
        storage_kind="filesystem",
        storage_key=f"skills/{resource_id}",
        system_owned=system_owned,
        authz_revision=1,
    )


def _dependency(edge_id: str, source_id: str, target_id: str) -> ResourceDependency:
    return ResourceDependency(id=edge_id, source_resource_id=source_id, target_resource_id=target_id)


@pytest.mark.asyncio
async def test_visibility_reduction_impact_lists_direct_and_transitive_dependents(session: AsyncSession) -> None:
    skill = _skill_resource("shared-skill", visibility="public")
    agent = _resource("public-agent", owner_id="alice", visibility="public")
    workflow = _resource("public-workflow", owner_id="bob", visibility="public")
    session.add_all(
        [
            skill,
            agent,
            workflow,
            _dependency("e1", agent.id, skill.id),
            _dependency("e2", workflow.id, agent.id),
        ]
    )
    await session.commit()

    impact = await ResourceService(session, _actor("owner")).visibility_reduction_impact(skill.id, "private")

    assert impact["total"] == 2
    assert [item["resource_id"] for item in impact["direct"]] == ["public-agent"]
    assert [item["resource_id"] for item in impact["transitive"]] == ["public-workflow"]
    assert impact["blocked_count"] == 0
    assert impact["impacted"][0]["proposed_visibility"] == "private"
    assert impact["impacted"][0]["owned_by_actor"] is False


@pytest.mark.asyncio
async def test_visibility_reduction_impact_is_empty_without_dependents_or_reduction(session: AsyncSession) -> None:
    skill = _skill_resource("lonely-skill", visibility="public")
    session.add(skill)
    await session.commit()
    service = ResourceService(session, _actor("owner"))

    reduced = await service.visibility_reduction_impact(skill.id, "private")
    expanded = await service.visibility_reduction_impact(skill.id, "public")

    assert reduced["total"] == 0 and reduced["direct"] == [] and reduced["transitive"] == []
    assert expanded["total"] == 0


@pytest.mark.asyncio
async def test_visibility_reduction_impact_requires_owner(session: AsyncSession) -> None:
    skill = _skill_resource("others-skill", owner_id="someone", visibility="public")
    session.add(skill)
    await session.commit()

    with pytest.raises(ResourcePermissionDenied):
        await ResourceService(session, _actor("owner")).visibility_reduction_impact(skill.id, "private")


@pytest.mark.asyncio
async def test_visibility_reduction_impact_marks_system_owned_dependents_blocked(session: AsyncSession) -> None:
    skill = _skill_resource("shared-skill", visibility="public")
    bundled = _resource("bundled-agent", owner_id="bob", visibility="public")
    bundled.system_owned = True
    session.add_all([skill, bundled, _dependency("e1", bundled.id, skill.id)])
    await session.commit()

    impact = await ResourceService(session, _actor("owner")).visibility_reduction_impact(skill.id, "private")

    assert impact["blocked_count"] == 1
    assert impact["direct"][0]["blocked"] is True
    assert impact["direct"][0]["proposed_visibility"] == "public"


@pytest.mark.asyncio
async def test_cascade_repair_reduces_dependents_and_notifies_their_owners(session: AsyncSession) -> None:
    skill = _skill_resource("shared-skill", visibility="public")
    agent = _resource("public-agent", owner_id="alice", visibility="public")
    workflow = _resource("public-workflow", owner_id="bob", visibility="public")
    session.add_all(
        [
            skill,
            agent,
            workflow,
            _dependency("e1", agent.id, skill.id),
            _dependency("e2", workflow.id, agent.id),
        ]
    )
    await session.commit()
    service = ResourceService(session, _actor("owner"))

    changed = await service.change_visibility(skill.id, "private", cascade=True)

    assert changed.visibility == "private"
    assert (await session.get(Resource, agent.id)).visibility == "private"
    assert (await session.get(Resource, workflow.id)).visibility == "private"
    assert (await session.get(Resource, workflow.id)).scope_department_id is None
    assert (await session.get(Resource, workflow.id)).authz_revision == 2

    alice_notifications = list((await session.execute(select(ResourceNotification).where(ResourceNotification.recipient_id == "alice"))).scalars())
    assert [item.event for item in alice_notifications] == ["visibility_reduced_cascade"]
    assert alice_notifications[0].resource_id == agent.id
    assert alice_notifications[0].detail["source_slug"] == skill.slug
    bob_notifications = list((await session.execute(select(ResourceNotification).where(ResourceNotification.recipient_id == "bob"))).scalars())
    assert any(item.resource_id == workflow.id and item.event == "visibility_reduced_cascade" for item in bob_notifications)


@pytest.mark.asyncio
async def test_cascade_skips_system_owned_dependents(session: AsyncSession) -> None:
    skill = _skill_resource("shared-skill", visibility="public")
    bundled = _resource("bundled-agent", owner_id="bob", visibility="public")
    bundled.system_owned = True
    session.add_all([skill, bundled, _dependency("e1", bundled.id, skill.id)])
    await session.commit()
    service = ResourceService(session, _actor("owner"))

    await service.change_visibility(skill.id, "private", cascade=True)

    assert (await session.get(Resource, bundled.id)).visibility == "public"


@pytest.mark.asyncio
async def test_cascade_without_flag_keeps_dependents_and_notifies_directly(session: AsyncSession) -> None:
    skill = _skill_resource("shared-skill", visibility="public")
    agent = _resource("public-agent", owner_id="alice", visibility="public")
    session.add_all([skill, agent, _dependency("e1", agent.id, skill.id)])
    await session.commit()
    service = ResourceService(session, _actor("owner"))

    await service.change_visibility(skill.id, "private")

    assert (await session.get(Resource, agent.id)).visibility == "public"
    notification = (await session.execute(select(ResourceNotification))).scalar_one()
    assert notification.event == "visibility_reduced"
    assert notification.detail["dependent_resource_ids"] == [agent.id]
    assert notification.detail["dependent_display_names"] == [agent.display_name]
    assert notification.detail["resource_slug"] == skill.slug


@pytest.mark.asyncio
async def test_super_admin_alert_only_when_other_owners_are_impacted(session: AsyncSession) -> None:
    session.add(UserModel(id="sadmin", username="sadmin", role=UserRole.SUPER_ADMIN.value, disabled=False))
    skill = _skill_resource("shared-skill", visibility="public")
    agent = _resource("public-agent", owner_id="alice", visibility="public")
    session.add_all([skill, agent, _dependency("e1", agent.id, skill.id)])
    await session.commit()
    service = ResourceService(session, _actor("owner"))

    await service.change_visibility(skill.id, "private")

    admin_notifications = list((await session.execute(select(ResourceNotification).where(ResourceNotification.recipient_id == "sadmin"))).scalars())
    assert len(admin_notifications) == 1
    assert admin_notifications[0].event == "admin_visibility_reduced"
    assert admin_notifications[0].detail["impacted_count"] == 1
    assert admin_notifications[0].detail["previous_visibility"] == "public"

    own_skill = _skill_resource("own-skill", visibility="public")
    own_agent = _resource("own-agent", owner_id="owner", visibility="public")
    session.add_all([own_skill, own_agent, _dependency("e2", own_agent.id, own_skill.id)])
    await session.commit()

    await service.change_visibility(own_skill.id, "private")

    admin_notifications = list((await session.execute(select(ResourceNotification).where(ResourceNotification.recipient_id == "sadmin"))).scalars())
    assert len(admin_notifications) == 1


@pytest.mark.asyncio
async def test_withdraw_visibility_application_enforces_owner_and_lock(session: AsyncSession) -> None:
    resource = _resource("withdraw-res")
    session.add_all([resource, _version(resource)])
    await session.commit()
    application = await ResourceService(session, _actor("owner")).request_visibility(
        resource.id,
        target_visibility="public",
        scope_department_id=None,
        reason="needs access",
    )
    service = ResourceService(session, _actor("owner"))

    with pytest.raises(ResourcePermissionDenied, match="own applications"):
        await ResourceService(session, _actor("stranger")).withdraw_visibility_application(
            application.id,
            expected_version=1,
        )
    with pytest.raises(ResourceConflict, match="Version mismatch"):
        await service.withdraw_visibility_application(application.id, expected_version=3)

    withdrawn = await service.withdraw_visibility_application(application.id, expected_version=1)

    assert (withdrawn.status, withdrawn.version) == ("withdrawn", 2)
    with pytest.raises(ValueError, match="pending"):
        await service.withdraw_visibility_application(application.id, expected_version=2)
    with pytest.raises(ResourceNotFound, match="not found"):
        await service.withdraw_visibility_application("missing-id", expected_version=1)


@pytest.mark.asyncio
async def test_withdraw_accepts_legacy_rows_without_canonical_binding(session: AsyncSession) -> None:
    legacy = VisibilityApplication(
        id="legacy-withdraw",
        resource_type="skill",
        resource_id="legacy-skill",
        canonical_resource_id=None,
        requested_version=None,
        requested_hash=None,
        applicant_id="owner",
        current_visibility="private",
        target_visibility="public",
        department_id=None,
        reason="pre-governance",
        status="pending",
        version=1,
    )
    session.add(legacy)
    await session.commit()

    withdrawn = await ResourceService(session, _actor("owner")).withdraw_visibility_application(
        legacy.id,
        expected_version=1,
    )

    assert withdrawn.status == "withdrawn"
    assert withdrawn.version == 2


@pytest.mark.asyncio
async def test_list_visibility_applications_scopes_and_filters(session: AsyncSession) -> None:
    resource_a = _resource("list-res-a", owner_id="owner-a")
    resource_b = _resource("list-res-b", owner_id="owner-b")
    session.add_all([resource_a, resource_b, _version(resource_a), _version(resource_b)])
    await session.commit()
    app_a = await ResourceService(session, _actor("owner-a", department_id="dept-a")).request_visibility(
        resource_a.id,
        target_visibility="public",
        scope_department_id=None,
        reason="a",
    )
    app_b = await ResourceService(session, _actor("owner-b", department_id="dept-b")).request_visibility(
        resource_b.id,
        target_visibility="public",
        scope_department_id=None,
        reason="b",
    )
    legacy = VisibilityApplication(
        id="legacy-listed",
        resource_type="skill",
        resource_id="legacy-list-res",
        canonical_resource_id=None,
        requested_version=None,
        requested_hash=None,
        applicant_id="legacy-applicant",
        current_visibility="private",
        target_visibility="public",
        department_id="dept-a",
        reason="pre-governance",
        status="pending",
        version=1,
    )
    session.add(legacy)
    await session.commit()
    approve_permissions = {ResourceAction.READ, ResourceAction.APPROVE}
    super_admin = _actor("root", role="super_admin", permissions=approve_permissions)

    canonical_pending = await ResourceService(session, super_admin).list_visibility_applications()

    assert canonical_pending.total == 2
    assert {item.canonical_resource_id for item in canonical_pending.items} == {resource_a.id, resource_b.id}

    everything = await ResourceService(session, super_admin).list_visibility_applications(
        include_all_statuses=True,
        canonical_only=False,
    )

    assert everything.total == 3
    assert {item.id for item in everything.items} == {app_a.id, app_b.id, legacy.id}

    dept_admin = _actor("admin-a", role="department_admin", department_id="dept-a", permissions=approve_permissions)
    scoped = await ResourceService(session, dept_admin).list_visibility_applications(canonical_only=False)

    assert scoped.total == 2
    assert {item.id for item in scoped.items} == {app_a.id, legacy.id}

    filtered = await ResourceService(session, super_admin).list_visibility_applications(applicant_id="owner-a")

    assert [item.id for item in filtered.items] == [app_a.id]

    paged = await ResourceService(session, super_admin).list_visibility_applications(
        include_all_statuses=True,
        canonical_only=False,
        offset=1,
        limit=1,
    )

    assert paged.total == 3
    assert len(paged.items) == 1

    with pytest.raises(ValueError, match="limit"):
        await ResourceService(session, super_admin).list_visibility_applications(limit=0)
    with pytest.raises(ValueError, match="offset"):
        await ResourceService(session, super_admin).list_visibility_applications(offset=-1)

    with pytest.raises(ResourcePermissionDenied, match="Permission denied: resources:approve"):
        await ResourceService(session, _actor("plain")).list_visibility_applications()

    # An APPROVE holder without an admin role is still rejected by the scoping rule.
    approve_only_user = _actor("plain-approver", permissions=approve_permissions)
    with pytest.raises(ResourcePermissionDenied, match="authorized admin"):
        await ResourceService(session, approve_only_user).list_visibility_applications()


@pytest.mark.asyncio
async def test_review_visibility_application_classification(session: AsyncSession) -> None:
    resource = _resource("review-res")
    session.add_all([resource, _version(resource)])
    await session.commit()
    application = await ResourceService(session, _actor("owner", department_id="dept-a")).request_visibility(
        resource.id,
        target_visibility="public",
        scope_department_id=None,
        reason="needs access",
    )
    legacy = VisibilityApplication(
        id="legacy-review",
        resource_type="skill",
        resource_id="legacy-review-res",
        canonical_resource_id=None,
        requested_version=None,
        requested_hash=None,
        applicant_id="owner",
        current_visibility="private",
        target_visibility="public",
        department_id="dept-a",
        reason="pre-governance",
        status="pending",
        version=1,
    )
    session.add(legacy)
    await session.commit()
    approve_permissions = {ResourceAction.READ, ResourceAction.APPROVE}

    self_reviewer = _actor("owner", role="department_admin", department_id="dept-a", permissions=approve_permissions)
    with pytest.raises(ResourcePermissionDenied, match="Cannot review your own application"):
        await ResourceService(session, self_reviewer).review_visibility_application(
            application.id,
            approve=True,
            comment="self",
            expected_version=1,
        )

    super_admin = _actor("root", role="super_admin", permissions=approve_permissions)
    with pytest.raises(ResourceNotFound, match="not linked to a canonical resource"):
        await ResourceService(session, super_admin).review_visibility_application(
            legacy.id,
            approve=True,
            comment="legacy",
        )

    dept_less_admin = _actor("dept-less-admin", role="department_admin", department_id=None, permissions=approve_permissions)
    with pytest.raises(ResourcePermissionDenied, match="own department"):
        await ResourceService(session, dept_less_admin).review_visibility_application(
            application.id,
            approve=True,
            comment="out of scope",
            expected_version=1,
        )

    approved = await ResourceService(session, super_admin).review_visibility_application(
        application.id,
        approve=True,
        comment="ok",
        expected_version=1,
    )

    assert approved.status == "approved"
    assert resource.visibility == "public"
    with pytest.raises(ValueError, match="not pending"):
        await ResourceService(session, super_admin).review_visibility_application(
            application.id,
            approve=False,
            comment="late",
        )
    # A duplicate approve on the committed outcome classifies as the same
    # invalid-state ValueError, not the ResourceConflict stale-anchor conflict:
    # the resource visibility moving to the target is the approval's own
    # effect, not evidence that a pending row went stale.
    with pytest.raises(ValueError, match="not pending"):
        await ResourceService(session, super_admin).review_visibility_application(
            application.id,
            approve=True,
            comment="late duplicate",
        )


@pytest.mark.asyncio
async def test_auto_withdraw_records_withdrawal_audit_row(session: AsyncSession) -> None:
    """Lifecycle-triggered auto-withdraw writes the same withdrawal audit row."""
    resource = _resource("auto-withdraw-audit")
    session.add_all([resource, _version(resource)])
    await session.commit()
    owner_service = ResourceService(session, _actor("owner"))
    application = await owner_service.request_visibility(
        resource.id,
        target_visibility="public",
        scope_department_id=None,
        reason="needs public",
    )
    await session.commit()

    await owner_service.archive(resource.id)
    await session.commit()

    stored = await session.get(VisibilityApplication, application.id)
    assert (stored.status, stored.version) == ("withdrawn", 2)
    audit = (await session.execute(select(AuditLog).where(AuditLog.action == "visibility_application_withdrawn"))).scalar_one()
    assert audit.actor_id == "owner"
    assert audit.resource_type == "agent"
    assert audit.resource_id == resource.id
    detail = json.loads(audit.detail)
    assert detail["application_id"] == application.id
    assert detail["resource_type"] == "agent"
    assert detail["resource_id"] == resource.id
    assert detail["status"] == "withdrawn"
    assert detail["trigger"] == "resource_archived"
