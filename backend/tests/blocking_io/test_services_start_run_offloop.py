"""Regression anchor: gateway services must read live config off the event loop.

Covers STD-H7 in ``app.gateway.services``:
- ``start_run`` calling ``get_run_context`` (which calls
  ``get_config()`` -> ``get_app_config()``)
- ``start_run`` calling ``build_run_config`` (which calls
  ``_resolve_gateway_recursion_limits`` -> ``get_app_config()``)
- ``start_run`` passing ``app_config`` to ``prepare_conversation_reader``
- ``start_run`` passing ``app_config`` fallback to ``admit_message_knowledge_scope``
- ``launch_scheduled_thread_run`` calling ``_resolve_scheduler_recursion_limit``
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
from fastapi import Request
from langgraph.checkpoint.memory import InMemorySaver

from app.gateway import services
from app.gateway.routers.thread_runs import RunCreateRequest
from deerflow.config.app_config import get_app_config, reset_app_config
from deerflow.config.extensions_config import reset_extensions_config
from deerflow.runtime.events.store.memory import MemoryRunEventStore

pytestmark = pytest.mark.asyncio


def _write_configs(directory: Path) -> tuple[Path, Path]:
    config_path = directory / "config.yaml"
    extensions_path = directory / "extensions_config.json"
    config_path.write_text(
        """sandbox:
  use: deerflow.sandbox.local:LocalSandboxProvider
recursion_limit: 120
max_recursion_limit: 500
scheduler:
  recursion_limit: 90
""",
        encoding="utf-8",
    )
    extensions_path.write_text(json.dumps({"mcpServers": {}, "skills": {}}), encoding="utf-8")
    return config_path, extensions_path


class _StopAfterAdmission(BaseException):
    """Sentinel to exit start_run right after the guarded config reads."""


@pytest_asyncio.fixture
async def services_config_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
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


async def test_start_run_offloads_config_reads(services_config_env, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.gateway import conversation_access, run_preparation

    loop_thread = threading.get_ident()
    seen_build_threads: list[int] = []
    real_build_run_config = services.build_run_config

    def spy_build_run_config(*args, **kwargs):
        seen_build_threads.append(threading.get_ident())
        return real_build_run_config(*args, **kwargs)

    seen_app_configs: list[tuple[str, object]] = []

    def fake_prepare_reader(refs, **kwargs):
        seen_app_configs.append(("reader", kwargs["app_config"]))
        return None, list(refs)

    def fake_admit_scope(*args, **kwargs):
        seen_app_configs.append(("scope", kwargs["app_config"]))
        raise _StopAfterAdmission()

    monkeypatch.setattr(services, "build_run_config", spy_build_run_config)
    monkeypatch.setattr(
        run_preparation,
        "prepare_run",
        AsyncMock(
            return_value=SimpleNamespace(
                body_context={},
                canonical_run_id=None,
                canonical_factory=None,
                model_name=None,
                run_metadata={},
                evidence_mode="legacy",
            )
        ),
    )
    monkeypatch.setattr(services, "apply_checkpoint_to_run_config", AsyncMock())
    monkeypatch.setattr(services, "_load_scope_agent_config", AsyncMock(return_value=None))
    monkeypatch.setattr(services, "admit_message_knowledge_scope", fake_admit_scope)
    monkeypatch.setattr(conversation_access, "prepare_conversation_reader", fake_prepare_reader)

    # Exercise the real ``get_run_context`` (no stub): it resolves the
    # app.state singletons below and calls ``get_config()`` ->
    # ``get_app_config()``, so the strict Blockbuster gate proves the call
    # runs off the event loop. Only the thread store is faked, to admit
    # the request without seeding durable thread metadata.
    thread_store = SimpleNamespace(check_access=AsyncMock(return_value=True))
    monkeypatch.setattr(services, "get_stream_bridge", lambda _req: SimpleNamespace())
    monkeypatch.setattr(services, "get_run_manager", lambda _req: SimpleNamespace())

    user = SimpleNamespace(id="user-1", system_role="user")
    app = SimpleNamespace(
        state=SimpleNamespace(
            extensions=None,
            thread_store=thread_store,
            checkpointer=InMemorySaver(),
            run_event_store=MemoryRunEventStore(),
        )
    )
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/threads/thread-1/runs/stream",
            "headers": [],
            "app": app,
            "state": {"user": user, "auth_source": "session"},
        }
    )

    body = RunCreateRequest(
        assistant_id="lead_agent",
        input={"messages": [{"role": "user", "content": "hi"}]},
        conversation_references=["ref-thread"],
    )

    # Stub the pre-prepare_run admission guards so execution reaches lines
    # 2571, 2596, and 2669 directly with real config files on disk.
    monkeypatch.setattr(services, "resolve_request_origin", lambda _req, _meta: None)
    monkeypatch.setattr(services, "ensure_trace_id", lambda: "trace-1")
    monkeypatch.setattr(services, "normalize_input", lambda inp, **_kw: inp)

    with pytest.raises(_StopAfterAdmission):
        await services.start_run(body, "thread-1", request)

    assert len(seen_build_threads) == 1
    assert seen_build_threads[0] != loop_thread
    assert [label for label, _cfg in seen_app_configs] == ["reader", "scope"]
    assert all(cfg.recursion_limit == 120 for _label, cfg in seen_app_configs)


async def test_launch_scheduled_thread_run_offloads_recursion_limit(services_config_env, monkeypatch: pytest.MonkeyPatch) -> None:
    loop_thread = threading.get_ident()
    seen_threads: list[int] = []
    real_resolver = services._resolve_scheduler_recursion_limit

    def spy_resolver() -> int:
        seen_threads.append(threading.get_ident())
        return real_resolver()

    captured_limits: list[int] = []

    async def fake_start_run(body, *args, **kwargs):
        captured_limits.append(body.config["recursion_limit"])
        raise _StopAfterAdmission()

    monkeypatch.setattr(services, "_resolve_scheduler_recursion_limit", spy_resolver)
    monkeypatch.setattr(services, "start_run", fake_start_run)

    with pytest.raises(_StopAfterAdmission):
        await services.launch_scheduled_thread_run(
            thread_id="thread-sched",
            assistant_id="lead_agent",
            prompt="Run report",
            app=SimpleNamespace(state=SimpleNamespace()),
        )

    assert len(seen_threads) == 1
    assert seen_threads[0] != loop_thread
    assert captured_limits == [90]


async def test_inline_config_read_trips_blocking_gate(services_config_env) -> None:
    with pytest.raises(BlockingError):
        get_app_config()
