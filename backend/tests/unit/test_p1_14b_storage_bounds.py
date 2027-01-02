"""P1-14b-1: bound deermem _memory_cache LRU and skills _process_locks weak refs."""

import gc
import weakref
from collections import OrderedDict
from pathlib import Path

import pytest

from deerflow.agents.memory.backends.deermem.deermem.config import DeerMemConfig
from deerflow.agents.memory.backends.deermem.deermem.core.storage import (
    FileMemoryStorage,
    create_empty_memory,
)
from deerflow.skills import projection as projection_module
from deerflow.skills.projection import _lock_for, _projection_lock


@pytest.fixture
def storage(tmp_path: Path) -> FileMemoryStorage:
    return FileMemoryStorage(DeerMemConfig(storage_path=str(tmp_path)))


def _fact_memory(content: str) -> dict:
    memory = create_empty_memory()
    memory["facts"] = [
        {
            "id": "fact_01HZZZZZZZZZZZZZZZZZZZZZZZ",
            "content": content,
            "category": "constraint",
            "topics": ["python"],
            "confidence": 0.95,
            "createdAt": "2026-07-17T00:00:00Z",
            "source": {"type": "manual", "threadId": "thread-1"},
            "revision": 1,
        }
    ]
    return memory


def test_memory_cache_defaults_to_256_and_is_ordered_dict(storage: FileMemoryStorage) -> None:
    assert storage._memory_cache_max_entries == 256
    assert isinstance(storage._memory_cache, OrderedDict)


def test_memory_cache_evicts_lru_and_hit_refreshes_recency(storage: FileMemoryStorage) -> None:
    storage._memory_cache_max_entries = 3
    for agent in ("a", "b", "c"):
        storage.load(agent, user_id="u1")
    assert len(storage._memory_cache) == 3

    storage.load("a", user_id="u1")  # cache hit: a becomes most-recently used
    storage.load("d", user_id="u1")  # evicts LRU (b), not refreshed a

    assert len(storage._memory_cache) == 3
    assert set(storage._memory_cache) == {
        storage._cache_key("a", user_id="u1"),
        storage._cache_key("c", user_id="u1"),
        storage._cache_key("d", user_id="u1"),
    }


def test_memory_cache_just_written_entry_survives_own_put(storage: FileMemoryStorage) -> None:
    storage._memory_cache_max_entries = 2
    with storage._cache_lock:
        storage._cache_put(storage._cache_key("b", user_id="u1"), ({"facts": []}, ()))
        storage._cache_put(storage._cache_key("c", user_id="u1"), ({"facts": []}, ()))  # cache full
        storage._cache_put(storage._cache_key("a", user_id="u1"), ({"facts": []}, ()))

    assert storage._cache_key("a", user_id="u1") in storage._memory_cache
    assert len(storage._memory_cache) == 2
    assert storage._cache_key("b", user_id="u1") not in storage._memory_cache


def test_memory_save_leaves_own_entry_in_cache(storage: FileMemoryStorage) -> None:
    storage._memory_cache_max_entries = 2
    storage.load("b", user_id="u1")
    storage.load("c", user_id="u1")

    assert storage.save(_fact_memory("keep-a"), "a", user_id="u1")

    assert storage._cache_key("a", user_id="u1") in storage._memory_cache
    assert len(storage._memory_cache) <= 2


def test_memory_cache_eviction_only_drops_cache_not_document(storage: FileMemoryStorage) -> None:
    storage._memory_cache_max_entries = 2
    assert storage.save(_fact_memory("durable-a"), "a", user_id="u1")
    storage.load("b", user_id="u1")
    storage.load("c", user_id="u1")  # evicts a from cache only

    assert storage.load("a", user_id="u1")["facts"][0]["content"] == "durable-a"


def test_process_locks_is_weak_value_dictionary() -> None:
    assert isinstance(projection_module._process_locks, weakref.WeakValueDictionary)


def test_process_lock_shared_while_caller_holds_reference(tmp_path: Path) -> None:
    path = tmp_path / "view.lock"
    resolved = path.resolve()
    first = _lock_for(path)
    second = _lock_for(path)
    assert first is second
    assert resolved in projection_module._process_locks

    del first, second
    gc.collect()
    assert resolved not in projection_module._process_locks


def test_projection_lock_alive_inside_and_released_after(tmp_path: Path) -> None:
    root = tmp_path / "custom"
    lock_key = (root.parent / f".{root.name}.projection.lock").resolve()
    with _projection_lock(root):
        assert lock_key in projection_module._process_locks
    gc.collect()
    assert lock_key not in projection_module._process_locks
