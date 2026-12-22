#!/usr/bin/env python3
"""Run the three checked-in fault-zeroing cases through the production worker path.

Ticket 07: the acceptance harness goes through the shared FaultZeroingKernel
seam — hybrid evidence intake (with explicit single-side confirmation),
contract-gated completion (never "file exists == success"), and the contract
verdict recorded in the acceptance report.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
import time
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from uuid import uuid4

from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend" / "packages" / "harness"))
# The production worker lives in the backend application package, while the
# DeerFlow harness is a separate workspace member.  Add both roots so this
# acceptance script works from the repository root as documented.
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.agentplatform import rbac_models as _rbac_models  # noqa: F401
from app.agentplatform import resource_models as _resource_models  # noqa: F401
from app.agentplatform.config.enterprise_config import get_workflow_runtime_config
from app.agentplatform.workflows.v2.store import WorkflowV2Store
from app.agentplatform.workflows.v2.worker import WorkflowWorker
from app.workflow_worker import execute as execute_task
from deerflow.persistence.base import Base
from deerflow.config import get_app_config
from deerflow.config.checkpointer_config import CheckpointerConfig
from deerflow.config.paths import get_paths
from app.agentplatform.fault_zeroing.contract import CONTRACT_VERSION
from app.agentplatform.fault_zeroing.kernel import (
    COMPLETION_STATUS_COMPLETED,
    FaultZeroingKernel,
)
from app.agentplatform.resources.canonical_sandbox import canonical_sandbox_scope

CASES_ROOT = REPO_ROOT / "docs" / "zero_agent_eval_cases"
EXPECTED_OUTPUTS = (
    "fault_tree.json",
    "fault_tree.svg",
    "bottom_event_assessment.md",
    "analysis_process.svg",
    "zeroing_report.md",
)
ACTION_NODE_COUNT = 9
CONTROL_NODE_IDS = {"fork_start", "join_review"}


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--user-id",
        required=True,
        help="Owner of the installed fault-zeroing custom agent",
    )
    parser.add_argument(
        "--case",
        choices=sorted(path.name for path in CASES_ROOT.glob("case_*")),
        help="Run only the selected evaluation case; defaults to all cases",
    )
    return parser.parse_args()


def _case_dirs(case_name: str | None) -> list[Path]:
    if case_name is not None:
        return [CASES_ROOT / case_name]
    return [path for path in sorted(CASES_ROOT.glob("case_*")) if path.is_dir()]


def _stage_case(case_dir: Path, uploads_dir: Path) -> list[str]:
    uploads_dir.mkdir(parents=True, exist_ok=True)
    staged: list[str] = []
    for source in sorted(case_dir.iterdir()):
        if not source.is_file() or source.name.endswith("_expected_analysis.md"):
            continue
        shutil.copy2(source, uploads_dir / source.name)
        staged.append(source.name)
    return staged


async def _confirm_single_side_intake(
    kernel: FaultZeroingKernel, store: WorkflowV2Store, run_id: str, user_id: str
) -> None:
    """Operator confirmation for the documented single-side (document) cases."""

    run = await store.get_run(run_id)
    if run is None or run.status != "paused":
        return
    interrupt = (run.snapshot or {}).get("interrupt", [{}])[0]
    await kernel.confirm_evidence(
        run_id,
        payload={"input_snapshot_hash": interrupt.get("input_snapshot_hash")},
        confirmed_by=user_id,
    )


async def _run(user_id: str, case_name: str | None = None) -> dict:
    started_at = datetime.now(UTC)
    session_id = started_at.strftime("%Y%m%dT%H%M%SZ")
    acceptance_dir = get_paths().base_dir / "acceptance" / "fault-zeroing" / session_id
    acceptance_dir.mkdir(parents=True, exist_ok=False)
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{acceptance_dir / 'workflow.db'}",
        connect_args={"timeout": 30},
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _configure_sqlite(dbapi_connection, _connection_record) -> None:  # noqa: ANN001
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA busy_timeout=30000")
        finally:
            cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    store = WorkflowV2Store(factory)
    kernel = FaultZeroingKernel(store)

    # The canonical run contract freezes the bundled workflow → agent → skill
    # closure, so seed the manifest into this acceptance catalog first.
    from sqlalchemy import text

    from app.agentplatform.resources.bundled import seed_bundled_resources
    from app.agentplatform.resources.service import ResourceAction, ResourceActor
    from app.agentplatform.resources.storage import ResourceStorage

    await seed_bundled_resources(
        factory,
        ResourceStorage(str(get_paths().base_dir), allow_scanned_executables=True),
        manifest_path=REPO_ROOT / "bundled-resources.json",
        source_root=REPO_ROOT,
        owner_id=user_id,
    )
    async with factory() as session:
        workflow_resource_id = await session.execute(
            text("SELECT id FROM resources WHERE slug = 'fault-zeroing' AND type = 'workflow'")
        )
        workflow_resource_id = workflow_resource_id.scalar_one_or_none()
    if workflow_resource_id is None:
        raise RuntimeError("bundled fault-zeroing workflow resource was not seeded")
    actor = ResourceActor(
        user_id=user_id,
        department_id=None,
        role="super_admin",
        permissions=frozenset({ResourceAction.READ, ResourceAction.USE}),
    )
    config = get_app_config().model_copy(
        update={
            "checkpointer": CheckpointerConfig(
                type="sqlite",
                connection_string=str(acceptance_dir / "checkpoints.db"),
            )
        }
    )
    # The durable workflow admission/lease limits live in the AgentPlatform
    # enterprise config (PATCH-004/023 retirement), not on the harness AppConfig.
    runtime_limits = get_workflow_runtime_config()
    results: list[dict] = []
    definition_version = 1
    try:
        for case_dir in _case_dirs(case_name):
            run_id = f"fz-{case_dir.name.split('_')[1]}-{session_id}-{uuid4().hex[:6]}"
            paths = get_paths()
            # Canonical runs use the scoped sandbox identity as the provider's
            # thread mount. Stage inputs and collect outputs in that same
            # directory so the AIO container sees the files we prepared.
            sandbox_scope = canonical_sandbox_scope(run_id, run_id)
            paths.ensure_thread_dirs(sandbox_scope, user_id=user_id)
            uploads_dir = paths.sandbox_uploads_dir(sandbox_scope, user_id=user_id)
            outputs_dir = paths.sandbox_outputs_dir(sandbox_scope, user_id=user_id)
            staged_files = _stage_case(case_dir, uploads_dir)
            if any(name.endswith("_expected_analysis.md") for name in staged_files):
                raise AssertionError(
                    f"expected analysis leaked into runtime inputs for {case_dir.name}"
                )
            problem_description = (case_dir / "00_problem_statement.md").read_text(
                encoding="utf-8"
            )

            # Unified Run seam: intake decides execute vs pause before any
            # model execution; the eval cases provide document evidence only,
            # so the operator confirms the missing code-evidence side.
            started_result = await kernel.start_run(
                workflow_name="fault-zeroing",
                definition_version=definition_version,
                inputs={
                    "upload_dir": "/mnt/user-data/uploads",
                    "problem_description": problem_description,
                    "output_base_dir": "/mnt/user-data/outputs",
                },
                created_by=user_id,
                run_id=run_id,
                workflow_resource_id=workflow_resource_id,
                actor=actor,
            )
            if started_result.status == "paused":
                await _confirm_single_side_intake(kernel, store, run_id, user_id)
            started = time.monotonic()

            worker = WorkflowWorker(
                store,
                partial(execute_task, store=store, config=config),
                worker_id=f"acceptance-{case_dir.name}",
                lease_seconds=runtime_limits.lease_seconds,
                heartbeat_seconds=runtime_limits.heartbeat_seconds,
                max_attempts=runtime_limits.max_attempts,
            )
            await worker.run_once()
            # The production contract pauses when a branch reports missing
            # artifacts.  Real agents may finish writing those files just
            # after that check, so emulate the operator's explicit resume
            # rather than treating the pause as a terminal failure.  The
            # worker's resume entry owns the fork-interrupt protocol: it keys
            # this plain payload onto one pending interrupt per invocation.
            for _ in range(6):
                pending = await store.get_run(run_id)
                if pending is None or pending.status != "paused":
                    break
                interrupt = (pending.snapshot or {}).get("interrupt", [{}])[0]
                if interrupt.get("type") != "artifacts_missing":
                    break
                await store.submit_command(
                    str(uuid4()),
                    run_id,
                    "resume",
                    {"artifacts_confirmed": True},
                    user_id,
                )
                await worker.run_once()
            duration_seconds = round(time.monotonic() - started, 3)
            run = await store.get_run(run_id)
            events = await store.list_events(run_id)
            completed_nodes = [
                event.payload.get("node_id")
                for event in events
                if event.event_type == "node_completed"
                and event.payload.get("node_id") not in CONTROL_NODE_IDS
            ]
            skipped_nodes = [
                event.payload.get("node_id")
                for event in events
                if event.event_type == "node_skipped"
                and event.payload.get("node_id") not in CONTROL_NODE_IDS
            ]
            terminal_action_nodes = completed_nodes + skipped_nodes
            artifacts = {name: str(outputs_dir / name) for name in EXPECTED_OUTPUTS}
            if run is None or run.status != "completed":
                raise RuntimeError(
                    f"{case_dir.name} failed: {None if run is None else run.error}"
                )
            if (
                len(terminal_action_nodes) != ACTION_NODE_COUNT
                or len(set(terminal_action_nodes)) != ACTION_NODE_COUNT
            ):
                raise AssertionError(
                    f"{case_dir.name} terminal action nodes mismatch: {terminal_action_nodes}"
                )
            for name, raw_path in artifacts.items():
                path = Path(raw_path)
                if not path.is_file() or path.stat().st_size == 0:
                    raise AssertionError(
                        f"{case_dir.name} missing or empty artifact: {name}"
                    )

            # Contract-gated completion: full five artifacts + semantic
            # consistency, never file existence alone.
            completion = await kernel.evaluate_completion(run_id, str(outputs_dir))
            if completion.status != COMPLETION_STATUS_COMPLETED:
                raise AssertionError(
                    f"{case_dir.name} failed the Result Contract: {completion.reason_codes}"
                )

            results.append(
                {
                    "case": case_dir.name,
                    "run_id": run_id,
                    "definition_version": definition_version,
                    "duration_seconds": duration_seconds,
                    "event_count": len(events),
                    "completed_nodes": completed_nodes,
                    "skipped_nodes": skipped_nodes,
                    "terminal_action_nodes": terminal_action_nodes,
                    "staged_inputs": staged_files,
                    "expected_analysis_provided": False,
                    "artifacts": artifacts,
                    "automated_checks": "passed",
                    "contract_verdict": completion.verdict.to_dict(),
                    "pending_verification": completion.pending_verification,
                    "human_check": "pending",
                }
            )
    finally:
        await engine.dispose()

    summary = {
        "started_at": started_at.isoformat(),
        "completed_at": datetime.now(UTC).isoformat(),
        "workflow": "fault-zeroing",
        "definition_version": definition_version,
        "contract_version": CONTRACT_VERSION,
        "validator_run": True,
        "results": results,
    }
    record_path = acceptance_dir / "acceptance.json"
    record_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary["record_path"] = str(record_path)
    return summary


def main() -> int:
    args = _parse_args()
    print(
        json.dumps(
            asyncio.run(_run(args.user_id, args.case)), ensure_ascii=False, indent=2
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
