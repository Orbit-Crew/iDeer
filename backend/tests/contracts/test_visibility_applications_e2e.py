"""End-to-end workflow tests for the visibility application lifecycle.

Drives both HTTP surfaces — the ``/api/visibility-applications``
compatibility router and the canonical ``/api/resources`` router — against
real SQLite persistence, proving ``ResourceService`` is the single lifecycle
owner (canonical-only ADR 2026-08-14):

- submissions from either route target the same canonical record with the
  frozen published-version anchor;
- review through either route produces the same outcome;
- approval mutates the canonical resource and never writes legacy
  ``resource_metadata`` rows (the dual-write branch is removed);
- legacy (pre-canonical) rows remain visible and withdrawable for cleanup
  but fail closed on review.
"""

from __future__ import annotations

import json
import uuid
from unittest.mock import MagicMock

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
import app.agentplatform.rbac_models  # noqa: F401 - register users_ext
import app.agentplatform.resource_models  # noqa: F401 - register resource tables
import app.agentplatform.visibility_models  # noqa: F401 - register visibility tables
from app.agentplatform.audit_model import AuditLog
from app.agentplatform.resource_models import Resource, ResourceMetadata, ResourceVersion
from app.agentplatform.resources.service import (
    ResourceAction,
    ResourceActor,
    ResourceConflict,
    ResourceService,
)
from app.agentplatform.visibility_models import VisibilityApplication
from app.gateway import audit as audit_module
from app.gateway.authz import get_current_rbac_user
from app.gateway.routers import resources as resources_router
from app.gateway.routers import visibility_applications
from app.gateway.routers.visibility_applications import router as vis_router
from deerflow.persistence.base import Base

