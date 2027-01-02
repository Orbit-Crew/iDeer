import time
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.channels.manager import ChannelManager, _FollowupEntry
from app.channels.message_bus import InboundMessage
from app.device_control.artifacts import ArtifactStoreError, DeviceArtifactStore
from app.device_control.broker import BoundedSeenIds
from app.device_control.protocol import MessageType, ProtocolError, sign_envelope


def _grant(store, **overrides):
    values = {
        "device_id": "d",
        "session_id": "s",
        "run_id": "r",
        "task_id": "t",
        "thread_id": "th",
        "filename": "a.txt",
        "expires_at": datetime.now(UTC) + timedelta(minutes=1),
    }
    values.update(overrides)
    return store.issue_grant(**values)


async def _chunks(*values):
    for value in values:
        yield value


def test_grants_lazy_prune_expired_keeps_unexpired(tmp_path):
    store = DeviceArtifactStore(tmp_path)
    expired = _grant(store, expires_at=datetime.now(UTC) - timedelta(seconds=1))
    valid = _grant(store)
    store.get_grant(valid.token)
    assert expired.token not in store._grants
    assert valid.token in store._grants
    assert store.get_grant(valid.token).token == valid.token


def test_grants_max_cap_evicts_oldest(tmp_path):
    store = DeviceArtifactStore(tmp_path, max_grants=3)
    grants = [_grant(store, task_id=f"t{i}") for i in range(4)]
    assert len(store._grants) == 3
    assert grants[0].token not in store._grants
    assert grants[-1].token in store._grants


@pytest.mark.asyncio
async def test_upload_failure_leaves_no_temp_file(tmp_path):
    store = DeviceArtifactStore(tmp_path)
    grant = _grant(store)
    with pytest.raises(ArtifactStoreError):
        await store.upload(grant.token, _chunks(b"x", "bad"))
    assert list(tmp_path.rglob(".upload-*")) == []


def test_bounded_seen_ids_fifo_keeps_recent():
    seen = BoundedSeenIds(max_seen=3)
    for item in ("a", "b", "c", "d"):
        seen.add(item)
    assert list(seen) == ["b", "c", "d"]
    assert "a" not in seen and "d" in seen


def test_bounded_seen_ids_works_with_protocol_verify():
    key = Ed25519PrivateKey.generate()
    envelope = sign_envelope(private_key=key, message_type=MessageType.TASK, device_id="d1", session_id="s1", task_id="task-1", payload={})
    seen_messages = BoundedSeenIds(max_seen=10)
    seen_tasks = BoundedSeenIds(max_seen=10)
    envelope.verify(public_key=key.public_key(), expected_device_id="d1", expected_session_id="s1", seen_task_ids=seen_tasks, seen_message_ids=seen_messages)
    with pytest.raises(ProtocolError, match="already been received"):
        envelope.verify(public_key=key.public_key(), expected_device_id="d1", expected_session_id="s1", seen_task_ids=seen_tasks, seen_message_ids=seen_messages)


def _manager():
    return ChannelManager(bus=MagicMock(), store=MagicMock())


def _msg(text):
    return InboundMessage(channel_name="c", chat_id="ch", user_id="u", text=text, metadata={"message_id": text})


def test_followup_buffers_lru_max_threads(monkeypatch):
    import app.channels.manager as mgr_mod

    monkeypatch.setattr(mgr_mod, "FOLLOWUP_BUFFER_MAX_THREADS", 2)
    mgr = _manager()
    mgr._buffer_followup("t1", _msg("a"))
    mgr._buffer_followup("t2", _msg("b"))
    mgr._buffer_followup("t1", _msg("c"))  # touch t1
    mgr._buffer_followup("t3", _msg("d"))
    assert list(mgr._followup_buffers) == ["t1", "t3"]


def test_followup_buffers_ttl_and_empty_pop(monkeypatch):
    import app.channels.manager as mgr_mod

    monkeypatch.setattr(mgr_mod, "FOLLOWUP_BUFFER_TTL_SECONDS", 10)
    mgr = _manager()
    mgr._followup_buffers["old"] = OrderedDict({"k": _FollowupEntry(dedupe_key="k", text="x", created_at=time.monotonic() - 20)})
    mgr._buffer_followup("new", _msg("n"))
    assert "old" not in mgr._followup_buffers
    assert mgr._pop_followup_batch("new", limit=10)
    assert "new" not in mgr._followup_buffers
