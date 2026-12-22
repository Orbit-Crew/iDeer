"""Direct LangGraph Run preparation for UUID-addressed canonical Agents."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.agentplatform.audit_model  # noqa: F401 - register audit_logs
import app.agentplatform.rbac_models  # noqa: F401 - register users_ext for audit FK
import deerflow.persistence.models  # noqa: F401
from app.agentplatform.audit_model import AuditLog
from app.agentplatform.rbac_models import UserModel
from app.agentplatform.resource_models import Resource, RunResourceSnapshot
from app.agentplatform.resources.publisher import ResourcePublisher
from app.agentplatform.resources.run_skill_views import view_path, view_root
from app.agentplatform.resources.runtime import CanonicalResourceLoader, ResourceRuntimeError
from app.agentplatform.resources.service import ResourceAction, ResourceActor, ResourceService
from app.agentplatform.resources.storage import ResourceStorage
from app.gateway.canonical_agent_run_preparation import prepare_canonical_agent_run
from app.gateway.routers.assistants_compat import _list_canonical_assistants
from deerflow.persistence.base import Base


@pytest_asyncio.fixture
async def session_factory(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'canonical-run.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


def _actor(user_id: str) -> ResourceActor:
    return ResourceActor(
        user_id=user_id,
        department_id="dept-a",
        role="user",
        permissions=frozenset({ResourceAction.READ, ResourceAction.USE, ResourceAction.WRITE}),
    )


@pytest.mark.asyncio
async def test_prepare_canonical_agent_run_freezes_visible_version_and_hides_private_resource(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    visible_run_id = str(uuid.uuid4())
    hidden_run_id = str(uuid.uuid4())
    source = tmp_path / "agent-source"
    source.mkdir()
    (source / "config.yaml").write_text("name: canonical-agent\n")
    (source / "SOUL.md").write_text("frozen soul\n")
    async with session_factory() as session:
        session.add_all(
            [
                UserModel(id="owner", username="owner@test.com", role="user", department_id=None, disabled=False),
                UserModel(id="runner", username="runner@test.com", role="user", department_id=None, disabled=False),
            ]
        )
        await session.commit()
        service = ResourceService(session, _actor("owner"))
        resource = await service.create_resource(
            resource_type="agent",
            slug="canonical-agent",
            display_name="Canonical Agent",
            storage_kind="filesystem",
        )
        await session.commit()
        publisher = ResourcePublisher(service, ResourceStorage(tmp_path))
        draft = await publisher.save_filesystem_draft(resource.id, source_dir=source, expected_revision=0)
        await publisher.publish_filesystem(resource.id, expected_draft_revision=draft.revision, scan_result={})
        resource.visibility = "public"
        await session.commit()
        resource_id = resource.id

    monkeypatch.setattr("deerflow.persistence.engine.get_session_factory", lambda: session_factory)
    monkeypatch.setattr("app.gateway.audit.get_session_factory", lambda: session_factory)
    monkeypatch.setattr("deerflow.config.paths.get_paths", lambda: SimpleNamespace(base_dir=tmp_path))
    request = SimpleNamespace(state=SimpleNamespace(user=SimpleNamespace(id="runner")))

    factory = await prepare_canonical_agent_run(resource_id, request, visible_run_id)

    assert callable(factory)
    assistants = await _list_canonical_assistants(request)
    assert [(item.assistant_id, item.name) for item in assistants] == [(resource_id, "Canonical Agent")]
    async with session_factory() as session:
        snapshots = list((await session.execute(select(RunResourceSnapshot).where(RunResourceSnapshot.run_id == visible_run_id))).scalars())
        assert [(item.resource_id, item.version) for item in snapshots] == [(resource_id, 1)]

    rejected_run_id = str(uuid.uuid4())
    with pytest.raises(HTTPException) as rejected_info:
        await prepare_canonical_agent_run(
            resource_id,
            request,
            rejected_run_id,
            preferred_skill="academic-paper-review",
            diagnostic_context={
                "task_id": "academic-paper-review",
                "context_source": "scenario_binding",
            },
            thread_id="thread-123",
        )
    assert rejected_info.value.status_code == 409
    assert rejected_info.value.detail == {
        "code": "skill_outside_agent_closure",
        "message": "The selected Skill is not available to the current Expert.",
        "agent": {"resource_id": resource_id, "slug": "canonical-agent"},
        "requested_skill": "academic-paper-review",
        "available_skills": [],
        "context_source": "scenario_binding",
    }
    async with session_factory() as session:
        audit = (await session.execute(select(AuditLog).where(AuditLog.action == "run_preparation_rejected"))).scalar_one()
        assert audit.detail is not None
        assert '"thread_id": "thread-123"' in audit.detail
        assert '"run_attempt_id": "' in audit.detail
        assert '"task_id": "academic-paper-review"' in audit.detail
        assert "message" not in audit.detail

    original_skill_loader = CanonicalResourceLoader.load_agent_skill_definitions

    async def fail_skill_loading(*_args: object, **_kwargs: object) -> list[object]:
        raise ResourceRuntimeError("skill view preparation failed")

    monkeypatch.setattr(CanonicalResourceLoader, "load_agent_skill_definitions", fail_skill_loading)
    with pytest.raises(HTTPException) as failed_info:
        await prepare_canonical_agent_run(resource_id, request, hidden_run_id)
    assert failed_info.value.status_code == 409
    async with session_factory() as session:
        failed = list((await session.execute(select(RunResourceSnapshot).where(RunResourceSnapshot.run_id == hidden_run_id))).scalars())
        assert failed == []
    monkeypatch.setattr(
        CanonicalResourceLoader,
        "load_agent_skill_definitions",
        original_skill_loader,
    )

    async with session_factory() as session:
        resource = await session.get(Resource, resource_id)
        assert resource is not None
        resource.visibility = "private"
        await session.commit()

    with pytest.raises(HTTPException) as exc_info:
        await prepare_canonical_agent_run(resource_id, request, hidden_run_id)
    assert exc_info.value.status_code == 404
    async with session_factory() as session:
        hidden = list((await session.execute(select(RunResourceSnapshot).where(RunResourceSnapshot.run_id == hidden_run_id))).scalars())
        assert hidden == []


@pytest.mark.asyncio
async def test_prepare_compensates_prepared_state_when_factory_build_fails(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A post-commit failure discards this run's snapshot rows and prepared view.

    Unified compensation (item 10 T2): view creation and the snapshot commit
    succeed, then the factory build raises. The failing run's view, staging
    directories and committed snapshot rows must not survive, while another
    run's committed snapshot and prepared view stay untouched. The original
    (unmapped) error must propagate unchanged.
    """

    failing_run_id = str(uuid.uuid4())
    prior_run_id = str(uuid.uuid4())
    source = tmp_path / "agent-source"
    source.mkdir()
    (source / "config.yaml").write_text("name: canonical-agent\n")
    (source / "SOUL.md").write_text("frozen soul\n")
    async with session_factory() as session:
        session.add_all(
            [
                UserModel(id="owner", username="owner@test.com", role="user", department_id=None, disabled=False),
                UserModel(id="runner", username="runner@test.com", role="user", department_id=None, disabled=False),
            ]
        )
        await session.commit()
        service = ResourceService(session, _actor("owner"))
        resource = await service.create_resource(
            resource_type="agent",
            slug="canonical-agent",
            display_name="Canonical Agent",
            storage_kind="filesystem",
        )
        await session.commit()
        publisher = ResourcePublisher(service, ResourceStorage(tmp_path))
        draft = await publisher.save_filesystem_draft(resource.id, source_dir=source, expected_revision=0)
        await publisher.publish_filesystem(resource.id, expected_draft_revision=draft.revision, scan_result={})
        resource.visibility = "public"
        await session.commit()
        resource_id = resource.id
        # A prior run's committed snapshot must survive the failed preparation.
        session.add(
            RunResourceSnapshot(
                id=str(uuid.uuid4()),
                run_id=prior_run_id,
                root_resource_id=resource.id,
                resource_id=resource.id,
                version=1,
                content_hash="0" * 64,
                authz_revision=1,
            )
        )
        await session.commit()

    prior_view = view_path(tmp_path, prior_run_id)
    prior_view.mkdir(parents=True)
    (prior_view / "SKILL.md").write_text("# prior run\n")

    monkeypatch.setattr("deerflow.persistence.engine.get_session_factory", lambda: session_factory)
    monkeypatch.setattr("app.gateway.audit.get_session_factory", lambda: session_factory)
    monkeypatch.setattr("deerflow.config.paths.get_paths", lambda: SimpleNamespace(base_dir=tmp_path))
    request = SimpleNamespace(state=SimpleNamespace(user=SimpleNamespace(id="runner")))

    observed: dict[str, object] = {}

    def fail_factory_build(*_args: object, **_kwargs: object):
        # Observation point: the view really exists at failure time (it was
        # created before the commit), and staging was already replaced
        # atomically by ``os.replace``.
        observed["view_existed"] = view_path(tmp_path, failing_run_id).exists()
        observed["staging_existed"] = any(view_root(tmp_path).glob(f".{failing_run_id}-*"))
        raise RuntimeError("post-commit boom")

    monkeypatch.setattr("app.agentplatform.runtime_adapter.build_canonical_agent_factory", fail_factory_build)

    with pytest.raises(RuntimeError, match="post-commit boom"):
        await prepare_canonical_agent_run(resource_id, request, failing_run_id)

    assert observed == {"view_existed": True, "staging_existed": False}
    # Compensation removed exactly this run's prepared state.
    assert not view_path(tmp_path, failing_run_id).exists()
    assert not any(view_root(tmp_path).glob(f".{failing_run_id}-*"))
    async with session_factory() as session:
        failed_snapshots = list((await session.execute(select(RunResourceSnapshot).where(RunResourceSnapshot.run_id == failing_run_id))).scalars())
        prior_snapshots = list((await session.execute(select(RunResourceSnapshot).where(RunResourceSnapshot.run_id == prior_run_id))).scalars())
    assert failed_snapshots == []
    assert len(prior_snapshots) == 1
    # The prior run's prepared view is untouched.
    assert prior_view.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("capability", ["local.mcp.fs.read_file", "local.files.write"])
