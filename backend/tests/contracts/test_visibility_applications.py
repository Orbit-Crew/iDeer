"""Contract tests for the visibility-applications compatibility router.

The router is a thin HTTP adapter over :class:`ResourceService`, which owns
the whole ``VisibilityApplication`` lifecycle (canonical-only ADR
2026-08-14).  These tests drive the real ASGI routes against a real
SQLite-backed session factory so the historical HTTP contract (status codes,
response shapes, audit trail) is verified together with the service-owned
lifecycle rules instead of against mock sessions.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
import app.agentplatform.rbac_models  # noqa: F401 - register users_ext
import app.agentplatform.resource_models  # noqa: F401 - register resource tables
import app.agentplatform.visibility_models  # noqa: F401 - register visibility tables
from app.agentplatform.audit_model import AuditLog
from app.agentplatform.rbac_models import ResourceVisibility
from app.agentplatform.resource_models import Resource, ResourceVersion
from app.agentplatform.resources.service import (
    ResourceAction,
    ResourceActor,
    ResourceConflict,
    ResourceService,
)
from app.agentplatform.visibility_models import VisibilityApplication
from app.gateway import audit as audit_module
from app.gateway.authz import get_current_rbac_user
from app.gateway.routers import visibility_applications
from app.gateway.routers.visibility_applications import CreateApplicationRequest, router
from deerflow.persistence.base import Base

pytestmark = pytest.mark.no_auto_user


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def session_factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'visibility-applications.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


def _make_user(role: str = "user", dept_id: str | None = None, user_id: str = "user-1") -> MagicMock:
    u = MagicMock()
    u.id = user_id
    u.role = role
    u.department_id = dept_id
    return u


def _build_app(user: MagicMock) -> FastAPI:
    app = FastAPI()
    app.include_router(router)

    async def _stub_rbac_user():
        return user

    app.dependency_overrides[get_current_rbac_user] = _stub_rbac_user
    return app


def _wire(monkeypatch: pytest.MonkeyPatch, session_factory) -> None:
    """Point the router and the audit writer at the real SQLite factory."""
    monkeypatch.setattr(visibility_applications, "get_session_factory", lambda: session_factory)
    monkeypatch.setattr(audit_module, "get_session_factory", lambda: session_factory)


def _client(monkeypatch: pytest.MonkeyPatch, session_factory, user: MagicMock) -> AsyncClient:
    _wire(monkeypatch, session_factory)
    return AsyncClient(transport=ASGITransport(app=_build_app(user)), base_url="http://test")


async def _seed_resource(
    session: AsyncSession,
    *,
    resource_id: str = "res-1",
    owner_id: str = "user-1",
    visibility: str = "private",
    published: bool = True,
    resource_type: str = "skill",
    lifecycle_status: str = "active",
) -> Resource:
    resource = Resource(
        id=resource_id,
        type=resource_type,
        slug=f"slug-{resource_id}",
        display_name=resource_id,
        owner_id=owner_id,
        visibility=visibility,
        scope_department_id=None,
        lifecycle_status=lifecycle_status,
        latest_version=1 if published else 0,
        draft_revision=0,
        storage_kind="filesystem",
        storage_key=f"skills/{resource_id}",
        system_owned=False,
        authz_revision=1,
    )
    session.add(resource)
    if published:
        session.add(
            ResourceVersion(
                id=f"version-{resource_id}",
                resource_id=resource_id,
                version=1,
                content_hash="a" * 64,
                storage_key=f"skills/{resource_id}/versions/1",
                scan_result={"status": "clean"},
                created_by=owner_id,
            )
        )
    await session.commit()
    return resource


async def _seed_application(session: AsyncSession, **overrides) -> VisibilityApplication:
    payload = dict(
        id=str(uuid.uuid4()),
        resource_type="skill",
        resource_id="legacy-skill",
        canonical_resource_id=None,
        requested_version=None,
        requested_hash=None,
        applicant_id="user-1",
        current_visibility="private",
        target_visibility="public",
        department_id=None,
        reason="legacy",
        status="pending",
        version=1,
    )
    payload.update(overrides)
    application = VisibilityApplication(**payload)
    session.add(application)
    await session.commit()
    return application


async def _submit_via_service(
    session: AsyncSession,
    *,
    resource: Resource,
    user_id: str = "user-1",
    department_id: str | None = None,
    target_visibility: str = "public",
) -> VisibilityApplication:
    actor = ResourceActor(
        user_id=user_id,
        department_id=department_id,
        role="user",
        permissions=frozenset({ResourceAction.READ, ResourceAction.USE, ResourceAction.WRITE}),
    )
    application = await ResourceService(session, actor).request_visibility(
        resource.id,
        target_visibility=target_visibility,
        scope_department_id=department_id if target_visibility == "department" else None,
        reason="contract seed",
    )
    await session.commit()
    return application


# ---------------------------------------------------------------------------
# POST /api/visibility-applications
# ---------------------------------------------------------------------------


class TestCreateApplication:
    @pytest.mark.asyncio
    async def test_create_returns_stable_500_when_database_is_uninitialized(self, monkeypatch):
        app_obj = _build_app(_make_user())
        monkeypatch.setattr(visibility_applications, "get_session_factory", lambda: None)

        async with AsyncClient(transport=ASGITransport(app=app_obj), base_url="http://test") as client:
            response = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "tool", "resource_id": "tool-1", "target_visibility": "public"},
            )

        assert response.status_code == 500
        assert response.json()["detail"] == "Database not initialized"

    @pytest.mark.asyncio
    async def test_creates_application(self, session_factory, monkeypatch):
        user = _make_user(dept_id="dept-1")
        async with session_factory() as session:
            resource = await _seed_resource(session)

        async with _client(monkeypatch, session_factory, user) as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={
                    "resource_type": "skill",
                    "resource_id": resource.id,
                    "target_visibility": "public",
                    "reason": "Need public access",
                },
            )

        assert resp.status_code == 201
        data = resp.json()
        assert data["resource_type"] == "skill"
        # Canonical rows expose the resource slug in the compatibility shape.
        assert data["resource_id"] == resource.slug
        assert data["target_visibility"] == "public"
        assert data["current_visibility"] == "private"
        assert data["reason"] == "Need public access"
        assert data["status"] == "pending"
        assert data["version"] == 1
        assert data["applicant_id"] == str(user.id)

    @pytest.mark.asyncio
    async def test_rejects_duplicate_pending(self, session_factory, monkeypatch):
        user = _make_user()
        async with session_factory() as session:
            resource = await _seed_resource(session)

        body = {
            "resource_type": "skill",
            "resource_id": resource.id,
            "target_visibility": "public",
            "reason": "",
        }
        async with _client(monkeypatch, session_factory, user) as client:
            first = await client.post("/api/visibility-applications", json=body)
            second = await client.post("/api/visibility-applications", json=body)

        assert first.status_code == 201
        assert second.status_code == 409
        assert "pending" in second.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_invalid_resource_type(self, monkeypatch):
        app_obj = _build_app(_make_user())

        async with AsyncClient(transport=ASGITransport(app=app_obj), base_url="http://test") as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={
                    "resource_type": "invalid",
                    "resource_id": "my-tool",
                    "target_visibility": "public",
                },
            )

        assert resp.status_code == 422

    @pytest.mark.asyncio
    async def test_tool_type_requests_fail_closed(self, session_factory, monkeypatch):
        """Tools are not canonical resources; the vestigial type no longer resolves."""
        async with _client(monkeypatch, session_factory, _make_user()) as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "tool", "resource_id": "my-tool", "target_visibility": "public"},
            )

        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_resource_not_found(self, session_factory, monkeypatch):
        async with _client(monkeypatch, session_factory, _make_user()) as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": "missing-resource", "target_visibility": "public"},
            )

        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_non_owner_forbidden(self, session_factory, monkeypatch):
        """A visible-but-foreign resource is a 403; an invisible one stays 404."""
        async with session_factory() as session:
            resource = await _seed_resource(session, owner_id="someone-else", visibility="public")

        async with _client(monkeypatch, session_factory, _make_user()) as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "public"},
            )

        assert resp.status_code == 403
        assert "resource owner" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_archived_resource_not_found(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, lifecycle_status="archived")

        async with _client(monkeypatch, session_factory, _make_user()) as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "public"},
            )

        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_unpublished_resource_conflicts(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, published=False)

        async with _client(monkeypatch, session_factory, _make_user()) as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "public"},
            )

        assert resp.status_code == 409
        assert "published" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_target_visibility_equal_to_current_rejected(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, visibility="private")

        async with _client(monkeypatch, session_factory, _make_user()) as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "private"},
            )

        assert resp.status_code == 400
        assert "expand" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_reduction_target_rejected(self, session_factory, monkeypatch):
        """Canonical invariants: applications only expand access."""
        async with session_factory() as session:
            resource = await _seed_resource(session, visibility="public")

        async with _client(monkeypatch, session_factory, _make_user()) as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "private"},
            )

        assert resp.status_code == 400
        assert "expand" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_department_target_without_user_department_rejected(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session)

        async with _client(monkeypatch, session_factory, _make_user(dept_id=None)) as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "department"},
            )

        assert resp.status_code == 400
        assert "scope_department_id" in resp.json()["detail"]

    @pytest.mark.asyncio
    async def test_submit_fails_fast_on_closure_violation(self, session_factory, monkeypatch):
        from app.agentplatform.resource_models import ResourceDependency

        async with session_factory() as session:
            agent = await _seed_resource(session, resource_id="agent-1", resource_type="agent")
            skill = await _seed_resource(session, resource_id="skill-1", resource_type="skill")
            session.add(ResourceDependency(id="edge-1", source_resource_id=agent.id, target_resource_id=skill.id))
            await session.commit()

        async with _client(monkeypatch, session_factory, _make_user()) as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "agent", "resource_id": agent.id, "target_visibility": "public"},
            )

        assert resp.status_code == 409
        detail = resp.json()["detail"]
        assert detail["code"] == "visibility_closure_violation"
        assert len(detail["violations"]) == 1
        assert detail["violations"][0]["target"]["slug"] == skill.slug

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("database_error", "status", "detail"),
        [
            ("unique constraint", 409, "pending application already exists"),
            ("foreign key constraint", 400, "Referenced record not found"),
            ("not null constraint", 400, "required field is missing"),
            ("check constraint", 400, "data constraint was violated"),
        ],
    )
    @pytest.mark.allow_error_log("NOT NULL constraint creating visibility application:", "Unexpected IntegrityError creating visibility application:")
    async def test_create_maps_integrity_errors_to_stable_contracts(self, monkeypatch, database_error, status, detail):
        """The legacy IntegrityError translation survives the service seam."""
        session = AsyncMock()
        session.execute.side_effect = IntegrityError("insert", {}, Exception(database_error))
        session.__aenter__ = AsyncMock(return_value=session)
        session.__aexit__ = AsyncMock(return_value=False)
        monkeypatch.setattr(visibility_applications, "get_session_factory", lambda: MagicMock(return_value=session))
        request = CreateApplicationRequest(
            resource_type="tool",
            resource_id="tool-1",
            target_visibility=ResourceVisibility.PUBLIC,
        )

        with pytest.raises(HTTPException) as error:
            await visibility_applications.create_application(request, _make_user())

        assert error.value.status_code == status
        assert detail.lower() in error.value.detail.lower()
        session.execute.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_request_visibility_translates_unique_violation_to_conflict(self, session_factory, monkeypatch):
        """A duplicate that slips past the pre-checks (concurrent race) surfaces
        as ResourceConflict at the service boundary, never as a raw IntegrityError."""
        async with session_factory() as session:
            resource = await _seed_resource(session, owner_id="user-1")
            actor = ResourceActor(
                user_id="user-1",
                department_id=None,
                role="user",
                permissions=frozenset({ResourceAction.READ, ResourceAction.USE, ResourceAction.WRITE}),
            )
            service = ResourceService(session, actor)

            async def conflicting_flush(*args, **kwargs):
                raise IntegrityError(
                    "INSERT INTO visibility_applications ...",
                    {},
                    Exception("UNIQUE constraint failed: uq_visibility_app_pending"),
                )

            monkeypatch.setattr(session, "flush", conflicting_flush)

            resource_id = resource.id
            with pytest.raises(ResourceConflict) as exc_info:
                await service.request_visibility(
                    resource.id,
                    target_visibility="public",
                    scope_department_id=None,
                    reason="race",
                )

            assert "pending application already exists" in str(exc_info.value).lower()
            # The savepoint rollback leaves the outer session usable without
            # any caller-side recovery (no lingering pending insert either).
            assert (await session.get(Resource, resource_id)) is not None


# ---------------------------------------------------------------------------
# PUT /api/visibility-applications/{id}/withdraw
# ---------------------------------------------------------------------------


class TestWithdrawApplication:
    @pytest.mark.asyncio
    async def test_withdraw_returns_stable_500_when_database_is_uninitialized(self, monkeypatch):
        app_obj = _build_app(_make_user())
        monkeypatch.setattr(visibility_applications, "get_session_factory", lambda: None)

        async with AsyncClient(transport=ASGITransport(app=app_obj), base_url="http://test") as client:
            response = await client.put(f"/api/visibility-applications/{uuid.uuid4()}/withdraw", json={"version": 1})

        assert response.status_code == 500
        assert response.json()["detail"] == "Database not initialized"

    @pytest.mark.asyncio
    async def test_withdraws_own_application(self, session_factory, monkeypatch):
        user = _make_user()
        async with session_factory() as session:
            resource = await _seed_resource(session)
            application = await _submit_via_service(session, resource=resource, user_id=str(user.id))

        async with _client(monkeypatch, session_factory, user) as client:
            resp = await client.put(f"/api/visibility-applications/{application.id}/withdraw", json={"version": 1})

        assert resp.status_code == 200
        assert resp.json()["success"] is True
        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, application.id)
            assert (stored.status, stored.version) == ("withdrawn", 2)

    @pytest.mark.asyncio
    async def test_withdraw_legacy_application_without_canonical_binding(self, session_factory, monkeypatch):
        """Pre-governance rows stay withdrawable for cleanup."""
        async with session_factory() as session:
            application = await _seed_application(session, canonical_resource_id=None, applicant_id="user-1")

        async with _client(monkeypatch, session_factory, _make_user(user_id="user-1")) as client:
            resp = await client.put(f"/api/visibility-applications/{application.id}/withdraw", json={"version": 1})

        assert resp.status_code == 200
        assert resp.json()["success"] is True

    @pytest.mark.asyncio
    async def test_rejects_withdraw_of_others_application(self, session_factory, monkeypatch):
        async with session_factory() as session:
            application = await _seed_application(session, applicant_id="other-user")

        async with _client(monkeypatch, session_factory, _make_user(user_id="user-1")) as client:
            resp = await client.put(f"/api/visibility-applications/{application.id}/withdraw", json={"version": 1})

        assert resp.status_code == 403
        assert "own applications" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_rejects_withdraw_of_non_pending(self, session_factory, monkeypatch):
        async with session_factory() as session:
            application = await _seed_application(session, applicant_id="user-1", status="approved")

        async with _client(monkeypatch, session_factory, _make_user(user_id="user-1")) as client:
            resp = await client.put(f"/api/visibility-applications/{application.id}/withdraw", json={"version": 1})

        assert resp.status_code == 400
        assert "pending" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_withdraw_not_found(self, session_factory, monkeypatch):
        async with _client(monkeypatch, session_factory, _make_user()) as client:
            resp = await client.put(f"/api/visibility-applications/{uuid.uuid4()}/withdraw", json={"version": 1})

        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_withdraw_optimistic_lock_conflict(self, session_factory, monkeypatch):
        async with session_factory() as session:
            application = await _seed_application(session, applicant_id="user-1", version=3)

        async with _client(monkeypatch, session_factory, _make_user(user_id="user-1")) as client:
            resp = await client.put(f"/api/visibility-applications/{application.id}/withdraw", json={"version": 1})

        assert resp.status_code == 409
        assert "version mismatch: expected 3, got 1" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_withdraw_records_audit(self, session_factory, monkeypatch):
        """Every withdraw writes a lifecycle audit row after the commit."""
        async with session_factory() as session:
            resource = await _seed_resource(session)
            application = await _submit_via_service(session, resource=resource, user_id="user-1")

        async with _client(monkeypatch, session_factory, _make_user(user_id="user-1")) as client:
            resp = await client.put(f"/api/visibility-applications/{application.id}/withdraw", json={"version": 1})

        assert resp.status_code == 200
        async with session_factory() as session:
            audits = list((await session.execute(select(AuditLog).where(AuditLog.action == "visibility_application_withdrawn"))).scalars())
            assert len(audits) == 1
            assert audits[0].actor_id == "user-1"
            assert audits[0].resource_type == "skill"
            assert audits[0].resource_id == resource.id
            detail = json.loads(audits[0].detail)
            assert detail["application_id"] == application.id
            assert detail["resource_type"] == "skill"
            assert detail["resource_id"] == resource.id
            assert detail["status"] == "withdrawn"

    @pytest.mark.asyncio
    async def test_super_admin_can_withdraw_another_applicants_pending(self, session_factory, monkeypatch):
        """Matrix contract: super_admin may retire any pending application."""
        async with session_factory() as session:
            resource = await _seed_resource(session, owner_id="user-1")
            application = await _submit_via_service(session, resource=resource, user_id="user-1")

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin", user_id="admin-1")) as client:
            resp = await client.put(f"/api/visibility-applications/{application.id}/withdraw", json={"version": 1})

        assert resp.status_code == 200
        assert resp.json()["success"] is True
        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, application.id)
            assert (stored.status, stored.version) == ("withdrawn", 2)
            audits = list((await session.execute(select(AuditLog).where(AuditLog.action == "visibility_application_withdrawn"))).scalars())
            assert len(audits) == 1
            assert audits[0].actor_id == "admin-1"

    @pytest.mark.asyncio
    async def test_super_admin_can_withdraw_legacy_pending(self, session_factory, monkeypatch):
        """Legacy (pre-canonical) rows stay withdrawable by super admins for cleanup."""
        async with session_factory() as session:
            application = await _seed_application(session, applicant_id="user-1", canonical_resource_id=None)

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin", user_id="admin-1")) as client:
            resp = await client.put(f"/api/visibility-applications/{application.id}/withdraw", json={"version": 1})

        assert resp.status_code == 200
        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, application.id)
            assert (stored.status, stored.version) == ("withdrawn", 2)

    @pytest.mark.asyncio
    async def test_department_admin_cannot_withdraw_others_application(self, session_factory, monkeypatch):
        async with session_factory() as session:
            application = await _seed_application(session, applicant_id="user-1")

        async with _client(monkeypatch, session_factory, _make_user(role="department_admin", dept_id="dept-1", user_id="admin-1")) as client:
            resp = await client.put(f"/api/visibility-applications/{application.id}/withdraw", json={"version": 1})

        assert resp.status_code == 403
        assert "own applications" in resp.json()["detail"].lower()


# ---------------------------------------------------------------------------
# PUT /api/visibility-applications/{id} — review
# ---------------------------------------------------------------------------


class TestReviewApplication:
    @pytest.mark.asyncio
    async def test_review_returns_stable_500_when_database_is_uninitialized(self, monkeypatch):
        app_obj = _build_app(_make_user(role="super_admin"))
        monkeypatch.setattr(visibility_applications, "get_session_factory", lambda: None)

        async with AsyncClient(transport=ASGITransport(app=app_obj), base_url="http://test") as client:
            response = await client.put(
                f"/api/visibility-applications/{uuid.uuid4()}",
                json={"action": "approved", "version": 1},
            )

        assert response.status_code == 500
        assert response.json()["detail"] == "Database not initialized"

    @pytest.mark.asyncio
    async def test_approves_application_and_updates_canonical_resource(self, session_factory, monkeypatch):
        admin = _make_user(role="super_admin", user_id="admin-1")
        async with session_factory() as session:
            resource = await _seed_resource(session, owner_id="owner-1")
            application = await _submit_via_service(session, resource=resource, user_id="owner-1")

        async with _client(monkeypatch, session_factory, admin) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "Looks good", "version": 1},
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "approved"
        assert data["review_comment"] == "Looks good"
        assert data["version"] == 2
        assert data["reviewed_by"] == "admin-1"
        assert data["reviewed_at"] is not None

        async with session_factory() as session:
            stored = await session.get(Resource, resource.id)
            assert stored.visibility == "public"
            assert stored.authz_revision == 2
            audits = list((await session.execute(select(AuditLog).where(AuditLog.action == "visibility_change"))).scalars())
            assert len(audits) == 1
            assert audits[0].resource_id == resource.id

    @pytest.mark.asyncio
    async def test_rejects_application(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session)
            application = await _submit_via_service(session, resource=resource)

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin", user_id="admin-1")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "rejected", "comment": "No", "version": 1},
            )

        assert resp.status_code == 200
        assert resp.json()["status"] == "rejected"
        async with session_factory() as session:
            stored = await session.get(Resource, resource.id)
            assert stored.visibility == "private"

    @pytest.mark.asyncio
    async def test_rejects_review_with_wrong_version(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session)
            application = await _submit_via_service(session, resource=resource)

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin", user_id="admin-1")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 99},
            )

        assert resp.status_code == 409
        assert "version changed from 99" in resp.json()["detail"]

    @pytest.mark.asyncio
    async def test_rejects_review_by_user_role(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session)
            application = await _submit_via_service(session, resource=resource)

        async with _client(monkeypatch, session_factory, _make_user(role="user")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )

        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_review_not_found(self, session_factory, monkeypatch):
        async with _client(monkeypatch, session_factory, _make_user(role="super_admin")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{uuid.uuid4()}",
                json={"action": "approved", "comment": "", "version": 1},
            )

        assert resp.status_code == 404
        assert "not found" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_review_legacy_row_fails_closed(self, session_factory, monkeypatch):
        """Pre-canonical rows are visible and withdrawable but never reviewable."""
        async with session_factory() as session:
            application = await _seed_application(session, canonical_resource_id=None)

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )

        assert resp.status_code == 404
        assert "canonical resource" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_review_already_reviewed(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session)
            application = await _submit_via_service(session, resource=resource)

        admin_client = _client(monkeypatch, session_factory, _make_user(role="super_admin", user_id="admin-1"))
        async with admin_client as client:
            first = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )
            second = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "rejected", "comment": "", "version": 2},
            )

        assert first.status_code == 200
        assert second.status_code == 400
        assert "not pending" in second.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_duplicate_approve_returns_400_not_stale(self, session_factory, monkeypatch):
        """Repeating approve on an already-approved application is the shared
        duplicate-operation 400, not the 409 stale-anchor conflict: the stale
        classification stays reserved for pending rows whose resource moved."""
        async with session_factory() as session:
            resource = await _seed_resource(session)
            application = await _submit_via_service(session, resource=resource)

        admin_client = _client(monkeypatch, session_factory, _make_user(role="super_admin", user_id="admin-1"))
        async with admin_client as client:
            first = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )
            second = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 2},
            )

        assert first.status_code == 200
        assert second.status_code == 400
        assert "not pending" in second.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_duplicate_approve_with_stale_version_conflicts_on_version(self, session_factory, monkeypatch):
        """A duplicate approve carrying the old version is an optimistic-lock
        conflict (409 version changed), never the misleading stale-anchor
        conflict that implies the pending row's resource moved."""
        async with session_factory() as session:
            resource = await _seed_resource(session)
            application = await _submit_via_service(session, resource=resource)

        admin_client = _client(monkeypatch, session_factory, _make_user(role="super_admin", user_id="admin-1"))
        async with admin_client as client:
            first = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )
            second = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )

        assert first.status_code == 200
        assert second.status_code == 409
        assert "version changed from 1" in second.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_review_pending_application_with_moved_resource_conflicts(self, session_factory, monkeypatch):
        """A pending application whose published anchor moved underneath (the
        owner published a newer version after submission) is a genuine 409
        stale conflict — distinct from the duplicate-operation 400 above."""
        async with session_factory() as session:
            resource = await _seed_resource(session)
            application = await _submit_via_service(session, resource=resource)
            session.add(
                ResourceVersion(
                    id=f"version-{resource.id}-2",
                    resource_id=resource.id,
                    version=2,
                    content_hash="b" * 64,
                    storage_key=f"skills/{resource.id}/versions/2",
                    scan_result={"status": "clean"},
                    created_by="user-1",
                )
            )
            resource.latest_version = 2
            await session.commit()

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin", user_id="admin-1")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )

        assert resp.status_code == 409
        assert "stale" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_dept_admin_cannot_review_own_application(self, session_factory, monkeypatch):
        user = _make_user(role="department_admin", dept_id="dept-1", user_id="dept-admin-1")
        async with session_factory() as session:
            resource = await _seed_resource(session, owner_id="dept-admin-1")
            application = await _submit_via_service(session, resource=resource, user_id="dept-admin-1", department_id="dept-1")

        async with _client(monkeypatch, session_factory, user) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )

        assert resp.status_code == 403
        assert resp.json()["detail"] == "Cannot review your own application"

    @pytest.mark.asyncio
    async def test_dept_admin_cannot_review_other_department(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, owner_id="other-owner")
            application = await _submit_via_service(session, resource=resource, user_id="other-owner", department_id="dept-2")

        async with _client(monkeypatch, session_factory, _make_user(role="department_admin", dept_id="dept-1", user_id="admin-1")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )

        assert resp.status_code == 403
        assert "own department" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_dept_admin_can_review_own_department(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, owner_id="other-owner")
            application = await _submit_via_service(
                session,
                resource=resource,
                user_id="other-owner",
                department_id="dept-1",
                target_visibility="department",
            )

        async with _client(monkeypatch, session_factory, _make_user(role="department_admin", dept_id="dept-1", user_id="admin-1")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "ok", "version": 1},
            )

        assert resp.status_code == 200
        assert resp.json()["status"] == "approved"
        async with session_factory() as session:
            stored = await session.get(Resource, resource.id)
            assert stored.visibility == "department"
            assert stored.scope_department_id == "dept-1"

    @pytest.mark.asyncio
    async def test_dept_admin_cannot_approve_public_application(self, session_factory, monkeypatch):
        """Public-level approval is super_admin only (docs/permission-matrix.md)."""
        async with session_factory() as session:
            resource = await _seed_resource(session, owner_id="other-owner")
            application = await _submit_via_service(
                session,
                resource=resource,
                user_id="other-owner",
                department_id="dept-1",
                target_visibility="public",
            )

        async with _client(monkeypatch, session_factory, _make_user(role="department_admin", dept_id="dept-1", user_id="admin-1")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )

        assert resp.status_code == 403
        assert "super admin" in resp.json()["detail"].lower()
        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, application.id)
            assert (stored.status, stored.version) == ("pending", 1)
            assert (await session.get(Resource, resource.id)).visibility == "private"

    @pytest.mark.asyncio
    async def test_dept_admin_cannot_reject_public_application(self, session_factory, monkeypatch):
        """The public-level guard covers reject as well as approve."""
        async with session_factory() as session:
            resource = await _seed_resource(session, owner_id="other-owner")
            application = await _submit_via_service(
                session,
                resource=resource,
                user_id="other-owner",
                department_id="dept-1",
                target_visibility="public",
            )

        async with _client(monkeypatch, session_factory, _make_user(role="department_admin", dept_id="dept-1", user_id="admin-1")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "rejected", "comment": "", "version": 1},
            )

        assert resp.status_code == 403
        assert "super admin" in resp.json()["detail"].lower()
        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, application.id)
            assert stored.status == "pending"

    @pytest.mark.asyncio
    async def test_department_less_dept_admin_cannot_review_department_less_application(self, session_factory, monkeypatch):
        """A department admin without a department fails closed on review."""
        async with session_factory() as session:
            resource = await _seed_resource(session, owner_id="other-owner")
            application = await _submit_via_service(
                session,
                resource=resource,
                user_id="other-owner",
                department_id=None,
                target_visibility="public",
            )

        async with _client(monkeypatch, session_factory, _make_user(role="department_admin", dept_id=None, user_id="admin-1")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )

        assert resp.status_code == 403
        assert "own department" in resp.json()["detail"].lower()
        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, application.id)
            assert stored.status == "pending"

    @pytest.mark.asyncio
    async def test_failed_review_leaves_no_audit_row(self, session_factory, monkeypatch):
        """Audit rows are written only for committed outcomes."""
        async with session_factory() as session:
            resource = await _seed_resource(session)
            application = await _submit_via_service(session, resource=resource, user_id="user-1")

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin", user_id="admin-1")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 99},
            )

        assert resp.status_code == 409
        async with session_factory() as session:
            audits = list((await session.execute(select(AuditLog))).scalars())
            assert audits == []

    @pytest.mark.asyncio
    async def test_review_closure_violation_is_structured(self, session_factory, monkeypatch):
        from app.agentplatform.resource_models import ResourceDependency

        async with session_factory() as session:
            agent = await _seed_resource(session, resource_id="agent-2", resource_type="agent")
            skill = await _seed_resource(session, resource_id="skill-2", resource_type="skill")
            session.add(ResourceDependency(id="edge-2", source_resource_id=agent.id, target_resource_id=skill.id))
            application = VisibilityApplication(
                id="closure-app",
                resource_type="agent",
                resource_id=agent.slug,
                canonical_resource_id=agent.id,
                requested_version=1,
                requested_hash="a" * 64,
                applicant_id="user-1",
                current_visibility="private",
                target_visibility="public",
                reason="closure",
                status="pending",
                version=1,
            )
            session.add(application)
            await session.commit()

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin")) as client:
            resp = await client.put(
                f"/api/visibility-applications/{application.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )

        assert resp.status_code == 409
        detail = resp.json()["detail"]
        assert detail["code"] == "visibility_closure_violation"
        assert detail["violations"][0]["target"]["slug"] == skill.slug


# ---------------------------------------------------------------------------
# GET /api/visibility-applications
# ---------------------------------------------------------------------------


class TestListApplications:
    @pytest.mark.asyncio
    async def test_list_returns_stable_500_when_database_is_uninitialized(self, monkeypatch):
        app_obj = _build_app(_make_user(role="super_admin"))
        monkeypatch.setattr(visibility_applications, "get_session_factory", lambda: None)

        async with AsyncClient(transport=ASGITransport(app=app_obj), base_url="http://test") as client:
            response = await client.get("/api/visibility-applications")

        assert response.status_code == 500
        assert response.json()["detail"] == "Database not initialized"

    @pytest.mark.asyncio
    async def test_lists_pending_for_admin(self, session_factory, monkeypatch):
        async with session_factory() as session:
            first = await _seed_application(session, applicant_id="user-1", department_id="dept-1")
            second = await _seed_application(session, applicant_id="user-2", department_id="dept-1")
            await _seed_application(session, applicant_id="user-3", status="approved")

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin")) as client:
            resp = await client.get("/api/visibility-applications")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert len(data["applications"]) == 2
        assert data["page"] == 1
        assert data["page_size"] == 20
        assert {item["id"] for item in data["applications"]} == {first.id, second.id}
        assert all(item["status"] == "pending" for item in data["applications"])

    @pytest.mark.asyncio
    async def test_missing_status_defaults_to_pending_and_all_skips_filter(self, session_factory, monkeypatch):
        async with session_factory() as session:
            pending_app = await _seed_application(session, applicant_id="user-1")
            approved_app = await _seed_application(session, applicant_id="user-2", status="approved")

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin")) as client:
            default = await client.get("/api/visibility-applications")
            everything = await client.get("/api/visibility-applications?status=all")

        assert default.status_code == 200
        assert [item["id"] for item in default.json()["applications"]] == [pending_app.id]
        assert everything.status_code == 200
        assert {item["id"] for item in everything.json()["applications"]} == {pending_app.id, approved_app.id}

    @pytest.mark.asyncio
    async def test_rejects_list_by_user_role(self, session_factory, monkeypatch):
        async with _client(monkeypatch, session_factory, _make_user(role="user")) as client:
            resp = await client.get("/api/visibility-applications")

        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_lists_by_resource_type(self, session_factory, monkeypatch):
        async with session_factory() as session:
            skill_app = await _seed_application(session, resource_type="skill", applicant_id="user-1")
            await _seed_application(session, resource_type="agent", applicant_id="user-2")

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin")) as client:
            resp = await client.get("/api/visibility-applications?resource_type=skill")

        assert resp.status_code == 200
        data = resp.json()
        assert len(data["applications"]) == 1
        assert data["applications"][0]["resource_type"] == "skill"
        assert data["applications"][0]["id"] == skill_app.id

    @pytest.mark.asyncio
    async def test_lists_by_target_visibility_and_applicant(self, session_factory, monkeypatch):
        async with session_factory() as session:
            matching = await _seed_application(session, resource_id="res-match", applicant_id="user-1", target_visibility="public")
            await _seed_application(session, resource_id="res-other-target", applicant_id="user-1", target_visibility="department")
            await _seed_application(session, resource_id="res-other-applicant", applicant_id="user-2", target_visibility="public")

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin")) as client:
            resp = await client.get("/api/visibility-applications?target_visibility=public&applicant_id=user-1")

        assert resp.status_code == 200
        data = resp.json()
        assert len(data["applications"]) == 1
        assert data["applications"][0]["id"] == matching.id

    @pytest.mark.asyncio
    async def test_dept_admin_sees_only_own_department(self, session_factory, monkeypatch):
        async with session_factory() as session:
            own = await _seed_application(session, applicant_id="user-1", department_id="dept-1")
            await _seed_application(session, applicant_id="user-2", department_id="dept-2")

        async with _client(monkeypatch, session_factory, _make_user(role="department_admin", dept_id="dept-1")) as client:
            resp = await client.get("/api/visibility-applications")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert [item["id"] for item in data["applications"]] == [own.id]

    @pytest.mark.asyncio
    async def test_dept_admin_without_department_sees_department_less_applications(self, session_factory, monkeypatch):
        """Compatibility history: a department-less admin only sees department-less rows."""
        async with session_factory() as session:
            unscoped = await _seed_application(session, applicant_id="user-1", department_id=None)
            await _seed_application(session, applicant_id="user-2", department_id="dept-1")

        async with _client(monkeypatch, session_factory, _make_user(role="department_admin", dept_id=None)) as client:
            resp = await client.get("/api/visibility-applications")

        assert resp.status_code == 200
        data = resp.json()
        assert [item["id"] for item in data["applications"]] == [unscoped.id]

    @pytest.mark.asyncio
    async def test_legacy_rows_remain_visible_for_cleanup(self, session_factory, monkeypatch):
        async with session_factory() as session:
            legacy = await _seed_application(session, canonical_resource_id=None, applicant_id="user-1")

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin")) as client:
            resp = await client.get("/api/visibility-applications")

        assert resp.status_code == 200
        assert [item["id"] for item in resp.json()["applications"]] == [legacy.id]

    @pytest.mark.asyncio
    async def test_list_exposes_canonical_binding_marker(self, session_factory, monkeypatch):
        """The compat list marks canonical binding; a null marker means legacy."""
        async with session_factory() as session:
            legacy = await _seed_application(session, canonical_resource_id=None, applicant_id="user-1")
            canonical = await _seed_application(
                session,
                canonical_resource_id="res-1",
                resource_id="slug-res-1",
                applicant_id="user-2",
            )

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin")) as client:
            resp = await client.get("/api/visibility-applications")

        assert resp.status_code == 200
        items = {item["id"]: item for item in resp.json()["applications"]}
        assert items[legacy.id]["canonical_resource_id"] is None
        assert items[canonical.id]["canonical_resource_id"] == "res-1"

    @pytest.mark.asyncio
    async def test_lists_with_pagination_and_descending_order(self, session_factory, monkeypatch):
        base = datetime(2025, 1, 1)
        async with session_factory() as session:
            oldest = await _seed_application(session, applicant_id="user-1", submitted_at=base)
            middle = await _seed_application(session, applicant_id="user-2", submitted_at=base.replace(month=2))
            newest = await _seed_application(session, applicant_id="user-3", submitted_at=base.replace(month=3))

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin")) as client:
            resp = await client.get("/api/visibility-applications?page=1&page_size=2")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 3
        assert data["page"] == 1
        assert data["page_size"] == 2
        # Descending submission order keeps the newest applications first.
        assert [item["id"] for item in data["applications"]] == [newest.id, middle.id]
        assert oldest.id not in {item["id"] for item in data["applications"]}

    @pytest.mark.asyncio
    async def test_page_beyond_results_returns_empty(self, session_factory, monkeypatch):
        async with session_factory() as session:
            await _seed_application(session, applicant_id="user-1")

        async with _client(monkeypatch, session_factory, _make_user(role="super_admin")) as client:
            resp = await client.get("/api/visibility-applications?page=5&page_size=20")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert data["applications"] == []
