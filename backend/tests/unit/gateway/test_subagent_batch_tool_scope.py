"""Durable batch item tool-scope regressions (item 47, A1 follow-up).

Canonical Runs bind the fail-closed tool scope around ``_execute_run``. Durable
batch items deliberately execute later in Gateway-owned background tasks (or an
explicit ``SubagentRuntime`` worker), so they carry no canonical Run scope and
must fail closed on their own: a batch subagent must never receive the raw,
unscoped ``knowledge_search`` provider tool. The fail-closed result matches
A1's ``bind_canonical_run_subagent_scope()`` with ``subagent_enabled=False``:
an empty ``KnowledgeScope`` drops ``knowledge_search`` while every other tool
passes through untouched.
"""

from __future__ import annotations

import asyncio
from datetime import UTC
from enum import Enum
from types import SimpleNamespace
from typing import Any

import pytest

import deerflow.tools.tools
from deerflow.config.subagent_batches_config import SubagentBatchesConfig
from deerflow.config.subagent_runtime_config import SubagentRuntimeConfig
from deerflow.extensions import reset_default_extension_seams
from deerflow.subagents import SubagentRuntime
from deerflow.subagents import batch_service as service_module
from deerflow.subagents.batch_service import SubagentBatchService
from deerflow.subagents.capacity import SubagentExecutionCapacity

_TIMEOUT = 15.0


class FakeStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"

    @property
    def is_terminal(self) -> bool:
        return self in {FakeStatus.COMPLETED, FakeStatus.FAILED}


def _tool(name: str) -> SimpleNamespace:
    return SimpleNamespace(name=name)