pytestmark = pytest.mark.no_auto_user


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def session_factory(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'visibility-e2e.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


def _make_user(user_id: str = "user-1", role: str = "user", dept_id: str | None = "dept-1") -> MagicMock:
    user = MagicMock()
    user.id = user_id
    user.role = role
    user.department_id = dept_id
    user.disabled = False
    user.username = f"user-{user_id}"
    return user


def _build_app(user: MagicMock, monkeypatch: pytest.MonkeyPatch, session_factory) -> FastAPI:
    """Mount both visibility surfaces with one authenticated user."""
    app = FastAPI()
    app.include_router(vis_router)
    app.include_router(resources_router.router)

    async def _stub_rbac():
        return user

    app.dependency_overrides[get_current_rbac_user] = _stub_rbac
    monkeypatch.setattr(visibility_applications, "get_session_factory", lambda: session_factory)
    monkeypatch.setattr(resources_router, "_factory", lambda: session_factory)
    monkeypatch.setattr(audit_module, "get_session_factory", lambda: session_factory)
    return app


def _client(app: FastAPI) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _seed_resource(
    session: AsyncSession,
    *,
    resource_id: str,
    owner_id: str = "user-1",
    visibility: str = "private",
    resource_type: str = "skill",
) -> Resource:
    resource = Resource(
        id=resource_id,
        type=resource_type,
        slug=f"slug-{resource_id}",
        display_name=resource_id,
        owner_id=owner_id,
        visibility=visibility,
        scope_department_id=None,
        lifecycle_status="active",
        latest_version=1,
        draft_revision=0,
        storage_kind="filesystem" if resource_type != "workflow" else "database",
        storage_key=f"{resource_type}s/{resource_id}",
        system_owned=False,
        authz_revision=1,
    )
    session.add(resource)
    session.add(
        ResourceVersion(
            id=f"version-{resource_id}",
            resource_id=resource_id,
            version=1,
            content_hash="a" * 64,
            storage_key=f"{resource_type}s/{resource_id}/versions/1",
            scan_result={"status": "clean"},
            created_by=owner_id,
        )
    )
    await session.commit()
    return resource


async def _seed_legacy_application(session: AsyncSession, **overrides) -> VisibilityApplication:
    payload = dict(
        id=str(uuid.uuid4()),
        resource_type="skill",
        resource_id="legacy-skill",
        canonical_resource_id=None,
        applicant_id="user-1",
        current_visibility="private",
        target_visibility="public",
        department_id=None,
        reason="pre-governance",
        status="pending",
        version=1,
    )
    payload.update(overrides)
    application = VisibilityApplication(**payload)
    session.add(application)
    await session.commit()
    return application


def _applicant_actor(user_id: str = "user-1") -> ResourceActor:
    return ResourceActor(
        user_id=user_id,
        department_id=None,
        role="user",
        permissions=frozenset({ResourceAction.READ, ResourceAction.USE, ResourceAction.WRITE}),
    )


def _admin_actor(user_id: str) -> ResourceActor:
    return ResourceActor(
        user_id=user_id,
        department_id=None,
        role="super_admin",
        permissions=frozenset(ResourceAction),
    )


async def _seed_pending_application(session: AsyncSession, *, resource_id: str) -> tuple[Resource, VisibilityApplication]:
    """Seed a published private resource plus its pending canonical application."""
    resource = await _seed_resource(session, resource_id=resource_id, owner_id="user-1")
    application = await ResourceService(session, _applicant_actor("user-1")).request_visibility(
        resource.id,
        target_visibility="public",
        scope_department_id=None,
        reason="concurrency seed",
    )
    await session.commit()
    return resource, application


# ---------------------------------------------------------------------------
# Cross-route equivalence
# ---------------------------------------------------------------------------


class TestCrossRouteEquivalence:
    @pytest.mark.asyncio
    async def test_submit_via_both_routes_targets_same_canonical_record(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="cross-route")

        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        async with _client(owner_app) as client:
            canonical_submit = await client.post(
                f"/api/resources/{resource.id}/visibility-applications",
                json={"target_visibility": "public", "reason": "via canonical route"},
            )
            assert canonical_submit.status_code == 201
            canonical_payload = canonical_submit.json()
            assert canonical_payload["resource_id"] == resource.id
            assert canonical_payload["requested_version"] == 1
            assert canonical_payload["requested_hash"] == "a" * 64
            canonical_id = canonical_payload["id"]

            # Release the pending slot, then submit through the compatibility route.
            withdraw = await client.put(f"/api/visibility-applications/{canonical_id}/withdraw", json={"version": 1})
            assert withdraw.status_code == 200

            compat_submit = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "public", "reason": "via compat route"},
            )
            assert compat_submit.status_code == 201
            compat_payload = compat_submit.json()
            # The compatibility shape exposes the canonical slug.
            assert compat_payload["resource_id"] == resource.slug

        async with session_factory() as session:
            rows = list((await session.execute(select(VisibilityApplication))).scalars())
            assert len(rows) == 2  # one withdrawn, one pending
            pending = [row for row in rows if row.status == "pending"]
            assert len(pending) == 1
            assert pending[0].id == compat_payload["id"]
            assert pending[0].canonical_resource_id == resource.id
            assert pending[0].requested_version == 1
            assert pending[0].requested_hash == "a" * 64

    @pytest.mark.asyncio
    async def test_review_via_either_route_produces_same_outcome(self, session_factory, monkeypatch):
        owner = _make_user(user_id="user-1")
        admin = _make_user(role="super_admin", user_id="admin-1")
        owner_app = _build_app(owner, monkeypatch, session_factory)
        admin_app = _build_app(admin, monkeypatch, session_factory)

        # Case A: compatibility submit → canonical admin review route.
        async with session_factory() as session:
            resource_a = await _seed_resource(session, resource_id="review-route-a")
        async with _client(owner_app) as client:
            submit = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource_a.id, "target_visibility": "public"},
            )
            assert submit.status_code == 201
            app_id = submit.json()["id"]
        async with _client(admin_app) as client:
            review = await client.post(
                f"/api/resources/admin/visibility-applications/{app_id}/review",
                json={"approve": True, "comment": "canonical review", "version": 1},
            )
        assert review.status_code == 200
        assert review.json()["status"] == "approved"
        assert review.json()["version"] == 2
        async with session_factory() as session:
            assert (await session.get(Resource, resource_a.id)).visibility == "public"

        # Case B: canonical submit → compatibility review route.
        async with session_factory() as session:
            resource_b = await _seed_resource(session, resource_id="review-route-b")
        async with _client(owner_app) as client:
            submit = await client.post(
                f"/api/resources/{resource_b.id}/visibility-applications",
                json={"target_visibility": "public", "reason": "canonical submit"},
            )
            assert submit.status_code == 201
            app_id = submit.json()["id"]
        async with _client(admin_app) as client:
            review = await client.put(
                f"/api/visibility-applications/{app_id}",
                json={"action": "approved", "comment": "compat review", "version": 1},
            )
        assert review.status_code == 200
        assert review.json()["status"] == "approved"
        assert review.json()["version"] == 2
        async with session_factory() as session:
            assert (await session.get(Resource, resource_b.id)).visibility == "public"

    @pytest.mark.asyncio
    async def test_canonical_review_route_records_visibility_change_audit(self, session_factory, monkeypatch):
        """The canonical admin review route writes the same audit outcome as the compat route."""
        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        admin_app = _build_app(_make_user(role="super_admin", user_id="admin-1"), monkeypatch, session_factory)
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="review-audit")
        async with _client(owner_app) as client:
            submit = await client.post(
                f"/api/resources/{resource.id}/visibility-applications",
                json={"target_visibility": "public", "reason": "audit probe"},
            )
            assert submit.status_code == 201
            app_id = submit.json()["id"]
        async with _client(admin_app) as client:
            review = await client.post(
                f"/api/resources/admin/visibility-applications/{app_id}/review",
                json={"approve": True, "comment": "canonical audit", "version": 1},
            )
        assert review.status_code == 200
        async with session_factory() as session:
            audits = list((await session.execute(select(AuditLog).where(AuditLog.action == "visibility_change"))).scalars())
            assert len(audits) == 1
            assert audits[0].actor_id == "admin-1"
            assert audits[0].resource_id == resource.id
            detail = json.loads(audits[0].detail)
            assert detail["old_visibility"] == "private"
            assert detail["target_visibility"] == "public"
            assert detail["status"] == "approved"
            assert detail["requested_version"] == 1
            assert detail["requested_hash"] == "a" * 64

    @pytest.mark.asyncio
    async def test_admin_review_requires_approve_permission(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="admin-review-rbac")
            application = VisibilityApplication(
                id="admin-review-app",
                resource_type="skill",
                resource_id=resource.slug,
                canonical_resource_id=resource.id,
                requested_version=1,
                requested_hash="a" * 64,
                applicant_id="user-1",
                current_visibility="private",
                target_visibility="public",
                reason="rbac",
                status="pending",
                version=1,
            )
            session.add(application)
            await session.commit()

        plain_user_app = _build_app(_make_user(user_id="plain-user"), monkeypatch, session_factory)
        async with _client(plain_user_app) as client:
            resp = await client.post(
                f"/api/resources/admin/visibility-applications/{application.id}/review",
                json={"approve": True, "comment": "", "version": 1},
            )
        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_admin_listing_hides_legacy_rows(self, session_factory, monkeypatch):
        async with session_factory() as session:
            canonical = VisibilityApplication(
                id="canonical-row",
                resource_type="skill",
                resource_id="slug-canonical-row",
                canonical_resource_id="canonical-res-id",
                requested_version=1,
                requested_hash="a" * 64,
                applicant_id="user-1",
                current_visibility="private",
                target_visibility="public",
                reason="canonical",
                status="pending",
                version=1,
            )
            legacy = await _seed_legacy_application(session, applicant_id="user-2")
            session.add(canonical)
            await session.commit()

        admin_app = _build_app(_make_user(role="super_admin", user_id="admin-1"), monkeypatch, session_factory)
        async with _client(admin_app) as client:
            resp = await client.get("/api/resources/admin/visibility-applications")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert [item["id"] for item in data["items"]] == [canonical.id]
        assert legacy.id not in {item["id"] for item in data["items"]}


