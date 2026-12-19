"""Authorization and query contracts for the canonical ResourceService."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
import app.agentplatform.rbac_models  # noqa: F401 - register users_ext for audit FK  # noqa: F401 - register users_ext
import app.agentplatform.resource_models  # noqa: F401 - register resource tables
import app.agentplatform.visibility_models  # noqa: F401 - register visibility tables
from app.agentplatform.resource_models import Resource, ResourceVersion
from app.agentplatform.resources.service import (
    ResourceAction,
    ResourceActor,
    ResourceApprovalRequired,
    ResourceConflict,
    ResourceNotFound,
    ResourcePermissionDenied,
    ResourceService,
)
from app.agentplatform.visibility_models import VisibilityApplication
from deerflow.persistence.base import Base


@pytest_asyncio.fixture
async def session(tmp_path) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'resources.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()


def _actor(
    user_id: str = "runner",
    *,
    department_id: str | None = "dept-a",
    role: str = "user",
    permissions: set[ResourceAction] | None = None,
) -> ResourceActor:
    return ResourceActor(
        user_id=user_id,
        department_id=department_id,
        role=role,
        permissions=frozenset(permissions or {ResourceAction.READ, ResourceAction.USE, ResourceAction.WRITE}),
    )


def _resource(
    resource_id: str,
    *,
    owner_id: str,
    visibility: str,
    department_id: str | None = None,
    created_offset: int = 0,
    lifecycle_status: str = "active",
) -> Resource:
    created_at = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(seconds=created_offset)
    return Resource(
        id=resource_id,
        type="agent",
        slug=f"agent-{resource_id}",
        display_name=f"Agent {resource_id}",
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
        created_at=created_at,
        updated_at=created_at,
    )


@pytest.mark.asyncio
async def test_list_visible_filters_in_sql_before_pagination(session: AsyncSession) -> None:
    session.add_all(
        [
            _resource("00-invisible-private", owner_id="other", visibility="private", created_offset=0),
            _resource("01-invisible-dept", owner_id="other", visibility="department", department_id="dept-b", created_offset=1),
            _resource("10-public", owner_id="other", visibility="public", created_offset=2),
            _resource("20-department", owner_id="other", visibility="department", department_id="dept-a", created_offset=3),
            _resource("30-owned", owner_id="runner", visibility="private", created_offset=4),
            _resource("40-archived", owner_id="runner", visibility="private", created_offset=5, lifecycle_status="archived"),
        ]
    )
    await session.commit()

    page = await ResourceService(session, _actor()).list_visible(resource_type="agent", offset=0, limit=2)

    assert page.total == 3
    assert [item.id for item in page.items] == ["10-public", "20-department"]


@pytest.mark.asyncio
async def test_get_visible_hides_an_inaccessible_resource_as_not_found(session: AsyncSession) -> None:
    session.add(_resource("private-other", owner_id="other", visibility="private"))
    await session.commit()

    with pytest.raises(ResourceNotFound):
        await ResourceService(session, _actor()).get_visible("private-other")


@pytest.mark.asyncio
async def test_knowledge_base_visibility_and_write_permission_are_enforced(
    session: AsyncSession,
) -> None:
    private_other = _resource("private-kb", owner_id="other", visibility="private")
    private_other.type = "knowledge_base"
    private_other.storage_kind = "database"
    private_other.storage_key = "knowledge_bases/private-kb"
    public_other = _resource("public-kb", owner_id="other", visibility="public")
    public_other.type = "knowledge_base"
    public_other.storage_kind = "database"
    public_other.storage_key = "knowledge_bases/public-kb"
    session.add_all([private_other, public_other])
    await session.commit()

    service = ResourceService(session, _actor(permissions={ResourceAction.READ}))
    page = await service.list_visible(resource_type="knowledge_base")

    assert [item.id for item in page.items] == ["public-kb"]
    with pytest.raises(ResourceNotFound):
        await service.get_visible("private-kb")
    with pytest.raises(ResourcePermissionDenied, match="resources:write"):
        await service.create_resource(
            resource_type="knowledge_base",
            slug="new-kb",
            display_name="New KB",
            storage_kind="database",
        )


@pytest.mark.asyncio
async def test_resolve_legacy_alias_prefers_current_owner_then_requires_unique_shared_match(
    session: AsyncSession,
) -> None:
    owned = _resource("owned-alias", owner_id="runner", visibility="private")
    owned.slug = "shared-name"
    shared_a = _resource("shared-a", owner_id="owner-a", visibility="public")
    shared_a.slug = "shared-name"
    shared_b = _resource("shared-b", owner_id="owner-b", visibility="public")
    shared_b.slug = "shared-name"
    session.add_all([owned, shared_a, shared_b])
    await session.commit()

    service = ResourceService(session, _actor())
    assert (await service.resolve_legacy_alias("agent", "shared-name")).id == owned.id

    owned.lifecycle_status = "archived"
    await session.commit()
    with pytest.raises(ResourceConflict, match="Multiple visible"):
        await service.resolve_legacy_alias("agent", "shared-name")

    shared_b.visibility = "private"
    await session.commit()
    assert (await service.resolve_legacy_alias("agent", "shared-name")).id == shared_a.id


@pytest.mark.asyncio
async def test_resolve_for_use_requires_use_permission_separately_from_read(session: AsyncSession) -> None:
    session.add(_resource("public-agent", owner_id="other", visibility="public"))
    await session.commit()
    read_only_actor = _actor(permissions={ResourceAction.READ})
    service = ResourceService(session, read_only_actor)

    assert (await service.get_visible("public-agent")).id == "public-agent"
    with pytest.raises(ResourcePermissionDenied, match="resources:use"):
        await service.resolve_for_use("public-agent")


@pytest.mark.asyncio
async def test_super_admin_can_read_but_cannot_silently_modify_owner_content(session: AsyncSession) -> None:
    resource = _resource("owned-by-other", owner_id="other", visibility="private")
    session.add(resource)
    await session.commit()
    actor = _actor(
        user_id="admin",
        role="super_admin",
        permissions={ResourceAction.READ, ResourceAction.WRITE},
    )
    service = ResourceService(session, actor)

    assert (await service.get_visible(resource.id)).id == resource.id
    with pytest.raises(ResourcePermissionDenied, match="owner"):
        service.assert_modify(resource)


@pytest.mark.asyncio
async def test_visibility_expansion_requires_approval_but_shrink_is_immediate(session: AsyncSession) -> None:
    resource = _resource("visibility", owner_id="owner", visibility="private", department_id="dept-a")
    session.add(resource)
    await session.commit()
    service = ResourceService(session, _actor(user_id="owner"))

    with pytest.raises(ResourceApprovalRequired):
        await service.change_visibility(resource.id, "public")

    resource.visibility = "public"
    application = VisibilityApplication(
        id="application",
        resource_type="agent",
        resource_id=resource.slug,
        canonical_resource_id=resource.id,
        requested_version=1,
        requested_hash="a" * 64,
        applicant_id="owner",
        current_visibility="private",
        target_visibility="public",
        department_id="dept-a",
        reason="share",
        status="pending",
        version=1,
    )
    session.add(application)
    await session.commit()

    changed = await service.change_visibility(resource.id, "private")

    assert changed.visibility == "private"
    assert changed.scope_department_id is None
    assert changed.authz_revision == 2
    assert (await session.execute(select(VisibilityApplication.status).where(VisibilityApplication.id == application.id))).scalar_one() == "withdrawn"
    # Auto-withdraw stays inside the lifecycle contract: the version bumps.
    assert (await session.execute(select(VisibilityApplication.version).where(VisibilityApplication.id == application.id))).scalar_one() == 2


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
async def test_same_level_department_rescope_requires_approval(session: AsyncSession) -> None:
    resource = _resource("rescope", owner_id="owner", visibility="department", department_id="dept-a")
    session.add_all([resource, _version(resource)])
    await session.commit()
    service = ResourceService(session, _actor(user_id="owner", department_id="dept-b"))

    with pytest.raises(ResourceApprovalRequired):
        await service.change_visibility(resource.id, "department", scope_department_id="dept-b")

    assert (resource.visibility, resource.scope_department_id, resource.authz_revision) == ("department", "dept-a", 1)

    application = await service.request_visibility(
        resource.id,
        target_visibility="department",
        scope_department_id="dept-b",
        reason="move to own department",
    )
    assert (application.current_visibility, application.target_visibility, application.department_id) == ("department", "department", "dept-b")
    assert (resource.visibility, resource.scope_department_id) == ("department", "dept-a")

    reviewed = await ResourceService(
        session,
        _actor(
            user_id="dept-b-admin",
            role="department_admin",
            department_id="dept-b",
            permissions={ResourceAction.READ, ResourceAction.APPROVE},
        ),
    ).review_visibility_application(application.id, approve=True, comment="ok", expected_version=application.version)

    assert reviewed.status == "approved"
    assert (resource.visibility, resource.scope_department_id, resource.authz_revision) == ("department", "dept-b", 2)


@pytest.mark.asyncio
async def test_public_to_department_narrowing_requires_approval(session: AsyncSession) -> None:
    resource = _resource("narrow", owner_id="owner", visibility="public")
    session.add_all([resource, _version(resource)])
    await session.commit()
    service = ResourceService(session, _actor(user_id="owner"))

    with pytest.raises(ResourceApprovalRequired):
        await service.change_visibility(resource.id, "department", scope_department_id="dept-a")

    assert (resource.visibility, resource.scope_department_id, resource.authz_revision) == ("public", None, 1)

    application = await service.request_visibility(
        resource.id,
        target_visibility="department",
        scope_department_id="dept-a",
        reason="narrow to own department",
    )

    assert application.status == "pending"
    assert (resource.visibility, resource.scope_department_id) == ("public", None)


@pytest.mark.asyncio
async def test_scope_department_id_must_be_the_operators_own_department(session: AsyncSession) -> None:
    resource = _resource("foreign-scope", owner_id="owner", visibility="private")
    session.add(resource)
    await session.commit()
    service = ResourceService(session, _actor(user_id="owner"))

    with pytest.raises(ResourcePermissionDenied, match="own department"):
        await service.change_visibility(resource.id, "department", scope_department_id="dept-b")
    with pytest.raises(ResourcePermissionDenied, match="own department"):
        await service.request_visibility(
            resource.id,
            target_visibility="department",
            scope_department_id="dept-b",
            reason="foreign department",
        )

    assert resource.visibility == "private"
    assert not list((await session.execute(select(VisibilityApplication))).scalars())


@pytest.mark.asyncio
async def test_archive_blocks_new_use_but_preserves_the_row(session: AsyncSession) -> None:
    resource = _resource("archive-me", owner_id="owner", visibility="private")
    session.add(resource)
    await session.commit()
    service = ResourceService(session, _actor(user_id="owner"))

    archived = await service.archive(resource.id)

    assert archived.lifecycle_status == "archived"
    assert archived.authz_revision == 2
    assert await session.get(Resource, resource.id) is archived
    with pytest.raises(ResourceNotFound):
        await service.resolve_for_use(resource.id)


@pytest.mark.asyncio
async def test_only_super_admin_with_suspend_permission_can_emergency_suspend(session: AsyncSession) -> None:
    resource = _resource("suspend-me", owner_id="owner", visibility="private")
    session.add(resource)
    await session.commit()

    owner_service = ResourceService(session, _actor(user_id="owner", permissions={ResourceAction.READ, ResourceAction.WRITE, ResourceAction.SUSPEND}))
    with pytest.raises(ResourcePermissionDenied, match="super admin"):
        await owner_service.suspend(resource.id)

    admin_service = ResourceService(
        session,
        _actor(user_id="admin", role="super_admin", permissions={ResourceAction.READ, ResourceAction.SUSPEND}),
    )
    suspended = await admin_service.suspend(resource.id)

    assert suspended.lifecycle_status == "suspended"
    assert suspended.authz_revision == 2


@pytest.mark.asyncio
async def test_transfer_keeps_uuid_and_requires_explicit_rename_on_slug_conflict(session: AsyncSession) -> None:
    resource = _resource("transfer-me", owner_id="owner", visibility="public", department_id="dept-a")
    target_collision = _resource("target-existing", owner_id="target", visibility="private")
    target_collision.slug = resource.slug
    session.add_all([resource, target_collision])
    await session.commit()
    service = ResourceService(
        session,
        _actor(user_id="admin", role="super_admin", permissions={ResourceAction.READ, ResourceAction.TRANSFER}),
    )

    with pytest.raises(ResourceConflict, match="slug"):
        await service.transfer_owner(resource.id, "target")

    assert resource.owner_id == "owner"
    transferred = await service.transfer_owner(resource.id, "target", new_slug="renamed-agent")

    assert transferred.id == "transfer-me"
    assert transferred.owner_id == "target"
    assert transferred.slug == "renamed-agent"
    assert transferred.visibility == "private"
    assert transferred.scope_department_id is None
    assert transferred.authz_revision == 2
