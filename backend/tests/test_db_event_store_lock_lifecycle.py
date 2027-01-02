import asyncio
from types import SimpleNamespace

import pytest

from deerflow.runtime.events.store.db import DbRunEventStore


class _PausedDeleteSession:
    """Pause deletion on its first scalar (the retention change clock).

    The in-process thread lock must already be held before any database work.
    The database advisory fence is a no-op for this fake's SQLite dialect.
    """

    def __init__(self, scalar_started: asyncio.Event, allow_scalar: asyncio.Event) -> None:
        self._scalar_started = scalar_started
        self._allow_scalar = allow_scalar
        # Deletion now allocates the evidence-retention change sequence too.
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name="sqlite"))

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    def get_bind(self):
        # Non-PostgreSQL dialect: ``_acquire_thread_mutation_fence`` must not
        # emit advisory-lock SQL here — the in-process lock is the only fence.
        return None

    def begin(self):
        return self

    async def scalar(self, _stmt):
        self._scalar_started.set()
        await self._allow_scalar.wait()
        return 1

    async def execute(self, _stmt, _params=None):
        return None

    async def get(self, _model, _thread_id):
        return None

    def add(self, _obj) -> None:
        return None

    async def commit(self) -> None:
        return None


@pytest.mark.anyio
async def test_delete_waiter_handoff_keeps_one_write_lock_generation():
    scalar_started = asyncio.Event()
    allow_scalar = asyncio.Event()
    session = _PausedDeleteSession(scalar_started, allow_scalar)
    store = DbRunEventStore(lambda: session)

    holder_entered = asyncio.Event()
    release_holder = asyncio.Event()
    waiter_entered = asyncio.Event()
    release_waiter = asyncio.Event()
    late_writer_entered = asyncio.Event()

    async def initial_holder() -> None:
        async with store._write_locks.hold("t1"):
            holder_entered.set()
            await release_holder.wait()

    async def queued_writer() -> None:
        async with store._write_locks.hold("t1"):
            waiter_entered.set()
            await release_waiter.wait()

    async def late_writer() -> None:
        async with store._write_locks.hold("t1"):
            late_writer_entered.set()

    holder_task = asyncio.create_task(initial_holder())
    await holder_entered.wait()

    delete_task = asyncio.create_task(store.delete_by_thread("t1", user_id=None))
    await asyncio.sleep(0)

    # B1 contract: deletion is queued behind the existing holder instead of
    # running concurrently with it.
    assert not scalar_started.is_set()
    assert not delete_task.done()

    waiter_task = asyncio.create_task(queued_writer())
    await asyncio.sleep(0)
    assert not waiter_entered.is_set()

    # Release the initial holder: deletion now acquires the same lock entry
    # while the queued writer remains waiting behind it.
    release_holder.set()
    await holder_task

    await asyncio.wait_for(scalar_started.wait(), timeout=5)
    assert not waiter_entered.is_set()

    allow_scalar.set()
    await delete_task
    await asyncio.wait_for(waiter_entered.wait(), timeout=5)

    # While queued_writer still owns the lock, any late writer must serialize
    # behind it on the same entry rather than creating a second generation.
    late_task = asyncio.create_task(late_writer())
    await asyncio.sleep(0)
    assert not late_writer_entered.is_set()

    release_waiter.set()
    await waiter_task
    await asyncio.wait_for(late_task, timeout=5)
    assert late_writer_entered.is_set()

    # Once all participants exit, the idle lock entry is reclaimed.
    loop = asyncio.get_running_loop()
    assert store._write_locks._entries_by_loop.get(loop, {}) == {}


@pytest.mark.anyio
async def test_delete_by_thread_waits_for_thread_write_lock():
    """Deletion must not enter its DB mutation while a writer holds the lock."""
    scalar_started = asyncio.Event()
    allow_scalar = asyncio.Event()
    allow_scalar.set()

    session = _PausedDeleteSession(scalar_started, allow_scalar)
    store = DbRunEventStore(lambda: session)

    holder_entered = asyncio.Event()
    release_holder = asyncio.Event()

    async def holder() -> None:
        async with store._write_locks.hold("t1"):
            holder_entered.set()
            await release_holder.wait()

    holder_task = asyncio.create_task(holder())
    await holder_entered.wait()

    task = asyncio.create_task(store.delete_by_thread("t1", user_id=None))
    await asyncio.sleep(0)

    assert not scalar_started.is_set()
    assert not task.done()

    release_holder.set()
    await holder_task

    assert await task == 1
    assert scalar_started.is_set()


@pytest.mark.anyio
async def test_delete_by_run_waits_for_thread_write_lock():
    """delete_by_run shares the same fence as delete_by_thread."""
    scalar_started = asyncio.Event()
    allow_scalar = asyncio.Event()
    allow_scalar.set()

    session = _PausedDeleteSession(scalar_started, allow_scalar)
    store = DbRunEventStore(lambda: session)

    holder_entered = asyncio.Event()
    release_holder = asyncio.Event()

    async def holder() -> None:
        async with store._write_locks.hold("t1"):
            holder_entered.set()
            await release_holder.wait()

    holder_task = asyncio.create_task(holder())
    await holder_entered.wait()

    task = asyncio.create_task(store.delete_by_run("t1", "r1", user_id=None))
    await asyncio.sleep(0)

    assert not scalar_started.is_set()
    assert not task.done()

    release_holder.set()
    await holder_task

    assert await task == 1
    assert scalar_started.is_set()
