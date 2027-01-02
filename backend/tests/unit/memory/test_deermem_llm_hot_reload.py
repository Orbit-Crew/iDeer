"""M1-15: an empty-model cold start must not poison DeerMem's ``host_llm``.

Seam: public ``get_memory_manager()``; observe ``_llm``/``_updater._llm``.
The host catalog and ``_host_default_llm`` are stubbed, the manager is real.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from deerflow.config.memory_config import MemoryConfig


def _model(name):
    from deerflow.config.model_config import ModelConfig

    return ModelConfig(name=name, use="langchain_openai:ChatOpenAI", model=f"provider-{name}")


@pytest.fixture
def hot_reload(monkeypatch, tmp_path):
    import deerflow.config.app_config as app_config_module
    from deerflow.agents.memory import manager as manager_module
    from deerflow.agents.memory.manager import reset_memory_manager
    from deerflow.config.memory_config import get_memory_config, set_memory_config

    previous = get_memory_config()
    state = {"models": [], "llm": None, "storage_path": str(tmp_path)}
    monkeypatch.setattr(manager_module, "_host_default_llm", lambda: state["llm"])
    monkeypatch.setattr(app_config_module, "get_app_config", lambda: SimpleNamespace(models=list(state["models"])))
    reset_memory_manager()
    yield state
    set_memory_config(previous)
    reset_memory_manager()


def _set_config(state, backend_config=None):
    from deerflow.config.memory_config import set_memory_config

    set_memory_config(MemoryConfig(manager_class="deermem", backend_config={"storage_path": state["storage_path"], **(backend_config or {})}))


def _manager():
    from deerflow.agents.memory.manager import get_memory_manager

    return get_memory_manager()


def test_refresh_llm_updates_backend_and_updater(tmp_path):
    from deerflow.agents.memory.backends.deermem.deer_mem import DeerMem

    dm = DeerMem(backend_config={"storage_path": str(tmp_path)})
    assert dm._llm is None and dm._updater._llm is None
    sentinel = object()
    dm.refresh_llm(sentinel)
    assert dm._llm is sentinel and dm._updater._llm is sentinel
    dm.refresh_llm(None)
    assert dm._llm is None and dm._updater._llm is None


def test_cold_start_empty_models_then_hot_add_default_model(hot_reload):
    _set_config(hot_reload)
    manager = _manager()
    assert manager._llm is None and manager._updater._llm is None
    hot_reload["models"], hot_reload["llm"] = [_model("first")], object()
    assert _manager() is manager
    assert manager._llm is hot_reload["llm"] and manager._updater._llm is hot_reload["llm"]


def test_unchanged_catalog_does_not_rebuild_llm(hot_reload):
    hot_reload["models"], hot_reload["llm"] = [_model("first")], object()
    _set_config(hot_reload)
    first = _manager()._llm
    hot_reload["llm"] = object()  # builder would differ, catalog does not
    assert _manager()._llm is first and _manager()._updater._llm is first


def test_explicit_backend_model_is_not_overwritten_by_host_catalog(hot_reload, monkeypatch):
    import deerflow.agents.memory.backends.deermem.deer_mem as deer_mem_module

    dedicated = object()
    monkeypatch.setattr(deer_mem_module, "build_llm", lambda _cfg: dedicated)
    _set_config(hot_reload, {"model": {"model": "dedicated-memory-model"}})
    manager = _manager()
    hot_reload["models"], hot_reload["llm"] = [_model("first")], object()
    assert _manager()._llm is dedicated and _manager()._updater._llm is dedicated
    assert manager._llm is dedicated


def test_models_changed_back_to_empty_falls_back_to_none_then_recovers(hot_reload):
    hot_reload["models"], hot_reload["llm"] = [_model("first")], object()
    _set_config(hot_reload)
    assert _manager()._llm is hot_reload["llm"]
    hot_reload["models"], hot_reload["llm"] = [], None
    assert _manager()._llm is None and _manager()._updater._llm is None
    hot_reload["models"], hot_reload["llm"] = [_model("second")], object()
    assert _manager()._llm is hot_reload["llm"] and _manager()._updater._llm is hot_reload["llm"]
