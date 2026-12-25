"""Regression tests ensuring plugin authorization passes users_ext platform_role."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from starlette.requests import Request

from app.gateway import authz
from deerflow.config.authorization_config import AuthorizationConfig


def _make_request(user_id: str, *, legacy_system_role: str = "user", cached_role: str | None = None) -> Request:
    state: dict = {
        "user": SimpleNamespace(id=user_id, system_role=legacy_system_role),
        "auth_source": "session",
    }
    if cached_role is not None:
        state["_ideer_rbac_user"] = {
            "user_id": user_id,
            "role": cached_role,
            "disabled": False,
        }
    return Request({"type": "http", "headers": [], "state": state})


def test_sync_resolve_plugin_authorization_uses_cached_platform_role(monkeypatch: pytest.MonkeyPatch) -> None:
    config = SimpleNamespace(authorization=AuthorizationConfig(enabled=True, default_role="user"))
    monkeypatch.setattr(authz, "_plugin_app_config", lambda: config)
    monkeypatch.setattr(authz, "_get_cached_plugin_provider_sync", lambda _cfg: MagicMock())

    viewer_req = _make_request("u-viewer", legacy_system_role="admin", cached_role="viewer")
    _, viewer_principal, _ = authz.resolve_plugin_authorization(viewer_req)
    assert viewer_principal is not None
    assert viewer_principal.role == "viewer"

    admin_req = _make_request("u-admin", legacy_system_role="user", cached_role="super_admin")
    _, admin_principal, _ = authz.resolve_plugin_authorization(admin_req)
    assert admin_principal is not None
    assert admin_principal.role == "super_admin"

    uncached_req = _make_request("u-uncached", legacy_system_role="admin", cached_role=None)
    _, uncached_principal, _ = authz.resolve_plugin_authorization(uncached_req)
    assert uncached_principal is not None
    # Never fall back to legacy users.system_role
    assert uncached_principal.role == "user"


@pytest.mark.asyncio
async def test_async_resolve_plugin_authorization_uses_resolved_platform_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    config = SimpleNamespace(authorization=AuthorizationConfig(enabled=True, default_role="user"))
    monkeypatch.setattr(authz, "_plugin_app_config_async", AsyncMock(return_value=config))
    monkeypatch.setattr(authz, "_aget_cached_plugin_provider", AsyncMock(return_value=MagicMock()))

    async def _fake_resolve(_request: Request, user: object) -> dict[str, object]:
        role = "viewer" if getattr(user, "id", None) == "u-viewer" else "super_admin"
        return {"user_id": getattr(user, "id", ""), "role": role, "disabled": False}

    monkeypatch.setattr(authz, "resolve_platform_identity", _fake_resolve)

    viewer_req = _make_request("u-viewer", legacy_system_role="admin")
    _, viewer_principal, _ = await authz.aresolve_plugin_authorization(viewer_req)
    assert viewer_principal is not None
    assert viewer_principal.role == "viewer"

    admin_req = _make_request("u-admin", legacy_system_role="user")
    _, admin_principal, _ = await authz.aresolve_plugin_authorization(admin_req)
    assert admin_principal is not None
    assert admin_principal.role == "super_admin"


def test_platform_role_for_request_does_not_fallback_to_legacy_role_with_request() -> None:
    req = _make_request("u-uncached", legacy_system_role="admin", cached_role=None)
    assert authz.platform_role_for_request(req, req.state.user) is None