# ---------------------------------------------------------------------------
# Full workflows through the compatibility router
# ---------------------------------------------------------------------------


class TestFullWorkflow:
    @pytest.mark.asyncio
    async def test_submit_then_approve_updates_canonical_resource(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="workflow-approve")

        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        admin_app = _build_app(_make_user(role="super_admin", user_id="admin-1"), monkeypatch, session_factory)
        async with _client(owner_app) as client:
            submit = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "public", "reason": "Need public"},
            )
            assert submit.status_code == 201
            app_id = submit.json()["id"]

        async with _client(admin_app) as client:
            review = await client.put(
                f"/api/visibility-applications/{app_id}",
                json={"action": "approved", "comment": "Approved", "version": 1},
            )
        assert review.status_code == 200
        data = review.json()
        assert data["status"] == "approved"
        assert data["version"] == 2
        assert data["reviewed_by"] == "admin-1"
        assert data["reviewed_at"] is not None

        async with session_factory() as session:
            stored = await session.get(Resource, resource.id)
            assert stored.visibility == "public"
            assert stored.scope_department_id is None
            assert stored.authz_revision == 2
            audits = list((await session.execute(select(AuditLog).where(AuditLog.action == "visibility_change"))).scalars())
            assert len(audits) == 1
            assert audits[0].resource_id == resource.id
            detail = json.loads(audits[0].detail)
            assert detail["old_visibility"] == "private"
            assert detail["target_visibility"] == "public"
            assert detail["status"] == "approved"
            assert detail["requested_version"] == 1
            assert detail["requested_hash"] == "a" * 64

    @pytest.mark.asyncio
    async def test_submit_then_reject(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="workflow-reject")

        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        admin_app = _build_app(_make_user(role="super_admin", user_id="admin-1"), monkeypatch, session_factory)
        async with _client(owner_app) as client:
            submit = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "public"},
            )
            assert submit.status_code == 201
            app_id = submit.json()["id"]

        async with _client(admin_app) as client:
            review = await client.put(
                f"/api/visibility-applications/{app_id}",
                json={"action": "rejected", "comment": "Denied", "version": 1},
            )
        assert review.status_code == 200
        assert review.json()["status"] == "rejected"
        assert review.json()["version"] == 2
        async with session_factory() as session:
            assert (await session.get(Resource, resource.id)).visibility == "private"

    @pytest.mark.asyncio
    async def test_submit_then_withdraw_then_resubmit(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="workflow-withdraw")

        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        async with _client(owner_app) as client:
            submit = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "public"},
            )
            assert submit.status_code == 201
            first_id = submit.json()["id"]

            withdraw = await client.put(f"/api/visibility-applications/{first_id}/withdraw", json={"version": 1})
            assert withdraw.status_code == 200
            assert withdraw.json()["success"] is True

            # The pending slot is released, so a fresh application succeeds.
            resubmit = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "department"},
            )
            assert resubmit.status_code == 201

        async with session_factory() as session:
            rows = {row.id: row for row in (await session.execute(select(VisibilityApplication))).scalars()}
            assert (rows[first_id].status, rows[first_id].version) == ("withdrawn", 2)
            fresh = rows[resubmit.json()["id"]]
            assert fresh.status == "pending"
            assert fresh.target_visibility == "department"
            assert fresh.department_id == "dept-1"

    @pytest.mark.asyncio
    async def test_review_optimistic_lock_conflict(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="workflow-lock")

        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        admin_app = _build_app(_make_user(role="super_admin", user_id="admin-1"), monkeypatch, session_factory)
        async with _client(owner_app) as client:
            submit = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "public"},
            )
            app_id = submit.json()["id"]

        async with _client(admin_app) as client:
            stale = await client.put(
                f"/api/visibility-applications/{app_id}",
                json={"action": "approved", "comment": "", "version": 99},
            )
            assert stale.status_code == 409
            assert "version changed" in stale.json()["detail"].lower()

            current = await client.put(
                f"/api/visibility-applications/{app_id}",
                json={"action": "approved", "comment": "", "version": 1},
            )
            assert current.status_code == 200

    @pytest.mark.asyncio
    async def test_withdraw_optimistic_lock_conflict(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="workflow-withdraw-lock")

        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        async with _client(owner_app) as client:
            submit = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "public"},
            )
            app_id = submit.json()["id"]

            stale = await client.put(f"/api/visibility-applications/{app_id}/withdraw", json={"version": 5})
            assert stale.status_code == 409
            assert "version mismatch" in stale.json()["detail"].lower()

            current = await client.put(f"/api/visibility-applications/{app_id}/withdraw", json={"version": 1})
            assert current.status_code == 200


