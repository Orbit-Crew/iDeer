from __future__ import annotations

import asyncio

import pytest
from agentplatform_extension.knowledge.scope import KnowledgeScope
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from app.agentplatform.workflows.v2 import compiler as compiler_module
from app.agentplatform.workflows.v2.adapters import ActionAdapterRegistry, ActionResolutionError
from app.agentplatform.workflows.v2.compiler import (
    WorkflowCancelled,
    WorkflowGraphCompiler,
    WorkflowNodeFailed,
    WorkflowNodeTimeout,
    WorkflowTransientError,
)
from app.agentplatform.workflows.v2.file_roots import workflow_state_root
from app.agentplatform.workflows.v2.parser import parse_workflow_v2


def test_registry_resolves_adapter_again_for_each_run() -> None:
    registry = ActionAdapterRegistry()
    calls: list[str] = []

    class Adapter:
        async def run(self, context, params):
            calls.append(context.idempotency_key)
            return {"ok": True}

    registry.register("tool", "echo", Adapter())
    assert registry.resolve("tool", "echo") is registry.resolve("tool", "echo")
    assert calls == []
    with pytest.raises(ActionResolutionError, match="unknown tool adapter 'missing'"):
        registry.resolve("tool", "missing")


@pytest.mark.asyncio
async def test_compiler_runs_action_and_writes_structured_output() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: hello
inputs:
  optional_source: {type: string, default: ""}
state: {}
entrypoint: hello
nodes:
  - id: hello
    type: action
    action:
      kind: tool
      name: echo
edges: []
"""
    )

    class Adapter:
        async def run(self, context, params):
            return {"message": "done"}

    graph = WorkflowGraphCompiler(definition, ActionAdapterRegistry({("tool", "echo"): Adapter()})).compile()
    result = await graph.ainvoke({"inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:test"}})

    assert result["outputs"]["hello"] == {"message": "done"}


@pytest.mark.asyncio
async def test_compiler_passes_run_model_to_agent_context() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: model-choice
inputs: {}
state: {}
entrypoint: run
nodes:
  - id: run
    type: action
    action:
      kind: agent
      name: worker
edges: []
"""
    )
    seen: list[str | None] = []

    class Adapter:
        async def run(self, context, params):
            seen.append(context.model_name)
            return {"ok": True}

    graph = WorkflowGraphCompiler(definition, ActionAdapterRegistry({("agent", "worker"): Adapter()})).compile()
    await graph.ainvoke(
        {"inputs": {}, "state": {}, "outputs": {}, "model_name": "model-b"},
        config={"configurable": {"thread_id": "wf:model-choice"}},
    )

    assert seen == ["model-b"]


@pytest.mark.asyncio
async def test_compiler_propagates_frozen_knowledge_scope_to_agent_and_tool_nodes() -> None:
    """H1: the graph state must carry the frozen evidence scope into both
    agent and tool action contexts, including the B1 dataset-keyed fields."""
    definition = parse_workflow_v2(
        """
schema_version: 2
name: knowledge-scope
inputs: {}
state: {}
entrypoint: agent_step
nodes:
  - id: agent_step
    type: action
    action:
      kind: agent
      name: worker
  - id: tool_step
    type: action
    action:
      kind: tool
      name: search
edges:
  - {from: agent_step, to: tool_step}
"""
    )
    received: dict[str, object] = {}

    class Adapter:
        def __init__(self, node_id: str) -> None:
            self.node_id = node_id

        async def run(self, context, params):
            received[self.node_id] = context.knowledge_scope
            return {"ok": True}

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry(
            {
                ("agent", "worker"): Adapter("agent"),
                ("tool", "search"): Adapter("tool"),
            }
        ),
    ).compile()
    scope = {
        "bindings": {"kb-1": "dataset-1"},
        "logical_selectors": ["kb-1"],
        "revisions": {"kb-1": {"revision_id": "revision-1"}},
        "ready_document_ids": {"dataset-1": ["provider-doc-1"]},
        "retrieval_profiles": {"dataset-1": {"top_k": 5}},
        "revision_metadata": {
            "dataset-1": {
                "knowledge_base_id": "kb-1",
                "revision_id": "revision-1",
                "configuration_source": "frozen_run_revision",
                "documents": {"provider-doc-1": {"logical_document_id": "doc-1"}},
            }
        },
    }

    await graph.ainvoke(
        {"inputs": {}, "state": {}, "outputs": {}, "knowledge_scope": scope},
        config={"configurable": {"thread_id": "wf:knowledge-scope"}},
    )

    for node_id in ("agent", "tool"):
        passed = received[node_id]
        assert passed is not None
        assert passed.bindings == (("kb-1", "dataset-1"),)
        assert passed.document_ids_for("dataset-1") == ("provider-doc-1",)
        assert passed.retrieval_profile_for("dataset-1") == {"top_k": 5}
        assert passed.revision_metadata_for("dataset-1")["documents"] == {"provider-doc-1": {"logical_document_id": "doc-1"}}
        assert passed.revision_metadata_for("dataset-1")["configuration_source"] == "frozen_run_revision"


