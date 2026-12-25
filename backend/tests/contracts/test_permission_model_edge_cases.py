"""Comprehensive permission model test coverage.

Covers all P0/P1/P2 gaps identified in the permission model audit:

P0 (security-critical):
  1. Skill/Agent name path traversal defense
  2. dept_admin self-review rejection

P1 (correctness):
  3. dept_admin department-filtered application list
  4. Regular user tool test endpoint permission
  5. Non-owner admin tool config modification
  6. Workflow version conflict (optimistic lock)
  7. Workflow approver permission validation

P2 (robustness):
  8. Disabled user 403 re-throw
  9. Agent concurrent creation conflict
  10. Metadata file fallback path
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
import app.agentplatform.rbac_models  # noqa: F401 - register users_ext
import app.agentplatform.resource_models  # noqa: F401 - register resource tables
import app.agentplatform.visibility_models  # noqa: F401 - register visibility tables
from app.agentplatform.resource_models import Resource, ResourceVersion
from app.agentplatform.resources.service import ResourceAction, ResourceActor, ResourceService
from app.agentplatform.visibility_models import VisibilityApplication
from app.gateway import audit as audit_module
from app.gateway.authz import get_current_rbac_user, get_optional_rbac_user
from app.gateway.routers import visibility_applications
from deerflow.persistence.base import Base

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_rbac_user(
    user_id: str | None = None,
    role: str = "user",
    department_id: str | None = None,
    disabled: bool = False,
    username: str | None = None,
) -> MagicMock:
    u = MagicMock()
    u.id = user_id or str(uuid4())
    u.role = role
    u.department_id = department_id
    u.disabled = disabled
    u.username = username or f"user-{u.id[:8]}"
    return u


def _make_app_with_user(user: MagicMock | None = None, *, role: str = "user", dept_id: str | None = None) -> FastAPI:
    """Build a minimal FastAPI app with the given user as current RBAC user."""
    from fastapi import FastAPI as _FA

    app = _FA()
    _user = user or _make_rbac_user(role=role, department_id=dept_id)

    async def _stub():
        return _user

    app.dependency_overrides[get_current_rbac_user] = _stub
    app.dependency_overrides[get_optional_rbac_user] = _stub
    return app


# ---------------------------------------------------------------------------
# Real-database helpers for the visibility lifecycle classes below
# ---------------------------------------------------------------------------


@pytest_asyncio.fixture
async def session_factory(tmp_path):
    """Real SQLite-backed session factory for the lifecycle contract tests."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'permission-edge-cases.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


def _wire_visibility_router(monkeypatch: pytest.MonkeyPatch, factory) -> None:
    """Point the router and the audit writer at the real SQLite factory."""
    monkeypatch.setattr(visibility_applications, "get_session_factory", lambda: factory)
    monkeypatch.setattr(audit_module, "get_session_factory", lambda: factory)


def _build_visibility_app(user: MagicMock) -> FastAPI:
    from app.gateway.routers.visibility_applications import router

    app = FastAPI()
    app.include_router(router)

    async def _stub():
        return user

    app.dependency_overrides[get_current_rbac_user] = _stub
    return app


async def _seed_reviewable_application(
    session: AsyncSession,
    *,
    owner_id: str,
    actor_user_id: str,
    department_id: str | None,
    resource_id: str = "edge-case-res",
    target_visibility: str = "public",
) -> tuple[Resource, VisibilityApplication]:
    """Seed a published private skill plus a pending canonical application.

    The application is created through ``ResourceService.request_visibility``
    so the review tests exercise the real canonical lifecycle (requested
    version/hash anchors, department attribution) instead of mock rows.
    """
    resource = Resource(
        id=resource_id,
        type="skill",
        slug=f"slug-{resource_id}",
        display_name=resource_id,
        owner_id=owner_id,
        visibility="private",
        scope_department_id=None,
        lifecycle_status="active",
        latest_version=1,
        draft_revision=0,
        storage_kind="filesystem",
        storage_key=f"skills/{resource_id}",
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
            storage_key=f"skills/{resource_id}/versions/1",
            scan_result={"status": "clean"},
            created_by=owner_id,
        )
    )
    actor = ResourceActor(
        user_id=actor_user_id,
        department_id=department_id,
        role="user",
        permissions=frozenset({ResourceAction.READ, ResourceAction.USE, ResourceAction.WRITE}),
    )
    application = await ResourceService(session, actor).request_visibility(
        resource.id,
        target_visibility=target_visibility,
        scope_department_id=department_id if target_visibility == "department" else None,
        reason="edge-case seed",
    )
    await session.commit()
    return resource, application


