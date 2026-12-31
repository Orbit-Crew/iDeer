"""Additional tests for llm_error_handling_middleware — coverage gaps."""

from __future__ import annotations

import asyncio
import inspect
import threading
import uuid
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import ReadError
from langchain_core.callbacks import AsyncCallbackManager, BaseCallbackManager, CallbackManager
from langchain_core.callbacks.manager import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGenerationChunk
from langchain_core.runnables.config import var_child_runnable_config

from deerflow.agents.middlewares.llm_error_handling_middleware import (
    LLMErrorHandlingMiddleware,
    _extract_error_code,
    _extract_error_detail,
    _extract_retry_after_ms,
    _extract_status_code,
    _matches_any,
    _TokenEmissionProbe,
)
from deerflow.config.app_config import AppConfig
from deerflow.config.sandbox_config import SandboxConfig


def _make_app_config() -> AppConfig:
    return AppConfig(sandbox=SandboxConfig(use="test"))


def _build_middleware(**attrs: int) -> LLMErrorHandlingMiddleware:
    middleware = LLMErrorHandlingMiddleware(app_config=_make_app_config())
    for key, value in attrs.items():
        setattr(middleware, key, value)
    return middleware


def _mid_stream_request(model_name: str) -> SimpleNamespace:
    """Request with a unique (provider, model) circuit identity.

    Model-less ``SimpleNamespace()`` requests share the instance fallback
    circuit state; a distinct model name keeps each mid-stream test's
    circuit accounting isolated from the other tests in this file.
    """
    return SimpleNamespace(model=SimpleNamespace(model_name=model_name))


def _emit_token_to_ambient_callbacks(token: str) -> None:
    """Simulate a streaming model dispatching one token to its callbacks.

    The real model handler (``_execute_model_*`` in langchain) calls
    ``model.invoke`` / ``model.ainvoke`` with no explicit config, so the
    token reaches every handler in the ambient ``RunnableConfig`` — the
    same config the middleware sees when it attaches its probe.
    """
    config = var_child_runnable_config.get()
    if not config:
        return
    for callback in config.get("callbacks") or []:
        callback.on_llm_new_token(token, run_id=uuid.uuid4())


async def _aemit_token_to_ambient_callbacks(token: str) -> None:
    config = var_child_runnable_config.get()
    if not config:
        return
    for callback in config.get("callbacks") or []:
        result = callback.on_llm_new_token(token, run_id=uuid.uuid4())
        if inspect.iscoroutine(result):
            await result


def _chunk_message(chunk) -> Any:
    message = getattr(chunk, "message", None)
    return message if message is not None else chunk


def _emit_chunk_to_ambient_callbacks(chunk) -> None:
    """Dispatch one streamed chunk through the ambient callbacks, as LangChain does.

    LangChain calls ``run_manager.on_llm_new_token(chunk.message.content,
    chunk=chunk)``. When the ambient ``callbacks`` is a
    ``BaseCallbackManager``, dispatch through a run manager built from its
    (possibly probe-patched) handlers so ``handle_event`` / ``run_inline``
    semantics are exercised; a plain list/tuple is called directly.
    """
    config = var_child_runnable_config.get()
    if not config:
        return
    callbacks = config.get("callbacks")
    message = _chunk_message(chunk)
    token = getattr(message, "content", "")
    if isinstance(callbacks, BaseCallbackManager):
        run_manager = CallbackManagerForLLMRun(
            run_id=uuid.uuid4(),
            handlers=list(callbacks.handlers),
            inheritable_handlers=list(callbacks.inheritable_handlers),
        )
        run_manager.on_llm_new_token(token, chunk=chunk)
    elif callbacks:
        for callback in callbacks:
            callback.on_llm_new_token(token, chunk=chunk, run_id=uuid.uuid4())


async def _aemit_chunk_to_ambient_callbacks(chunk) -> None:
    config = var_child_runnable_config.get()
    if not config:
        return
    callbacks = config.get("callbacks")
    message = _chunk_message(chunk)
    token = getattr(message, "content", "")
    if isinstance(callbacks, BaseCallbackManager):
        run_manager = AsyncCallbackManagerForLLMRun(
            run_id=uuid.uuid4(),
            handlers=list(callbacks.handlers),
            inheritable_handlers=list(callbacks.inheritable_handlers),
        )
        await run_manager.on_llm_new_token(token, chunk=chunk)
    elif callbacks:
        for callback in callbacks:
            result = callback.on_llm_new_token(token, chunk=chunk, run_id=uuid.uuid4())
            if inspect.iscoroutine(result):
                await result


