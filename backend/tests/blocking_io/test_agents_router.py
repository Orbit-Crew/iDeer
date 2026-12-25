"""Regression anchors: the custom-agent router must not block the event loop.

The custom-agent handlers resolve the active store, access agent directories,
and may perform filesystem or database IO. Create/read/check/update/delete all
offload their complete blocking operations via ``asyncio.to_thread``; if any of
that work regresses onto the event loop, the strict Blockbuster gate raises
``BlockingError`` and these tests fail.

Imports live at module scope so the one-time FastAPI app construction (which
reads files while building OpenAPI schemas) happens at collection time, not on
the event loop under test. Test-side path resolution is itself offloaded with
``asyncio.to_thread`` (matching ``test_uploads_middleware``) so only the
handlers' own filesystem access is exercised on the loop.
"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

import pytest
from blockbuster import BlockingError
from fastapi import HTTPException

from app.gateway.routers import agents as agents_router
from app.gateway.routers.agents import (
    AgentCreateRequest,
    AgentPackage,
    AgentPackageAgent,
    AgentUpdateRequest,
    UserProfileUpdateRequest,
    check_agent_name,
    create_agent_endpoint,
    delete_agent,
    get_agent,
    get_user_profile,
    import_agent_package,
    list_agents,
    update_agent,
    update_user_profile,
)
from deerflow.config.agents_api_config import load_agents_api_config_from_dict
from deerflow.config.app_config import get_app_config, reset_app_config
from deerflow.config.extensions_config import reset_extensions_config
from deerflow.config.paths import get_paths
from deerflow.runtime.user_context import get_effective_user_id

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _isolate_agent_store_config(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("DEER_FLOW_CONFIG_PATH", raising=False)
    monkeypatch.setenv("DEER_FLOW_PROJECT_ROOT", str(tmp_path))
    monkeypatch.setattr("deerflow.config.app_config._legacy_config_candidates", lambda: ())


async def test_create_agent_does_not_block_event_loop(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DEER_FLOW_HOME", str(tmp_path))
    monkeypatch.setattr("deerflow.config.paths._paths", None)
    load_agents_api_config_from_dict({"enabled": True})
    try:
        response = await create_agent_endpoint(AgentCreateRequest(name="loop-make-agent", soul="You are a test agent."))
        assert response is not None

        user_id = get_effective_user_id()
        # test-side check (resolution offloaded; not exercised on the loop)
        agent_dir = await asyncio.to_thread(get_paths().user_agent_dir, user_id, "loop-make-agent")
        assert await asyncio.to_thread((agent_dir / "config.yaml").exists)
    finally:
        load_agents_api_config_from_dict({})


async def test_delete_agent_does_not_block_event_loop(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DEER_FLOW_HOME", str(tmp_path))
    monkeypatch.setattr("deerflow.config.paths._paths", None)
    load_agents_api_config_from_dict({"enabled": True})
    try:
        user_id = get_effective_user_id()
        user_id = get_effective_user_id()
        # test-side seeding (resolution offloaded; not exercised on the loop)
        agent_dir = await asyncio.to_thread(get_paths().user_agent_dir, user_id, "loop-test-agent")
        await asyncio.to_thread(agent_dir.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread((agent_dir / "config.yaml").write_text, "name: loop-test-agent\n", encoding="utf-8")

        await delete_agent("loop-test-agent")

        assert not await asyncio.to_thread(agent_dir.exists)
    finally:
        load_agents_api_config_from_dict({})


async def test_read_endpoints_do_not_block_event_loop(tmp_path: Path, monkeypatch) -> None:
    # list/get/check read through the sync agent store; on the db backend each is
    # a DB round trip. They must offload via asyncio.to_thread, or the strict
    # Blockbuster gate raises BlockingError here (finding: reads on the loop).
    monkeypatch.setenv("DEER_FLOW_HOME", str(tmp_path))
    monkeypatch.setattr("deerflow.config.paths._paths", None)
    load_agents_api_config_from_dict({"enabled": True})
    try:
        await create_agent_endpoint(AgentCreateRequest(name="loop-read-agent", soul="You are a test agent."))

        listed = await list_agents()
        assert any(a.name == "loop-read-agent" for a in listed.agents)

        got = await get_agent("loop-read-agent")
        assert got.name == "loop-read-agent"

        check = await check_agent_name("loop-read-agent")
        assert check["available"] is False
        assert (await check_agent_name("never-created-agent"))["available"] is True
    finally:
        load_agents_api_config_from_dict({})


async def test_update_agent_does_not_block_event_loop(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DEER_FLOW_HOME", str(tmp_path))
    monkeypatch.setattr("deerflow.config.paths._paths", None)
    load_agents_api_config_from_dict({"enabled": True})
    try:
        await create_agent_endpoint(AgentCreateRequest(name="loop-update-agent", soul="Original soul"))

        response = await update_agent("loop-update-agent", AgentUpdateRequest(description="Updated description"))

        assert response.description == "Updated description"
    finally:
        load_agents_api_config_from_dict({})


async def test_user_profile_endpoints_do_not_block_event_loop(tmp_path: Path, monkeypatch) -> None:
    # GET stats and reads USER.md, PUT creates the user bucket and writes it.
    # Every other handler in this router offloads its filesystem work; these
    # two ran it on the loop, so the strict gate raises BlockingError here.
    monkeypatch.setenv("DEER_FLOW_HOME", str(tmp_path))
    monkeypatch.setattr("deerflow.config.paths._paths", None)
    load_agents_api_config_from_dict({"enabled": True})
    try:
        # Missing profile: the existence check must not block either.
        assert (await get_user_profile()).content is None

        saved = await update_user_profile(UserProfileUpdateRequest(content="I prefer terse answers.\n"))
        assert saved.content == "I prefer terse answers.\n"

        assert (await get_user_profile()).content == "I prefer terse answers."

        # test-side check (resolution offloaded; not exercised on the loop)
        user_md = await asyncio.to_thread(get_paths().user_md_file, get_effective_user_id())
        assert await asyncio.to_thread(user_md.read_text, encoding="utf-8") == "I prefer terse answers.\n"
    finally:
        load_agents_api_config_from_dict({})


async def test_model_validation_offloads_config_read(tmp_path: Path, monkeypatch) -> None:
    """create/import/update must offload _validate_model_exists -> get_app_config()."""
    config_path = tmp_path / "config.yaml"
    extensions_path = tmp_path / "extensions_config.json"

    def _write_configs() -> None:
        config_path.write_text(
            """sandbox:
  use: deerflow.sandbox.local:LocalSandboxProvider