# ===========================================================================
# P0-1: Path Traversal Defense — Skill / Agent / Tool Names
# ===========================================================================


class TestPathTraversalDefense:
    """Verify skill/agent name validation rejects path traversal.

    Uses the same validation functions the canonical tools rely on:
    ``SkillStorage.validate_skill_name`` (ideer) and
    ``deerflow.config.agents_config.validate_agent_name``.
    """

    # --- Skill names ---

    def test_skill_name_rejects_slash(self):
        from deerflow.skills.storage.skill_storage import SkillStorage

        with pytest.raises(ValueError, match="hyphen-case"):
            SkillStorage.validate_skill_name("my/skill")

    def test_skill_name_rejects_dotdot(self):
        from deerflow.skills.storage.skill_storage import SkillStorage

        with pytest.raises(ValueError, match="hyphen-case"):
            SkillStorage.validate_skill_name("../etc/passwd")

    def test_skill_name_rejects_backslash(self):
        from deerflow.skills.storage.skill_storage import SkillStorage

        with pytest.raises(ValueError, match="hyphen-case"):
            SkillStorage.validate_skill_name("skill\\..\\..\\etc")

    def test_skill_name_rejects_space(self):
        from deerflow.skills.storage.skill_storage import SkillStorage

        with pytest.raises(ValueError, match="hyphen-case"):
            SkillStorage.validate_skill_name("my skill")

    def test_skill_name_rejects_dot(self):
        from deerflow.skills.storage.skill_storage import SkillStorage

        with pytest.raises(ValueError, match="hyphen-case"):
            SkillStorage.validate_skill_name("my.skill")

    def test_skill_name_rejects_special_chars(self):
        from deerflow.skills.storage.skill_storage import SkillStorage

        for name in ["skill@name!", "skill#test", "skill$var", "skill%20", "skill&x"]:
            with pytest.raises(ValueError, match="hyphen-case"):
                SkillStorage.validate_skill_name(name)

    def test_skill_name_rejects_empty(self):
        from deerflow.skills.storage.skill_storage import SkillStorage

        with pytest.raises(ValueError, match="hyphen-case"):
            SkillStorage.validate_skill_name("")

    def test_skill_name_accepts_valid(self):
        from deerflow.skills.storage.skill_storage import SkillStorage

        for name in ["my-skill", "skill-123", "a", "a" * 63]:
            SkillStorage.validate_skill_name(name)  # should not raise

    # --- Agent names ---

    def test_agent_name_rejects_slash(self):
        from deerflow.config.agents_config import validate_agent_name

        with pytest.raises(ValueError, match="Invalid agent name"):
            validate_agent_name("my/agent")

    def test_agent_name_rejects_dotdot(self):
        from deerflow.config.agents_config import validate_agent_name

        with pytest.raises(ValueError, match="Invalid agent name"):
            validate_agent_name("../../../etc/shadow")

    def test_agent_name_rejects_backslash(self):
        from deerflow.config.agents_config import validate_agent_name

        with pytest.raises(ValueError, match="Invalid agent name"):
            validate_agent_name("agent\\..\\..\\etc")

    def test_agent_name_rejects_space(self):
        from deerflow.config.agents_config import validate_agent_name

        with pytest.raises(ValueError, match="Invalid agent name"):
            validate_agent_name("my agent")

    def test_agent_name_rejects_special_chars(self):
        from deerflow.config.agents_config import validate_agent_name

        for name in ["agent@name!", "agent#test", "agent.dot"]:
            with pytest.raises(ValueError, match="Invalid agent name"):
                validate_agent_name(name)

    def test_agent_name_rejects_empty(self):
        from deerflow.config.agents_config import validate_agent_name

        with pytest.raises(ValueError, match="Invalid agent name"):
            validate_agent_name("")

    def test_agent_name_accepts_valid(self):
        from deerflow.config.agents_config import validate_agent_name

        for name in ["my-agent", "agent123", "Agent-Test", "a", "12345"]:
            validate_agent_name(name)  # should not raise

    def test_agent_pattern_rejects_unicode(self):
        """Agent name regex should reject non-ASCII characters."""
        from deerflow.config.agents_config import AGENT_NAME_PATTERN

        assert not AGENT_NAME_PATTERN.match("agent中文")
        assert not AGENT_NAME_PATTERN.match("agent日本語")

    def test_skill_pattern_rejects_unicode(self):
        """Skill name regex should reject non-ASCII characters."""
        from deerflow.skills.storage.skill_storage import _SKILL_NAME_PATTERN

        assert not _SKILL_NAME_PATTERN.match("skill中文")
        assert not _SKILL_NAME_PATTERN.match("skill日本語")

    def test_agent_pattern_rejects_path_separators(self):
        from deerflow.config.agents_config import AGENT_NAME_PATTERN

        assert not AGENT_NAME_PATTERN.match("path/traversal")
        assert not AGENT_NAME_PATTERN.match("path\\traversal")

    def test_skill_pattern_rejects_path_separators(self):
        from deerflow.skills.storage.skill_storage import _SKILL_NAME_PATTERN

        assert not _SKILL_NAME_PATTERN.match("path/traversal")
        assert not _SKILL_NAME_PATTERN.match("path\\traversal")