@pytest.mark.asyncio
async def test_compiler_degrades_legacy_bindings_only_and_missing_knowledge_scope() -> None:
    """H1 compatibility: evidence persisted before B1 (bindings only) keeps
    its binding scope with empty optional projections; A2: a run without a
    recorded scope gets the empty fail-closed scope instead of ``None``."""
    definition = parse_workflow_v2(
        """
schema_version: 2
name: knowledge-scope-legacy
inputs: {}
state: {}
entrypoint: run
nodes:
  - id: run
    type: action
    action:
      kind: tool
      name: echo
edges: []
"""
    )
    seen: list = []

    class Adapter:
        async def run(self, context, params):
            seen.append(context.knowledge_scope)
            return {"ok": True}

    graph = WorkflowGraphCompiler(definition, ActionAdapterRegistry({("tool", "echo"): Adapter()})).compile()
    await graph.ainvoke(
        {
            "inputs": {},
            "state": {},
            "outputs": {},
            "knowledge_scope": {"bindings": {"kb-1": "dataset-1"}, "logical_selectors": ["kb-1"], "revisions": {}},
        },
        config={"configurable": {"thread_id": "wf:knowledge-scope-legacy"}},
    )
    await graph.ainvoke(
        {"inputs": {}, "state": {}, "outputs": {}},
        config={"configurable": {"thread_id": "wf:knowledge-scope-missing"}},
    )
    await graph.ainvoke(
        {"inputs": {}, "state": {}, "outputs": {}, "knowledge_scope": None},
        config={"configurable": {"thread_id": "wf:knowledge-scope-explicit-none"}},
    )

    legacy, missing, explicit_none = seen
    assert legacy is not None
    assert legacy.bindings == (("kb-1", "dataset-1"),)
    assert legacy.ready_document_ids == ()
    assert legacy.retrieval_profiles == ()
    assert legacy.revision_metadata == ()
    assert missing == KnowledgeScope()
    assert explicit_none == KnowledgeScope()


@pytest.mark.asyncio
async def test_compiler_renders_agent_file_access_into_action_context() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: scoped
inputs:
  upload_dir: {type: string}
  output_base_dir: {type: string}
state: {}
entrypoint: collect
nodes:
  - id: collect
    type: action
    action:
      kind: agent
      name: scoped-agent
      file_access:
        read: ["{{inputs.upload_dir}}"]
        write: ["{{inputs.output_base_dir}}/artifacts/evidence"]
edges: []
"""
    )
    captured = None

    class Adapter:
        async def run(self, context, params):
            nonlocal captured
            captured = context.file_access
            return "ok"

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("agent", "scoped-agent"): Adapter()}),
    ).compile()
    await graph.ainvoke(
        {
            "inputs": {"upload_dir": "/inputs/case", "output_base_dir": "/outputs/run"},
            "state": {},
            "outputs": {},
        },
        config={"configurable": {"thread_id": "wf:scoped"}},
    )

    assert captured == {
        "read": ["/inputs/case", workflow_state_root()],
        "write": ["/outputs/run/artifacts/evidence"],
    }


@pytest.mark.asyncio
async def test_compiler_omits_unresolved_optional_file_access_roots() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: optional-scope
inputs:
  optional_source: {type: string, default: ""}
state: {}
entrypoint: collect
nodes:
  - id: collect
    type: action
    action:
      kind: agent
      name: scoped-agent
      file_access:
        read: ["{{inputs.optional_source}}", "/mnt/skills/fault-zeroing"]
        write: []
edges: []
"""
    )
    captured = None

    class Adapter:
        async def run(self, context, params):
            nonlocal captured
            captured = context.file_access
            return "ok"

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("agent", "scoped-agent"): Adapter()}),
    ).compile()
    await graph.ainvoke(
        {"inputs": {}, "state": {}, "outputs": {}},
        config={"configurable": {"thread_id": "wf:optional-scope"}},
    )

    assert captured == {"read": ["/mnt/skills/fault-zeroing", workflow_state_root()], "write": []}


