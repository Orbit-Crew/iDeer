"""Durable queue loop for the single workflow worker process."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
from pathlib import Path
from typing import Any

from app.agentplatform.config.enterprise_config import get_workflow_runtime_config
from app.agentplatform.resources.canonical_sandbox import (
    canonical_sandbox_scope,
)
from app.agentplatform.resources.run_skill_views import (
    SWEEP_SCOPE_WORKFLOW,
    load_run_skill_view_gc_settings,
    run_skill_view_gc_loop,
)
from app.agentplatform.workflow_runtime import (
    RunRecordWriter,
    WorkflowV2Store,
    WorkflowWorker,
    make_host_resolver,
    workflow_log_root,
)
from deerflow.config import get_app_config
from deerflow.persistence.engine import (
    close_engine,
    get_session_factory,
    init_engine_from_config,
)
from deerflow.runtime.task_supervisor import BackgroundTaskSupervisor

from .run_session import execute

logger = logging.getLogger(__name__)

_WORKFLOW_CLEANUP_TERMINAL_STATUSES = frozenset({"completed", "cancelled"})
_WORKERS_SOFT_LIMIT = 4096
ALLOW_SHARED_SQLITE_ENV_VAR = "DEER_FLOW_ALLOW_SHARED_SQLITE"
_PRODUCTION_ENV_VALUES = frozenset({"production", "prod"})


def _in_container_or_production() -> bool:
    """Whether this process runs in a container or a declared production env.

    ``make dev`` runs on the host without either marker, so the shared-SQLite
    gate below stays inert there. Docker sets ``/.dockerenv``; Kubernetes
    injects ``KUBERNETES_SERVICE_HOST``; explicit ``*_ENV`` markers cover
    non-container production.
    """
    if Path("/.dockerenv").exists() or os.getenv("KUBERNETES_SERVICE_HOST"):
        return True
    return any(os.getenv(name, "").strip().lower() in _PRODUCTION_ENV_VALUES for name in ("DEER_FLOW_ENV", "ENVIRONMENT", "APP_ENV"))


def enforce_workflow_worker_sqlite_gate(config: Any) -> None:
    """Refuse a shared SQLite file for the workflow worker in containers/prod.

    Gateway and workflow-worker mount the same ``DEER_FLOW_HOME`` in Docker,
    so two containers write one SQLite file under lock contention. Dev on the
    host is exempt; a container/production deployment must use Postgres, or
    explicitly accept the risk with ``DEER_FLOW_ALLOW_SHARED_SQLITE=1``.
    """
    if getattr(getattr(config, "database", None), "backend", None) != "sqlite":
        return
    if not _in_container_or_production():
        logger.warning("workflow-worker: database.backend='sqlite' on a local (non-container) host; single-process dev only")
        return
    if os.getenv(ALLOW_SHARED_SQLITE_ENV_VAR) == "1":
        logger.error("workflow-worker: database.backend='sqlite' in container/production, allowed only by %s=1; prefer Postgres", ALLOW_SHARED_SQLITE_ENV_VAR)
        return
    raise RuntimeError(f"workflow-worker: database.backend='sqlite' in a container/production environment shares one SQLite file with the Gateway. Use database.backend='postgres', or set {ALLOW_SHARED_SQLITE_ENV_VAR}=1 to accept the risk.")


def _spawn_sweep_task(lifecycle: Any, supervisor: BackgroundTaskSupervisor) -> asyncio.Task[Any]:
    """Spawn the run-skill-view TTL sweep under the background supervisor."""

    return supervisor.spawn(
        run_skill_view_gc_loop(
            scope=SWEEP_SCOPE_WORKFLOW,
            lifecycle_provider=lambda: lifecycle,
        ),
        name="workflow-run-skill-view-gc",
    )


def _execute_with_fresh_config(store: WorkflowV2Store) -> Any:
    """Return an ``execute`` adapter that re-reads config on every task.

    Binding a startup ``get_app_config()`` snapshot into the queue callback
    froze ``models: []`` for the process lifetime; resolving it per task
    lets hot-reloaded models take effect without a restart.
    """

    async def execute_with_fresh_config(task: Any) -> None:
        await execute(task, store=store, config=get_app_config())

    return execute_with_fresh_config


def build_run_skill_view_lifecycle(session_factory: Any) -> Any:
    """Build the provider-guarded lifecycle owned by this worker process."""

    from app.agentplatform.resources.run_skill_views import ProviderSandboxBindingGuard, RunSkillViewLifecycle
    from deerflow.config.paths import get_paths

    return RunSkillViewLifecycle(
        base_dir=get_paths().base_dir,
        session_factory=session_factory,
        guard=ProviderSandboxBindingGuard(),
        settings_getter=load_run_skill_view_gc_settings,
    )


async def _cleanup_terminal_workflow_view(lifecycle: Any, run: Any) -> None:
    """Best-effort view cleanup for a completed/cancelled workflow run.

    ``failed`` is intentionally excluded: a failed workflow run may still be
    resumed, so its view stays until the T4 TTL sweeper reclaims it after the
    grace period (with its own DB recheck and lock). ``paused``/``queued``/
    ``running`` are not terminal and keep their views.
    """

    status = getattr(run, "status", None)
    if status not in _WORKFLOW_CLEANUP_TERMINAL_STATUSES:
        return
    run_id = getattr(run, "run_id", None)
    if not isinstance(run_id, str) or not run_id:
        return
    from app.agentplatform.resources.run_skill_views import WORKFLOW_RUN_KIND

    created_by = getattr(run, "created_by", None)
    try:
        await lifecycle.cleanup_terminal_run(
            run_id,
            WORKFLOW_RUN_KIND,
            status,
            user_id=str(created_by) if created_by is not None else None,
            enforce_grace=False,
        )
    except Exception:
        logger.warning("Failed to clean run skill view for workflow run %s (non-fatal)", run_id, exc_info=True)


def build_record_sink(store: WorkflowV2Store, lifecycle: Any) -> Any:
    """Build the store event sink that mirrors run records and reclaims views."""

    writers: dict[str, RunRecordWriter] = {}

    async def record_sink(run: Any, event: Any) -> None:
        writer = writers.get(run.run_id)
        if writer is None:
            if len(writers) >= _WORKERS_SOFT_LIMIT:
                for stale_run_id in list(writers)[: len(writers) - _WORKERS_SOFT_LIMIT + 1]:
                    logger.warning("evicting workflow writer for non-terminal run %s (soft limit %d)", stale_run_id, _WORKERS_SOFT_LIMIT)
                    writers.pop(stale_run_id, None)
            writer = RunRecordWriter(
                make_host_resolver(
                    run.run_id,
                    str(run.created_by),
                    sandbox_scope=canonical_sandbox_scope(run.run_id, run.run_id),
                ),
                workflow_log_root(),
            )
            writers[run.run_id] = writer
        if event is not None:
            await writer.on_event(event)
        if run.status in {"completed", "failed", "cancelled"}:
            try:
                await writer.finalize(store, run)
            finally:
                writers.pop(run.run_id, None)
                if run.status in _WORKFLOW_CLEANUP_TERMINAL_STATUSES:
                    await _cleanup_terminal_workflow_view(lifecycle, run)

    return record_sink


def default_worker_id() -> str:
    """Return a worker lease owner ID unique across containers and processes."""
    return os.getenv("WORKFLOW_WORKER_ID") or f"workflow-worker-{socket.gethostname()}-{os.getpid()}"


async def run_worker() -> None:
    config = get_app_config()
    if config.database.backend == "memory":
        raise RuntimeError("workflow-worker requires a durable database backend")
    enforce_workflow_worker_sqlite_gate(config)
    await init_engine_from_config(config.database)
    sf = get_session_factory()
    if sf is None:
        raise RuntimeError("workflow-worker could not initialize persistence")
    store = WorkflowV2Store(sf)
    lifecycle = build_run_skill_view_lifecycle(sf)
    store.event_sink = build_record_sink(store, lifecycle)

    # ``config`` above is startup-only (database init); per-run execution
    # resolves a fresh snapshot through _execute_with_fresh_config.
    supervisor = BackgroundTaskSupervisor()
    # Periodic TTL fallback for Workflow run views (the workflow-worker process
    # owns the provider guard for workflow sandboxes; the Gateway skips them).
    _spawn_sweep_task(lifecycle, supervisor)
    try:
        runtime = get_workflow_runtime_config()
        # Default to a per-host, per-process id: two workers on one machine or
        # container replicas running as PID 1 must never share the default
        # lease owner, or they race to claim the same task.
        await WorkflowWorker(
            store,
            _execute_with_fresh_config(store),
            default_worker_id(),
            lease_seconds=runtime.lease_seconds,
            heartbeat_seconds=runtime.heartbeat_seconds,
            max_attempts=runtime.max_attempts,
        ).run_forever()
    finally:
        await supervisor.shutdown(timeout=5.0)
        await close_engine()


def main() -> None:
    asyncio.run(run_worker())
