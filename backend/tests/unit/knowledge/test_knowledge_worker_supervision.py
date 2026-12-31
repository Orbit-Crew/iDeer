import asyncio
import logging
import time

import pytest

from app.agentplatform.knowledge.worker import KnowledgeWorker

SUPERVISOR_LOGGER = "deerflow.runtime.task_supervisor"


@pytest.mark.asyncio
async def test_background_exception_is_retrieved_and_logged_by_supervisor(caplog: pytest.LogCaptureFixture) -> None:
    worker = KnowledgeWorker()

    async def boom() -> None:
        raise RuntimeError("worker boom")

    worker._run = boom  # type: ignore[method-assign]
    loop = asyncio.get_running_loop()
    loop_errors: list[dict] = []
    loop.set_exception_handler(lambda _loop, ctx: loop_errors.append(ctx))
    try:
        worker.start()
        assert worker._task is not None
        assert worker._task.get_name() == "knowledge-worker"
        assert worker._supervisor.active_count == 1
        with caplog.at_level(logging.ERROR, logger=SUPERVISOR_LOGGER):
            with pytest.raises(RuntimeError, match="worker boom"):
                await worker._task
            await asyncio.sleep(0)
    finally:
        loop.set_exception_handler(None)
    assert worker._supervisor.error_count == 1
    assert worker._supervisor.active_count == 0
    assert any(r.levelno == logging.ERROR and "knowledge-worker" in r.getMessage() for r in caplog.records)
    assert not any("exception was never retrieved" in str(ctx) for ctx in loop_errors)
    await worker.stop()
    assert worker._task is None


@pytest.mark.asyncio
async def test_stop_exits_and_clears_strong_references() -> None:
    worker = KnowledgeWorker()

    async def noop_tick() -> None:
        return None

    worker._tick = noop_tick  # type: ignore[method-assign]
    worker.start()
    await asyncio.sleep(0)
    assert worker._supervisor.active_count == 1

    started = time.monotonic()
    await worker.stop()
    elapsed = time.monotonic() - started

    assert elapsed < 1.5
    assert worker._task is None
    assert worker._supervisor.active_count == 0
    assert worker._supervisor.error_count == 0


@pytest.mark.asyncio
async def test_stop_is_bounded_when_task_ignores_first_cancellation() -> None:
    worker = KnowledgeWorker()

    async def stubborn() -> None:
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            asyncio.current_task().uncancel()
            await asyncio.sleep(0.3)

    worker._run = stubborn  # type: ignore[method-assign]
    worker.start()
    await asyncio.sleep(0)
    task = worker._task
    assert task is not None

    started = time.monotonic()
    await worker.stop(timeout=0.05)
    elapsed = time.monotonic() - started

    assert elapsed < 1.0
    assert worker._task is None
    await task
    await asyncio.sleep(0)
    assert worker._supervisor.active_count == 0
    assert worker._supervisor.error_count == 0
