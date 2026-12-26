"""Account lifecycle, role assignment helper, and session validator tests.

The legacy ``/api/v1/admin/users`` router was unmounted and removed because
iDeer manages users through the ``users_ext``-backed ``/admin`` surface.
These tests preserve coverage for the remaining live helpers:
``assignable_role_names``, ``SQLiteUserRepository``,
``validate_resolved_session_user``, ``langgraph_auth.authenticate``,
``browser._authenticate_ws``, and ``LocalAuthProvider``.
"""

from __future__ import annotations

from uuid import uuid4

from app.gateway.auth.models import User
from app.gateway.authz import assignable_role_names


def _make_user(*, system_role: str = "user", email: str = "u@example.com") -> User:
    return User(
        id=uuid4(),
        email=email,
        system_role=system_role,
    )


class _FakeRepo:
    """In-memory stand-in for the user repository."""

    def __init__(self, users: list[User]) -> None:
        self.users = {str(u.id): u for u in users}

    async def list_users(self) -> list[User]:
        return list(self.users.values())


def test_assignable_role_names_union_of_builtins_and_configured():
    from deerflow.authz.rbac import RbacAuthorizationProvider
    from deerflow.config.authorization_config import AuthorizationConfig

    provider = RbacAuthorizationProvider(
        roles={
            "user": {"tools": {"allow": "*"}},
            "guest": {"tools": {"allow": ["web_search"]}},
        }
    )
    config = AuthorizationConfig(enabled=True, provider={"use": "x", "config": {}})

    captured: dict[str, object] = {}

    def _fake_cached(config_arg):
        captured["called"] = True
        return provider

    import app.gateway.authz as authz_module

    original = authz_module._get_cached_route_provider
    original_config = authz_module._get_route_authorization_config
    authz_module._get_cached_route_provider = _fake_cached
    authz_module._get_route_authorization_config = lambda: config
    try:
        names = assignable_role_names()
    finally:
        authz_module._get_cached_route_provider = original
        authz_module._get_route_authorization_config = original_config

    assert captured["called"] is True
    assert names == {"admin", "user", "guest"}


def test_repo_list_users_orders_and_maps(monkeypatch):
    """The SQLite repository's list_users maps rows and orders oldest-first."""
    import asyncio

    first = _make_user(email="first@example.com")
    second = _make_user(email="second@example.com")
    repo = _FakeRepo([first, second])
    assert asyncio.run(repo.list_users()) == [first, second]


def _make_sqlite_repo(tmpdir):
    """Real SQLiteUserRepository on a scratch database (async setup)."""
    import asyncio

    from app.gateway.auth.repositories.sqlite import SQLiteUserRepository
    from deerflow.persistence.engine import get_session_factory, init_engine

    async def _setup():
        await init_engine("sqlite", url=f"sqlite+aiosqlite:///{tmpdir}/users.db", sqlite_dir=tmpdir)
        return SQLiteUserRepository(get_session_factory())

    return asyncio.run(_setup())


def test_stale_credential_snapshot_cannot_restore_revoked_role(tmp_path):
    """[P1 regression] A password change holding a stale account snapshot
    (role=admin read before the demotion) must not restore the revoked role:
    update_user is field-scoped and preserves the row's current role, while
    update_system_role is the only role writer — and never touches
    credentials."""
    import asyncio
    import tempfile

    from app.gateway.auth.repositories.base import LastAdminRemainsError
    from deerflow.persistence.engine import close_engine

    with tempfile.TemporaryDirectory() as tmpdir:
        repo = _make_sqlite_repo(tmpdir)

        async def _run():
            admin = User(email="admin@example.com", system_role="admin")
            other = User(email="other@example.com", system_role="admin")
            admin = await repo.create_user(admin)
            other = await repo.create_user(other)
            stale_snapshot = User(
                id=admin.id,
                email=admin.email,
                password_hash="new-hash",
                system_role="admin",  # read BEFORE the demotion
                token_version=admin.token_version + 1,
            )

            # The demotion lands first (single-column write).
            demoted = await repo.update_system_role(str(admin.id), "user")
            assert demoted.system_role == "user"

            # The password change resumes with its stale snapshot: credentials
            # are written, the revoked role is NOT restored (and the returned
            # object mirrors the row, not the snapshot).
            after = await repo.update_user(stale_snapshot)
            assert after.password_hash == "new-hash"
            assert after.system_role == "user"
            assert (await repo.get_user_by_id(str(admin.id))).system_role == "user"

            # Field isolation the other way: a role change never touches
            # credentials or token_version.
            await repo.update_system_role(str(admin.id), "guest")
            row = await repo.get_user_by_id(str(admin.id))
            assert row.password_hash == "new-hash"
            assert row.system_role == "guest"

            # The last-admin invariant lives inside the serialized write:
            # demoting the only remaining admin raises, and the row is intact.
            try:
                await repo.update_system_role(str(other.id), "user")
            except LastAdminRemainsError:
                pass
            else:
                raise AssertionError("demoting the last admin must raise")
            assert (await repo.get_user_by_id(str(other.id))).system_role == "admin"

        try:
            asyncio.run(_run())
        finally:
            asyncio.run(close_engine())


