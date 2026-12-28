"""Regression anchors: knowledge capabilities must not block the event loop.

The retrieval-catalog handlers currently fail closed with HTTP 403 before any
IO; ``knowledge_capabilities`` is the router entry point that still loads the
custom agent's config to decide whether it may select a knowledge scope. That
read goes through the sync agent store — file IO on the ``file`` backend, a
sync SQLAlchemy round trip on the ``db`` backend — so it is offloaded via
``asyncio.to_thread``. If it regresses onto the event loop, the strict
Blockbuster gate raises ``BlockingError``.

The handler is driven end to end (not the scope helper) so the anchors fail if
the call site stops awaiting the offloaded load. ``@require_permission`` is
bypassed via ``__wrapped__``. Imports sit at module top so import-time IO runs
at collection, outside the gate.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine

from app.gateway.knowledge_scope_admission import RAGFLOW_KNOWLEDGE_SEARCH_PROVIDER
from app.gateway.routers import knowledge
from deerflow.community.ragflow import formatting as _ragflow_formatting  # noqa: F401
from deerflow.config.paths import get_paths
from deerflow.persistence.agents.model import AgentRow
from deerflow.persistence.agents.sql import SqlAgentStore
from deerflow.persistence.base import Base
from deerflow.runtime.user_context import get_effective_user_id

pytestmark = pytest.mark.asyncio

# The undecorated coroutine (``require_permission`` uses ``functools.wraps``).
_knowledge_capabilities = knowledge.knowledge_capabilities.__wrapped__

_AGENT = "kb-agent"


@pytest.fixture(autouse=True)
def _isolate_agent_store_config(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("DEER_FLOW_CONFIG_PATH", raising=False)
    monkeypatch.setenv("DEER_FLOW_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setenv("DEER_FLOW_HOME", str(tmp_path))
    monkeypatch.setattr("deerflow.config.app_config._legacy_config_candidates", lambda: ())
    monkeypatch.setattr("deerflow.config.paths._paths", None)


def _seed_file_agent() -> None:
    agent_dir = get_paths().user_agent_dir(get_effective_user_id(), _AGENT)
    agent_dir.mkdir(parents=True, exist_ok=True)
    (agent_dir / "config.yaml").write_text(f"name: {_AGENT}\ntool_groups: [knowledge]\n", encoding="utf-8")


def _seed_db_agent(tmp_path: Path) -> SqlAgentStore:
    url = f"sqlite:///{tmp_path}/agents.db"
    engine = create_engine(url)
    Base.metadata.create_all(engine, tables=[AgentRow.__table__])
    engine.dispose()
    store = SqlAgentStore(url)
    store.create(_AGENT, {"name": _AGENT, "tool_groups": ["knowledge"]}, None, user_id=get_effective_user_id())
    return store


@pytest.fixture(params=["file", "db"])
def seeded_agent_store(request, tmp_path: Path, monkeypatch) -> None:
    # Sync fixture: seeding runs before the loop starts, so only the handlers'
    # own IO is exercised on it.
    if request.param == "file":
        _seed_file_agent()
        return
    store = _seed_db_agent(tmp_path)
    monkeypatch.setattr("deerflow.persistence.agents.get_agent_store", lambda: store)


def _config() -> SimpleNamespace:
    tool = SimpleNamespace(
        use=RAGFLOW_KNOWLEDGE_SEARCH_PROVIDER,
        model_extra={
            "base_url": "http://ragflow.test",
            "api_key": "ragflow-secret",
            "timeout": 30,
            "datasets": ["dataset-1"],
        },
    )
    return SimpleNamespace(
        knowledge_base=SimpleNamespace(enabled=True, scope_selection_enabled=True),
        get_tool_config=lambda name: tool if name == "knowledge_search" else None,
    )


@pytest.mark.usefixtures("seeded_agent_store")
async def test_capabilities_handler_does_not_block_event_loop() -> None:
    capabilities = await _knowledge_capabilities(
        request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace())),
        agent_name=_AGENT,
        config=_config(),
    )

    # Assert only invariants that stay valid regardless of whether the
    # fail-closed scope_selection_enabled / catalog-operation convergence
    # (PR #239) has landed on the target branch.
    assert isinstance(capabilities["operations"], list)
    assert {"dataset_filter", "document_filter", "search", "sources"}.issubset(capabilities["operations"])
    assert isinstance(capabilities["scope_selection_enabled"], bool)


@pytest.mark.usefixtures("seeded_agent_store")
async def test_unknown_agent_is_not_found_without_blocking_event_loop() -> None:
    with pytest.raises(HTTPException) as exc_info:
        await _knowledge_capabilities(
            request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace())),
            agent_name="missing-agent",
            config=_config(),
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail == "Custom agent not found."
