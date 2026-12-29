"""Regression anchor: browser route config reads must run off the event loop.

``navigate_browser`` and ``browser_stream`` call ``_browser_tools_enabled()``,
which calls ``get_app_config()`` (stat + SHA-256 + YAML reload on disk), and
``browser_stream`` reads ``get_app_config().get_tool_config("browser_navigate")``.
Because ``_browser_tools_enabled()`` wraps its check in ``suppress(Exception)``
(which would swallow Blockbuster's ``BlockingError``), each test also wraps
the real ``get_app_config`` function to record the calling thread ID without
skipping the real disk read.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from blockbuster import BlockingError
from fastapi import FastAPI

import app.gateway.authz as authz
import deerflow.config as deerflow_config
from app.gateway.auth_middleware import AuthMiddleware
from app.gateway.routers import browser
from deerflow.config.app_config import reset_app_config
from deerflow.config.extensions_config import reset_extensions_config

pytestmark = pytest.mark.asyncio

_SANDBOX = "sandbox:\n  use: deerflow.sandbox.local:LocalSandboxProvider\n"
_DISABLED_BROWSER = _SANDBOX + "authorization:\n  enabled: false\n"
_ENABLED_BROWSER = (
    _SANDBOX
    + """authorization:
  enabled: false
tools:
  - name: browser_navigate
    group: browser
    use: deerflow.community.browser_automation.tools:browser_navigate_tool
"""
)


@pytest.fixture
def write_configs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    config_path = tmp_path / "config.yaml"
    extensions_path = tmp_path / "extensions_config.json"
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("DEER_FLOW_EXTENSIONS_CONFIG_PATH", str(extensions_path))
    monkeypatch.setattr(authz, "_route_provider_cache", {})
    monkeypatch.setattr(authz, "_route_provider_config_sig", None)

    def write(config_yaml: str) -> None:
        config_path.write_text(config_yaml, encoding="utf-8")
        extensions_path.write_text(json.dumps({"mcpServers": {}, "skills": {}}), encoding="utf-8")

    reset_app_config()
    reset_extensions_config()
    yield write
    reset_app_config()
    reset_extensions_config()


@pytest.fixture
def record_config_threads(monkeypatch: pytest.MonkeyPatch):
    """Wrap the real ``get_app_config`` so every invocation's thread is observed."""
    real_get_app_config = deerflow_config.get_app_config
    seen_threads: list[int] = []

    def traced():
        seen_threads.append(threading.get_ident())
        return real_get_app_config()

    monkeypatch.setattr(deerflow_config, "get_app_config", traced)
    return seen_threads


def _make_app(owner_id: str) -> FastAPI:
    app = FastAPI()
    app.add_middleware(AuthMiddleware)
    app.include_router(browser.router)
    app.state.thread_store = SimpleNamespace(
        get=AsyncMock(return_value={"thread_id": "thread-1", "user_id": owner_id}),
        check_access=AsyncMock(return_value=True),
    )
    return app


def _make_ws(owner_id: str) -> MagicMock:
    ws = MagicMock()
    ws.headers = {}
    ws.query_params = {}
    ws.state = SimpleNamespace(auth_source="auth_disabled")
    ws.accept = AsyncMock()
    ws.close = AsyncMock()
    ws.app.state.thread_store = SimpleNamespace(
        get=AsyncMock(return_value={"thread_id": "thread-1", "user_id": owner_id}),
    )
    return ws


async def test_navigate_browser_checks_browser_tools_enabled_off_the_loop(write_configs, record_config_threads, monkeypatch: pytest.MonkeyPatch) -> None:
    await asyncio.to_thread(write_configs, _DISABLED_BROWSER)
    monkeypatch.setenv("DEER_FLOW_AUTH_DISABLED", "1")
    from app.gateway.auth_disabled import AUTH_DISABLED_USER_ID

    loop_thread = threading.get_ident()
    transport = httpx.ASGITransport(app=_make_app(AUTH_DISABLED_USER_ID))
    async with httpx.AsyncClient(transport=transport, base_url="http://gateway.test") as client:
        response = await client.post(
            "/api/threads/thread-1/browser/navigate",
            json={"url": "https://example.invalid"},
        )

    assert response.status_code == 404
    assert response.json()["detail"] == "Browser automation is not enabled"
    assert record_config_threads and all(tid != loop_thread for tid in record_config_threads)


async def test_browser_stream_checks_browser_tools_enabled_off_the_loop(write_configs, record_config_threads, monkeypatch: pytest.MonkeyPatch) -> None:
    await asyncio.to_thread(write_configs, _DISABLED_BROWSER)
    loop_thread = threading.get_ident()

    user = SimpleNamespace(id="browser-owner", system_role="user", oauth_provider=None, oauth_id=None)
    monkeypatch.setattr(browser, "_authenticate_ws", AsyncMock(return_value=user))
    monkeypatch.setattr(
        "app.gateway.authz.resolve_platform_identity",
        AsyncMock(return_value={"user_id": user.id, "department_id": None, "role": "user"}),
    )

    ws = _make_ws(user.id)
    await browser.browser_stream(ws, "thread-1")

    ws.close.assert_awaited_once_with(code=4404)
    assert record_config_threads and all(tid != loop_thread for tid in record_config_threads)


async def test_browser_stream_reads_tool_config_off_the_loop(write_configs, record_config_threads, monkeypatch: pytest.MonkeyPatch) -> None:
    await asyncio.to_thread(write_configs, _ENABLED_BROWSER)
    loop_thread = threading.get_ident()

    user = SimpleNamespace(id="browser-owner", system_role="user", oauth_provider=None, oauth_id=None)
    monkeypatch.setattr(browser, "_authenticate_ws", AsyncMock(return_value=user))
    monkeypatch.setattr(
        "app.gateway.authz.resolve_platform_identity",
        AsyncMock(return_value={"user_id": user.id, "department_id": None, "role": "user"}),
    )
    real_find_spec = importlib.util.find_spec

    def fake_find_spec(name: str, package: str | None = None):
        if name in {"playwright", "playwright.async_api"}:
            return object()
        return real_find_spec(name, package)

    monkeypatch.setattr(importlib.util, "find_spec", fake_find_spec)
    acquire = MagicMock(side_effect=RuntimeError("stop after tool config read"))
    monkeypatch.setattr(
        "deerflow.community.browser_automation.get_browser_session_manager",
        lambda: SimpleNamespace(acquire_session=acquire),
    )

    ws = _make_ws(user.id)
    await browser.browser_stream(ws, "thread-1")

    acquire.assert_called_once()
    ws.close.assert_awaited_once_with(code=4501)
    assert len(record_config_threads) >= 2
    assert all(tid != loop_thread for tid in record_config_threads)


async def test_blocking_probe_inline_get_app_config_trips_the_gate(write_configs) -> None:
    """Meta-check: reading config.yaml inline on the loop must trip Blockbuster."""
    await asyncio.to_thread(write_configs, _DISABLED_BROWSER)
    await asyncio.to_thread(deerflow_config.get_app_config)

    with pytest.raises(BlockingError):
        deerflow_config.get_app_config()