@pytest.fixture
def stock_tools(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Load a real stock factory with ``knowledge_search`` plus plain tools.

    Only the provider resolution is stubbed; the stock assembly and the
    registered ``ToolAssembler`` scope seam run for real, so the test proves
    the actual assembled list instead of a stubbed batch filter.
    """
    from app.agentplatform.tool_adapter import install_tool_scopes

    knowledge_tool = _tool("knowledge_search")
    read_tool = _tool("read_file")
    write_tool = _tool("write_file")
    config = SimpleNamespace(
        tools=[
            SimpleNamespace(name="knowledge_search", group="test", use="tests.fake:knowledge_search"),
            SimpleNamespace(name="read_file", group="test", use="tests.fake:read_file"),
        ],
        models=[],
        get_model_config=lambda _name: None,
    )
    tools_by_use = {
        "tests.fake:knowledge_search": knowledge_tool,
        "tests.fake:read_file": read_tool,
    }
    monkeypatch.setattr(deerflow.tools.tools, "is_host_bash_allowed", lambda _cfg: True)
    monkeypatch.setattr(deerflow.tools.tools, "resolve_variable", lambda use, _base: tools_by_use[use])
    monkeypatch.setattr(deerflow.tools.tools, "BUILTIN_TOOLS", [write_tool])
    monkeypatch.setattr(deerflow.tools.tools, "SUBAGENT_TOOLS", [])
    monkeypatch.setattr(deerflow.tools.tools, "is_mcp_task_runtime_available", lambda: False)
    monkeypatch.setattr(deerflow.tools.tools, "is_subagent_batch_runtime_available", lambda: False)
    reset_default_extension_seams()
    install_tool_scopes()
    yield SimpleNamespace(config=config, knowledge=knowledge_tool, read=read_tool, write=write_tool)
    reset_default_extension_seams()


def _item(batch_id: str = "batch-1") -> dict[str, Any]:
    return {
        "id": "item-1",
        "item_key": "record-1",
        "prompt": "Process record 1",
        "batch": {
            "id": batch_id,
            "thread_id": "thread-1",
            "user_id": "user-1",
            "run_id": "run-1",
            "execution_spec": {
                "subagent_config": {
                    "name": "general-purpose",
                    "description": "General purpose",
                    "system_prompt": "Work carefully.",
                },
                "parent_model": "model-a",
                "tool_groups": None,
            },
        },
    }


class _Repository:
    def __init__(self, *, item: dict[str, Any] | None = None) -> None:
        self._item = item or _item()
        self._claimed = False
        self.finalized: list[dict[str, Any]] = []

    async def claim_items(self, **_kwargs):
        if self._claimed:
            return []
        self._claimed = True
        return [self._item]

    async def mark_item_running(self, *_args, **_kwargs):
        return True

    async def renew_item_lease(self, *_args, **_kwargs):
        return {"valid": True, "cancel_requested": False}

    async def finalize_item(self, *_args, **kwargs):
        self.finalized.append(kwargs)
        return True


@pytest.fixture
def captured_execution(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Capture the tools passed to ``SubagentExecutor`` and terminate the item."""
    result = SimpleNamespace(
        status=FakeStatus.PENDING,
        result=None,
        error=None,
        stop_reason=None,
        token_usage_records=None,
    )
    state = SimpleNamespace(tools=None, result=result)

    class _Executor:
        def __init__(self, **kwargs) -> None:
            state.tools = kwargs["tools"]

        def execute_async(self, _prompt, task_id=None):
            result.status = FakeStatus.COMPLETED
            result.result = "done"
            return "execution-1"

    monkeypatch.setattr(service_module, "SubagentStatus", FakeStatus)
    monkeypatch.setattr(service_module, "resolve_subagent_model_name", lambda *_a, **_k: "model-a")
    monkeypatch.setattr(service_module, "SubagentExecutor", _Executor)
    monkeypatch.setattr(service_module, "get_background_task_result", lambda _execution_id: result)
    monkeypatch.setattr(service_module, "cleanup_background_task", lambda _execution_id: None)
    return state


def _names(tools: list[Any] | None) -> list[str]:
    return [tool.name for tool in (tools or [])]


@pytest.mark.asyncio
async def test_gateway_batch_item_fails_closed_while_canonical_run_binding_is_active(
    stock_tools: SimpleNamespace,
    captured_execution: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Gateway startup poller + concurrent canonical Run binding (item 47).

    The poller starts outside any canonical binding (matching Gateway
    lifespan); a canonical Run task concurrently holds
    ``bind_canonical_run_subagent_scope()`` while the batch worker assembles
    its item. The batch subagent must not receive the raw ``knowledge_search``
    tool, and non-knowledge tools must remain intact.
    """
    from app.agentplatform import tool_adapter
    from app.agentplatform.tool_adapter import bind_canonical_run_subagent_scope
    from app.subagent_batches import SubagentBatchService as GatewayBatchService
    from deerflow.utils.assembly_io import run_assembly

    repository = _Repository()
    service = GatewayBatchService(
        repository=repository,
        config=SubagentBatchesConfig(poll_interval_seconds=0.1, lease_seconds=120),
        runtime_config=SubagentRuntimeConfig(max_running=1),
        app_config=stock_tools.config,
        execution_capacity=SubagentExecutionCapacity(SubagentRuntimeConfig(max_running=1)),
    )

    canonical_entered = asyncio.Event()
    canonical_release = asyncio.Event()
    observed: dict[str, Any] = {}

    async def canonical_side() -> None:
        with bind_canonical_run_subagent_scope():
            observed["binding"] = tool_adapter._PENDING_TOOL_ASSEMBLY.get()
            canonical_entered.set()
            observed["direct"] = await run_assembly(
                deerflow.tools.get_available_tools,
                app_config=stock_tools.config,
                subagent_enabled=False,
                include_mcp=False,
                include_upload_tool=False,
            )
            await canonical_release.wait()

    canonical_task = asyncio.create_task(canonical_side(), name="canonical-run")
    try:
        await asyncio.wait_for(canonical_entered.wait(), timeout=_TIMEOUT)
        await service.start()
        # Poller works until the captured executor has run; wait on finalize.
        deadline = asyncio.get_running_loop().time() + _TIMEOUT
        while not repository.finalized:
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError("batch item did not finalize")
            await asyncio.sleep(0.01)
        assert canonical_task.done() is False
    finally:
        canonical_release.set()
        await asyncio.wait_for(canonical_task, timeout=_TIMEOUT)
        await service.stop()

    assert observed["binding"] is not None
    assert _names(observed["direct"]) == ["read_file", "write_file", "inspect_run_status"]
    assert _names(captured_execution.tools) == ["read_file", "write_file", "inspect_run_status"]
    assert all(tool is not stock_tools.knowledge for tool in captured_execution.tools)
    assert {tool.name for tool in captured_execution.tools} == {"read_file", "write_file", "inspect_run_status"}


@pytest.mark.asyncio
async def test_harness_batch_service_direct_run_once_fails_closed(
    stock_tools: SimpleNamespace,
    captured_execution: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct ``run_once`` call on the harness service also fails closed."""
    repository = _Repository()
    service = SubagentBatchService(
        repository=repository,
        config=SubagentBatchesConfig(lease_seconds=120),
        runtime_config=SubagentRuntimeConfig(max_running=1),
        app_config=stock_tools.config,
        execution_capacity=SubagentExecutionCapacity(SubagentRuntimeConfig(max_running=1)),
    )

    await service.run_once(now=service_module.datetime.now(UTC))
    await asyncio.wait_for(asyncio.gather(*list(service._executions.values())), timeout=_TIMEOUT)

    assert repository.finalized
    assert _names(captured_execution.tools) == ["read_file", "write_file", "inspect_run_status"]
    # Only ``knowledge_search`` is dropped; every other tool object is the
    # untouched stock tool (client-visible behavior change stays narrow).
    assert any(tool is stock_tools.read for tool in captured_execution.tools)
    assert any(tool is stock_tools.write for tool in captured_execution.tools)


@pytest.mark.asyncio
async def test_subagent_runtime_owned_batch_item_fails_closed(
    stock_tools: SimpleNamespace,
    captured_execution: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An explicit ``SubagentRuntime`` batch worker fails closed without Gateway."""
    repository = _Repository()
    runtime = SubagentRuntime(
        SubagentRuntimeConfig(max_running=1),
        batch_repository=repository,
        batch_config=SubagentBatchesConfig(enabled=True, poll_interval_seconds=0.1, lease_seconds=120),
        app_config=stock_tools.config,
    )

    async with runtime:
        deadline = asyncio.get_running_loop().time() + _TIMEOUT
        while not repository.finalized:
            if asyncio.get_running_loop().time() > deadline:
                raise AssertionError("runtime-owned batch item did not finalize")
            await asyncio.sleep(0.01)

    assert _names(captured_execution.tools) == ["read_file", "write_file", "inspect_run_status"]
