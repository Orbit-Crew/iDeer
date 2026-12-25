"""E2E tests for the memory router (backend/app/gateway/routers/memory.py).

Covers all 10 memory endpoints:
- GET /api/memory
- POST /api/memory/reload
- DELETE /api/memory
- POST /api/memory/facts
- DELETE /api/memory/facts/{fact_id}
- PATCH /api/memory/facts/{fact_id}
- GET /api/memory/export
- POST /api/memory/import
- GET /api/memory/config
- GET /api/memory/status
"""

from __future__ import annotations

from contextlib import ExitStack
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from _router_auth_helpers import make_authed_test_app
from fastapi.testclient import TestClient

from app.gateway.routers.memory import router as memory_router

pytestmark = pytest.mark.no_auto_user

# Default empty memory response dict matching MemoryResponse shape.
_EMPTY_MEMORY = {
    "version": "1.0",
    "lastUpdated": "",
    "facts": [],
}

_MEMORY_WITH_FACT = {
    "version": "1.0",
    "lastUpdated": "2026-01-01",
    "facts": [{"id": "f1", "content": "Test fact", "category": "general"}],
}

_MEMORY_WITH_UPDATED_FACT = {
    "version": "1.0",
    "lastUpdated": "2026-01-01",
    "facts": [{"id": "f1", "content": "Updated fact", "category": "general"}],
}

# Default memory config values matching MemoryConfigResponse shape.
_DEFAULT_CONFIG = {
    "enabled": True,
    "storage_path": ".ideer/memory.json",
    "debounce_seconds": 30,
    "max_facts": 100,
    "fact_confidence_threshold": 0.7,
    "injection_enabled": True,
    "max_injection_tokens": 2000,
}


def _make_config(cfg=None):
    """Build a ``MemoryConfigResponse``-compatible mock from a dict."""
    data = cfg or _DEFAULT_CONFIG
    obj = MagicMock()
    for k, v in data.items():
        setattr(obj, k, v)
    return obj


