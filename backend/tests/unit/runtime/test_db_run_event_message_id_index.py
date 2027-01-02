"""DbRunEventStore writes message_id and get_message_seqs uses the index (P1-05)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from deerflow.persistence.models.run_event import RunEventRow
from deerflow.runtime.events.store.db import DbRunEventStore


@pytest.fixture
async def store(tmp_path):
    from deerflow.persistence.engine import close_engine, get_session_factory, init_engine

    await init_engine("sqlite", url=f"sqlite+aiosqlite:///{tmp_path / 'events.db'}", sqlite_dir=str(tmp_path))
    try:
        yield DbRunEventStore(get_session_factory())
    finally:
        await close_engine()


async def _message_id_by_seq(seq):
    from deerflow.persistence.engine import get_session_factory

    async with get_session_factory()() as session:
        return (await session.execute(select(RunEventRow.message_id).where(RunEventRow.seq == seq))).scalar_one()


async def _insert_legacy_row(thread_id, seq, content, message_id=None):
    """Insert a row directly, bypassing put/put_batch (simulates pre-P1-05 data)."""
    from deerflow.persistence.engine import get_session_factory

    async with get_session_factory()() as session:
        session.add(
            RunEventRow(thread_id=thread_id, run_id="r1", user_id=None, event_type="llm.ai.response", category="message", content=content, content_sha256=None, message_id=message_id, event_metadata={}, seq=seq, created_at=datetime.now(UTC))
        )
        await session.commit()


@pytest.mark.anyio
async def test_put_writes_message_id(store):
    record = await store.put(thread_id="t1", run_id="r1", event_type="llm.ai.response", category="message", content={"type": "ai", "id": "m1", "content": "hi"})
    assert record["message_id"] == "message:m1"
    assert await _message_id_by_seq(record["seq"]) == "message:m1"


@pytest.mark.anyio
async def test_put_batch_writes_message_id_only_for_message_dicts(store):
    rows = await store.put_batch(
        [
            {"thread_id": "t1", "run_id": "r1", "event_type": "llm.ai.response", "category": "message", "content": {"type": "ai", "id": "m1"}},
            {"thread_id": "t1", "run_id": "r1", "event_type": "llm.ai.response", "category": "message", "content": {"type": "tool", "id": "x", "tool_call_id": "tc1"}},
            {"thread_id": "t1", "run_id": "r1", "event_type": "llm.start", "category": "trace", "content": {"type": "ai", "id": "not-a-message"}},
            {"thread_id": "t1", "run_id": "r1", "event_type": "llm.ai.response", "category": "message", "content": {"type": "ai"}},
            {"thread_id": "t1", "run_id": "r1", "event_type": "human_message", "category": "message", "content": "plain text"},
        ]
    )
    assert [r["message_id"] for r in rows] == ["message:m1", "tool:tc1", None, None, None]


@pytest.mark.anyio
async def test_get_message_seqs_finds_indexed_row_without_id_in_content(store):
    # content carries no trace of the identity: only the message_id column can find it.
    await _insert_legacy_row("t1", 7, "{} ", message_id="message:ghost")
    await _insert_legacy_row("other", 1, "{} ", message_id="message:ghost")
    assert await store.get_message_seqs("t1", {"message:ghost"}, user_id=None) == {"message:ghost": 7}


@pytest.mark.anyio
async def test_get_message_seqs_falls_back_to_like_for_null_message_id(store):
    await _insert_legacy_row("t1", 3, json.dumps({"type": "ai", "id": "legacy1", "content": "old"}), message_id=None)
    await _insert_legacy_row("t1", 4, json.dumps({"type": "ai", "id": "unwanted", "content": "old"}), message_id=None)
    assert await store.get_message_seqs("t1", {"message:legacy1"}, user_id=None) == {"message:legacy1": 3}


@pytest.mark.anyio
async def test_get_message_seqs_earliest_wins_across_indexed_and_legacy(store):
    await _insert_legacy_row("t1", 1, json.dumps({"type": "ai", "id": "dup"}), message_id=None)
    await _insert_legacy_row("t1", 2, "{}", message_id="message:dup")
    assert await store.get_message_seqs("t1", {"message:dup"}, user_id=None) == {"message:dup": 1}
    await _insert_legacy_row("t2", 1, "{}", message_id="message:dup")
    await _insert_legacy_row("t2", 2, json.dumps({"type": "ai", "id": "dup"}), message_id=None)
    assert await store.get_message_seqs("t2", {"message:dup"}, user_id=None) == {"message:dup": 1}


@pytest.mark.anyio
async def test_get_message_seqs_mixes_indexed_and_legacy(store):
    await store.put(thread_id="t1", run_id="r1", event_type="llm.ai.response", category="message", content={"type": "ai", "id": "new1"})
    await _insert_legacy_row("t1", 99, json.dumps({"type": "ai", "id": "old1"}), message_id=None)
    assert await store.get_message_seqs("t1", {"message:new1", "message:old1", "message:missing"}, user_id=None) == {"message:new1": 1, "message:old1": 99}