def _tool_call_chunk() -> ChatGenerationChunk:
    return ChatGenerationChunk(
        message=AIMessageChunk(
            content="",
            tool_call_chunks=[{"name": "bash", "args": '{"cmd":', "id": "call_1", "index": 0}],
        )
    )


def _reasoning_chunk() -> ChatGenerationChunk:
    return ChatGenerationChunk(message=AIMessageChunk(content="", additional_kwargs={"reasoning_content": "thinking..."}))


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------


class TestMatchesAny:
    def test_match_found(self):
        assert _matches_any("server busy", ("server busy", "overloaded")) is True

    def test_no_match(self):
        assert _matches_any("all good", ("server busy", "overloaded")) is False

    def test_empty_patterns(self):
        assert _matches_any("anything", ()) is False

    def test_empty_detail(self):
        assert _matches_any("", ("busy",)) is False


class TestExtractErrorCode:
    def test_code_attr(self):
        exc = Exception()
        exc.code = "quota_exceeded"
        assert _extract_error_code(exc) == "quota_exceeded"

    def test_error_code_attr(self):
        exc = Exception()
        exc.error_code = "auth_failed"
        assert _extract_error_code(exc) == "auth_failed"

    def test_body_dict_nested(self):
        exc = Exception()
        exc.body = {"error": {"code": "rate_limited", "type": "too_many"}}
        assert _extract_error_code(exc) == "rate_limited"

    def test_body_dict_type_key(self):
        exc = Exception()
        exc.body = {"error": {"type": "auth_error"}}
        assert _extract_error_code(exc) == "auth_error"

    def test_no_code(self):
        exc = Exception()
        assert _extract_error_code(exc) is None

    def test_empty_code(self):
        exc = Exception()
        exc.code = ""
        assert _extract_error_code(exc) is None

    def test_body_not_dict(self):
        exc = Exception()
        exc.body = "string body"
        assert _extract_error_code(exc) is None


class TestExtractStatusCode:
    def test_status_code_attr(self):
        exc = Exception()
        exc.status_code = 503
        assert _extract_status_code(exc) == 503

    def test_status_attr(self):
        exc = Exception()
        exc.status = 429
        assert _extract_status_code(exc) == 429

    def test_response_attr(self):
        exc = Exception()
        exc.response = SimpleNamespace(status_code=500)
        assert _extract_status_code(exc) == 500

    def test_no_status(self):
        exc = Exception()
        assert _extract_status_code(exc) is None

    def test_non_int_status(self):
        exc = Exception()
        exc.status_code = "not_int"
        assert _extract_status_code(exc) is None


class TestExtractRetryAfterMs:
    def test_retry_after_ms_header(self):
        exc = Exception()
        exc.response = SimpleNamespace(headers={"retry-after-ms": "500"})
        assert _extract_retry_after_ms(exc) == 500

    def test_retry_after_seconds_header(self):
        exc = Exception()
        exc.response = SimpleNamespace(headers={"Retry-After": "2"})
        assert _extract_retry_after_ms(exc) == 2000

    def test_no_response(self):
        exc = Exception()
        assert _extract_retry_after_ms(exc) is None

    def test_no_headers(self):
        exc = Exception()
        exc.response = SimpleNamespace(headers=None)
        assert _extract_retry_after_ms(exc) is None

    def test_invalid_value(self):
        exc = Exception()
        exc.response = SimpleNamespace(headers={"retry-after-ms": "not_a_number"})
        result = _extract_retry_after_ms(exc)
        # Should try to parse as date or return None
        assert result is None or isinstance(result, int)

    def test_no_retry_after_header(self):
        exc = Exception()
        exc.response = SimpleNamespace(headers={"content-type": "text/plain"})
        assert _extract_retry_after_ms(exc) is None


class TestExtractErrorDetail:
    def test_str_repr(self):
        exc = ValueError("something broke")
        assert _extract_error_detail(exc) == "something broke"

    def test_empty_str_uses_message_attr(self):
        exc = Exception()
        exc.message = "fallback message"
        assert _extract_error_detail(exc) == "fallback message"

    def test_neither_str_nor_message(self):
        exc = ValueError()
        assert _extract_error_detail(exc) == "ValueError"