@pytest.mark.asyncio
async def test_compiler_retries_only_when_explicitly_configured() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: retry
inputs: {}
state: {}
entrypoint: task
nodes:
  - id: task
    type: action
    retry: {max_attempts: 2}
    action: {kind: tool, name: flaky}
edges: []
"""
    )
    attempts = 0

    class Adapter:
        async def run(self, context, params):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("transient")
            return "ok"

    graph = WorkflowGraphCompiler(definition, ActionAdapterRegistry({("tool", "flaky"): Adapter()})).compile()
    result = await graph.ainvoke({"inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:retry"}})
    assert result["outputs"]["task"] == "ok"
    assert attempts == 2


@pytest.mark.asyncio
async def test_compiler_applies_declared_state_write_without_overwriting_other_state() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: state-write
inputs: {}
state: {left: {type: integer}, right: {type: integer}}
entrypoint: left
nodes:
  - id: left
    type: action
    action: {kind: tool, name: left}
    writes: [$.state.left]
  - id: right
    type: action
    action: {kind: tool, name: right}
    writes: [$.state.right]
edges: [{from: left, to: right}]
"""
    )

    class Adapter:
        async def run(self, context, params):
            return 1 if context.node_id == "left" else 2

    graph = WorkflowGraphCompiler(definition, ActionAdapterRegistry({("tool", "left"): Adapter(), ("tool", "right"): Adapter()})).compile()
    result = await graph.ainvoke({"inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:state"}})

    assert result["state"] == {"left": 1, "right": 2}


def test_route_expression_rejects_calls_and_attribute_access() -> None:
    with pytest.raises(ValueError, match="unsupported syntax"):
        parse_workflow_v2(
            """
schema_version: 2
name: unsafe
inputs: {}
state: {flag: {type: boolean}}
entrypoint: route
nodes:
  - id: route
    type: route
    expression: "$.state.flag.__class__"
  - id: safe
    type: interrupt
    roles: [user]
  - id: other
    type: interrupt
    roles: [user]
edges: [{from: route, to: safe}, {from: route, to: other}]
"""
        )


@pytest.mark.asyncio
async def test_compiler_materializes_state_to_workspace_and_extends_read_roots(tmp_path) -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: handoff
inputs: {}
state: {findings: {type: string}}
entrypoint: produce
nodes:
  - id: produce
    type: action
    action: {kind: tool, name: produce}
    writes: [$.state.findings]
  - id: consume
    type: action
    action:
      kind: agent
      name: consume
      file_access:
        read: ["/mnt/user-data/outputs/artifacts/"]
        write: []
      params:
        prompt: |
          读取 {{state_files.findings}}
edges: [{from: produce, to: consume}]
"""
    )
    state_root = workflow_state_root()
    state_file_host = tmp_path / "runs" / "run-1" / ".workflow" / "state" / "findings.md"

    def resolver(p: str) -> str | None:
        if p == state_root or p.startswith(f"{state_root}/"):
            return str(state_file_host if p.endswith("findings.md") else tmp_path / "runs" / "run-1" / ".workflow" / "state")
        return None

    captured: dict = {}

    class Adapter:
        async def run(self, context, params):
            captured[context.node_id] = (params, context.file_access)
            return "findings report" if context.node_id == "produce" else "done"

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "produce"): Adapter(), ("agent", "consume"): Adapter()}),
        artifact_resolver=resolver,
    ).compile()
    result = await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:handoff"}})

    assert state_file_host.read_text(encoding="utf-8") == "findings report"
    assert result["state"]["findings"] == "findings report"

    consume_params, consume_access = captured["consume"]
    assert "读取 /mnt/user-data/workspace/.workflow/state/findings.md" in consume_params["prompt"]
    assert consume_access["read"] == ["/mnt/user-data/outputs/artifacts/", workflow_state_root()]


@pytest.mark.asyncio
async def test_compiler_materializes_structured_state_as_json(tmp_path) -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: json-state
inputs: {}
state: {payload: {type: object}}
entrypoint: emit
nodes:
  - id: emit
    type: action
    action: {kind: tool, name: emit}
    writes: [$.state.payload]
edges: []
"""
    )
    state_file_host = tmp_path / "runs" / "run-1" / ".workflow" / "state" / "payload.json"

    def resolver(p: str) -> str | None:
        return str(state_file_host) if p.endswith("payload.json") else None

    class Adapter:
        async def run(self, context, params):
            return {"a": 1}

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "emit"): Adapter()}),
        artifact_resolver=resolver,
    ).compile()
    await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:json-state"}})

    assert state_file_host.read_text(encoding="utf-8") == '{\n  "a": 1\n}'


