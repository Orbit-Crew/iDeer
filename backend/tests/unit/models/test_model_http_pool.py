"""Unit tests for the shared model httpx.AsyncClient connection pool (P1-09)."""

from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from langchain.chat_models import BaseChatModel

from deerflow.config.app_config import AppConfig
from deerflow.config.model_config import ModelConfig
from deerflow.config.sandbox_config import SandboxConfig
from deerflow.models import factory as factory_module
from deerflow.models.http_pool import (
    DEFAULT_MAX_CONNECTIONS,
    DEFAULT_MAX_KEEPALIVE_CONNECTIONS,
    close_shared_model_http_clients,
    get_shared_model_http_client,
)


@pytest_asyncio.fixture(autouse=True)
async def _cleanup_shared_model_http_clients():
    await close_shared_model_http_clients()
    try:
        yield
    finally:
        await close_shared_model_http_clients()


@pytest.mark.asyncio
async def test_shared_pool_reuses_client_and_applies_default_limits():
    first = get_shared_model_http_client()
    second = get_shared_model_http_client()

    assert first is second
    assert isinstance(first, httpx.AsyncClient)
    assert first.is_closed is False
    assert DEFAULT_MAX_CONNECTIONS == 200
    assert DEFAULT_MAX_KEEPALIVE_CONNECTIONS == 50
    pool = first._transport._pool  # type: ignore[union-attr]
    assert pool._max_connections == 200
    assert pool._max_keepalive_connections == 50


@pytest.mark.asyncio
async def test_shared_pool_isolates_by_verify_proxy_and_timeout_bucket():
    base = get_shared_model_http_client(verify_ssl=True, proxy=None, timeout=60.0)
    insecure = get_shared_model_http_client(verify_ssl=False, proxy=None, timeout=60.0)
    proxied_a = get_shared_model_http_client(verify_ssl=True, proxy="http://proxy-a.invalid:8080", timeout=60.0)
    proxied_b = get_shared_model_http_client(verify_ssl=True, proxy="http://proxy-b.invalid:8080", timeout=60.0)
    short_timeout = get_shared_model_http_client(verify_ssl=True, proxy=None, timeout=15.0)
    long_timeout = get_shared_model_http_client(verify_ssl=True, proxy=None, timeout=300.0)
    same_bucket = get_shared_model_http_client(verify_ssl=True, proxy=None, timeout=55.0)

    distinct = {id(base), id(insecure), id(proxied_a), id(proxied_b), id(short_timeout), id(long_timeout)}
    assert len(distinct) == 6
    # 55.0s and 60.0s land in the same 60s timeout bucket.
    assert same_bucket is base


@pytest.mark.asyncio
async def test_close_shared_model_http_clients_is_idempotent_and_recreates_on_next_get():
    client = get_shared_model_http_client(verify_ssl=True, proxy=None, timeout=60.0)
    assert client.is_closed is False

    await close_shared_model_http_clients()
    assert client.is_closed is True

    # Idempotent second close must not raise.
    await close_shared_model_http_clients()

    recreated = get_shared_model_http_client(verify_ssl=True, proxy=None, timeout=60.0)
    assert recreated is not client
    assert recreated.is_closed is False


@pytest.mark.asyncio
async def test_manually_closed_cached_client_is_replaced_with_open_client():
    client = get_shared_model_http_client(verify_ssl=True, proxy=None, timeout=30.0)
    await client.aclose()
    assert client.is_closed is True

    replacement = get_shared_model_http_client(verify_ssl=True, proxy=None, timeout=30.0)
    assert replacement is not client
    assert replacement.is_closed is False


def _make_app_config(models: list[ModelConfig]) -> AppConfig:
    return AppConfig(
        models=models,
        sandbox=SandboxConfig(use="deerflow.sandbox.local:LocalSandboxProvider"),
    )


def _make_openai_model(name: str = "openai-model", **extra) -> ModelConfig:
    return ModelConfig(
        name=name,
        display_name=name,
        description=None,
        use="langchain_openai:ChatOpenAI",
        model=name,
        api_key="test-key",
        **extra,
    )


@pytest.mark.asyncio
async def test_create_chat_model_reuses_shared_http_async_client():
    cfg = _make_app_config([_make_openai_model("gpt-shared")])

    first = factory_module.create_chat_model(name="gpt-shared", app_config=cfg, attach_tracing=False)
    second = factory_module.create_chat_model(name="gpt-shared", app_config=cfg, attach_tracing=False)

    assert isinstance(first.http_async_client, httpx.AsyncClient)
    assert first.http_async_client is second.http_async_client
    assert first.root_async_client._client is first.http_async_client
    assert second.root_async_client._client is first.http_async_client


