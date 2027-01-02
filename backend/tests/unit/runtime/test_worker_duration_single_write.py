from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from _router_auth_helpers import make_authed_test_app
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langgraph.checkpoint.base import empty_checkpoint, uuid6
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore

import deerflow.runtime.runs.worker as worker_module
from app.gateway.routers import threads as threads_router
from deerflow.persistence.thread_meta.memory import THREADS_NS, MemoryThreadMetaStore
from deerflow.runtime.events.store.memory import MemoryRunEventStore
from deerflow.runtime.journal import RunJournal
from deerflow.runtime.runs.manager import RunManager, RunStartOutcome
from deerflow.runtime.runs.schemas import RunStatus
from deerflow.runtime.runs.worker import RUN_MESSAGE_IDS_METADATA_KEY, RunContext, run_agent


class _PermissiveThreadMetaStore(MemoryThreadMetaStore):
    async def _get_owned_record(self, thread_id, user_id, method_name):  # type: ignore[override]
        item = await self._store.aget(THREADS_NS, thread_id)
        return dict(item.value) if item is not None else None

    async def check_access(self, thread_id, user_id, *, require_existing=False):  # type: ignore[override]
        item = await self._store.aget(THREADS_NS, thread_id)
        if item is None:
            return not require_existing
        return True


class _TrackingSaver(InMemorySaver):
    def __init__(self) -> None:
        super().__init__()
        self.put_writes_keys: list[list[str]] = []

    async def aput(self, config, checkpoint, metadata, new_versions):
        writes = metadata.get("writes") if isinstance(metadata, dict) else None
        self.put_writes_keys.append(sorted(writes.keys()) if isinstance(writes, dict) else [])
        return await super().aput(config, checkpoint, metadata, new_versions)


class _SpyRunManager:
    def __init__(self) -> None:
        self.reservations: list[tuple[str, dict]] = []
        self.list_calls: int = 0

    async def list_by_thread(self, _thread_id: str, *, user_id=None, limit: int = 100) -> list:
        self.list_calls += 1
        return []

    async def get(self, _run_id: str, *, user_id=None):
        return None

    @asynccontextmanager
    async def reserve_thread_operation(self, thread_id: str, **kwargs):
        self.reservations.append((thread_id, kwargs))
        yield


def _build_history_app(checkpointer: InMemorySaver) -> tuple[object, _SpyRunManager]:
    app = make_authed_test_app()
    store = InMemoryStore()
    run_mgr = _SpyRunManager()
    app.state.store = store
    app.state.checkpointer = checkpointer
    app.state.run_manager = run_mgr
    app.state.thread_store = _PermissiveThreadMetaStore(store)
    app.include_router(threads_router.router)
    return app, run_mgr


class _CheckpointBackedAgent:
    """Minimal compiled-graph double supporting aget_state for rollback capture."""

    def __init__(self, checkpointer: InMemorySaver) -> None:
        self.checkpointer = checkpointer

    async def aget_state(self, config: dict):
        ckpt_tuple = await self.checkpointer.aget_tuple(config)
        if ckpt_tuple is None:
            return SimpleNamespace(config={"configurable": {}}, values={}, parent_config=None, metadata={}, next=(), tasks=())
        return SimpleNamespace(
            config=ckpt_tuple.config,
            values=dict(ckpt_tuple.checkpoint.get("channel_values", {})),
            parent_config=ckpt_tuple.parent_config,
            metadata=dict(ckpt_tuple.metadata or {}),
            next=(),
            tasks=(),
        )