@pytest.mark.asyncio
async def test_compiler_pauses_on_transient_error_after_dedicated_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: transient
inputs: {}
state: {task: {type: string}}
entrypoint: task
nodes:
  - id: task
    type: action
    action: {kind: tool, name: flaky}
    writes: [$.state.task]
edges: []
"""
    )
    # shrink the transient backoff schedule for a fast test; the node declares no
    # retry policy, so the budget must come from WorkflowTransientError handling
    monkeypatch.setattr(compiler_module, "_TRANSIENT_MAX_ATTEMPTS", 2)
    monkeypatch.setattr(compiler_module, "_TRANSIENT_BACKOFF_BASE_SECONDS", 0)
    attempts = 0
    events: list[tuple[str, dict]] = []

    class Adapter:
        async def run(self, context, params):
            nonlocal attempts
            attempts += 1
            raise WorkflowTransientError("LLM provider unavailable")

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "flaky"): Adapter()}),
        emit_event=emit,
    ).compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "wf:transient"}}
    paused = await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config=config)

    assert attempts == 2
    assert paused["__interrupt__"][0].value == {"type": "transient_error", "node_id": "task", "error": "LLM provider unavailable"}
    assert not any(event_type == "node_failed" for event_type, _ in events)


@pytest.mark.asyncio
async def test_compiler_resumes_after_transient_error(monkeypatch: pytest.MonkeyPatch) -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: transient-recover
inputs: {}
state: {task: {type: string}}
entrypoint: task
nodes:
  - id: task
    type: action
    action: {kind: tool, name: flaky}
    writes: [$.state.task]
edges: []
"""
    )
    monkeypatch.setattr(compiler_module, "_TRANSIENT_MAX_ATTEMPTS", 2)
    monkeypatch.setattr(compiler_module, "_TRANSIENT_BACKOFF_BASE_SECONDS", 0)
    attempts = 0

    class Adapter:
        async def run(self, context, params):
            nonlocal attempts
            attempts += 1
            if attempts <= 2:
                raise WorkflowTransientError("LLM provider unavailable")
            return "recovered"

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "flaky"): Adapter()}),
    ).compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "wf:transient-recover"}}
    paused = await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config=config)
    assert paused["__interrupt__"]

    completed = await graph.ainvoke(Command(resume={"operator": "ok"}), config=config)

    assert completed["state"]["task"] == "recovered"
    assert attempts == 3


@pytest.mark.asyncio
async def test_compiler_fails_node_on_failed_marker_and_retries() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: failed
inputs: {}
state: {task: {type: string}}
entrypoint: task
nodes:
  - id: task
    type: action
    retry: {max_attempts: 2}
    action: {kind: tool, name: flaky}
    writes: [$.state.task]
edges: []
"""
    )
    attempts = 0
    events: list[tuple[str, dict]] = []

    class Adapter:
        async def run(self, context, params):
            nonlocal attempts
            attempts += 1
            return "FAILED: 无法读取证据文件"

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "flaky"): Adapter()}),
        emit_event=emit,
    ).compile()

    with pytest.raises(WorkflowNodeFailed, match="reported failure"):
        await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:failed"}})

    assert attempts == 2
    failed = [event for event in events if event[0] == "node_failed"]
    assert failed and failed[0][1]["node_id"] == "task"
    assert failed[0][1]["error"] == "node 'task' reported failure: FAILED: 无法读取证据文件"
    assert failed[0][1]["finished_at"]


@pytest.mark.asyncio
async def test_compiler_accepts_result_after_transient_failed_marker() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: recover
inputs: {}
state: {task: {type: string}}
entrypoint: task
nodes:
  - id: task
    type: action
    retry: {max_attempts: 2}
    action: {kind: tool, name: flaky}
    writes: [$.state.task]
edges: []
"""
    )
    attempts = 0

    class Adapter:
        async def run(self, context, params):
            nonlocal attempts
            attempts += 1
            return "FAILED: 临时问题" if attempts == 1 else "ok"

    graph = WorkflowGraphCompiler(definition, ActionAdapterRegistry({("tool", "flaky"): Adapter()})).compile()
    result = await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:recover"}})

    assert result["state"]["task"] == "ok"
    assert attempts == 2


@pytest.mark.asyncio
async def test_compiler_waits_for_all_fork_branches_before_join() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: parallel
inputs: {}
state: {}
entrypoint: fork
nodes:
  - id: fork
    type: fork
    branches: [left, right]
    join: join
  - id: left
    type: action
    action: {kind: tool, name: branch}
  - id: right
    type: action
    action: {kind: tool, name: branch}
  - id: join
    type: join
    fork: fork
    