# ---------------------------------------------------------------------------
# _classify_error
# ---------------------------------------------------------------------------


class TestClassifyError:
    def test_quota_pattern(self):
        middleware = _build_middleware()
        exc = Exception("insufficient_quota for this account")
        retriable, reason = middleware._classify_error(exc)
        assert retriable is False
        assert reason == "quota"

    def test_auth_pattern(self):
        middleware = _build_middleware()
        exc = Exception("invalid api key")
        retriable, reason = middleware._classify_error(exc)
        assert retriable is False
        assert reason == "auth"

    def test_busy_pattern(self):
        middleware = _build_middleware()
        exc = Exception("server busy, try again")
        retriable, reason = middleware._classify_error(exc)
        assert retriable is True
        assert reason == "busy"

    def test_transient_by_status_code(self):
        middleware = _build_middleware()
        exc = Exception("error")
        exc.status_code = 503
        retriable, reason = middleware._classify_error(exc)
        assert retriable is True
        assert reason == "transient"

    def test_transient_by_class_name(self):
        middleware = _build_middleware()

        class APITimeoutError(Exception):
            pass

        exc = APITimeoutError("timeout")
        retriable, reason = middleware._classify_error(exc)
        assert retriable is True
        assert reason == "transient"

    def test_generic_error(self):
        middleware = _build_middleware()
        exc = Exception("something random")
        retriable, reason = middleware._classify_error(exc)
        assert retriable is False
        assert reason == "generic"

    def test_quota_by_error_code(self):
        middleware = _build_middleware()
        exc = Exception("error")
        exc.code = "billing"
        retriable, reason = middleware._classify_error(exc)
        assert retriable is False
        assert reason == "quota"

    def test_chinese_busy_pattern(self):
        middleware = _build_middleware()
        exc = Exception("服务繁忙")
        retriable, reason = middleware._classify_error(exc)
        assert retriable is True
        assert reason == "busy"

    def test_chinese_quota_pattern(self):
        middleware = _build_middleware()
        exc = Exception("额度不足")
        retriable, reason = middleware._classify_error(exc)
        assert retriable is False
        assert reason == "quota"

    def test_chinese_auth_pattern(self):
        middleware = _build_middleware()
        exc = Exception("未授权访问")
        retriable, reason = middleware._classify_error(exc)
        assert retriable is False
        assert reason == "auth"


# ---------------------------------------------------------------------------
# _build_retry_delay_ms
# ---------------------------------------------------------------------------


class TestBuildRetryDelayMs:
    def test_uses_retry_after_header(self):
        middleware = _build_middleware(retry_base_delay_ms=1000)
        exc = Exception("error")
        exc.response = SimpleNamespace(headers={"retry-after-ms": "300"})
        delay = middleware._build_retry_delay_ms(None, exc)
        assert delay == 300

    def test_decorrelated_jitter_within_window(self):
        """Upstream replaced deterministic exponential backoff with AWS-style
        decorrelated jitter: delay = randint(base, min(cap, max(base, seed*3)))."""
        middleware = _build_middleware(retry_base_delay_ms=1000, retry_cap_delay_ms=8000)
        exc = Exception("error")
        first = middleware._build_retry_delay_ms(None, exc)
        assert 1000 <= first <= 3000  # seed = base → window [base, base*3] pre-cap
        spread = {middleware._build_retry_delay_ms(1000, exc) for _ in range(60)}
        assert all(1000 <= d <= min(8000, 3000) for d in spread)
        assert len(spread) > 1  # jitter actually spreads retries

    def test_cap_delay(self):
        middleware = _build_middleware(retry_base_delay_ms=1000, retry_cap_delay_ms=3000)
        exc = Exception("error")
        for _ in range(30):
            delay = middleware._build_retry_delay_ms(1000, exc)
            assert delay <= 3000


# ---------------------------------------------------------------------------
# _build_retry_message
# ---------------------------------------------------------------------------


class TestBuildRetryMessage:
    def test_busy_reason(self):
        middleware = _build_middleware(retry_max_attempts=3)
        msg = middleware._build_retry_message(1, 2000, "busy", max_attempts=3)
        assert "provider is busy" in msg
        assert "1/3" in msg
        assert "2s" in msg

    def test_transient_reason(self):
        middleware = _build_middleware(retry_max_attempts=3)
        msg = middleware._build_retry_message(2, 1500, "transient", max_attempts=3)
        assert "provider request failed temporarily" in msg
        assert "2/3" in msg
        assert "2s" in msg


