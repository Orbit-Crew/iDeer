"""Run wall-clock timeout: ``asyncio.timeout`` around streaming (P0-4d).

A stalled run must terminate with ``RunStatus.timeout`` instead of hanging
forever, and a durable cancellation that wins the race must never be
overwritten by the timeout handler.
"""

from __future__ import annotations

import asyncio
import time
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from deerflow.config.app_config import AppConfig, LlmCallConfig
from deerflow.config.sandbox_config import SandboxConfig
from deerflow.runtime.runs.manager import RunStartOutcome
from deerflow.runtime.runs.schemas import RunStatus
from deerflow.runtime.runs.worker import run_agent


def _make_record(**overrides):
    record = MagicMock()
    record.run_id = "run_1"
    record.thread_id = "thread_1"
    record.assistant_id = "lead_agent"
    record.model_name = None
    record.abort_event = MagicMock()
    record.abort_event.is_set.return_value = False
    record.abort_action = "interrupt"
    record.status = RunStatus.running
    record.ownership_lost = False
    record.finalizing = False
    record.task = None
    record.user_id = None
    record.metadata = {}
    record.error = None
    record.stop_reason = None
    record.goal_verdict = None
    record.terminal_status_persisted = True
    record.rollback_finalization_pending = False
    for key, value in overrides.items():
        setattr(record, key, value)
    return record


def _make_ctx(**overrides):
    ctx = MagicMock()
    ctx.checkpointer = None
    ctx.store = None
    ctx.event_store = None
    ctx.run_events_config = None
    ctx.thread_store = None
    ctx.app_config = None
    ctx.mcp_task_repo = None
    ctx.checkpoint_channel_mode = "full"
    ctx.on_run_completed = None
    ctx.on_run_admitted = None
    ctx.conversation_reader = None
    ctx.agent_runs = None
    ctx.scheduler_capability = None
    ctx.scheduled_task_runtime = None
    for key, value in overrides.items():
        setattr(ctx, key, value)
    return ctx


def _make_bridge():
    bridge = MagicMock()
    bridge.publish = AsyncMock()
    bridge.publish_end = AsyncMock()
    bridge.cleanup = AsyncMock()
    return bridge


def _make_run_manager():
    run_manager = MagicMock()
    run_manager.set_status = AsyncMock()
    run_manager.set_status_if_not_cancelled = AsyncMock(return_value=None)
    run_manager.set_finalizing = AsyncMock()
    run_manager.wait_for_prior_finalizing = AsyncMock()
    run_manager.try_start = AsyncMock(return_value=RunStartOutcome.started)
    run_manager.has_later_started_run = AsyncMock(return_value=False)
    run_manager.persist_current_status = AsyncMock()
    run_manager.persist_current_record = AsyncMock(return_value=True)
    run_manager.update_run_progress = AsyncMock()
    run_manager.update_run_completion = AsyncMock()
    run_manager.update_finalizing_progress = AsyncMock()
    run_manager.update_model_name = AsyncMock()
    run_manager.cleanup = AsyncMock()
    run_manager.heartbeat_enabled = False
    return run_manager


def _app_config(run_timeout_seconds):
    return AppConfig(sandbox=SandboxConfig(use="local"), llm_call=LlmCallConfig(run_timeout_seconds=run_timeout_seconds))


class StalledAgent:
    """Agent whose stream never yields (simulates a hung run)."""

    metadata: dict = {}

    async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
        await asyncio.sleep(60)
        yield {"messages": []}  # pragma: no cover - timeout fires first


class _EmptyAgent:
    metadata: dict = {}

    async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
        return
        yield  # pragma: no cover


class _InternalTimeoutAgent:
    """Agent whose stream raises an internal TimeoutError (not the wall clock)."""

    metadata: dict = {}

    async def astream(self, graph_input, config=None, stream_mode=None, subgraphs=False):
        raise TimeoutError("internal tool timeout")
        yield  # pragma: no cover


class TestLlmCallConfigRunTimeout:
    def test_default_is_above_default_subagent_timeout(self):
        assert LlmCallConfig().run_timeout_seconds == 2100.0

    def test_none_disables_timeout(self):
        assert LlmCallConfig(run_timeout_seconds=None).run_timeout_seconds is None

    @pytest.mark.parametrize("value", [True, False])
    def test_rejects_booleans(self, value):
        with pytest.raises(ValidationError, match="not a boolean"):
            LlmCallConfig(run_timeout_seconds=value)

    @pytest.mark.parametrize("value", [0, 0.0, -1.0])
    def test_rejects_non_positive(self, value):
        with pytest.raises(ValidationError):
            LlmCallConfig(run_timeout_seconds=value)


