"""Minimal supervisor for fire-and-forget background tasks (M1-03 skeleton)."""

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Any

logger = logging.getLogger(__name__)


class BackgroundTaskSupervisor:
    """Own spawned tasks with strong refs and retrieved exceptions.

    The done callback drops the strong reference, retrieves any exception
    (never "exception was never retrieved"), logs it at ERROR, and calls
    the optional ``on_error`` hook. ``CancelledError`` is not an error.
    """

    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()
        self._error_count = 0

    @property
    def active_count(self) -> int:
        return len(self._tasks)

    @property
    def active_names(self) -> list[str]:
        return sorted(task.get_name() for task in self._tasks)

    @property
    def error_count(self) -> int:
        return self._error_count

    def spawn(self, coro: Coroutine[Any, Any, Any], *, name: str, on_error: Callable[[BaseException], None] | None = None) -> asyncio.Task[Any]:
        task = asyncio.create_task(coro, name=name)
        self._tasks.add(task)
        task.add_done_callback(lambda _t: self._handle_done(_t, name=name, on_error=on_error))
        return task

    def _handle_done(self, task: asyncio.Task[Any], *, name: str, on_error: Callable[[BaseException], None] | None) -> None:
        self._tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is None or isinstance(exc, asyncio.CancelledError):
            return
        self._error_count += 1
        logger.error("Background task %s failed: %s", name, exc, exc_info=exc)
        if on_error is not None:
            try:
                on_error(exc)
            except Exception as callback_exc:  # a bad callback must not break cleanup
                logger.error("Background task %s on_error callback failed: %s", name, callback_exc, exc_info=callback_exc)

    async def shutdown(self, timeout: float = 5.0) -> list[str]:
        """Cancel pending tasks, wait up to ``timeout``; return names still pending (idempotent)."""
        pending = [task for task in self._tasks if not task.done()]
        if not pending:
            return []
        for task in pending:
            task.cancel()
        _, still_pending = await asyncio.wait(pending, timeout=max(timeout, 0.0))
        if not still_pending:
            return []
        names = [task.get_name() for task in pending if task in still_pending]
        logger.warning("Background tasks did not exit within %.3fs: %s", timeout, ", ".join(names))
        return names

    def reset(self) -> None:
        self._tasks.clear()
        self._error_count = 0
