from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
import yaml
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agentplatform.resources.canonical_sandbox import canonical_run_key, canonical_sandbox_scope
from app.agentplatform.resources.runtime import _json_hash
from app.agentplatform.resources.service import ResourceAction, ResourceActor
from app.agentplatform.workflows.v2.adapters import ActionAdapterRegistry, _ToolAdapter
from app.agentplatform.workflows.v2.errors import WorkflowInvalidRootsError
from app.agentplatform.workflows.v2.file_roots import make_host_resolver
from app.agentplatform.workflows.v2.store import WorkflowV2Store
from app.agentplatform.workflows.v2.worker import WorkflowWorker
from app.workflow_worker import execute as execute_task
from deerflow.config.database_config import DatabaseConfig
from deerflow.config.paths import Paths
from deerflow.persistence.base import Base

REPO_ROOT = Path(__file__).resolve().parents[4]
WORKFLOW_PATH = REPO_ROOT / "resources" / "workflows" / "fault-zeroing.yaml"


@pytest_asyncio.fixture
async def durable_store(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'workflow.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    try:
        yield WorkflowV2Store(async_sessionmaker(engine, expire_on_commit=False))
    finally:
        await engine.dispose()


async def _make_canonical_run(
    store: WorkflowV2Store,
    run_id: str,
    definition: dict,
    inputs: dict,
    *,
    name: str = "fault-zeroing",
    owner: str = "user-1",
) -> None:
    """Freeze a canonical workflow run whose dependency closure is a single workflow root."""
    from uuid import uuid4

    from app.agentplatform.resource_models import Resource, ResourceVersion

    workflow_id = str(uuid4())
    async with store.session_factory() as session:
        session.add(
            Resource(
                id=workflow_id,
                type="workflow",
                slug=name,
                display_name=name,
                owner_id=owner,
                visibility="public",
                scope_department_id=None,
                lifecycle_status="active",
                latest_version=1,
                draft_revision=0,
                storage_kind="database",
                storage_key=f"workflows/{workflow_id}",
                system_owned=False,
                authz_revision=1,
            )
        )
        session.add(
            ResourceVersion(
                id=f"wv-{run_id}",
                resource_id=workflow_id,
                version=1,
                content_hash=_json_hash(definition),
                storage_key=f"workflows/{workflow_id}/versions/1",
                scan_result={},
                content=definition,
                created_by=owner,
            )
        )
        await session.commit()
    actor = ResourceActor(
        user_id=owner,
        department_id=None,
        role="user",
        permissions=frozenset({ResourceAction.READ, ResourceAction.USE}),
        tool_groups=None,
    )
    await store.create_canonical_run(run_id, workflow_id, inputs, actor)


def _contract_fixtures():
    """Load the shared contract-test fixture builders (valid five artifacts)."""
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location(
        "fz_contract_fixtures_worker",
        REPO_ROOT / "backend" / "tests" / "unit" / "fault_zeroing" / "test_contract.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("fz_contract_fixtures_worker", module)
    spec.loader.exec_module(module)
    return module


class RecordingAgent:
    def __init__(
        self,
        calls: list[str],
        *,
        write_artifacts: bool,
        fail_nodes: set[str] | None = None,
        confirmed_root_causes: bool = True,
        contract_violation: bool = False,
        disclose_missing_code_side: bool = False,
        scan_overall: str = "completed",
        skip_scan_summary: bool = False,
        read_analysis: bool = False,
    ) -> None:
        self.calls = calls
        self.write_artifacts = write_artifacts
        self.fail_nodes = fail_nodes or set()
        self.confirmed_root_causes = confirmed_root_causes
        self.contract_violation = contract_violation
        self.disclose_missing_code_side = disclose_missing_code_side
        self.scan_overall = scan_overall
        self.skip_scan_summary = skip_scan_summary
        self.read_analysis = read_analysis

    def _analysis_overall(self, context, resolver) -> str | None:
        """Read the package's analysis/scanner_status.json through the node's
        declared analysis read root — the evidence_collection consumption chain."""
        read_roots = (context.file_access or {}).get("read", [])
        analysis_roots = [root for root in read_roots if root.rstrip("/").endswith("/analysis")]
        assert analysis_roots, "evidence_collection must declare the package analysis read root"
        host = resolver(analysis_roots[0])
        assert host is not None, f"unresolvable analysis read root {analysis_roots[0]}"
        status = json.loads((Path(host) / "scanner_status.json").read_text(encoding="utf-8"))
        return status.get("overall")

    async def run(self, context, params):
        self.calls.append(context.node_id)
        if context.node_id in self.fail_nodes:
            raise RuntimeError(f"agent failed for node {context.node_id}")
        if self.write_artifacts and context.file_access:
            fixtures = _contract_fixtures()
            resolver = make_host_resolver(
                context.run_id,
                "user-1",
                sandbox_scope=canonical_sandbox_scope(context.run_id, context.run_id),
            )
            analysis_overall = None
            if self.read_analysis and context.node_id == "evidence_collection":
                analysis_overall = self._analysis_overall(context, resolver)
            effective_overall = analysis_overall if analysis_overall is not None else self.scan_overall
            for root in context.file_access.get("write", []):
                host = resolver(root)
                assert host is not None, f"unresolvable write root {root}"
                path = Path(host)
                path.parent.mkdir(parents=True, exist_ok=True)
                if path.name == "fault_tree.json":
                    tree = fixtures.valid_fault_tree()
                    if not self.confirmed_root_causes:
                        tree["root_causes"][0]["status"] = "to_verify"
                    path.write_text(json.dumps(tree, ensure_ascii=False), encoding="utf-8")
                elif path.name == "fault_tree_structure.json":
                    path.write_text(
                        '{"top_event": "top", "intermediate_events": [], "bottom_events": [], "logic": [], "evidence": [], "root_causes": [], "verification_plan": []}',
                        encoding="utf-8",
                    )
                elif path.name == "corrective_actions.json":
                    path.write_text(
                        '{"corrective_actions": [{"id": "CA-01", "name": "fix", "description": "desc", "target_root_cause_id": "RC-01", "completion_criteria": "done"}]}',
                        encoding="utf-8",
                    )
                elif path.name == "scan_summary.json":
                    # The evidence_collection node's outputs-side copy of the
                    # package's analysis/scanner_status.json (ticket 04 gate).
                    if self.skip_scan_summary:
                        continue
                    available = effective_overall != "scanners_unavailable"
                    summary = {
                        "package_id": "pkg-t4",
                        "overall": effective_overall,
                        "scanners": [
                            {
                                "name": "cppcheck",
                                "available": available,
                                "version": "2.17.1" if available else None,
                                "exit_code": 0 if available else None,
                                "timed_out": False,
                                "skipped_reason": None if available else "binary not found on PATH",
                            }
                        ],
                    }
                    path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                elif path.name == "zeroing_report.md":
                    if self.contract_violation:
                        path.write_text("# 归零报告\n", encoding="utf-8")
                    elif self.disclose_missing_code_side:
                        report = fixtures.valid_report()
                        report = report.replace(
                            "| 历史或复核记录 | 已覆盖 | 05_review_record.md | 无 |",
                            "| 历史或复核记录 | 已覆盖 | 05_review_record.md | 无 |\n| 代码证据包 | 未提供 | — | 代码证据包未提供，代码侧结论保持 pending_verification |",
                        )
                        report = report.replace(
                            "暂无缺失资料风险；BE-02 仍待验证。",
                            "暂无其他缺失资料风险；代码证据包未提供，代码侧结论保持 pending_verification；BE-02 仍待验证。",
                        )
                        path.write_text(report, encoding="utf-8")
                    else:
                        report = fixtures.valid_report()
                        if effective_overall == "scanners_unavailable":
                            report = report.replace(
                                "暂无缺失资料风险；BE-02 仍待验证。",
                                "静态扫描器不可用，本次无机器扫描告警；BE-02 仍待验证。",
                            )
                        path.write_text(report, encoding="utf-8")
                elif path.name == "fault_tree.svg":
                    path.write_text("<svg><rect/><text>fault tree</text></svg>", encoding="utf-8")
                elif path.name == "analysis_process.svg":
                    path.write_text(
                        "<svg><text>证据提取 故障树构建 底事件评估 根因归因 纠正措施 文档生产</text></svg>",
                        encoding="utf-8",
                    )
                elif path.name == "bottom_event_assessment.md":
                    path.write_text(
                        "| 底事件 | 证据 | 概率判断 | 置信度 | 验证状态 |\n| --- | --- | --- | --- | --- |\n| BE-01 | EV-01 | high | high | confirmed |\n",
                        encoding="utf-8",
                    )
                else:
                    path.write_text("{}", encoding="utf-8")
        return {"node_id": context.node_id}


def _make_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    config = SimpleNamespace(
        checkpointer=SimpleNamespace(type="sqlite", connection_string=str(tmp_path / "checkpoints.db")),
        database=DatabaseConfig(backend="memory"),
    )
    # Item 71 (PATCH-004 retirement): the worker reads the durable-workflow
    # limits through the AgentPlatform enterprise config loader; patch the
    # seam so the test keeps driving the historic limit values.
    monkeypatch.setattr(
        "app.workflow_worker.run_session.get_workflow_runtime_config",
        lambda: SimpleNamespace(
            max_events_per_run=1000,
            node_timeout_seconds=30,
            max_parallel_actions=3,
        ),
    )
    return config


async def _run_worker_once(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    agent: RecordingAgent,
    *,
    run_id: str,
    monkeypatch: pytest.MonkeyPatch,
    pinned_kernel_snapshot: dict | None = None,
    slug: str = "fault-zeroing",
    extra_inputs: dict | None = None,
) -> SimpleNamespace:
    # deerflow's skills host path defaults to the upstream `skills/` tree; the
    # enterprise skill bundle (fault-zeroing templates) lives in resources/skills.
    monkeypatch.setattr(
        "app.agentplatform.workflows.v2.file_roots._get_skills_host_path",
        lambda: str(REPO_ROOT / "resources" / "skills"),
    )
    monkeypatch.setenv("IDEER_HOST_BASE_DIR", str(tmp_path / "base"))
    frozen_skill = tmp_path / "base" / "resources" / "run-skill-views" / canonical_run_key(run_id) / "fault-zeroing"
    shutil.copytree(REPO_ROOT / "resources" / "skills" / "fault-zeroing", frozen_skill)
    definition = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    await _make_canonical_run(
        durable_store,
        run_id,
        definition,
        {
            "upload_dir": "/mnt/user-data/uploads",
            "problem_description": "top event",
            "output_base_dir": "/mnt/user-data/outputs",
            **(extra_inputs or {}),
        },
        name=slug,
    )
    if pinned_kernel_snapshot:
        # Simulate the kernel's canonical creation pins (evidence intake
        # record, contract version, entry label) the way start_run writes
        # them onto the run row before the worker claims the task.
        async with durable_store.session_factory() as session:
            from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow

            run = await session.get(WorkflowV2RunRow, run_id)
            run.snapshot = {**(run.snapshot or {}), **pinned_kernel_snapshot}
            await session.commit()
    registry = ActionAdapterRegistry({("agent", "fault-zeroing"): agent})
    config = _make_config(tmp_path, monkeypatch)

    async def execute(task) -> None:
        await execute_task(
            task,
            store=durable_store,
            config=config,
            adapters=registry,
        )

    assert await WorkflowWorker(durable_store, execute, worker_id="worker-integration").run_once() is True
    return config


@pytest.mark.asyncio
async def test_production_worker_task_path_persists_all_fault_zeroing_events(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    monkeypatch.setattr(
        "app.agentplatform.workflows.v2.file_roots._get_skills_host_path",
        lambda: str(REPO_ROOT / "resources" / "skills"),
    )
    calls: list[str] = []
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=True),
        run_id="run-worker-real-path",
        monkeypatch=monkeypatch,
    )

    run = await durable_store.get_run("run-worker-real-path")
    assert run is not None and run.status == "completed"
    assert len(calls) == 9
    assert set(calls[:2]) == {"evidence_collection", "deductive_tree"}
    assert set(run.snapshot["outputs"]) == set(calls)
    events = await durable_store.list_events(run.run_id)
    assert events[0].event_type == "run_started"
    assert events[-1].event_type == "run_completed"
    assert [event.event_type for event in events].count("node_completed") == 11
    assert (tmp_path / "checkpoints.db").is_file()


@pytest.mark.asyncio
async def test_host_path_inputs_fail_the_run_instead_of_completing(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Host paths are rejected when the canonical run is created — a run can
    never reach the worker with invalid file_access roots."""
    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    definition = yaml.safe_load(WORKFLOW_PATH.read_text(encoding="utf-8"))
    with pytest.raises(WorkflowInvalidRootsError) as exc_info:
        await _make_canonical_run(
            durable_store,
            "run-worker-host-paths",
            definition,
            {
                "upload_dir": str(tmp_path / "uploads"),
                "problem_description": "top event",
                "output_base_dir": str(tmp_path / "outputs"),
            },
        )

    assert exc_info.value.code == "invalid_file_roots"
    assert exc_info.value.violations and all({"node_id", "access", "path"} <= set(v) for v in exc_info.value.violations)

    run = await durable_store.get_run("run-worker-host-paths")
    assert run is None


@pytest.mark.asyncio
async def test_missing_artifacts_pause_the_run_for_manual_resume(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """The bundled workflow opts into ``on_missing_artifact: pause`` — a node
    whose declared write roots produced no usable data must park the run as
    ``paused`` with an ``artifacts_missing`` interrupt instead of failing it,
    so an operator can fix the files and resume from the checkpoint."""
    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    calls: list[str] = []
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=False),
        run_id="run-worker-missing-artifacts",
        monkeypatch=monkeypatch,
    )

    run = await durable_store.get_run("run-worker-missing-artifacts")
    assert run is not None and run.status == "paused"
    events = await durable_store.list_events(run.run_id)
    assert not any(event.event_type == "node_failed" for event in events)

    interrupts = run.snapshot.get("interrupt", [])
    assert interrupts and interrupts[0]["type"] == "artifacts_missing"
    # both fork branches race without artifacts; whichever pauses first wins
    assert interrupts[0]["node_id"] in {"evidence_collection", "deductive_tree"}
    assert interrupts[0]["missing"]


@pytest.mark.asyncio
async def test_resume_entry_replays_a_paused_fork_one_interrupt_per_command(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """The resume entry owns the fork-interrupt recovery protocol.

    A fork whose branches all pause on ``artifacts_missing`` leaves several
    pending langgraph interrupts that only accept an id-keyed resume map. The
    entry keys one plain operator payload onto the first pending interrupt per
    invocation, so repeated operator commands drive each branch in turn until
    the run completes — no caller ever learns a langgraph interrupt id.
    """
    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    calls: list[str] = []
    config = await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=False),
        run_id="run-worker-resume-fork",
        monkeypatch=monkeypatch,
    )
    paused = await durable_store.get_run("run-worker-resume-fork")
    assert paused is not None and paused.status == "paused"

    # Operator resume rounds carry plain payloads only; on each resumed re-run
    # the agent now produces the contract-legal artifacts so the branch can
    # actually advance past its artifacts_missing gate.
    registry = ActionAdapterRegistry({("agent", "fault-zeroing"): RecordingAgent(calls, write_artifacts=True)})

    async def execute(task) -> None:
        await execute_task(task, store=durable_store, config=config, adapters=registry)

    worker = WorkflowWorker(durable_store, execute, worker_id="worker-resume-fork")
    for round_index in range(4):
        await durable_store.submit_command(
            f"resume-fork-{round_index}",
            "run-worker-resume-fork",
            "resume",
            {"artifacts_confirmed": True},
            "user-1",
        )
        if not await worker.run_once():
            break
        run = await durable_store.get_run("run-worker-resume-fork")
        assert run is not None
        if run.status != "paused":
            break

    completed = await durable_store.get_run("run-worker-resume-fork")
    assert completed is not None and completed.status == "completed", completed.error
    events = await durable_store.list_events(completed.run_id)
    assert events[0].event_type == "run_started"
    assert any(event.event_type == "resumed" for event in events)
    assert events[-1].event_type == "run_completed"


@pytest.mark.asyncio
async def test_precondition_skip_skips_corrective_actions_and_still_generates_outputs(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """The real workflow's corrective_actions gate must skip when no root cause
    is confirmed (fault_tree.json `root_causes[*].status` has no `confirmed`),
    and generate_outputs must still complete the run with all 4 files."""
    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    calls: list[str] = []
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=True, confirmed_root_causes=False),
        run_id="run-worker-precondition-skip",
        monkeypatch=monkeypatch,
    )

    run = await durable_store.get_run("run-worker-precondition-skip")
    assert run is not None and run.status == "completed"
    events = await durable_store.list_events(run.run_id)

    skipped = [event for event in events if event.event_type == "node_skipped"]
    assert len(skipped) == 1
    assert skipped[0].payload["node_id"] == "corrective_actions"
    assert any("precondition" in (reason or "") for reason in skipped[0].payload.get("reasons", []))

    assert "corrective_actions" not in calls
    assert "generate_outputs" in calls
    assert [event.event_type for event in events].count("node_completed") == 10


@pytest.mark.asyncio
async def test_fork_branch_failure_fails_run_and_persists_node_failure(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """A failing fork branch must fail the run (default missing-artifact/failure
    semantics), persist the node_failed event, and never mark the join completed."""
    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    calls: list[str] = []
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=True, fail_nodes={"evidence_collection"}),
        run_id="run-worker-fork-branch-failure",
        monkeypatch=monkeypatch,
    )

    run = await durable_store.get_run("run-worker-fork-branch-failure")
    assert run is not None and run.status == "failed"
    events = await durable_store.list_events(run.run_id)

    failed = [event for event in events if event.event_type == "node_failed"]
    assert any(event.payload.get("node_id") == "evidence_collection" for event in failed)
    completed_nodes = {event.payload.get("node_id") for event in events if event.event_type == "node_completed"}
    assert "join_review" not in completed_nodes
    assert events[-1].event_type == "run_failed"
    assert "evidence_collection" in calls


@pytest.mark.asyncio
async def test_control_node_lifecycle_events_reach_the_event_stream(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """fork_start and join_review must emit node_started/node_completed so the
    run graph shows real status for control nodes (fix/workflow-node-status)."""
    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    calls: list[str] = []
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=True),
        run_id="run-worker-control-node-events",
        monkeypatch=monkeypatch,
    )

    run = await durable_store.get_run("run-worker-control-node-events")
    assert run is not None and run.status == "completed"
    events = await durable_store.list_events(run.run_id)

    def node_events(event_type: str, node_id: str):
        return [event for event in events if event.event_type == event_type and event.payload.get("node_id") == node_id]

    for node_id in ("fork_start", "join_review"):
        started = node_events("node_started", node_id)
        completed = node_events("node_completed", node_id)
        assert len(started) == 1, f"{node_id} must emit exactly one node_started"
        assert len(completed) == 1, f"{node_id} must emit exactly one node_completed"
        assert started[0].payload.get("started_at")
        assert completed[0].payload.get("finished_at")

    seqs = {(event.event_type, event.payload.get("node_id")): event.seq for event in events}
    assert seqs[("node_started", "fork_start")] < seqs[("node_started", "evidence_collection")]
    assert seqs[("node_started", "evidence_collection")] < seqs[("node_started", "join_review")]
    assert seqs[("node_started", "join_review")] < seqs[("node_started", "review_and_crosscheck")]


GATED_WORKFLOW = """
schema_version: 2
name: gated
inputs: {}
state: {}
entrypoint: gate_1
nodes:
  - id: gate_1
    type: interrupt
    roles: [super_admin]
  - id: gate_2
    type: interrupt
    roles: [super_admin]
  - id: finish
    type: action
    action: {kind: tool, name: finish}
edges:
  - {from: gate_1, to: gate_2}
  - {from: gate_2, to: finish}
"""


class FinishAgent:
    async def run(self, context, params):
        return {"node_id": context.node_id}


@pytest.mark.asyncio
async def test_empty_payload_resume_advances_past_interrupt_gates(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """A resume command with an empty payload must still advance the run.

    LangGraph treats ``Command(resume={})`` as a resume map with zero entries,
    which would make the interrupt gate re-raise and the run stay paused
    forever. The production worker normalizes the empty payload.
    """
    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    definition = yaml.safe_load(GATED_WORKFLOW)
    await _make_canonical_run(durable_store, "run-gate-resume-empty", definition, {}, name="gated")
    registry = ActionAdapterRegistry({("tool", "finish"): FinishAgent()})
    config = _make_config(tmp_path, monkeypatch)

    async def execute(task) -> None:
        await execute_task(
            task,
            store=durable_store,
            config=config,
            adapters=registry,
        )

    worker = WorkflowWorker(durable_store, execute, worker_id="worker-integration")
    assert await worker.run_once() is True
    paused = await durable_store.get_run("run-gate-resume-empty")
    assert paused is not None and paused.status == "paused"

    await durable_store.submit_command("resume-empty-1", "run-gate-resume-empty", "resume", {}, "user-1")
    assert await worker.run_once() is True
    advanced = await durable_store.get_run("run-gate-resume-empty")
    assert advanced is not None and advanced.status == "paused"

    await durable_store.submit_command("resume-empty-2", "run-gate-resume-empty", "resume", {}, "user-1")
    assert await worker.run_once() is True
    completed = await durable_store.get_run("run-gate-resume-empty")
    assert completed is not None and completed.status == "completed"


@pytest.mark.asyncio
async def test_tool_adapter_injects_sandbox_runtime(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """Workflow `kind: tool` nodes must get a ToolRuntime like agent nodes do.

    Without runtime injection, sandbox tools (write_file/read_file) fail with
    "runtime Field required" because LangGraph only injects the runtime for
    agent nodes. The adapter must mirror the thread-scoped state/context the
    local sandbox derives (thread_id == run_id).
    """
    monkeypatch.setattr("deerflow.config.paths.get_paths", lambda: Paths(str(tmp_path / "base")))

    from deerflow.sandbox.sandbox_provider import reset_sandbox_provider
    from deerflow.sandbox.tools import read_file_tool, write_file_tool

    reset_sandbox_provider()

    WRITE_WORKFLOW = """
schema_version: 2
name: gated-tool
inputs: {}
state:
  note_done:
    type: boolean
    default: false
  content:
    type: string
    default: ""
entrypoint: write
nodes:
  - id: write
    type: action
    action:
      kind: tool
      name: write_file
      params:
        description: verify
        path: /mnt/user-data/workspace/note.txt
        content: hello
    writes:
      - $.state.note_done
  - id: read
    type: action
    action:
      kind: tool
      name: read_file
      params:
        description: verify
        path: /mnt/user-data/workspace/note.txt
        offset: 0
        limit: 100
    writes:
      - $.state.content
edges:
  - {from: write, to: read}
"""
    definition = yaml.safe_load(WRITE_WORKFLOW)
    await _make_canonical_run(durable_store, "run-tool-runtime", definition, {}, name="gated-tool")
    registry = ActionAdapterRegistry(
        {
            ("tool", "write_file"): _ToolAdapter(write_file_tool, user_id="user-1"),
            ("tool", "read_file"): _ToolAdapter(read_file_tool, user_id="user-1"),
        }
    )
    config = _make_config(tmp_path, monkeypatch)

    async def execute(task) -> None:
        await execute_task(
            task,
            store=durable_store,
            config=config,
            adapters=registry,
        )

    worker = WorkflowWorker(durable_store, execute, worker_id="worker-integration")
    assert await worker.run_once() is True
    completed = await durable_store.get_run("run-tool-runtime")
    assert completed is not None and completed.status == "completed"
    assert completed.snapshot["outputs"]["read"] == "hello"
    assert (tmp_path / "base/users/user-1/threads/run-tool-runtime/user-data/workspace/note.txt").exists()


CONTRACT_WORKFLOW_TEMPLATE = """
schema_version: 2
name: contract-gated
inputs: {{}}
state: {{}}
entrypoint: only
nodes:
  - id: only
    type: action
    action: {{kind: tool, name: finish}}
result_contract:
  validator: "{validator}"
edges: []
"""


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("expect_validator_error", "expected_error_code"),
    [
        # Violation path: the bundled gate finds no artifacts on disk.
        (False, "result_contract_failed"),
        # Broken-validator path (fail-closed): the trusted gate raises on a
        # malformed pinned intake record.
        (True, "result_contract_validator_error"),
    ],
)
async def test_declared_result_contract_gate_fails_the_run_before_completion(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
    *,
    expect_validator_error: bool,
    expected_error_code: str,
) -> None:
    """A declared contract gate runs after graph success and before the
    terminal state: violations (or a broken validator, fail-closed) must end
    the run as ``failed`` with the summary on the run record and a structured
    ``run_failed`` event — never silently complete."""
    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    validator = "app.agentplatform.fault_zeroing.entries:evaluate_workflow_contract"
    definition = yaml.safe_load(CONTRACT_WORKFLOW_TEMPLATE.format(validator=validator))
    run_id = "run-gate-contract-gate"
    await _make_canonical_run(durable_store, run_id, definition, {}, name="contract-gated")
    if expect_validator_error:
        from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow

        async with durable_store.session_factory() as session:
            run = await session.get(WorkflowV2RunRow, run_id)
            assert run is not None
            run.snapshot = {**run.snapshot, "evidence_intake": {"bogus": True}}
            await session.commit()
    registry = ActionAdapterRegistry({("tool", "finish"): FinishAgent()})
    config = _make_config(tmp_path, monkeypatch)

    async def execute(task) -> None:
        await execute_task(
            task,
            store=durable_store,
            config=config,
            adapters=registry,
        )

    assert await WorkflowWorker(durable_store, execute, worker_id="worker-integration").run_once() is True

    run = await durable_store.get_run(run_id)
    assert run is not None and run.status == "failed"
    assert "Result Contract" in (run.error or "")
    events = await durable_store.list_events(run.run_id)
    assert events[-1].event_type == "run_failed"
    assert events[-1].payload["code"] == expected_error_code
    if not expect_validator_error:
        assert events[-1].payload["violations"]


@pytest.mark.asyncio
async def test_fault_zeroing_contract_violation_fails_run_and_keeps_artifacts(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """The bundled workflow declares the Result Contract gate: a run whose
    five artifacts do not pass must end ``failed`` with the violation list on
    the run record, while the artifacts stay in place and downloadable."""
    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    calls: list[str] = []
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=True, contract_violation=True),
        run_id="run-gate-contract-violation",
        monkeypatch=monkeypatch,
    )

    run = await durable_store.get_run("run-gate-contract-violation")
    assert run is not None and run.status == "failed"
    assert "Result Contract" in (run.error or "")
    events = await durable_store.list_events(run.run_id)
    assert events[-1].event_type == "run_failed"
    assert events[-1].payload["code"] == "result_contract_failed"
    assert events[-1].payload["violations"]
    assert not any(event.event_type == "run_completed" for event in events)

    resolver = make_host_resolver(
        "run-gate-contract-violation",
        "user-1",
        sandbox_scope=canonical_sandbox_scope("run-gate-contract-violation", "run-gate-contract-violation"),
    )
    outputs_host = Path(resolver("/mnt/user-data/outputs"))
    assert outputs_host is not None
    for name in ("fault_tree.json", "fault_tree.svg", "bottom_event_assessment.md", "analysis_process.svg", "zeroing_report.md"):
        assert (outputs_host / name).is_file(), f"artifact {name} must be preserved"


def _intake_pin(missing: list[str]) -> dict:
    return {
        "evidence_intake": {
            "status": "paused",
            "evidence_mode": "hybrid",
            "missing": missing,
            "reason_code": "intake_confirmation_required",
            "input_snapshot": {},
            "input_snapshot_hash": "hash-1",
        },
        "contract_version": "1.0.0",
        "entry": "workflow",
    }


@pytest.mark.asyncio
async def test_kernel_pinned_intake_record_drives_worker_completion_judgment(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """统一完成判定：worker 契约门经内核评估——快照带 intake 记录时，未披露缺侧
    的 Run 失败并留 kernel_contract_failed 事件；已披露的合法完成留
    kernel_contract_evaluated 事件（pending_verification 语义经内核留痕）。"""

    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))

    # Undisclosed missing code side: the run must fail through the kernel gate.
    calls: list[str] = []
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=True),
        run_id="run-kernel-intake-undisclosed",
        monkeypatch=monkeypatch,
        pinned_kernel_snapshot=_intake_pin(["code_evidence_package"]),
    )
    failed = await durable_store.get_run("run-kernel-intake-undisclosed")
    assert failed is not None and failed.status == "failed"
    events = await durable_store.list_events(failed.run_id)
    kernel_failed = [event for event in events if event.event_type == "kernel_contract_failed"]
    assert len(kernel_failed) == 1
    assert kernel_failed[0].payload["code"] == "contract_failed"
    assert "hybrid_disclosure_missing" in kernel_failed[0].payload["reason_codes"]
    assert events[-1].event_type == "run_failed"

    # Disclosed missing code side: a legitimate completion with the kernel event.
    calls_disclosed: list[str] = []
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls_disclosed, write_artifacts=True, disclose_missing_code_side=True),
        run_id="run-kernel-intake-disclosed",
        monkeypatch=monkeypatch,
        pinned_kernel_snapshot=_intake_pin(["code_evidence_package"]),
        slug="fault-zeroing-disclosed",
    )
    completed = await durable_store.get_run("run-kernel-intake-disclosed")
    assert completed is not None and completed.status == "completed"
    events = await durable_store.list_events(completed.run_id)
    kernel_evaluated = [event for event in events if event.event_type == "kernel_contract_evaluated"]
    assert len(kernel_evaluated) == 1
    assert kernel_evaluated[0].payload["code"] == "contract_passed"
    assert kernel_evaluated[0].payload["contract_version"] == "1.0.0"
    assert kernel_evaluated[0].payload["pending_verification_disclosed"] is True
    assert events[-1].event_type == "run_completed"
    # The pins survive the worker's recovery snapshot merges.
    assert completed.snapshot["evidence_intake"]["missing"] == ["code_evidence_package"]
    assert completed.snapshot["contract_version"] == "1.0.0"
    assert completed.snapshot["entry"] == "workflow"


@pytest.mark.asyncio
async def test_worker_gate_uses_the_contract_version_pinned_on_the_run(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """跨票遗留 P2：完成判定按 Run 快照钉扎的 contract_version 执行。"""

    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    calls: list[str] = []
    pin = _intake_pin([])
    pin["contract_version"] = "9.9.9"
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=True),
        run_id="run-kernel-pinned-version",
        monkeypatch=monkeypatch,
        pinned_kernel_snapshot=pin,
    )

    run = await durable_store.get_run("run-kernel-pinned-version")
    assert run is not None and run.status == "failed"
    events = await durable_store.list_events(run.run_id)
    kernel_failed = [event for event in events if event.event_type == "kernel_contract_failed"]
    assert len(kernel_failed) == 1
    assert kernel_failed[0].payload["contract_version"] == "9.9.9"
    assert any("contract_version_unsupported" in code for code in kernel_failed[0].payload["reason_codes"])
    # The unsupported pin surfaces in the terminal event's violation list
    # (ticket 01 error contract: short summary on run.error, messages on the
    # run_failed payload).
    failed_event = next(event for event in events if event.event_type == "run_failed")
    assert any("9.9.9" in str(violation) for violation in failed_event.payload["violations"])


# ---------------------------------------------------------------------------
# Scanner Status disclosure gate — worker runtime end to end (ticket 04).
# ---------------------------------------------------------------------------


CODE_PACKAGE_INPUTS = {
    "code_package_source": "/mnt/user-data/code-evidence/pkg-t4/source",
    "code_analysis_source": "/mnt/user-data/code-evidence/pkg-t4/analysis",
}


def _seed_code_package_analysis(run_id: str, *, overall: str = "completed") -> None:
    """Materialize the package's analysis/ products on the run's host sandbox.

    Callers must patch ``file_roots.get_paths`` first so the resolver maps the
    virtual package paths onto the run's host base dir.
    """
    resolver = make_host_resolver(
        run_id,
        "user-1",
        sandbox_scope=canonical_sandbox_scope(run_id, run_id),
    )
    analysis_host = Path(resolver(CODE_PACKAGE_INPUTS["code_analysis_source"]))
    analysis_host.mkdir(parents=True, exist_ok=True)
    available = overall != "scanners_unavailable"
    (analysis_host / "scanner_status.json").write_text(
        json.dumps(
            {
                "package_id": "pkg-t4",
                "overall": overall,
                "scanners": [
                    {
                        "name": "cppcheck",
                        "available": available,
                        "version": "2.17.1" if available else None,
                        "exit_code": 0 if available else None,
                        "timed_out": False,
                        "skipped_reason": None if available else "binary not found on PATH",
                    }
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    (analysis_host / "findings.json").write_text("[]", encoding="utf-8")
    source_host = Path(resolver(CODE_PACKAGE_INPUTS["code_package_source"]))
    source_host.mkdir(parents=True, exist_ok=True)
    (source_host / "main.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")


@pytest.mark.asyncio
async def test_evidence_collection_reads_analysis_products_and_run_passes_scanner_gate(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """带 analysis 产物的 Run：evidence_collection 经声明的 analysis 读根读取
    scanner_status.json，把扫描记录复制进 outputs，完成判定通过（kernel
    contract_evaluated 事件 + scan_summary 落盘）。"""

    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    run_id = "run-scanner-gate-pass"
    _seed_code_package_analysis(run_id)

    calls: list[str] = []
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=True, read_analysis=True),
        run_id=run_id,
        monkeypatch=monkeypatch,
        pinned_kernel_snapshot=_intake_pin([]),
        extra_inputs=CODE_PACKAGE_INPUTS,
    )

    run = await durable_store.get_run(run_id)
    assert run is not None and run.status == "completed"
    events = await durable_store.list_events(run_id)
    kernel_evaluated = [event for event in events if event.event_type == "kernel_contract_evaluated"]
    assert len(kernel_evaluated) == 1 and kernel_evaluated[0].payload["code"] == "contract_passed"

    resolver = make_host_resolver(run_id, "user-1", sandbox_scope=canonical_sandbox_scope(run_id, run_id))
    summary_path = Path(resolver("/mnt/user-data/outputs/artifacts/evidence/scan_summary.json"))
    assert summary_path.is_file()
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    assert summary["overall"] == "completed"
    assert summary["scanners"][0]["name"] == "cppcheck"
    assert summary["package_id"] == "pkg-t4"


@pytest.mark.asyncio
async def test_code_side_run_without_scan_record_never_reaches_completion(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """代码侧 Run 缺扫描记录永远到不了 completed：节点层 on_missing_artifact
    先把 Run 停为 paused（artifacts_missing），契约门的 scanner_status_missing
    （单元 + parity 已证）是缺侧记录的第二道防线。"""

    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    run_id = "run-scanner-gate-missing"
    _seed_code_package_analysis(run_id)

    calls: list[str] = []
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=True, skip_scan_summary=True),
        run_id=run_id,
        monkeypatch=monkeypatch,
        pinned_kernel_snapshot=_intake_pin([]),
        extra_inputs=CODE_PACKAGE_INPUTS,
    )

    run = await durable_store.get_run(run_id)
    assert run is not None and run.status == "paused"
    events = await durable_store.list_events(run_id)
    assert not any(event.event_type == "run_completed" for event in events)
    assert not any(event.event_type == "kernel_contract_evaluated" for event in events)
    interrupts = run.snapshot.get("interrupt", [])
    assert interrupts and interrupts[0]["type"] == "artifacts_missing"
    assert any("scan_summary.json" in str(missing) for missing in interrupts[0]["missing"])


@pytest.mark.asyncio
async def test_scanners_unavailable_run_requires_report_disclosure_to_complete(
    durable_store: WorkflowV2Store,
    tmp_path: Path,
    monkeypatch,
) -> None:
    """overall=scanners_unavailable：报告遗留风险已披露 → 完成且留痕。"""

    monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots.get_paths", lambda: Paths(str(tmp_path / "base")))
    run_id = "run-scanner-gate-unavailable"
    _seed_code_package_analysis(run_id, overall="scanners_unavailable")

    calls: list[str] = []
    await _run_worker_once(
        durable_store,
        tmp_path,
        RecordingAgent(calls, write_artifacts=True, read_analysis=True, scan_overall="scanners_unavailable"),
        run_id=run_id,
        monkeypatch=monkeypatch,
        pinned_kernel_snapshot=_intake_pin([]),
        extra_inputs=CODE_PACKAGE_INPUTS,
    )

    run = await durable_store.get_run(run_id)
    assert run is not None and run.status == "completed", run.error
    events = await durable_store.list_events(run_id)
    assert any(event.event_type == "kernel_contract_evaluated" for event in events)