edges:
  - {from: fork, to: left}
  - {from: fork, to: right}
  - {from: left, to: join}
  - {from: right, to: join}
"""
    )
    seen: list[str] = []

    class Adapter:
        async def run(self, context, params):
            seen.append(context.node_id)
            return context.node_id

    graph = WorkflowGraphCompiler(definition, ActionAdapterRegistry({("tool", "branch"): Adapter()})).compile()
    result = await graph.ainvoke({"run_id": "run-parallel", "inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:parallel"}})

    assert set(seen) == {"left", "right"}
    assert set(result["outputs"]) == {"left", "right"}


@pytest.mark.asyncio
async def test_compiler_routes_join_to_next_node() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: parallel-next
inputs: {}
state: {}
entrypoint: fork
nodes:
  - id: fork
    type: fork
    branches: [left, right]
    join: join
  - id: left
    type: action
    action: {kind: tool, name: branch}
  - id: right
    type: action
    action: {kind: tool, name: branch}
  - id: join
    type: join
    fork: fork
  - id: next
    type: action
    action: {kind: tool, name: branch}
edges:
  - {from: fork, to: left}
  - {from: fork, to: right}
  - {from: left, to: join}
  - {from: right, to: join}
  - {from: join, to: next}
"""
    )
    seen: list[str] = []

    class Adapter:
        async def run(self, context, params):
            seen.append(context.node_id)
            return context.node_id

    graph = WorkflowGraphCompiler(definition, ActionAdapterRegistry({("tool", "branch"): Adapter()})).compile()
    result = await graph.ainvoke({"inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:parallel-next"}})

    assert seen == ["left", "right", "next"]
    assert set(result["outputs"]) == {"left", "right", "next"}


@pytest.mark.asyncio
async def test_compiler_emits_action_lifecycle_events_with_idempotency_key() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: lifecycle
inputs: {}
state: {}
entrypoint: task
nodes:
  - id: task
    type: action
    action: {kind: tool, name: echo}
edges: []
"""
    )
    events: list[tuple[str, dict]] = []

    class Adapter:
        async def run(self, context, params):
            return {"ok": True}

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "echo"): Adapter()}),
        emit_event=emit,
    ).compile()
    await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:lifecycle"}})

    assert [event_type for event_type, _ in events] == ["node_started", "node_completed"]
    assert events[1][1]["idempotency_key"] == "wf:run-1:node:task"
    assert events[0][1]["started_at"]
    assert events[1][1]["finished_at"]


@pytest.mark.asyncio
async def test_compiler_emits_edge_selected_for_route_branch() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: routing
inputs: {}
state: {flag: {type: boolean}}
entrypoint: route
nodes:
  - id: route
    type: route
    expression: "$.state.flag"
  - id: "yes"
    type: action
    action: {kind: tool, name: echo}
  - id: "no"
    type: action
    action: {kind: tool, name: echo}
edges: [{from: route, to: "yes"}, {from: route, to: "no"}]
"""
    )
    events: list[tuple[str, dict]] = []

    class Adapter:
        async def run(self, context, params):
            return "ok"

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "echo"): Adapter()}),
        emit_event=emit,
    ).compile()
    result = await graph.ainvoke(
        {"run_id": "run-1", "inputs": {}, "state": {"flag": True}, "outputs": {}},
        config={"configurable": {"thread_id": "wf:routing"}},
    )

    assert result["outputs"]["yes"] == "ok"
    selected = [event for event in events if event[0] == "edge_selected"]
    assert selected and selected[0][1] == {"node_id": "route", "from": "route", "to": "yes"}


@pytest.mark.asyncio
async def test_compiler_persists_platform_token_and_progress_events() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: streaming
inputs: {}
state: {}
entrypoint: task
nodes:
  - id: task
    type: action
    action: {kind: agent, name: stream}
