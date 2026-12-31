from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agentplatform.workflows.v2.store import WorkflowConcurrencyExceeded, WorkflowV2Store
from deerflow.persistence.base import Base
from deerflow.persistence.models.workflow_v2 import WorkflowCommandRow, WorkflowDefinitionVersionRow, WorkflowLeaseAuditRow, WorkflowTaskRow, WorkflowV2RunRow


@pytest_asyncio.fixture
async def store_factory(tmp_path) -> AsyncIterator[async_sessionmaker]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'store.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


class _Context:
    def __init__(self, session):
        self.session = session

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *args):
        return False


@pytest.mark.asyncio
async def test_append_event_uses_run_local_monotonic_sequence() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = 4
    session.execute.return_value = result
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    event = await store.append_event("run-1", "node_started", {"node_id": "a"})

    assert event.seq == 4
    assert event.event_type == "node_started"
    session.add.assert_called_once()
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_append_event_reserves_its_sequence_in_the_database() -> None:
    """Concurrent workers must not derive the next sequence from a stale read."""
    session = AsyncMock()
    session.add = MagicMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = 1
    session.execute.return_value = result
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    await store.append_event("run-1", "node_started", {"node_id": "a"})

    statement = session.execute.await_args_list[0].args[0]
    assert "UPDATE workflow_v2_runs" in str(statement)


@pytest.mark.asyncio
async def test_create_run_starts_queued_and_never_embeds_yaml() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    run = await store.create_run("run-1", "approval", 2, {"request": "x"}, "user-1")

    assert isinstance(run, WorkflowV2RunRow)
    assert run.status == "queued"
    assert run.definition_version == 2
    assert not hasattr(run, "workflow_yaml")
    session.add.assert_called()


@pytest.mark.asyncio
async def test_concurrency_rejection_raises_the_typed_exception() -> None:
    """并发超限按专用异常类型抛出（仍是 RuntimeError 子类，消息不变）。"""

    session = AsyncMock()
    count = MagicMock()
    count.scalar_one.return_value = 1
    session.execute.return_value = count
    session.add = MagicMock()
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    with pytest.raises(WorkflowConcurrencyExceeded, match="workflow_user_concurrency_exceeded") as excinfo:
        await store.create_run(
            "run-1",
            "approval",
            2,
            {},
            "user-1",
            user_concurrency=1,
        )

    assert isinstance(excinfo.value, RuntimeError)
    assert str(excinfo.value) == "workflow_user_concurrency_exceeded"


@pytest.mark.asyncio
async def test_create_run_rejects_user_concurrency_limit() -> None:
    session = AsyncMock()
    count = MagicMock()
    count.scalar_one.return_value = 3
    session.execute.return_value = count
    session.add = MagicMock()
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    with pytest.raises(RuntimeError, match="workflow_user_concurrency_exceeded"):
        await store.create_run(
            "run-1",
            "approval",
            2,
            {},
            "user-1",
            department_id="dept-1",
            user_concurrency=3,
            department_concurrency=10,
        )


@pytest.mark.asyncio
async def test_list_latest_definitions_returns_latest_version_per_workflow_with_sql_paging(
    store_factory,
) -> None:
    """Pagination and totals are computed in SQL, not by loading every
    definition version into memory (report 02-M4)."""
    store = WorkflowV2Store(store_factory)
    for name in ("alpha", "beta"):
        for version in (1, 2, 3):
            await store.save_definition(name, {"name": name, "version": version}, f"hash-{name}-{version}", "user-1")

    full, total = await store.list_latest_definitions(limit=10, offset=0)
    page, total_paged = await store.list_latest_definitions(limit=1, offset=1)

    assert total == total_paged == 2
    assert [(row.workflow_name, row.version) for row in full] == [("alpha", 3), ("beta", 3)]
    assert [(row.workflow_name, row.version) for row in page] == [("beta", 3)]


