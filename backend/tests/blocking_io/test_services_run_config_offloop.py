"""Regression anchors: run-config loading in services.py must stay off the event loop.

``start_run`` (via ``build_run_config`` and direct ``get_app_config`` lookups)
and ``launch_scheduled_thread_run`` (via ``_resolve_scheduler_recursion_limit``)
read hot-reloaded ``config.yaml`` state through ``get_app_config()``, which
performs synchronous filesystem ``stat``/read/hash work. Running under the
strict Blockbuster gate ensures any regression back onto the event loop fails
with ``BlockingError``.
"""

from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

from app.gateway import services
from app.gateway.run_models import RunCreateRequest
from deerflow.config.app_config import get_app_config, reset_app_config
from deerflow.runtime import RunManager
from deerflow.runtime.events.store.memory import MemoryRunEventStore
from deerflow.runtime.runs.store.memory import MemoryRunStore

pytestmark = pytest.mark.asyncio


def _write_config(tmp_path: Path, *, scheduler_recursion_limit: int = 42) -> Path:
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        "\n".join(
            [
                "sandbox:",
                "  use: deerflow.sandbox.local:LocalSandboxProvider",
                "scheduler:",
                f"  recursion_limit: {scheduler_recursion_limit}",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return cfg


def _make_start_run_request(run_manager: RunManager) -> SimpleNamespace:
    from deerflow.persistence.thread_meta.memory import MemoryThreadMetaStore

    store = InMemoryStore()
    return SimpleNamespace(
        headers={},
        state=SimpleNamespace(auth_source=None),
        app=SimpleNamespace(
            state=SimpleNamespace(
                stream_bridge=SimpleNamespace(),
                run_manager=run_manager,
                checkpointer=InMemorySaver(),
                store=store,
                run_event_store=MemoryRunEventStore(),
                run_events_config=None,
                thread_store=MemoryThreadMetaStore(store),
                app_config=None,
            )
        ),
    )


async def test_start_run_offloads_get_app_config_off_event_loop(tmp_path: Path, monkeypatch) -> None:
    """STD-H7 / G-STD-M5: start_run must not call sync get_app_config() on the event loop."""
    cfg_path = _write_config(tmp_path)
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(cfg_path))
    reset_app_config()

    loop_thread = threading.get_ident()
    called_threads: list[int] = []
    real_get_app_config = get_app_config

    def tracked_get_app_config():
        called_threads.append(threading.get_ident())
        return real_get_app_config()

    request = _make_start_run_request(RunManager(store=MemoryRunStore()))
    body = RunCreateRequest(assistant_id="lead_agent", input={"messages": [{"type": "human", "content": "hi"}]})

    try:
        with (
            patch.object(services, "get_app_config", side_effect=tracked_get_app_config),
            patch.object(services, "resolve_agent_factory", return_value=object()),
            patch.object(services, "run_agent", new=AsyncMock()),
        ):
            record = await services.start_run(body, "thread-offload-config", request)
            await record.task
    finally:
        reset_app_config()

    assert called_threads, "expected get_app_config to be called during start_run"
    assert all(tid != loop_thread for tid in called_threads), f"get_app_config ran on event loop thread {loop_thread}: {called_threads}"


async def test_launch_scheduled_thread_run_offloads_scheduler_recursion_limit(tmp_path: Path, monkeypatch) -> None:
    """G-STD-M5: launch_scheduled_thread_run must offload _resolve_scheduler_recursion_limit()."""
    cfg_path = _write_config(tmp_path, scheduler_recursion_limit=42)
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(cfg_path))
    reset_app_config()

    loop_thread = threading.get_ident()
    called_threads: list[int] = []
    real_get_app_config = get_app_config

    def tracked_get_app_config():
        called_threads.append(threading.get_ident())
        return real_get_app_config()

    captured: dict[str, RunCreateRequest] = {}

    async def fake_start_run(body, thread_id, request, **_kwargs):
        captured["body"] = body
        return SimpleNamespace(run_id="run-sched-1", thread_id=thread_id)

    try:
        with (
            patch.object(services, "get_app_config", side_effect=tracked_get_app_config),
            patch.object(services, "start_run", side_effect=fake_start_run),
        ):
            result = await services.launch_scheduled_thread_run(
                thread_id="thread-sched-1",
                assistant_id="lead_agent",
                prompt="run daily check",
                app=SimpleNamespace(state=SimpleNamespace()),
            )
    finally:
        reset_app_config()

    assert result == {"run_id": "run-sched-1", "thread_id": "thread-sched-1"}
    assert captured["body"].config == {"recursion_limit": 42}
    assert called_threads, "expected get_app_config to be called during launch_scheduled_thread_run"
    assert all(tid != loop_thread for tid in called_threads), f"get_app_config ran on event loop thread {loop_thread}: {called_threads}"