async def test_canonical_mcp_dispatch_nests_tool_arguments_for_local_runtime(
    capability: str,
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from agentplatform_extension.evidence import (
        AuthorizationContext,
        RunEvidenceBinding,
        bind_run_evidence,
        bind_tool_call_evidence,
        current_run_evidence,
    )

    from app.device_control.broker import TaskStatus

    run_id = str(uuid.uuid4())
    source = tmp_path / "mcp-agent-source"
    source.mkdir()
    (source / "config.yaml").write_text("name: canonical-mcp-agent\n")
    (source / "SOUL.md").write_text("read the requested local file\n")
    async with session_factory() as session:
        session.add(
            UserModel(
                id="runner",
                username="runner@test.com",
                role="user",
                department_id=None,
                disabled=False,
            )
        )
        await session.commit()
        service = ResourceService(session, _actor("runner"))
        resource = await service.create_resource(
            resource_type="agent",
            slug="canonical-mcp-agent",
            display_name="Canonical MCP Agent",
            storage_kind="filesystem",
        )
        await session.commit()
        publisher = ResourcePublisher(service, ResourceStorage(tmp_path))
        draft = await publisher.save_filesystem_draft(resource.id, source_dir=source, expected_revision=0)
        await publisher.publish_filesystem(resource.id, expected_draft_revision=draft.revision, scan_result={})
        resource_id = resource.id

    monkeypatch.setattr("deerflow.persistence.engine.get_session_factory", lambda: session_factory)
    monkeypatch.setattr("deerflow.config.paths.get_paths", lambda: SimpleNamespace(base_dir=tmp_path))

    sent = []
    device_receipt = {
        "capability": capability,
        "status": "completed",
        "request_hash": "a" * 64,
        "result_hash": "b" * 64,
        "policy_version": "runtime-default",
        "consent_decision": "allow",
        "run_id": run_id,
        "task_id": "task-1",
        "runtime_version": "test",
    }

    class FakeBroker:
        connections = {"device-1": SimpleNamespace(tasks_allowed=True, owner_id="runner", capabilities=frozenset({capability}))}

        async def send_task(self, **kwargs):
            sent.append(kwargs)
            return SimpleNamespace(
                status=TaskStatus.COMPLETED,
                result={"status": "completed"},
                receipt=device_receipt,
                tool_call_id="call-1",
            )

        def get_task(self, _task_id):
            raise AssertionError("completed task should not be polled")

    monkeypatch.setattr("app.device_control.broker.get_device_broker", lambda: FakeBroker())
    prepared = {}

    def capture_factory(*_args, **kwargs):
        prepared.update(kwargs)
        return lambda *_factory_args, **_factory_kwargs: object()

    monkeypatch.setattr("app.agentplatform.runtime_adapter.build_canonical_agent_factory", capture_factory)
    request = SimpleNamespace(state=SimpleNamespace(user=SimpleNamespace(id="runner")))
    await prepare_canonical_agent_run(
        resource_id,
        request,
        run_id,
        thread_id="original-thread",
        diagnostic_context={
            **({"local_workspace_root": "/workspace/00000000-0000-0000-0000-000000000102"} if capability == "local.files.write" else {}),
            "local_device_id": "device-1",
            "local_authorization": {
                key: [capability]
                for key in (
                    "agent_capabilities",
                    "caller_capabilities",
                    "device_capabilities",
                    "local_policy_capabilities",
                    "workflow_capabilities",
                    "platform_capabilities",
                )
            },
        },
    )

    executor = prepared["local_tool_executor"]
    binding = RunEvidenceBinding(
        snapshots=(),
        authorization=AuthorizationContext(
            caller_user_id="runner",
            effective_agent_id=resource_id,
            policy_revision="runtime-default",
        ),
        run_id=run_id,
    )
    with bind_run_evidence(binding), bind_tool_call_evidence("call-1"):
        await executor.sender("device-1", capability, {"path": "marker.txt", "run_id": "forged-run", "tool_call_id": "forged-call"})
        evidence = current_run_evidence()

    assert sent[0]["payload_extra"]["arguments"] == {"path": "marker.txt"}
    assert sent[0]["tool_call_id"] == "call-1"
    assert sent[0]["run_id"] == run_id
    assert sent[0]["payload_extra"]["thread_id"] == "original-thread"
    if capability == "local.files.write":
        assert sent[0]["expires_in"].total_seconds() == 305
    assert evidence is not None
    local_receipts = [item.get("local_execution_receipt") for item in evidence.tool_receipts if item.get("receipt_kind") == "tool"]
    assert any(item and item.get("capability") == capability and item.get("status") == "completed" and item.get("task_id") == "task-1" for item in local_receipts)


@pytest.mark.asyncio
async def test_prepare_canonical_agent_run_maps_preferred_skill_to_requested_skill_name(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D2: the closure-selected preferred Skill reaches FrozenAgentInputs.

    The prompt hint must name the frozen Skill's actual frontmatter name (the
    run-view alias), not a raw resource id or a mismatched slug, and an
    unselected run must carry no requested skill.
    """
    from app.agentplatform.resource_models import ResourceDependency

    skill_source = tmp_path / "data-report-source"
    skill_source.mkdir()
    (skill_source / "SKILL.md").write_text(
        "---\nname: data-report\ndescription: Render a data report\n---\n\n# Data report\n",
        encoding="utf-8",
    )
    agent_source = tmp_path / "data-analysis-source"
    agent_source.mkdir()
    (agent_source / "config.yaml").write_text("name: data-analysis\n", encoding="utf-8")
    (agent_source / "SOUL.md").write_text("frozen soul\n", encoding="utf-8")

    async with session_factory() as session:
        session.add_all(
            [
                UserModel(id="owner", username="owner@test.com", role="user", department_id=None, disabled=False),
                UserModel(id="runner", username="runner@test.com", role="user", department_id=None, disabled=False),
            ]
        )
        await session.commit()
        service = ResourceService(session, _actor("owner"))
        publisher = ResourcePublisher(service, ResourceStorage(tmp_path))
        # The slug is the task_entry id used by the UI; the frozen skill name
        # comes from SKILL.md frontmatter and is what the prompt must show.
        skill = await service.create_resource(resource_type="skill", slug="report-task", display_name="数据分析报告", storage_kind="filesystem")
        await session.commit()
        draft = await publisher.save_filesystem_draft(skill.id, source_dir=skill_source, expected_revision=0)
        await publisher.publish_filesystem(skill.id, expected_draft_revision=draft.revision, scan_result={})
        agent = await service.create_resource(resource_type="agent", slug="data-analysis", display_name="Data Analysis", storage_kind="filesystem")
        await session.commit()
        draft = await publisher.save_filesystem_draft(agent.id, source_dir=agent_source, expected_revision=0)
        await publisher.publish_filesystem(agent.id, expected_draft_revision=draft.revision, scan_result={})
        session.add(ResourceDependency(id=str(uuid.uuid4()), source_resource_id=agent.id, target_resource_id=skill.id))
        skill.visibility = "public"
        agent.visibility = "public"
        await session.commit()
        agent_id, skill_id = agent.id, skill.id

    monkeypatch.setattr("deerflow.persistence.engine.get_session_factory", lambda: session_factory)
    monkeypatch.setattr("app.gateway.audit.get_session_factory", lambda: session_factory)
    monkeypatch.setattr("deerflow.config.paths.get_paths", lambda: SimpleNamespace(base_dir=tmp_path))
    captured: list[dict[str, object]] = []

    def capture_factory(definition, skills, **kwargs):
        captured.append({"definition": definition, "skills": skills, **kwargs})
        return lambda *_args, **_kwargs: object()

    monkeypatch.setattr("app.agentplatform.runtime_adapter.build_canonical_agent_factory", capture_factory)
    request = SimpleNamespace(state=SimpleNamespace(user=SimpleNamespace(id="runner")))

    selected_run = str(uuid.uuid4())
    await prepare_canonical_agent_run(agent_id, request, selected_run, preferred_skill="report-task", thread_id="thread-1")

    assert captured[-1]["requested_skill_name"] == "data-report"
    assert [value.name for value in captured[-1]["skills"]] == ["data-report"]
    async with session_factory() as session:
        snapshot = (
            await session.execute(
                select(RunResourceSnapshot).where(
                    RunResourceSnapshot.run_id == selected_run,
                    RunResourceSnapshot.resource_id == skill_id,
                )
            )
        ).scalar_one()
        assert snapshot.selection_role == "preferred"

    unselected_run = str(uuid.uuid4())
    await prepare_canonical_agent_run(agent_id, request, unselected_run, thread_id="thread-1")
    assert captured[-1]["requested_skill_name"] is None


@pytest.mark.asyncio
async def test_prepare_canonical_agent_run_filters_internet_skills_offline(
    session_factory: async_sessionmaker[AsyncSession],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent_source = tmp_path / "agent-source"
    agent_source.mkdir()
    (agent_source / "config.yaml").write_text("name: offline-agent\n", encoding="utf-8")
    (agent_source / "SOUL.md").write_text("frozen soul\n", encoding="utf-8")
    skill_sources = {
        "local-skill": "---\nname: local-skill\ndescription: Works offline\n---\n",
        "image-generation": "---\nname: image-generation\ndescription: Needs internet\nrequires-internet: true\n---\n",
    }
    async with session_factory() as session:
        session.add_all(
            [
                UserModel(id="owner", username="owner@test.com", role="user", department_id=None, disabled=False),
                UserModel(id="runner", username="runner@test.com", role="user", department_id=None, disabled=False),
            ]
        )
        await session.commit()
        service = ResourceService(session, _actor("owner"))
        publisher = ResourcePublisher(service, ResourceStorage(tmp_path))
        skill_ids: dict[str, str] = {}
        for slug, content in skill_sources.items():
            source = tmp_path / f"skill-{slug}"
            source.mkdir()
            (source / "SKILL.md").write_text(content, encoding="utf-8")
            skill = await service.create_resource(
                resource_type="skill",
                slug=slug,
                display_name=slug,
                storage_kind="filesystem",
            )
            await session.commit()
            await publisher.save_filesystem_draft(skill.id, source_dir=source, expected_revision=0)
            await publisher.publish_filesystem(skill.id, expected_draft_revision=1, scan_result={})
            skill.visibility = "public"
            skill_ids[slug] = skill.id
        agent = await service.create_resource(
            resource_type="agent",
            slug="offline-agent",
            display_name="Offline Agent",
            storage_kind="filesystem",
        )
        await session.commit()
        await publisher.save_filesystem_draft(agent.id, source_dir=agent_source, expected_revision=0)
        await publisher.publish_filesystem(agent.id, expected_draft_revision=1, scan_result={})
        await service.replace_dependencies(agent.id, list(skill_ids.values()))
        agent.visibility = "public"
        await session.commit()
        agent_id = agent.id

    monkeypatch.setattr("deerflow.persistence.engine.get_session_factory", lambda: session_factory)
    monkeypatch.setattr("app.gateway.audit.get_session_factory", lambda: session_factory)
    monkeypatch.setattr("deerflow.config.paths.get_paths", lambda: SimpleNamespace(base_dir=tmp_path))
    captured: list = []

    def fake_assemble(config, *, app_config=None, frozen=None):
        captured.append(frozen)
        return SimpleNamespace(graph="graph")

    monkeypatch.setattr("app.agentplatform.runtime_adapter.assemble_lead_agent", fake_assemble)
    request = SimpleNamespace(state=SimpleNamespace(user=SimpleNamespace(id="runner")))

    monkeypatch.setenv("IDEER_NETWORK_MODE", "offline")
    with pytest.raises(HTTPException) as rejected:
        await prepare_canonical_agent_run(
            agent_id,
            request,
            str(uuid.uuid4()),
            preferred_skill=skill_ids["image-generation"],
        )
    assert rejected.value.status_code == 409

    offline_run_id = str(uuid.uuid4())
    factory = await prepare_canonical_agent_run(agent_id, request, offline_run_id)
    factory({"configurable": {}})
    assert [skill.name for skill in captured[-1].skills] == ["local-skill"]
    async with session_factory() as session:
        snapshots = list((await session.execute(select(RunResourceSnapshot).where(RunResourceSnapshot.run_id == offline_run_id))).scalars())
        assert sorted(item.resource_id for item in snapshots) == sorted([agent_id, skill_ids["local-skill"]])

    monkeypatch.setenv("IDEER_NETWORK_MODE", "online")
    online_run_id = str(uuid.uuid4())
    online_factory = await prepare_canonical_agent_run(
        agent_id,
        request,
        online_run_id,
        preferred_skill=skill_ids["image-generation"],
    )
    assert callable(online_factory)
    online_factory({"configurable": {}})
    assert {skill.name for skill in captured[-1].skills} == {"local-skill", "image-generation"}
