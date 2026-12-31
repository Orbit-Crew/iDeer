"""Regression: admin duplicate user creation must return 409, not 500.

Real SQLite (no DB mocks): ``create_auth_user_with_rbac`` converts an
``IntegrityError`` on commit into ``ValueError("User already exists")``, and
the admin router must map that to 409. Emails are stored lower-cased so a
case-variant duplicate hits the unique constraint instead of slipping past
SQLite's case-sensitive uniqueness check.
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agentplatform.rbac_models import UserRole
from app.gateway.authz import get_current_rbac_user
from app.gateway.routers.admin import router as admin_router

pytestmark = pytest.mark.no_auto_user


@pytest.fixture(autouse=True)
def _admin_db(tmp_path):
    from deerflow.persistence.engine import close_engine, init_engine

    asyncio.run(init_engine("sqlite", url=f"sqlite+aiosqlite:///{tmp_path}/admin_dup.db", sqlite_dir=str(tmp_path)))
    try:
        yield
    finally:
        asyncio.run(close_engine())


def _make_app() -> FastAPI:
    app = FastAPI()
    app.include_router(admin_router)
    admin = SimpleNamespace(id="admin-1", role=UserRole.SUPER_ADMIN, department_id=None)

    async def _stub_current_user():
        return admin

    app.dependency_overrides[get_current_rbac_user] = _stub_current_user
    return app


def _post_user(client, email: str, username: str):
    return client.post(
        "/api/admin/users",
        json={"email": email, "password": "password123", "username": username, "role": "user"},
    )


async def _stored_emails() -> list[str]:
    from deerflow.persistence.engine import get_session_factory
    from deerflow.persistence.user.model import UserRow

    sf = get_session_factory()
    async with sf() as session:
        return list((await session.execute(select(UserRow.email))).scalars().all())


async def _seed_legacy_user(email: str) -> None:
    """Insert a pre-normalization mixed-case row directly, as legacy data."""
    from deerflow.persistence.engine import get_session_factory
    from deerflow.persistence.user.model import UserRow

    sf = get_session_factory()
    async with sf() as session:
        session.add(UserRow(id=str(uuid.uuid4()), email=email, password_hash=None, system_role="user"))
        await session.commit()


def test_mixed_case_email_stored_lowercase_and_case_variant_duplicate_is_409():
    with TestClient(_make_app()) as client:
        first = _post_user(client, "Alice@Example.com", "alice")
        assert first.status_code == 201, first.text
        assert first.json()["email"] == "alice@example.com"

        assert asyncio.run(_stored_emails()) == ["alice@example.com"]

        # Only the case differs: must conflict, not create a second row or 500.
        duplicate = _post_user(client, "alice@example.com", "alice-2")
        assert duplicate.status_code == 409, duplicate.text
        assert asyncio.run(_stored_emails()) == ["alice@example.com"]


def test_lowercase_first_then_mixed_case_duplicate_is_409():
    with TestClient(_make_app()) as client:
        first = _post_user(client, "alice@example.com", "alice")
        assert first.status_code == 201, first.text
        assert first.json()["email"] == "alice@example.com"

        duplicate = _post_user(client, "Alice@Example.com", "alice-2")
        assert duplicate.status_code == 409, duplicate.text
        assert asyncio.run(_stored_emails()) == ["alice@example.com"]


def test_legacy_mixed_case_row_blocks_lowercase_duplicate():
    asyncio.run(_seed_legacy_user("Legacy@Example.com"))
    with TestClient(_make_app()) as client:
        duplicate = _post_user(client, "legacy@example.com", "legacy-2")
        assert duplicate.status_code == 409, duplicate.text
        # Still exactly the one legacy row: no second, shadowing account.
        assert asyncio.run(_stored_emails()) == ["Legacy@Example.com"]


def test_exact_duplicate_email_is_409_not_500():
    with TestClient(_make_app()) as client:
        assert _post_user(client, "bob@example.com", "bob").status_code == 201
        duplicate = _post_user(client, "bob@example.com", "bob-2")
        assert duplicate.status_code == 409, duplicate.text
        assert asyncio.run(_stored_emails()) == ["bob@example.com"]


@pytest.mark.asyncio
async def test_helper_lowercases_email_before_write():
    """Direct seam: helper normalizes before touching the DB."""
    from app.gateway.rbac_users import create_auth_user_with_rbac
    from deerflow.persistence.engine import get_session_factory

    sf = get_session_factory()
    async with sf() as session:
        user = await create_auth_user_with_rbac(
            session,
            email="  Carol@Example.COM ",
            password="password123",
            username="carol",
            role=UserRole.USER,
        )
    assert user.email == "carol@example.com"
    # Case-variant second attempt raises ValueError (router maps it to 409).
    async with sf() as session:
        with pytest.raises(ValueError):
            await create_auth_user_with_rbac(
                session,
                email="CAROL@example.com",
                password="password123",
                username="carol-2",
                role=UserRole.USER,
            )
    assert await _stored_emails() == ["carol@example.com"]