@pytest.mark.asyncio
async def test_list_runs_paginates_in_sql_with_total(store_factory) -> None:
    """Run listing slices in SQL and reports the full total (report 02-M4)."""
    store = WorkflowV2Store(store_factory)
    for index in range(5):
        await store.create_run(f"run-{index}", "approval", 1, {}, "user-1")
    await store.create_run("run-other", "approval", 1, {}, "user-2")

    full, total = await store.list_runs("approval", limit=50)
    page, total_paged = await store.list_runs("approval", limit=2, offset=2)
    mine, total_mine = await store.list_runs("approval", limit=50, created_by="user-1")

    assert total == total_paged == 6
    assert total_mine == 5
    ordered = [row.run_id for row in full]
    assert [row.run_id for row in page] == ordered[2:4]
    assert set(row.run_id for row in mine) == {f"run-{index}" for index in range(5)}


@pytest.mark.asyncio
async def test_save_definition_creates_an_immutable_version() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    result = MagicMock()
    result.scalar_one.return_value = 2
    session.execute.return_value = result
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    version = await store.save_definition("approval", {"schema_version": 2}, "hash", "user-1")

    assert isinstance(version, WorkflowDefinitionVersionRow)
    assert version.version == 3
    assert version.definition == {"schema_version": 2}


@pytest.mark.asyncio
async def test_delete_definition_targets_the_workflow_name() -> None:
    session = AsyncMock()
    result = MagicMock()
    result.rowcount = 3
    session.execute.return_value = result
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    deleted = await store.delete_definition("approval")

    assert deleted == 3
    statement = session.execute.await_args_list[0].args[0]
    assert "DELETE FROM workflow_definition_versions" in str(statement)
    assert "workflow_name" in str(statement)
    assert "approval" in list(statement.compile().params.values())
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_delete_definition_returns_zero_for_unmatched_rows() -> None:
    session = AsyncMock()
    result = MagicMock()
    result.rowcount = 0
    session.execute.return_value = result
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    assert await store.delete_definition("missing") == 0
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_worker_claim_ignores_terminal_tasks() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    result = MagicMock()
    result.scalar_one_or_none.return_value = None
    session.execute.return_value = result
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    assert await store.claim_next_task("worker-1") is None


@pytest.mark.asyncio
async def test_command_id_cannot_be_reused_for_another_run() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    existing = WorkflowCommandRow(command_id="cmd-1", run_id="run-other", command_type="cancel", payload={}, created_by="u")
    result = MagicMock()
    result.scalar_one_or_none.return_value = existing
    session.execute.return_value = result
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    with pytest.raises(ValueError, match="already belongs to run-other"):
        await store.submit_command("cmd-1", "run-1", "resume", {}, "u")


@pytest.mark.asyncio
async def test_reusing_command_id_for_same_run_is_idempotent() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    existing = WorkflowCommandRow(command_id="cmd-1", run_id="run-1", command_type="resume", payload={"approved": True}, created_by="u")
    result = MagicMock()
    result.scalar_one_or_none.return_value = existing
    session.execute.return_value = result
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    returned = await store.submit_command("cmd-1", "run-1", "resume", {"approved": False}, "other-user")

    assert returned is existing
    session.add.assert_not_called()
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_finish_task_transitions_run_and_releases_lease() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    leased_task = MagicMock(attempts=2)
    leased_task_result = MagicMock()
    leased_task_result.scalar_one_or_none.return_value = leased_task
    task_result = MagicMock()
    task_result.scalar_one_or_none.return_value = "run-1"
    session.execute.side_effect = [leased_task_result, task_result, MagicMock()]
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    assert await store.finish_task("task-1", "failed", "adapter failed", "worker-1") is True

    assert session.execute.await_count == 3
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_resume_command_revives_failed_task() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    task = MagicMock(spec=WorkflowTaskRow, status="failed", attempts=3, run_id="run-1", cancel_requested=False)
    run = MagicMock(spec=WorkflowV2RunRow, run_id="run-1", status="failed", error="workflow_max_attempts_exceeded")
    command_result = MagicMock()
    command_result.scalar_one_or_none.return_value = None
    task_result = MagicMock()
    task_result.scalar_one_or_none.return_value = task
    run_result = MagicMock()
    run_result.scalar_one_or_none.return_value = run
    session.execute.side_effect = [command_result, task_result, run_result]
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    await store.submit_command("cmd-1", "run-1", "resume", {}, "u")

    assert task.status == "queued"
    assert task.attempts == 0
    assert task.resume_command_id == "cmd-1"
    assert run.status == "queued"
    assert run.error is None
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_resume_command_does_not_reset_attempts_for_paused_task() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    task = MagicMock(spec=WorkflowTaskRow, status="paused", attempts=1, run_id="run-1", cancel_requested=False)
    run = MagicMock(spec=WorkflowV2RunRow, run_id="run-1", status="paused", error=None)
    command_result = MagicMock()
    command_result.scalar_one_or_none.return_value = None
    task_result = MagicMock()
    task_result.scalar_one_or_none.return_value = task
    run_result = MagicMock()
    run_result.scalar_one_or_none.return_value = run
    session.execute.side_effect = [command_result, task_result, run_result]
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    await store.submit_command("cmd-1", "run-1", "resume", {}, "u")

    assert task.status == "queued"
    assert task.attempts == 1
    assert run.status == "queued"
    session.commit.assert_awaited_once()


