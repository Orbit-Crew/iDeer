"""M1-07: workflow-worker hot config + supervised sweep task.

Seams: ``build_canonical_registry`` (provider/override/fallback),
``entrypoint._execute_with_fresh_config``, ``entrypoint._spawn_sweep_task``.
Config refresh must not widen frozen ``runner_tool_groups`` / snapshot closure.
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from typing import Any

import pytest

from app.workflow_worker import registry as registry_module
from app.workflow_worker.entrypoint import _execute_with_fresh_config, _spawn_sweep_task
from deerflow.runtime.task_supervisor import BackgroundTaskSupervisor

SUPERVISOR_LOGGER = "deerflow.runtime.task_supervisor"


class _FakeSession:
    async def __aenter__(self) -> _FakeSession:
        return self

    async def __aexit__(self, *exc: Any) -> bool:
        return False

    async def execute(self, statement: Any) -> SimpleNamespace:
        return SimpleNamespace(all=lambda: [])


class _RecordingAssembler:
    def __init__(self) -> None:
        self.requests: list[Any] = []

    def assemble(self, request: Any) -> list[Any]:
        self.requests.append(request)
        return []


def _fakes(monkeypatch: pytest.MonkeyPatch) -> tuple[_RecordingAssembler, _FakeSession, Any]:
    assembler = _RecordingAssembler()
    monkeypatch.setattr("app.agentplatform.tool_adapter.TOOL_ASSEMBLER", assembler)
    storage = SimpleNamespace(create_run_skill_view=lambda *a, **k: None)
    return assembler, _FakeSession(), storage


def _run() -> SimpleNamespace:
    return SimpleNamespace(run_id="run-1", created_by="runner", runner_tool_groups=["read"])


@pytest.mark.asyncio
async def test_registry_consults_config_provider_on_every_run(monkeypatch: pytest.MonkeyPatch) -> None:
    assembler, session, storage = _fakes(monkeypatch)
    snapshots = iter([SimpleNamespace(models=[], marker="cold"), SimpleNamespace(models=[1], marker="hot")])
    calls: list[int] = []

    def provider() -> Any:
        calls.append(1)
        return next(snapshots)

    for _ in range(2):
        await registry_module.build_canonical_registry(_run(), None, lambda: session, storage, config_provider=provider)
    assert [r.app_config.marker for r in assembler.requests] == ["cold", "hot"]
    assert len(calls) == 2
    assert [r.runner_allowed_groups for r in assembler.requests] == [frozenset({"read"})] * 2


@pytest.mark.asyncio
async def test_registry_explicit_config_override_is_respected(monkeypatch: pytest.MonkeyPatch) -> None:
    assembler, session, storage = _fakes(monkeypatch)
    override = SimpleNamespace(models=[], marker="override")
    calls: list[int] = []

    def provider() -> Any:
        calls.append(1)
        return SimpleNamespace(models=[1], marker="hot")

    await registry_module.build_canonical_registry(_run(), override, lambda: session, storage, config_provider=provider)
    assert [r.app_config for r in assembler.requests] == [override]
    assert calls == []


@pytest.mark.asyncio
async def test_registry_falls_back_to_get_app_config_per_run(monkeypatch: pytest.MonkeyPatch) -> None:
    assembler, session, storage = _fakes(monkeypatch)
    snapshots = iter([SimpleNamespace(models=[], marker="cold"), SimpleNamespace(models=[1], marker="hot")])
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: next(snapshots))
    for _ in range(2):
        await registry_module.build_canonical_registry(_run(), None, lambda: session, storage)
    assert [r.app_config.marker for r in assembler.requests] == ["cold", "hot"]


@pytest.mark.asyncio
async def test_entrypoint_execute_reads_fresh_config_per_task(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.workflow_worker import entrypoint as entrypoint_module

    snapshots = iter([SimpleNamespace(models=[], marker="cold"), SimpleNamespace(models=[1], marker="hot")])
    seen: list[dict[str, Any]] = []

    async def fake_execute(task: Any, *, store: Any, config: Any) -> None:
        seen.append({"task": task, "store": store, "config": config})

    monkeypatch.setattr(entrypoint_module, "execute", fake_execute)
    monkeypatch.setattr(entrypoint_module, "get_app_config", lambda: next(snapshots))
    store = SimpleNamespace()
    execute = _execute_with_fresh_config(store)
    first, second = SimpleNamespace(task_id="t1"), SimpleNamespace(task_id="t2")
    await execute(first)
    await execute(second)
    assert [e["config"].marker for e in seen] == ["cold", "hot"]
    assert [e["task"] for e in seen] == [first, second]
    assert all(e["store"] is store for e in seen)


@pytest.mark.asyncio
async def test_sweep_task_exception_is_retrieved_and_logged_not_silent(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    from app.workflow_worker import entrypoint as entrypoint_module

    async def failing_loop(**kwargs: Any) -> None:
        raise RuntimeError("sweep boom")

    monkeypatch.setattr(entrypoint_module, "run_skill_view_gc_loop", failing_loop)
    supervisor = BackgroundTaskSupervisor()
    task = _spawn_sweep_task(SimpleNamespace(), supervisor)
    assert task.get_name() == "workflow-run-skill-view-gc"
    assert supervisor.active_count == 1
    with caplog.at_level(logging.ERROR, logger=SUPERVISOR_LOGGER):
        with pytest.raises(RuntimeError, match="sweep boom"):
            await task
        await asyncio.sleep(0)
    assert supervisor.error_count == 1 and supervisor.active_count == 0
    assert any(r.levelno == logging.ERROR and "workflow-run-skill-view-gc" in r.getMessage() for r in caplog.records)