class _FakeMemoryManager:
    """Synchronous stand-in for ``deerflow.agents.memory.MemoryManager``.

    The router resolves the manager via ``get_memory_manager()`` and calls its
    methods off the event loop, so this fake only needs to return the same
    payloads / raise the same exceptions the removed module-level
    ``*_memory_data`` functions used to.  Pass a method name as a keyword:
    an exception instance is raised, any other value is returned verbatim.
    ``create_fact`` values are the ``(memory_data, fact_id)`` tuple the
    router unpacks.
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


def _make_app():
    """Build a test app with the memory router.

    The router resolves a ``MemoryManager`` via ``get_memory_manager()`` and
    reads config via ``get_memory_config()`` -- there is no store object on
    ``app.state``.  Each test patches those at their import location in the
    router module.
    """

    from app.gateway.authz import get_current_rbac_user

    app = make_authed_test_app()
    app.include_router(memory_router)

    # Mock the RBAC user for @require_role decorators
    rbac_user = MagicMock()
    rbac_user.id = "test-user-id"
    rbac_user.role = "user"
    rbac_user.department_id = None
    rbac_user.disabled = False

    async def _stub_rbac_user():
        return rbac_user

    app.dependency_overrides[get_current_rbac_user] = _stub_rbac_user
    return app


def _apply_patches(overrides=None, config_override=None):
    """Start the manager/config patches and return an ExitStack.

    Args:
        overrides: dict mapping manager method name to its return value
            (or an exception instance to raise). ``create_fact`` overrides
            may be a plain memory dict; it is wrapped as
            ``(memory_data, fact_id)`` for the router.
        config_override: dict of config fields for ``get_memory_config``.

    Returns:
        (exit_stack, objects) -- caller must close the stack when done.
    """
    overrides = overrides or {}
    cfg = config_override or _DEFAULT_CONFIG

    behaviors: dict[str, Any] = {
        "get_memory": overrides.get("get_memory", _EMPTY_MEMORY),
        "reload_memory": overrides.get("reload_memory", _EMPTY_MEMORY),
        "clear_memory": overrides.get("clear_memory", _EMPTY_MEMORY),
        "delete_fact": overrides.get("delete_fact", _EMPTY_MEMORY),
        "update_fact": overrides.get("update_fact", _EMPTY_MEMORY),
        "import_memory": overrides.get("import_memory", _EMPTY_MEMORY),
    }
    create_override = overrides.get("create_fact", _EMPTY_MEMORY)
    if isinstance(create_override, dict):
        facts = create_override.get("facts") or []
        fact_id = facts[0].get("id") if facts and isinstance(facts[0], dict) else None
        create_override = (create_override, fact_id or "fact-1")
    behaviors["create_fact"] = create_override

    manager = _FakeMemoryManager(**behaviors)
    stack = ExitStack()
    stack.enter_context(
        patch(
            "app.gateway.routers.memory.get_memory_manager",
            return_value=manager,
        )
    )
    config_mock = stack.enter_context(
        patch(
            "app.gateway.routers.memory.get_memory_config",
            return_value=overrides.get("get_memory_config", _make_config(cfg)),
        )
    )

    return stack, {"manager": manager, "get_memory_config": config_mock}


# ---------------------------------------------------------------------------
# Tests -- GET /api/memory
# ---------------------------------------------------------------------------


class TestGetMemory:
    """Tests for GET /api/memory."""

    def test_get_memory_returns_data(self):
        """Get memory returns memory data."""
        app = _make_app()
        stack, _ = _apply_patches()
        with TestClient(app) as client, stack:
            resp = client.get("/api/memory")
        assert resp.status_code == 200
        data = resp.json()
        assert data["version"] == "1.0"
        assert data["facts"] == []


# ---------------------------------------------------------------------------
# Tests -- POST /api/memory/reload
# ---------------------------------------------------------------------------


class TestReloadMemory:
    """Tests for POST /api/memory/reload."""

    def test_reload_memory_success(self):
        """Reload memory succeeds."""
        app = _make_app()
        stack, _ = _apply_patches()
        with TestClient(app) as client, stack:
            resp = client.post("/api/memory/reload")
        assert resp.status_code == 200
        data = resp.json()
        assert data["version"] == "1.0"


# ---------------------------------------------------------------------------
# Tests -- DELETE /api/memory
# ---------------------------------------------------------------------------


class TestClearMemory:
    """Tests for DELETE /api/memory."""

    def test_clear_memory_success(self):
        """Clear memory succeeds."""
        app = _make_app()
        stack, _ = _apply_patches()
        with TestClient(app) as client, stack:
            resp = client.delete("/api/memory")
        assert resp.status_code in (200, 204)
        if resp.status_code == 200:
            data = resp.json()
            assert data["facts"] == []


# ---------------------------------------------------------------------------
# Tests -- POST /api/memory/facts
# ---------------------------------------------------------------------------


class TestCreateMemoryFact:
    """Tests for POST /api/memory/facts."""

    def test_create_fact_success(self):
        """Create memory fact succeeds."""
        app = _make_app()
        stack, _ = _apply_patches(overrides={"create_fact": _MEMORY_WITH_FACT})
        with TestClient(app) as client, stack:
            resp = client.post("/api/memory/facts", json={"content": "Test fact"})
        assert resp.status_code in (200, 201)
        data = resp.json()
        assert len(data["facts"]) == 1
        fact = data["facts"][0]
        assert "id" in fact
        assert "content" in fact
        assert "category" in fact

    def test_create_fact_with_category(self):
        """Create memory fact with category succeeds."""
        app = _make_app()
        stack, _ = _apply_patches(overrides={"create_fact": _MEMORY_WITH_FACT})
        with TestClient(app) as client, stack:
            resp = client.post(
                "/api/memory/facts",
                json={"content": "Test fact", "category": "preference"},
            )
        assert resp.status_code in (200, 201)
        data = resp.json()
        assert len(data["facts"]) == 1
        fact = data["facts"][0]
        assert "id" in fact
        assert "content" in fact
        assert "category" in fact


# ---------------------------------------------------------------------------
# Tests -- DELETE /api/memory/facts/{fact_id}
# ---------------------------------------------------------------------------


class TestDeleteMemoryFact:
    """Tests for DELETE /api/memory/facts/{fact_id}."""

    def test_delete_fact_success(self):
        """Delete memory fact succeeds."""
        app = _make_app()
        stack, _ = _apply_patches()
        with TestClient(app) as client, stack:
            resp = client.delete("/api/memory/facts/fact-1")
        assert resp.status_code in (200, 204)
        if resp.status_code == 200:
            data = resp.json()
            assert "version" in data

    def test_delete_fact_not_found(self):
        """Delete memory fact returns 404 when not found."""
        app = _make_app()
        stack, _ = _apply_patches(overrides={"delete_fact": KeyError("notfound")})
        with TestClient(app) as client, stack:
            resp = client.delete("/api/memory/facts/nonexistent")
        assert resp.status_code == 404
        data = resp.json()
        assert "detail" in data


# ---------------------------------------------------------------------------
# Tests -- PATCH /api/memory/facts/{fact_id}
# ---------------------------------------------------------------------------


class TestUpdateMemoryFact:
    """Tests for PATCH /api/memory/facts/{fact_id}."""

    def test_update_fact_success(self):
        """Update memory fact succeeds."""
        app = _make_app()
        stack, _ = _apply_patches(overrides={"update_fact": _MEMORY_WITH_UPDATED_FACT})
        with TestClient(app) as client, stack:
            resp = client.patch(
                "/api/memory/facts/fact-1",
                json={"content": "Updated fact"},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert len(data["facts"]) == 1
        assert data["facts"][0]["content"] == "Updated fact"

    def test_update_fact_not_found(self):
        """Update memory fact returns 404 when not found."""
        app = _make_app()
        stack, _ = _apply_patches(overrides={"update_fact": KeyError("notfound")})
        with TestClient(app) as client, stack:
            resp = client.patch(
                "/api/memory/facts/nonexistent",
                json={"content": "Updated"},
            )
        assert resp.status_code == 404
        data = resp.json()
        assert "detail" in data


# ---------------------------------------------------------------------------
# Tests -- GET /api/memory/export
# ---------------------------------------------------------------------------


class TestExportMemory:
    """Tests for GET /api/memory/export."""

    def test_export_memory_returns_json(self):
        """Export memory returns JSON data."""
        app = _make_app()
        stack, _ = _apply_patches()
        with TestClient(app) as client, stack:
            resp = client.get("/api/memory/export")
        assert resp.status_code == 200
        data = resp.json()
        assert "version" in data
        assert "facts" in data


# ---------------------------------------------------------------------------
# Tests -- POST /api/memory/import
# ---------------------------------------------------------------------------


class TestImportMemory:
    """Tests for POST /api/memory/import."""

    def test_import_memory_success(self):
        """Import memory succeeds with valid data."""
        app = _make_app()
        stack, _ = _apply_patches()
        with TestClient(app) as client, stack:
            resp = client.post(
                "/api/memory/import",
                json={"facts": [{"id": "f1", "content": "Imported fact"}]},
            )
        assert resp.status_code == 200
        data = resp.json()
        assert data["version"] == "1.0"


# ---------------------------------------------------------------------------
# Tests -- GET /api/memory/config
# ---------------------------------------------------------------------------


class TestGetMemoryConfig:
    """Tests for GET /api/memory/config."""

    def test_get_memory_config(self):
        """Get memory config returns configuration."""
        app = _make_app()
        stack, _ = _apply_patches()
        with TestClient(app) as client, stack:
            resp = client.get("/api/memory/config")
        assert resp.status_code == 200
        data = resp.json()
        assert isinstance(data, dict)
        assert "enabled" in data


# ---------------------------------------------------------------------------
# Tests -- GET /api/memory/status
# ---------------------------------------------------------------------------


class TestGetMemoryStatus:
    """Tests for GET /api/memory/status."""

    def test_get_memory_status(self):
        """Get memory status returns config + data status."""
        app = _make_app()
        stack, _ = _apply_patches()
        with TestClient(app) as client, stack:
            resp = client.get("/api/memory/status")
        assert resp.status_code == 200
        data = resp.json()
        assert "config" in data or "data" in data
