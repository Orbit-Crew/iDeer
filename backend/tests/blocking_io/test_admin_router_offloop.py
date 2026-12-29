"""Regression anchor: admin resource inventory must read config/tools off the loop.

``_collect_admin_resource_inventory`` calls ``get_app_config()`` (which stats
and hashes ``config.yaml`` and ``extensions_config.json`` on every call) and
``get_available_tools(app_config=config)``. Both are synchronous and must run
via ``asyncio.to_thread`` so ``GET /api/admin/stats`` and
``GET /api/admin/resources`` never block the event loop.
"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from blockbuster import BlockingError

from app.gateway.routers import admin as admin_router
from deerflow.config.app_config import get_app_config, reset_app_config
from deerflow.config.extensions_config import reset_extensions_config

pytestmark = pytest.mark.asyncio

_CONFIG_YAML = """sandbox:
  use: deerflow.sandbox.local:LocalSandboxProvider
"""


def _write_configs(directory: Path) -> tuple[Path, Path]:
    config_path = directory / "config.yaml"
    extensions_path = directory / "extensions_config.json"
    config_path.write_text(_CONFIG_YAML, encoding="utf-8")
    extensions_path.write_text(json.dumps({"mcpServers": {}, "skills": {}}), encoding="utf-8")
    return config_path, extensions_path


class _EmptyResult:
    def scalars(self):
        return self

    def all(self):
        return []


class _FakeSession:
    async def execute(self, _stmt):
        return _EmptyResult()


@pytest_asyncio.fixture
async def admin_config_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    config_path, extensions_path = await asyncio.to_thread(_write_configs, tmp_path)
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("DEER_FLOW_EXTENSIONS_CONFIG_PATH", str(extensions_path))
    reset_app_config()
    reset_extensions_config()
    await asyncio.to_thread(get_app_config)
    try:
        yield
    finally:
        reset_app_config()
        reset_extensions_config()


async def test_collect_admin_resource_inventory_offloads_config_and_tools(admin_config_env, monkeypatch: pytest.MonkeyPatch) -> None:
    tool_threads: list[int] = []

    def spy_tools(*, app_config):
        tool_threads.append(threading.get_ident())
        assert app_config is not None
        return [SimpleNamespace(name="sample-tool")]

    monkeypatch.setattr(admin_router, "get_available_tools", spy_tools)

    resources = await admin_router._collect_admin_resource_inventory(_FakeSession())

    assert [r["resource_id"] for r in resources] == ["sample-tool"]
    assert len(tool_threads) == 1
    assert tool_threads[0] != threading.get_ident()


async def test_inline_config_read_trips_blocking_gate(admin_config_env) -> None:
    with pytest.raises(BlockingError):
        get_app_config()