models:
  - name: configured-model
    model: gpt-4
    use: langchain_openai:ChatOpenAI
""",
            encoding="utf-8",
        )
        extensions_path.write_text(json.dumps({"mcpServers": {}, "skills": {}}), encoding="utf-8")

    await asyncio.to_thread(_write_configs)
    monkeypatch.setenv("DEER_FLOW_HOME", str(tmp_path))
    monkeypatch.setenv("DEER_FLOW_CONFIG_PATH", str(config_path))
    monkeypatch.setenv("DEER_FLOW_EXTENSIONS_CONFIG_PATH", str(extensions_path))
    monkeypatch.setattr("deerflow.config.paths._paths", None)
    reset_app_config()
    reset_extensions_config()
    await asyncio.to_thread(get_app_config)
    load_agents_api_config_from_dict({"enabled": True})

    loop_thread = threading.get_ident()
    validation_threads: list[int] = []
    real_validate = agents_router._validate_model_exists

    def spy_validate(model: str | None) -> None:
        validation_threads.append(threading.get_ident())
        return real_validate(model)

    monkeypatch.setattr(agents_router, "_validate_model_exists", spy_validate)
    try:
        with pytest.raises(BlockingError):
            get_app_config()

        created = await create_agent_endpoint(AgentCreateRequest(name="model-create-agent", model="configured-model", soul="hi"))
        assert created.model == "configured-model"

        updated = await update_agent("model-create-agent", AgentUpdateRequest(model="configured-model"))
        assert updated.model == "configured-model"

        imported = await import_agent_package(
            AgentPackage(
                format="deerflow.custom-agent",
                version=1,
                agent=AgentPackageAgent(name="model-import-agent", model="configured-model", soul="hi"),
            )
        )
        assert imported.model == "configured-model"

        with pytest.raises(HTTPException) as exc_info:
            await create_agent_endpoint(AgentCreateRequest(name="bad-model-agent", model="missing-model"))
        assert exc_info.value.status_code == 422

        assert len(validation_threads) == 4
        assert all(tid != loop_thread for tid in validation_threads)
    finally:
        load_agents_api_config_from_dict({})
        reset_app_config()
        reset_extensions_config()
