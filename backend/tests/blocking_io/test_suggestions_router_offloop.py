"""Regression anchors: suggestions router must stay off the event loop.

Covers STD-H6 and STD-H7 for ``POST /api/threads/{thread_id}/suggestions``:
- Model construction runs off-loop via ``deerflow.utils.oneshot_llm.run_oneshot_llm``
  (real ``CodexChatModel`` reading credentials from disk triggers Blockbuster
  if constructed inline).
- Multiple ``<think>...</think>`` blocks are stripped via shared
  ``deerflow.utils.llm_text``.
- ``authorize_model_use`` (which calls ``get_app_config()`` to stat/hash
  ``config.yaml``) runs off the event loop.
"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
import pytest_asyncio
from blockbuster import BlockingError
from fastapi import FastAPI, Request
from langchain_core.messages import AIMessage

from app.gateway import authz
from app.gateway.deps import get_config
from app.gateway.routers import suggestions as suggestions_router
from deerflow.config.app_config import get_app_config, reset_app_config
from deerflow.config.extensions_config import reset_extensions_config
from deerflow.models import factory
from deerflow.models.openai_codex_provider import CodexChatModel
from deerflow.utils import oneshot_llm

pytestmark = pytest.mark.asyncio


def _write_configs(directory: Path, *, auth_enabled: bool = True) -> tuple[Path, Path]:
    config_path = directory / "config.yaml"
    extensions_path = directory / "extensions_config.json"
    config_path.write_text(
        f"""sandbox:
  use: deerflow.sandbox.local:LocalSandboxProvider
models:
  - name: allowed-codex
    model: fixture-model
    use: deerflow.models.openai_codex_provider:CodexChatModel
authorization:
  enabled: {"true" if auth_enabled else "false"}
  fail_closed: true
  default_role: user
  provider:
    use: deerflow.authz.rbac:RbacAuthorizationProvider
    config:
      roles:
        user:
          models:
            allow: ["allowed-codex"]
""",
        encoding="utf-8",
    )
    extensions_path.write_text(json.dumps({"mcpServers": {}, "skills": {}}), encoding="utf-8")
    return config_path, extensions_path


@pytest_asyncio.fixture
async def suggestions_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    config_path, extensions_path = await asyncio.to_thread(_write_configs, tmp_path)
    credentials = tmp_path / "auth.json"
    await asyncio.to_thread(
        credentials.write_text,
        json.dumps({"access_token": "fixture-token", "account_id": "fixture-account"}),
        encoding="utf-8",
    )
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("DEER_FLOW_EXTENSIONS_CONFIG_PATH", str(extensions_path))
    monkeypatch.setenv("CODEX_AUTH_PATH", str(credentials))
    monkeypatch.setattr(factory, "build_tracing_callbacks", lambda **kwargs: [])
    monkeypatch.setattr(oneshot_llm, "inject_langfuse_metadata", lambda *args, **kwargs: None)
    prev_route_provider_cache = dict(authz._route_provider_cache)
    prev_route_provider_config_sig = authz._route_provider_config_sig
    authz._route_provider_cache.clear()
    authz._route_provider_config_sig = None
    reset_app_config()
    reset_extensions_config()
    try:
        app_config = await asyncio.to_thread(get_app_config)

        user = SimpleNamespace(id="user-1", system_role="user", oauth_provider=None, oauth_id=None)
        monkeypatch.setattr(suggestions_router, "get_current_user_from_request", AsyncMock(return_value=user))

        app = FastAPI()

        @app.middleware("http")
        async def authenticate(request: Request, call_next):
            request.state.user = user
            request.state.auth_source = "session"
            request.state.auth = authz.AuthContext(user, ["threads:read", "runs:create"])
            return await call_next(request)

        app.state.thread_store = SimpleNamespace(check_access=AsyncMock(return_value=True))
        app.dependency_overrides[get_config] = lambda: app_config
        app.include_router(suggestions_router.router)

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://gateway.test") as client:
            yield SimpleNamespace(client=client, app_config=app_config, user=user)
    finally:
        authz._route_provider_cache.clear()
        authz._route_provider_cache.update(prev_route_provider_cache)
        authz._route_provider_config_sig = prev_route_provider_config_sig
        reset_app_config()
        reset_extensions_config()


async def test_generate_suggestions_offloads_authz_and_model_construction(suggestions_env, monkeypatch: pytest.MonkeyPatch) -> None:
    loop_thread = threading.get_ident()
    invoke_threads: list[int] = []
    response = AIMessage(
        content='<think>first</think>\n<think>second [bad]</think>\n["Follow up 1?", "Follow up 2?"]',
    )

    async def fake_ainvoke(self, messages, *, config):
        invoke_threads.append(threading.get_ident())
        return response

    monkeypatch.setattr(CodexChatModel, "ainvoke", fake_ainvoke)

    resp = await suggestions_env.client.post(
        "/api/threads/thread-1/suggestions",
        json={"messages": [{"role": "user", "content": "Tell me about AI"}], "n": 2, "model_name": "allowed-codex"},
    )

    assert resp.status_code == 200
    assert resp.json() == {"suggestions": ["Follow up 1?", "Follow up 2?"]}
    assert invoke_threads == [loop_thread]


async def test_generate_suggestions_offloads_authorize_model_use_on_deny(suggestions_env, monkeypatch: pytest.MonkeyPatch) -> None:
    auth_threads: list[int] = []
    real_authorize = authz.authorize_model_use

    def spy_authorize(*args, **kwargs):
        auth_threads.append(threading.get_ident())
        return real_authorize(*args, **kwargs)

    monkeypatch.setattr(suggestions_router, "authorize_model_use", spy_authorize)

    resp = await suggestions_env.client.post(
        "/api/threads/thread-1/suggestions",
        json={"messages": [{"role": "user", "content": "Hi"}], "n": 2, "model_name": "forbidden-model"},
    )

    assert resp.status_code == 403
    assert len(auth_threads) == 1
    assert auth_threads[0] != threading.get_ident()


async def test_inline_config_read_trips_blocking_gate(suggestions_env) -> None:
    """Meta-check: inline get_app_config() trips Blockbuster under this fixture."""
    with pytest.raises(BlockingError):
        get_app_config()


async def test_suggestions_env_restores_route_provider_cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sentinel = object()
    monkeypatch.setattr(authz, "_route_provider_cache", {"provider": sentinel})
    monkeypatch.setattr(authz, "_route_provider_config_sig", "sentinel-sig")

    gen = suggestions_env.__wrapped__(tmp_path, monkeypatch)
    env = await gen.__anext__()
    try:
        assert authz._route_provider_cache == {}
        assert authz._route_provider_config_sig is None
        resp = await env.client.post(
            "/api/threads/thread-1/suggestions",
            json={"messages": [{"role": "user", "content": "Hi"}], "n": 1, "model_name": "forbidden-model"},
        )
        assert resp.status_code == 403
        assert "provider" in authz._route_provider_cache
    finally:
        with pytest.raises(StopAsyncIteration):
            await gen.__anext__()

    assert authz._route_provider_cache == {"provider": sentinel}
    assert authz._route_provider_config_sig == "sentinel-sig"
