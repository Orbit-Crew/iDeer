"""Regression anchors: memory router handlers must not block the event loop.

``get_memory_config()`` is not a pure accessor: when an app config is already
loaded it re-enters ``get_app_config()``, which stats and SHA-256-hashes
``config.yaml`` and ``extensions_config.json`` on every call. Calling it
inline from an async handler stalls the Gateway loop, so
``get_memory_config_endpoint`` and ``get_memory_status`` offload it via
``asyncio.to_thread``. The other handlers already offload
``get_memory_manager`` / manager methods; these anchors pin that too.

Teeth: the config endpoints run against a real temp ``config.yaml`` loaded
off-loop first so ``_app_config`` is set and the per-call revalidation
really happens. Stubbing ``get_memory_config`` to return a constant would
hide the file I/O and let an inline call pass. Note ``get_memory_config``
swallows ``Exception`` from ``get_app_config()`` and falls back to the
cached singleton, so a ``BlockingError`` from an inline call does not
propagate -- it surfaces as *stale* values. Each config test therefore
rewrites the real file with different values after the initial load and
asserts the handler returns the fresh ones: unfixed (inline) returns the
stale cache and fails, fixed (``to_thread``) re-reads and passes. The fake
manager likewise performs real file reads/writes, so an inline manager
call trips ``BlockingError`` outright.

Handlers are driven through ``__wrapped__`` (walking every decorator layer)
past the authz/role decorators, as in production past authentication.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio

from app.gateway.routers import memory as memory_router
from deerflow.config.app_config import get_app_config, reset_app_config
from deerflow.config.extensions_config import reset_extensions_config
from deerflow.config.memory_config import MemoryConfig, get_memory_config, set_memory_config

pytestmark = pytest.mark.asyncio

# Distinctive values only the file on disk produces: an anchor cannot pass
# because the handler stopped reading the real config.
_CONFIG_YAML = """sandbox:
  use: deerflow.sandbox.local:LocalSandboxProvider
memory:
  mode: tool
  injection_enabled: false
  shutdown_flush_timeout_seconds: 45
  manager_class: deermem
  backend_config:
    storage_path: /tmp/memory-router-offloop
    max_facts: 42
    max_injection_tokens: 1200
"""

# Second revision written after the initial load. A handler that only ever
# sees the cached singleton returns the first revision's values.
_CONFIG_YAML_REVISED = """sandbox:
  use: deerflow.sandbox.local:LocalSandboxProvider
memory:
  mode: middleware
  injection_enabled: true
  shutdown_flush_timeout_seconds: 60
  manager_class: deermem
  backend_config:
    storage_path: /tmp/memory-router-offloop
    max_facts: 99
    max_injection_tokens: 777
"""


def _write_configs(directory: Path) -> tuple[Path, Path]:
    config_path = directory / "config.yaml"
    extensions_path = directory / "extensions_config.json"
    config_path.write_text(_CONFIG_YAML, encoding="utf-8")
    extensions_path.write_text(json.dumps({"mcpServers": {}, "skills": {}}), encoding="utf-8")
    return config_path, extensions_path


def _rewrite_config(config_path: Path) -> None:
    config_path.write_text(_CONFIG_YAML_REVISED, encoding="utf-8")


def _empty_memory() -> dict[str, Any]:
    return {"version": "1.0", "lastUpdated": "2024-01-15T10:30:00Z", "user": {}, "history": {}, "facts": []}


def _seed_memory_file(path: Path) -> None:
    doc = _empty_memory()
    doc["facts"] = [
        {
            "id": "fact-seeded",
            "content": "User prefers concise responses",
            "category": "preference",
            "confidence": 0.9,
            "createdAt": "2024-01-15T10:30:00Z",
            "source": "seed",
        }
    ]
    path.write_text(json.dumps(doc), encoding="utf-8")


class _FileBackedMemoryManager:
    """Minimal manager double whose reads/writes hit a real file on disk."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def _read(self) -> dict[str, Any]:
        if not self._path.exists():
            return _empty_memory()
        return json.loads(self._path.read_text(encoding="utf-8"))

    def get_memory(self, *, user_id: str | None = None, agent_name: str | None = None) -> dict[str, Any]:
        return self._read()

    def reload_memory(self, *, user_id: str | None = None, agent_name: str | None = None) -> dict[str, Any]:
        return self._read()

    def create_fact(
        self,
        content: str,
        category: str = "context",
        confidence: float = 0.5,
        *,
        agent_name: str | None = None,
        user_id: str | None = None,
    ) -> tuple[dict[str, Any], str]:
        doc = self._read()
        fact_id = f"fact-{len(doc['facts']) + 1}"
        doc["facts"].append(
            {
                "id": fact_id,
                "content": content,
                "category": category,
                "confidence": confidence,
                "createdAt": "2024-01-15T10:30:00Z",
                "source": "manual",
            }
        )
        self._path.write_text(json.dumps(doc), encoding="utf-8")
        return doc, fact_id