async def _write_turn_checkpoint(
    checkpointer: InMemorySaver,
    *,
    thread_id: str,
    messages: list[object],
    step: int,
    parent_tuple=None,
) -> None:
    checkpoint = empty_checkpoint()
    checkpoint["id"] = str(uuid6())
    checkpoint["channel_values"] = {"messages": list(messages)}
    checkpoint["channel_versions"] = {"messages": step}
    config = parent_tuple.config if parent_tuple is not None else {"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}
    metadata = dict(parent_tuple.metadata) if parent_tuple is not None and isinstance(parent_tuple.metadata, dict) else {}
    metadata.update({"step": step, "source": "loop", "writes": {"model": {"messages": list(messages)}}, "parents": {}})
    await checkpointer.aput(config, checkpoint, metadata, {"messages": step})


def test_worker_does_not_define_terminal_cycle_collection_scheduler() -> None:
    """Periodic stop-the-world gc.collect() scheduling must be removed."""
    assert not hasattr(worker_module, "_TERMINAL_CYCLE_COLLECTION_INTERVAL_SECONDS")
    assert not hasattr(worker_module, "_schedule_terminal_cycle_collection")


@pytest.mark.anyio
async def test_run_agent_does_not_schedule_gc_collect_and_still_releases_references(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Completed runs must not schedule gc.collect(), while still dropping graph references."""
    import gc

    run_manager = RunManager()
    record = await run_manager.create("thread-no-gc-schedule")
    bridge = SimpleNamespace(
        publish=AsyncMock(),
        publish_end=AsyncMock(),
        cleanup=AsyncMock(),
    )
    gc_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
    monkeypatch.setattr(gc, "collect", lambda *args, **kwargs: gc_calls.append((args, kwargs)) or 0)

    loop = asyncio.get_running_loop()
    original_call_later = loop.call_later
    scheduled_callbacks: list[object] = []

    def tracking_call_later(delay, callback, *args, **kwargs):
        scheduled_callbacks.append(callback)
        return original_call_later(delay, callback, *args, **kwargs)

    monkeypatch.setattr(loop, "call_later", tracking_call_later)

    captured: dict[str, object] = {}

    class DummyAgent:
        async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
            del graph_input, stream_mode, subgraphs
            callbacks = (config or {}).get("callbacks") or []
            captured["journal"] = next(cb for cb in callbacks if isinstance(cb, RunJournal))
            yield {"messages": []}

    config: dict[str, object] = {}
    await run_agent(
        bridge,
        run_manager,
        record,
        ctx=RunContext(checkpointer=None, event_store=MemoryRunEventStore()),
        agent_factory=lambda **_kwargs: DummyAgent(),
        graph_input={},
        config=config,
    )
    await asyncio.sleep(0)

    assert gc_calls == []
    assert not any("_start_collection" in getattr(cb, "__name__", "") for cb in scheduled_callbacks)
    # Explicit reference cleanup must remain intact.
    assert "__pregel_runtime" not in config.get("configurable", {})
    assert captured["journal"] not in (config.get("callbacks") or [])


@pytest.mark.anyio
async def test_run_agent_single_write_persists_durations_and_message_run_ids_with_zero_history_backfill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """run_agent writes durations + message_run_ids together; first history open triggers 0 backfills."""
    checkpointer = _TrackingSaver()
    run_manager = RunManager()
    thread_id = "thread-single-write"
    record = await run_manager.create(thread_id)
    record.created_at = "2026-07-05T00:00:00+00:00"
    record.updated_at = "2026-07-05T00:00:05+00:00"

    async def try_start(_run_id: str) -> RunStartOutcome:
        record.status = RunStatus.running
        return RunStartOutcome.started

    async def set_status(_run_id: str, status: RunStatus, **_kwargs) -> None:
        record.status = status

    monkeypatch.setattr(run_manager, "try_start", try_start)
    monkeypatch.setattr(run_manager, "set_status", set_status)

    turn_messages = [
        HumanMessage(id="human-1", content="Question", additional_kwargs={"run_id": record.run_id}),
        AIMessage(id="ai-1", content="Tool call step"),
        AIMessage(id="ai-2", content="Final answer"),
    ]

    class DummyAgent(_CheckpointBackedAgent):
        async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
            del graph_input, config, stream_mode, subgraphs
            await _write_turn_checkpoint(checkpointer, thread_id=thread_id, messages=turn_messages, step=1)
            yield {"messages": turn_messages}

    await run_agent(
        SimpleNamespace(publish=AsyncMock(), publish_end=AsyncMock(), cleanup=AsyncMock()),
        run_manager,
        record,
        ctx=RunContext(checkpointer=checkpointer),
        agent_factory=lambda **_kwargs: DummyAgent(checkpointer),
        graph_input={"messages": [turn_messages[0]]},
        config={},
    )

    duration_writes = [keys for keys in checkpointer.put_writes_keys if "runtime_run_duration" in keys]
    assert len(duration_writes) == 1

    head_after_run = await checkpointer.aget_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}})
    assert head_after_run is not None
    assert head_after_run.metadata["run_durations"] == {record.run_id: 5}
    assert head_after_run.metadata.get(RUN_MESSAGE_IDS_METADATA_KEY) == {
        "ai-1": record.run_id,
        "ai-2": record.run_id,
    }

    # First history read must trigger 0 event lookups, 0 run-manager queries, and 0 secondary writes.
    app, spy_run_mgr = _build_history_app(checkpointer)
    event_lookup_spy = AsyncMock(return_value={})
    app.state.run_event_store = SimpleNamespace(find_latest_ai_message_run_ids=event_lookup_spy)

    persist_spy = AsyncMock(wraps=worker_module.persist_run_history_metadata)
    monkeypatch.setattr(worker_module, "persist_run_history_metadata", persist_spy)

    with TestClient(app) as client:
        response = client.post(f"/api/threads/{thread_id}/history", json={"limit": 10})

    assert response.status_code == 200, response.text
    history_messages = response.json()[0]["values"]["messages"]
    assert history_messages[1]["run_id"] == record.run_id
    assert history_messages[2]["run_id"] == record.run_id
    assert history_messages[2]["additional_kwargs"]["turn_duration"] == 5

    assert event_lookup_spy.await_count == 0
    assert spy_run_mgr.list_calls == 0
    assert spy_run_mgr.reservations == []
    assert persist_spy.await_count == 0

    head_after_read = await checkpointer.aget_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}})
    assert head_after_read is not None
    assert head_after_read.config == head_after_run.config


@pytest.mark.anyio
async def test_multi_turn_run_preserves_prior_ai_attribution_and_avoids_history_backfill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Turn 2 must only attribute its newly produced AI messages and preserve Turn 1's attribution."""
    checkpointer = _TrackingSaver()
    run_manager = RunManager()
    thread_id = "thread-multi-turn-single-write"

    async def run_turn(created_at: str, updated_at: str, prior_messages: list[object], new_messages: list[object], step: int):
        rec = await run_manager.create(thread_id)
        rec.created_at = created_at
        rec.updated_at = updated_at

        async def try_start(_run_id: str) -> RunStartOutcome:
            rec.status = RunStatus.running
            return RunStartOutcome.started

        async def set_status(_run_id: str, status: RunStatus, **_kwargs) -> None:
            rec.status = status

        monkeypatch.setattr(run_manager, "try_start", try_start)
        monkeypatch.setattr(run_manager, "set_status", set_status)

        all_messages = [*prior_messages, *new_messages]

        class DummyAgent(_CheckpointBackedAgent):
            async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
                del graph_input, config, stream_mode, subgraphs
                parent = await checkpointer.aget_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}})
                await _write_turn_checkpoint(checkpointer, thread_id=thread_id, messages=all_messages, step=step, parent_tuple=parent)
                yield {"messages": all_messages}

        await run_agent(
            SimpleNamespace(publish=AsyncMock(), publish_end=AsyncMock(), cleanup=AsyncMock()),
            run_manager,
            rec,
            ctx=RunContext(checkpointer=checkpointer),
            agent_factory=lambda **_kwargs: DummyAgent(checkpointer),
            graph_input={"messages": [new_messages[0]]},
            config={},
        )
        return rec, all_messages

    turn1_human = HumanMessage(id="human-1", content="First")
    turn1_ai = AIMessage(id="ai-1", content="First answer")
    rec1, msgs_after_1 = await run_turn(
        "2026-07-05T00:00:00+00:00",
        "2026-07-05T00:00:03+00:00",
        [],
        [turn1_human, turn1_ai],
        step=1,
    )

    turn2_human = HumanMessage(id="human-2", content="Second")
    turn2_ai = AIMessage(id="ai-2", content="Second answer")
    rec2, _ = await run_turn(
        "2026-07-05T00:01:00+00:00",
        "2026-07-05T00:01:07+00:00",
        msgs_after_1,
        [turn2_human, turn2_ai],
        step=3,
    )

    head = await checkpointer.aget_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}})
    assert head is not None
    assert head.metadata["run_durations"] == {rec1.run_id: 3, rec2.run_id: 7}
    assert head.metadata.get(RUN_MESSAGE_IDS_METADATA_KEY) == {
        "ai-1": rec1.run_id,
        "ai-2": rec2.run_id,
    }

    app, spy_run_mgr = _build_history_app(checkpointer)
    event_lookup_spy = AsyncMock(return_value={})
    app.state.run_event_store = SimpleNamespace(find_latest_ai_message_run_ids=event_lookup_spy)

    with TestClient(app) as client:
        response = client.post(f"/api/threads/{thread_id}/history", json={"limit": 10})

    assert response.status_code == 200, response.text
    ai_msgs = [m for m in response.json()[0]["values"]["messages"] if m["type"] == "ai"]
    assert [(m["id"], m["run_id"], m["additional_kwargs"]["turn_duration"]) for m in ai_msgs] == [
        ("ai-1", rec1.run_id, 3),
        ("ai-2", rec2.run_id, 7),
    ]
    assert event_lookup_spy.await_count == 0
    assert spy_run_mgr.reservations == []