class TestRunWallClockTimeout:
    @pytest.mark.asyncio
    async def test_stalled_stream_times_out_with_timeout_status(self):
        bridge = _make_bridge()
        run_manager = _make_run_manager()
        record = _make_record()
        ctx = _make_ctx(app_config=_app_config(0.05))

        started_at = time.monotonic()
        await asyncio.wait_for(
            run_agent(
                bridge,
                run_manager,
                record,
                ctx=ctx,
                agent_factory=lambda *, config, **_kwargs: StalledAgent(),
                graph_input={"messages": []},
                config={},
            ),
            timeout=3,
        )
        elapsed = time.monotonic() - started_at

        # The 0.05s wall-clock timeout must fire long before the stalled
        # agent's 60s sleep ends. Keep generous headroom for asyncio
        # scheduling + teardown under pytest-xdist load (was < 2.0, which
        # flaked at ~2.1-2.2s); the outer wait_for(3) still bounds the test.
        assert elapsed < 5.0
        run_manager.set_status_if_not_cancelled.assert_any_call(
            "run_1",
            RunStatus.timeout,
            error="Run exceeded wall-clock timeout (0.05s)",
        )
        assert not any(call.args[1] == RunStatus.error for call in run_manager.set_status_if_not_cancelled.await_args_list)

    @pytest.mark.asyncio
    async def test_timeout_does_not_overwrite_cancellation(self):
        bridge = _make_bridge()
        run_manager = _make_run_manager()

        async def _cancel_wins(run_id, status, **kwargs):
            # Durable cancellation already won: refuse the timeout status and
            # hand back the cancel action, as the real manager does.
            return "interrupt"

        run_manager.set_status_if_not_cancelled = AsyncMock(side_effect=_cancel_wins)
        record = _make_record()
        ctx = _make_ctx(app_config=_app_config(0.05))

        await asyncio.wait_for(
            run_agent(
                bridge,
                run_manager,
                record,
                ctx=ctx,
                agent_factory=lambda *, config, **_kwargs: StalledAgent(),
                graph_input={"messages": []},
                config={},
            ),
            timeout=3,
        )

        # The timeout was attempted, but cancellation won the terminal state.
        assert any(call.args[1] == RunStatus.timeout for call in run_manager.set_status_if_not_cancelled.await_args_list)
        run_manager.set_status.assert_any_call("run_1", RunStatus.interrupted)
        assert not any(call.args[1] == RunStatus.timeout for call in run_manager.set_status.await_args_list)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("run_timeout", [60.0, None])
    async def test_internal_timeout_error_is_error_not_timeout(self, run_timeout):
        """An internal TimeoutError inside streaming is a run error, not a
        wall-clock timeout -- even when a wall-clock cap is configured, and
        when the cap is disabled (None)."""
        bridge = _make_bridge()
        run_manager = _make_run_manager()
        record = _make_record()
        ctx = _make_ctx(app_config=_app_config(run_timeout))

        await asyncio.wait_for(
            run_agent(
                bridge,
                run_manager,
                record,
                ctx=ctx,
                agent_factory=lambda *, config, **_kwargs: _InternalTimeoutAgent(),
                graph_input={"messages": []},
                config={},
            ),
            timeout=3,
        )

        assert not any(call.args[1] == RunStatus.timeout for call in run_manager.set_status_if_not_cancelled.await_args_list)
        assert any(call.args[1] == RunStatus.error and "internal tool timeout" in str(call.kwargs.get("error", "")) for call in run_manager.set_status_if_not_cancelled.await_args_list)

    @pytest.mark.asyncio
    async def test_none_timeout_disables_wall_clock_cap(self):
        bridge = _make_bridge()
        run_manager = _make_run_manager()
        record = _make_record()
        ctx = _make_ctx(app_config=_app_config(None))

        await asyncio.wait_for(
            run_agent(
                bridge,
                run_manager,
                record,
                ctx=ctx,
                agent_factory=lambda *, config, **_kwargs: _EmptyAgent(),
                graph_input={"messages": []},
                config={},
            ),
            timeout=3,
        )

        assert not any(call.args[1] == RunStatus.timeout for call in run_manager.set_status_if_not_cancelled.await_args_list)
