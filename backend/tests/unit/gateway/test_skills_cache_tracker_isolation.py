"""Regressions: shared skills-cache reset tracker isolation between tests.

``prompt._skills_cache_reset_tracker`` is process-wide. It invalidates the
enabled-skills cache on two cross-test paths:

1. Foreign marker publication: a test observes the shared marker and another
   process publishes a new generation that this tracker did not note.
2. Config-path switch: a test points ``DEER_FLOW_EXTENSIONS_CONFIG_PATH`` at a
   temporary file and the next test switches back to the session runtime config
   (``_last_config_path != config_path`` invalidates even after
   ``note_own_publication()``).

Every test here is shard-independent and self-contained, isolates its config
and marker files under ``tmp_path``, and restores prompt cache state and
extensions config state in teardown.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from deerflow.agents.lead_agent import prompt as prompt_module
from deerflow.config.extensions_config import reset_extensions_config
from deerflow.config.shared_reset_marker import resolve_shared_config_path

_BACKEND = Path(__file__).resolve().parents[3]


def _reset_prompt_cache_state() -> None:
    prompt_module._get_cached_skills_prompt_section.cache_clear()
    with prompt_module._enabled_skills_lock:
        prompt_module._enabled_skills_cache = None
        prompt_module._enabled_skills_by_config_cache.clear()
        prompt_module._enabled_skills_refresh_active = False
        prompt_module._enabled_skills_refresh_version = 0
        prompt_module._enabled_skills_refresh_event.clear()
        prompt_module._enabled_skills_refresh_waiters.clear()
    prompt_module._skills_cache_reset_tracker.reset()


def _seed_cache() -> None:
    with prompt_module._enabled_skills_lock:
        prompt_module._enabled_skills_cache = [SimpleNamespace(name="seeded")]
        prompt_module._enabled_skills_refresh_active = False
        prompt_module._enabled_skills_refresh_event.clear()


def _write_extensions_config(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"mcpServers": {}, "skills": {}}), encoding="utf-8")
    return path


@pytest.fixture(autouse=True)
def _restore_prompt_cache_and_extensions_config():
    _reset_prompt_cache_state()
    reset_extensions_config()
    try:
        yield
    finally:
        _reset_prompt_cache_state()
        reset_extensions_config()


def test_foreign_publication_invalidates_until_tracker_reset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config_path = _write_extensions_config(tmp_path / "extensions_config.json")
    monkeypatch.setenv("DEER_FLOW_EXTENSIONS_CONFIG_PATH", str(config_path))
    reset_extensions_config()

    resolved = resolve_shared_config_path()
    assert resolved is not None
    assert resolved == config_path

    refresh_starts: list[bool] = []
    monkeypatch.setattr(prompt_module, "_start_enabled_skills_refresh_thread", lambda: refresh_starts.append(True))

    tracker = prompt_module._skills_cache_reset_tracker
    tracker.reset()
    prompt_module._check_shared_skills_cache_reset()  # adopt current marker state

    # Another "process" publishes; this tracker never noted the generation.
    assert prompt_module.SKILLS_CACHE_RESET_MARKER.publish(resolved) is not None
    # Force the next lookup to poll instead of being throttled for a second.
    tracker._last_poll_at = None

    # Without reset, the stale observation retires the seeded cache.
    _seed_cache()
    leaked_event = prompt_module._ensure_enabled_skills_cache()
    assert not leaked_event.is_set()
    with prompt_module._enabled_skills_lock:
        assert prompt_module._enabled_skills_refresh_active is True
    assert len(refresh_starts) == 1

    # After reset (what conftest._reset_skills_cache_reset_tracker does between
    # tests), the next lookup adopts silently and keeps the seeded cache intact.
    tracker.reset()
    _seed_cache()
    isolated_event = prompt_module._ensure_enabled_skills_cache()
    assert isolated_event.is_set()
    with prompt_module._enabled_skills_lock:
        assert prompt_module._enabled_skills_refresh_active is False
    assert len(refresh_starts) == 1


def test_config_path_switch_invalidates_until_tracker_reset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config_a = _write_extensions_config(tmp_path / "a" / "extensions_config.json")
    config_b = _write_extensions_config(tmp_path / "b" / "extensions_config.json")

    refresh_starts: list[bool] = []
    monkeypatch.setattr(prompt_module, "_start_enabled_skills_refresh_thread", lambda: refresh_starts.append(True))

    tracker = prompt_module._skills_cache_reset_tracker
    tracker.reset()

    # First test observes config A and even notes its own publication.
    monkeypatch.setenv("DEER_FLOW_EXTENSIONS_CONFIG_PATH", str(config_a))
    reset_extensions_config()
    resolved_a = resolve_shared_config_path()
    assert resolved_a is not None
    assert resolved_a == config_a
    prompt_module._check_shared_skills_cache_reset()
    generation = prompt_module.SKILLS_CACHE_RESET_MARKER.publish(resolved_a)
    assert generation is not None
    tracker.note_own_publication(generation)

    # Next test switches DEER_FLOW_EXTENSIONS_CONFIG_PATH to config B.
    monkeypatch.setenv("DEER_FLOW_EXTENSIONS_CONFIG_PATH", str(config_b))
    reset_extensions_config()
    resolved_b = resolve_shared_config_path()
    assert resolved_b is not None
    assert resolved_b == config_b
    tracker._last_poll_at = None

    # Without reset, _last_config_path != config_b triggers full invalidation.
    _seed_cache()
    leaked_event = prompt_module._ensure_enabled_skills_cache()
    assert not leaked_event.is_set()
    with prompt_module._enabled_skills_lock:
        assert prompt_module._enabled_skills_refresh_active is True
    assert len(refresh_starts) == 1

    # After reset clears _last_config_path, config B is adopted silently.
    tracker.reset()
    _seed_cache()
    isolated_event = prompt_module._ensure_enabled_skills_cache()
    assert isolated_event.is_set()
    with prompt_module._enabled_skills_lock:
        assert prompt_module._enabled_skills_refresh_active is False
    assert len(refresh_starts) == 1


def test_conftest_autouse_fixture_isolates_foreign_publication_between_tests(tmp_path: Path) -> None:
    config_path = _write_extensions_config(tmp_path / "extensions_config.json")
    probe = tmp_path / "test_probe_skills_cache_isolation.py"
    probe.write_text(
        "from types import SimpleNamespace\n"
        "from deerflow.agents.lead_agent import prompt as prompt_module\n"
        "from deerflow.config.shared_reset_marker import resolve_shared_config_path\n"
        "\n"
        "PUBLISHED = False\n"
        "\n"
        "def test_first_publishes_foreign_marker():\n"
        "    global PUBLISHED\n"
        "    tracker = prompt_module._skills_cache_reset_tracker\n"
        "    tracker.reset()\n"
        "    prompt_module._check_shared_skills_cache_reset()\n"
        "    config_path = resolve_shared_config_path()\n"
        "    assert config_path is not None\n"
        "    assert prompt_module.SKILLS_CACHE_RESET_MARKER.publish(config_path) is not None\n"
        "    tracker._last_poll_at = None\n"
        "    PUBLISHED = True\n"
        "\n"
        "def test_second_keeps_seeded_cache(monkeypatch):\n"
        "    assert PUBLISHED is True\n"
        "    refresh_starts = []\n"
        "    monkeypatch.setattr(prompt_module, '_start_enabled_skills_refresh_thread', lambda: refresh_starts.append(True))\n"
        "    with prompt_module._enabled_skills_lock:\n"
        "        prompt_module._enabled_skills_cache = [SimpleNamespace(name='seeded')]\n"
        "        prompt_module._enabled_skills_refresh_active = False\n"
        "        prompt_module._enabled_skills_refresh_event.clear()\n"
        "    try:\n"
        "        event = prompt_module._ensure_enabled_skills_cache()\n"
        "        assert event.is_set()\n"
        "        assert refresh_starts == []\n"
        "        with prompt_module._enabled_skills_lock:\n"
        "            assert prompt_module._enabled_skills_refresh_active is False\n"
        "    finally:\n"
        "        prompt_module._get_cached_skills_prompt_section.cache_clear()\n"
        "        with prompt_module._enabled_skills_lock:\n"
        "            prompt_module._enabled_skills_cache = None\n"
        "            prompt_module._enabled_skills_by_config_cache.clear()\n"
        "            prompt_module._enabled_skills_refresh_active = False\n"
        "            prompt_module._enabled_skills_refresh_version = 0\n"
        "            prompt_module._enabled_skills_refresh_event.clear()\n"
        "            prompt_module._enabled_skills_refresh_waiters.clear()\n"
        "        prompt_module._skills_cache_reset_tracker.reset()\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env["DEER_FLOW_CONFIG_PATH"] = str(tmp_path / "config.yaml")
    env["DEER_FLOW_EXTENSIONS_CONFIG_PATH"] = str(config_path)
    env["PYTHONPATH"] = os.pathsep.join([str(_BACKEND / "packages" / "harness"), str(_BACKEND), str(_BACKEND / "tests")])
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "conftest", "-o", "addopts=", str(probe), "-q", "--tb=short"],
        cwd=_BACKEND,
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr
