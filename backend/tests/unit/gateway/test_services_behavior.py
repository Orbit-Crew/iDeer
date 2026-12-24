"""Coverage boost tests for app.gateway.services.

Targets missed lines:
- Line 110: normalize_input non-dict/non-BaseMessage passthrough
- Line 167: inject_authenticated_user_context early return (no user_id)
- Line 245: build_run_config invalid assistant_id ValueError
- Line 251: build_run_config fallback to setdefault("configurable", {})
- Lines 282-370: start_run function
- Lines 385-404: sse_consumer function
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException


async def _drain_background_upsert(mock_method, timeout: float = 5.0) -> None:
    """Wait for start_run's background thread-upsert task to call through.

    Thread metadata upsert is intentionally fire-and-forget (T2) so the
    first token is not blocked by it; tests must yield before asserting.
    """
    for _ in range(int(timeout / 0.01)):
        await asyncio.sleep(0.01)
        if mock_method.called:
            return
    raise AssertionError("background thread upsert did not run in time")


def test_prompt_template_hash_is_stable_for_task_history() -> None:
    from app.gateway.services import prompt_template_hash

    assert prompt_template_hash("请帮我分析以下数据：[粘贴数据]") == ("f19ce523b2a8a0fd90a75333f0f615a720e817ae1849d832da888e8614758439")


# ---------------------------------------------------------------------------
# Line 110: normalize_input with non-dict, non-BaseMessage messages
# ---------------------------------------------------------------------------


class TestNormalizeInputPassthrough:
    """Verify normalize_input coerces valid messages and rejects invalid types."""

    def test_non_dict_non_basemessage_passthrough(self):
        from fastapi import HTTPException
        from langchain_core.messages import HumanMessage

        from app.gateway.services import normalize_input

        result = normalize_input({"messages": ["just a string"]})
        assert len(result["messages"]) == 1
        assert isinstance(result["messages"][0], HumanMessage)
        assert result["messages"][0].content == "just a string"

        with pytest.raises(HTTPException) as exc_info:
            normalize_input({"messages": ["just a string", 42]})
        assert exc_info.value.status_code == 400
        assert "input.messages[1]" in exc_info.value.detail

    def test_mixed_message_types(self):
        from fastapi import HTTPException
        from langchain_core.messages import HumanMessage

        from app.gateway.services import normalize_input

        result = normalize_input(
            {
                "messages": [
                    {"role": "user", "content": "dict msg"},
                    "plain string",
                ]
            }
        )
        assert len(result["messages"]) == 2
        assert result["messages"][0].content == "dict msg"
        assert isinstance(result["messages"][1], HumanMessage)
        assert result["messages"][1].content == "plain string"

        with pytest.raises(HTTPException) as exc_info:
            normalize_input(
                {
                    "messages": [
                        {"role": "user", "content": "dict msg"},
                        "plain string",
                        12345,
                    ]
                }
            )
        assert exc_info.value.status_code == 400
        assert "input.messages[2]" in exc_info.value.detail

    def test_basemessage_instance_passthrough(self):
        """Line 100: BaseMessage instances are appended directly."""
        from langchain_core.messages import HumanMessage

        from app.gateway.services import normalize_input

        msg = HumanMessage(content="hello")
        result = normalize_input({"messages": [msg]})
        assert result["messages"][0] is msg


# ---------------------------------------------------------------------------
# Line 167: inject_authenticated_user_context with no user_id
# ---------------------------------------------------------------------------


class TestInjectAuthenticatedUserContextNoUser:
    """Cover the early return when user_id is None."""

    def test_no_user_state(self):
        from app.gateway.services import inject_authenticated_user_context

        config = {"configurable": {"thread_id": "t1"}}
        request = SimpleNamespace(state=SimpleNamespace(user=None))
        inject_authenticated_user_context(config, request)
        # Context container is always created, but no user_id is injected.
        assert "user_id" not in config["context"]

    def test_user_with_no_id(self):
        from app.gateway.services import inject_authenticated_user_context

        config = {"configurable": {"thread_id": "t1"}}
        user_no_id = SimpleNamespace()  # no id attribute
        request = SimpleNamespace(state=SimpleNamespace(user=user_no_id))
        inject_authenticated_user_context(config, request)
        assert "user_id" not in config["context"]

    def test_no_state_user_attr(self):
        from app.gateway.services import inject_authenticated_user_context

        config = {"configurable": {"thread_id": "t1"}}
        request = SimpleNamespace(state=SimpleNamespace())  # no user attr
        inject_authenticated_user_context(config, request)
        assert "user_id" not in config["context"]


# ---------------------------------------------------------------------------
# Line 245: build_run_config invalid assistant_id
# ---------------------------------------------------------------------------


class TestBuildRunConfigInvalidAssistantId:
    """Cover the ValueError raise for invalid assistant_id normalization."""

    def test_invalid_chars_in_assistant_id(self):
        import pytest

        from app.gateway.services import build_run_config

        with pytest.raises(ValueError, match="Invalid assistant_id"):
            build_run_config("thread-1", None, None, assistant_id="bad agent!")

    def test_underscores_normalized_to_hyphens(self):
        from app.gateway.services import build_run_config

        config = build_run_config("thread-1", None, None, assistant_id="my_agent")
        assert config["configurable"]["agent_name"] == "my-agent"


# ---------------------------------------------------------------------------
# Line 251: build_run_config target fallback to setdefault
# ---------------------------------------------------------------------------


class TestBuildRunConfigTargetFallback:
    """Cover the else branch where neither 'configurable' nor 'context' exists."""

    def test_no_configurable_no_context_fallback(self):
        from app.gateway.services import build_run_config

        # When request_config has neither "configurable" nor "context",
        # build_run_config creates "configurable" with thread_id.
        # Then for assistant_id, target is already in "configurable".
        # To hit line 251, we need a config where neither key exists after processing.
        # This happens when request_config is non-null but has no "configurable"/"context".
        config = build_run_config(
            "thread-1",
            {"tags": ["test"]},  # no configurable or context
            None,
            assistant_id="custom-agent",
        )
        assert config["configurable"]["agent_name"] == "custom-agent"


# ---------------------------------------------------------------------------
# Lines 282-370: start_run function
# ---------------------------------------------------------------------------


class TestStartRun:
    """Test the start_run lifecycle function with mocked dependencies."""

    @pytest.fixture()
    def mock_deps(self, monkeypatch):
        """Create mock dependencies for start_run."""
        monkeypatch.setattr("app.gateway.services._recover_run_knowledge_scope", AsyncMock(return_value=None))
        monkeypatch.setattr("app.gateway.services._load_scope_agent_config", AsyncMock(return_value=None))
        bridge = MagicMock()
        bridge.subscribe = MagicMock()

        run_mgr = MagicMock()
        run_mgr.create_or_reject = AsyncMock()

        def _record_with_abort_event(*args, **kwargs):
            rec = run_mgr.create_or_reject.return_value
            rec.abort_event = SimpleNamespace(wait=AsyncMock(return_value=None))
            # v2.1.0 start_run consults idempotency-reuse metadata on every
            # record; bare MagicMocks would read as "reused with a mismatch".
            rec.idempotency_reused = False
            rec.kwargs = None
            return rec

        run_mgr.create_or_reject.side_effect = _record_with_abort_event
        run_mgr.cancel = AsyncMock()

        run_ctx = MagicMock()
        run_ctx.thread_store = MagicMock()
        run_ctx.thread_store.get = AsyncMock(return_value=None)
        run_ctx.thread_store.check_access = AsyncMock(return_value=True)
        run_ctx.thread_store.create = AsyncMock()
        run_ctx.thread_store.update_metadata = AsyncMock()
        run_ctx.thread_store.update_status = AsyncMock()

        request = MagicMock()
        request.state = SimpleNamespace(user=SimpleNamespace(id="user-1"))
        request.headers = {}
        request.app.state.run_context = run_ctx
        request.app.state.thread_store = run_ctx.thread_store

        return bridge, run_mgr, run_ctx, request

    @pytest.mark.asyncio
    async def test_start_run_basic(self, mock_deps):
        """Cover the basic flow of start_run."""
        bridge, run_mgr, run_ctx, request = mock_deps

        record = MagicMock()
        record.run_id = "run-123"
        record.task = None
        run_mgr.create_or_reject.return_value = record

        body = SimpleNamespace(
            assistant_id="lead_agent",
            on_disconnect="cancel",
            input={"messages": [{"role": "user", "content": "hi"}]},
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context=None,
        )

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.services.resolve_agent_factory") as mock_factory,
            patch("app.gateway.services.run_agent", new_callable=AsyncMock),
            patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
        ):
            mock_factory.return_value = MagicMock()
            mock_app_config.return_value.get_model_config.return_value = None

            from app.gateway.services import start_run

            result = await start_run(body, "thread-1", request)

        assert result == record
        run_mgr.create_or_reject.assert_called_once()
        await _drain_background_upsert(run_ctx.thread_store.create)
        run_ctx.thread_store.create.assert_called_once()

    @pytest.mark.asyncio
    async def test_thread_run_endpoint_reuses_active_code_package_in_response(self, mock_deps):
        from app.gateway.routers.thread_runs import RunCreateRequest, create_run
        from deerflow.runtime import DisconnectMode, RunRecord, RunStatus

        bridge, run_mgr, run_ctx, request = mock_deps
        run_ctx.thread_store.get.return_value = {"metadata": {"deerflow_code_package_id": "pkg-active"}}

        async def admit(thread_id, assistant_id, **kwargs):
            return RunRecord(
                run_id="run-code",
                thread_id=thread_id,
                assistant_id=assistant_id,
                status=RunStatus.pending,
                on_disconnect=DisconnectMode.cancel,
                metadata=kwargs["metadata"],
                kwargs=kwargs["kwargs"],
            )

        run_mgr.create_or_reject.side_effect = admit
        body = RunCreateRequest(assistant_id="lead_agent", input={"messages": [{"type": "human", "content": "continue"}]})
        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.services.resolve_agent_factory", return_value=MagicMock()),
            patch("app.gateway.services.run_agent", new_callable=AsyncMock),
            patch("app.gateway.run_preparation._read_manifest_if_needed", new_callable=AsyncMock, return_value={"package_id": "pkg-active"}),
        ):
            response = await create_run.__wrapped__("thread-1", body, request)
            await asyncio.sleep(0.05)

        assert response.metadata["code_package_id"] == "pkg-active"

    @pytest.mark.asyncio
    async def test_existing_thread_active_code_package_is_passed_to_run_preparation(self, mock_deps):
        bridge, run_mgr, run_ctx, request = mock_deps
        run_ctx.thread_store.get.return_value = {"metadata": {"deerflow_code_package_id": "pkg-active"}}
        run_mgr.create_or_reject.return_value = MagicMock(
            run_id="run-code",
            thread_id="thread-1",
            assistant_id="lead_agent",
            task=None,
            idempotency_reused=False,
            kwargs=None,
            metadata={"code_package_id": "pkg-active"},
            abort_event=asyncio.Event(),
        )
        body = SimpleNamespace(
            assistant_id="lead_agent",
            on_disconnect="cancel",
            input={"messages": [{"role": "user", "content": "continue"}]},
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context=None,
        )
        prepared = SimpleNamespace(
            body_context={},
            canonical_run_id=None,
            canonical_factory=None,
            model_name=None,
            run_metadata={"code_package_id": "pkg-active"},
            evidence_mode=None,
            memory_preload_task=None,
            evidence_binding=None,
        )
        prepare = AsyncMock(return_value=prepared)

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.services.resolve_agent_factory", return_value=MagicMock()),
            patch("app.gateway.services.run_agent", new_callable=AsyncMock),
            patch("app.gateway.run_preparation.prepare_run", prepare),
        ):
            from app.gateway.services import start_run

            result = await start_run(body, "thread-1", request, require_existing_thread=True)
            await _drain_background_upsert(run_ctx.thread_store.update_metadata)
            await result.task

        prepare.assert_awaited_once()
        assert prepare.await_args.kwargs["active_code_package_id"] == "pkg-active"
        assert run_ctx.thread_store.get.await_args_list[0].kwargs["user_id"] == "user-1"
        run_ctx.thread_store.update_metadata.assert_awaited_once_with("thread-1", {"deerflow_code_package_id": "pkg-active"}, touch=False, user_id="user-1")

    @pytest.mark.asyncio
    async def test_submitted_code_package_is_stored_as_thread_active_package(self, mock_deps):
        bridge, run_mgr, run_ctx, request = mock_deps
        run_mgr.create_or_reject.return_value = MagicMock(
            run_id="run-code",
            thread_id="thread-1",
            assistant_id="lead_agent",
            task=None,
            idempotency_reused=False,
            kwargs=None,
            metadata={"code_package_id": "pkg-submitted"},
            abort_event=asyncio.Event(),
        )
        prepared = SimpleNamespace(
            body_context={},
            canonical_run_id=None,
            canonical_factory=None,
            model_name=None,
            run_metadata={"code_package_id": "pkg-submitted"},
            evidence_mode=None,
            memory_preload_task=None,
            evidence_binding=None,
        )
        body = SimpleNamespace(
            assistant_id="lead_agent",
            on_disconnect="cancel",
            input={"messages": [{"role": "user", "content": "analyze"}]},
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context=None,
        )

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.services.resolve_agent_factory", return_value=MagicMock()),
            patch("app.gateway.services.run_agent", new_callable=AsyncMock),
            patch("app.gateway.run_preparation.prepare_run", AsyncMock(return_value=prepared)),
        ):
            from app.gateway.services import start_run

            result = await start_run(body, "thread-1", request)
            await _drain_background_upsert(run_ctx.thread_store.create)
            await result.task

        created_metadata = run_ctx.thread_store.create.await_args.kwargs["metadata"]
        assert created_metadata["deerflow_code_package_id"] == "pkg-submitted"
        assert "code_package_id" not in created_metadata

    @pytest.mark.asyncio
    async def test_unowned_thread_package_is_not_loaded_before_run_preparation(self, mock_deps):
        bridge, run_mgr, run_ctx, request = mock_deps
        run_ctx.thread_store.check_access.return_value = False
        prepare = AsyncMock()
        body = SimpleNamespace(assistant_id="lead_agent", multitask_strategy="reject", metadata=None, config=None)

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.run_preparation.prepare_run", prepare),
        ):
            from app.gateway.services import start_run

            with pytest.raises(HTTPException) as exc_info:
                await start_run(body, "thread-1", request, require_existing_thread=True)

        assert exc_info.value.status_code == 404
        run_ctx.thread_store.get.assert_not_awaited()
        prepare.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_start_run_uuid_uses_frozen_canonical_factory_and_preallocated_run_id(self, mock_deps):
        bridge, run_mgr, run_ctx, request = mock_deps
        assistant_id = "11111111-1111-1111-1111-111111111111"
        canonical_factory = MagicMock()
        record = MagicMock(run_id="canonical-run", task=None)
        run_mgr.create_or_reject.return_value = record
        body = SimpleNamespace(
            assistant_id=assistant_id,
            on_disconnect="cancel",
            input={"messages": [{"role": "user", "content": "hi"}]},
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context=None,
        )

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.run_preparation._prepare_canonical_agent_run", new_callable=AsyncMock) as prepare,
            patch("app.gateway.services.resolve_agent_factory") as legacy_factory,
            patch("app.gateway.services.run_agent", new_callable=AsyncMock) as run_agent,
            patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
            patch("app.gateway.services.uuid.uuid4", return_value=uuid.UUID(int=1)),
            patch("app.gateway.services.ensure_trace_id", return_value="trace-canonical"),
        ):
            prepare.return_value = canonical_factory
            mock_app_config.return_value.get_model_config.return_value = None
            from app.gateway.services import start_run

            result = await start_run(body, "thread-1", request)
            # run_agent now executes in a background task scheduled by
            # start_run; drive it to completion while the patches are active.
            await record.task

        assert result is record
        prepare.assert_awaited_once_with(
            assistant_id,
            request,
            str(uuid.UUID(int=1)),
            diagnostic_context={"evidence_mode": "hybrid", "code_evidence_source": None},
            thread_id="thread-1",
        )
        assert run_mgr.create_or_reject.call_args.kwargs["run_id"] == str(uuid.UUID(int=1))
        legacy_factory.assert_not_called()
        config = run_agent.call_args.kwargs["config"]
        assert config["context"]["canonical_run_id"] == str(uuid.UUID(int=1))
        assert config["configurable"]["canonical_run_id"] == str(uuid.UUID(int=1))

    @pytest.mark.asyncio
    async def test_start_run_canonical_with_knowledge_scope_fails_closed_for_native_task_subagent(self, mock_deps, monkeypatch):
        """A canonical Run prepared with a knowledge scope must bind the
        run-level fail-closed tool scope around ``_execute_run``:
        - lead assembly (even with ``subagent_enabled=False``) keeps its
          adapted ``knowledge_search``;
        - a subsequent native ``task`` subagent assembly via
          ``deerflow.tools.get_available_tools(..., subagent_enabled=False)``
          across ``run_assembly`` drops ``knowledge_search`` instead of
          exposing the raw tool.
        """
        from agentplatform_extension.knowledge.scope import KnowledgeScope

        import deerflow.tools
        import deerflow.tools.tools
        from app.agentplatform.runtime_adapter import build_canonical_agent_factory
        from app.agentplatform.tool_adapter import install_tool_scopes
        from deerflow.extensions import reset_default_extension_seams
        from deerflow.utils.assembly_io import run_assembly

        bridge, run_mgr, run_ctx, request = mock_deps
        knowledge_tool = SimpleNamespace(name="knowledge_search")
        plain_tool = SimpleNamespace(name="write_file")
        stock_config = SimpleNamespace(
            tools=[SimpleNamespace(name="knowledge_search", group="test", use="tests.fake:knowledge_search")],
            models=[],
        )
        monkeypatch.setattr(deerflow.tools.tools, "is_host_bash_allowed", lambda _cfg: True)
        monkeypatch.setattr(deerflow.tools.tools, "resolve_variable", lambda _use, _base: knowledge_tool)
        monkeypatch.setattr(deerflow.tools.tools, "BUILTIN_TOOLS", [plain_tool])
        monkeypatch.setattr(deerflow.tools.tools, "SUBAGENT_TOOLS", [])
        monkeypatch.setattr(deerflow.tools.tools, "is_mcp_task_runtime_available", lambda: False)
        monkeypatch.setattr(deerflow.tools.tools, "is_subagent_batch_runtime_available", lambda: False)

        def fake_assemble(_config, *, app_config=None, frozen=None):
            tools = deerflow.tools.get_available_tools(
                app_config=stock_config,
                subagent_enabled=False,
                include_mcp=False,
                include_upload_tool=False,
            )
            return SimpleNamespace(graph=tools)

        monkeypatch.setattr("app.agentplatform.runtime_adapter.assemble_lead_agent", fake_assemble)

        definition = SimpleNamespace(resource_id="11111111-1111-1111-1111-111111111111", version=1, content_hash="a" * 64, config=object(), soul="soul")
        canonical_factory = build_canonical_agent_factory(
            definition,
            [],
            runner_tool_groups=None,
            knowledge_scope=KnowledgeScope.from_bindings({"kb-a": "ds-a"}),
        )
        record = MagicMock(run_id="canonical-run-scoped", task=None)
        run_mgr.create_or_reject.return_value = record
        body = SimpleNamespace(
            assistant_id=definition.resource_id,
            on_disconnect="cancel",
            input={"messages": [{"role": "user", "content": "hi"}]},
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context=None,
        )
        observed: dict[str, Any] = {}

        async def fake_run_agent(_bridge, _run_mgr, _record, *, agent_factory, **_kwargs):
            observed["lead"] = await run_assembly(agent_factory, {"configurable": {}})
            observed["subagent"] = await run_assembly(
                deerflow.tools.get_available_tools,
                app_config=stock_config,
                subagent_enabled=False,
                include_mcp=False,
                include_upload_tool=False,
            )

        reset_default_extension_seams()
        install_tool_scopes()
        try:
            with (
                patch("app.gateway.services.get_stream_bridge", return_value=bridge),
                patch("app.gateway.services.get_run_manager", return_value=run_mgr),
                patch("app.gateway.services.get_run_context", return_value=run_ctx),
                patch("app.gateway.run_preparation._prepare_canonical_agent_run", new_callable=AsyncMock) as prepare,
                patch("app.gateway.services.resolve_agent_factory") as legacy_factory,
                patch("app.gateway.services.run_agent", side_effect=fake_run_agent),
                patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
                patch("app.gateway.services.uuid.uuid4", return_value=uuid.UUID(int=3)),
                patch("app.gateway.services.ensure_trace_id", return_value="trace-scoped"),
            ):
                prepare.return_value = canonical_factory
                mock_app_config.return_value.get_model_config.return_value = None
                from app.gateway.services import start_run

                await start_run(body, "thread-1", request)
                await record.task
                legacy_factory.assert_not_called()
        finally:
            reset_default_extension_seams()

        assert [tool.name for tool in observed["lead"]] == ["knowledge_search", "write_file", "inspect_run_status"]
        assert observed["lead"][0] is not knowledge_tool
        assert [tool.name for tool in observed["subagent"]] == ["write_file", "inspect_run_status"]

    @pytest.mark.asyncio
    async def test_start_run_non_canonical_does_not_bind_fail_closed_scope(self, mock_deps, monkeypatch):
        """Stock (non-canonical) Runs must keep the existing passthrough behavior."""
        from app.agentplatform import tool_adapter

        bridge, run_mgr, run_ctx, request = mock_deps
        record = MagicMock(run_id="stock-run", task=None)
        run_mgr.create_or_reject.return_value = record
        body = SimpleNamespace(
            assistant_id="lead_agent",
            on_disconnect="cancel",
            input={"messages": [{"role": "user", "content": "hi"}]},
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context=None,
        )
        observed_binding: list[Any] = []

        async def fake_run_agent(*_args, **_kwargs):
            observed_binding.append(tool_adapter._PENDING_TOOL_ASSEMBLY.get())

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.services.resolve_agent_factory", return_value=MagicMock()),
            patch("app.gateway.services.run_agent", side_effect=fake_run_agent),
            patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
            patch("app.gateway.services.ensure_trace_id", return_value="trace-stock"),
        ):
            mock_app_config.return_value.get_model_config.return_value = None
            from app.gateway.services import start_run

            await start_run(body, "thread-1", request)
            await record.task

        assert observed_binding == [None]

    @pytest.mark.asyncio
    async def test_start_run_uuid_discards_prepared_snapshot_when_run_is_rejected(self, mock_deps):
        bridge, run_mgr, run_ctx, request = mock_deps
        from deerflow.runtime import ConflictError

        run_mgr.create_or_reject.side_effect = ConflictError("already running")
        body = SimpleNamespace(
            assistant_id="11111111-1111-1111-1111-111111111111",
            on_disconnect="cancel",
            input=None,
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context=None,
        )

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.run_preparation._prepare_canonical_agent_run", new_callable=AsyncMock),
            patch("app.gateway.run_preparation._discard_canonical_run_snapshot", new_callable=AsyncMock) as discard,
            patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
            patch("app.gateway.services.uuid.uuid4", return_value=uuid.UUID(int=2)),
            patch("app.gateway.services.ensure_trace_id", return_value="trace-rejected"),
        ):
            mock_app_config.return_value.get_model_config.return_value = None
            from app.gateway.services import start_run

            with pytest.raises(HTTPException) as exc_info:
                await start_run(body, "thread-1", request)

        assert exc_info.value.status_code == 409
        discard.assert_awaited_once_with(str(uuid.UUID(int=2)))

    @pytest.mark.asyncio
    async def test_start_run_with_model_name(self, mock_deps):
        """Cover model validation path."""
        bridge, run_mgr, run_ctx, request = mock_deps

        record = MagicMock()
        record.run_id = "run-456"
        record.task = None
        run_mgr.create_or_reject.return_value = record

        body = SimpleNamespace(
            assistant_id="lead_agent",
            on_disconnect="continue",
            input={"messages": [{"role": "user", "content": "hi"}]},
            config=None,
            metadata={"key": "value"},
            multitask_strategy="reject",
            stream_mode=["values"],
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context={"model_name": "gpt-4"},
        )

        mock_model_config = {"name": "gpt-4"}

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.services.resolve_agent_factory") as mock_factory,
            patch("app.gateway.services.run_agent", new_callable=AsyncMock),
            patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
        ):
            mock_factory.return_value = MagicMock()
            mock_app_config.return_value.get_model_config.return_value = mock_model_config

            from app.gateway.services import start_run

            result = await start_run(body, "thread-1", request)

        assert result == record

    @pytest.mark.asyncio
    async def test_start_run_rejects_unknown_model(self, mock_deps):
        """Cover the HTTPException(400) for unknown model."""
        bridge, run_mgr, run_ctx, request = mock_deps

        body = SimpleNamespace(
            assistant_id="lead_agent",
            on_disconnect="cancel",
            input=None,
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context={"model_name": "unknown-model"},
        )

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
        ):
            mock_app_config.return_value.get_model_config.return_value = None

            from app.gateway.services import start_run

            with pytest.raises(Exception) as excinfo:
                await start_run(body, "thread-1", request)
            assert "unknown-model" in str(excinfo.value)

    @pytest.mark.asyncio
    async def test_start_run_coerces_non_string_model_name(self, mock_deps):
        """Cover the non-string model_name coercion."""
        bridge, run_mgr, run_ctx, request = mock_deps

        record = MagicMock()
        record.run_id = "run-789"
        record.task = None
        run_mgr.create_or_reject.return_value = record

        body = SimpleNamespace(
            assistant_id="lead_agent",
            on_disconnect="cancel",
            input=None,
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context={"model_name": 12345},  # non-string
        )

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.services.resolve_agent_factory") as mock_factory,
            patch("app.gateway.services.run_agent", new_callable=AsyncMock),
            patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
        ):
            mock_factory.return_value = MagicMock()
            mock_app_config.return_value.get_model_config.return_value = {"name": "12345"}

            from app.gateway.services import start_run

            result = await start_run(body, "thread-1", request)
        assert result == record

    @pytest.mark.asyncio
    async def test_start_run_handles_conflict_error(self, mock_deps):
        """Cover the ConflictError -> HTTPException 409 path."""
        bridge, run_mgr, run_ctx, request = mock_deps

        from deerflow.runtime import ConflictError

        run_mgr.create_or_reject.side_effect = ConflictError("already running")

        body = SimpleNamespace(
            assistant_id="lead_agent",
            on_disconnect="cancel",
            input=None,
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context=None,
        )

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
        ):
            mock_app_config.return_value.get_model_config.return_value = None

            from app.gateway.services import start_run

            with pytest.raises(Exception) as excinfo:
                await start_run(body, "thread-1", request)
            assert excinfo.value.status_code == 409

    @pytest.mark.asyncio
    async def test_start_run_handles_unsupported_strategy(self, mock_deps):
        """Cover the UnsupportedStrategyError -> HTTPException 501 path."""
        bridge, run_mgr, run_ctx, request = mock_deps

        from deerflow.runtime import UnsupportedStrategyError

        run_mgr.create_or_reject.side_effect = UnsupportedStrategyError("not supported")

        body = SimpleNamespace(
            assistant_id="lead_agent",
            on_disconnect="cancel",
            input=None,
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context=None,
        )

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
        ):
            mock_app_config.return_value.get_model_config.return_value = None

            from app.gateway.services import start_run

            with pytest.raises(Exception) as excinfo:
                await start_run(body, "thread-1", request)
            assert excinfo.value.status_code == 501

    @pytest.mark.asyncio
    async def test_start_run_thread_already_exists(self, mock_deps):
        """Cover the else branch when thread already exists (update_status)."""
        bridge, run_mgr, run_ctx, request = mock_deps

        record = MagicMock()
        record.run_id = "run-existing"
        record.task = None
        run_mgr.create_or_reject.return_value = record

        # Thread already exists
        run_ctx.thread_store.get = AsyncMock(return_value={"thread_id": "thread-1"})

        body = SimpleNamespace(
            assistant_id="lead_agent",
            on_disconnect="cancel",
            input=None,
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context=None,
        )

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.services.resolve_agent_factory") as mock_factory,
            patch("app.gateway.services.run_agent", new_callable=AsyncMock),
            patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
        ):
            mock_factory.return_value = MagicMock()
            mock_app_config.return_value.get_model_config.return_value = None

            from app.gateway.services import start_run

            result = await start_run(body, "thread-1", request)

        assert result == record
        # The existing thread is reused as-is; creation and status writes are
        # owned by the metadata helper and the run worker respectively.
        run_ctx.thread_store.create.assert_not_called()

    @pytest.mark.asyncio
    async def test_start_run_thread_upsert_exception_is_non_fatal(self, mock_deps):
        """Cover the exception handling for thread_meta upsert (non-fatal)."""
        bridge, run_mgr, run_ctx, request = mock_deps

        record = MagicMock()
        record.run_id = "run-upsert-fail"
        record.task = None
        run_mgr.create_or_reject.return_value = record

        run_ctx.thread_store.get = AsyncMock(side_effect=Exception("DB down"))

        body = SimpleNamespace(
            assistant_id="lead_agent",
            on_disconnect="cancel",
            input=None,
            config=None,
            metadata=None,
            multitask_strategy="reject",
            stream_mode=None,
            stream_subgraphs=False,
            interrupt_before=None,
            interrupt_after=None,
            context=None,
        )

        with (
            patch("app.gateway.services.get_stream_bridge", return_value=bridge),
            patch("app.gateway.services.get_run_manager", return_value=run_mgr),
            patch("app.gateway.services.get_run_context", return_value=run_ctx),
            patch("app.gateway.services.resolve_agent_factory") as mock_factory,
            patch("app.gateway.services.run_agent", new_callable=AsyncMock),
            patch("app.gateway.run_preparation.get_app_config") as mock_app_config,
        ):
            mock_factory.return_value = MagicMock()
            mock_app_config.return_value.get_model_config.return_value = None

            from app.gateway.services import start_run

            # Should not raise despite the upsert failure
            result = await start_run(body, "thread-1", request)
        assert result == record


# ---------------------------------------------------------------------------
# Lines 385-404: sse_consumer function
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Lines 75, 100, 104-105, 112, 183-185, 216-229, 248-251:
# Additional coverage from functions tested in test_gateway_services.py
# but not reachable when running test files separately.
# ---------------------------------------------------------------------------


class TestNormalizeStreamModesAdditional:
    def test_string_input(self):
        from app.gateway.services import normalize_stream_modes

        assert normalize_stream_modes("messages-tuple") == ["messages-tuple"]


class TestNormalizeInputAdditional:
    def test_passthrough_without_messages(self):
        from app.gateway.services import normalize_input

        result = normalize_input({"custom_key": "value"})
        assert result == {"custom_key": "value"}

    def test_rejects_malformed_message(self):
        import pytest
        from fastapi import HTTPException

        from app.gateway.services import normalize_input

        with pytest.raises(HTTPException) as excinfo:
            normalize_input({"messages": [{"role": "user", "content": "ok"}, {"oops": "no role here"}]})
        assert excinfo.value.status_code == 400
        assert "input.messages[1]" in excinfo.value.detail


class TestResolveAgentFactoryAdditional:
    def test_returns_canonical_lead_agent_factory(self):
        """All assistant ids resolve to the canonical lead-agent factory."""
        from app.gateway.services import resolve_agent_factory
        from deerflow.agents.lead_agent.agent import assemble_lead_agent

        assert resolve_agent_factory(None) is assemble_lead_agent
        assert resolve_agent_factory("lead_agent") is assemble_lead_agent
        assert resolve_agent_factory("finalis") is assemble_lead_agent


class TestBuildRunConfigContextAdditional:
    def test_with_context_preferred(self):
        from app.gateway.services import build_run_config

        config = build_run_config(
            "thread-1",
            {"context": {"user_id": "u-42", "thread_id": "thread-1"}},
            None,
        )
        assert "context" in config
        assert config["context"]["user_id"] == "u-42"
        # Caller data stays in context; configurable only carries the
        # checkpoint-facing thread id.
        assert config["configurable"] == {"thread_id": "thread-1"}

    def test_context_plus_configurable_warns(self, caplog):
        import logging

        from app.gateway.services import build_run_config

        with caplog.at_level(logging.WARNING, logger="app.gateway.services"):
            config = build_run_config(
                "thread-1",
                {"context": {"user_id": "u-42"}, "configurable": {"model_name": "gpt-4"}},
                None,
            )
        assert "context" in config
        assert any("both 'context' and 'configurable'" in r.message for r in caplog.records)

    def test_null_context_becomes_empty(self):
        from app.gateway.services import build_run_config

        config = build_run_config("thread-1", {"context": None}, None)
        assert config["context"] == {"thread_id": "thread-1"}

    def test_rejects_non_mapping_context(self):
        import pytest

        from app.gateway.services import build_run_config

        with pytest.raises(ValueError, match="context"):
            build_run_config("thread-1", {"context": "bad-context"}, None)

    def test_context_custom_agent_injects_agent_name(self):
        from app.gateway.services import build_run_config

        config = build_run_config(
            "thread-1",
            {"context": {"model_name": "deepseek-v3"}},
            None,
            assistant_id="finalis",
        )
        assert config["context"]["agent_name"] == "finalis"
        assert config["configurable"] == {"thread_id": "thread-1", "agent_name": "finalis"}

    def test_null_context_custom_agent(self):
        from app.gateway.services import build_run_config

        config = build_run_config("thread-1", {"context": None}, None, assistant_id="finalis")
        assert config["context"] == {"thread_id": "thread-1", "agent_name": "finalis"}


class TestSSEConsumer:
    """Test the sse_consumer async generator."""

    @pytest.mark.asyncio
    async def test_sse_consumer_yields_heartbeat(self):
        from app.gateway.services import END_SENTINEL, HEARTBEAT_SENTINEL, sse_consumer

        bridge = MagicMock()
        record = MagicMock()
        record.run_id = "run-hb"
        record.user_id = "user-1"
        record.status = MagicMock()
        record.on_disconnect = MagicMock()

        request = MagicMock()
        request.headers = {}
        request.is_disconnected = AsyncMock(return_value=False)

        run_mgr = MagicMock()
        run_mgr.get = AsyncMock(return_value=record)

        async def mock_subscribe(*args, **kwargs):
            yield HEARTBEAT_SENTINEL
            yield END_SENTINEL

        bridge.subscribe = mock_subscribe

        frames = []
        async for frame in sse_consumer(bridge, record, request, run_mgr):
            frames.append(frame)

        assert len(frames) == 2
        assert frames[0] == ": heartbeat\n\n"
        assert "event: end" in frames[1]

    @pytest.mark.asyncio
    async def test_sse_consumer_yields_end(self):
        from app.gateway.services import END_SENTINEL, sse_consumer

        bridge = MagicMock()
        record = MagicMock()
        record.run_id = "run-end"
        record.status = MagicMock()
        record.on_disconnect = MagicMock()

        request = MagicMock()
        request.headers = {}
        request.is_disconnected = AsyncMock(return_value=False)

        run_mgr = MagicMock()

        end_entry = MagicMock()
        end_entry.id = "evt-end-1"

        async def mock_subscribe(*args, **kwargs):
            yield END_SENTINEL

        bridge.subscribe = mock_subscribe

        frames = []
        async for frame in sse_consumer(bridge, record, request, run_mgr):
            frames.append(frame)

        assert len(frames) == 1
        assert "event: end" in frames[0]

    @pytest.mark.asyncio
    async def test_sse_consumer_yields_data_frame(self):
        from app.gateway.services import END_SENTINEL, sse_consumer

        bridge = MagicMock()
        record = MagicMock()
        record.run_id = "run-data"
        record.status = MagicMock()
        record.on_disconnect = MagicMock()

        request = MagicMock()
        request.headers = {}
        request.is_disconnected = AsyncMock(return_value=False)

        run_mgr = MagicMock()

        entry = MagicMock()
        entry.event = "values"
        entry.data = {"messages": [{"content": "hello"}]}
        entry.id = "evt-1"

        async def mock_subscribe(*args, **kwargs):
            yield entry
            yield END_SENTINEL

        bridge.subscribe = mock_subscribe

        frames = []
        async for frame in sse_consumer(bridge, record, request, run_mgr):
            frames.append(frame)

        assert len(frames) == 2
        assert "event: values" in frames[0]
        assert "hello" in frames[0]
        assert "event: end" in frames[1]

    @pytest.mark.asyncio
    async def test_sse_consumer_breaks_on_disconnect(self):
        from app.gateway.services import sse_consumer

        bridge = MagicMock()
        record = MagicMock()
        record.run_id = "run-dc"
        record.status = MagicMock()
        record.on_disconnect = MagicMock()

        request = MagicMock()
        request.headers = {}

        call_count = 0

        async def mock_is_disconnected():
            nonlocal call_count
            call_count += 1
            return True  # immediately disconnected

        request.is_disconnected = mock_is_disconnected

        run_mgr = MagicMock()

        entry = MagicMock()
        entry.event = "values"
        entry.data = {"x": 1}
        entry.id = "evt-1"

        async def mock_subscribe(*args, **kwargs):
            yield entry

        bridge.subscribe = mock_subscribe

        frames = []
        async for frame in sse_consumer(bridge, record, request, run_mgr):
            frames.append(frame)

        # No frames should be yielded since is_disconnected returns True
        assert frames == []

    @pytest.mark.asyncio
    async def test_sse_consumer_cancel_on_disconnect(self):
        """Cover the finally block: cancel run when disconnected + running."""
        from app.gateway.services import DisconnectMode, RunStatus, sse_consumer

        bridge = MagicMock()
        record = MagicMock()
        record.run_id = "run-cancel"
        record.status = RunStatus.running
        record.on_disconnect = DisconnectMode.cancel
        record.store_only = False

        request = MagicMock()
        request.headers = {"Last-Event-ID": "last-evt"}
        request.is_disconnected = AsyncMock(return_value=True)

        run_mgr = MagicMock()
        run_mgr.cancel = AsyncMock()

        async def mock_subscribe(*args, **kwargs):
            entry = MagicMock()
            entry.event = "values"
            entry.data = {"x": 1}
            entry.id = "evt-1"
            yield entry

        bridge.subscribe = mock_subscribe

        frames = []
        async for frame in sse_consumer(bridge, record, request, run_mgr):
            frames.append(frame)

        run_mgr.cancel.assert_called_once_with("run-cancel")

    @pytest.mark.asyncio
    async def test_sse_consumer_no_cancel_when_continue_mode(self):
        """Don't cancel when on_disconnect is continue."""
        from app.gateway.services import DisconnectMode, RunStatus, sse_consumer

        bridge = MagicMock()
        record = MagicMock()
        record.run_id = "run-continue"
        record.status = RunStatus.running
        record.on_disconnect = DisconnectMode.continue_

        request = MagicMock()
        request.headers = {}
        request.is_disconnected = AsyncMock(return_value=True)

        run_mgr = MagicMock()
        run_mgr.cancel = AsyncMock()

        async def mock_subscribe(*args, **kwargs):
            entry = MagicMock()
            entry.event = "values"
            entry.data = {"x": 1}
            entry.id = "evt-1"
            yield entry

        bridge.subscribe = mock_subscribe

        frames = []
        async for frame in sse_consumer(bridge, record, request, run_mgr):
            frames.append(frame)

        run_mgr.cancel.assert_not_called()

    @pytest.mark.asyncio
    async def test_sse_consumer_no_cancel_when_run_completed(self):
        """Don't cancel when the run has already completed."""
        from app.gateway.services import DisconnectMode, RunStatus, sse_consumer

        bridge = MagicMock()
        record = MagicMock()
        record.run_id = "run-done"
        record.status = RunStatus.success
        record.on_disconnect = DisconnectMode.cancel

        request = MagicMock()
        request.headers = {}
        request.is_disconnected = AsyncMock(return_value=True)

        run_mgr = MagicMock()
        run_mgr.cancel = AsyncMock()

        async def mock_subscribe(*args, **kwargs):
            entry = MagicMock()
            entry.event = "values"
            entry.data = {"x": 1}
            entry.id = "evt-1"
            yield entry

        bridge.subscribe = mock_subscribe

        frames = []
        async for frame in sse_consumer(bridge, record, request, run_mgr):
            frames.append(frame)

        run_mgr.cancel.assert_not_called()

    @pytest.mark.asyncio
    async def test_sse_consumer_with_last_event_id(self):
        """Cover the Last-Event-ID header being passed to subscribe."""
        from app.gateway.services import END_SENTINEL, sse_consumer

        bridge = MagicMock()
        record = MagicMock()
        record.run_id = "run-replay"
        record.status = MagicMock()
        record.on_disconnect = MagicMock()

        request = MagicMock()
        request.headers = {"Last-Event-ID": "evt-42"}
        request.is_disconnected = AsyncMock(return_value=False)

        run_mgr = MagicMock()

        subscribe_calls = []

        async def mock_subscribe(*args, **kwargs):
            subscribe_calls.append(kwargs)
            yield END_SENTINEL

        bridge.subscribe = mock_subscribe

        frames = []
        async for frame in sse_consumer(bridge, record, request, run_mgr):
            frames.append(frame)

        assert subscribe_calls[0]["last_event_id"] == "evt-42"