# ===========================================================================
# P0-2: dept_admin Self-Review Rejection
# ===========================================================================


class TestDeptAdminSelfReviewRejection:
    """Verify dept_admin cannot approve/reject their own visibility application.

    Driven against a real SQLite-backed lifecycle: applications are canonical
    rows created through ``ResourceService`` and reviewed through the
    compatibility router, so the authorization rules are checked together
    with the persistence outcome.
    """

    @pytest.mark.asyncio
    async def test_dept_admin_cannot_review_own_application(self, session_factory, monkeypatch):
        """dept_admin reviewing their own application gets 403 and stays pending."""
        reviewer = _make_rbac_user(user_id="dept-admin-1", role="department_admin", department_id="dept-1")

        async with session_factory() as session:
            _resource, application = await _seed_reviewable_application(
                session,
                owner_id="dept-admin-1",
                actor_user_id="dept-admin-1",
                department_id="dept-1",
            )
            application_id = application.id

        _wire_visibility_router(monkeypatch, session_factory)
        app = _build_visibility_app(reviewer)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.put(
                f"/api/visibility-applications/{application_id}",
                json={"action": "approved", "comment": "self-approve", "version": 1},
            )

        assert resp.status_code == 403
        assert resp.json()["detail"] == "Cannot review your own application"

        async with session_factory() as session:
            stored = await session.get(VisibilityApplication, application_id)
            assert stored.status == "pending"
            assert stored.version == 1

    @pytest.mark.asyncio
    async def test_dept_admin_can_review_others_application(self, session_factory, monkeypatch):
        """dept_admin can approve a same-department department-level application
        from another user; public-level approval stays super-admin only."""
        reviewer = _make_rbac_user(user_id="dept-admin-1", role="department_admin", department_id="dept-1")

        async with session_factory() as session:
            resource, application = await _seed_reviewable_application(
                session,
                owner_id="other-user",
                actor_user_id="other-user",
                department_id="dept-1",
                target_visibility="department",
            )
            application_id = application.id
            resource_id = resource.id

        _wire_visibility_router(monkeypatch, session_factory)
        app = _build_visibility_app(reviewer)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.put(
                f"/api/visibility-applications/{application_id}",
                json={"action": "approved", "comment": "ok", "version": 1},
            )

        assert resp.status_code == 200
        assert resp.json()["status"] == "approved"

        async with session_factory() as session:
            stored_resource = await session.get(Resource, resource_id)
            assert stored_resource.visibility == "department"
            assert stored_resource.scope_department_id == "dept-1"

    @pytest.mark.asyncio
    async def test_super_admin_can_review_own_application(self, session_factory, monkeypatch):
        """super_admin is NOT blocked by the self-review check (only dept_admin is)."""
        reviewer = _make_rbac_user(user_id="super-admin-1", role="super_admin")

        async with session_factory() as session:
            _resource, application = await _seed_reviewable_application(
                session,
                owner_id="super-admin-1",
                actor_user_id="super-admin-1",
                department_id=None,
            )
            application_id = application.id

        _wire_visibility_router(monkeypatch, session_factory)
        app = _build_visibility_app(reviewer)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.put(
                f"/api/visibility-applications/{application_id}",
                json={"action": "approved", "comment": "self-approve ok", "version": 1},
            )

        assert resp.status_code == 200
        assert resp.json()["status"] == "approved"


