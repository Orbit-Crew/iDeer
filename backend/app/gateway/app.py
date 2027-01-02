import asyncio
import logging
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

from deerflow_extension_api import (
    EXTENSION_PLUGIN_AUTHZ_RESOLVER_ASYNC_KEY,
    EXTENSION_PLUGIN_AUTHZ_RESOLVER_KEY,
    EXTENSION_PRINCIPAL_RESOLVER_KEY,
    RUN_EVIDENCE_READER_RESOLVER_KEY,
    ExtensionPrincipal,
)
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

import deerflow.extensions as deerflow_extensions
from app.gateway.auth_middleware import AuthMiddleware

# Alias legacy IDEER_* deployment env names before any config resolution.
from app.gateway.compat_env import apply_legacy_env_aliases  # noqa: F401
from app.gateway.config import get_gateway_config
from app.gateway.csrf_middleware import (
    CORS_EXPOSED_HEADERS,
    CSRFMiddleware,
    get_configured_cors_origins,
)
from app.gateway.deps import langgraph_runtime, multi_process_deployment
from app.gateway.error_codes import ApiException
from app.gateway.health import READINESS_CHECKPOINTER_CONFIG_ATTR, READINESS_PROVISIONER_URL_ATTR, readiness_payload
from app.gateway.routers import (
    admin,
    admin_knowledge,
    admin_skill_applications,
    artifacts,
    assistants_compat,
    audit_logs,
    auth,
    automations,
    capabilities,
    channel_connections,
    channels,
    connectors,
    desktop_artifacts,
    devices,
    features,
    feedback,
    github_webhooks,
    im_notification_preferences,
    input_polish,
    integrations,
    knowledge,
    knowledge_tests,
    local_tasks,
    mcp,
    mcp_tasks,
    memory,
    models,
    personal_mcp,
    plugins,
    project_documents,
    project_thread_files,
    projects,
    resources,
    runs,
    scheduled_tasks,
    skill_mutations,
    skills,
    subagent_batches,
    suggestions,
    thread_activity,
    thread_runs,
    threads,
    tools,
    trash,
    updates,
    uploads,
    user_preferences,
    visibility_applications,
)
from app.gateway.trace_middleware import TraceMiddleware
from deerflow.config import app_config as deerflow_app_config
from deerflow.config.app_config import apply_logging_level
from deerflow.extensions.gateway import include_contributed_routers
from deerflow.runtime.task_supervisor import BackgroundTaskSupervisor
from deerflow.sandbox.sandbox_provider import hold_sandbox_shutdown_ownership
from deerflow.tracing.monocle import setup_monocle_tracing_if_enabled
from deerflow.utils.file_io import await_drained

AppConfig = deerflow_app_config.AppConfig
get_app_config = deerflow_app_config.get_app_config

# Default logging; lifespan overrides from config.yaml log_level.
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)

# Grace budget (seconds) lifespan shutdown hooks get for ordinary completion.
# Hooks that own uncancellable executor work may spend additional time draining
# already-started work after cancellation rather than detach it from teardown.
_SHUTDOWN_HOOK_TIMEOUT_SECONDS = 5.0


