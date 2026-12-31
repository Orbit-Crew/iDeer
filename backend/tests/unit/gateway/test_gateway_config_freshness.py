"""Regression tests for gateway config freshness on the request hot path.

Bytedance/deer-flow issue #3107 BUG-001: the worker and lead-agent path
captured ``app.state.config`` at gateway startup. ``config.yaml`` edits during
runtime were therefore ignored — ``get_app_config()``'s mtime-based reload
existed but was bypassed because the snapshot object was passed through
explicitly.

These tests pin the desired behaviour: a request-time ``get_config`` call must
observe the most recent on-disk ``config.yaml`` (mtime reload), and the
runtime ``ContextVar`` override must keep working for per-request injection.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
import yaml
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import deerflow.config.app_config as app_config_module
from app.gateway import deps as gateway_deps
from app.gateway.deps import get_config
from deerflow.config.app_config import (
    AppConfig,
    get_app_config,
    pop_current_app_config,
    push_current_app_config,
    reset_app_config,
    set_app_config,
)
from deerflow.config.sandbox_config import SandboxConfig


@pytest.fixture(autouse=True)
def _isolate_app_config_singleton():
    """Ensure each test starts with a clean module-level cache."""
    reset_app_config()
    yield
    reset_app_config()


def _write_config_yaml(
    path: Path,
    *,
    log_level: str,
    checkpoint_channel_mode: str | None = None,
) -> None:
    database = (
        ""
        if checkpoint_channel_mode is None
        else f"""
database:
  checkpoint_channel_mode: {checkpoint_channel_mode}
"""
    )
    path.write_text(
        f"""
sandbox:
  use: deerflow.sandbox.local.provider:LocalSandboxProvider