# ---------------------------------------------------------------------------
# _build_user_message
# ---------------------------------------------------------------------------


class TestBuildUserMessage:
    def test_quota_message(self):
        middleware = _build_middleware()
        msg = middleware._build_user_message(Exception("err"), "quota")
        assert "out of quota" in msg.lower() or "quota" in msg.lower()

    def test_auth_message(self):
        middleware = _build_middleware()
        msg = middleware._build_user_message(Exception("err"), "auth")
        assert "authentication" in msg.lower() or "credentials" in msg.lower()

    def test_busy_transient_message(self):
        middleware = _build_middleware()
        for reason in ("busy", "transient"):
            msg = middleware._build_user_message(Exception("err"), reason)
            assert "temporarily unavailable" in msg.lower()

    def test_generic_message(self):
        middleware = _build_middleware()
        msg = middleware._build_user_message(Exception("something broke"), "generic")
        assert "something broke" in msg


# ---------------------------------------------------------------------------
# _build_circuit_breaker_message
# ---------------------------------------------------------------------------


class TestBuildCircuitBreakerMessage:
    def test_contains_circuit_breaker_text(self):
        middleware = _build_middleware()
        msg = middleware._build_circuit_breaker_message()
        assert "circuit breaker" in msg.lower()
        assert "unavailable" in msg.lower()


# ---------------------------------------------------------------------------
# wrap_model_call sync — additional paths
# ---------------------------------------------------------------------------


class TestWrapModelCallSync:
    def test_sync_success(self):
        middleware = _build_middleware()

        def handler(req):
            return AIMessage(content="ok")

        result = middleware.wrap_model_call(SimpleNamespace(), handler)
        assert result.content == "ok"

    def test_sync_non_retriable_returns_user_message(self):
        middleware = _build_middleware(retry_max_attempts=3)

        def handler(req):
            raise Exception("generic failure")

        result = middleware.wrap_model_call(SimpleNamespace(), handler)
        assert isinstance(result, AIMessage)
        assert "generic failure" in result.content

    def test_sync_all_retries_exhausted(self):
        middleware = _build_middleware(retry_max_attempts=2, retry_base_delay_ms=0, retry_cap_delay_ms=0)
        attempts = 0

        def handler(req):
            nonlocal attempts
            attempts += 1
            raise Exception("server busy")

        result = middleware.wrap_model_call(SimpleNamespace(), handler)
        assert isinstance(result, AIMessage)
        assert attempts == 2

    def test_sync_quota_error_no_retry(self):
        middleware = _build_middleware(retry_max_attempts=5)

        def handler(req):
            raise Exception("insufficient_quota")

        result = middleware.wrap_model_call(SimpleNamespace(), handler)
        assert "out of quota" in result.content.lower()

    def test_sync_auth_error_no_retry(self):
        middleware = _build_middleware(retry_max_attempts=5)

        def handler(req):
            raise Exception("unauthorized access")

        result = middleware.wrap_model_call(SimpleNamespace(), handler)
        assert "authentication" in result.content.lower() or "credentials" in result.content.lower()


# ---------------------------------------------------------------------------
# awrap_model_call async — additional paths
# ---------------------------------------------------------------------------


class TestAwrapModelCallAsync:
    @pytest.mark.anyio
    async def test_async_success(self):
        middleware = _build_middleware()

        async def handler(req):
            return AIMessage(content="ok")

        result = await middleware.awrap_model_call(SimpleNamespace(), handler)
        assert result.content == "ok"

    @pytest.mark.anyio
    async def test_async_non_retriable_returns_user_message(self):
        middleware = _build_middleware(retry_max_attempts=3)

        async def handler(req):
            raise Exception("generic failure")

        result = await middleware.awrap_model_call(SimpleNamespace(), handler)
        assert isinstance(result, AIMessage)
        assert "generic failure" in result.content

    @pytest.mark.anyio
    async def test_async_all_retries_exhausted(self):
        middleware = _build_middleware(retry_max_attempts=2, retry_base_delay_ms=0, retry_cap_delay_ms=0)
        attempts = 0

        async def handler(req):
            nonlocal attempts
            attempts += 1
            raise Exception("server busy")

        result = await middleware.awrap_model_call(SimpleNamespace(), handler)
        assert isinstance(result, AIMessage)
        assert attempts == 2

    @pytest.mark.anyio
    async def test_async_quota_error_no_retry(self):
        middleware = _build_middleware(retry_max_attempts=5)

        async def handler(req):
            raise Exception("insufficient_quota")

        result = await middleware.awrap_model_call(SimpleNamespace(), handler)
        assert "out of quota" in result.content.lower()

    @pytest.mark.anyio
    async def test_async_busy_pattern_chinese(self):
        middleware = _build_middleware(retry_max_attempts=2, retry_base_delay_ms=0, retry_cap_delay_ms=0)
        attempts = 0

        async def handler(req):
            nonlocal attempts
            attempts += 1
            raise Exception("服务繁忙")

        result = await middleware.awrap_model_call(SimpleNamespace(), handler)
        assert isinstance(result, AIMessage)
        assert attempts == 2