edges: []
"""
    )
    events: list[tuple[str, dict]] = []

    class Adapter:
        async def run(self, context, params):
            raise AssertionError("streaming adapters must use astream")

        async def astream(self, context, params):
            yield {"type": "token", "text": "hello"}
            yield {"type": "progress", "message": "working"}
            yield {"type": "result", "value": {"ok": True}}

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("agent", "stream"): Adapter()}),
        emit_event=emit,
    ).compile()
    result = await graph.ainvoke(
        {"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}},
        config={"configurable": {"thread_id": "wf:streaming"}},
    )

    assert [event_type for event_type, _ in events] == [
        "node_started",
        "action_token",
        "action_progress",
        "node_completed",
    ]
    assert events[1][1]["text"] == "hello"
    assert result["outputs"]["task"] == {"ok": True}


@pytest.mark.asyncio
async def test_compiler_stops_at_node_boundary_when_cancel_requested() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: cancel
inputs: {}
state: {}
entrypoint: first
nodes:
  - id: first
    type: action
    action: {kind: tool, name: echo}
  - id: second
    type: action
    action: {kind: tool, name: echo}
edges: [{from: first, to: second}]
"""
    )
    calls: list[str] = []

    class Adapter:
        async def run(self, context, params):
            calls.append(context.node_id)
            return context.node_id

    async def is_cancelled() -> bool:
        return bool(calls)

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "echo"): Adapter()}),
        is_cancelled=is_cancelled,
    ).compile()

    with pytest.raises(WorkflowCancelled, match="cancelled"):
        await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:cancel"}})
    assert calls == ["first"]


@pytest.mark.asyncio
async def test_compiler_does_not_retry_mid_node_cancel() -> None:
    """A cancel observed while a node streams must short-circuit the node's
    retry policy: no backoff retries, no node_failed event (report 02-M2)."""
    definition = parse_workflow_v2(
        """
schema_version: 2
name: cancel-retry
inputs: {}
state: {}
entrypoint: task
nodes:
  - id: task
    type: action
    retry: {max_attempts: 3, backoff_seconds: 0}
    action: {kind: agent, name: stream}
edges: []
"""
    )
    events: list[tuple[str, dict]] = []
    streams = 0

    class Adapter:
        async def astream(self, context, params):
            nonlocal streams
            streams += 1
            yield {"type": "token", "text": "hello"}

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    async def is_cancelled() -> bool:
        # The cancel request arrives only once the node is already streaming,
        # so the pre-node gate passes and the mid-node check must fire.
        return streams > 0

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("agent", "stream"): Adapter()}),
        emit_event=emit,
        is_cancelled=is_cancelled,
    ).compile()

    with pytest.raises(WorkflowCancelled, match="cancelled"):
        await graph.ainvoke(
            {"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}},
            config={"configurable": {"thread_id": "wf:cancel-retry"}},
        )
    assert streams == 1, "mid-node cancel was retried by the node retry policy"
    assert [event_type for event_type, _ in events] == ["node_started"], "cancel emitted a node_failed event"


@pytest.mark.asyncio
async def test_compiler_fails_node_on_self_referencing_template_input() -> None:
    """A user input shaped like the template referencing it must fail the node
    with the structured render error instead of hanging the event loop."""
    definition = parse_workflow_v2(
        """
schema_version: 2
name: selfref
inputs:
  topic: {type: string, default: ""}
state: {}
entrypoint: render
nodes:
  - id: render
    type: action
    action: {kind: tool, name: echo, params: {prompt: "topic: {{inputs.topic}}"}}
edges: []
"""
    )
    events: list[tuple[str, dict]] = []

    class Adapter:
        async def run(self, context, params):
            return {"ok": True}

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    from app.agentplatform.workflows.v2.errors import WorkflowTemplateRenderError

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "echo"): Adapter()}),
        emit_event=emit,
    ).compile()

    with pytest.raises(WorkflowTemplateRenderError):
        await graph.ainvoke({"run_id": "run-1", "inputs": {"topic": "{{inputs.topic}}"}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:selfref"}})

    failure = [payload for event_type, payload in events if event_type == "node_failed"]
    assert len(failure) == 1
    assert failure[0]["code"] == "template_render_failed"
    assert failure[0]["node_id"] == "render"


@pytest.mark.asyncio
async def test_compiler_fails_node_when_action_exceeds_configured_timeout() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: timeout
inputs: {}
state: {}
entrypoint: wait
nodes:
  - id: wait
    type: action
    action: {kind: tool, name: slow}
edges: []
"""
    )

    class Adapter:
        async def run(self, context, params):
            await asyncio.sleep(1)

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "slow"): Adapter()}),
        node_timeout_seconds=0.01,
    ).compile()

    with pytest.raises(WorkflowNodeTimeout, match="workflow_node_timeout"):
        await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:timeout"}})


@pytest.mark.asyncio
async def test_compiler_stops_a_declared_back_edge_at_its_iteration_limit() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: bounded-loop
inputs: {}
state: {}
entrypoint: first
nodes:
  - id: first
    type: action
    action: {kind: tool, name: record}
  - id: second
    type: action
    action: {kind: tool, name: record}
edges:
  - {from: first, to: second, max_iterations: 10}
  - {from: second, to: first, max_iterations: 1}
"""
    )
    calls: list[str] = []
    events: list[tuple[str, dict]] = []

    class Adapter:
        async def run(self, context, params):
            calls.append(context.node_id)
            return context.node_id

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    from app.agentplatform.workflows.v2.compiler import WorkflowIterationLimit

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "record"): Adapter()}),
        emit_event=emit,
    ).compile()

    with pytest.raises(WorkflowIterationLimit, match="workflow_iteration_limit_exceeded"):
        await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:bounded-loop"}})

    assert calls == ["first", "second", "first", "second"]
    assert events[-1] == (
        "node_failed",
        {"node_id": "second", "code": "iteration_limit", "summary": "节点「second」循环次数达到上限", "error": "workflow_iteration_limit_exceeded"},
    )