def test_workflow_tasks_include_an_expiring_lease() -> None:
    from deerflow.persistence.models.workflow_v2 import WorkflowTaskRow

    assert "lease_expires_at" in WorkflowTaskRow.__table__.columns


@pytest.mark.asyncio
async def test_renew_lease_rejects_an_expired_or_foreign_holder() -> None:
    session = AsyncMock()
    result = MagicMock()
    result.rowcount = 0
    session.execute.return_value = result
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    renewed = await store.renew_lease(
        "task-1",
        "worker-1",
        now=datetime.now(UTC),
        lease_seconds=30,
    )

    assert renewed is False
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_stale_worker_cannot_persist_snapshot_after_lease_takeover() -> None:
    """A worker that no longer owns the lease must not overwrite recovery state."""
    session = AsyncMock()
    result = MagicMock()
    result.rowcount = 0
    session.execute.return_value = result
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    persisted = await store.update_snapshot(
        "run-1",
        {"outputs": {"old": "value"}},
        worker_id="worker-1",
    )

    assert persisted is False
    session.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_finish_task_uses_compare_and_set_lease_ownership() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    leased_task = MagicMock(attempts=1)
    leased_task_result = MagicMock()
    leased_task_result.scalar_one_or_none.return_value = leased_task
    result = MagicMock()
    result.scalar_one_or_none.return_value = "run-1"
    session.execute.side_effect = [leased_task_result, result, MagicMock()]
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    await store.finish_task("task-1", "completed", None, "worker-1")

    statement = session.execute.await_args_list[1].args[0]
    assert "UPDATE workflow_tasks" in str(statement)


@pytest.mark.asyncio
async def test_fresh_claim_increments_attempts() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    task = MagicMock(
        spec=WorkflowTaskRow,
        task_id="task-1",
        run_id="run-1",
        status="queued",
        attempts=2,
        lease_owner=None,
        resume_command_id=None,
        cancel_requested=False,
    )
    task_result = MagicMock()
    task_result.scalar_one_or_none.return_value = task
    run_result = MagicMock()
    run_result.scalar_one_or_none.return_value = MagicMock(spec=WorkflowV2RunRow, run_id="run-1", status="queued")

    def execute_stub(statement, *args, **kwargs):
        if "workflow_v2_runs" in str(statement):
            return run_result
        return task_result

    session.execute.side_effect = execute_stub
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    claimed = await store.claim_next_task("worker-1", max_attempts=3)

    assert claimed is task
    assert task.attempts == 3
    task_result.delete.assert_not_called()