# ---------------------------------------------------------------------------
# _discard_canonical_run_snapshot: snapshot rows + prepared view compensation
# (item 10 T2 — immediate compensation must clean files even without a
# session factory, and must never raise over the original rejection error)
# ---------------------------------------------------------------------------


def _make_prepared_view(base_dir, run_id: str):
    """Create a prepared run-skill view plus one staging directory for it."""

    from app.agentplatform.resources.run_skill_views import view_path, view_root

    view = view_path(base_dir, run_id)
    (view / "custom").mkdir(parents=True)
    (view / "custom" / "SKILL.md").write_text("# frozen\n")
    staging = view_root(base_dir) / f".{run_id}-abcd1234"
    staging.mkdir()
    (staging / "partial").write_text("partial\n")
    return view, staging


class TestDiscardCanonicalRunSnapshot:
    @pytest.mark.asyncio
    async def test_discard_cleans_view_and_staging_without_session_factory(self, tmp_path):
        """File-only deployments (no session factory) still reclaim prepared files."""

        from app.gateway.services import _discard_canonical_run_snapshot

        run_id = str(uuid.uuid4())
        view, staging = _make_prepared_view(tmp_path, run_id)

        with (
            patch("deerflow.config.paths.get_paths", return_value=SimpleNamespace(base_dir=tmp_path)),
            patch("deerflow.persistence.engine.get_session_factory", return_value=None),
        ):
            await _discard_canonical_run_snapshot(run_id)

        assert not view.exists()
        assert not staging.exists()

    @pytest.mark.asyncio
    async def test_discard_deletes_only_this_runs_snapshot_rows_and_files(self, tmp_path):
        """With a session factory, this run's snapshot rows and files go; others stay."""

        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
        import app.agentplatform.rbac_models  # noqa: F401 - register users_ext for audit FK
        import deerflow.persistence.models  # noqa: F401 - register persistence tables
        from app.agentplatform.resource_models import RunResourceSnapshot
        from app.gateway.services import _discard_canonical_run_snapshot
        from deerflow.persistence.base import Base

        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'snapshots.db'}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        run_id = str(uuid.uuid4())
        other_run_id = str(uuid.uuid4())
        async with session_factory() as session:
            session.add_all(
                [
                    RunResourceSnapshot(
                        id=str(uuid.uuid4()),
                        run_id=run_id,
                        root_resource_id="res-root",
                        resource_id="res-1",
                        version=1,
                        content_hash="h" * 64,
                        authz_revision=1,
                    ),
                    RunResourceSnapshot(
                        id=str(uuid.uuid4()),
                        run_id=other_run_id,
                        root_resource_id="res-root",
                        resource_id="res-2",
                        version=1,
                        content_hash="h" * 64,
                        authz_revision=1,
                    ),
                ]
            )
            await session.commit()
        view, staging = _make_prepared_view(tmp_path, run_id)
        other_view, other_staging = _make_prepared_view(tmp_path, other_run_id)

        try:
            with (
                patch("deerflow.config.paths.get_paths", return_value=SimpleNamespace(base_dir=tmp_path)),
                patch("deerflow.persistence.engine.get_session_factory", return_value=session_factory),
            ):
                await _discard_canonical_run_snapshot(run_id)

            async with session_factory() as session:
                remaining = sorted((await session.execute(select(RunResourceSnapshot.run_id))).scalars())
            assert remaining == [other_run_id]
            assert not view.exists()
            assert not staging.exists()
            assert other_view.exists()
            assert other_staging.exists()
        finally:
            await engine.dispose()

    @pytest.mark.asyncio
    async def test_discard_still_cleans_files_when_snapshot_delete_fails(self, tmp_path):
        """A database failure is logged; prepared files are still reclaimed."""

        from app.gateway.services import _discard_canonical_run_snapshot

        class _BrokenSessionFactory:
            def __call__(self):
                raise RuntimeError("database unavailable")

        run_id = str(uuid.uuid4())
        view, staging = _make_prepared_view(tmp_path, run_id)

        with (
            patch("deerflow.config.paths.get_paths", return_value=SimpleNamespace(base_dir=tmp_path)),
            patch("deerflow.persistence.engine.get_session_factory", return_value=_BrokenSessionFactory()),
        ):
            await _discard_canonical_run_snapshot(run_id)  # must not raise

        assert not view.exists()
        assert not staging.exists()

    @pytest.mark.asyncio
    async def test_discard_isolates_file_cleanup_failure(self, tmp_path):
        """A broken paths lookup is logged, never raised (must not mask the original error)."""

        from app.gateway.services import _discard_canonical_run_snapshot

        run_id = str(uuid.uuid4())
        view, staging = _make_prepared_view(tmp_path, run_id)

        with (
            patch("deerflow.config.paths.get_paths", side_effect=RuntimeError("paths unavailable")),
            patch("deerflow.persistence.engine.get_session_factory", return_value=None),
        ):
            await _discard_canonical_run_snapshot(run_id)  # must not raise

        # The view stays for the TTL sweeper when cleanup itself fails.
        assert view.exists()
        assert staging.exists()