@pytest.mark.asyncio
async def test_compiler_interrupts_and_resumes_from_checkpoint_without_repeating_prior_action() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: approval
inputs: {}
state: {}
entrypoint: prepare
nodes:
  - id: prepare
    type: action
    action: {kind: tool, name: prepare}
  - id: review
    type: interrupt
    roles: [admin]
  - id: finish
    type: action
    action: {kind: tool, name: finish}
edges:
  - {from: prepare, to: review}
  - {from: review, to: finish}
"""
    )
    calls: list[str] = []

    class Adapter:
        async def run(self, context, params):
            calls.append(context.node_id)
            return context.node_id

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "prepare"): Adapter(), ("tool", "finish"): Adapter()}),
    ).compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "wf:approval"}}
    paused = await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config=config)

    assert paused["__interrupt__"]
    assert calls == ["prepare"]

    completed = await graph.ainvoke(Command(resume={"approved": True}), config=config)

    assert completed["outputs"]["finish"] == "finish"
    assert calls == ["prepare", "finish"]


@pytest.mark.asyncio
async def test_compiler_emits_lifecycle_events_for_fork_and_join_control_nodes() -> None:
    """Control nodes must surface start+completed so the run visualizer can color them."""
    definition = parse_workflow_v2(
        """
schema_version: 2
name: parallel-events
inputs: {}
state: {}
entrypoint: fork
nodes:
  - id: fork
    type: fork
    branches: [left, right]
    join: join
  - id: left
    type: action
    action: {kind: tool, name: branch}
  - id: right
    type: action
    action: {kind: tool, name: branch}
  - id: join
    type: join
    fork: fork
edges:
  - {from: fork, to: left}
  - {from: fork, to: right}
  - {from: left, to: join}
  - {from: right, to: join}
"""
    )
    events: list[tuple[str, dict]] = []

    class Adapter:
        async def run(self, context, params):
            return context.node_id

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "branch"): Adapter()}),
        emit_event=emit,
    ).compile()
    await graph.ainvoke({"run_id": "run-parallel-events", "inputs": {}, "state": {}, "outputs": {}}, config={"configurable": {"thread_id": "wf:parallel-events"}})

    control = [event for event in events if event[1].get("node_id") in {"fork", "join"}]
    assert [(event_type, event.get("node_id")) for event_type, event in control] == [
        ("node_started", "fork"),
        ("node_completed", "fork"),
        ("node_started", "join"),
        ("node_completed", "join"),
    ]


@pytest.mark.asyncio
async def test_resuming_before_a_fork_does_not_reemit_run_id_from_control_nodes() -> None:
    """A resumed intake followed by a fork must merge immutable state safely."""
    definition = parse_workflow_v2(
        """
schema_version: 2
name: resumed-parallel
inputs: {}
state: {}
entrypoint: gate
nodes:
  - id: gate
    type: interrupt
    roles: [operator]
  - id: fork
    type: fork
    branches: [left, right]
    join: join
  - id: left
    type: action
    action: {kind: tool, name: branch}
  - id: right
    type: action
    action: {kind: tool, name: branch}
  - id: join
    type: join
    fork: fork
edges:
  - {from: gate, to: fork}
  - {from: fork, to: left}
  - {from: fork, to: right}
  - {from: left, to: join}
  - {from: right, to: join}