@pytest.mark.asyncio
async def test_resumed_task_claim_does_not_increment_attempts() -> None:
    """The immediate execution of an operator resume is free: it never consumes
    the attempt budget, so pausing again cannot exhaust max_attempts."""
    session = AsyncMock()
    session.add = MagicMock()
    task = MagicMock(
        spec=WorkflowTaskRow,
        task_id="task-1",
        run_id="run-1",
        status="queued",
        attempts=3,
        lease_owner=None,
        resume_command_id="cmd-1",
        cancel_requested=False,
    )
    task_result = MagicMock()
    task_result.scalar_one_or_none.return_value = task
    run_result = MagicMock()
    run_result.scalar_one_or_none.return_value = MagicMock(spec=WorkflowV2RunRow, run_id="run-1", status="queued")

    def execute_stub(statement, *args, **kwargs):
        if "workflow_v2_runs" in str(statement):
            return run_result
        return task_result

    session.execute.side_effect = execute_stub
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    claimed = await store.claim_next_task("worker-1", max_attempts=3)

    assert claimed is task
    assert task.attempts == 3
    assert task.resume_command_id == "cmd-1"


@pytest.mark.asyncio
async def test_resume_exemption_is_bounded_to_the_pending_resume_command() -> None:
    """The attempt exemption only lasts as long as the resume command is
    pending. After the worker consumes it (clear_resume_command), the next
    claim must count an attempt again, so a second pause cannot burn the
    budget for free."""
    session = AsyncMock()
    session.add = MagicMock()
    task = MagicMock(
        spec=WorkflowTaskRow,
        task_id="task-1",
        run_id="run-1",
        status="queued",
        attempts=3,
        lease_owner=None,
        resume_command_id="cmd-1",
        cancel_requested=False,
    )
    task_result = MagicMock()
    task_result.scalar_one_or_none.return_value = task
    run_result = MagicMock()
    run_result.scalar_one_or_none.return_value = MagicMock(spec=WorkflowV2RunRow, run_id="run-1", status="queued")

    def execute_stub(statement, *args, **kwargs):
        if "workflow_v2_runs" in str(statement):
            return run_result
        return task_result

    session.execute.side_effect = execute_stub
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    claimed = await store.claim_next_task("worker-1", max_attempts=5)
    assert claimed is task
    assert task.attempts == 3, "the pending resume command must exempt the claim"

    # The production worker consumes the command right after the resume
    # execution starts (workflow_process.py clears resume_command_id).
    task.resume_command_id = None
    session.execute.side_effect = execute_stub

    claimed_again = await store.claim_next_task("worker-1", max_attempts=5)
    assert claimed_again is task
    assert task.attempts == 4, "after the command is consumed the budget resumes"


@pytest.mark.asyncio
async def test_max_attempts_kill_persists_failure_and_notifies_sink() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    task = MagicMock(
        spec=WorkflowTaskRow,
        task_id="task-1",
        run_id="run-1",
        status="queued",
        attempts=3,
        lease_owner=None,
        resume_command_id=None,
        cancel_requested=False,
    )
    task_result = MagicMock()
    task_result.scalar_one_or_none.return_value = task
    run = MagicMock(spec=WorkflowV2RunRow, run_id="run-1", status="queued", event_seq=4)
    run_result = MagicMock()
    run_result.scalar_one_or_none.return_value = run

    def execute_stub(statement, *args, **kwargs):
        if "workflow_v2_runs" in str(statement):
            return run_result
        return task_result

    session.execute.side_effect = execute_stub
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))
    notified: list[tuple[str, str]] = []

    async def sink(run_row, event_row):
        notified.append((run_row.run_id, event_row.event_type))

    store.event_sink = sink

    assert await store.claim_next_task("worker-1", max_attempts=3) is None

    assert task.status == "failed"
    assert run.status == "failed"
    assert run.error == "工作流执行失败：重试次数已达上限"
    assert notified == [("run-1", "run_failed")]
    session.commit.assert_awaited()