# ---------------------------------------------------------------------------
# Circuit Breaker — additional edge cases
# ---------------------------------------------------------------------------


class TestCircuitBreakerEdgeCases:
    def test_check_circuit_closed_default(self):
        middleware = _build_middleware()
        assert middleware._check_circuit() is False
        assert middleware._circuit_state == "closed"

    def test_record_success_resets(self):
        middleware = _build_middleware()
        middleware._circuit_failure_count = 5
        middleware._record_success()
        assert middleware._circuit_failure_count == 0
        assert middleware._circuit_state == "closed"

    def test_record_failure_below_threshold(self):
        middleware = _build_middleware(circuit_failure_threshold=3)
        middleware._record_failure()
        assert middleware._circuit_failure_count == 1
        assert middleware._circuit_state == "closed"

    def test_record_failure_at_threshold(self):
        middleware = _build_middleware(circuit_failure_threshold=2)
        middleware._record_failure()
        middleware._record_failure()
        assert middleware._circuit_failure_count == 2
        assert middleware._circuit_state == "open"

    def test_half_open_probe_in_flight_blocks(self):
        middleware = _build_middleware()
        middleware._circuit_state = "half_open"
        middleware._circuit_probe_in_flight = True
        assert middleware._check_circuit() is True  # blocks

    def test_half_open_probe_not_in_flight_allows(self):
        middleware = _build_middleware()
        middleware._circuit_state = "half_open"
        middleware._circuit_probe_in_flight = False
        assert middleware._check_circuit() is False  # allows
        assert middleware._circuit_probe_in_flight is True

    def test_record_failure_from_half_open_reopens(self):
        middleware = _build_middleware(circuit_recovery_timeout_sec=10)
        middleware._circuit_state = "half_open"
        middleware._record_failure()
        assert middleware._circuit_state == "open"
        assert middleware._circuit_probe_in_flight is False


# ---------------------------------------------------------------------------
# Mid-stream drop (P0-4c): no silent retry after the first token
# ---------------------------------------------------------------------------