@pytest.mark.anyio
async def test_messages_tuple_and_updates_modes_collect_only_lead_ai_message_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """messages-tuple and updates modes capture lead AI IDs and ignore middleware/subagent chunks."""
    checkpointer = _TrackingSaver()
    run_manager = RunManager()
    thread_id = "thread-messages-updates-mode"
    record = await run_manager.create(thread_id)
    record.created_at = "2026-07-05T00:00:00+00:00"
    record.updated_at = "2026-07-05T00:00:04+00:00"

    async def try_start(_run_id: str) -> RunStartOutcome:
        record.status = RunStatus.running
        return RunStartOutcome.started

    async def set_status(_run_id: str, status: RunStatus, **_kwargs) -> None:
        record.status = status

    monkeypatch.setattr(run_manager, "try_start", try_start)
    monkeypatch.setattr(run_manager, "set_status", set_status)

    class DummyAgent(_CheckpointBackedAgent):
        async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
            del graph_input, config, stream_mode, subgraphs
            await _write_turn_checkpoint(
                checkpointer,
                thread_id=thread_id,
                messages=[
                    HumanMessage(id="human-1", content="Hi"),
                    AIMessage(id="ai-stream", content="Hello"),
                    AIMessage(id="ai-update", content="Done"),
                ],
                step=1,
            )
            yield ("messages", (AIMessageChunk(id="ai-stream", content="Hel"), {"tags": ["lead_agent"]}))
            yield ("messages", (AIMessageChunk(id="ai-title", content="Title"), {"tags": ["middleware:title"]}))
            yield ("messages", (AIMessageChunk(id="ai-sub", content="Sub"), {"tags": ["subagent:helper"]}))
            yield ("updates", {"model": {"messages": [AIMessage(id="ai-update", content="Done")]}})

    await run_agent(
        SimpleNamespace(publish=AsyncMock(), publish_end=AsyncMock(), cleanup=AsyncMock()),
        run_manager,
        record,
        ctx=RunContext(checkpointer=checkpointer),
        agent_factory=lambda **_kwargs: DummyAgent(checkpointer),
        graph_input={},
        config={},
        stream_modes=["messages-tuple", "updates"],
    )

    head = await checkpointer.aget_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}})
    assert head is not None
    assert head.metadata["run_durations"] == {record.run_id: 4}
    assert head.metadata.get(RUN_MESSAGE_IDS_METADATA_KEY) == {
        "ai-stream": record.run_id,
        "ai-update": record.run_id,
    }


