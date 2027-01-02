"""Unit tests for P1-14a run_events defaults and memory/lock bounds."""

from __future__ import annotations

import asyncio

import pytest

from deerflow.config.run_events_config import RunEventsConfig, resolve_run_events_backend
from deerflow.persistence.engine import close_engine, get_session_factory, init_engine
from deerflow.runtime.events.store import MemoryRunEventStore, make_run_event_store
from deerflow.runtime.events.store.db import DbRunEventStore
from deerflow.runtime.keyed_lock import AsyncKeyedLockTable


class TestRunEventsConfigDefaultAndFallback:
    """Seam 1: RunEventsConfig defaults to 'db' and safely falls back on memory DB."""

    def test_backend_defaults_to_db(self):
        cfg = RunEventsConfig()
        assert cfg.backend == "db"

    @pytest.mark.parametrize(
        ("configured_backend", "database_backend", "expected"),
        [
            ("db", "memory", "memory"),
            ("db", "sqlite", "db"),
            ("db", "postgres", "db"),
            ("db", None, "db"),
            ("memory", "postgres", "memory"),
            ("jsonl", "memory", "jsonl"),
        ],
    )
    def test_resolve_backend_handles_memory_database_fallback(
        self,
        configured_backend,
        database_backend,
        expected,
    ):
        cfg = RunEventsConfig(backend=configured_backend)
        assert cfg.resolve_backend(database_backend) == expected
        assert resolve_run_events_backend(cfg, database_backend=database_backend) == expected

    def test_resolve_run_events_backend_none_config_returns_memory(self):
        assert resolve_run_events_backend(None, database_backend="postgres") == "memory"

    @pytest.mark.anyio
    async def test_make_run_event_store_default_config_falls_back_when_database_is_memory(self):
        await init_engine("memory")
        try:
            store = make_run_event_store(RunEventsConfig())
            assert isinstance(store, MemoryRunEventStore)
        finally:
            await close_engine()


class TestMemoryRunEventStoreBounds:
    """Seam 2: MemoryRunEventStore enforces max_threads LRU and per-thread max_events."""

    @pytest.mark.anyio
    async def test_evicts_threads_beyond_default_500_limit_and_cleans_projections(self):
        store = MemoryRunEventStore()
        for i in range(600):
            await store.put(
                thread_id=f"t-{i:04d}",
                run_id=f"r-{i:04d}",
                event_type="human_message",
                category="message",
                content={"id": f"m-{i}", "type": "human", "content": f"hello {i}"},
            )

        assert len(store._events) <= 500
        assert len(store._messages) <= 500
        assert len(store._events_by_run) <= 500
        assert len(store._messages_by_run) <= 500
        assert len(store._seq_counters) <= 500

        # Oldest 100 threads were evicted; newest 500 survive.
        assert await store.count_messages("t-0000") == 0
        assert await store.list_events("t-0000", "r-0000") == []
        assert await store.count_messages("t-0099") == 0
        assert await store.count_messages("t-0100") == 1
        assert await store.count_messages("t-0599") == 1

    @pytest.mark.anyio
    async def test_thread_eviction_is_lru_not_fifo(self):
        store = MemoryRunEventStore(max_threads=3)
        for tid in ("t1", "t2", "t3"):
            await store.put(thread_id=tid, run_id="r1", event_type="human_message", category="message", content=tid)

        # Touch t1 via read so t2 becomes least-recently-used.
        assert await store.count_messages("t1") == 1

        await store.put(thread_id="t4", run_id="r1", event_type="human_message", category="message", content="t4")

        assert await store.count_messages("t1") == 1
        assert await store.count_messages("t2") == 0
        assert await store.count_messages("t3") == 1
        assert await store.count_messages("t4") == 1

    @pytest.mark.anyio
    async def test_trims_single_thread_beyond_default_10000_events_and_keeps_projections_in_sync(self):
        store = MemoryRunEventStore()

        # First 200 events belong to an older run that should be completely trimmed away.
        batch = [
            {
                "thread_id": "t-big",
                "run_id": "r-old" if i < 200 else "r-new",
                "event_type": "human_message" if i % 2 == 0 else "trace",
                "category": "message" if i % 2 == 0 else "trace",
                "content": f"ev-{i}",
            }
            for i in range(10_200)
        ]
        await store.put_batch(batch)
        # Also write 50 more via put() to exercise single-event trimming.
        for i in range(50):
            await store.put(
                thread_id="t-big",
                run_id="r-new",
                event_type="human_message",
                category="message",
                content=f"tail-{i}",
            )

        assert len(store._events["t-big"]) == 10_000
        retained_seqs = [e["seq"] for e in store._events["t-big"]]
        assert retained_seqs[0] == 251
        assert retained_seqs[-1] == 10_250

        # Completely trimmed run is absent from per-run projections.
        assert await store.list_events("t-big", "r-old") == []
        assert await store.list_messages_by_run("t-big", "r-old") == []
        assert "r-old" not in store._events_by_run["t-big"]
        assert "r-old" not in store._messages_by_run["t-big"]

        # Message count and projections stay in exact lockstep with _events.
        expected_msg_count = sum(1 for e in store._events["t-big"] if e["category"] == "message")
        assert await store.count_messages("t-big") == expected_msg_count
        assert len(store._events_by_run["t-big"]["r-new"]) == 10_000
        assert len(store._messages_by_run["t-big"]["r-new"]) == expected_msg_count

        # Next sequence continues monotonically rather than resetting.
        next_ev = await store.put(thread_id="t-big", run_id="r-new", event_type="trace", category="trace", content="after")
        assert next_ev["seq"] == 10_251
        assert len(store._events["t-big"]) == 10_000

    @pytest.mark.parametrize(
        ("kwargs",),
        [
            ({"max_threads": 0},),
            ({"max_threads": -1},),
            ({"max_events": 0},),
            ({"max_events": -5},),
        ],
    )
    def test_rejects_non_positive_bounds(self, kwargs):
        with pytest.raises(ValueError):
            MemoryRunEventStore(**kwargs)