def _unwrap(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Walk every ``__wrapped__`` layer to the original handler."""
    while hasattr(fn, "__wrapped__"):
        fn = fn.__wrapped__  # type: ignore[attr-defined]
    return fn


@pytest_asyncio.fixture
async def memory_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    config_path, extensions_path = await asyncio.to_thread(_write_configs, tmp_path)
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("DEER_FLOW_EXTENSIONS_CONFIG_PATH", str(extensions_path))
    reset_app_config()
    reset_extensions_config()
    # Load once off the loop: _app_config is now set, so every later
    # get_memory_config() revalidates the files on the spot -- the exact
    # cost the handlers must keep off the loop.
    await asyncio.to_thread(get_app_config)

    fake_manager = _FileBackedMemoryManager(tmp_path / "fake-memory.json")
    monkeypatch.setattr(memory_router, "get_memory_manager", lambda: fake_manager)
    try:
        yield SimpleNamespace(manager=fake_manager, config_path=config_path, extensions_path=extensions_path)
    finally:
        reset_app_config()
        reset_extensions_config()
        set_memory_config(MemoryConfig())


async def test_get_memory_reads_off_the_loop(memory_env) -> None:
    await asyncio.to_thread(_seed_memory_file, memory_env.manager._path)

    response = await _unwrap(memory_router.get_memory)(SimpleNamespace())

    assert [fact.id for fact in response.facts] == ["fact-seeded"]
    assert response.facts[0].content == "User prefers concise responses"


async def test_get_memory_config_endpoint_reads_config_off_the_loop(memory_env) -> None:
    # Edit the real file after the initial load: only a genuine off-loop
    # re-read returns the revised values (an inline read trips the gate,
    # is swallowed, and falls back to the stale cached config).
    await asyncio.to_thread(_rewrite_config, memory_env.config_path)

    response = await _unwrap(memory_router.get_memory_config_endpoint)(SimpleNamespace())

    assert response.mode == "middleware"
    assert response.injection_enabled is True
    assert response.shutdown_flush_timeout_seconds == 60
    assert response.manager_class == "deermem"
    assert response.backend_config["max_facts"] == 99
    assert response.backend_config["max_injection_tokens"] == 777
    assert response.max_facts == 99


async def test_get_memory_status_reads_config_and_memory_off_the_loop(memory_env) -> None:
    await asyncio.to_thread(_rewrite_config, memory_env.config_path)
    await asyncio.to_thread(_seed_memory_file, memory_env.manager._path)

    response = await _unwrap(memory_router.get_memory_status)(SimpleNamespace())

    # Config half: the combined path must re-read both get_memory_config()
    # (revised file) and get_memory_manager() -- stale config here means
    # the config read regressed onto the loop even though the data half
    # is offloaded.
    assert response.config.mode == "middleware"
    assert response.config.injection_enabled is True
    assert response.config.shutdown_flush_timeout_seconds == 60
    assert response.config.backend_config["max_facts"] == 99
    # Data half: the file-backed manager read.
    assert [fact.id for fact in response.data.facts] == ["fact-seeded"]


async def test_create_memory_fact_writes_off_the_loop(memory_env) -> None:
    response = await _unwrap(memory_router.create_memory_fact_endpoint)(
        memory_router.FactCreateRequest(content="User prefers TypeScript over JavaScript", category="preference", confidence=0.9),
        SimpleNamespace(),
        current_user=object(),
    )

    assert [fact.content for fact in response.facts] == ["User prefers TypeScript over JavaScript"]
    # The write really landed on disk, not just in a returned dict.
    stored = json.loads(await asyncio.to_thread(memory_env.manager._path.read_text, encoding="utf-8"))
    assert stored["facts"][0]["content"] == "User prefers TypeScript over JavaScript"


async def test_inline_get_memory_config_returns_stale_under_the_gate(memory_env) -> None:
    """Meta-check: an inline read is gated, so it cannot see the edit.

    ``get_memory_config`` swallows the ``BlockingError`` and falls back to
    the cached singleton -- the stale values below prove the gate stopped
    the re-read, and why the handler tests must assert fresh values
    rather than expect an exception.
    """
    await asyncio.to_thread(_rewrite_config, memory_env.config_path)

    config = get_memory_config()

    assert config.mode == "tool"  # first revision, not the revised file
    assert config.backend_config["max_facts"] == 42