@pytest.mark.anyio
async def test_background_metadata_migration_skips_write_when_head_already_has_durations_and_message_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the admitted head already carries durations and message_run_ids, skip redundant I/O and writes."""
    checkpointer = _TrackingSaver()
    thread_id = "thread-bg-already-complete"
    await _write_turn_checkpoint(
        checkpointer,
        thread_id=thread_id,
        messages=[
            HumanMessage(id="human-1", content="Question", additional_kwargs={"run_id": "run-1"}),
            AIMessage(id="ai-1", content="Answer"),
        ],
        step=1,
    )
    await worker_module.persist_run_history_metadata(
        checkpointer=checkpointer,
        thread_id=thread_id,
        durations={"run-1": 5},
        message_run_ids={"ai-1": "run-1"},
    )
    head_before = await checkpointer.aget_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}})
    assert head_before is not None

    app, spy_run_mgr = _build_history_app(checkpointer)
    event_lookup_spy = AsyncMock(return_value={"ai-1": "run-1"})
    app.state.run_event_store = SimpleNamespace(find_latest_ai_message_run_ids=event_lookup_spy)
    persist_spy = AsyncMock(wraps=worker_module.persist_run_history_metadata)
    monkeypatch.setattr(worker_module, "persist_run_history_metadata", persist_spy)

    fake_request = SimpleNamespace(app=app)
    await threads_router._persist_run_history_metadata_background(
        request=fake_request,
        checkpointer=checkpointer,
        thread_id=thread_id,
        user_id=None,
        duration_run_ids={"run-1"},
        message_run_ids={"ai-1": "run-1"},
        audited_message_ids={"ai-1"},
    )

    assert event_lookup_spy.await_count == 0
    assert spy_run_mgr.list_calls == 0
    assert persist_spy.await_count == 0
    head_after = await checkpointer.aget_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}})
    assert head_after is not None
    assert head_after.config == head_before.config


def test_legacy_thread_missing_message_run_ids_still_backfills_and_second_read_is_noop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Legacy checkpoints with run_durations but no run_message_ids keep compatible backfill."""
    checkpointer = _TrackingSaver()
    thread_id = "thread-legacy-missing-message-ids"

    async def _seed_legacy() -> None:
        await _write_turn_checkpoint(
            checkpointer,
            thread_id=thread_id,
            messages=[
                HumanMessage(id="human-1", content="Legacy question", additional_kwargs={"run_id": "run-legacy"}),
                AIMessage(id="ai-legacy", content="Legacy answer"),
            ],
            step=1,
        )
        await worker_module.persist_run_durations(
            checkpointer=checkpointer,
            thread_id=thread_id,
            durations={"run-legacy": 8},
        )

    asyncio.run(_seed_legacy())

    app, spy_run_mgr = _build_history_app(checkpointer)
    event_lookup_spy = AsyncMock(return_value={"ai-legacy": "run-legacy"})
    app.state.run_event_store = SimpleNamespace(find_latest_ai_message_run_ids=event_lookup_spy)
    persist_spy = AsyncMock(wraps=worker_module.persist_run_history_metadata)
    monkeypatch.setattr(worker_module, "persist_run_history_metadata", persist_spy)

    with TestClient(app) as client:
        first = client.post(f"/api/threads/{thread_id}/history", json={"limit": 10})
        assert first.status_code == 200, first.text
        first_ai = first.json()[0]["values"]["messages"][1]
        assert first_ai["run_id"] == "run-legacy"
        assert first_ai["additional_kwargs"]["turn_duration"] == 8
        assert persist_spy.await_count == 1
        assert len(spy_run_mgr.reservations) == 1

        head_after_backfill = asyncio.run(checkpointer.aget_tuple({"configurable": {"thread_id": thread_id, "checkpoint_ns": ""}}))
        assert head_after_backfill is not None
        assert head_after_backfill.metadata["run_durations"] == {"run-legacy": 8}
        assert head_after_backfill.metadata[RUN_MESSAGE_IDS_METADATA_KEY] == {"ai-legacy": "run-legacy"}

        # Subsequent read sees complete metadata and performs 0 additional lookups or writes.
        lookups_after_first = event_lookup_spy.await_count
        second = client.post(f"/api/threads/{thread_id}/history", json={"limit": 10})
        assert second.status_code == 200, second.text
        assert event_lookup_spy.await_count == lookups_after_first
        assert persist_spy.await_count == 1
        assert len(spy_run_mgr.reservations) == 1