class AppConfigSnapshotMiddleware:
    """Pin one immutable ``AppConfig`` snapshot per HTTP request.

    Pure ASGI (not ``BaseHTTPMiddleware``): the downstream app runs in the
    same task/context, so the ``ContextVar`` override pushed here is visible
    to every handler/helper that calls ``get_app_config()`` and streaming
    responses are not buffered through a sub-task. Resolving the snapshot
    once, off the event loop, makes repeated downstream reads hit the
    override instead of re-stating / re-hashing ``config.yaml``.

    A load failure does not fail the request here: the request proceeds
    without a snapshot so the existing request-boundary handlers (e.g.
    ``deps.get_config``) stay authoritative and surface their usual 503.
    ``/health`` bypasses loading entirely so a broken config cannot block
    liveness, and non-HTTP scopes (WebSocket / lifespan) pass through.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") == "/health":
            await self.app(scope, receive, send)
            return
        try:
            snapshot = await asyncio.to_thread(get_app_config)
        except Exception:
            logger.warning("AppConfig snapshot load failed; proceeding without a per-request snapshot", exc_info=True)
            await self.app(scope, receive, send)
            return
        deerflow_app_config.push_current_app_config(snapshot)
        try:
            await self.app(scope, receive, send)
        finally:
            deerflow_app_config.pop_current_app_config()


def _extension_principal(request: Request) -> ExtensionPrincipal | None:
    """Project the authenticated Gateway caller into the extension contract.

    ``users_ext`` is the only authorization source: the platform role is read
    from the identity the auth middleware already resolved onto this request
    (``authz.cached_platform_role``). The legacy ``users.system_role`` column
    is never consulted for real callers, so a caller the platform downgraded
    or never profiled cannot be re-elevated by a stale legacy row. PAT
    callers never carry admin capability; internal callers project through
    ``is_internal`` without a platform role; the auth-disabled synthetic
    admin keeps the documented local dev/E2E bypass (same contract as
    ``deps.is_admin_user``).
    """
    state = getattr(request, "state", None)
    user = getattr(state, "user", None)
    if user is None:
        return None

    from app.agentplatform.rbac_models import UserRole
    from app.gateway.auth_disabled import (
        AUTH_SOURCE_AUTH_DISABLED,
        AUTH_SOURCE_INTERNAL,
        AUTH_SOURCE_PAT,
    )
    from app.gateway.authz import cached_platform_role

    # Admin-bearing platform roles. ``admin`` is kept alongside the UserRole
    # value for parity with ``deps.is_admin_user``.
    admin_roles = {"admin", UserRole.SUPER_ADMIN.value}

    source = getattr(state, "auth_source", None)
    is_pat = source == AUTH_SOURCE_PAT

    if source == AUTH_SOURCE_AUTH_DISABLED:
        # Trusted local dev/E2E bypass: the synthetic user has no users_ext
        # profile and its fixed synthetic role preserves the bypass.
        role = UserRole.SUPER_ADMIN.value if getattr(user, "system_role", None) in admin_roles else None
    else:
        role = cached_platform_role(request, str(getattr(user, "id", "")))

    roles = (str(role),) if role else ()
    if is_pat:
        roles = tuple(projected for projected in roles if projected not in admin_roles)
    return ExtensionPrincipal(
        user_id=str(getattr(user, "id", "")),
        is_admin=bool(role in admin_roles and not is_pat),
        is_internal=bool(source == AUTH_SOURCE_INTERNAL),
        roles=roles,
    )


def _configure_extensions(app: FastAPI) -> None:
    """Load configured extensions and mount their contributions after host routes."""
    try:
        config = get_app_config()
    except FileNotFoundError:
        raw_specs = []
    else:
        raw_specs = getattr(config, "plugins", []) or []

    from deerflow.extensions.loader import ExtensionSpec

    specs = [spec if isinstance(spec, ExtensionSpec) else ExtensionSpec.model_validate(spec) for spec in raw_specs]

    try:
        loaded, diagnostics = deerflow_extensions.load_extensions(specs)
    except deerflow_extensions.ExtensionLoadError:
        raise
    except Exception:
        logger.exception("Extension loading failed; continuing without extensions")
        loaded, diagnostics = deerflow_extensions.EMPTY_EXTENSIONS, []

    deerflow_extensions.set_loaded_extensions(loaded)
    live_diagnostics = deerflow_extensions.initialize_runtime_diagnostics(list(diagnostics))
    app.state.extensions = loaded
    app.state.extension_diagnostics = live_diagnostics
    setattr(app.state, EXTENSION_PRINCIPAL_RESOLVER_KEY, _extension_principal)
    deerflow_extensions.record_runtime_diagnostics(include_contributed_routers(app, loaded))


def _installed_plugin_namespace(request: Request, namespace: str) -> bool:
    """True when *namespace* is a plugin installed for this app instance."""
    state = getattr(getattr(request, "app", None), "state", None)
    loaded = getattr(state, "extensions", None)
    for _, plugin in getattr(loaded, "plugins", ()):
        if plugin.namespace == namespace:
            return True
    return False


def _resolve_extension_plugin_management(request: Request, namespace: str, scope: str = "read") -> bool | None:
    """Answer a contributed route's ``plugin_management`` question (sync callers).

    ``None`` means the host cannot answer — an unknown plugin or an anonymous
    caller — and the public helper turns that into a denial. ``True``/``False``
    are decisions: ``True`` when authorization is disabled, so a deployment that
    turns authorization off does not start 403-ing enterprise routes, and
    ``False`` for a policy denial or a configuration that cannot be read (that
    resolution layer is fail-closed).

    Runs in the caller's thread: a FastAPI ``def`` endpoint is executed in the
    thread pool, which is where a synchronous caller legitimately lives. An
    async endpoint must use :func:`_resolve_extension_plugin_management_async`.
    """
    from app.gateway.authz import _PluginAuthorizationUnavailable, resolve_plugin_authorization
    from deerflow.authz.plugin_authz import PluginAuthorizationError, enforce_plugin_management

    if not _installed_plugin_namespace(request, namespace):
        return None
    try:
        provider, principal, app_config = resolve_plugin_authorization(request)
    except _PluginAuthorizationUnavailable as unavailable:
        return not unavailable.fail_closed
    if provider is None:
        return True
    if principal is None:
        return None
    try:
        enforce_plugin_management(
            principal=principal,
            app_config=app_config,
            namespace=namespace,
            write=scope == "write",
            provider=provider,
        )
    except PluginAuthorizationError:
        return False
    return True


async def _resolve_extension_plugin_management_async(request: Request, namespace: str, scope: str = "read") -> bool | None:
    """Async counterpart of :func:`_resolve_extension_plugin_management`."""
    from app.gateway.authz import _PluginAuthorizationUnavailable, aresolve_plugin_authorization
    from deerflow.authz.plugin_authz import PluginAuthorizationError, aenforce_plugin_management

    if not _installed_plugin_namespace(request, namespace):
        return None
    try:
        provider, principal, app_config = await aresolve_plugin_authorization(request)
    except _PluginAuthorizationUnavailable as unavailable:
        return not unavailable.fail_closed
    if provider is None:
        return True
    if principal is None:
        return None
    try:
        await aenforce_plugin_management(
            principal=principal,
            app_config=app_config,
            namespace=namespace,
            write=scope == "write",
            provider=provider,
        )
    except PluginAuthorizationError:
        return False
    return True


async def _ensure_admin_user(app: FastAPI) -> None:
    """Startup hook: handle first boot and migrate orphan threads otherwise.

    After admin creation, migrate orphan threads from the LangGraph
    store (metadata.user_id unset) to the admin account. This is the
    "no-auth → with-auth" upgrade path: users who ran iDeer without
    authentication have existing LangGraph thread data that needs an
    owner assigned.
        First boot (no admin exists):
            - Does NOT create any user accounts automatically.
            - The operator must visit ``/setup`` to create the first admin.

    Subsequent boots (admin already exists):
      - Runs the one-time "no-auth → with-auth" orphan thread migration for
        existing LangGraph thread metadata that has no user_id.

    No SQL persistence migration is needed: the four user_id columns
    (threads_meta, runs, run_events, feedback) only come into existence
    alongside the auth module via create_all, so freshly created tables
    never contain NULL-owner rows.
    """
    from sqlalchemy import select

    from app.agentplatform.rbac_models import UserModel, UserRole
    from deerflow.persistence.engine import get_session_factory

    sf = get_session_factory()
    if sf is None:
        return

    async with sf() as session:
        stmt = (
            select(UserModel)
            .where(
                UserModel.role == UserRole.SUPER_ADMIN,
                UserModel.disabled.is_not(True),
            )
            .limit(1)
        )
        admin_user = (await session.execute(stmt)).scalar_one_or_none()

    if admin_user is None:
        logger.info("=" * 60)
        logger.info("  First boot detected — no active super_admin account exists.")
        logger.info("  Visit /setup to complete admin account creation.")
        logger.info("=" * 60)
        return

    # Admin already exists — run orphan thread migration for any
    # LangGraph thread metadata that pre-dates the auth module.
    admin_id = str(admin_user.id)

    # LangGraph store orphan migration — non-fatal.
    # This covers the "no-auth → with-auth" upgrade path for users
    # whose existing LangGraph thread metadata has no user_id set.
    store = getattr(app.state, "store", None)
    if store is not None:
        try:
            migrated = await _migrate_orphaned_threads(store, admin_id)
            if migrated:
                logger.info("Migrated %d orphan LangGraph thread(s) to admin", migrated)
        except Exception:
            logger.exception("LangGraph thread migration failed (non-fatal)")


async def _iter_store_items(store, namespace, *, page_size: int = 500):
    """Paginated async iterator over a LangGraph store namespace.

    Replaces the old hardcoded ``limit=1000`` call with a cursor-style
    loop so that environments with more than one page of orphans do
    not silently lose data. Terminates when a page is empty OR when a
    short page arrives (indicating the last page).
    """
    offset = 0
    while True:
        batch = await store.asearch(namespace, limit=page_size, offset=offset)
        if not batch:
            return
        for item in batch:
            yield item
        if len(batch) < page_size:
            return
        offset += page_size


async def _migrate_orphaned_threads(store, admin_user_id: str) -> int:
    """Migrate LangGraph store threads with no user_id to the given admin.

    Uses cursor pagination so all orphans are migrated regardless of
    count. Returns the number of rows migrated.
    """
    migrated = 0
    async for item in _iter_store_items(store, ("threads",)):
        metadata = item.value.get("metadata", {})
        if not metadata.get("user_id"):
            metadata["user_id"] = admin_user_id
            item.value["metadata"] = metadata
            await store.aput(("threads",), item.key, item.value)
            migrated += 1
    return migrated


async def _reconcile_workflow_and_agent_metadata() -> None:
    """Startup hook: backfill resource_metadata for workflow/agent definitions lacking one.

    Uses the first active super_admin as the fallback owner. Idempotent —
    existing metadata records are never touched.
    """
    from sqlalchemy import select

    from app.agentplatform.rbac_models import UserModel, UserRole
    from deerflow.persistence.engine import get_session_factory

    sf = get_session_factory()
    if sf is None:
        return

    async with sf() as session:
        stmt = (
            select(UserModel)
            .where(
                UserModel.role == UserRole.SUPER_ADMIN,
                UserModel.disabled.is_not(True),
            )
            .limit(1)
        )
        admin_user = (await session.execute(stmt)).scalar_one_or_none()

    if admin_user is None:
        logger.info("No active super_admin found; skipping resource_metadata reconciliation")
        return

    admin_id = str(admin_user.id)
    await _reconcile_workflow_metadata(sf, admin_id)
    await _reconcile_agent_metadata(sf, admin_id)


async def _seed_bundled_resources() -> None:
    """Provision manifest resources once an active super admin exists."""
    from sqlalchemy import select

    from app.agentplatform.rbac_models import UserModel, UserRole
    from app.agentplatform.resource_runtime import ResourceStorage, seed_bundled_resources
    from deerflow.config.paths import get_paths
    from deerflow.persistence.engine import get_session_factory

    sf = get_session_factory()
    if sf is None:
        return
    async with sf() as session:
        admin = (await session.execute(select(UserModel.id).where(UserModel.role == UserRole.SUPER_ADMIN, UserModel.disabled.is_not(True)).limit(1))).scalar_one_or_none()
    if admin is None:
        logger.info("No active super_admin found; skipping bundled resource seed")
        return
    repo_root = Path(__file__).resolve().parents[3]
    manifest_path = repo_root / "bundled-resources.json"
    if not manifest_path.exists():
        # Container deployments do not ship the seed manifest inside the
        # image; deploy-intranet.sh copies it in and runs the canonical
        # seeder after the stack is healthy. Skipping here keeps first-admin
        # initialization from 500ing on that deployment shape.
        logger.info("bundled-resources.json not present at %s; skipping seed (deployment seeds out-of-band)", repo_root)
        return
    await seed_bundled_resources(
        sf,
        ResourceStorage(get_paths().base_dir, allow_scanned_executables=True),
        manifest_path=manifest_path,
        source_root=repo_root,
        owner_id=str(admin),
        conflict_policy="keep",
    )


async def _resolve_resource_owner(sf, raw_owner: str | None) -> tuple[str | None, str | None]:
    """Resolve a raw owner reference to a valid ``(owner_id, department_id)`` pair.

    Accepts either a ``users_ext.id`` (UUID) or a ``users_ext.username`` (email).
    Returns ``(None, None)`` when the reference is ``system``, empty, or cannot
    be matched to an existing user — callers then fall back to the super_admin.
    """
    from sqlalchemy import or_, select

    from app.agentplatform.rbac_models import UserModel

    if not raw_owner or raw_owner == "system":
        return None, None
    try:
        async with sf() as session:
            row = (await session.execute(select(UserModel).where(or_(UserModel.id == raw_owner, UserModel.username == raw_owner)))).scalar_one_or_none()
    except Exception as e:
        logger.warning("Failed to resolve resource owner '%s': %s", raw_owner, e)
        return None, None
    if row is None:
        return None, None
    department_id = str(row.department_id) if row.department_id else None
    return str(row.id), department_id


async def _reconcile_workflow_metadata(sf, admin_id: str) -> None:
    """Startup hook: create resource_metadata for workflow definitions lacking one.

    Enumerates the latest definition of every workflow and backfills a private
    metadata record owned by the definition's creator (falling back to the
    super_admin when creator resolution fails). Idempotent — existing records
    are never touched.
    """
    from app.agentplatform.workflow_runtime import WorkflowV2Store
    from app.gateway.utils import ResourceMetadataStore

    try:
        definitions, _ = await WorkflowV2Store(sf).list_latest_definitions(limit=100_000, offset=0)
    except Exception as e:
        logger.warning("Failed to enumerate workflow definitions for reconciliation: %s", e)
        return

    store = ResourceMetadataStore("workflow")
    reconciled = 0
    for definition in definitions:
        if await store.load_meta(definition.workflow_name):
            continue
        owner_id, dept_id = await _resolve_resource_owner(sf, definition.created_by)
        if await store.save_meta(
            definition.workflow_name,
            {"owner_id": owner_id or admin_id, "department_id": dept_id, "visibility": "private"},
        ):
            reconciled += 1

    if reconciled:
        logger.info("Reconciled %d workflow(s) — created missing resource_metadata records", reconciled)


async def _reconcile_agent_metadata(sf, admin_id: str) -> None:
    """Startup hook: create resource_metadata for catalog agents lacking one.

    Reads active agent resources from the catalog and backfills a metadata
    record owned by the resource owner (falling back to the super_admin).
    Visibility mirrors the catalog resource. Idempotent — existing records
    are never touched.
    """
    from sqlalchemy import select

    from app.agentplatform.resource_models import Resource
    from app.gateway.utils import ResourceMetadataStore

    store = ResourceMetadataStore("agent")
    reconciled = 0
    async with sf() as session:
        rows = list(
            (
                await session.execute(
                    select(Resource).where(
                        Resource.type == "agent",
                        Resource.lifecycle_status == "active",
                    )
                )
            ).scalars()
        )
    for row in rows:
        if await store.load_meta(row.id):
            continue
        owner_id = None
        dept_id = None
        if row.owner_id:
            owner_id, dept_id = await _resolve_resource_owner(sf, row.owner_id)
        if await store.save_meta(
            row.id,
            {
                "owner_id": owner_id or admin_id,
                "department_id": dept_id,
                "visibility": row.visibility,
            },
        ):
            reconciled += 1

    if reconciled:
        logger.info("Reconciled %d agent(s) — created missing resource_metadata records", reconciled)


async def _reconcile_canonical_resource_storage() -> None:
    """Fail startup on broken DB pointers and report recoverable orphan files."""

    from app.agentplatform.resource_runtime import ResourceStorage, reconcile_catalog_storage
    from deerflow.config.paths import get_paths
    from deerflow.persistence.engine import get_session_factory

    session_factory = get_session_factory()
    if session_factory is None:
        return
    async with session_factory() as session:
        report = await reconcile_catalog_storage(session, ResourceStorage(get_paths().base_dir))
    orphans = {
        "unreferenced_versions": report.unreferenced_versions,
        "orphan_staging": report.orphan_staging,
        "orphan_drafts": report.orphan_drafts,
    }
    if any(orphans.values()):
        logger.warning("Canonical resource storage has recoverable orphans; no files were removed: %s", orphans)


async def _knowledge_reconciliation_loop() -> None:
    """Run read-only published-revision reconciliation on a fixed interval."""

    from app.agentplatform.knowledge.ragflow import configured_ragflow_provider
    from app.agentplatform.knowledge.reconciliation import (
        configured_interval_seconds,
        run_reconciliation,
    )
    from deerflow.persistence.engine import get_session_factory

    while True:
        interval = configured_interval_seconds()
        if interval <= 0:
            await asyncio.sleep(60)
            continue
        await asyncio.sleep(interval)
        provider = configured_ragflow_provider()
        session_factory = get_session_factory()
        if provider is None or session_factory is None:
            continue
        try:
            await run_reconciliation(session_factory, provider=provider, trigger="scheduled")
        except Exception:
            logger.exception("Knowledge reconciliation pass failed (non-fatal)")


async def _run_skill_view_gc_loop(app: FastAPI) -> None:
    """Periodic fallback TTL sweep for run-skill-view directories in Gateway.

    The Gateway partition owns terminal Chat run views, DB-less orphan views,
    abandoned staging directories and leftover trash entries; workflow run
    views belong to the workflow-worker process. Interval and graces are
    re-read from the AgentPlatform enterprise config loader on every pass
    (``0`` disables the sweep).
    """

    from app.agentplatform.resources.run_skill_views import SWEEP_SCOPE_GATEWAY, run_skill_view_gc_loop
    from app.gateway.deps import _resolve_run_skill_view_lifecycle

    await run_skill_view_gc_loop(
        scope=SWEEP_SCOPE_GATEWAY,
        lifecycle_provider=lambda: _resolve_run_skill_view_lifecycle(app),
    )


async def _stop_run_skill_view_gc_task(task: asyncio.Task[None]) -> None:
    from app.agentplatform.resources.run_skill_views import cancel_task_bounded

    await cancel_task_bounded(task, label="Run skill view GC loop", timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS)


async def _shutdown_memory_backend(*, retrieval_warm_finished: bool) -> None:
    """Resolve, drain, and close memory within the caller's cancellation shield.

    Backend ``close()`` overrides must be quick or internally bounded: unlike
    ``shutdown_flush``, close has no host timeout and is drained even on cancellation.
    """
    manager = None
    try:
        app_cfg: AppConfig = await asyncio.to_thread(get_app_config)
        if app_cfg.memory.enabled:
            from deerflow.agents.memory import get_memory_manager

            manager = await asyncio.to_thread(get_memory_manager)
            flush_timeout = app_cfg.memory.shutdown_flush_timeout_seconds
            completed = await asyncio.to_thread(manager.shutdown_flush, flush_timeout)
            if completed:
                logger.info("Memory queue flush completed within %.1fs", flush_timeout)
            else:
                logger.warning(
                    "Memory queue flush did not finish within %.1fs; remaining updates may be lost",
                    flush_timeout,
                )
    except Exception:
        logger.exception("Failed to flush memory queue on shutdown")
    finally:
        close = getattr(manager, "close", None)
        if callable(close) and retrieval_warm_finished:
            try:
                await asyncio.to_thread(close)
            except Exception:
                logger.exception("Failed to close memory backend on shutdown")


async def _run_startup_trash_sweep(app: FastAPI, startup_config) -> None:
    """One trash retention sweep at gateway startup (Phase-2 spec §8.3).

    Runs beside the lazy trigger on the trash listing — no daemon, no
    scheduler (§15.9). Sweeps every user (``user_id=None``) with the
    configured retention window, including the full reconciliation. A sweep
    failure is logged and never blocks gateway readiness; on shutdown the
    lifespan gives it a bounded graceful-completion budget, then cancels an
    overrun while draining any already-started file reconciliation before
    teardown continues.
    """
    try:
        from deerflow.config.paths import get_paths
        from deerflow.config.projects_config import ProjectsConfig
        from deerflow.projects.trash import run_trash_retention_sweep

        project_document_repo = getattr(app.state, "project_document_repo", None)
        if project_document_repo is None:
            return
        projects_config = getattr(startup_config, "projects", None)
        retention_days = projects_config.trash_retention_days if projects_config is not None else ProjectsConfig().trash_retention_days
        sweep_report = await run_trash_retention_sweep(project_document_repo, get_paths(), retention_days=retention_days, user_id=None)
        if sweep_report.purged or sweep_report.orphans_removed or sweep_report.staging_removed or sweep_report.content_missing:
            logger.info(
                "Trash retention sweep: purged=%d failures=%d orphans=%d staging=%d content_missing=%d",
                sweep_report.purged,
                sweep_report.purge_failures,
                sweep_report.orphans_removed,
                sweep_report.staging_removed,
                len(sweep_report.content_missing),
            )
    except Exception:
        logger.warning("Trash retention sweep skipped", exc_info=True)


async def _shutdown_startup_trash_sweep(app: FastAPI) -> None:
    """Grace-budgeted shutdown for the background startup sweep (§8.3).

    Waits ``_SHUTDOWN_HOOK_TIMEOUT_SECONDS`` for graceful completion, then
    cancels an overrun. That budget is not a hard upper bound for this hook:
    reconciliation runs in executor threads that cannot be safely killed, so
    cancellation drains any already-started filesystem worker before returning.
    This keeps the sweep's file ownership intact until the teardown below can
    safely dispose the document repo and DB engine.
    """
    task = getattr(app.state, "startup_trash_sweep_task", None)
    if task is None or task.done():
        return
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS)
    except TimeoutError:
        # Cancellation prevents later sweep stages from starting, but an
        # executor-backed reconciliation that already started drains before
        # ``CancelledError`` reaches this task. The final await may therefore
        # exceed the graceful-completion budget; detaching that worker would
        # reintroduce teardown/file-mutation overlap. A ``cancel()`` that
        # returns False means the sweep finished inside the window between the
        # deadline firing and this call — report that as the late finish it is.
        cancelled = task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        if cancelled:
            logger.warning(
                "Startup trash sweep exceeded %.1fs during shutdown; cancelled and drained before proceeding with worker exit.",
                _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        else:
            logger.info(
                "Startup trash sweep finished just after the %.1fs shutdown budget; proceeding with worker exit.",
                _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
    except Exception:
        logger.exception("Startup trash sweep failed during shutdown")


async def _shutdown_scheduled_task_service(app: FastAPI) -> None:
    """Bound scheduler stop so a stuck poll cannot block Gateway exit.

    ``asyncio.wait_for`` cancels the ``stop()`` coroutine at the deadline.
    If the scheduler is already stuck inside an iteration, its owned poll task
    may remain pending until event-loop teardown; this helper bounds Gateway
    shutdown latency rather than promising completion of stuck scheduler work.
    """
    service = getattr(app.state, "scheduled_task_service", None)
    if service is None:
        return
    try:
        await asyncio.wait_for(service.stop(), timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS)
    except TimeoutError:
        logger.warning(
            "Scheduled task service shutdown exceeded %.1fs; proceeding with worker exit.",
            _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
        )
    except Exception:
        logger.exception("Failed to stop scheduled task service")


async def _shutdown_subagent_batch_service(app: FastAPI) -> None:
    """Bound durable subagent batch stop so Gateway exit cannot hang forever."""
    service = getattr(app.state, "subagent_batch_service", None)
    if service is None:
        return
    app.state.subagent_batches_available = False
    try:
        await asyncio.wait_for(service.stop(), timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS)
    except TimeoutError:
        logger.warning(
            "Subagent batch service shutdown exceeded %.1fs; proceeding with worker exit.",
            _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
        )
    except Exception:
        logger.exception("Failed to stop subagent batch service")
    finally:
        from deerflow.subagents.batch_runtime import set_subagent_batch_submitter

        set_subagent_batch_submitter(None)


async def _load_credentials_cipher(startup_config: AppConfig):
    """Load the at-rest credentials cipher when an enabled feature stores credentials, else ``None``.

    Without ``DEER_FLOW_CREDENTIALS_KEY`` the first load creates
    ``{base_dir}/.credentials_key``, so it runs in a worker thread. The startup
    gate has already refused a malformed environment key; a key file that
    cannot be read or created leaves stored credentials unavailable (the
    behaviour before the key existed) instead of failing the Gateway.
    """
    from app.gateway.deps import credentials_key_consumers

    if not credentials_key_consumers(startup_config):
        return None
    from deerflow.config import credentials_key

    try:
        return await asyncio.to_thread(credentials_key.get_credentials_cipher)
    except Exception:
        logger.exception("Failed to load the credentials encryption key; stored channel connection credentials stay unavailable")
        return None


def _scheduled_task_notification_repos(startup_config: AppConfig, credentials_cipher=None):
    """Return ``(connection_repo, notification_repo)`` for the scheduled-run outbox (issue #4254).

    Both are None unless channel connections are enabled, because the completion
    hook resolves the task owner's bound IM identities through them.
    """
    connection_config = getattr(startup_config, "channel_connections", None)
    if connection_config is None or not getattr(connection_config, "enabled", False):
        return None, None

    from deerflow.persistence.channel_connections import ChannelConnectionRepository
    from deerflow.persistence.engine import get_session_factory
    from deerflow.persistence.notification_deliveries import NotificationDeliveryRepository

    session_factory = get_session_factory()
    if session_factory is None:
        return None, None
    return ChannelConnectionRepository(session_factory, cipher=credentials_cipher), NotificationDeliveryRepository(session_factory)


async def _start_scheduled_task_notification_delivery(app: FastAPI, startup_config: AppConfig, notification_repo, connection_repo) -> None:
    """Start the delivery side of the scheduled-run outbox, or switch its enqueue side off.

    The scheduler only enqueues; this worker polls due rows and pushes them through
    the owning channel's proactive send path. Enqueue and delivery stay active
    together: writing outbox rows with no worker or channel service would leave a
    silent backlog, so the enqueue side is detached when delivery cannot start.
    """
    scheduled_task_service = getattr(app.state, "scheduled_task_service", None)
    if scheduled_task_service is None or notification_repo is None:
        return

    from app.channels.service import get_channel_service

    channel_service = get_channel_service()
    if channel_service is None:
        logger.warning("channel_connections.enabled but no channel service is running; disabling scheduled-task IM notification enqueue to avoid a write-only outbox")
        scheduled_task_service.detach_notification_outbox()
        return

    try:
        from app.scheduler.notification_delivery import NotificationDeliveryWorker
        from deerflow.persistence.engine import get_session_factory
        from deerflow.persistence.run import RunRepository
        from deerflow.persistence.user.im_notifications import ImNotificationPreferencesRepository

        run_repo = RunRepository(get_session_factory())

        async def resolve_run_summary(run_id: str, user_id: str | None) -> str | None:
            # Scoped to the outbox row's owner so a stale row
            # can never pull another user's run content.
            row = await run_repo.get(run_id, user_id=user_id)
            return row.get("last_ai_message") if row else None

        async def resolve_human_input_pending(delivery: dict[str, Any]) -> bool | None:
            payload = delivery.get("payload") or {}
            thread_id = payload.get("thread_id")
            request_id = payload.get("request_id")
            owner_user_id = delivery.get("owner_user_id")
            if not isinstance(thread_id, str) or not thread_id:
                return False
            thread_store = getattr(app.state, "thread_store", None)
            if thread_store is not None and owner_user_id:
                thread_meta = await thread_store.get(thread_id, user_id=owner_user_id)
                if thread_meta is None:
                    return False
            checkpointer = getattr(app.state, "checkpointer", None)
            if checkpointer is None:
                return True
            from types import SimpleNamespace

            from app.gateway.context_usage import _load_checkpoint_messages
            from app.gateway.services import build_thread_checkpoint_state_accessor
            from deerflow.agents.human_input import extract_unanswered_human_input_request
            from deerflow.runtime.user_context import reset_current_user, set_current_user

            owner_token = set_current_user(SimpleNamespace(id=owner_user_id)) if isinstance(owner_user_id, str) and owner_user_id else None
            try:
                accessor, checkpoint_config = await build_thread_checkpoint_state_accessor(
                    SimpleNamespace(app=app, headers={}, state=SimpleNamespace(), cookies={}),
                    thread_id=thread_id,
                )
                messages = await _load_checkpoint_messages(accessor, checkpoint_config)
            finally:
                if owner_token is not None:
                    reset_current_user(owner_token)
            current_request = extract_unanswered_human_input_request(messages)
            if current_request is None:
                return False
            if isinstance(request_id, str) and request_id and current_request.get("request_id") != request_id:
                return False
            return True

        prefs_repo = ImNotificationPreferencesRepository(get_session_factory())
        worker = NotificationDeliveryWorker(
            delivery_repo=notification_repo,
            resolve_channel=channel_service.get_channel,
            resolve_run_summary=resolve_run_summary,
            # Delivery can run up to a day after enqueue; the worker re-checks
            # that the target is still one of the owner's connected identities.
            # Both repositories come from the same session factory, so the
            # connection repository is present whenever the outbox one is.
            resolve_connections=connection_repo.list_connections,
            # Under channels.leader_lease, rows for a provider whose transport
            # another instance holds are left to that instance.
            excluded_providers=getattr(channel_service, "notification_excluded_providers", None),
            resolve_notification_preferences=prefs_repo.get,
            resolve_notification_event_preferences=prefs_repo.get_event_preferences,
            resolve_human_input_pending=resolve_human_input_pending,
            poll_interval_seconds=startup_config.scheduler.poll_interval_seconds,
            # Language of notices whose owner has no UI language preference.
            default_locale=startup_config.channel_connections.notification_locale,
        )
        await worker.start()
    except Exception:
        scheduled_task_service.detach_notification_outbox()
        raise
    app.state.notification_delivery_worker = worker


@asynccontextmanager
async def _runtime_with_mcp_pool_shutdown(app: FastAPI, startup_config: AppConfig) -> AsyncGenerator[None, None]:
    """Close MCP transports and initialized sandboxes after runtime shutdown."""
    try:
        async with langgraph_runtime(app, startup_config):
            yield
    finally:
        try:
            # RunManager drains active graph tasks when langgraph_runtime exits.
            # Those tasks can still acquire new MCP sessions during earlier
            # shutdown hooks, so closing the pool inside the runtime leaves fresh
            # owner tasks and transports alive after the only close pass.
            try:
                from deerflow.mcp.session_pool import get_session_pool

                await asyncio.wait_for(
                    get_session_pool().close_all(),
                    timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS,
                )
            except TimeoutError:
                logger.warning(
                    "MCP session pool shutdown exceeded %.1fs; proceeding with worker exit.",
                    _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
                )
            except Exception:
                logger.exception("Failed to close MCP sessions")
        finally:
            # Lazy tool initialization may run off the main thread, where a
            # provider cannot install signal handlers. Close only the existing
            # provider after runtime shutdown and MCP teardown, without allocating.
            try:
                from deerflow.sandbox.sandbox_provider import shutdown_sandbox_provider

                await await_drained(asyncio.to_thread(shutdown_sandbox_provider))
            except Exception:
                logger.exception("Failed to shut down sandbox provider")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan handler."""
    # Claim sandbox shutdown before any startup step can build a provider: a
    # provider built on the event-loop thread would otherwise install SIGTERM/
    # SIGINT handlers that destroy every sandbox before uvicorn starts the run
    # drain. `_runtime_with_mcp_pool_shutdown` closes the provider afterwards.
    with hold_sandbox_shutdown_ownership():
        try:
            async with _gateway_lifespan(app):
                yield
        finally:
            # Close process-shared model HTTP clients after `_gateway_lifespan`
            # finishes draining in-flight runs and memory flushes. Closing local
            # httpx pools is fast and unbounded, preserving the 90s shutdown
            # budget in `backend/tests/_gateway_shutdown_budget.py`.
            try:
                from deerflow.models.http_pool import close_shared_model_http_clients

                await close_shared_model_http_clients()
            except Exception:
                logger.exception("Failed to close shared model HTTP clients")


@asynccontextmanager
async def _gateway_lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    # Load config and check necessary environment variables at startup.
    # `startup_config` is a local snapshot used only for one-shot bootstrap
    # work (logging level, langgraph_runtime engines, channels). Request-time
    # config resolution always routes through `get_app_config()` in
    # `app/gateway/deps.py::get_config()` so `config.yaml` edits become
    # visible without a process restart. We deliberately do NOT cache this
    # snapshot on `app.state` to keep that contract enforceable.
    try:
        startup_config = get_app_config()
        from deerflow.config.subagent_batches_config import SubagentBatchesConfig
        from deerflow.config.subagent_runtime_config import SubagentRuntimeConfig
        from deerflow.subagents.capacity import configure_subagent_execution_capacity

        subagent_runtime_config = getattr(startup_config, "subagent_runtime", None)
        if not isinstance(subagent_runtime_config, SubagentRuntimeConfig):
            subagent_runtime_config = SubagentRuntimeConfig()
        subagent_batches_config = getattr(startup_config, "subagent_batches", None)
        if not isinstance(subagent_batches_config, SubagentBatchesConfig):
            subagent_batches_config = SubagentBatchesConfig()
        configure_subagent_execution_capacity(subagent_runtime_config)
        apply_logging_level(startup_config.log_level)
        logger.info("Configuration loaded successfully")
    except Exception as e:
        error_msg = f"Failed to load configuration during gateway startup: {e}"
        logger.exception(error_msg)
        raise RuntimeError(error_msg) from e
    config = get_gateway_config()
    logger.info(f"Starting API Gateway on {config.host}:{config.port}")

    try:
        setup_monocle_tracing_if_enabled()
    except Exception:
        logger.exception("Monocle tracing setup failed; continuing without tracing")

    # Initialize LangGraph runtime components (StreamBridge, RunManager, checkpointer, store)
    from app.gateway.mcp_oauth_tokens import mcp_oauth_token_persistence
    from app.gateway.personal_mcp_access import personal_mcp_authority

    async with personal_mcp_authority(), mcp_oauth_token_persistence(startup_config), _runtime_with_mcp_pool_shutdown(app, startup_config):
        logger.info("LangGraph runtime initialised")
        # Supervises the lifespan-owned background loops below: strong
        # references prevent GC and the done callback retrieves/logs any
        # exception. Per-task shutdown stays with the existing bounded
        # helpers (``_shutdown_startup_trash_sweep``,
        # ``_stop_run_skill_view_gc_task`` and the reconciliation cancel),
        # so the shutdown-hook budget in ``_gateway_shutdown_budget`` is
        # unchanged.
        background_tasks = BackgroundTaskSupervisor()
        app.state.background_task_supervisor = background_tasks
        from app.agentplatform.knowledge.worker import KnowledgeWorker

        knowledge_worker = KnowledgeWorker()
        knowledge_worker.start()
        app.state.knowledge_worker_available = True
        try:
            from app.agentplatform.knowledge.ragflow import configured_ragflow_provider

            app.state.knowledge_provider_available = configured_ragflow_provider() is not None
        except Exception:
            app.state.knowledge_provider_available = False

        # Check admin bootstrap state and migrate orphan threads after admin exists.
        # Must run AFTER langgraph_runtime so app.state.store is available for thread migration
        await _ensure_admin_user(app)

        # Detection only: startup must never remove user state automatically.
        try:
            from app.gateway.user_deletion import report_user_state_anomalies
            from deerflow.config.paths import get_paths

            await report_user_state_anomalies(get_paths())
        except Exception:
            logger.exception("User-state anomaly audit failed (non-fatal)")

        # Reconcile workflow/agent resource_metadata for definitions lacking a
        # DB record. Must run AFTER _ensure_admin_user so the super_admin ID
        # is available as the fallback owner.
        try:
            await _reconcile_workflow_and_agent_metadata()
        except Exception:
            logger.exception("Skill metadata reconciliation failed (non-fatal)")

        try:
            await _seed_bundled_resources()
        except Exception:
            logger.exception("Bundled resource seed failed (non-fatal)")

        # Published catalog pointers must be usable before the gateway accepts
        # runs. Orphan files are only reported; startup never deletes them.
        await _reconcile_canonical_resource_storage()

        # Phase-2 trash tier (§8.3): one retention sweep at startup, beside
        # the lazy trigger on the trash listing — no daemon, no scheduler.
        # Runs after langgraph_runtime so app.state.project_document_repo is
        # available. The per-user reconciliation walks every row and file, so
        # it is scheduled as a background task: gateway readiness never waits
        # on it, a failure is logged by the task itself, and shutdown gives the
        # in-flight sweep a bounded graceful budget before cancelling it; any
        # already-started file worker drains before the runtime is torn down.
        app.state.startup_trash_sweep_task = background_tasks.spawn(_run_startup_trash_sweep(app, startup_config), name="startup-trash-sweep")

        # Best-effort per-document summary generation.
        # Workers start only when projects.summaries_enabled is true; the
        # write routes' enqueue is a no-op otherwise. Needs the session
        # factory and paths, both ready after langgraph_runtime.
        try:
            from deerflow.config.paths import get_paths
            from deerflow.persistence.engine import get_session_factory
            from deerflow.projects.summaries import init_summary_generator

            _summary_sf = get_session_factory()
            if _summary_sf is not None:
                summary_generator = init_summary_generator(session_factory=_summary_sf, paths=get_paths(), app_config=startup_config)
                await summary_generator.start()
                app.state.summary_generator = summary_generator
        except Exception:
            logger.exception("Failed to start summary generation workers")

        # At-rest credentials cipher (DEER_FLOW_CREDENTIALS_KEY) shared by every
        # ChannelConnectionRepository this process builds; None when no enabled
        # feature stores credentials.
        credentials_cipher = await _load_credentials_cipher(startup_config)
        app.state.credentials_cipher = credentials_cipher

        # Enqueue side of the scheduled-run notification outbox (issue #4254).
        # It only needs the durable table, so it is wired with the scheduler;
        # the delivery worker starts after the channel service, further down.
        notification_connection_repo = scheduled_notification_repo = None
        try:
            notification_connection_repo, scheduled_notification_repo = _scheduled_task_notification_repos(startup_config, credentials_cipher)
        except Exception:
            logger.exception("Failed to prepare the scheduled-task notification outbox")

        try:
            from app.gateway.services import launch_scheduled_thread_run
            from app.scheduler import ScheduledTaskService

            if getattr(app.state, "scheduled_task_repo", None) is not None and getattr(app.state, "scheduled_task_run_repo", None) is not None:
                scheduled_task_service = ScheduledTaskService(
                    task_repo=app.state.scheduled_task_repo,
                    task_run_repo=app.state.scheduled_task_run_repo,
                    launch_run=lambda **kwargs: launch_scheduled_thread_run(app=app, **kwargs),
                    poll_interval_seconds=startup_config.scheduler.poll_interval_seconds,
                    lease_seconds=startup_config.scheduler.lease_seconds,
                    max_concurrent_runs=startup_config.scheduler.max_concurrent_runs,
                    max_concurrent_runs_per_user=startup_config.scheduler.max_concurrent_runs_per_user,
                    queue_timeout_seconds=startup_config.scheduler.queue_timeout_seconds,
                    multi_instance=startup_config.scheduler.multi_instance,
                    run_lease_grace_seconds=startup_config.run_ownership.grace_seconds,
                    connection_repo=notification_connection_repo,
                    notification_repo=scheduled_notification_repo,
                )
                app.state.scheduled_task_service = scheduled_task_service
                if startup_config.scheduler.enabled:
                    await scheduled_task_service.start()
        except Exception:
            logger.exception("Failed to initialize scheduled task service")
            # If an enabled scheduler rejects start(), keep that rejection as a
            # lifespan failure instead of exposing a half-started service.
            if startup_config.scheduler.enabled:
                raise

        # Start IM channel service only after scheduler recovery succeeds, so a
        # fail-closed scheduler startup cannot strand channel-owned tasks before
        # the lifespan reaches its normal shutdown boundary.
        try:
            from app.channels.service import start_channel_service

            # Closure over `app` (mirrors ScheduledTaskService's `launch_run`
            # above) rather than resolving `app.state.stream_bridge` here
            # directly: `stream_bridge` is a STARTUP_ONLY_FIELDS singleton set
            # once, above, by `langgraph_runtime(app, startup_config)`, so
            # either shape is safe by construction — the closure is just the
            # more defensive/consistent-with-precedent form, and it is what
            # ChannelManager's follow-up-drain watcher (issue #4121 Slice 2)
            # uses to reach the same StreamBridge every other run consumer
            # goes through `get_stream_bridge(request)` for.
            channel_service = await start_channel_service(
                startup_config,
                get_stream_bridge=lambda: getattr(app.state, "stream_bridge", None),
                credentials_cipher=credentials_cipher,
                # channels.leader_lease: auto follows the same multi-process
                # signal the startup gate used; the lease owner is this
                # instance's run worker id, so lease and run logs line up.
                multi_process=multi_process_deployment(startup_config),
                lease_owner_id=getattr(getattr(app.state, "run_manager", None), "worker_id", None),
            )
            logger.info("Channel service started: %s", channel_service.get_status())
        except Exception:
            logger.exception("No IM channels configured or channel service failed to start")

        # Delivery side of the scheduled-run notification outbox (issue #4254).
        # It starts here rather than next to the scheduler: the scheduler starts
        # before the channel service, and delivery needs that service running.
        try:
            await _start_scheduled_task_notification_delivery(app, startup_config, scheduled_notification_repo, notification_connection_repo)
        except Exception:
            logger.exception("Failed to start scheduled-task IM notification delivery")

        from app.gateway.services import launch_mcp_task_notification_run
        from app.mcp_tasks import McpTaskService
        from deerflow.config.extensions_config import ExtensionsConfig
        from deerflow.config.mcp_tasks_config import McpTasksConfig
        from deerflow.mcp.task_tool_caller import McpTaskToolCaller
        from deerflow.mcp.tasks import (
            ORDINARY_MCP_TASK_DRIVER,
            McpTaskDriverRegistry,
            OrdinaryMcpTaskDriver,
        )
        from deerflow.mcp.tasks.runtime import (
            set_mcp_task_config_snapshot,
            set_mcp_task_submitter,
            validate_mcp_task_runtime_configuration,
        )

        task_extensions_config = ExtensionsConfig.from_file()
        mcp_tasks_config = getattr(startup_config, "mcp_tasks", McpTasksConfig())
        mcp_task_repo = getattr(app.state, "mcp_task_repo", None)
        app.state.mcp_tasks_available = False
        set_mcp_task_submitter(None)
        set_mcp_task_config_snapshot(task_extensions_config)
        validate_mcp_task_runtime_configuration(
            mcp_tasks_config=mcp_tasks_config,
            extensions_config=task_extensions_config,
            repository_available=mcp_task_repo is not None,
        )
        if mcp_task_repo is not None:
            mcp_task_drivers = McpTaskDriverRegistry()
            mcp_task_drivers.register(
                ORDINARY_MCP_TASK_DRIVER,
                OrdinaryMcpTaskDriver(McpTaskToolCaller(task_extensions_config)),
            )
            mcp_task_service = McpTaskService(
                repository=mcp_task_repo,
                drivers=mcp_task_drivers,
                poll_interval_seconds=mcp_tasks_config.poll_interval_seconds,
                lease_seconds=mcp_tasks_config.lease_seconds,
                max_concurrent_polls=mcp_tasks_config.max_concurrent_polls,
                max_poll_backoff_seconds=mcp_tasks_config.max_poll_backoff_seconds,
                input_required_poll_interval_seconds=mcp_tasks_config.input_required_poll_interval_seconds,
                tracking_degraded_after_errors=mcp_tasks_config.tracking_degraded_after_errors,
                max_result_bytes=mcp_tasks_config.max_result_bytes,
                result_preview_max_chars=mcp_tasks_config.result_preview_max_chars,
                launch_notification=lambda **kwargs: launch_mcp_task_notification_run(app=app, **kwargs),
                get_run=lambda run_id, **kwargs: app.state.run_manager.get(
                    run_id,
                    raise_on_store_error=True,
                    **kwargs,
                ),
            )
            app.state.mcp_task_drivers = mcp_task_drivers
            app.state.mcp_task_service = mcp_task_service
            if mcp_tasks_config.enabled:
                await mcp_task_service.start()
                set_mcp_task_submitter(mcp_task_service)
                app.state.mcp_tasks_available = True

        from app.subagent_batches import SubagentBatchService
        from deerflow.subagents.batch_runtime import set_subagent_batch_submitter

        batch_repo = getattr(app.state, "subagent_batch_repo", None)
        app.state.subagent_batches_available = False
        set_subagent_batch_submitter(None)
        if subagent_batches_config.enabled and batch_repo is None:
            raise RuntimeError("subagent_batches.enabled requires database.backend sqlite or postgres")
        if batch_repo is not None:
            batch_service = SubagentBatchService(
                repository=batch_repo,
                config=subagent_batches_config,
                runtime_config=subagent_runtime_config,
                extensions=getattr(app.state, "extensions", None),
            )
            app.state.subagent_batch_service = batch_service
            if subagent_batches_config.enabled:
                await batch_service.start()
                set_subagent_batch_submitter(batch_service)
                app.state.subagent_batches_available = True

        # Periodic published-revision reconciliation (read-only, ticket 05).
        # Disabled unless knowledge.reconciliation_interval_seconds > 0.
        reconciliation_task = background_tasks.spawn(_knowledge_reconciliation_loop(), name="knowledge-reconciliation")

        # Periodic TTL fallback GC for run-skill-view directories (chat runs,
        # orphans, staging/trash); keyed off run_skill_views.gc_interval_seconds
        # hot-reloaded each iteration (0 disables).
        run_skill_view_gc_task = background_tasks.spawn(_run_skill_view_gc_loop(app), name="run-skill-view-gc")
        app.state.run_skill_view_gc_task = run_skill_view_gc_task

        yield

        reconciliation_task.cancel()
        await _stop_run_skill_view_gc_task(run_skill_view_gc_task)
        await _shutdown_startup_trash_sweep(app)
        try:
            from deerflow.projects.summaries import get_summary_generator, reset_summary_generator

            _generator = get_summary_generator()
            if _generator is not None:
                await _generator.stop()
            reset_summary_generator()
        except Exception:
            logger.exception("Failed to stop summary generation workers")

        try:
            await reconciliation_task
        except asyncio.CancelledError:
            pass

        # Stop the notification delivery worker BEFORE the channel service: it
        # sends through running channels, so letting channels die first would
        # turn every in-flight delivery into a spurious failure/retry.
        if getattr(app.state, "notification_delivery_worker", None) is not None:
            try:
                await asyncio.wait_for(
                    app.state.notification_delivery_worker.stop(),
                    timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS,
                )
            except TimeoutError:
                logger.warning(
                    "Notification delivery worker shutdown exceeded %.1fs; proceeding with worker exit.",
                    _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
                )
            except Exception:
                logger.exception("Failed to stop notification delivery worker")

        # Stop channel service on shutdown (bounded to prevent worker hang)
        try:
            from app.channels.service import stop_channel_service

            await asyncio.wait_for(
                stop_channel_service(),
                timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            logger.warning(
                "Channel service shutdown exceeded %.1fs; proceeding with worker exit.",
                _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to stop channel service")
        try:
            await asyncio.wait_for(knowledge_worker.stop(), timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS)
        except TimeoutError:
            logger.warning(
                "Knowledge worker shutdown exceeded %.1fs; proceeding with worker exit.",
                _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to stop knowledge worker")
        finally:
            app.state.knowledge_worker_available = False

        # 01-M4: release the OIDC service's shared httpx.AsyncClient. The
        # close hook existed (routers/auth.py) but lifespan never called it,
        # so the only cleanup was process exit.
        try:
            from app.gateway.routers.auth import close_oidc_service

            await asyncio.wait_for(
                close_oidc_service(),
                timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            logger.warning(
                "OIDC service shutdown exceeded %.1fs; proceeding with worker exit.",
                _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to close OIDC service")

        await _shutdown_scheduled_task_service(app)

        if getattr(app.state, "mcp_task_service", None) is not None:
            try:
                await asyncio.wait_for(
                    app.state.mcp_task_service.stop(),
                    timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS,
                )
            except TimeoutError:
                logger.warning(
                    "MCP task service shutdown exceeded %.1fs; proceeding with worker exit.",
                    _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
                )
            except Exception:
                logger.exception("Failed to stop MCP task service")
            finally:
                app.state.mcp_tasks_available = False
                from deerflow.mcp.tasks.runtime import set_mcp_task_submitter

                set_mcp_task_submitter(None)

        # Upstream v2.1.0: the frozen MCP task-server snapshot is owned by one
        # Gateway process lifetime. Clearing it here keeps tool discovery and
        # background calls from validating against a stale process's config
        # after a hot restart inside the same interpreter.
        from deerflow.mcp.tasks.runtime import set_mcp_task_config_snapshot

        set_mcp_task_config_snapshot(None)

        await _shutdown_subagent_batch_service(app)

        # Browser sessions have their own bounded teardown. MCP sessions close
        # after the runtime drains runs, since those runs may still call tools.
        try:
            from deerflow.community.browser_automation import get_browser_session_manager

            closed = await asyncio.wait_for(
                get_browser_session_manager().close_all_sessions(),
                timeout=_SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
            if closed:
                logger.info("Closed %d browser session(s)", closed)
        except TimeoutError:
            logger.warning(
                "Browser session shutdown exceeded %.1fs; proceeding with worker exit.",
                _SHUTDOWN_HOOK_TIMEOUT_SECONDS,
            )
        except Exception:
            logger.exception("Failed to close browser sessions")

        # Drain the memory backend's pending-update buffer before the worker
        # exits (best-effort, bounded). IM channels and the scheduler are
        # already stopped above, so no new IM/scheduler updates arrive during
        # the drain.
        await await_drained(
            _shutdown_memory_backend(
                retrieval_warm_finished=True,
            )
        )

    logger.info("Shutting down API Gateway")


def _http_exception_payload(exc: HTTPException, *, include_auth_details: bool = False) -> dict:
    """Build the response body for an HTTPException.

    Structured dict details (e.g. visibility closure violations carrying
    ``code``/``message``/``violations``) keep the envelope but pass through
    as the ``detail`` field so clients can render localized, actionable
    errors. Plain string details keep the legacy envelope verbatim.
    """
    detail = exc.detail
    if isinstance(detail, dict) and detail.get("code") in {
        "visibility_closure_violation",
        "skill_outside_agent_closure",
        "token_expired",
        "token_invalid",
        "not_authenticated",
        "email_already_exists",
        "account_disabled",
        "user_disabled",
        "system_already_initialized",
        "registration_disabled",
        "LOGIN_NOT_FOUND",
        "LOGIN_EXPIRED",
        "LOGIN_ALREADY_USED",
        "LOGIN_BINDING_INVALID",
        "LOGIN_OWNER_MISMATCH",
        "LOGIN_ACCOUNT_UNAVAILABLE",
        "LOGIN_CONFIRMATION_REQUIRED",
        "LOCAL_APPROVAL_REQUIRED",
        "CANONICAL_RUN_REQUIRED",
        "invalid_model",
        "model_key_or_capabilities",
    }:
        return {
            "success": False,
            "data": None,
            "error": {
                "code": "INTERNAL_ERROR",
                "message": (
                    f"{detail['code']}: {detail.get('message', '')}"
                    if detail.get("code")
                    in {
                        "system_already_initialized",
                        "email_already_exists",
                    }
                    else detail.get("message", "")
                ),
            },
            "detail": detail,
        }
    if (
        include_auth_details
        and isinstance(detail, dict)
        and detail.get("code")
        in {
            "invalid_credentials",
            "token_expired",
            "token_invalid",
            "not_authenticated",
            "email_already_exists",
            "account_disabled",
            "user_disabled",
        }
    ):
        return {
            "success": False,
            "data": None,
            "error": {
                "code": "INTERNAL_ERROR",
                "message": f"{detail['code']}: {detail.get('message', '')}",
            },
            "detail": detail,
        }
    return {
        "success": False,
        "data": None,
        "error": {"code": "INTERNAL_ERROR", "message": str(detail)},
        "detail": str(detail),
    }


def register_exception_handlers(app: FastAPI) -> None:
    """Register global exception handlers for structured error responses."""

    @app.exception_handler(ApiException)
    async def api_exception_handler(_request: Request, exc: ApiException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "data": None,
                "error": {"code": exc.code, "message": exc.message},
                "detail": exc.message,
            },
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_http_exception_payload(exc, include_auth_details=True),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
        # Return only a sanitized projection (loc/msg/type) — never the raw
        # pydantic repr, which may leak internal model paths and payloads.
        issues = [
            {
                "loc": [str(item) for item in err.get("loc", [])],
                "msg": err.get("msg", ""),
                "type": err.get("type", ""),
            }
            for err in exc.errors()
        ]
        # Authentication request models historically expose FastAPI's
        # validation status (422).  Keep the gateway's sanitized 400 envelope
        # for other APIs while preserving that public auth contract.
        status_code = 422 if _request.url.path.startswith("/api/v1/auth/") else 400
        return JSONResponse(
            status_code=status_code,
            content={
                "success": False,
                "data": None,
                "error": {
                    "code": "INVALID_REQUEST_BODY",
                    "message": "请求体格式不合法",
                    "issues": issues,
                },
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        # Safety net for any unhandled exception: log the full traceback with a
        # correlation id, but return a generic envelope so internal details
        # (stack traces, model paths, payloads) never reach the client.
        request_id = uuid.uuid4().hex[:12]
        logger.exception(
            "Unhandled exception (request_id=%s, method=%s, path=%s): %s",
            request_id,
            request.method,
            request.url.path,
            exc,
        )
        return JSONResponse(
            status_code=500,
            headers={"X-Request-ID": request_id},
            content={
                "success": False,
                "data": None,
                "error": {
                    "code": "INTERNAL_ERROR",
                    "message": "服务器内部错误",
                    "request_id": request_id,
                },
            },
        )


def create_app() -> FastAPI:
    """Create and configure the FastAPI application.

    Returns:
        Configured FastAPI application instance.
    """
    # Re-publish the canonical agent bootstrap at every gateway composition
    # (ticket #64): install() is same-object idempotent, so this is a no-op
    # after the services-module import and only re-arms the builtin-tool seam
    # if something (e.g. test hygiene) cleared the process default meanwhile.
    from app.agentplatform.agent_bootstrap import install as _install_canonical_agent_bootstrap

    _install_canonical_agent_bootstrap()

    config = get_gateway_config()
    docs_url = "/docs" if config.enable_docs else None
    redoc_url = "/redoc" if config.enable_docs else None
    openapi_url = "/openapi.json" if config.enable_docs else None

    app = FastAPI(
        title="iDeer API Gateway",
        description="""
## iDeer API Gateway

API Gateway for iDeer - A LangGraph-based AI agent backend with sandbox execution capabilities.

### Features

- **Models Management**: Query and retrieve available AI models
- **MCP Configuration**: Manage Model Context Protocol (MCP) server configurations
- **Memory Management**: Access and manage global memory data for personalized conversations
- **Skills Management**: Query and manage skills and their enabled status
- **Artifacts**: Access thread artifacts and generated files
- **Health Monitoring**: System health check endpoints

### Architecture

LangGraph-compatible requests are routed through nginx to this gateway.
This gateway provides runtime endpoints for agent runs plus custom endpoints for models, MCP configuration, skills, and artifacts.
        """,
        version="0.1.0",
        lifespan=lifespan,
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
        openapi_tags=[
            {
                "name": "models",
                "description": "Operations for querying available AI models and their configurations",
            },
            {
                "name": "mcp",
                "description": "Manage Model Context Protocol (MCP) server configurations",
            },
            {
                "name": "memory",
                "description": "Access and manage global memory data for personalized conversations",
            },
            {
                "name": "skills",
                "description": "Manage skills and their configurations",
            },
            {
                "name": "artifacts",
                "description": "Access and download thread artifacts and generated files",
            },
            {
                "name": "uploads",
                "description": "Upload and manage user files for threads",
            },
            {
                "name": "threads",
                "description": "Manage iDeer thread-local filesystem data",
            },
            {
                "name": "agents",
                "description": "Create and manage custom agents with per-agent config and prompts",
            },
            {
                "name": "suggestions",
                "description": "Generate follow-up question suggestions for conversations",
            },
            {
                "name": "channels",
                "description": "Manage IM channel integrations (Feishu, Slack, Telegram)",
            },
            {
                "name": "assistants-compat",
                "description": "LangGraph Platform-compatible assistants API (stub)",
            },
            {
                "name": "runs",
                "description": "LangGraph Platform-compatible runs lifecycle (create, stream, cancel)",
            },
            {
                "name": "health",
                "description": "Health check and system status endpoints",
            },
            {
                "name": "admin",
                "description": "Admin management APIs for users, departments, and system configuration",
            },
            {
                "name": "audit",
                "description": "Audit log query APIs for tracking key operations",
            },
            {
                "name": "tools",
                "description": "Tool management APIs for listing, testing, and configuring tools",
            },
            {
                "name": "workflows",
                "description": "Workflow management APIs for creating, running, and monitoring YAML-based workflows",
            },
            {
                "name": "visibility-applications",
                "description": "Unified approval workflow for resource visibility changes across all resource types",
            },
        ],
    )

    # --- Global exception handlers for structured error responses ---
    register_exception_handlers(app)

    # Auth: reject unauthenticated requests to non-public paths (fail-closed safety net)
    app.add_middleware(AuthMiddleware)

    # Bind and expose a trace ID on every HTTP response, including streaming
    # responses and errors.
    app.add_middleware(TraceMiddleware)

    # Pin one AppConfig snapshot per request, outside Trace/Auth so auth
    # helpers see the same snapshot as handlers. Added after TraceMiddleware
    # so it wraps AuthMiddleware (later additions are outermost).
    app.add_middleware(AppConfigSnapshotMiddleware)

    # Contributed management routes ask the same provider the tool path uses,
    # through a neutral ``bool | None`` answer. The host owns plugin-namespace
    # validation and the request-scoped provider; the handler only asks.
    setattr(app.state, EXTENSION_PLUGIN_AUTHZ_RESOLVER_KEY, _resolve_extension_plugin_management)
    setattr(app.state, EXTENSION_PLUGIN_AUTHZ_RESOLVER_ASYNC_KEY, _resolve_extension_plugin_management_async)

    def _resolve_extension_run_evidence_reader(request):
        """Bind evidence access to the principal stamped by AuthMiddleware."""
        principal = _extension_principal(request)
        auth = getattr(request.state, "auth", None)
        if principal is None or not principal.user_id or auth is None or not auth.has_permission("runs", "read"):
            raise PermissionError("run evidence requires an authenticated user with runs:read")
        factory = getattr(app.state, "run_evidence_reader_factory", None)
        if factory is None:
            return None
        return factory.for_principal(principal)

    setattr(app.state, RUN_EVIDENCE_READER_RESOLVER_KEY, _resolve_extension_run_evidence_reader)

    from deerflow_extension_api.agent_runs import AGENT_RUNS_RESOLVER_KEY

    def _resolve_extension_agent_runs(request):
        host = getattr(app.state, "agent_runs_host", None)
        return host.bind(request) if host is not None else None

    setattr(app.state, AGENT_RUNS_RESOLVER_KEY, _resolve_extension_agent_runs)

    # CSRF: Double Submit Cookie pattern for state-changing requests
    app.add_middleware(CSRFMiddleware)

    # CORS: the unified nginx endpoint is same-origin by default. Split-origin
    # browser clients must opt in with this explicit Gateway allowlist so CORS
    # and CSRF origin checks share the same source of truth.
    cors_origins = sorted(get_configured_cors_origins())
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=list(CORS_EXPOSED_HEADERS),
        )

    # Public, read-only operations-reviewed release publication.
    app.include_router(updates.router)

    # Include routers
    # Models API is mounted at /api/models
    from app.gateway.routers import managed_models

    app.include_router(managed_models.router)
    app.include_router(models.router)

    # UUID-first canonical Skill, Agent, and Workflow resources API
    app.include_router(resources.router)

    # KnowledgeBase management retrieval tests share the /api/resources prefix
    app.include_router(knowledge_tests.router)

    # Automations API is mounted at /api/automations
    app.include_router(automations.router)

    # Upstream /api/v1/admin/users writes only to legacy users.system_role and
    # does not sync users_ext (iDeer's authoritative RBAC table). Unmounted to
    # prevent split-brain; enterprise user management lives at /api/admin/users.

    # MCP API is mounted at /api/mcp
    app.include_router(capabilities.router)
    app.include_router(mcp.router)
    app.include_router(personal_mcp.router)

    # Thread-scoped durable MCP task API
    app.include_router(mcp_tasks.router)
    app.include_router(local_tasks.router)

    # Canonical connector identities (#123): owner-scoped, binding stays on the device
    app.include_router(connectors.router)
    app.include_router(desktop_artifacts.router)

    # Memory API is mounted at /api/memory
    app.include_router(memory.router)

    # Admin Skill Applications API is mounted at /api/admin/skill-applications
    app.include_router(admin_skill_applications.router)

    # Upstream v2.2.0: guarded skill evolution host APIs are mounted at /api/skills
    app.include_router(skill_mutations.router)

    # Read-only RAGFlow catalog for chat knowledge-scope selection.
    app.include_router(knowledge.router)

    # Artifacts API is mounted at /api/threads/{thread_id}/artifacts
    app.include_router(artifacts.router)

    # Uploads API is mounted at /api/threads/{thread_id}/uploads
    app.include_router(uploads.router)

    # Thread cleanup API is mounted at /api/threads/{thread_id}
    app.include_router(threads.router)

    # Projects API is mounted at /api/projects (v2.1.0 convergence). The
    # scheduled-tasks router stays at its local mount position below, and the
    # upstream agents/subagents routers are deliberately NOT mounted: local
    # baseline keeps agent management behind the enterprise experts entries
    # (ledger D4), so their API surface is not newly exposed by this merge.
    # Per-user activity feed (own prefix, so /api/threads/{thread_id} never captures it)
    app.include_router(thread_activity.router)
    app.include_router(projects.router)
    # Project document shelf API is mounted at /api/projects/{id}/documents
    app.include_router(project_documents.router)
    # Project conversation-files view is mounted at /api/projects/{id}/thread-files
    app.include_router(project_thread_files.router)
    # Trash API is mounted at /api/trash
    app.include_router(trash.router)
    # Suggestions API is mounted at /api/threads/{thread_id}/suggestions
    app.include_router(suggestions.router)

    # User-facing IM channel connection API is mounted at /api/channels
    app.include_router(channel_connections.router)

    # Channels API is mounted at /api/channels
    app.include_router(channels.router)

    # GitHub webhook receiver is mounted at /api/webhooks/github, feeding
    # inbound deliveries into the channel bus above. Fail-closed: the route is
    # only included when GITHUB_WEBHOOK_SECRET is set (or the explicit dev
    # opt-in DEER_FLOW_ALLOW_UNVERIFIED_GITHUB_WEBHOOKS=1 is present) — without
    # either the route stays absent (404) so a deployment with no secret cannot
    # accept forged deliveries. Authenticity itself is enforced per-request by
    # the router's HMAC verification.
    if github_webhooks.is_route_enabled():
        app.include_router(github_webhooks.router)

    # Device control-plane API is mounted at /api/devices.
    app.include_router(devices.router)

    # Assistants compatibility API (LangGraph Platform stub)
    app.include_router(assistants_compat.router)

    app.include_router(plugins.router)

    # Auth API is mounted at /api/v1/auth
    app.include_router(auth.router)
    app.include_router(user_preferences.router)
    app.include_router(im_notification_preferences.router)

    # Feedback API is mounted at /api/threads/{thread_id}/runs/{run_id}/feedback
    app.include_router(feedback.router)

    # Thread Runs API (LangGraph Platform-compatible runs lifecycle)
    app.include_router(thread_runs.router)

    # Durable subagent batch progress and control API
    app.include_router(subagent_batches.router)

    # Stateless Runs API (stream/wait without a pre-existing thread)
    app.include_router(runs.router)

    # Admin API is mounted at /api/admin
    app.include_router(admin.router)

    # Audit Logs API is mounted at /api/admin/audit-logs
    app.include_router(audit_logs.router)
    app.include_router(admin_knowledge.router)

    # Tools API is mounted at /api/tools
    app.include_router(tools.router)

    # Visibility Applications API is mounted at /api/visibility-applications
    app.include_router(visibility_applications.router)

    # Upstream convergence routers: the frontend entries that ship with the
    # merged tree call these, so mount them exactly like deerflow main does.
    app.include_router(features.router)

    # Upstream v2.1.0: the merged capabilities skills tab mounts the upstream
    # SkillGallery/SkillExportDialog, whose enable/export calls target
    # /api/skills/custom*. Mount the skills router so the shipped UI resolves
    # (AuthMiddleware + authz route permissions guard it like every router).
    app.include_router(skills.router)

    # Integrations API is mounted at /api/integrations
    app.include_router(integrations.router)

    # Scheduled Tasks API is mounted at /api/scheduled-tasks
    app.include_router(scheduled_tasks.router)

    # Input Polish API is mounted at /api/input-polish
    app.include_router(input_polish.router)

    @app.get("/health", tags=["health"])
    async def health_check() -> dict[str, str]:
        """Health check endpoint.

        Returns:
            Service health status information.
        """
        return {"status": "healthy", "service": "deer-flow-gateway"}

    @app.get("/health/ready", tags=["health"])
    async def readiness_check(request: Request, response: Response) -> dict[str, object]:
        """Readiness endpoint: 200 when the backends behind agent runs are reachable.

        Probes the ORM engine behind ``database:``, the effective LangGraph
        checkpointer/Store backend (legacy ``checkpointer:`` section, otherwise
        derived from ``database:``) and the stream bridge's Redis backend
        concurrently beneath one bounded deadline, and reports the sandbox
        provisioner's own ``/health`` without gating on it. Targets come from
        the startup snapshot recorded by ``langgraph_runtime`` (never
        hot-reloaded config), so orchestrators can gate on the gateway actually
        being ready rather than merely alive. Returns 503 with
        ``status: degraded`` when a gating probe fails or a startup target
        cannot be resolved; the provisioner verdict is informational because
        every replica shares one provisioner.

        On a 503 the summary adds ``failure_class`` to separate a missing
        startup snapshot or stream bridge (``startup_error``: the process
        never wired itself up, so fail-fast/repair beats retrying) from a
        configured backend that is currently unreachable
        (``degraded_dependency``). When the lifespan
        ``background_task_supervisor`` is present its ``error_count`` is
        surfaced as ``background_task_errors`` for observability only; it
        never changes the 200/503 verdict, which stays owned by the probes.
        Both fields are conditional so the pre-existing payload shape is
        unchanged when there is no failure to classify and no supervisor.
        """
        state = request.app.state
        checkpointer_config = getattr(state, READINESS_CHECKPOINTER_CONFIG_ATTR, None)
        stream_bridge = getattr(state, "stream_bridge", None)
        status_code, payload = await readiness_payload(
            checkpointer_config,
            stream_bridge=stream_bridge,
            provisioner_url=getattr(state, READINESS_PROVISIONER_URL_ATTR, None),
        )
        if status_code == 503:
            payload["failure_class"] = "startup_error" if checkpointer_config is None or stream_bridge is None else "degraded_dependency"
        supervisor = getattr(state, "background_task_supervisor", None)
        if supervisor is not None and hasattr(supervisor, "error_count"):
            payload["background_task_errors"] = int(supervisor.error_count)
        response.status_code = status_code
        return payload

    # Extension routes are deliberately mounted after every host route so a
    # plugin can never shadow a canonical Gateway endpoint.
    _configure_extensions(app)

    return app


# Create app instance for uvicorn
app = create_app()