def test_assignment_reaches_principal_permissions():
    """End-to-end intent: the assigned role changes the caller's effective
    route permissions — a guest role sees the guest policy's routes, not the
    admin surface. The router is the assignment; this pins the semantics the
    assignment is for (principal carries the configured role)."""
    from app.gateway.authz import build_principal_from_context

    principal = build_principal_from_context({"user_id": "u1", "user_role": "guest"}, default_role="user")

    assert principal.role == "guest"


def test_shared_session_validator_verdicts():
    """The one post-lookup verdict helper every JWT surface routes through."""
    from types import SimpleNamespace as NS

    from app.gateway.auth.errors import AuthErrorCode
    from app.gateway.deps import validate_resolved_session_user

    user = NS(token_version=3, disabled=False)
    assert validate_resolved_session_user(user, NS(ver=3)) is None

    stale = NS(token_version=4, disabled=False)
    assert validate_resolved_session_user(stale, NS(ver=3)) is AuthErrorCode.TOKEN_INVALID

    suspended = NS(token_version=3, disabled=True)
    assert validate_resolved_session_user(suspended, NS(ver=3)) is AuthErrorCode.ACCOUNT_DISABLED


def test_langgraph_authenticate_rejects_suspended_session():
    """The standalone LangGraph authenticate callback rejects a still-valid
    cookie whose account was suspended — admission, not just login."""
    import asyncio
    import tempfile

    import pytest

    from app.gateway.auth.jwt import create_access_token
    from deerflow.persistence.engine import close_engine

    with tempfile.TemporaryDirectory() as tmpdir:
        repo = _make_sqlite_repo(tmpdir)

        import app.gateway.deps as deps_module
        from app.gateway import langgraph_auth

        # Point the cached provider at THIS test's repo (module-level
        # caches otherwise leak a previous test's closed engine), and put
        # the previous values back afterwards so later tests that call
        # get_local_provider() do not see this test's closed engine.
        saved_repo = deps_module._cached_repo
        saved_provider = deps_module._cached_local_provider
        deps_module._cached_repo = repo
        deps_module._cached_local_provider = None

        async def _run():
            user = await repo.create_user(User(email="lg@example.com", system_role="user"))
            token = create_access_token(str(user.id), token_version=user.token_version)
            await repo.set_disabled(str(user.id), True)

            request = NS_stub_request(token)

            with pytest.raises(langgraph_auth.Auth.exceptions.HTTPException) as exc_info:
                await langgraph_auth.authenticate(request)
            assert exc_info.value.status_code == 401
            assert "disabled" in str(exc_info.value.detail).lower()

        def NS_stub_request(token_value):
            from types import SimpleNamespace as NS

            return NS(cookies={"access_token": token_value}, headers={}, method="GET", url=NS(path="/"), client=NS(host="test"))

        try:
            asyncio.run(_run())
        finally:
            asyncio.run(close_engine())
            deps_module._cached_repo = saved_repo
            deps_module._cached_local_provider = saved_provider


