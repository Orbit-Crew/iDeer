"""Fast real ``create_app()`` router / middleware / DI wiring smoke test.

Real Gateway app on an isolated ``DEER_FLOW_HOME`` (SQLite; no PG/Redis/LLM),
pinning the mount surface and DI factories narrower router tests cannot see.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from deerflow_extension_api import EXTENSION_PLUGIN_AUTHZ_RESOLVER_ASYNC_KEY, EXTENSION_PLUGIN_AUTHZ_RESOLVER_KEY, EXTENSION_PRINCIPAL_RESOLVER_KEY, RUN_EVIDENCE_READER_RESOLVER_KEY
from deerflow_extension_api.agent_runs import AGENT_RUNS_RESOLVER_KEY
from fastapi import FastAPI, HTTPException

pytestmark = pytest.mark.no_auto_user

# One representative route per unconditional router in create_app().
_EXPECTED_ROUTES: dict[str, str] = {
    "updates": "/updates/{document_path:path}",
    "managed_models": "/api/managed-models",
    "models": "/api/models",
    "resources": "/api/resources",
    "knowledge_tests": "/api/resources/{resource_id}/evaluation-policy",
    "automations": "/api/automations/templates",
    "capabilities": "/api/capabilities/catalog",
    "mcp": "/api/mcp/config",
    "personal_mcp": "/api/mcp/personal/config/servers",
    "mcp_tasks": "/api/threads/{thread_id}/mcp-tasks/{task_id}",
    "local_tasks": "/api/threads/{thread_id}/local-tasks",
    "connectors": "/api/connectors/{connector_id}",
    "desktop_artifacts": "/api/threads/{thread_id}/artifacts/grant",
    "memory": "/api/memory",
    "admin_skill_applications": "/api/admin/skill-applications",
    "skill_mutations": "/api/skill-mutations/operations",
    "knowledge": "/api/knowledge/capabilities",
    "artifacts": "/api/threads/{thread_id}/artifacts/{path:path}",
    "uploads": "/api/threads/{thread_id}/uploads",
    "threads": "/api/threads",
    "thread_activity": "/api/thread-activity",
    "projects": "/api/projects",
    "project_documents": "/api/projects/{project_id}/documents/from-thread",
    "project_thread_files": "/api/projects/{project_id}/thread-files",
    "trash": "/api/trash/documents",
    "suggestions": "/api/threads/{thread_id}/suggestions",
    "channel_connections": "/api/channels/providers",
    "channels": "/api/channels/{name}/restart",
    "devices": "/api/devices/login/start",
    "assistants_compat": "/api/assistants/search",
    "plugins": "/api/plugins",
    "auth": "/api/v1/auth/register",
    "user_preferences": "/api/v1/auth/preferences",
    "im_notification_preferences": "/api/channels/notification-preferences",
    "feedback": "/api/threads/{thread_id}/runs/{run_id}/feedback",
    "thread_runs": "/api/threads/{thread_id}/runs",
    "subagent_batches": "/api/threads/{thread_id}/subagent-batches/{batch_id}",
    "runs": "/api/runs/stream",
    "admin": "/api/admin/stats",
    "audit_logs": "/api/admin/audit-logs/{log_id}",
    "admin_knowledge": "/api/admin/knowledge/reconciliation/run",
    "tools": "/api/tools",
    "visibility_applications": "/api/visibility-applications",
    "features": "/api/features",
    "skills": "/api/skills",
    "integrations": "/api/integrations/lark/status",
    "scheduled_tasks": "/api/scheduled-tasks",
    "input_polish": "/api/input-polish",
}

_GITHUB_ROUTE = "/api/webhooks/github"
_RESOLVER_KEYS = (
    EXTENSION_PRINCIPAL_RESOLVER_KEY,
    EXTENSION_PLUGIN_AUTHZ_RESOLVER_KEY,
    EXTENSION_PLUGIN_AUTHZ_RESOLVER_ASYNC_KEY,
    RUN_EVIDENCE_READER_RESOLVER_KEY,
    AGENT_RUNS_RESOLVER_KEY,
)
# deps getter name -> app.state attribute it requires.
_DI_FACTORIES = {
    "get_stream_bridge": "stream_bridge",
    "get_run_manager": "run_manager",
    "get_checkpointer": "checkpointer",
    "get_run_event_store": "run_event_store",
    "get_feedback_repo": "feedback_repo",
    "get_run_store": "run_store",
    "get_project_repo": "project_repo",
    "get_project_document_repo": "project_document_repo",
}


def _build_app(home: Path, monkeypatch: pytest.MonkeyPatch, *, github_enabled: bool) -> FastAPI:
    """Rebuild ``create_app()`` over the staged home with the given webhook gate."""
    from _gateway_e2e_env import reset_process_singletons

    reset_process_singletons(monkeypatch)
    monkeypatch.delenv("GITHUB_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("DEER_FLOW_ALLOW_UNVERIFIED_GITHUB_WEBHOOKS", raising=False)
    if github_enabled:
        monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "smoke-test-secret")

    from deerflow.config import app_config as app_config_module

    cfg = app_config_module.get_app_config()
    cfg.database.sqlite_dir = str(home / "db")

    from app.gateway.app import create_app

    return create_app()


def test_create_app_mounts_all_expected_routers(isolated_deer_flow_home, monkeypatch) -> None:
    assert len(_EXPECTED_ROUTES) == 48, "expected-router inventory drifted from track-a-surgery §3.1"

    from _gateway_e2e_env import preserve_process_config_singletons

    preserve_process_config_singletons(monkeypatch)
    app = _build_app(isolated_deer_flow_home, monkeypatch, github_enabled=False)
    paths = {route.path for route in app.routes}
    missing = {name: path for name, path in _EXPECTED_ROUTES.items() if path not in paths}
    assert not missing, f"create_app() is missing routers: {missing}"
    assert {"/health", "/health/ready"} <= paths, "health routes missing"
    assert _GITHUB_ROUTE not in paths, "github_webhooks must be fail-closed when no secret is set"

    enabled = _build_app(isolated_deer_flow_home, monkeypatch, github_enabled=True)
    assert _GITHUB_ROUTE in {route.path for route in enabled.routes}, "github_webhooks must mount when enabled"


def test_create_app_installs_core_middleware_and_extension_resolvers(isolated_app) -> None:
    installed = {middleware.cls.__name__ for middleware in isolated_app.user_middleware}
    assert {"AuthMiddleware", "TraceMiddleware", "CSRFMiddleware"} <= installed, f"missing core middleware: {installed}"

    for key in _RESOLVER_KEYS:
        assert getattr(isolated_app.state, key, None) is not None, f"extension resolver not installed: {key}"


@pytest.mark.asyncio
async def test_langgraph_runtime_sqlite_wires_all_required_di_factories(isolated_app, isolated_deer_flow_home) -> None:
    from app.gateway import deps
    from deerflow.config import app_config as app_config_module

    cfg = app_config_module.get_app_config()
    assert cfg.database.backend == "sqlite", f"smoke test needs SQLite, got {cfg.database.backend}"

    async with deps.langgraph_runtime(isolated_app, cfg):
        request = SimpleNamespace(app=isolated_app)
        for getter_name, attr in _DI_FACTORIES.items():
            value = getattr(deps, getter_name)(request)
            assert value is not None, f"{getter_name}() returned None (app.state.{attr})"

        # Each factory must fail closed (503) once its binding is unset.
        for getter_name, attr in _DI_FACTORIES.items():
            saved = getattr(isolated_app.state, attr)
            delattr(isolated_app.state, attr)
            try:
                with pytest.raises(HTTPException) as exc_info:
                    getattr(deps, getter_name)(request)
                assert exc_info.value.status_code == 503, f"{getter_name}() must fail closed with 503"
            finally:
                setattr(isolated_app.state, attr, saved)


_BACKEND_DIR = Path(__file__).resolve().parents[2]


def _run_probe(source: str) -> subprocess.CompletedProcess[str]:
    """Run ``source`` in a fresh interpreter so import order cannot mask side effects."""
    return subprocess.run(
        [sys.executable, "-c", source],
        capture_output=True,
        text=True,
        cwd=_BACKEND_DIR,
        timeout=120,
    )


def test_clean_subprocess_imports_executor_middleware_and_gateway_together() -> None:
    """The real executor, limit middleware and gateway must import jointly.

    A fresh subprocess has no ``sys.modules`` mocks (unlike the pytest
    process), so a circular import between ``deerflow.subagents.executor``
    and ``SubagentLimitMiddleware`` would surface here even if the test
    process masked it.
    """
    probe = "\n".join(
        [
            "import deerflow.subagents.executor as executor",
            "from deerflow.agents.middlewares.subagent_limit_middleware import SubagentLimitMiddleware",
            "from app.gateway.app import create_app",
            "from fastapi import FastAPI",
            "from pathlib import Path",
            "assert Path(executor.__file__).name == 'executor.py', 'executor is not the real module'",
            "assert executor.MAX_CONCURRENT_SUBAGENTS == 3",
            "assert isinstance(SubagentLimitMiddleware, type), 'SubagentLimitMiddleware did not import as a class'",
            "assert callable(create_app), 'create_app is not callable'",
            "app = create_app()",
            "assert isinstance(app, FastAPI), 'create_app() did not return a FastAPI app'",
        ]
    )
    result = _run_probe(probe)
    assert result.returncode == 0, result.stderr
