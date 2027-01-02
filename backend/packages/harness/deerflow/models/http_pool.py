"""Process-wide shared ``httpx.AsyncClient`` connection pool for chat models.

Avoids per-call client allocation, repeated TLS handshakes, and GC-dependent
file-descriptor teardown whenever :func:`deerflow.models.factory.create_chat_model`
instantiates an OpenAI-compatible chat model.
"""

from __future__ import annotations

import asyncio
import logging
import math
import ssl
import threading
from typing import Any

import httpx

logger = logging.getLogger(__name__)

DEFAULT_MAX_CONNECTIONS: int = 200
DEFAULT_MAX_KEEPALIVE_CONNECTIONS: int = 50
DEFAULT_MODEL_HTTP_LIMITS = httpx.Limits(
    max_connections=DEFAULT_MAX_CONNECTIONS,
    max_keepalive_connections=DEFAULT_MAX_KEEPALIVE_CONNECTIONS,
)
DEFAULT_CLIENT_TIMEOUT = httpx.Timeout(600.0, connect=10.0)

_TIMEOUT_BUCKETS_SECONDS: tuple[int, ...] = (15, 30, 60, 120, 300, 600)

_PoolKey = tuple[Any, Any, Any]

_POOL_LOCK = threading.Lock()
_POOL: dict[_PoolKey, httpx.AsyncClient] = {}


def _bucket_seconds(seconds: float) -> int:
    if not math.isfinite(seconds) or seconds <= 0:
        return _TIMEOUT_BUCKETS_SECONDS[-1]
    for bucket in _TIMEOUT_BUCKETS_SECONDS:
        if seconds <= bucket:
            return bucket
    return int(math.ceil(seconds / 60.0) * 60)


def _normalize_verify(verify_ssl: bool | str | ssl.SSLContext | None) -> tuple[bool | str | ssl.SSLContext, Any]:
    if verify_ssl is None:
        return True, ("bool", True)
    if isinstance(verify_ssl, bool):
        return verify_ssl, ("bool", verify_ssl)
    if isinstance(verify_ssl, str):
        return verify_ssl, ("str", verify_ssl)
    return verify_ssl, ("ssl_context", id(verify_ssl))


def _normalize_proxy(proxy: str | httpx.URL | httpx.Proxy | None) -> tuple[str | httpx.URL | httpx.Proxy | None, Any]:
    if proxy is None:
        return None, None
    if isinstance(proxy, str):
        normalized = proxy.strip()
        if not normalized:
            return None, None
        return normalized, normalized
    if isinstance(proxy, httpx.URL):
        return proxy, str(proxy)
    if isinstance(proxy, httpx.Proxy):
        headers_key = tuple(sorted(proxy.headers.items())) if proxy.headers else ()
        return proxy, (str(proxy.url), headers_key)
    return proxy, str(proxy)


def _normalize_timeout(
    timeout: float | int | tuple[float, float] | httpx.Timeout | None,
    timeout_bucket: str | int | float | None,
) -> tuple[httpx.Timeout, Any]:
    if timeout_bucket is not None:
        if isinstance(timeout, httpx.Timeout):
            client_timeout = timeout
        elif isinstance(timeout, (int, float)) and not isinstance(timeout, bool) and math.isfinite(float(timeout)) and timeout > 0:
            client_timeout = httpx.Timeout(float(timeout), connect=min(10.0, float(timeout)))
        elif isinstance(timeout_bucket, (int, float)) and not isinstance(timeout_bucket, bool) and math.isfinite(float(timeout_bucket)) and timeout_bucket > 0:
            client_timeout = httpx.Timeout(float(timeout_bucket), connect=min(10.0, float(timeout_bucket)))
        else:
            client_timeout = DEFAULT_CLIENT_TIMEOUT
        return client_timeout, ("explicit", timeout_bucket)

    if timeout is None:
        return DEFAULT_CLIENT_TIMEOUT, "default"

    if isinstance(timeout, (int, float)) and not isinstance(timeout, bool):
        bucket = _bucket_seconds(float(timeout))
        return httpx.Timeout(float(bucket), connect=min(10.0, float(bucket))), bucket

    if isinstance(timeout, tuple) and len(timeout) == 2:
        raw_connect, raw_read = timeout
        if isinstance(raw_connect, (int, float)) and not isinstance(raw_connect, bool) and isinstance(raw_read, (int, float)) and not isinstance(raw_read, bool):
            connect_bucket = _bucket_seconds(float(raw_connect))
            read_bucket = _bucket_seconds(float(raw_read))
            return (
                httpx.Timeout(float(read_bucket), connect=float(connect_bucket)),
                ("pair", connect_bucket, read_bucket),
            )

    if isinstance(timeout, httpx.Timeout):
        connect_b = _bucket_seconds(timeout.connect) if timeout.connect is not None else None
        read_b = _bucket_seconds(timeout.read) if timeout.read is not None else None
        write_b = _bucket_seconds(timeout.write) if timeout.write is not None else None
        pool_b = _bucket_seconds(timeout.pool) if timeout.pool is not None else None
        client_timeout = httpx.Timeout(
            connect=float(connect_b) if connect_b is not None else None,
            read=float(read_b) if read_b is not None else None,
            write=float(write_b) if write_b is not None else None,
            pool=float(pool_b) if pool_b is not None else None,
        )
        return client_timeout, ("httpx", connect_b, read_b, write_b, pool_b)

    return DEFAULT_CLIENT_TIMEOUT, "default"


def get_shared_model_http_client(
    *,
    verify_ssl: bool | str | ssl.SSLContext | None = True,
    proxy: str | httpx.URL | httpx.Proxy | None = None,
    timeout: float | int | tuple[float, float] | httpx.Timeout | None = None,
    timeout_bucket: str | int | float | None = None,
) -> httpx.AsyncClient:
    """Return a process-shared ``httpx.AsyncClient`` keyed by ``(verify_ssl, proxy_key, timeout_bucket)``."""
    verify_arg, verify_key = _normalize_verify(verify_ssl)
    proxy_arg, proxy_key = _normalize_proxy(proxy)
    client_timeout, resolved_timeout_bucket = _normalize_timeout(timeout, timeout_bucket)
    key: _PoolKey = (verify_key, proxy_key, resolved_timeout_bucket)

    with _POOL_LOCK:
        client = _POOL.get(key)
        if client is not None and not client.is_closed:
            return client
        client = httpx.AsyncClient(
            verify=verify_arg,
            proxy=proxy_arg,
            timeout=client_timeout,
            limits=DEFAULT_MODEL_HTTP_LIMITS,
            follow_redirects=True,
        )
        _POOL[key] = client
        return client


async def close_shared_model_http_clients() -> None:
    """Idempotently clear the pool cache and gracefully close all cached clients."""
    with _POOL_LOCK:
        clients = list(_POOL.values())
        _POOL.clear()

    open_clients = [client for client in clients if not client.is_closed]
    if not open_clients:
        return

    results = await asyncio.gather(
        *(client.aclose() for client in open_clients),
        return_exceptions=True,
    )
    for result in results:
        if isinstance(result, asyncio.CancelledError):
            raise result
        if isinstance(result, BaseException):
            logger.warning("Failed to close shared model HTTP client: %s", result, exc_info=result)


__all__ = [
    "DEFAULT_CLIENT_TIMEOUT",
    "DEFAULT_MAX_CONNECTIONS",
    "DEFAULT_MAX_KEEPALIVE_CONNECTIONS",
    "DEFAULT_MODEL_HTTP_LIMITS",
    "close_shared_model_http_clients",
    "get_shared_model_http_client",
]