class TestDbRunEventStoreWriteLockBounds:
    """Seam 3: DbRunEventStore reclaims idle per-thread locks via AsyncKeyedLockTable."""

    @pytest.mark.anyio
    async def test_500_distinct_threads_leave_no_retained_write_locks(self, tmp_path):
        url = f"sqlite+aiosqlite:///{tmp_path / 'locks.db'}"
        await init_engine("sqlite", url=url, sqlite_dir=str(tmp_path))
        try:
            store = DbRunEventStore(get_session_factory())
            assert not hasattr(store, "_write_lock_pins")
            assert isinstance(store._write_locks, AsyncKeyedLockTable)

            for i in range(500):
                await store.put(
                    thread_id=f"db-thread-{i:04d}",
                    run_id=f"r-{i:04d}",
                    event_type="human_message",
                    category="message",
                    content=f"msg-{i}",
                )

            loop = asyncio.get_running_loop()
            assert store._write_locks._entries_by_loop.get(loop, {}) == {}
        finally:
            await close_engine()

    @pytest.mark.anyio
    async def test_concurrent_same_thread_writes_serialize_and_reclaim_lock(self, tmp_path):
        url = f"sqlite+aiosqlite:///{tmp_path / 'concurrent.db'}"
        await init_engine("sqlite", url=url, sqlite_dir=str(tmp_path))
        try:
            store = DbRunEventStore(get_session_factory())

            def _batch(run_id: str) -> list[dict]:
                return [{"thread_id": "t-shared", "run_id": run_id, "event_type": "trace", "category": "trace"} for _ in range(15)]

            results = await asyncio.gather(
                store.put_batch(_batch("r1")),
                store.put_batch(_batch("r2")),
            )
            seqs = sorted(ev["seq"] for batch in results for ev in batch)
            assert seqs == list(range(1, 31))

            loop = asyncio.get_running_loop()
            assert store._write_locks._entries_by_loop.get(loop, {}) == {}
        finally:
            await close_engine()
