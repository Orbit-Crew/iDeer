"""Performance and regression tests for StreamBridge implementations (P1-13)."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

import anyio
import pytest

from deerflow.runtime import END_SENTINEL, HEARTBEAT_SENTINEL, MemoryStreamBridge, StreamEvent, StreamGap
from deerflow.runtime.stream_bridge import redis as redis_bridge_module
from deerflow.runtime.stream_bridge.redis import RedisStreamBridge


def _stream_id_gt(left: str, right: str) -> bool:
    left_ms, left_seq = left.split("-", 1)
    right_ms, right_seq = right.split("-", 1)
    return (int(left_ms), int(left_seq)) > (int(right_ms), int(right_seq))


class _CountingFakeRedisPipeline:
    def __init__(self, redis: _CountingFakeRedis) -> None:
        self._redis = redis
        self._ops: list[tuple[Any, ...]] = []

    async def __aenter__(self) -> _CountingFakeRedisPipeline:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    def xrange(self, name: str, min: str = "-", max: str = "+", count: int | None = None):
        self._ops.append(("xrange", name, min, max, count))
        return self

    def xrevrange(self, name: str, max: str = "+", min: str = "-", count: int | None = None):
        self._ops.append(("xrevrange", name, max, min, count))
        return self

    def xread(self, streams: dict[str, str], count: int | None = None, block: int | None = None):
        self._ops.append(("xread", streams, count, block))
        return self

    async def execute(self) -> list[Any]:
        self._redis.pipeline_executions += 1
        results: list[Any] = []
        for op in self._ops:
            cmd = op[0]
            if cmd == "xrange":
                _, name, min_id, max_id, count = op
                results.append(await self._redis.xrange(name, min=min_id, max=max_id, count=count))
            elif cmd == "xrevrange":
                _, name, max_id, min_id, count = op
                results.append(await self._redis.xrevrange(name, max=max_id, min=min_id, count=count))
            elif cmd == "xread":
                _, streams, count, block = op
                results.append(await self._redis.xread(streams, count=count, block=block))
        return results


class _CountingFakeRedis:
    """Minimal async Redis fake that counts every read/write command issued."""

    def __init__(self) -> None:
        self.streams: dict[str, list[tuple[str, dict[str, str]]]] = defaultdict(list)
        self.conditions: dict[str, asyncio.Condition] = defaultdict(asyncio.Condition)
        self.counters: dict[str, int] = defaultdict(int)
        self.values: dict[str, str] = {}
        self.read_commands: list[str] = []
        self.blocking_xread_calls = 0
        self.pipeline_executions = 0
        self.eval_scripts: list[str] = []
        self.closed = False
        self._eval_lock = asyncio.Lock()

    async def xadd(self, name: str, fields: dict[str, str], maxlen: int | None = None, approximate: bool = True) -> str:
        self.counters[name] += 1
        event_id = f"{self.counters[name]}-0"
        async with self.conditions[name]:
            self.streams[name].append((event_id, dict(fields)))
            if maxlen is not None and len(self.streams[name]) > maxlen:
                del self.streams[name][: len(self.streams[name]) - maxlen]
            self.conditions[name].notify_all()
        return event_id

    async def xread(self, streams: dict[str, str], count: int | None = None, block: int | None = None):
        self.read_commands.append("XREAD_BLOCK" if block is not None else "XREAD")
        if block is not None:
            self.blocking_xread_calls += 1
        [(name, last_id)] = list(streams.items())
        timeout = None if block is None else block / 1000
        while True:
            async with self.conditions[name]:
                entries = [(event_id, fields) for event_id, fields in self.streams.get(name, []) if _stream_id_gt(event_id, last_id)]
                if entries:
                    return [(name, entries[:count] if count is not None else entries)]
                if timeout is None:
                    return []
                try:
                    await asyncio.wait_for(self.conditions[name].wait(), timeout=timeout)
                except TimeoutError:
                    return []

    async def xrange(self, name: str, min: str = "-", max: str = "+", count: int | None = None):
        self.read_commands.append("XRANGE")
        entries = list(self.streams.get(name, []))
        return entries[:count] if count is not None else entries

    async def xrevrange(self, name: str, max: str = "+", min: str = "-", count: int | None = None):
        self.read_commands.append("XREVRANGE")
        entries = list(reversed(self.streams.get(name, [])))
        return entries[:count] if count is not None else entries

    async def set(self, name: str, value: str, *, ex: int | None = None, nx: bool = False, xx: bool = False) -> bool:
        exists = name in self.values
        if nx and exists:
            return False
        if xx and not exists:
            return False
        self.values[name] = value
        return True

    async def mget(self, *names: str):
        return [self.values.get(name) for name in names]

    async def delete(self, *names: str) -> int:
        deleted = 0
        for name in names:
            deleted += int(name in self.streams or name in self.values)
            self.streams.pop(name, None)
            self.values.pop(name, None)
        return deleted

    async def expire(self, name: str, seconds: int) -> bool:
        return name in self.streams or name in self.values

    def _tail_is_end(self, stream_key: str) -> bool:
        entries = self.streams.get(stream_key, [])
        return bool(entries and entries[-1][1].get("kind") == "end")

    def _has_end_marker(self, stream_key: str) -> bool:
        return any(fields.get("kind") == "end" for _eid, fields in self.streams.get(stream_key, []))

    async def eval(self, script: str, numkeys: int, *args: Any) -> Any:
        self.eval_scripts.append(script)
        async with self._eval_lock:
            keys = args[:numkeys]
            values = args[numkeys:]
            if numkeys == 1 and len(values) == 1:
                (name,) = keys
                (token,) = values
                if self.values.get(name) != token:
                    return 0
                self.values.pop(name, None)
                return 1
            if numkeys == 2 and len(values) == 3:
                active_key, tracking_key = keys
                token, _active_ttl, _tracking_ttl = values
                if self.values.get(active_key) != token or self.values.get(tracking_key) != token:
                    return 0
                return 1
            if numkeys == 2 and len(values) == 6:
                active_key, stream_key = keys
                maxlen, _stream_ttl, kind, event, data, legacy_scan_enabled = values
                if active_key in self.values:
                    return 0
                if kind == "end" and stream_key not in self.streams:
                    return 2
                if kind == "end":
                    if self._tail_is_end(stream_key) or (int(legacy_scan_enabled) and self._has_end_marker(stream_key)):
                        return 1
                elif self._tail_is_end(stream_key):
                    return 1
                return await self.xadd(stream_key, {"kind": kind, "event": event, "data": data}, maxlen=int(maxlen))
            if numkeys == 3 and len(values) == 7:
                active_key, tracking_key, stream_key = keys
                token, maxlen, _stream_ttl, kind, event, data, legacy_scan_enabled = values
                if self.values.get(active_key) != token or self.values.get(tracking_key) != token:
                    return 0
                if kind == "end":
                    if self._tail_is_end(stream_key) or (int(legacy_scan_enabled) and self._has_end_marker(stream_key)):
                        return 1
                elif self._tail_is_end(stream_key):
                    return 1
                return await self.xadd(stream_key, {"kind": kind, "event": event, "data": data}, maxlen=int(maxlen))
            if numkeys == 3 and len(values) == 1:
                stream_key, tracking_key, active_key = keys
                (token,) = values
                tracked = self.values.get(tracking_key)
                active = self.values.get(active_key)
                if tracked is not None and tracked != token or active is not None and active != token:
                    return 0
                await self.delete(stream_key, tracking_key, active_key)
                return 1
            if numkeys == 3 and not values:
                stream_key, tracking_key, active_key = keys
                if active_key in self.values:
                    return 0
                return await self.delete(stream_key, tracking_key)
            raise AssertionError(f"unexpected eval signature: numkeys={numkeys}, values={len(values)}")

    def pipeline(self, *, transaction: bool = True) -> _CountingFakeRedisPipeline:
        return _CountingFakeRedisPipeline(self)

    async def aclose(self) -> None:
        self.closed = True


# ---------------------------------------------------------------------------
# RedisStreamBridge performance & defaults
# ---------------------------------------------------------------------------


@pytest.mark.anyio
async def test_redis_live_tail_10_tokens_uses_at_most_12_read_commands():
    """Consuming 10 live tokens + END must consume wake_response directly (<=12 read commands)."""
    fake = _CountingFakeRedis()
    bridge = RedisStreamBridge(redis_url="redis://fake", queue_maxsize=256, client=fake)
    run_id = "perf-live-10-tokens"

    received: list[StreamEvent] = []
    ready_for_next = asyncio.Event()

    async def consumer() -> None:
        async for item in bridge.subscribe(run_id, heartbeat_interval=1.0):
            if item is HEARTBEAT_SENTINEL:
                continue
            received.append(item)
            ready_for_next.set()
            if item is END_SENTINEL:
                break

    async def producer() -> None:
        for i in range(10):
            ready_for_next.clear()
            await bridge.publish(run_id, "messages", {"tok": i})
            await asyncio.wait_for(ready_for_next.wait(), timeout=2.0)
        await bridge.publish_end(run_id)

    with anyio.fail_after(5):
        consumer_task = asyncio.create_task(consumer())
        # Let subscriber enter blocking XREAD before first token arrives.
        await asyncio.sleep(0.01)
        await producer()
        await consumer_task

    assert [e.data for e in received[:-1]] == [{"tok": i} for i in range(10)]
    assert received[-1] is END_SENTINEL
    # Old implementation discarded wake_response and ran 3-cmd MULTI/EXEC per token (>40 cmds).
    assert len(fake.read_commands) <= 12, f"Expected <=12 read commands, got {len(fake.read_commands)}: {fake.read_commands}"
    assert fake.pipeline_executions == 0


def test_redis_write_lua_uses_approximate_maxlen_with_limit_100():
    """Write Lua scripts must use approximate MAXLEN ~ with LIMIT 100 instead of exact MAXLEN =."""
    for script in (
        redis_bridge_module._COMPARE_XADD_SCRIPT,
        redis_bridge_module._XADD_IF_NO_ACTIVE_PRODUCER_SCRIPT,
    ):
        assert '"MAXLEN", "~"' in script
        assert '"LIMIT", 100' in script
        assert '"MAXLEN", "="' not in script


def test_redis_bridge_defaults_max_connections_256_and_legacy_end_scan_false(monkeypatch):
    """RedisStreamBridge defaults max_connections=256 and legacy_end_scan_enabled=False."""
    captured: dict[str, Any] = {}

    def fake_from_url(url: str, **kwargs: Any) -> _CountingFakeRedis:
        captured["url"] = url
        captured.update(kwargs)
        return _CountingFakeRedis()

    monkeypatch.setattr(redis_bridge_module.Redis, "from_url", staticmethod(fake_from_url))

    bridge = RedisStreamBridge(redis_url="redis://fake:6379/0")
    assert captured["max_connections"] == 256
    assert bridge._legacy_end_scan_enabled is False

    # Both remain explicitly configurable.
    custom = RedisStreamBridge(
        redis_url="redis://fake:6379/0",
        max_connections=64,
        legacy_end_scan_enabled=True,
    )
    assert captured["max_connections"] == 64
    assert custom._legacy_end_scan_enabled is True


@pytest.mark.anyio
async def test_redis_reconnect_evicted_cursor_still_returns_stream_gap_and_end_terminates():
    """Reconnect with evicted last_event_id yields StreamGap; valid replay terminates on END."""
    fake = _CountingFakeRedis()
    bridge = RedisStreamBridge(redis_url="redis://fake", queue_maxsize=2, client=fake)
    run_id = "perf-gap-contract"

    await bridge.publish(run_id, "e1", {"step": 1})
    key = bridge._stream_key(run_id)
    e1_id = fake.streams[key][0][0]
    await bridge.publish(run_id, "e2", {"step": 2})
    await bridge.publish(run_id, "e3", {"step": 3})
    await bridge.publish_end(run_id)

    retained_ids = [eid for eid, _ in fake.streams[key]]
    gap_items = [item async for item in bridge.subscribe(run_id, last_event_id=e1_id, heartbeat_interval=1.0)]
    assert gap_items == [
        StreamGap(
            requested_event_id=e1_id,
            earliest_available_event_id=retained_ids[0],
            latest_available_event_id=retained_ids[-1],
        )
    ]

    replay_items = [item async for item in bridge.subscribe(run_id, last_event_id=retained_ids[0], heartbeat_interval=1.0)]
    assert [e.event for e in replay_items[:-1]] == ["e3"]
    assert replay_items[-1] is END_SENTINEL


@pytest.mark.anyio
async def test_redis_owner_done_cleanup_tasks_tracked_and_drained_on_close():
    """owner_done cleanup tasks must be tracked in _cleanup_tasks, auto-discarded, and drained by close()."""
    fake = _CountingFakeRedis()
    bridge = RedisStreamBridge(redis_url="redis://fake", client=fake)
    run_id = "perf-cleanup-drain"

    release_started = asyncio.Event()
    allow_release = asyncio.Event()
    original_delete = bridge._delete_if_token

    async def slow_delete(key: str, token: str) -> bool:
        if key == bridge._producer_active_key(run_id):
            release_started.set()
            await allow_release.wait()
        return await original_delete(key, token)

    owner = asyncio.create_task(asyncio.sleep(3600))
    await bridge.start_producer_lease(run_id)
    bridge.transfer_producer_lease(run_id, owner)
    bridge._delete_if_token = slow_delete

    # Ending the owner triggers owner_done cleanup task.
    owner.cancel()
    await asyncio.gather(owner, return_exceptions=True)
    await asyncio.wait_for(release_started.wait(), timeout=1.0)

    assert len(bridge._cleanup_tasks) == 1
    tracked_task = next(iter(bridge._cleanup_tasks))

    close_task = asyncio.create_task(bridge.close())
    await asyncio.sleep(0)
    assert not close_task.done()

    allow_release.set()
    await asyncio.wait_for(close_task, timeout=1.0)
    assert tracked_task.done()
    assert len(bridge._cleanup_tasks) == 0


# ---------------------------------------------------------------------------
# MemoryStreamBridge capacity & read-only subscribe
# ---------------------------------------------------------------------------


def test_memory_stream_bridge_default_queue_maxsize_is_2048():
    """MemoryStreamBridge default queue_maxsize must be expanded from 256 to 2048."""
    bridge = MemoryStreamBridge()
    assert bridge._maxsize == 2048


@pytest.mark.anyio
async def test_memory_subscribe_unknown_run_id_does_not_leak_empty_stream():
    """Subscribing to an unknown or cleaned-up run_id must not leak an empty _RunStream."""
    bridge = MemoryStreamBridge(heartbeat_interval=0.01)

    sub = bridge.subscribe("never-published-run", heartbeat_interval=0.01)
    first = await asyncio.wait_for(anext(sub), timeout=1.0)
    assert first is HEARTBEAT_SENTINEL
    assert "never-published-run" not in bridge._streams
    assert "never-published-run" not in bridge._counters
    assert await bridge.stream_exists("never-published-run") is False
    await sub.aclose()
    assert "never-published-run" not in bridge._streams
    assert "never-published-run" not in bridge._counters

    # Cleaned-up run_id also must not recreate an empty bucket on subscribe.
    await bridge.publish("cleaned-run", "messages", {"ok": True})
    await bridge.publish_end("cleaned-run")
    await bridge.cleanup("cleaned-run")
    assert "cleaned-run" not in bridge._streams

    sub2 = bridge.subscribe("cleaned-run", heartbeat_interval=0.01)
    hb = await asyncio.wait_for(anext(sub2), timeout=1.0)
    assert hb is HEARTBEAT_SENTINEL
    assert "cleaned-run" not in bridge._streams
    await sub2.aclose()
    assert "cleaned-run" not in bridge._streams


@pytest.mark.anyio
async def test_memory_subscribe_before_publish_still_receives_events_and_end():
    """Read-only subscribe on an initially-unknown run_id must still wake when publish() arrives."""
    bridge = MemoryStreamBridge(heartbeat_interval=0.05)
    run_id = "late-producer-run"

    sub = bridge.subscribe(run_id)
    hb = await asyncio.wait_for(anext(sub), timeout=1.0)
    assert hb is HEARTBEAT_SENTINEL
    assert run_id not in bridge._streams

    await bridge.publish(run_id, "messages", {"hello": "world"})
    await bridge.publish_end(run_id)

    rest = [item async for item in sub]
    assert len(rest) == 2
    assert rest[0].data == {"hello": "world"}
    assert rest[1] is END_SENTINEL
