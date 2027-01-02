"""TDD regression suite for P1-12: RunManager._lock decoupling and batch lease renewal."""

from __future__ import annotations

import ast
import asyncio
import pathlib
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from deerflow.config.run_ownership_config import RunOwnershipConfig
from deerflow.persistence.run import RunRepository
from deerflow.persistence.run.model import RunChangeClockRow, RunRow
from deerflow.runtime import RunManager, RunStatus
from deerflow.runtime.runs.manager import ConflictError, PersistenceRetryPolicy, TerminalCommitProof
from deerflow.runtime.runs.store.base import LeaseRenewal, RunStore
from deerflow.runtime.runs.store.memory import MemoryRunStore


class SlowThreadRunStore(MemoryRunStore):
    """MemoryRunStore that injects a controllable delay for one target thread."""

    def __init__(self, slow_thread_id: str, delay_seconds: float = 0.2) -> None:
        super().__init__()
        self.slow_thread_id = slow_thread_id
        self.delay_seconds = delay_seconds
        self.slow_entered = asyncio.Event()

    async def create_thread_operation_atomic(
        self,
        run_id: str,
        *,
        thread_id: str,
        owner_worker_id: str,
        lease_expires_at: str | None,
        operation_kind: str = "run",
        multitask_strategy: str = "reject",
        assistant_id: str | None = None,
        user_id: str | None = None,
        model_name: str | None = None,
        metadata: dict[str, Any] | None = None,
        kwargs: dict[str, Any] | None = None,
        created_at: str | None = None,
        grace_seconds: int = 10,
        idempotency_key: str | None = None,
        evidence_origin: str = "unknown",
        evidence_agent_id: str | None = None,
        idempotency_request: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if thread_id == self.slow_thread_id:
            self.slow_entered.set()
            await asyncio.sleep(self.delay_seconds)
        return await super().create_thread_operation_atomic(
            run_id,
            thread_id=thread_id,
            owner_worker_id=owner_worker_id,
            lease_expires_at=lease_expires_at,
            operation_kind=operation_kind,
            multitask_strategy=multitask_strategy,
            assistant_id=assistant_id,
            user_id=user_id,
            model_name=model_name,
            metadata=metadata,
            kwargs=kwargs,
            created_at=created_at,
            grace_seconds=grace_seconds,
            idempotency_key=idempotency_key,
            evidence_origin=evidence_origin,
            evidence_agent_id=evidence_agent_id,
            idempotency_request=idempotency_request,
        )

    async def put(self, run_id: str, *, thread_id: str, **kwargs: Any) -> None:
        if thread_id == self.slow_thread_id:
            self.slow_entered.set()
            await asyncio.sleep(self.delay_seconds)
        await super().put(run_id, thread_id=thread_id, **kwargs)


class RetryBackoffRunStore(MemoryRunStore):
    """Simulates transient SQLite lock errors forcing _call_store_with_retry sleep."""

    def __init__(self, slow_thread_id: str, fail_times: int = 2) -> None:
        super().__init__()
        self.slow_thread_id = slow_thread_id
        self.remaining_failures = fail_times
        self.retry_started = asyncio.Event()

    async def create_thread_operation_atomic(self, run_id: str, **kwargs: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        if kwargs["thread_id"] == self.slow_thread_id and self.remaining_failures > 0:
            self.remaining_failures -= 1
            self.retry_started.set()
            raise sqlite3.OperationalError("database is locked")
        return await super().create_thread_operation_atomic(run_id, **kwargs)


@pytest.mark.anyio
async def test_create_or_reject_other_thread_not_blocked_by_slow_store():
    """Thread B create_or_reject must finish in <20ms while Thread A awaits a 200ms store write."""
    store = SlowThreadRunStore(slow_thread_id="thread-a", delay_seconds=0.2)
    manager = RunManager(store=store)

    task_a = asyncio.create_task(manager.create_or_reject("thread-a"))
    await asyncio.wait_for(store.slow_entered.wait(), timeout=1.0)

    t0 = time.perf_counter()
    record_b = await manager.create_or_reject("thread-b")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    record_a = await task_a
    assert record_a.thread_id == "thread-a"
    assert record_b.thread_id == "thread-b"
    assert elapsed_ms < 20.0, f"Thread B create_or_reject was blocked for {elapsed_ms:.1f}ms by Thread A"


@pytest.mark.anyio
async def test_create_or_reject_same_thread_serialized_by_per_thread_lock():
    """Concurrent create_or_reject on the same thread must serialize and reject the second."""
    store = SlowThreadRunStore(slow_thread_id="thread-a", delay_seconds=0.1)
    manager = RunManager(store=store)

    task_1 = asyncio.create_task(manager.create_or_reject("thread-a"))
    await asyncio.wait_for(store.slow_entered.wait(), timeout=1.0)

    t0 = time.perf_counter()
    with pytest.raises(ConflictError):
        await manager.create_or_reject("thread-a", multitask_strategy="reject")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    record_1 = await task_1
    assert record_1.status == RunStatus.pending
    # Second caller must wait behind the per-thread admission lock rather than racing.
    assert elapsed_ms >= 50.0, f"Same-thread caller was not serialized (elapsed={elapsed_ms:.1f}ms)"
    assert len(await store.list_inflight()) == 1


@pytest.mark.anyio
async def test_create_or_reject_retry_sleep_does_not_block_other_thread():
    """Retry backoff asyncio.sleep on Thread A must not hold global _lock or stall Thread B."""
    store = RetryBackoffRunStore(slow_thread_id="thread-a", fail_times=2)
    manager = RunManager(
        store=store,
        persistence_retry_policy=PersistenceRetryPolicy(max_attempts=4, initial_delay=0.12, max_delay=0.2),
    )

    task_a = asyncio.create_task(manager.create_or_reject("thread-a"))
    await asyncio.wait_for(store.retry_started.wait(), timeout=1.0)

    t0 = time.perf_counter()
    record_b = await manager.create_or_reject("thread-b")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    record_a = await task_a
    assert record_a.thread_id == "thread-a"
    assert record_b.thread_id == "thread-b"
    assert elapsed_ms < 20.0, f"Thread B was blocked for {elapsed_ms:.1f}ms during Thread A retry sleep"


@pytest.mark.anyio
async def test_create_and_assembly_evidence_do_not_block_other_thread():
    """create() and record_assembly_evidence() must not hold global _lock across store I/O."""
    store = SlowThreadRunStore(slow_thread_id="thread-a", delay_seconds=0.15)
    manager = RunManager(store=store)

    task_a = asyncio.create_task(manager.create("thread-a"))
    await asyncio.wait_for(store.slow_entered.wait(), timeout=1.0)

    t0 = time.perf_counter()
    record_b = await manager.create("thread-b")
    elapsed_create_ms = (time.perf_counter() - t0) * 1000.0
    record_a = await task_a

    assert record_b.thread_id == "thread-b"
    assert elapsed_create_ms < 20.0, f"Thread B create() blocked for {elapsed_create_ms:.1f}ms"

    store.slow_entered.clear()
    ev_task = asyncio.create_task(
        manager.record_assembly_evidence(
            record_a.run_id,
            {"run_id": record_a.run_id, "thread_id": "thread-a", "origin": "test"},
        )
    )
    await asyncio.wait_for(store.slow_entered.wait(), timeout=1.0)

    t1 = time.perf_counter()
    record_c = await manager.create_or_reject("thread-c")
    elapsed_ev_ms = (time.perf_counter() - t1) * 1000.0
    await ev_task

    assert record_c.thread_id == "thread-c"
    assert elapsed_ev_ms < 20.0, f"Thread C create_or_reject() blocked for {elapsed_ev_ms:.1f}ms during assembly evidence write"

    # Cross-thread list_by_thread must also stay unblocked while another thread is creating.
    store.slow_entered.clear()
    slow_create = asyncio.create_task(manager.create("thread-a"))
    await asyncio.wait_for(store.slow_entered.wait(), timeout=1.0)
    t2 = time.perf_counter()
    other_runs = await manager.list_by_thread("thread-b")
    elapsed_list_ms = (time.perf_counter() - t2) * 1000.0
    await slow_create
    assert [r.run_id for r in other_runs] == [record_b.run_id]
    assert elapsed_list_ms < 20.0, f"Thread B list_by_thread() blocked for {elapsed_list_ms:.1f}ms during Thread A create"


def test_run_manager_global_lock_never_contains_await():
    """Guardrail: self._lock in RunManager must never span an await (AB-BA zero tolerance)."""
    manager_path = pathlib.Path(__file__).resolve().parents[3] / "packages" / "harness" / "deerflow" / "runtime" / "runs" / "manager.py"
    tree = ast.parse(manager_path.read_text(encoding="utf-8"))
    violations: list[tuple[int, int, list[int]]] = []

    class _Visitor(ast.NodeVisitor):
        def visit_AsyncWith(self, node: ast.AsyncWith) -> None:
            for item in node.items:
                if "self._lock" in ast.unparse(item.context_expr):
                    awaits = [child.lineno for child in ast.walk(node) if isinstance(child, (ast.Await, ast.AsyncFor)) or (isinstance(child, ast.AsyncWith) and child is not node)]
                    if awaits:
                        violations.append((node.lineno, node.end_lineno or node.lineno, awaits))
            self.generic_visit(node)

    _Visitor().visit(tree)
    assert violations == [], f"Found await(s) inside self._lock critical section(s): {violations}"


async def _make_sqlite_repo(tmp_path: pathlib.Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'runs_batch.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: RunRow.metadata.create_all(c, tables=[RunRow.__table__, RunChangeClockRow.__table__]))
    repo = RunRepository(async_sessionmaker(engine, expire_on_commit=False))
    return engine, repo


@pytest.mark.anyio
async def test_renew_leases_uses_single_batch_sql_update_for_five_runs(tmp_path: pathlib.Path):
    """_renew_leases renewing 5 active runs must issue exactly 1 SQL UPDATE on SQLite/PG."""
    engine, repo = await _make_sqlite_repo(tmp_path)
    update_statements: list[str] = []

    def _on_execute(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("UPDATE RUNS"):
            update_statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _on_execute)
    try:
        manager = RunManager(
            store=repo,
            worker_id="worker-batch",
            run_ownership_config=RunOwnershipConfig(heartbeat_enabled=True, lease_seconds=30, grace_seconds=0),
        )
        records = []
        for idx in range(5):
            rec = await manager.create_or_reject(f"thread-{idx}", user_id="u1")
            await manager.set_status(rec.run_id, RunStatus.running)
            records.append(rec)

        # Request durable cancel on one run to verify cancel_action propagates in batch.
        assert await repo.request_cancel(records[2].run_id, action="rollback") == "rollback"

        old_expiries = {rec.run_id: datetime.fromisoformat(rec.lease_expires_at) for rec in records}
        await asyncio.sleep(0.02)
        update_statements.clear()

        await manager._renew_leases()

        assert len(update_statements) == 1, f"Expected 1 batch UPDATE runs SQL, got {len(update_statements)}: {update_statements}"
        for rec in records:
            assert not rec.ownership_lost
            assert datetime.fromisoformat(rec.lease_expires_at) > old_expiries[rec.run_id]
            row = await repo.get(rec.run_id, user_id="u1")
            assert row is not None
            assert datetime.fromisoformat(row["lease_expires_at"]) > old_expiries[rec.run_id]

        assert records[2].abort_event.is_set()
        assert records[2].abort_action == "rollback"
        assert not records[0].abort_event.is_set()
        await manager.stop_heartbeat(timeout=0.5)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _on_execute)
        await engine.dispose()


@pytest.mark.anyio
@pytest.mark.parametrize("backend", ["memory", "sqlite"])
async def test_renew_leases_batch_store_contract(tmp_path: pathlib.Path, backend: str):
    """renew_leases_batch must enforce owner, status, live lease, allow_interrupted, and future target."""
    engine = None
    if backend == "sqlite":
        engine, store = await _make_sqlite_repo(tmp_path)
    else:
        store = MemoryRunStore()

    try:
        future_initial = (datetime.now(UTC) + timedelta(seconds=20)).isoformat()
        expired_initial = (datetime.now(UTC) - timedelta(seconds=5)).isoformat()
        new_expiry = (datetime.now(UTC) + timedelta(seconds=60)).isoformat()

        await store.put("r-active", thread_id="t1", user_id="u1", status="running", owner_worker_id="w1", lease_expires_at=future_initial)
        await store.put("r-cancel", thread_id="t2", user_id="u1", status="pending", owner_worker_id="w1", lease_expires_at=future_initial)
        await store.request_cancel("r-cancel", action="interrupt")
        await store.put("r-other", thread_id="t3", user_id="u1", status="running", owner_worker_id="w2", lease_expires_at=future_initial)
        await store.put("r-expired", thread_id="t4", user_id="u1", status="running", owner_worker_id="w1", lease_expires_at=expired_initial)
        await store.put("r-done", thread_id="t5", user_id="u1", status="success", owner_worker_id="w1", lease_expires_at=future_initial)
        await store.put("r-interrupted", thread_id="t6", user_id="u1", status="interrupted", owner_worker_id="w1", lease_expires_at=future_initial)

        # Empty input is a safe no-op.
        assert await store.renew_leases_batch([], "w1", new_expiry) == {}

        # Expired target timestamp must reject all rows.
        past_target = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
        assert await store.renew_leases_batch(["r-active"], "w1", past_target) == {}

        # Normal active batch.
        renewed = await store.renew_leases_batch(
            ["r-active", "r-cancel", "r-other", "r-expired", "r-done", "r-interrupted", "r-missing"],
            "w1",
            new_expiry,
        )
        assert set(renewed.keys()) == {"r-active", "r-cancel"}
        assert renewed["r-active"] == LeaseRenewal(renewed=True, cancel_action=None)
        assert renewed["r-cancel"] == LeaseRenewal(renewed=True, cancel_action="interrupt")

        # Interrupted run requires allow_interrupted=True.
        renewed_interrupted = await store.renew_leases_batch(
            ["r-interrupted", "r-done", "r-other"],
            "w1",
            new_expiry,
            allow_interrupted=True,
        )
        assert set(renewed_interrupted.keys()) == {"r-interrupted"}
        assert renewed_interrupted["r-interrupted"].renewed is True
    finally:
        if engine is not None:
            await engine.dispose()


@pytest.mark.anyio
async def test_renew_leases_batch_preserves_terminal_barrier_and_fencing(tmp_path: pathlib.Path):
    """Batch renewal preserves terminal_commit_pending, rollback allow_interrupted, and peer-loss fencing."""
    engine, repo = await _make_sqlite_repo(tmp_path)
    try:
        manager = RunManager(
            store=repo,
            worker_id="w1",
            run_ownership_config=RunOwnershipConfig(heartbeat_enabled=True, lease_seconds=30, grace_seconds=0),
        )
        # 1. Staged terminal run (still active in store, terminal_commit_pending=True)
        staged_rec = await manager.create_or_reject("t-staged", user_id="u1")
        staged_rec.terminal_commit_pending = True
        await manager.set_status(staged_rec.run_id, RunStatus.success, persist=False)

        # 2. Active run whose store row was externally terminalized -> must be fenced
        lost_rec = await manager.create_or_reject("t-lost", user_id="u1")
        assert (await repo.finalize_if_not_cancelled(lost_rec.run_id, status="success", owner_worker_id="w1")).finalized

        # 3. Rollback-pending interrupted run -> renewed via allow_interrupted=True batch
        rb_rec = await manager.create_or_reject("t-rb", user_id="u1")
        await manager.set_status(rb_rec.run_id, RunStatus.running)
        release_rollback = asyncio.Event()

        async def _rollback_worker() -> None:
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                await release_rollback.wait()

        rb_rec.task = asyncio.create_task(_rollback_worker())
        try:
            replacement = await manager.create_or_reject("t-rb", user_id="u1", multitask_strategy="rollback")
            assert rb_rec.rollback_finalization_pending
            assert rb_rec.terminal_commit_proof == TerminalCommitProof(RunStatus.interrupted, "Cancelled by newer run", None, None)

            old_staged = datetime.fromisoformat(staged_rec.lease_expires_at)
            old_rb = datetime.fromisoformat(rb_rec.lease_expires_at)
            await asyncio.sleep(0.02)

            await manager._renew_leases()

            assert not staged_rec.ownership_lost
            assert datetime.fromisoformat(staged_rec.lease_expires_at) > old_staged
            assert lost_rec.ownership_lost
            assert not rb_rec.ownership_lost
            assert datetime.fromisoformat(rb_rec.lease_expires_at) > old_rb
            assert not replacement.ownership_lost
        finally:
            release_rollback.set()
            await rb_rec.task
        await manager.stop_heartbeat(timeout=0.5)
    finally:
        await engine.dispose()


class LegacyNoBatchRunStore(RunStore):
    """Minimal mock RunStore that does NOT implement renew_leases_batch."""

    def __init__(self) -> None:
        self._delegate = MemoryRunStore()
        self.renew_lease_calls: list[str] = []

    async def put(self, run_id: str, **kwargs: Any) -> None:
        await self._delegate.put(run_id, **kwargs)

    async def get(self, run_id: str, *, user_id: str | None = None) -> dict[str, Any] | None:
        return await self._delegate.get(run_id, user_id=user_id)

    async def list_by_thread(self, thread_id: str, **kwargs: Any) -> list[dict[str, Any]]:
        return await self._delegate.list_by_thread(thread_id, **kwargs)

    async def update_status(self, run_id: str, status: str, **kwargs: Any) -> bool | None:
        return await self._delegate.update_status(run_id, status, **kwargs)

    async def start_run(self, run_id: str) -> bool:
        return await self._delegate.start_run(run_id)

    async def delete(self, run_id: str) -> None:
        await self._delegate.delete(run_id)

    async def update_model_name(self, run_id: str, model_name: str | None) -> None:
        await self._delegate.update_model_name(run_id, model_name)

    async def update_run_completion(self, run_id: str, **kwargs: Any) -> bool | None:
        return await self._delegate.update_run_completion(run_id, **kwargs)

    async def list_pending(self, *, before: str | None = None) -> list[dict[str, Any]]:
        return await self._delegate.list_pending(before=before)

    async def list_inflight(self, *, before: str | None = None) -> list[dict[str, Any]]:
        return await self._delegate.list_inflight(before=before)

    async def aggregate_tokens_by_thread(self, thread_id: str, **kwargs: Any) -> dict[str, Any]:
        return await self._delegate.aggregate_tokens_by_thread(thread_id, **kwargs)

    async def update_lease(self, run_id: str, *, owner_worker_id: str, lease_expires_at: str, allow_interrupted: bool = False) -> bool:
        return await self._delegate.update_lease(
            run_id,
            owner_worker_id=owner_worker_id,
            lease_expires_at=lease_expires_at,
            allow_interrupted=allow_interrupted,
        )

    async def renew_lease(self, run_id: str, *, owner_worker_id: str, lease_expires_at: str, allow_interrupted: bool = False) -> LeaseRenewal:
        self.renew_lease_calls.append(run_id)
        return await self._delegate.renew_lease(
            run_id,
            owner_worker_id=owner_worker_id,
            lease_expires_at=lease_expires_at,
            allow_interrupted=allow_interrupted,
        )

    async def claim_for_takeover(self, run_id: str, **kwargs: Any) -> bool:
        return await self._delegate.claim_for_takeover(run_id, **kwargs)

    async def list_inflight_with_expired_lease(self, **kwargs: Any) -> list[dict[str, Any]]:
        return await self._delegate.list_inflight_with_expired_lease(**kwargs)

    async def create_thread_operation_atomic(self, run_id: str, **kwargs: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        return await self._delegate.create_thread_operation_atomic(run_id, **kwargs)


@pytest.mark.anyio
async def test_renew_leases_falls_back_when_store_has_no_batch_method():
    """Stores without renew_leases_batch must seamlessly fall back to per-run renew_lease."""
    store = LegacyNoBatchRunStore()
    manager = RunManager(
        store=store,
        worker_id="w-fallback",
        run_ownership_config=RunOwnershipConfig(heartbeat_enabled=True, lease_seconds=30, grace_seconds=0),
    )
    records = [await manager.create_or_reject(f"t-{i}") for i in range(5)]
    await manager._renew_leases()

    assert set(store.renew_lease_calls) == {rec.run_id for rec in records}
    assert all(not rec.ownership_lost for rec in records)
    await manager.stop_heartbeat(timeout=0.5)