"""
    )

    class Adapter:
        async def run(self, context, params):
            return context.node_id

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "branch"): Adapter()}),
    ).compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "wf:resumed-parallel"}}
    paused = await graph.ainvoke(
        {"run_id": "run-resumed-parallel", "inputs": {}, "state": {}, "outputs": {}},
        config=config,
    )
    assert paused["__interrupt__"]

    completed = await graph.ainvoke(
        Command(
            update={"run_id": "run-resumed-parallel", "inputs": {}, "model_name": None},
            resume={"approved": True},
        ),
        config=config,
    )
    assert set(completed["outputs"]) == {"left", "right"}


@pytest.mark.asyncio
async def test_compiler_emits_lifecycle_events_for_route_control_node() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: route-events
inputs: {}
state: {flag: {type: boolean}}
entrypoint: route
nodes:
  - id: route
    type: route
    expression: "$.state.flag"
  - id: "yes"
    type: action
    action: {kind: tool, name: echo}
  - id: "no"
    type: action
    action: {kind: tool, name: echo}
edges: [{from: route, to: "yes"}, {from: route, to: "no"}]
"""
    )
    events: list[tuple[str, dict]] = []

    class Adapter:
        async def run(self, context, params):
            return "ok"

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "echo"): Adapter()}),
        emit_event=emit,
    ).compile()
    await graph.ainvoke(
        {"run_id": "run-1", "inputs": {}, "state": {"flag": True}, "outputs": {}},
        config={"configurable": {"thread_id": "wf:route-events"}},
    )

    route = [event for event in events if event[1].get("node_id") == "route"]
    assert [(event_type, event.get("node_id")) for event_type, event in route].count(("node_started", "route")) == 1
    assert [(event_type, event.get("node_id")) for event_type, event in route].count(("node_completed", "route")) == 1


@pytest.mark.asyncio
async def test_compiler_emits_node_completed_for_interrupt_node_on_resume() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: approval-events
inputs: {}
state: {}
entrypoint: prepare
nodes:
  - id: prepare
    type: action
    action: {kind: tool, name: prepare}
  - id: review
    type: interrupt
    roles: [admin]
  - id: finish
    type: action
    action: {kind: tool, name: finish}
edges:
  - {from: prepare, to: review}
  - {from: review, to: finish}
"""
    )
    events: list[tuple[str, dict]] = []

    class Adapter:
        async def run(self, context, params):
            return context.node_id

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "prepare"): Adapter(), ("tool", "finish"): Adapter()}),
        emit_event=emit,
    ).compile(checkpointer=MemorySaver())
    config = {"configurable": {"thread_id": "wf:approval-events"}}
    await graph.ainvoke({"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}}, config=config)

    review_started = [event for event in events if event[1].get("node_id") == "review"]
    assert [(event_type, event.get("node_id")) for event_type, event in review_started] == [("node_started", "review")]

    await graph.ainvoke(Command(resume={"approved": True}), config=config)

    review = [event for event in events if event[1].get("node_id") == "review"]
    assert [(event_type, event.get("node_id")) for event_type, event in review] == [
        ("node_started", "review"),
        ("node_started", "review"),
        ("node_completed", "review"),
    ]


@pytest.mark.asyncio
async def test_compiler_propagates_model_name_into_context_and_events() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: modelled
inputs: {}
state: {}
entrypoint: hello
nodes:
  - id: hello
    type: action
    action:
      kind: tool
      name: echo
edges: []
"""
    )
    contexts: list = []
    events: list[tuple[str, dict]] = []

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    class Adapter:
        async def run(self, context, params):
            contexts.append(context)
            return {"ok": True}

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "echo"): Adapter()}),
        emit_event=emit,
    ).compile()

    await graph.ainvoke(
        {"run_id": "run-1", "model_name": "gpt-test", "inputs": {}, "state": {}, "outputs": {}},
        config={"configurable": {"thread_id": "wf:model-name"}},
    )

    assert [context.model_name for context in contexts] == ["gpt-test"]
    started = [payload for event_type, payload in events if event_type == "node_started"]
    assert started and all(payload.get("model_name") == "gpt-test" for payload in started)


@pytest.mark.asyncio
async def test_compiler_tolerates_missing_model_name() -> None:
    definition = parse_workflow_v2(
        """
schema_version: 2
name: unmodelled
inputs: {}
state: {}
entrypoint: hello
nodes:
  - id: hello
    type: action
    action:
      kind: tool
      name: echo
edges: []
"""
    )
    events: list[tuple[str, dict]] = []

    async def emit(event_type: str, payload: dict) -> None:
        events.append((event_type, payload))

    class Adapter:
        async def run(self, context, params):
            return {"ok": True}

    graph = WorkflowGraphCompiler(
        definition,
        ActionAdapterRegistry({("tool", "echo"): Adapter()}),
        emit_event=emit,
    ).compile()

    result = await graph.ainvoke(
        {"run_id": "run-1", "inputs": {}, "state": {}, "outputs": {}},
        config={"configurable": {"thread_id": "wf:no-model"}},
    )
    assert result["outputs"]["hello"] == {"ok": True}
    started = [payload for event_type, payload in events if event_type == "node_started"]
    assert started and all(payload.get("model_name") is None for payload in started)