class TestMidStreamDrop:
    def test_sync_read_error_after_token_is_not_retried(self):
        middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=0, retry_cap_delay_ms=0, circuit_failure_threshold=5)
        calls = 0

        def handler(req):
            nonlocal calls
            calls += 1
            _emit_token_to_ambient_callbacks("partial ")
            raise ReadError("connection dropped mid-stream")

        ambient_callbacks: list = []
        token = var_child_runnable_config.set({"callbacks": ambient_callbacks})
        try:
            result = middleware.wrap_model_call(_mid_stream_request("mid-stream-sync"), handler)
            # The probe must not leak into the ambient config.
            assert var_child_runnable_config.get() == {"callbacks": ambient_callbacks}
        finally:
            var_child_runnable_config.reset(token)

        assert calls == 1
        assert isinstance(result, AIMessage)
        assert result.additional_kwargs["error_reason"] == "mid_stream_drop"
        assert "interrupted" in result.content.lower()

    def test_sync_read_error_before_any_token_is_retried(self):
        middleware = _build_middleware(retry_max_attempts=2, retry_base_delay_ms=0, retry_cap_delay_ms=0)
        calls = 0

        def handler(req):
            nonlocal calls
            calls += 1
            raise ReadError("connection dropped before first token")

        token = var_child_runnable_config.set({"callbacks": []})
        try:
            result = middleware.wrap_model_call(_mid_stream_request("mid-stream-sync-no-token"), handler)
        finally:
            var_child_runnable_config.reset(token)

        assert calls == 2
        assert isinstance(result, AIMessage)
        assert result.additional_kwargs["error_reason"] != "mid_stream_drop"

    @pytest.mark.anyio
    async def test_async_read_error_after_token_is_not_retried(self):
        middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=0, retry_cap_delay_ms=0, circuit_failure_threshold=5)
        calls = 0

        async def handler(req):
            nonlocal calls
            calls += 1
            await _aemit_token_to_ambient_callbacks("partial ")
            raise ReadError("connection dropped mid-stream")

        ambient_callbacks: list = []
        token = var_child_runnable_config.set({"callbacks": ambient_callbacks})
        try:
            result = await middleware.awrap_model_call(_mid_stream_request("mid-stream-async"), handler)
            assert var_child_runnable_config.get() == {"callbacks": ambient_callbacks}
        finally:
            var_child_runnable_config.reset(token)

        assert calls == 1
        assert isinstance(result, AIMessage)
        assert result.additional_kwargs["error_reason"] == "mid_stream_drop"
        assert "interrupted" in result.content.lower()

    def test_probe_is_run_inline(self):
        assert _TokenEmissionProbe.run_inline is True

    @pytest.mark.anyio
    async def test_probe_runs_inline_on_async_callback_manager(self):
        """AsyncCallbackManager must dispatch the probe on the loop thread.

        Without ``run_inline = True`` LangChain runs the sync handler through
        ``run_in_executor`` (a default-executor hop per token); with it, the
        handler runs inline on the event-loop thread.
        """

        class _RecordingProbe(_TokenEmissionProbe):
            def __init__(self) -> None:
                super().__init__()
                self.thread_id: int | None = None

            def on_llm_new_token(self, token: Any, **kwargs: Any) -> None:
                self.thread_id = threading.get_ident()
                super().on_llm_new_token(token, **kwargs)

        probe = _RecordingProbe()
        run_manager = AsyncCallbackManagerForLLMRun(
            run_id=uuid.uuid4(),
            handlers=[probe],
            inheritable_handlers=[probe],
        )
        await run_manager.on_llm_new_token("partial ", chunk=None)
        assert probe.emitted is True
        assert probe.thread_id == threading.get_ident()

    def test_probe_detects_tool_call_chunks_with_empty_content(self):
        probe = _TokenEmissionProbe()
        probe.on_llm_new_token("", chunk=_tool_call_chunk())
        assert probe.emitted is True

    def test_probe_detects_reasoning_content_with_empty_content(self):
        probe = _TokenEmissionProbe()
        probe.on_llm_new_token("", chunk=_reasoning_chunk())
        assert probe.emitted is True

    def test_probe_detects_chunk_carried_directly(self):
        """A bare AIMessageChunk in kwargs["chunk"] (no .message wrapper) counts too."""
        probe = _TokenEmissionProbe()
        probe.on_llm_new_token(
            "",
            chunk=AIMessageChunk(
                content="",
                tool_call_chunks=[{"name": "bash", "args": '{"cmd":', "id": "call_1", "index": 0}],
            ),
        )
        assert probe.emitted is True

    def test_probe_ignores_empty_tool_call_chunks_and_reasoning(self):
        probe = _TokenEmissionProbe()
        probe.on_llm_new_token(
            "",
            chunk=ChatGenerationChunk(message=AIMessageChunk(content="", tool_call_chunks=[], additional_kwargs={"reasoning_content": ""})),
        )
        assert probe.emitted is False
        probe.on_llm_new_token("", chunk=None)
        assert probe.emitted is False

    def test_sync_tool_call_chunk_then_error_is_not_retried(self):
        middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=0, retry_cap_delay_ms=0, circuit_failure_threshold=5)
        calls = 0

        def handler(req):
            nonlocal calls
            calls += 1
            _emit_chunk_to_ambient_callbacks(_tool_call_chunk())
            raise ReadError("connection dropped mid-stream")

        ambient_callbacks: list = []
        token = var_child_runnable_config.set({"callbacks": ambient_callbacks})
        try:
            result = middleware.wrap_model_call(_mid_stream_request("mid-stream-tool-call-chunk"), handler)
            assert var_child_runnable_config.get() == {"callbacks": ambient_callbacks}
        finally:
            var_child_runnable_config.reset(token)

        assert calls == 1
        assert isinstance(result, AIMessage)
        assert result.additional_kwargs["error_reason"] == "mid_stream_drop"

    def test_sync_reasoning_chunk_via_callback_manager_is_not_retried(self):
        middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=0, retry_cap_delay_ms=0, circuit_failure_threshold=5)
        calls = 0

        def handler(req):
            nonlocal calls
            calls += 1
            _emit_chunk_to_ambient_callbacks(_reasoning_chunk())
            raise ReadError("connection dropped mid-stream")

        ambient_manager = CallbackManager(handlers=[])
        token = var_child_runnable_config.set({"callbacks": ambient_manager})
        try:
            result = middleware.wrap_model_call(_mid_stream_request("mid-stream-reasoning-manager"), handler)
            # The probe must live only on the patched copy, never the original.
            assert var_child_runnable_config.get()["callbacks"] is ambient_manager
            assert ambient_manager.handlers == []
        finally:
            var_child_runnable_config.reset(token)

        assert calls == 1
        assert isinstance(result, AIMessage)
        assert result.additional_kwargs["error_reason"] == "mid_stream_drop"

    @pytest.mark.anyio
    async def test_async_tool_call_chunk_via_async_manager_is_not_retried(self):
        middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=0, retry_cap_delay_ms=0, circuit_failure_threshold=5)
        calls = 0

        async def handler(req):
            nonlocal calls
            calls += 1
            await _aemit_chunk_to_ambient_callbacks(_tool_call_chunk())
            raise ReadError("connection dropped mid-stream")

        ambient_manager = AsyncCallbackManager(handlers=[])
        token = var_child_runnable_config.set({"callbacks": ambient_manager})
        try:
            result = await middleware.awrap_model_call(_mid_stream_request("mid-stream-async-tool-call"), handler)
            assert var_child_runnable_config.get()["callbacks"] is ambient_manager
            assert ambient_manager.handlers == []
        finally:
            var_child_runnable_config.reset(token)

        assert calls == 1
        assert isinstance(result, AIMessage)
        assert result.additional_kwargs["error_reason"] == "mid_stream_drop"

    @pytest.mark.anyio
    async def test_async_reasoning_chunk_is_not_retried(self):
        middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=0, retry_cap_delay_ms=0, circuit_failure_threshold=5)
        calls = 0

        async def handler(req):
            nonlocal calls
            calls += 1
            await _aemit_chunk_to_ambient_callbacks(_reasoning_chunk())
            raise ReadError("connection dropped mid-stream")

        ambient_callbacks: list = []
        token = var_child_runnable_config.set({"callbacks": ambient_callbacks})
        try:
            result = await middleware.awrap_model_call(_mid_stream_request("mid-stream-async-reasoning"), handler)
            assert var_child_runnable_config.get() == {"callbacks": ambient_callbacks}
        finally:
            var_child_runnable_config.reset(token)

        assert calls == 1
        assert isinstance(result, AIMessage)
        assert result.additional_kwargs["error_reason"] == "mid_stream_drop"

    @pytest.mark.anyio
    async def test_async_read_error_before_any_token_is_retried(self):
        middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=0, retry_cap_delay_ms=0)
        calls = 0

        async def handler(req):
            nonlocal calls
            calls += 1
            raise ReadError("connection dropped before first token")

        token = var_child_runnable_config.set({"callbacks": []})
        try:
            result = await middleware.awrap_model_call(_mid_stream_request("mid-stream-async-no-token"), handler)
        finally:
            var_child_runnable_config.reset(token)

        assert calls == 3
        assert isinstance(result, AIMessage)
        assert result.additional_kwargs["error_reason"] != "mid_stream_drop"

    @pytest.mark.anyio
    async def test_async_cancellation_restores_ambient_config(self):
        middleware = _build_middleware(retry_max_attempts=3, retry_base_delay_ms=0, retry_cap_delay_ms=0)
        calls = 0

        async def handler(req):
            nonlocal calls
            calls += 1
            raise asyncio.CancelledError()

        ambient_callbacks: list = []
        token = var_child_runnable_config.set({"callbacks": ambient_callbacks})
        try:
            with pytest.raises(asyncio.CancelledError):
                await middleware.awrap_model_call(_mid_stream_request("mid-stream-async-cancelled"), handler)
            # _attach_token_probe's finally must have restored the ambient
            # config before the cancellation propagated out.
            assert var_child_runnable_config.get() == {"callbacks": ambient_callbacks}
            assert ambient_callbacks == []
        finally:
            var_child_runnable_config.reset(token)
        assert calls == 1
