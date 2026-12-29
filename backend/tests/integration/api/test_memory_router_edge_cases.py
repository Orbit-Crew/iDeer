"""Tests for memory router error paths (backend/app/gateway/routers/memory.py).

Covers previously uncovered lines:
  - Lines 194-195: OSError in clear_memory
  - Lines 220-223: ValueError and OSError in create_memory_fact_endpoint
  - Lines 245-246: OSError in delete_memory_fact_endpoint
  - Lines 277-278: OSError in update_memory_fact_endpoint
  - Lines 311-312: OSError in import_memory
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import httpx
import pytest
from _router_auth_helpers import make_authed_test_app
from fastapi import FastAPI

from app.gateway.authz import get_current_rbac_user
from app.gateway.routers.memory import router as memory_router

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_PATCH_PREFIX = "app.gateway.routers.memory"

_EMPTY_MEMORY = {
    "version": "1.0",
    "lastUpdated": "",
    "facts": [],
}


class _FakeMemoryManager:
    """Synchronous stand-in for ``deerflow.agents.memory.MemoryManager``.

    The router resolves the manager via ``get_memory_manager()`` and calls its
    methods off the event loop, so this fake only needs to return the same
    payloads / raise the same exceptions the removed module-level
    ``*_memory_data`` functions used to.  Pass a method name as a keyword:
    an exception instance is raised, any other value is returned verbatim.
    """

    supports_agent_scoped_management = False

    def __init__(self, **behaviors: Any):
        self._behaviors = behaviors

    def _resolve(self, name: str, default: Any) -> Any:
        if name not in self._behaviors:
            return default
        value = self._behaviors[name]
        if isinstance(value, BaseException):
            raise value
        return value

    def get_memory(self, *, user_id: str | None = None, agent_name: str | None = None) -> dict:
        return self._resolve("get_memory", _EMPTY_MEMORY)

    def reload_memory(self, *, user_id: str | None = None, agent_name: str | None = None) -> dict:
        return self._resolve("reload_memory", _EMPTY_MEMORY)

    def clear_memory(self, *, user_id: str | None = None, agent_name: str | None = None) -> dict:
        return self._resolve("clear_memory", _EMPTY_MEMORY)

    def create_fact(
        self,
        content: str,
        category: str = "context",
        confidence: float = 0.5,
        *,
        agent_name: str | None = None,
        user_id: str | None = None,
    ) -> tuple[dict, str | None]:
        return self._resolve("create_fact", (_EMPTY_MEMORY, "fact-1"))

    def delete_fact(self, fact_id: str, *, agent_name: str | None = None, user_id: str | None = None) -> dict:
        return self._resolve("delete_fact", _EMPTY_MEMORY)

    def update_fact(
        self,
        fact_id: str,
        content: str | None = None,
        category: str | None = None,
        confidence: float | None = None,
        *,
        agent_name: str | None = None,
        user_id: str | None = None,
    ) -> dict:
        return self._resolve("update_fact", _EMPTY_MEMORY)

    def import_memory(
        self,
        memory_data: dict,
        *,
        user_id: str | None = None,
        agent_name: str | None = None,
    ) -> dict:
        return self._resolve("import_memory", _EMPTY_MEMORY)


def _patch_manager(**behaviors: Any):
    """Patch ``get_memory_manager`` to return a fake with the given behaviors."""
    return patch(
        f"{_PATCH_PREFIX}.get_memory_manager",
        return_value=_FakeMemoryManager(**behaviors),
    )


def _make_rbac_user(user_id: str = "user-1"):
    from unittest.mock import MagicMock

    user = MagicMock()
    user.id = user_id
    user.role = "user"
    user.department_id = None
    user.disabled = False
    return user


def _build_app() -> FastAPI:
    """Build a test FastAPI app with stub auth and the memory router."""
    app = make_authed_test_app()
    app.include_router(memory_router)

    async def _stub_current():
        return _make_rbac_user()

    app.dependency_overrides[get_current_rbac_user] = _stub_current
    return app


@pytest.fixture()
def app():
    return _build_app()


# ---------------------------------------------------------------------------
# Tests — clear_memory OSError (lines 194-195)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_clear_memory_oserror(app: FastAPI):
    """Lines 194-195: DELETE /memory raises 500 when manager.clear_memory raises OSError."""
    with _patch_manager(clear_memory=OSError("disk full")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.delete("/api/memory")

    assert resp.status_code == 500
    assert resp.json()["detail"] == "Failed to clear memory data."


# ---------------------------------------------------------------------------
# Tests — create_memory_fact ValueError + OSError (lines 220-223)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_fact_value_error_confidence(app: FastAPI):
    """Lines 220-221: POST /memory/facts returns 400 when manager raises ValueError('confidence')."""
    with _patch_manager(create_fact=ValueError("confidence")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/memory/facts",
                json={"content": "test fact", "category": "context", "confidence": 0.5},
            )

    assert resp.status_code == 400
    assert resp.json()["detail"] == "Invalid confidence value; must be between 0 and 1."


@pytest.mark.asyncio
async def test_create_fact_value_error_empty(app: FastAPI):
    """Lines 220-221: POST /memory/facts returns 400 when manager raises ValueError with other message."""
    with _patch_manager(create_fact=ValueError("content")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/memory/facts",
                json={"content": "test fact", "category": "context", "confidence": 0.5},
            )

    assert resp.status_code == 400
    assert resp.json()["detail"] == "Memory fact content cannot be empty."


@pytest.mark.asyncio
async def test_create_fact_oserror(app: FastAPI):
    """Lines 222-223: POST /memory/facts returns 500 when manager raises OSError."""
    with _patch_manager(create_fact=OSError("write failed")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/memory/facts",
                json={"content": "test fact", "category": "context", "confidence": 0.5},
            )

    assert resp.status_code == 500
    assert resp.json()["detail"] == "Failed to create memory fact."


# ---------------------------------------------------------------------------
# Tests — delete_memory_fact_endpoint OSError (lines 245-246)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delete_fact_oserror(app: FastAPI):
    """Lines 245-246: DELETE /memory/facts/{id} returns 500 when manager.delete_fact raises OSError."""
    with _patch_manager(delete_fact=OSError("io error")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.delete("/api/memory/facts/fact-123")

    assert resp.status_code == 500
    assert resp.json()["detail"] == "Failed to delete memory fact."


# ---------------------------------------------------------------------------
# Tests — update_memory_fact_endpoint ValueError + OSError (lines 273-278)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_update_fact_oserror(app: FastAPI):
    """Lines 277-278: PATCH /memory/facts/{id} returns 500 when manager.update_fact raises OSError."""
    with _patch_manager(update_fact=OSError("disk error")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.patch(
                "/api/memory/facts/fact-456",
                json={"content": "updated"},
            )

    assert resp.status_code == 500
    assert resp.json()["detail"] == "Failed to update memory fact."


@pytest.mark.asyncio
async def test_update_fact_value_error_confidence(app: FastAPI):
    """Lines 273-274: PATCH /memory/facts/{id} returns 400 when manager raises ValueError('confidence')."""
    with _patch_manager(update_fact=ValueError("confidence")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.patch(
                "/api/memory/facts/fact-456",
                json={"content": "updated", "confidence": 0.8},
            )

    assert resp.status_code == 400
    assert resp.json()["detail"] == "Invalid confidence value; must be between 0 and 1."


@pytest.mark.asyncio
async def test_update_fact_value_error_empty(app: FastAPI):
    """Lines 273-274: PATCH /memory/facts/{id} returns 400 when manager raises ValueError with other message."""
    with _patch_manager(update_fact=ValueError("content")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.patch(
                "/api/memory/facts/fact-456",
                json={"content": "updated"},
            )

    assert resp.status_code == 400
    assert resp.json()["detail"] == "Memory fact content cannot be empty."


@pytest.mark.asyncio
async def test_read_unsupported_backend_returns_501(app: FastAPI):
    with _patch_manager(get_memory=NotImplementedError("read")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/memory")

    assert resp.status_code == 501
    assert "not supported" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_corrupt_memory_returns_stable_500(app: FastAPI):
    from deerflow.agents.memory import MemoryCorruptionError

    with _patch_manager(get_memory=MemoryCorruptionError("private parser detail")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get("/api/memory")

    assert resp.status_code == 500
    assert resp.json()["detail"] == "Stored memory data is corrupted."


@pytest.mark.asyncio
async def test_update_fact_key_error_not_found(app: FastAPI):
    """Lines 275-276: PATCH /memory/facts/{id} returns 404 when manager raises KeyError."""
    with _patch_manager(update_fact=KeyError("missing-fact")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.patch(
                "/api/memory/facts/missing-fact",
                json={"content": "updated"},
            )

    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# Tests — import_memory OSError (lines 311-312)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_import_memory_oserror(app: FastAPI):
    """Lines 311-312: POST /memory/import returns 500 when manager.import_memory raises OSError."""
    with _patch_manager(import_memory=OSError("write protected")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(
                "/api/memory/import",
                json={"version": "1.0", "lastUpdated": "", "facts": []},
            )

    assert resp.status_code == 500
    assert resp.json()["detail"] == "Failed to import memory data."


# ---------------------------------------------------------------------------
# Tests — delete_memory_fact KeyError (lines 243-244)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delete_fact_key_error_not_found(app: FastAPI):
    """Lines 243-244: DELETE /memory/facts/{id} returns 404 when manager raises KeyError."""
    with _patch_manager(delete_fact=KeyError("gone-fact")):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.delete("/api/memory/facts/gone-fact")

    assert resp.status_code == 404
    assert "gone-fact" in resp.json()["detail"]
    assert "not found" in resp.json()["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method", "path", "json_body"),
    [
        ("POST", "/api/memory/reload", None),
        ("DELETE", "/api/memory", None),
        ("POST", "/api/memory/facts", {"content": "injected"}),
        ("DELETE", "/api/memory/facts/f1", None),
        ("PATCH", "/api/memory/facts/f1", {"content": "tampered"}),
        ("POST", "/api/memory/import", {"version": "1.0", "lastUpdated": "", "facts": []}),
    ],
)
async def test_viewer_denied_memory_write_and_reload_even_when_authz_disabled(
    method: str,
    path: str,
    json_body: dict[str, Any] | None,
):
    """SPEC-H3: viewer must get 403 on all 6 memory write/reload routes even when authorization.enabled=False."""
    from uuid import uuid4

    from app.gateway.auth.models import User
    from app.gateway.authz import _ALL_PERMISSIONS, AuthContext

    app = FastAPI()

    @app.middleware("http")
    async def _all_perms_default(request, call_next):
        # Simulate default authorization.enabled=False where AuthMiddleware grants all permissions.
        user = User(id=uuid4(), email="viewer@example.com", password_hash="x", system_role="user")
        request.state.user = user
        request.state.auth = AuthContext(user=user, permissions=list(_ALL_PERMISSIONS))
        return await call_next(request)

    app.include_router(memory_router)
    viewer = _make_rbac_user("viewer-1")
    viewer.role = "viewer"

    async def _stub_viewer():
        return viewer

    app.dependency_overrides[get_current_rbac_user] = _stub_viewer

    with _patch_manager():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.request(method, path, json=json_body)

    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_reload_memory_requires_memory_write_permission():
    """SPEC-H3: POST /api/memory/reload must require memory:write, not memory:read."""
    from uuid import uuid4

    from app.gateway.auth.models import User
    from app.gateway.authz import AuthContext

    app = FastAPI()

    @app.middleware("http")
    async def _read_only_auth(request, call_next):
        user = User(id=uuid4(), email="user@example.com", password_hash="x", system_role="user")
        request.state.user = user
        request.state.auth = AuthContext(user=user, permissions=["memory:read"])
        return await call_next(request)

    app.include_router(memory_router)
    rbac_user = _make_rbac_user("user-1")

    async def _stub_user():
        return rbac_user

    app.dependency_overrides[get_current_rbac_user] = _stub_user

    with _patch_manager():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post("/api/memory/reload")

    assert resp.status_code == 403