# ---------------------------------------------------------------------------
# Canonical-only guarantees (removed dual-write)
# ---------------------------------------------------------------------------


class TestCanonicalOnly:
    @pytest.mark.asyncio
    async def test_approval_never_writes_resource_metadata(self, session_factory, monkeypatch):
        """The legacy ResourceMetadata dual-write is gone: approval touches only
        the canonical resource (replaces the retired C3 dual-write contract)."""
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="dual-write", owner_id="user-1")
            for legacy_type in ("skill", "agent", "workflow"):
                session.add(
                    ResourceMetadata(
                        id=f"meta-{legacy_type}",
                        resource_type=legacy_type,
                        resource_id=resource.slug,
                        owner_id="user-1",
                        visibility="private",
                        version=3,
                    )
                )
            await session.commit()

        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        admin_app = _build_app(_make_user(role="super_admin", user_id="admin-1"), monkeypatch, session_factory)
        async with _client(owner_app) as client:
            submit = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "public"},
            )
            assert submit.status_code == 201
            app_id = submit.json()["id"]
        async with _client(admin_app) as client:
            review = await client.put(
                f"/api/visibility-applications/{app_id}",
                json={"action": "approved", "comment": "canonical only", "version": 1},
            )
        assert review.status_code == 200

        async with session_factory() as session:
            assert (await session.get(Resource, resource.id)).visibility == "public"
            metadata_rows = list((await session.execute(select(ResourceMetadata))).scalars())
            assert len(metadata_rows) == 3
            assert all(row.visibility == "private" and row.version == 3 for row in metadata_rows)

    @pytest.mark.asyncio
    async def test_legacy_row_visible_withdrawable_but_not_reviewable(self, session_factory, monkeypatch):
        async with session_factory() as session:
            legacy = await _seed_legacy_application(session, applicant_id="user-1")

        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        admin_app = _build_app(_make_user(role="super_admin", user_id="admin-1"), monkeypatch, session_factory)

        async with _client(admin_app) as client:
            listed = await client.get("/api/visibility-applications")
            assert listed.status_code == 200
            assert [item["id"] for item in listed.json()["applications"]] == [legacy.id]
            # The compat list marks the canonical binding; legacy rows carry null.
            assert listed.json()["applications"][0]["canonical_resource_id"] is None

            review = await client.put(
                f"/api/visibility-applications/{legacy.id}",
                json={"action": "approved", "comment": "", "version": 1},
            )
            assert review.status_code == 404
            assert "canonical resource" in review.json()["detail"].lower()

        async with _client(owner_app) as client:
            withdraw = await client.put(f"/api/visibility-applications/{legacy.id}/withdraw", json={"version": 1})
            assert withdraw.status_code == 200
            assert withdraw.json()["success"] is True

        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, legacy.id)
            assert stored.status == "withdrawn"

    @pytest.mark.asyncio
    async def test_archive_auto_withdraw_commits_audit_row(self, session_factory, monkeypatch):
        """Archiving a resource withdraws pending applications with an audit row."""
        async with session_factory() as session:
            resource, application = await _seed_pending_application(session, resource_id="archive-audit")

        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        async with _client(owner_app) as client:
            archived = await client.post(f"/api/resources/{resource.id}/archive")
            assert archived.status_code == 200

        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, application.id)
            assert (stored.status, stored.version) == ("withdrawn", 2)
            audits = list((await session.execute(select(AuditLog).where(AuditLog.action == "visibility_application_withdrawn"))).scalars())
            assert len(audits) == 1
            assert audits[0].actor_id == "user-1"
            assert audits[0].resource_type == "skill"
            assert audits[0].resource_id == resource.id
            detail = json.loads(audits[0].detail)
            assert detail["application_id"] == application.id
            assert detail["status"] == "withdrawn"
            assert detail["trigger"] == "resource_archived"