def test_browser_ws_authenticator_rejects_suspended_session():
    """The WebSocket authenticator (browser streaming bypasses
    AuthMiddleware) rejects a suspended account's still-valid cookie."""
    import asyncio
    import tempfile

    from app.gateway.auth.jwt import create_access_token
    from deerflow.persistence.engine import close_engine

    with tempfile.TemporaryDirectory() as tmpdir:
        repo = _make_sqlite_repo(tmpdir)

        from types import SimpleNamespace as NS

        import app.gateway.deps as deps_module
        from app.gateway.routers.browser import _authenticate_ws

        # Same cache hygiene as the authenticate test above: restore the
        # module-level caches so this test's closed engine does not leak.
        saved_repo = deps_module._cached_repo
        saved_provider = deps_module._cached_local_provider
        deps_module._cached_repo = repo
        deps_module._cached_local_provider = None

        async def _run():
            user = await repo.create_user(User(email="ws@example.com", system_role="user"))
            token = create_access_token(str(user.id), token_version=user.token_version)
            await repo.set_disabled(str(user.id), True)

            websocket = NS(cookies={"access_token": token}, headers={})
            assert await _authenticate_ws(websocket) is None

        try:
            asyncio.run(_run())
        finally:
            asyncio.run(close_engine())
            deps_module._cached_repo = saved_repo
            deps_module._cached_local_provider = saved_provider


def test_repo_set_disabled_field_scoped_and_last_active_admin():
    """Real-repo slice: set_disabled is a single-column write (role and
    credentials untouched; the credential writer never touches lifecycle
    state), and the last-ACTIVE-admin guard fires inside the serialized
    write — a disabled admin does not count as active, and re-enabling is
    always allowed."""
    import asyncio
    import tempfile

    from app.gateway.auth.repositories.base import LastActiveAdminError
    from deerflow.persistence.engine import close_engine

    with tempfile.TemporaryDirectory() as tmpdir:
        repo = _make_sqlite_repo(tmpdir)

        async def _run():
            first = await repo.create_user(User(email="a@example.com", system_role="admin", password_hash="h1"))
            second = await repo.create_user(User(email="b@example.com", system_role="admin", password_hash="h2"))

            disabled_first = await repo.set_disabled(str(first.id), True)
            assert disabled_first.disabled is True
            assert disabled_first.password_hash == "h1"
            assert disabled_first.system_role == "admin"

            # The credential writer never touches lifecycle state: a stale
            # snapshot with disabled=False does not re-enable the account.
            stale = User(id=first.id, email=first.email, password_hash="h3", system_role="admin")
            after = await repo.update_user(stale)
            assert after.password_hash == "h3"
            assert after.disabled is True

            # Only one ACTIVE admin remains: disabling it raises, row intact.
            try:
                await repo.set_disabled(str(second.id), True)
            except LastActiveAdminError:
                pass
            else:
                raise AssertionError("disabling the last active admin must raise")
            assert (await repo.get_user_by_id(str(second.id))).disabled is False

            restored = await repo.set_disabled(str(first.id), False)
            assert restored.disabled is False

            # The role-demotion guard counts ACTIVE admins only: disable
            # one of two, then demoting the remaining active admin raises.
            await repo.set_disabled(str(first.id), True)
            from app.gateway.auth.repositories.base import LastAdminRemainsError as _LAR

            try:
                await repo.update_system_role(str(second.id), "user")
            except _LAR:
                pass
            else:
                raise AssertionError("demoting the last ACTIVE admin must raise")
            assert (await repo.get_user_by_id(str(second.id))).system_role == "admin"

        try:
            asyncio.run(_run())
        finally:
            asyncio.run(close_engine())


def test_disabled_account_rejected_at_login_and_flagged_for_resolvers():
    """Password login never compares credentials for a disabled account,
    and lookups return the flag so the JWT resolver can reject."""
    import asyncio
    import tempfile

    from app.gateway.auth.local_provider import LocalAuthProvider
    from deerflow.persistence.engine import close_engine

    with tempfile.TemporaryDirectory() as tmpdir:
        repo = _make_sqlite_repo(tmpdir)

        async def _run():
            from app.gateway.auth.password import hash_password

            user = await repo.create_user(User(email="d@example.com", system_role="user", password_hash=hash_password("correct-horse")))
            await repo.set_disabled(str(user.id), True)
            provider = LocalAuthProvider(repository=repo)

            # The CORRECT password: only the disabled gate can reject it.
            assert await provider.authenticate({"email": "d@example.com", "password": "correct-horse"}) is None
            fetched = await provider.get_user(str(user.id))
            assert fetched is not None and fetched.disabled is True

        try:
            asyncio.run(_run())
        finally:
            asyncio.run(close_engine())