@pytest.mark.asyncio
async def test_clear_resume_command_consumes_the_intent() -> None:
    session = AsyncMock()
    session.execute.return_value = MagicMock()
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    await store.clear_resume_command("task-1")

    statement = session.execute.await_args.args[0]
    assert "UPDATE workflow_tasks" in str(statement)
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_claim_next_task_postgresql_uses_skip_locked_and_repeats_claim_scope() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    session.bind.dialect.name = "postgresql"
    task = MagicMock(
        spec=WorkflowTaskRow,
        task_id="task-1",
        run_id="run-1",
        status="queued",
        attempts=0,
        lease_owner=None,
        resume_command_id=None,
        cancel_requested=False,
    )
    task_result = MagicMock()
    task_result.scalar_one_or_none.return_value = task
    run_result = MagicMock()
    run_result.scalar_one_or_none.return_value = MagicMock(spec=WorkflowV2RunRow, run_id="run-1", status="queued")
    probe_result = MagicMock()
    probe_result.first.return_value = SimpleNamespace(task_id="task-1", lease_owner=None)
    statements: list = []

    def execute_stub(statement, *args, **kwargs):
        statements.append(statement)
        rendered = str(statement)
        if rendered.startswith("SELECT") and "workflow_tasks" in rendered:
            return probe_result
        if "workflow_v2_runs" in rendered:
            return run_result
        return task_result

    session.execute.side_effect = execute_stub
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    claimed = await store.claim_next_task("worker-1")

    assert claimed is task
    assert task.attempts == 1
    candidate_sql = str(statements[0].compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert candidate_sql.startswith("SELECT")
    assert "FOR UPDATE SKIP LOCKED" in candidate_sql
    update_statements = [statement for statement in statements if str(statement).startswith("UPDATE")]
    assert len(update_statements) == 1
    update_sql = str(update_statements[0].compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    # Defense in depth: the outer UPDATE re-checks the claim scope (queued, or
    # running with an expired lease) instead of trusting the candidate pick.
    assert "workflow_tasks.status = 'queued'" in update_sql
    assert "workflow_tasks.lease_expires_at <" in update_sql
    assert not any(str(statement).strip().upper().startswith("BEGIN") for statement in statements)


@pytest.mark.asyncio
async def test_claim_next_task_sqlite_issues_begin_immediate_before_first_select() -> None:
    session = AsyncMock()
    session.add = MagicMock()
    session.bind.dialect.name = "sqlite"
    task = MagicMock(
        spec=WorkflowTaskRow,
        task_id="task-1",
        run_id="run-1",
        status="queued",
        attempts=0,
        lease_owner=None,
        resume_command_id=None,
        cancel_requested=False,
    )
    task_result = MagicMock()
    task_result.scalar_one_or_none.return_value = task
    run_result = MagicMock()
    run_result.scalar_one_or_none.return_value = MagicMock(spec=WorkflowV2RunRow, run_id="run-1", status="queued")
    probe_result = MagicMock()
    probe_result.first.return_value = SimpleNamespace(task_id="task-1", lease_owner=None)
    statements: list = []

    def execute_stub(statement, *args, **kwargs):
        statements.append(statement)
        rendered = str(statement)
        if rendered.strip().upper() == "BEGIN IMMEDIATE":
            return MagicMock()
        if rendered.startswith("SELECT") and "workflow_tasks" in rendered:
            return probe_result
        if "workflow_v2_runs" in rendered:
            return run_result
        return task_result

    session.execute.side_effect = execute_stub
    store = WorkflowV2Store(MagicMock(return_value=_Context(session)))

    claimed = await store.claim_next_task("worker-1")

    assert claimed is task
    assert str(statements[0]).strip().upper() == "BEGIN IMMEDIATE"
    assert len(statements) > 1
    assert str(statements[1]).startswith("SELECT")


@pytest.mark.asyncio
async def test_claim_next_task_sqlite_concurrent_claims_have_exactly_one_winner(store_factory) -> None:
    store = WorkflowV2Store(store_factory)
    await store.create_run("run-single", "approval", 1, {}, "user-1")

    claims = await asyncio.gather(store.claim_next_task("worker-a"), store.claim_next_task("worker-b"))

    winners = [claim for claim in claims if claim is not None]
    assert len(winners) == 1
    assert winners[0].lease_owner in {"worker-a", "worker-b"}
    assert winners[0].attempts == 1
    async with store_factory() as session:
        audits = list((await session.execute(select(WorkflowLeaseAuditRow))).scalars())
    assert len(audits) == 1
    assert audits[0].event_type == "claimed"
    assert audits[0].worker_id == winners[0].lease_owner