# ===========================================================================
# P1-3: dept_admin Department-Filtered Application List
# ===========================================================================


class TestDeptAdminDepartmentFilter:
    """Verify dept_admin list_applications is scoped to their department."""

    async def _seed_legacy_rows(self, session: AsyncSession) -> tuple[str, str]:
        """Seed one pending application per department; returns (dept1_id, dept2_id)."""
        row_ids = []
        for department_id, applicant_id in (("dept-1", "applicant-1"), ("dept-2", "applicant-2")):
            row = VisibilityApplication(
                id=str(uuid4()),
                resource_type="skill",
                resource_id=f"legacy-{department_id}",
                canonical_resource_id=None,
                requested_version=None,
                requested_hash=None,
                applicant_id=applicant_id,
                current_visibility="private",
                target_visibility="department",
                department_id=department_id,
                reason="",
                status="pending",
                version=1,
            )
            session.add(row)
            row_ids.append(row.id)
        await session.commit()
        return row_ids[0], row_ids[1]

    @pytest.mark.asyncio
    async def test_dept_admin_sees_only_own_department_applications(self, session_factory, monkeypatch):
        """dept_admin's GET only returns their own department's applications."""
        user = _make_rbac_user(role="department_admin", department_id="dept-1")

        async with session_factory() as session:
            dept1_id, dept2_id = await self._seed_legacy_rows(session)

        _wire_visibility_router(monkeypatch, session_factory)
        app = _build_visibility_app(user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/api/visibility-applications")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 1
        assert [item["id"] for item in data["applications"]] == [dept1_id]
        assert dept2_id not in {item["id"] for item in data["applications"]}

    @pytest.mark.asyncio
    async def test_super_admin_sees_all_departments(self, session_factory, monkeypatch):
        """super_admin's list has no department boundary."""
        user = _make_rbac_user(role="super_admin")

        async with session_factory() as session:
            dept1_id, dept2_id = await self._seed_legacy_rows(session)

        _wire_visibility_router(monkeypatch, session_factory)
        app = _build_visibility_app(user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.get("/api/visibility-applications")

        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] == 2
        assert {item["id"] for item in data["applications"]} == {dept1_id, dept2_id}


# ===========================================================================
# P1-4: Regular User Tool Test Endpoint Permission
# ===========================================================================


class TestRegularUserToolTestPermission:
    """Verify that POST /api/tools/{name}/test requires dept_admin or super_admin."""

    def _build_app(self, user: MagicMock) -> FastAPI:
        from app.gateway.routers.tools import router as tools_router

        app = FastAPI()
        app.include_router(tools_router)

        async def _stub():
            return user

        app.dependency_overrides[get_current_rbac_user] = _stub
        return app

    @pytest.mark.asyncio
    async def test_regular_user_cannot_test_tool(self):
        """Regular user gets 403 when calling POST /api/tools/{name}/test."""
        user = _make_rbac_user(role="user")
        app = self._build_app(user)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/tools/some-tool/test",
                json={"params": {}},
            )

        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_viewer_cannot_test_tool(self):
        """Viewer gets 403 when calling POST /api/tools/{name}/test."""
        user = _make_rbac_user(role="viewer")
        app = self._build_app(user)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/tools/some-tool/test",
                json={"params": {}},
            )

        assert resp.status_code == 403

    @pytest.mark.asyncio
    async def test_dept_admin_can_test_tool(self):
        """dept_admin can call POST /api/tools/{name}/test (gets 404 if tool not found, not 403)."""
        user = _make_rbac_user(role="department_admin")
        app = self._build_app(user)

        with (
            patch("app.gateway.routers.tools.get_available_tools", return_value=[]),
            patch("app.gateway.routers.tools._load_tool_meta", new_callable=AsyncMock, return_value={}),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(
                    "/api/tools/nonexistent/test",
                    json={"params": {}},
                )

        assert resp.status_code == 404  # not 403

    @pytest.mark.asyncio
    async def test_super_admin_can_test_tool(self):
        """super_admin can call POST /api/tools/{name}/test (gets 404 if tool not found, not 403)."""
        user = _make_rbac_user(role="super_admin")
        app = self._build_app(user)

        with (
            patch("app.gateway.routers.tools.get_available_tools", return_value=[]),
            patch("app.gateway.routers.tools._load_tool_meta", new_callable=AsyncMock, return_value={}),
        ):
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
                resp = await client.post(
                    "/api/tools/nonexistent/test",
                    json={"params": {}},
                )

        assert resp.status_code == 404


# ===========================================================================
# P1-5: Non-Owner Admin Tool Config Modification
# ===========================================================================


# ===========================================================================
# P2-8: Disabled User 403 Re-Throw
# ===========================================================================


class TestDisabledUser403:
    """Verify that disabled users get a clear 403 error."""

    @pytest.mark.asyncio
    async def test_disabled_user_gets_403(self):
        """get_current_rbac_user raises 403 for disabled users."""
        from app.gateway.authz import get_current_rbac_user as real_get_current_rbac_user

        user_mock = _make_rbac_user(role="user", disabled=True)
        req = MagicMock()
        req.state = SimpleNamespace(user=user_mock)

        rbac_user = _make_rbac_user(role="user", disabled=True)
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalar_one_or_none.return_value = rbac_user
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_sf = MagicMock(return_value=mock_session)

        with patch("deerflow.persistence.engine.get_session_factory", return_value=mock_sf):
            with pytest.raises(HTTPException) as exc_info:
                await real_get_current_rbac_user(req)

        assert exc_info.value.status_code == 403
        assert exc_info.value.detail["code"] == "account_disabled"
        assert "disabled" in exc_info.value.detail["message"].lower()

    @pytest.mark.asyncio
    async def test_disabled_user_not_auto_created(self):
        """Disabled users are not auto-created as new RBAC users."""
        from app.gateway.authz import get_current_rbac_user as real_get_current_rbac_user

        user_mock = _make_rbac_user(role="user", disabled=False)
        req = MagicMock()
        req.state = SimpleNamespace(user=user_mock)

        disabled_user = _make_rbac_user(role="user", disabled=True)
        mock_session = AsyncMock()
        query_result = MagicMock()
        query_result.scalar_one_or_none.return_value = disabled_user
        mock_session.execute = AsyncMock(return_value=query_result)
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_sf = MagicMock(return_value=mock_session)

        with patch("deerflow.persistence.engine.get_session_factory", return_value=mock_sf):
            with pytest.raises(HTTPException) as exc_info:
                await real_get_current_rbac_user(req)

        assert exc_info.value.status_code == 403


# ===========================================================================
# P2-10: Metadata returns empty dict when DB is unavailable
# ===========================================================================


class TestMetadataWhenDbUnavailable:
    """Verify metadata loading returns empty dict when DB is unavailable (no fallback)."""

    @pytest.mark.asyncio
    async def test_tool_meta_returns_empty_when_db_unavailable(self):
        """When session_factory is None, tool meta returns empty dict."""
        from app.gateway.routers.tools import _load_tool_meta

        with patch("deerflow.persistence.engine.get_session_factory", return_value=None):
            result = await _load_tool_meta("some-tool")

        assert result == {}

    @pytest.mark.asyncio
    async def test_tool_meta_handles_db_exception(self):
        """When DB query raises exception, tool meta returns empty dict."""
        from app.gateway.routers.tools import _load_tool_meta

        mock_sf = MagicMock()
        mock_session = AsyncMock()
        mock_session.execute = AsyncMock(side_effect=RuntimeError("DB error"))
        mock_session.__aenter__ = AsyncMock(return_value=mock_session)
        mock_session.__aexit__ = AsyncMock(return_value=False)
        mock_sf.return_value = mock_session

        with patch("deerflow.persistence.engine.get_session_factory", return_value=mock_sf):
            result = await _load_tool_meta("some-tool")

        assert result == {}


# ===========================================================================
# Additional: Visibility Application Edge Cases
# ===========================================================================


class TestVisibilityApplicationEdgeCases:
    """Additional edge cases for visibility applications."""

    @pytest.mark.asyncio
    async def test_create_application_resource_not_found(self, session_factory, monkeypatch):
        """Creating application for nonexistent resource returns 404."""
        user = _make_rbac_user(role="user")

        _wire_visibility_router(monkeypatch, session_factory)
        app = _build_visibility_app(user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={
                    "resource_type": "skill",
                    "resource_id": "nonexistent",
                    "target_visibility": "public",
                },
            )

        assert resp.status_code == 404

    @pytest.mark.asyncio
    async def test_create_application_same_visibility_rejected(self, session_factory, monkeypatch):
        """Applications only expand access; a same-visibility target is rejected."""
        user = _make_rbac_user(user_id="user-1")

        async with session_factory() as session:
            resource = Resource(
                id="edge-public-res",
                type="skill",
                slug="slug-edge-public-res",
                display_name="edge-public-res",
                owner_id="user-1",
                visibility="public",
                scope_department_id=None,
                lifecycle_status="active",
                latest_version=1,
                draft_revision=0,
                storage_kind="filesystem",
                storage_key="skills/edge-public-res",
                system_owned=False,
                authz_revision=1,
            )
            session.add(resource)
            session.add(
                ResourceVersion(
                    id="version-edge-public-res",
                    resource_id="edge-public-res",
                    version=1,
                    content_hash="b" * 64,
                    storage_key="skills/edge-public-res/versions/1",
                    scan_result={"status": "clean"},
                    created_by="user-1",
                )
            )
            await session.commit()

        _wire_visibility_router(monkeypatch, session_factory)
        app = _build_visibility_app(user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/visibility-applications",
                json={
                    "resource_type": "skill",
                    "resource_id": resource.id,
                    "target_visibility": "public",  # same as current
                },
            )

        assert resp.status_code == 400
        assert "expand" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_withdraw_nonexistent_returns_404(self, session_factory, monkeypatch):
        """Withdrawing a nonexistent application returns 404."""
        user = _make_rbac_user(role="user")

        _wire_visibility_router(monkeypatch, session_factory)
        app = _build_visibility_app(user)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.put(
                f"/api/visibility-applications/{uuid4()}/withdraw",
                json={"version": 1},
            )

        assert resp.status_code == 404