# ---------------------------------------------------------------------------
# Submit conflicts (pending-uniqueness contract)
# ---------------------------------------------------------------------------


class TestSubmitConflicts:
    @pytest.mark.asyncio
    async def test_canonical_submit_colliding_with_legacy_pending_row_returns_409(self, session_factory, monkeypatch):
        """A pre-canonical pending row for the same (type, slug, applicant) is
        invisible to the canonical pre-check but violates the legacy unique
        index: the canonical route must answer 409, not 500."""
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="legacy-collision")
            session.add(
                VisibilityApplication(
                    id="legacy-pending",
                    resource_type="skill",
                    resource_id=resource.slug,
                    canonical_resource_id=None,
                    applicant_id="user-1",
                    current_visibility="private",
                    target_visibility="public",
                    reason="pre-governance",
                    status="pending",
                    version=1,
                )
            )
            await session.commit()

        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        async with _client(owner_app) as client:
            resp = await client.post(
                f"/api/resources/{resource.id}/visibility-applications",
                json={"target_visibility": "public", "reason": "new request"},
            )

        assert resp.status_code == 409
        assert "pending application already exists" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_duplicate_canonical_submit_returns_409(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="duplicate-submit")

        owner_app = _build_app(_make_user(user_id="user-1"), monkeypatch, session_factory)
        async with _client(owner_app) as client:
            first = await client.post(
                f"/api/resources/{resource.id}/visibility-applications",
                json={"target_visibility": "public", "reason": "first"},
            )
            assert first.status_code == 201
            second = await client.post(
                f"/api/resources/{resource.id}/visibility-applications",
                json={"target_visibility": "public", "reason": "second"},
            )

        assert second.status_code == 409
        assert "pending" in second.json()["detail"].lower()


# ---------------------------------------------------------------------------
# Concurrent transitions (atomic optimistic locking)
# ---------------------------------------------------------------------------


