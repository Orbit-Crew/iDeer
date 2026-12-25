"""Regression anchors: models router authorization must stay off the event loop.

``list_models`` calls ``resolve_model_authorization`` and
``provider.filter_resources``; ``get_model`` calls ``authorize_model_use``.
All read live authorization config via ``get_app_config()`` (disk stat/hash)
and invoke the synchronous ``AuthorizationProvider``, so they must run via
``asyncio.to_thread`` matching ``resolve_model_selection``.
"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from blockbuster import BlockingError
from fastapi import HTTPException, Request

from app.gateway import authz
from app.gateway.routers import models as models_router
from deerflow.authz.provider import AuthzDecision
from deerflow.config.app_config import get_app_config, reset_app_config
from deerflow.config.extensions_config import reset_extensions_config

pytestmark = pytest.mark.asyncio


def _write_configs(directory: Path) -> tuple[Path, Path]:
    config_path = directory / "config.yaml"
    extensions_path = directory / "extensions_config.json"
    config_path.write_text(
        """sandbox:
  use: deerflow.sandbox.local:LocalSandboxProvider
models:
  - name: visible-model
    model: gpt-4
    use: langchain_openai:ChatOpenAI
  - name: hidden-model
    model: gpt-4
    use: langchain_openai:ChatOpenAI
authorization:
  enabled: true
  fail_closed: true
  default_role: user
  provider:
    use: deerflow.authz.rbac:RbacAuthorizationProvider
    config:
      roles:
        user:
          models:
            allow: ["visible-model"]
""",
        encoding="utf-8",
    )
    extensions_path.write_text(json.dumps({"mcpServers": {}, "skills": {}}), encoding="utf-8")
    return config_path, extensions_path


class _ThreadRecordingProvider:
    def __init__(self) -> None:
        self.filter_threads: list[int] = []
        self.authorize_threads: list[int] = []

    def filter_resources(self, principal, resource_type, candidates):
        self.filter_threads.append(threading.get_ident())
        return [c for c in candidates if c == "visible-model"]

    def authorize(self, request):
        self.authorize_threads.append(threading.get_ident())
        return AuthzDecision(allow=request.target == "visible-model")


@pytest_asyncio.fixture
async def models_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    config_path, extensions_path = await asyncio.to_thread(_write_configs, tmp_path)
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("DEER_FLOW_EXTENSIONS_CONFIG_PATH", str(extensions_path))
    reset_app_config()
    reset_extensions_config()
    app_config = await asyncio.to_thread(get_app_config)

    user = SimpleNamespace(id="user-1", system_role="user", oauth_provider=None, oauth_id=None)
    monkeypatch.setattr(models_router, "get_optional_user_from_request", AsyncMock(return_value=user))
    monkeypatch.setattr(models_router, "_resolve_bound_owner_for_model_list", AsyncMock(return_value=None))

    provider = _ThreadRecordingProvider()
    monkeypatch.setattr(authz, "_get_cached_route_provider", lambda _cfg: provider)

    request = Request({"type": "http", "headers": [], "state": {"user": user, "auth_source": "session"}})
    try:
        yield SimpleNamespace(config=app_config, provider=provider, request=request)
    finally:
        reset_app_config()
        reset_extensions_config()


async def test_list_models_offloads_authz_resolution_and_filter(models_env) -> None:
    loop_thread = threading.get_ident()

    response = await models_router.list_models.__wrapped__(models_env.request, models_env.config)

    assert [m.name for m in response.models] == ["visible-model"]
    assert len(models_env.provider.filter_threads) == 1
    assert models_env.provider.filter_threads[0] != loop_thread


async def test_get_model_offloads_authorize_model_use(models_env) -> None:
    loop_thread = threading.get_ident()

    model = await models_router.get_model.__wrapped__(models_env.request, "visible-model", models_env.config)
    assert model.name == "visible-model"

    with pytest.raises(HTTPException) as exc_info:
        await models_router.get_model.__wrapped__(models_env.request, "hidden-model", models_env.config)
    assert exc_info.value.status_code == 403
    assert len(models_env.provider.authorize_threads) == 2
    assert all(tid != loop_thread for tid in models_env.provider.authorize_threads)


async def test_inline_config_read_trips_blocking_gate(models_env) -> None:
    with pytest.raises(BlockingError):
        get_app_config()