log_level: {log_level}
{database}""".strip()
        + "\n",
        encoding="utf-8",
    )


def _build_app() -> FastAPI:
    app = FastAPI()

    @app.get("/probe")
    def probe(cfg: AppConfig = Depends(get_config)):
        return {"log_level": cfg.log_level}

    return app


def test_get_config_reflects_file_mtime_reload(tmp_path, monkeypatch):
    """Editing config.yaml at runtime must be visible to /probe without restart.

    This is the literal repro for the issue: the gateway must not freeze the
    config to whatever was on disk when the process started.
    """
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))

    app = _build_app()
    client = TestClient(app)
    assert client.get("/probe").json() == {"log_level": "info"}

    # Edit the file and bump its mtime — simulating a maintainer changing
    # max_tokens / model settings in production while the gateway is live.
    _write_config_yaml(config_file, log_level="debug")
    future_mtime = config_file.stat().st_mtime + 5
    os.utime(config_file, (future_mtime, future_mtime))

    assert client.get("/probe").json() == {"log_level": "debug"}


def _install_edit_during_load(monkeypatch, config_file: Path, *, log_level: str) -> None:
    """Rewrite ``config_file`` once, from inside the next config load.

    ``AppConfig._check_config_version`` runs after the YAML has been parsed and
    before the loader records its cache metadata, so an edit written there
    lands in exactly the window between "content parsed" and "signature
    recorded".
    """
    original = AppConfig._check_config_version.__func__
    fired = False

    def racy(cls, config_data, resolved_path):
        nonlocal fired
        if not fired:
            fired = True
            _write_config_yaml(config_file, log_level=log_level)
        return original(cls, config_data, resolved_path)

    monkeypatch.setattr(AppConfig, "_check_config_version", classmethod(racy))


def test_edit_landing_during_load_is_applied_on_the_next_call(tmp_path, monkeypatch):
    """An edit that lands while the previous edit is being loaded must not be lost.

    The loader used to parse the file and then hash the file again to record
    the cache signature. A write between those two reads left the cache holding
    the older content under the newer content's signature, so ``get_app_config``
    saw "unchanged" forever after and the edit only surfaced on the *next* edit.
    """
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))
    assert get_app_config().log_level == "info"

    _write_config_yaml(config_file, log_level="warning")  # edit #1: triggers a reload
    _install_edit_during_load(monkeypatch, config_file, log_level="debug")  # edit #2: lands mid-load

    assert get_app_config().log_level == "warning"  # the load that was in flight parsed edit #1
    assert get_app_config().log_level == "debug"  # edit #2 must be visible on the very next call


def test_recorded_signature_is_the_signature_of_the_parsed_content(tmp_path, monkeypatch):
    """The cache metadata must describe the bytes that were parsed, not whatever is on disk afterwards."""
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))
    assert get_app_config().log_level == "info"

    _write_config_yaml(config_file, log_level="warning")
    parsed_bytes = config_file.read_bytes()
    _install_edit_during_load(monkeypatch, config_file, log_level="debug")

    assert get_app_config().log_level == "warning"

    recorded = app_config_module._app_config_signature
    assert recorded is not None
    assert recorded[1] == len(parsed_bytes)
    assert recorded[2] == hashlib.sha256(parsed_bytes).hexdigest()
    assert recorded != app_config_module._get_config_signature(config_file)  # disk already holds edit #2


def test_post_read_stat_change_publishes_no_stat_key(tmp_path, monkeypatch):
    """A change landing between the pre-read stat and the parse must not publish that stat key.

    Publishing the pre-read key would let a later revert of the file to that
    key serve the intermediate parse forever; recording ``None`` forces the
    next call through the signature probe instead.
    """
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))
    assert get_app_config().log_level == "info"

    _write_config_yaml(config_file, log_level="warning")  # edit #1: triggers a reload
    _install_edit_during_load(monkeypatch, config_file, log_level="debug")  # edit #2 lands mid-load

    assert get_app_config().log_level == "warning"  # the in-flight load parsed edit #1
    assert app_config_module._app_config_stat_key is None
    assert get_app_config().log_level == "debug"  # edit #2 must be visible on the very next call
    assert app_config_module._app_config_stat_key is not None


def test_parsed_content_is_the_signed_content_even_across_an_edit_and_revert(tmp_path, monkeypatch):
    """Signing the file before parsing it is not enough: the parsed bytes must *be* the signed bytes.

    A loader that hashes the file, then re-opens it to parse, can parse a
    revision it never signed. If that revision is then reverted, the disk
    matches the recorded signature again and the stale parse is served
    forever. Reading once and parsing those bytes makes the scenario moot.
    """
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))
    assert get_app_config().log_level == "info"

    _write_config_yaml(config_file, log_level="warning")  # edit #1: triggers a reload
    real_read = app_config_module._read_config_with_signature
    fired = False

    def read_then_edit(path):
        nonlocal fired
        result = real_read(path)
        if not fired:  # edit #2 lands right after the signed read, before parsing
            fired = True
            _write_config_yaml(config_file, log_level="debug")
        return result

    monkeypatch.setattr(app_config_module, "_read_config_with_signature", read_then_edit)

    assert get_app_config().log_level == "warning"  # what was signed is what was parsed

    _write_config_yaml(config_file, log_level="warning")  # edit #3 reverts edit #2; disk matches the recorded signature again
    assert get_app_config().log_level == "warning"  # correct for the disk; a re-reading loader would serve "debug" here forever


def test_get_config_respects_runtime_context_override(tmp_path, monkeypatch):
    """Per-request ``push_current_app_config`` injection must still win."""
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))

    override = AppConfig(sandbox=SandboxConfig(use="test"), log_level="trace")
    push_current_app_config(override)
    try:
        app = _build_app()
        client = TestClient(app)
        assert client.get("/probe").json() == {"log_level": "trace"}
    finally:
        pop_current_app_config()


def test_get_config_respects_test_set_app_config():
    """``set_app_config`` (used by upload/skills router tests) keeps working."""
    injected = AppConfig(sandbox=SandboxConfig(use="test"), log_level="warning")
    set_app_config(injected)

    app = _build_app()
    client = TestClient(app)
    assert client.get("/probe").json() == {"log_level": "warning"}


def test_run_context_app_config_reflects_yaml_edit(tmp_path, monkeypatch):
    """``RunContext.app_config`` must follow live `config.yaml` edits.

    BUG-001 review feedback: the run-context that feeds worker / lead-agent
    factories must observe the same mtime reload that `get_config()` does;
    otherwise stale config slips back in through the run path even after the
    request dependency is fixed.
    """
    from unittest.mock import MagicMock

    from app.gateway.deps import get_run_context

    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))

    app = FastAPI()
    # Sentinel values for the rest of the RunContext wiring — we only care
    # about ``ctx.app_config`` for this assertion.
    app.state.checkpointer = MagicMock()
    app.state.store = MagicMock()
    app.state.run_event_store = MagicMock()
    app.state.run_events_config = {"frozen": "startup"}
    app.state.thread_store = MagicMock()

    @app.get("/run-ctx-log-level")
    def probe(ctx=Depends(get_run_context)):
        return {
            "log_level": ctx.app_config.log_level,
            "run_events_config": ctx.run_events_config,
        }

    client = TestClient(app)
    first = client.get("/run-ctx-log-level").json()
    assert first == {"log_level": "info", "run_events_config": {"frozen": "startup"}}

    _write_config_yaml(config_file, log_level="debug")
    future_mtime = config_file.stat().st_mtime + 5
    os.utime(config_file, (future_mtime, future_mtime))

    second = client.get("/run-ctx-log-level").json()
    # app_config follows the edit; run_events_config stays frozen to the
    # startup snapshot we wrote onto app.state above.
    assert second == {"log_level": "debug", "run_events_config": {"frozen": "startup"}}


def test_run_context_freezes_checkpoint_channel_mode_at_startup(tmp_path, monkeypatch):
    from unittest.mock import MagicMock

    from app.gateway.deps import get_run_context

    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info", checkpoint_channel_mode="delta")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))

    request = MagicMock()
    request.app.state.checkpointer = MagicMock()
    request.app.state.store = MagicMock()
    request.app.state.run_event_store = MagicMock()
    request.app.state.run_events_config = {"frozen": "startup"}
    request.app.state.thread_store = MagicMock()
    request.app.state.checkpoint_channel_mode = "full"

    ctx = get_run_context(request)
    assert ctx.app_config.database.checkpoint_channel_mode == "delta"
    assert ctx.checkpoint_channel_mode == "full"


def test_hot_cache_hit_uses_single_stat_key_probe_without_signature_hash(tmp_path, monkeypatch):
    """A hot hit must do one stat-key probe and no SHA-256 signature probe."""
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))

    initial = get_app_config()
    recorded_stat_key = app_config_module._app_config_stat_key
    assert recorded_stat_key == (config_file.stat().st_mtime_ns, config_file.stat().st_size, config_file.stat().st_ino)

    real_stat_key = app_config_module._get_config_stat_key
    stat_key_calls: list[Path] = []

    def counting_stat_key(path: Path):
        stat_key_calls.append(path)
        return real_stat_key(path)

    def _forbidden(name):
        def _raise(_path):
            raise AssertionError(f"{name} must not run on a hot cache hit")

        return _raise

    monkeypatch.setattr(app_config_module, "_get_config_stat_key", counting_stat_key)
    monkeypatch.setattr(app_config_module, "_get_config_signature", _forbidden("_get_config_signature"))
    monkeypatch.setattr(app_config_module, "_read_config_with_signature", _forbidden("_read_config_with_signature"))
    monkeypatch.setattr(app_config_module, "_get_config_mtime", _forbidden("_get_config_mtime"))

    result = get_app_config()

    assert result is initial
    assert app_config_module._app_config is initial
    assert len(stat_key_calls) == 1
    assert stat_key_calls[0].resolve() == config_file.resolve()


def test_stat_key_mtime_ns_change_only_triggers_reload(tmp_path, monkeypatch):
    """A 1ns mtime change (below float-mtime resolution) must still reload."""
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))
    initial = get_app_config()
    recorded_stat_key = app_config_module._app_config_stat_key
    assert recorded_stat_key is not None

    st = config_file.stat()
    os.utime(config_file, ns=(st.st_atime_ns, st.st_mtime_ns + 1))

    reloaded = get_app_config()
    assert reloaded is not initial
    assert reloaded.log_level == "info"
    assert app_config_module._app_config_stat_key == (recorded_stat_key[0] + 1, recorded_stat_key[1], recorded_stat_key[2])


def test_stat_key_size_change_only_triggers_reload(tmp_path, monkeypatch):
    """A size change with mtime_ns restored must still reload."""
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))
    initial = get_app_config()
    recorded_stat_key = app_config_module._app_config_stat_key
    assert recorded_stat_key is not None
    original_st = config_file.stat()

    _write_config_yaml(config_file, log_level="debug")  # longer content
    os.utime(config_file, ns=(original_st.st_atime_ns, original_st.st_mtime_ns))

    reloaded = get_app_config()
    assert reloaded is not initial
    assert reloaded.log_level == "debug"
    new_stat_key = app_config_module._app_config_stat_key
    assert new_stat_key is not None
    assert new_stat_key[0] == recorded_stat_key[0]  # mtime_ns restored
    assert new_stat_key[1] != recorded_stat_key[1]  # size differs
    assert new_stat_key[2] == recorded_stat_key[2]  # same inode


def test_atomic_replace_same_mtime_and_size_triggers_reload_on_inode_change(tmp_path, monkeypatch):
    """os.replace with identical bytes/mtime/size but a new inode must reload."""
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))
    initial = get_app_config()
    recorded_stat_key = app_config_module._app_config_stat_key
    assert recorded_stat_key is not None
    original_st = config_file.stat()

    staging = tmp_path / "config.yaml.new"
    _write_config_yaml(staging, log_level="info")  # identical bytes
    os.replace(staging, config_file)
    os.utime(config_file, ns=(original_st.st_atime_ns, original_st.st_mtime_ns))

    replaced_st = config_file.stat()
    assert replaced_st.st_mtime_ns == recorded_stat_key[0]
    assert replaced_st.st_size == recorded_stat_key[1]
    assert replaced_st.st_ino != recorded_stat_key[2]

    reloaded = get_app_config()
    assert reloaded is not initial
    assert reloaded.log_level == "info"
    assert app_config_module._app_config_stat_key == (recorded_stat_key[0], recorded_stat_key[1], replaced_st.st_ino)


def test_failed_reload_preserves_previous_cache_and_stat_key(tmp_path, monkeypatch):
    """A failed reload must not clobber the previous valid cache or stat key."""
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))
    initial = get_app_config()
    recorded_stat_key = app_config_module._app_config_stat_key
    recorded_signature = app_config_module._app_config_signature
    recorded_path = app_config_module._app_config_path
    assert recorded_stat_key is not None

    config_file.write_text("broken: [invalid", encoding="utf-8")
    future_mtime = config_file.stat().st_mtime + 5
    os.utime(config_file, (future_mtime, future_mtime))

    with pytest.raises(yaml.YAMLError):
        get_app_config()

    assert app_config_module._app_config is initial
    assert app_config_module._app_config_stat_key == recorded_stat_key
    assert app_config_module._app_config_signature == recorded_signature
    assert app_config_module._app_config_path == recorded_path

    _write_config_yaml(config_file, log_level="debug")
    future_mtime = config_file.stat().st_mtime + 5
    os.utime(config_file, (future_mtime, future_mtime))
    reloaded = get_app_config()
    assert reloaded is not initial
    assert reloaded.log_level == "debug"
    assert app_config_module._app_config_stat_key != recorded_stat_key


def test_reset_and_set_app_config_clear_stat_key(tmp_path, monkeypatch):
    config_file = tmp_path / "config.yaml"
    _write_config_yaml(config_file, log_level="info")
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_file))
    assert get_app_config().log_level == "info"
    assert app_config_module._app_config_stat_key is not None

    reset_app_config()
    assert app_config_module._app_config is None
    assert app_config_module._app_config_stat_key is None

    assert get_app_config().log_level == "info"
    assert app_config_module._app_config_stat_key is not None

    custom = AppConfig(sandbox=SandboxConfig(use="test"), log_level="warning")
    set_app_config(custom)
    assert app_config_module._app_config is custom
    assert app_config_module._app_config_stat_key is None


@pytest.mark.parametrize(
    "exception",
    [
        FileNotFoundError("config.yaml not found"),
        PermissionError("config.yaml not readable"),
        ValueError("invalid config"),
        RuntimeError("yaml parse error"),
    ],
)
def test_get_config_returns_503_on_any_load_failure(monkeypatch, exception):
    """Any failure to materialise the config must surface as 503, not 500.

    Bytedance/deer-flow issue #3107 BUG-001 review: the original snapshot
    contract returned 503 when ``app.state.config is None``. The first cut of
    this fix only mapped ``FileNotFoundError`` to 503, which left
    ``PermissionError`` / ``yaml.YAMLError`` / ``ValidationError`` etc. bubbling
    up as 500. Catch every load failure at the request boundary.
    """

    def _broken_get_app_config():
        raise exception

    monkeypatch.setattr(gateway_deps, "get_app_config", _broken_get_app_config)

    app = _build_app()
    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/probe")

    assert response.status_code == 503
    assert response.json() == {"detail": "Configuration not available"}


# --- S4 (P0-6.3c): per-request immutable AppConfig snapshot middleware ---


def _sentinel_config():
    return AppConfig(sandbox=SandboxConfig(use="test"), log_level="trace")


def _run_asgi(app, scope):
    import asyncio

    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return sent


def _http_scope(path: str) -> dict:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [],
        "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
    }


def test_snapshot_middleware_loads_once_and_pins_snapshot_for_repeated_reads(monkeypatch):
    from app.gateway import app as gateway_app_module
    from deerflow.config.app_config import peek_current_app_config

    sentinel = _sentinel_config()
    calls = []

    def fake_get_app_config():
        calls.append(1)
        return sentinel

    monkeypatch.setattr(gateway_app_module, "get_app_config", fake_get_app_config)

    observed: list[object] = []
    seen_inside: list[object] = []

    async def inner(scope, receive, send):
        seen_inside.append(peek_current_app_config())
        for _ in range(10):
            observed.append(app_config_module.get_app_config())
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = gateway_app_module.AppConfigSnapshotMiddleware(inner)
    sent = _run_asgi(middleware, _http_scope("/probe"))

    assert sent[0]["status"] == 200
    assert calls == [1], "get_app_config must be resolved exactly once per request"
    assert seen_inside == [sentinel]
    assert len(observed) == 10
    assert all(item is sentinel for item in observed)
    # pop in finally: no ContextVar leak into the next request / test.
    assert peek_current_app_config() is None
    assert app_config_module._current_app_config_stack.get() == ()


def test_snapshot_middleware_second_request_loads_again(monkeypatch):
    from app.gateway import app as gateway_app_module

    sentinel = _sentinel_config()
    calls = []

    def fake_get_app_config():
        calls.append(1)
        return sentinel

    monkeypatch.setattr(gateway_app_module, "get_app_config", fake_get_app_config)

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = gateway_app_module.AppConfigSnapshotMiddleware(inner)
    _run_asgi(middleware, _http_scope("/probe"))
    _run_asgi(middleware, _http_scope("/probe"))
    assert calls == [1, 1]


def test_snapshot_middleware_bypasses_health(monkeypatch):
    from app.gateway import app as gateway_app_module

    def fake_get_app_config():
        raise AssertionError("health must not load config")

    monkeypatch.setattr(gateway_app_module, "get_app_config", fake_get_app_config)

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = gateway_app_module.AppConfigSnapshotMiddleware(inner)
    sent = _run_asgi(middleware, _http_scope("/health"))
    assert sent[0]["status"] == 200


def test_snapshot_middleware_skips_non_http_scopes(monkeypatch):
    from app.gateway import app as gateway_app_module

    def fake_get_app_config():
        raise AssertionError("non-http scopes must not load config")

    monkeypatch.setattr(gateway_app_module, "get_app_config", fake_get_app_config)

    async def inner(scope, receive, send):
        await send({"type": "websocket.accept"})

    async def receive():
        return {"type": "websocket.connect"}

    async def send(message):
        pass

    middleware = gateway_app_module.AppConfigSnapshotMiddleware(inner)
    import asyncio

    asyncio.run(middleware({"type": "websocket", "path": "/ws", "headers": []}, receive, send))


def test_snapshot_middleware_load_failure_skips_push_and_preserves_downstream(monkeypatch):
    from app.gateway import app as gateway_app_module
    from deerflow.config.app_config import peek_current_app_config

    def fake_get_app_config():
        raise RuntimeError("broken config")

    monkeypatch.setattr(gateway_app_module, "get_app_config", fake_get_app_config)
    seen_inside: list[object] = []

    async def inner(scope, receive, send):
        seen_inside.append(peek_current_app_config())
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    middleware = gateway_app_module.AppConfigSnapshotMiddleware(inner)
    sent = _run_asgi(middleware, _http_scope("/probe"))
    assert sent[0]["status"] == 200
    assert seen_inside == [None]
    assert peek_current_app_config() is None
    assert app_config_module._current_app_config_stack.get() == ()


def test_snapshot_middleware_pops_on_downstream_exception(monkeypatch):
    import asyncio

    from app.gateway import app as gateway_app_module
    from deerflow.config.app_config import peek_current_app_config

    sentinel = _sentinel_config()
    monkeypatch.setattr(gateway_app_module, "get_app_config", lambda: sentinel)

    async def inner(scope, receive, send):
        assert peek_current_app_config() is sentinel
        raise ValueError("boom")

    middleware = gateway_app_module.AppConfigSnapshotMiddleware(inner)

    async def _invoke():
        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            raise AssertionError("no response expected")

        await middleware(_http_scope("/probe"), receive, send)

    with pytest.raises(ValueError, match="boom"):
        asyncio.run(_invoke())
    assert peek_current_app_config() is None
    assert app_config_module._current_app_config_stack.get() == ()


def test_snapshot_middleware_pins_snapshot_for_fastapi_probe(monkeypatch):
    from app.gateway import app as gateway_app_module

    sentinel = _sentinel_config()
    calls = []

    def fake_get_app_config():
        calls.append(1)
        return sentinel

    monkeypatch.setattr(gateway_app_module, "get_app_config", fake_get_app_config)

    app = _build_app()
    app.add_middleware(gateway_app_module.AppConfigSnapshotMiddleware)
    client = TestClient(app)
    assert client.get("/probe").json() == {"log_level": "trace"}
    assert calls == [1]
    assert app_config_module.peek_current_app_config() is None


def test_snapshot_middleware_preserves_503_when_config_fails(monkeypatch):
    from app.gateway import app as gateway_app_module

    def _broken():
        raise RuntimeError("broken config")

    monkeypatch.setattr(gateway_app_module, "get_app_config", _broken)
    monkeypatch.setattr(gateway_deps, "get_app_config", _broken)

    app = _build_app()
    app.add_middleware(gateway_app_module.AppConfigSnapshotMiddleware)
    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/probe")
    assert response.status_code == 503
    assert response.json() == {"detail": "Configuration not available"}
