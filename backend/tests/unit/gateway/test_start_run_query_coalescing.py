"""P1-11: start_run reads ``threads_meta`` once and authz decisions are request-scoped."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.gateway import services
from deerflow.authz.provider import AuthzDecision, AuthzRequest, Principal
from deerflow.authz.skill_filter import RequestScopedAuthzCache


def _record() -> dict:
    return {
        "thread_id": "t-1",
        "user_id": "u-1",
        "assistant_id": "bound-agent",
        "project_id": "p-1",
        "metadata": {"project_id": "p-1", "active_code_package_id": "cp-1"},
    }


def _store(record: dict | None) -> MagicMock:
    store = MagicMock()
    store.get = AsyncMock(return_value=record)
    store.create = AsyncMock(return_value=record)
    store.update_metadata = AsyncMock()
    return store


def test_validate_scope_thread_binding_uses_prefetched_record_without_query():
    store = _store(None)
    run_ctx = SimpleNamespace(thread_store=store)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(services._validate_scope_thread_binding(run_ctx, thread_id="t-1", assistant_id="other", thread_record=_record()))

    assert exc.value.status_code == 409
    store.get.assert_not_called()


def test_validate_scope_thread_binding_prefetched_missing_thread_skips_query():
    store = _store(_record())
    run_ctx = SimpleNamespace(thread_store=store)

    asyncio.run(services._validate_scope_thread_binding(run_ctx, thread_id="t-1", assistant_id="other", thread_record=None))

    store.get.assert_not_called()


def test_validate_scope_thread_binding_without_prefetch_still_queries():
    store = _store(_record())
    run_ctx = SimpleNamespace(thread_store=store)

    with pytest.raises(HTTPException):
        asyncio.run(services._validate_scope_thread_binding(run_ctx, thread_id="t-1", assistant_id="other"))

    store.get.assert_awaited_once_with("t-1")


def test_ensure_thread_metadata_prefetched_record_skips_get_and_keeps_fields():
    record = _record()
    store = _store(None)
    run_ctx = SimpleNamespace(thread_store=store)
    run_record = SimpleNamespace(thread_id="t-1", assistant_id="a", metadata={"code_package_id": "cp-2"}, kwargs={})

    result = asyncio.run(services._ensure_thread_metadata(run_ctx, run_record, owner_user_id="u-1", thread_record=record))

    store.get.assert_not_called()
    store.create.assert_not_called()
    store.update_metadata.assert_awaited_once()
    assert result["user_id"] == "u-1"
    assert result["project_id"] == "p-1"
    assert result["metadata"]["project_id"] == "p-1"
    assert result is not record  # callers never alias the admission snapshot


def test_ensure_thread_metadata_without_prefetch_queries_as_before():
    store = _store(_record())
    run_ctx = SimpleNamespace(thread_store=store)
    run_record = SimpleNamespace(thread_id="t-1", assistant_id="a", metadata={}, kwargs={})

    asyncio.run(services._ensure_thread_metadata(run_ctx, run_record, owner_user_id="u-1"))

    store.get.assert_awaited_once_with("t-1")


def test_prefetched_thread_store_serves_one_get_then_delegates_rest():
    record = _record()
    inner = _store(None)
    inner.check_access = AsyncMock(return_value=True)
    proxy = services._PrefetchedThreadStore(inner, "t-1", record)

    got = asyncio.run(proxy.get("t-1"))
    assert got == record and got is not record
    assert got["metadata"]["project_id"] == "p-1"
    inner.get.assert_not_called()

    # Scoped reads, other threads, and other methods always hit the real store.
    asyncio.run(proxy.get("t-1", user_id="u-9"))
    asyncio.run(proxy.get("t-2"))
    assert asyncio.run(proxy.check_access("t-1", "u-1")) is True
    assert inner.get.await_count == 2


def test_prefetched_thread_store_missing_record_always_delegates():
    inner = _store(None)
    proxy = services._PrefetchedThreadStore(inner, "t-1", None)

    asyncio.run(proxy.get("t-1"))

    inner.get.assert_awaited_once_with("t-1")


class _CountingProvider:
    name = "counting"

    def __init__(self) -> None:
        self.calls: list[AuthzRequest] = []

    def authorize(self, request: AuthzRequest) -> AuthzDecision:
        raise AssertionError("sync path not used")

    async def aauthorize(self, request: AuthzRequest) -> AuthzDecision:
        self.calls.append(request)
        return AuthzDecision(allow=request.principal.user_id == "alice")

    def filter_resources(self, principal, resource_type, candidates):  # pragma: no cover - protocol
        return candidates


def _req(user_id: str, target: str = "s1", action: str = "activate", resource: str = "skill") -> AuthzRequest:
    return AuthzRequest(principal=Principal(user_id=user_id, role="member"), resource=resource, action=action, target=target)


def test_request_scoped_authz_cache_dedupes_same_tuple():
    provider = _CountingProvider()
    cache = RequestScopedAuthzCache(provider)

    async def run():
        return [await cache.aauthorize(_req("alice")) for _ in range(3)]

    decisions = asyncio.run(run())

    assert [d.allow for d in decisions] == [True, True, True]
    assert len(provider.calls) == 1


def test_request_scoped_authz_cache_keys_on_principal_resource_action_target():
    provider = _CountingProvider()
    cache = RequestScopedAuthzCache(provider)

    async def run():
        a = await cache.aauthorize(_req("alice"))
        b = await cache.aauthorize(_req("bob"))
        await cache.aauthorize(_req("alice", target="s2"))
        await cache.aauthorize(_req("alice", action="list"))
        await cache.aauthorize(_req("alice", resource="dataset"))
        return a, b

    a, b = asyncio.run(run())

    assert a.allow is True and b.allow is False  # never shared across principals
    assert len(provider.calls) == 5


def test_request_scoped_authz_cache_is_per_instance_never_cross_request():
    provider = _CountingProvider()

    async def run():
        await RequestScopedAuthzCache(provider).aauthorize(_req("alice"))
        await RequestScopedAuthzCache(provider).aauthorize(_req("alice"))

    asyncio.run(run())

    assert len(provider.calls) == 2


def test_request_scoped_authz_cache_skips_requests_with_context_and_errors():
    class Flaky(_CountingProvider):
        async def aauthorize(self, request):
            self.calls.append(request)
            if len(self.calls) == 1:
                raise RuntimeError("boom")
            return AuthzDecision(allow=True)

    provider = Flaky()
    cache = RequestScopedAuthzCache(provider)

    async def run():
        with pytest.raises(RuntimeError):
            await cache.aauthorize(_req("alice"))
        await cache.aauthorize(_req("alice"))  # error was not cached
        await cache.aauthorize(_req("alice"))  # now cached
        ctx_req = _req("alice")
        ctx_req.context["thread_id"] = "t-1"
        await cache.aauthorize(ctx_req)
        await cache.aauthorize(ctx_req)  # context-bearing requests are never cached

    asyncio.run(run())

    assert len(provider.calls) == 4
    assert cache.name == "counting"  # other provider attributes delegate