@pytest.mark.asyncio
async def test_create_chat_model_isolates_shared_clients_by_verify_proxy_and_timeout():
    cfg = _make_app_config(
        [
            _make_openai_model("default-net", timeout=60.0),
            _make_openai_model("insecure-net", verify_ssl=False, timeout=60.0),
            _make_openai_model("proxied-net", openai_proxy="http://proxy-a.invalid:8080", timeout=60.0),
            _make_openai_model("short-timeout-net", timeout=15.0),
            _make_openai_model("long-timeout-net", timeout=300.0),
        ]
    )

    m_default = factory_module.create_chat_model(name="default-net", app_config=cfg, attach_tracing=False)
    m_insecure = factory_module.create_chat_model(name="insecure-net", app_config=cfg, attach_tracing=False)
    m_proxied = factory_module.create_chat_model(name="proxied-net", app_config=cfg, attach_tracing=False)
    m_short = factory_module.create_chat_model(name="short-timeout-net", app_config=cfg, attach_tracing=False)
    m_long = factory_module.create_chat_model(name="long-timeout-net", app_config=cfg, attach_tracing=False)

    clients = [
        m_default.http_async_client,
        m_insecure.http_async_client,
        m_proxied.http_async_client,
        m_short.http_async_client,
        m_long.http_async_client,
    ]
    assert all(isinstance(client, httpx.AsyncClient) for client in clients)
    assert len({id(client) for client in clients}) == 5
    assert "verify_ssl" not in m_insecure.model_kwargs


@pytest.mark.asyncio
async def test_create_chat_model_preserves_explicit_http_async_client():
    cfg = _make_app_config([_make_openai_model("gpt-explicit")])
    explicit_client = httpx.AsyncClient()
    try:
        model = factory_module.create_chat_model(
            name="gpt-explicit",
            app_config=cfg,
            attach_tracing=False,
            http_async_client=explicit_client,
        )
        assert model.http_async_client is explicit_client
        assert model.root_async_client._client is explicit_client
    finally:
        await explicit_client.aclose()


@pytest.mark.asyncio
async def test_create_chat_model_skips_injection_when_model_class_lacks_http_async_client(monkeypatch):
    captured: dict = {}

    class _NoHttpClientModel(BaseChatModel):
        def __init__(self, **kwargs):
            captured.clear()
            captured.update(kwargs)
            super().__init__(**kwargs)

        @property
        def _llm_type(self) -> str:
            return "no-http-client"

        def _generate(self, *args, **kwargs):  # type: ignore[override]
            raise NotImplementedError

        def _stream(self, *args, **kwargs):  # type: ignore[override]
            raise NotImplementedError

    cfg = _make_app_config([_make_openai_model("custom-no-http")])
    monkeypatch.setattr(factory_module, "resolve_class", lambda path, base: _NoHttpClientModel)

    factory_module.create_chat_model(name="custom-no-http", app_config=cfg, attach_tracing=False)

    assert "http_async_client" not in captured


@pytest.mark.asyncio
async def test_create_chat_model_recreates_client_after_pool_shutdown():
    cfg = _make_app_config([_make_openai_model("gpt-lifecycle")])

    before = factory_module.create_chat_model(name="gpt-lifecycle", app_config=cfg, attach_tracing=False)
    before_client = before.http_async_client
    assert isinstance(before_client, httpx.AsyncClient)
    assert before_client.is_closed is False

    await close_shared_model_http_clients()
    assert before_client.is_closed is True

    after = factory_module.create_chat_model(name="gpt-lifecycle", app_config=cfg, attach_tracing=False)
    after_client = after.http_async_client
    assert isinstance(after_client, httpx.AsyncClient)
    assert after_client is not before_client
    assert after_client.is_closed is False


@pytest.mark.asyncio
async def test_gateway_lifespan_closes_shared_model_http_clients_after_runtime_drain():
    from app.gateway.app import lifespan

    app = FastAPI()
    startup_config = SimpleNamespace(
        log_level="INFO",
        memory=SimpleNamespace(
            token_counting="char",
            enabled=False,
            shutdown_flush_timeout_seconds=5.0,
        ),
    )
    shared_client = get_shared_model_http_client(verify_ssl=True, proxy=None, timeout=60.0)
    runtime_drain_observed_open = False

    @asynccontextmanager
    async def checked_runtime(_app, _config):
        nonlocal runtime_drain_observed_open
        try:
            yield
        finally:
            # In-flight runs drain while langgraph_runtime exits, so the shared
            # client must remain open until after runtime teardown finishes.
            runtime_drain_observed_open = not shared_client.is_closed

    fake_channel_service = MagicMock()
    fake_channel_service.get_status.return_value = {}

    with (
        patch("app.gateway.app.get_app_config", return_value=startup_config),
        patch("app.gateway.app.get_gateway_config", return_value=MagicMock(host="x", port=0)),
        patch("app.gateway.app.langgraph_runtime", checked_runtime),
        patch("deerflow.skills.projection.ensure_public_skill_projection"),
        patch("app.gateway.app.auth.close_oidc_service", AsyncMock()),
        patch("app.channels.service.start_channel_service", AsyncMock(return_value=fake_channel_service)),
        patch("app.channels.service.stop_channel_service", AsyncMock()),
    ):
        async with lifespan(app):
            assert shared_client.is_closed is False

    assert runtime_drain_observed_open is True
    assert shared_client.is_closed is True
