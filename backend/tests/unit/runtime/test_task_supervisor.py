import asyncio
import logging

import pytest

from deerflow.runtime.task_supervisor import BackgroundTaskSupervisor

LOGGER = "deerflow.runtime.task_supervisor"


async def _ok() -> int:
    return 42


async def _fail() -> None:
    raise RuntimeError("boom")


async def _block(event: asyncio.Event) -> None:
    await event.wait()


async def _stubborn() -> None:
    try:
        await asyncio.sleep(60)
    except asyncio.CancelledError:
        asyncio.current_task().uncancel()  # ignore first cancel, then exit
        await asyncio.sleep(0.3)


@pytest.mark.asyncio
async def test_normal_task_releases_strong_reference() -> None:
    sup = BackgroundTaskSupervisor()
    task = sup.spawn(_ok(), name="ok-task")
    assert sup.active_count == 1 and sup.active_names == ["ok-task"]
    assert await task == 42
    await asyncio.sleep(0)  # let done_callback run
    assert sup.active_count == 0 and sup.active_names == [] and sup.error_count == 0


@pytest.mark.asyncio
async def test_exception_is_retrieved_logged_and_reported(caplog: pytest.LogCaptureFixture) -> None:
    sup = BackgroundTaskSupervisor()
    seen: list[BaseException] = []
    loop = asyncio.get_running_loop()
    loop_errors: list[dict] = []
    loop.set_exception_handler(lambda _loop, ctx: loop_errors.append(ctx))
    with caplog.at_level(logging.ERROR, logger=LOGGER):
        with pytest.raises(RuntimeError, match="boom"):
            await sup.spawn(_fail(), name="failing-task", on_error=seen.append)
        await asyncio.sleep(0)
    loop.set_exception_handler(None)
    assert len(seen) == 1 and isinstance(seen[0], RuntimeError)
    assert sup.error_count == 1 and sup.active_count == 0
    assert any(r.levelno == logging.ERROR and "failing-task" in r.getMessage() for r in caplog.records)
    assert not any("exception was never retrieved" in str(ctx) for ctx in loop_errors)


@pytest.mark.asyncio
async def test_on_error_raising_does_not_break_cleanup_or_later_tasks(caplog: pytest.LogCaptureFixture) -> None:
    sup = BackgroundTaskSupervisor()

    def bad_on_error(_exc: BaseException) -> None:
        raise ValueError("callback boom")

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        with pytest.raises(RuntimeError):
            await sup.spawn(_fail(), name="bad-callback-task", on_error=bad_on_error)
        await asyncio.sleep(0)
    assert sup.active_count == 0 and sup.error_count == 1
    assert any("on_error" in r.getMessage() for r in caplog.records if r.levelno == logging.ERROR)
    assert await sup.spawn(_ok(), name="after-bad-callback") == 42
    await asyncio.sleep(0)
    assert sup.active_count == 0


@pytest.mark.asyncio
async def test_shutdown_cancels_blocking_tasks_within_timeout() -> None:
    sup = BackgroundTaskSupervisor()
    tasks = [sup.spawn(_block(asyncio.Event()), name=f"blocker-{i}") for i in range(2)]
    assert await sup.shutdown(timeout=1.0) == []
    assert all(t.cancelled() for t in tasks)
    await asyncio.sleep(0)
    assert sup.active_count == 0


@pytest.mark.asyncio
async def test_shutdown_returns_names_of_tasks_ignoring_cancellation(caplog: pytest.LogCaptureFixture) -> None:
    sup = BackgroundTaskSupervisor()
    task = sup.spawn(_stubborn(), name="stubborn-task")
    await asyncio.sleep(0)  # let the task enter sleep(60) before cancelling it
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert await sup.shutdown(timeout=0.05) == ["stubborn-task"]
    assert any(r.levelno == logging.WARNING and "stubborn-task" in r.getMessage() for r in caplog.records)
    await task  # exits after its 0.3s ignore window
    await asyncio.sleep(0)
    assert sup.active_count == 0


@pytest.mark.asyncio
async def test_cancelled_task_is_not_an_error(caplog: pytest.LogCaptureFixture) -> None:
    sup = BackgroundTaskSupervisor()
    seen: list[BaseException] = []
    task = sup.spawn(_block(asyncio.Event()), name="cancelled-task", on_error=seen.append)
    await asyncio.sleep(0)
    task.cancel()
    with caplog.at_level(logging.ERROR, logger=LOGGER):
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0)
    assert seen == [] and sup.error_count == 0 and sup.active_count == 0
    assert not any(r.levelno == logging.ERROR for r in caplog.records)


@pytest.mark.asyncio
async def test_shutdown_is_idempotent_and_reset_clears_state() -> None:
    sup = BackgroundTaskSupervisor()
    assert await sup.shutdown() == [] and await sup.shutdown() == []
    with pytest.raises(RuntimeError):
        await sup.spawn(_fail(), name="reset-task")
    await asyncio.sleep(0)
    assert sup.error_count == 1
    sup.reset()
    assert sup.active_count == 0 and sup.error_count == 0
    assert await sup.shutdown() == [] and await sup.spawn(_ok(), name="after-reset") == 42