class TestConcurrentTransitions:
    """Two sessions race on the same pending application: the atomic conditional
    UPDATE lets exactly one transition commit; the loser gets a conflict error
    and the resource/application state stays consistent."""

    @pytest.mark.asyncio
    async def test_concurrent_approve_and_reject_only_one_commits(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource, application = await _seed_pending_application(session, resource_id="race-review")
            app_id = application.id

        async with session_factory() as session_a, session_factory() as session_b:
            # Both reviewers load the same pending v1 row before either commits.
            assert await session_a.get(VisibilityApplication, app_id) is not None
            assert await session_b.get(VisibilityApplication, app_id) is not None

            approved = await ResourceService(session_a, _admin_actor("admin-a")).review_visibility_application(
                app_id,
                approve=True,
                comment="yes",
                expected_version=1,
            )
            await session_a.commit()

            with pytest.raises(ResourceConflict):
                await ResourceService(session_b, _admin_actor("admin-b")).review_visibility_application(
                    app_id,
                    approve=False,
                    comment="no",
                    expected_version=1,
                )
            await session_b.rollback()

        assert approved.status == "approved"
        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, app_id)
            assert (stored.status, stored.version) == ("approved", 2)
            assert (await session.get(Resource, resource.id)).visibility == "public"

    @pytest.mark.asyncio
    async def test_concurrent_approve_and_withdraw_only_one_commits(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource, application = await _seed_pending_application(session, resource_id="race-approve-withdraw")
            app_id = application.id

        async with session_factory() as session_a, session_factory() as session_b:
            assert await session_a.get(VisibilityApplication, app_id) is not None
            assert await session_b.get(VisibilityApplication, app_id) is not None

            approved = await ResourceService(session_a, _admin_actor("admin-a")).review_visibility_application(
                app_id,
                approve=True,
                comment="",
                expected_version=1,
            )
            await session_a.commit()

            with pytest.raises(ResourceConflict):
                await ResourceService(session_b, _applicant_actor("user-1")).withdraw_visibility_application(
                    app_id,
                    expected_version=1,
                )
            await session_b.rollback()

        assert approved.status == "approved"
        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, app_id)
            assert (stored.status, stored.version) == ("approved", 2)
            assert (await session.get(Resource, resource.id)).visibility == "public"

    @pytest.mark.asyncio
    async def test_concurrent_withdraw_then_approve_leaves_resource_untouched(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource, application = await _seed_pending_application(session, resource_id="race-withdraw-approve")
            app_id = application.id

        async with session_factory() as session_a, session_factory() as session_b:
            assert await session_a.get(VisibilityApplication, app_id) is not None
            assert await session_b.get(VisibilityApplication, app_id) is not None

            withdrawn = await ResourceService(session_a, _applicant_actor("user-1")).withdraw_visibility_application(
                app_id,
                expected_version=1,
            )
            await session_a.commit()

            with pytest.raises(ResourceConflict):
                await ResourceService(session_b, _admin_actor("admin-b")).review_visibility_application(
                    app_id,
                    approve=True,
                    comment="",
                    expected_version=1,
                )
            await session_b.rollback()

        assert withdrawn.status == "withdrawn"
        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, app_id)
            assert (stored.status, stored.version) == ("withdrawn", 2)
            assert (await session.get(Resource, resource.id)).visibility == "private"


# ---------------------------------------------------------------------------
# RBAC
# ---------------------------------------------------------------------------


class TestRBAC:
    @pytest.mark.asyncio
    async def test_viewer_cannot_review(self, session_factory, monkeypatch):
        viewer_app = _build_app(_make_user(role="viewer", user_id="viewer-1"), monkeypatch, session_factory)
        async with _client(viewer_app) as client:
            resp = await client.put(
                f"/api/visibility-applications/{uuid.uuid4()}",
                json={"action": "approved", "comment": "", "version": 1},
            )
        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_regular_user_cannot_list(self, session_factory, monkeypatch):
        user_app = _build_app(_make_user(role="user", user_id="user-1"), monkeypatch, session_factory)
        async with _client(user_app) as client:
            resp = await client.get("/api/visibility-applications")
        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_regular_user_can_submit(self, session_factory, monkeypatch):
        async with session_factory() as session:
            resource = await _seed_resource(session, resource_id="rbac-submit")

        user_app = _build_app(_make_user(role="user", user_id="user-1"), monkeypatch, session_factory)
        async with _client(user_app) as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={"resource_type": "skill", "resource_id": resource.id, "target_visibility": "public"},
            )
        assert resp.status_code == 201
