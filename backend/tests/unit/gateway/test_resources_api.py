"""Contracts for the UUID-first canonical resources facade."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agentplatform import rbac_models as _rbac_models  # noqa: F401
from app.agentplatform import resource_models as _resource_models  # noqa: F401
from app.agentplatform.config.enterprise_config import WorkflowRuntimeConfig
from app.agentplatform.rbac_models import UserModel, UserRole
from app.agentplatform.resource_models import (
    Resource,
    ResourceProvenance,
    ResourceVersion,
)
from app.agentplatform.resource_runtime import (
    AgentConfigSummary,
    PublishedResourceReader,
    ResourceSummary,
    SummaryCache,
)
from app.agentplatform.resources.service import ResourceAction
from app.agentplatform.resources.storage import ResourceStorage
from app.gateway.routers import resources
from app.gateway.routers.resources import WorkflowRunRequest
from deerflow.persistence.base import Base
from deerflow.persistence.base import Base as DeerFlowBase
from deerflow.persistence.models.workflow_v2 import WorkflowV2RunRow


def test_resources_router_uses_deerflow_runtime_paths() -> None:
    source = (Path(__file__).parents[3] / "app" / "gateway" / "routers" / "resources.py").read_text(encoding="utf-8")

    assert "from deerflow.config.paths import get_paths" in source
    assert "from deerflow.config import get_paths" not in source


def _user(role: UserRole, *, user_id: str = "user", department_id: str | None = "dept-a") -> UserModel:
    return UserModel(
        id=user_id,
        username=f"{user_id}@test.com",
        role=role,
        department_id=department_id,
        disabled=False,
    )


def _skill_resource(resource_id: str) -> Resource:
    return Resource(
        id=resource_id,
        type="skill",
        slug="demo",
        display_name="Demo",
        owner_id="owner",
        visibility="private",
        lifecycle_status="active",
        latest_version=1,
        draft_revision=0,
        storage_kind="filesystem",
        storage_key=f"skills/{resource_id}",
        system_owned=False,
        authz_revision=0,
    )


def _write_skill_md(
    storage: ResourceStorage,
    resource_id: str,
    frontmatter: str,
    body: str = "",
) -> None:
    source = storage.resources_root / f"skills/{resource_id}/versions/1"
    source.mkdir(parents=True, exist_ok=True)
    (source / "SKILL.md").write_text(f"---\n{frontmatter.rstrip()}\n---\n{body}", encoding="utf-8")


def _published_reader(storage: ResourceStorage) -> PublishedResourceReader:
    return PublishedResourceReader(storage, summaries=SummaryCache())


def test_published_summary_prefers_description_zh(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path / "runtime")
    _write_skill_md(
        storage,
        "skill-zh",
        "name: demo\ndescription: English description\ndescription_zh: 中文说明\n",
    )

    summary = _published_reader(storage).summarize(_skill_resource("skill-zh"))
    assert summary.description == "中文说明"
    assert summary.description_zh == "中文说明"


def test_published_localized_description_is_empty_when_description_zh_is_missing(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path / "runtime")
    _write_skill_md(storage, "skill-en", "name: demo\ndescription: English description\n")

    assert _published_reader(storage).summarize(_skill_resource("skill-en")).description_zh is None


def test_published_summary_falls_back_to_english(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path / "runtime")
    _write_skill_md(
        storage,
        "skill-en",
        "name: demo\ndescription: English description\n",
    )

    assert _published_reader(storage).summarize(_skill_resource("skill-en")).description == "English description"


def test_published_summary_falls_back_to_skill_body(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path / "runtime")
    _write_skill_md(
        storage,
        "skill-body",
        "name: demo\n",
        "# Demo\n\nSummarize documents into concise findings.\n",
    )

    assert _published_reader(storage).summarize(_skill_resource("skill-body")).description == "Summarize documents into concise findings."


def test_published_summary_degrades_for_missing_or_invalid_content(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path / "runtime")
    assert _published_reader(storage).summarize(_skill_resource("skill-missing")) == ResourceSummary()
    _write_skill_md(storage, "skill-bad", "not: yaml: [")
    assert _published_reader(storage).summarize(_skill_resource("skill-bad")) == ResourceSummary()
    workflow = _skill_resource("skill-other")
    workflow.type = "workflow"
    assert _published_reader(storage).summarize(workflow) == ResourceSummary()


def test_published_agent_summary_uses_config_then_soul(tmp_path: Path) -> None:
    storage = ResourceStorage(tmp_path / "runtime")
    agent = _skill_resource("expert")
    agent.type = "agent"
    source = storage.resources_root / "agents/expert/versions/1"
    source.mkdir(parents=True)
    (source / "config.yaml").write_text("description: Config summary\n", encoding="utf-8")
    (source / "SOUL.md").write_text("Soul summary\n", encoding="utf-8")
    summary = _published_reader(storage).summarize(agent)
    assert summary.description == "Config summary"
    assert summary.agent == AgentConfigSummary()


@pytest.mark.asyncio
async def test_get_resource_returns_published_summary_description(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'detail-summary.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    base_dir = tmp_path / "runtime"
    storage = ResourceStorage(base_dir)
    source = storage.resources_root / "skills/skill-detail/versions/1"
    source.mkdir(parents=True)
    (source / "SKILL.md").write_text(
        "---\nname: demo\ndescription: English description\ndescription_zh: 中文说明\n---\n",
        encoding="utf-8",
    )

    async with factory() as session:
        session.add(
            UserModel(
                id="owner",
                username="owner@test.com",
                role=UserRole.USER,
                disabled=False,
            )
        )
        session.add(
            Resource(
                id="skill-detail",
                type="skill",
                slug="demo",
                display_name="Demo",
                owner_id="owner",
                visibility="private",
                lifecycle_status="active",
                latest_version=1,
                draft_revision=0,
                storage_kind="filesystem",
                storage_key="skills/skill-detail",
                system_owned=False,
                authz_revision=1,
            )
        )
        await session.commit()

    monkeypatch.setattr(resources, "_factory", lambda: factory)
    monkeypatch.setattr(resources, "get_paths", lambda: SimpleNamespace(base_dir=base_dir))

    payload = await resources.get_resource(
        "skill-detail",
        current_user=UserModel(
            id="owner",
            username="owner@test.com",
            role=UserRole.USER,
            disabled=False,
        ),
    )

    assert payload["description"] == "中文说明"
    await engine.dispose()


@pytest.mark.asyncio
async def test_list_resources_includes_agent_summary_and_degrades_corrupt_config(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'list-summary.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    base_dir = tmp_path / "runtime"
    storage = ResourceStorage(base_dir)
    ok_source = storage.resources_root / "agents/agent-summary-ok/versions/1"
    ok_source.mkdir(parents=True)
    (ok_source / "config.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "mainline-dev",
                "description": "Mainline expert",
                "model": "gpt-4",
                "tool_groups": ["file:read", "bash"],
                "skills": ["grill-with-docs", "tdd"],
            }
        ),
        encoding="utf-8",
    )
    bad_source = storage.resources_root / "agents/agent-summary-bad/versions/1"
    bad_source.mkdir(parents=True)
    (bad_source / "config.yaml").write_text("not: yaml: [", encoding="utf-8")

    async with factory() as session:
        session.add(
            UserModel(
                id="owner",
                username="owner@test.com",
                role=UserRole.USER,
                disabled=False,
            )
        )
        for agent_id, slug in (
            ("agent-summary-ok", "mainline-dev"),
            ("agent-summary-bad", "broken-dev"),
        ):
            session.add(
                Resource(
                    id=agent_id,
                    type="agent",
                    slug=slug,
                    display_name=slug,
                    owner_id="owner",
                    visibility="private",
                    lifecycle_status="active",
                    latest_version=1,
                    draft_revision=0,
                    storage_kind="filesystem",
                    storage_key=f"agents/{agent_id}",
                    system_owned=False,
                    authz_revision=1,
                )
            )
        await session.commit()

    monkeypatch.setattr(resources, "_factory", lambda: factory)
    monkeypatch.setattr(resources, "get_paths", lambda: SimpleNamespace(base_dir=base_dir))

    payload = await resources.list_resources(
        resource_type="agent",
        offset=0,
        limit=50,
        current_user=UserModel(
            id="owner",
            username="owner@test.com",
            role=UserRole.USER,
            disabled=False,
        ),
    )

    by_slug = {item["slug"]: item for item in payload["items"]}
    assert by_slug["mainline-dev"]["model"] == "gpt-4"
    assert by_slug["mainline-dev"]["tool_groups"] == ["file:read", "bash"]
    assert by_slug["mainline-dev"]["skills"] == ["grill-with-docs", "tdd"]
    assert by_slug["mainline-dev"]["description"] == "Mainline expert"
    assert by_slug["mainline-dev"]["description_source"] == "Mainline expert"
    assert by_slug["mainline-dev"]["description_zh"] is None
    assert by_slug["broken-dev"]["model"] is None
    assert by_slug["broken-dev"]["tool_groups"] is None
    assert by_slug["broken-dev"]["skills"] is None
    assert by_slug["broken-dev"]["description_source"] is None
    assert by_slug["broken-dev"]["description_zh"] is None
    await engine.dispose()


@pytest.mark.asyncio
async def test_list_resources_exposes_authored_skill_description_and_description_zh(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'list-locale-summary.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    base_dir = tmp_path / "runtime"
    storage = ResourceStorage(base_dir)
    for resource_id, frontmatter, body in (
        ("skill-bilingual", "name: demo\ndescription: English description\ndescription_zh: 中文说明\n", "# Body\n"),
        ("skill-english", "name: demo-en\ndescription: English only\n", "# Body\n"),
        ("skill-body", "name: demo-body\n", "# Heading\n\nBody summary line.\n"),
        ("skill-zh-only", "name: demo-zh\ndescription_zh: 仅中文说明\n", ""),
    ):
        source = storage.resources_root / f"skills/{resource_id}/versions/1"
        source.mkdir(parents=True)
        (source / "SKILL.md").write_text(f"---\n{frontmatter}---\n{body}", encoding="utf-8")

    async with factory() as session:
        session.add(
            UserModel(
                id="owner",
                username="owner@test.com",
                role=UserRole.USER,
                disabled=False,
            )
        )
        for resource_id, slug in (
            ("skill-bilingual", "bilingual"),
            ("skill-english", "english-only"),
            ("skill-body", "body-fallback"),
            ("skill-zh-only", "zh-only"),
        ):
            session.add(
                Resource(
                    id=resource_id,
                    type="skill",
                    slug=slug,
                    display_name=slug,
                    owner_id="owner",
                    visibility="private",
                    lifecycle_status="active",
                    latest_version=1,
                    draft_revision=0,
                    storage_kind="filesystem",
                    storage_key=f"skills/{resource_id}",
                    system_owned=False,
                    authz_revision=1,
                )
            )
        await session.commit()

    monkeypatch.setattr(resources, "_factory", lambda: factory)
    monkeypatch.setattr(resources, "get_paths", lambda: SimpleNamespace(base_dir=base_dir))

    payload = await resources.list_resources(
        resource_type="skill",
        offset=0,
        limit=50,
        current_user=UserModel(
            id="owner",
            username="owner@test.com",
            role=UserRole.USER,
            disabled=False,
        ),
    )

    by_id = {item["id"]: item for item in payload["items"]}
    # Existing zh-first display semantics stay intact for older clients...
    assert by_id["skill-bilingual"]["description"] == "中文说明"
    # ...while the authored source and Chinese overlay project by client locale.
    assert by_id["skill-bilingual"]["description_source"] == "English description"
    assert by_id["skill-bilingual"]["description_zh"] == "中文说明"
    assert by_id["skill-english"]["description"] == "English only"
    assert by_id["skill-english"]["description_source"] == "English only"
    assert by_id["skill-english"]["description_zh"] is None
    assert by_id["skill-body"]["description"] == "Body summary line."
    assert by_id["skill-body"]["description_source"] == "Body summary line."
    assert by_id["skill-body"]["description_zh"] is None
    # With only description_zh authored, the display summary stays Chinese,
    # description_source is null, and clients fall back to description.
    assert by_id["skill-zh-only"]["description"] == "仅中文说明"
    assert by_id["skill-zh-only"]["description_source"] is None
    assert by_id["skill-zh-only"]["description_zh"] == "仅中文说明"
    await engine.dispose()


def test_actor_mapping_separates_read_use_write_and_admin_governance() -> None:
    viewer = resources._resource_actor(_user(UserRole.VIEWER))
    user = resources._resource_actor(_user(UserRole.USER))
    department_admin = resources._resource_actor(_user(UserRole.DEPARTMENT_ADMIN))
    super_admin = resources._resource_actor(_user(UserRole.SUPER_ADMIN))

    assert viewer.permissions == frozenset({ResourceAction.READ})
    assert user.permissions == frozenset({ResourceAction.READ, ResourceAction.USE, ResourceAction.WRITE})
    assert ResourceAction.APPROVE in department_admin.permissions
    assert ResourceAction.SUSPEND not in department_admin.permissions
    assert super_admin.permissions == frozenset(ResourceAction)


def test_workflow_run_request_accepts_optional_model_name() -> None:
    request = WorkflowRunRequest(inputs={"topic": "test"}, model_name="model-b")

    assert request.model_name == "model-b"


def test_workflow_runtime_defaults_allow_large_evidence_bundle() -> None:
    config = WorkflowRuntimeConfig()

    assert config.upload_max_file_size == 100 * 1024 * 1024
    assert config.upload_max_total_size == 200 * 1024 * 1024


def test_router_exposes_uuid_first_workflow_lifecycle() -> None:
    routes = {(method, route.path) for route in resources.router.routes for method in route.methods}

    assert ("POST", "/api/resources") in routes
    assert ("GET", "/api/resources/notifications") in routes
    assert ("POST", "/api/resources/import/agent") in routes
    assert ("POST", "/api/resources/import/skill") in routes
    assert ("GET", "/api/resources/{resource_id}") in routes
    assert ("GET", "/api/resources/{resource_id}/published") in routes
    assert ("GET", "/api/resources/{resource_id}/export") in routes
    assert ("GET", "/api/resources/aliases/{resource_type}/{slug}") in routes
    assert ("PUT", "/api/resources/{resource_id}/workflow-draft") in routes
    assert ("PUT", "/api/resources/{resource_id}/agent-draft") in routes
    assert ("PUT", "/api/resources/{resource_id}/skill-draft") in routes
    assert ("PUT", "/api/resources/{resource_id}/archive-draft") in routes
    assert ("POST", "/api/resources/{resource_id}/publish") in routes
    assert ("PUT", "/api/resources/{resource_id}/dependencies") in routes
    assert ("POST", "/api/resources/{resource_id}/fork") in routes
    assert ("POST", "/api/resources/{resource_id}/workflow-runs") in routes
    assert ("POST", "/api/resources/{resource_id}/workflow-runs/with-files") in routes
    assert ("GET", "/api/resources/{resource_id}/workflow-runs") in routes
    assert ("GET", "/api/resources/{resource_id}/workflow-runs/{run_id}") in routes
    assert ("GET", "/api/resources/{resource_id}/workflow-runs/{run_id}/events") in routes
    assert ("GET", "/api/resources/{resource_id}/workflow-runs/{run_id}/artifacts") in routes
    assert ("GET", "/api/resources/{resource_id}/workflow-runs/{run_id}/artifacts/content") in routes
    assert ("GET", "/api/resources/{resource_id}/workflow-runs/{run_id}/record") in routes
    assert ("POST", "/api/resources/{resource_id}/workflow-runs/{run_id}/commands") in routes
    assert ("GET", "/api/resources/admin/visibility-applications") in routes
    assert ("GET", "/api/resources/admin/retention-report") in routes
    assert ("POST", "/api/resources/admin/visibility-applications/{application_id}/review") in routes
    assert ("POST", "/api/resources/{resource_id}/suspend") in routes
    assert ("POST", "/api/resources/{resource_id}/transfer") in routes
    assert ("GET", "/api/resources/{resource_id}/visibility-impact") in routes
    assert ("GET", "/api/resources/{resource_id}/documents") in routes
    assert ("POST", "/api/resources/{resource_id}/documents") in routes
    assert ("DELETE", "/api/resources/{resource_id}/documents/{document_id}") in routes
    assert ("PUT", "/api/resources/notifications/{notification_id}/read") in routes
    assert ("PUT", "/api/resources/notifications/read-all") in routes


def test_workflow_draft_request_accepts_raw_yaml_for_editor_round_trip() -> None:
    body = resources.WorkflowDraftRequest(
        content="schema_version: 2\nname: review\nnodes:\n  - id: start\n",
        expected_revision=0,
    )

    assert isinstance(body.content, str)


def test_resource_payload_only_marks_active_non_system_owner_as_modifiable() -> None:
    resource = Resource(
        id="resource-id",
        type="workflow",
        slug="review",
        display_name="Review",
        owner_id="owner",
        visibility="private",
        lifecycle_status="active",
        latest_version=1,
        draft_revision=0,
        storage_kind="database",
        storage_key="workflow/resource-id",
        system_owned=False,
        authz_revision=0,
    )

    assert (
        resources._resource_payload(
            resource,
            current_user=_user(UserRole.USER, user_id="owner"),
        )["can_modify"]
        is True
    )
    assert (
        resources._resource_payload(
            resource,
            current_user=_user(UserRole.SUPER_ADMIN, user_id="admin"),
        )["can_modify"]
        is False
    )


def test_resource_payload_exposes_provenance_independently_of_can_modify() -> None:
    """Origin (provenance) is server-declared and never derived from permission.

    Ticket 36: bundled resources keep their official origin for every viewer —
    the owner may gain can_modify, but the payload must still say "bundled",
    and a non-owner must not have their origin inferred from can_modify=False.
    """
    resource = Resource(
        id="bundled-resource",
        type="skill",
        slug="data-analysis",
        display_name="Data Analysis",
        owner_id="owner",
        visibility="public",
        lifecycle_status="active",
        latest_version=1,
        draft_revision=0,
        storage_kind="filesystem",
        storage_key="skills/bundled-resource",
        provenance=ResourceProvenance.BUNDLED.value,
        system_owned=False,
        authz_revision=1,
    )

    owner_payload = resources._resource_payload(
        resource,
        current_user=_user(UserRole.USER, user_id="owner"),
    )
    assert owner_payload["provenance"] == "bundled"
    # The owner's edit permission does not rewrite the origin.
    assert owner_payload["can_modify"] is True

    stranger_payload = resources._resource_payload(
        resource,
        current_user=_user(UserRole.USER, user_id="stranger"),
    )
    assert stranger_payload["provenance"] == "bundled"
    assert stranger_payload["can_modify"] is False

    user_resource = Resource(
        id="user-resource",
        type="skill",
        slug="my-skill",
        display_name="My Skill",
        owner_id="owner",
        visibility="private",
        lifecycle_status="active",
        latest_version=1,
        draft_revision=0,
        storage_kind="filesystem",
        storage_key="skills/user-resource",
        provenance=ResourceProvenance.USER.value,
        system_owned=False,
        authz_revision=1,
    )
    user_payload = resources._resource_payload(
        user_resource,
        current_user=_user(UserRole.USER, user_id="owner"),
    )
    assert user_payload["provenance"] == "user"
    assert user_payload["can_modify"] is True


@pytest.mark.asyncio
async def test_canonical_run_snapshot_exposes_event_replay_watermark(monkeypatch: pytest.MonkeyPatch) -> None:
    run = WorkflowV2RunRow(
        run_id="run-id",
        workflow_name="review",
        workflow_resource_id="resource-id",
        definition_version=2,
        checkpoint_thread_id="thread-id",
        status="completed",
        inputs={},
        snapshot={},
        created_by="user",
        event_seq=17,
    )

    async def visible_run(resource_id: str, run_id: str, user: UserModel) -> WorkflowV2RunRow:
        return run

    monkeypatch.setattr(resources, "_get_canonical_run", visible_run)
    payload = await resources.get_canonical_workflow_run("resource-id", "run-id", _user(UserRole.USER))

    assert payload["status"] == "completed"
    assert payload["last_event_seq"] == 17


@pytest.mark.asyncio
def test_canonical_resume_roles_are_read_from_the_frozen_interrupt_node() -> None:
    run = WorkflowV2RunRow(
        run_id="run-id",
        workflow_name="review",
        workflow_resource_id="resource-id",
        definition_version=2,
        checkpoint_thread_id="thread-id",
        status="paused",
        inputs={},
        snapshot={"interrupt": [{"node_id": "approval"}]},
        created_by="user",
    )
    definition = {"nodes": [{"id": "approval", "type": "interrupt", "roles": ["department_admin"]}]}

    assert resources._required_canonical_resume_roles(run, definition) == {"department_admin"}


@pytest.mark.asyncio
async def test_published_workflow_response_includes_real_yaml(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'published.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(DeerFlowBase.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add(
            UserModel(
                id="owner",
                username="owner@test.com",
                role=UserRole.SUPER_ADMIN,
                disabled=False,
            )
        )
        session.add(
            Resource(
                id="workflow-id",
                type="workflow",
                slug="review",
                display_name="Review",
                owner_id="owner",
                visibility="private",
                lifecycle_status="active",
                latest_version=1,
                draft_revision=0,
                storage_kind="database",
                storage_key="workflows/workflow-id",
                system_owned=False,
                authz_revision=1,
            )
        )
        session.add(
            ResourceVersion(
                id="version-id",
                resource_id="workflow-id",
                version=1,
                content_hash="a" * 64,
                storage_key="workflows/workflow-id/versions/1",
                scan_result={},
                content={"name": "review", "nodes": [{"id": "start"}]},
                created_by="owner",
            )
        )
        await session.commit()

    monkeypatch.setattr(resources, "_factory", lambda: factory)
    monkeypatch.setattr(
        "app.gateway.routers.resources.get_paths",
        lambda: SimpleNamespace(base_dir=tmp_path / "runtime"),
    )

    payload = await resources.get_published_resource(
        "workflow-id",
        version=None,
        current_user=UserModel(
            id="owner",
            username="owner@test.com",
            role=UserRole.SUPER_ADMIN,
            disabled=False,
        ),
    )

    assert payload["resource"]["slug"] == "review"
    assert payload["content"] == {"name": "review", "nodes": [{"id": "start"}]}
    assert yaml.safe_load(payload["yaml_content"]) == payload["content"]
    await engine.dispose()


@pytest.mark.asyncio
async def test_published_skill_response_returns_requested_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'published-skill.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(DeerFlowBase.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    storage = ResourceStorage(tmp_path / "runtime")
    async with factory() as session:
        session.add(
            UserModel(
                id="owner",
                username="owner@test.com",
                role=UserRole.SUPER_ADMIN,
                disabled=False,
            )
        )
        session.add(
            Resource(
                id="skill-id",
                type="skill",
                slug="demo",
                display_name="Demo",
                owner_id="owner",
                visibility="private",
                lifecycle_status="active",
                latest_version=2,
                draft_revision=0,
                storage_kind="filesystem",
                storage_key="skills/skill-id",
                system_owned=False,
                authz_revision=1,
            )
        )
        for version, description_zh in ((1, "第一版说明"), (2, "第二版说明")):
            source = storage.resources_root / f"skills/skill-id/versions/{version}"
            source.mkdir(parents=True)
            (source / "SKILL.md").write_text(
                f"---\nname: demo-v{version}\ndescription: English v{version}\ndescription_zh: {description_zh}\n---\n# Body v{version}\n",
                encoding="utf-8",
            )
            session.add(
                ResourceVersion(
                    id=f"skill-version-{version}",
                    resource_id="skill-id",
                    version=version,
                    content_hash=storage.inspect_directory("skill", source).content_hash,
                    storage_key=f"skills/skill-id/versions/{version}",
                    scan_result={},
                    content={},
                    created_by="owner",
                )
            )
        await session.commit()

    monkeypatch.setattr(resources, "_factory", lambda: factory)
    monkeypatch.setattr(
        "app.gateway.routers.resources.get_paths",
        lambda: SimpleNamespace(base_dir=tmp_path / "runtime"),
    )
    user = UserModel(id="owner", username="owner@test.com", role=UserRole.SUPER_ADMIN, disabled=False)

    payload = await resources.get_published_resource("skill-id", version=1, current_user=user)

    assert payload["version"]["version"] == 1
    assert payload["content"]["name"] == "demo-v1"
    assert payload["content"]["description"] == "English v1"
    assert payload["content"]["description_zh"] == "第一版说明"
    assert "第一版说明" in payload["skill_md"]

    latest = await resources.get_published_resource("skill-id", version=None, current_user=user)

    assert latest["version"]["version"] == 2
    assert latest["content"]["name"] == "demo-v2"
    assert latest["content"]["description_zh"] == "第二版说明"
    await engine.dispose()


@pytest.mark.asyncio
async def test_published_agent_response_includes_config_and_soul(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'published-agent.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(DeerFlowBase.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    storage = ResourceStorage(tmp_path / "runtime")
    async with factory() as session:
        session.add(
            UserModel(
                id="owner",
                username="owner@test.com",
                role=UserRole.SUPER_ADMIN,
                disabled=False,
            )
        )
        session.add(
            Resource(
                id="agent-id",
                type="agent",
                slug="expert",
                display_name="Expert",
                owner_id="owner",
                visibility="private",
                lifecycle_status="active",
                latest_version=1,
                draft_revision=0,
                storage_kind="filesystem",
                storage_key="agents/agent-id",
                system_owned=False,
                authz_revision=1,
            )
        )
        source = storage.resources_root / "agents/agent-id/versions/1"
        source.mkdir(parents=True)
        (source / "config.yaml").write_text("name: expert\ndescription: Expert agent\n", encoding="utf-8")
        (source / "SOUL.md").write_text("You are the expert.\n", encoding="utf-8")
        session.add(
            ResourceVersion(
                id="agent-version-1",
                resource_id="agent-id",
                version=1,
                content_hash=storage.inspect_directory("agent", source).content_hash,
                storage_key="agents/agent-id/versions/1",
                scan_result={},
                content={},
                created_by="owner",
            )
        )
        await session.commit()

    monkeypatch.setattr(resources, "_factory", lambda: factory)
    monkeypatch.setattr(
        "app.gateway.routers.resources.get_paths",
        lambda: SimpleNamespace(base_dir=tmp_path / "runtime"),
    )

    payload = await resources.get_published_resource(
        "agent-id",
        version=None,
        current_user=UserModel(
            id="owner",
            username="owner@test.com",
            role=UserRole.SUPER_ADMIN,
            disabled=False,
        ),
    )

    assert payload["version"]["version"] == 1
    assert payload["content"]["config"]["name"] == "expert"
    assert payload["content"]["config"]["description"] == "Expert agent"
    assert payload["content"]["soul"] == "You are the expert."
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("config_text", "expected_message"),
    [
        ("not: yaml: [\n", "Agent config is invalid"),
        (None, "Resource is missing required file config.yaml"),
        ("- just\n- a\n- list\n", "Agent config must be a mapping"),
        ("name: expert\nskills: 5\n", "AgentConfig"),
    ],
)
async def test_published_agent_corrupt_stored_config_surfaces_500(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    config_text: str | None,
    expected_message: str,
) -> None:
    """A stored agent whose published config.yaml is missing, corrupt, or not a
    mapping is a server-side storage read failure (500), not a client-content
    400.

    inspect + hash verification pass (the directory matches its recorded hash);
    the failure is the config read/parse inside read_agent_definition, which the
    seam classifies as PublishedResourceReadError -> 500 and whose detail never
    carries a server filesystem path.
    """
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'published-corrupt.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
        await connection.run_sync(DeerFlowBase.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    storage = ResourceStorage(tmp_path / "runtime")
    async with factory() as session:
        session.add(
            UserModel(
                id="owner",
                username="owner@test.com",
                role=UserRole.SUPER_ADMIN,
                disabled=False,
            )
        )
        session.add(
            Resource(
                id="agent-id",
                type="agent",
                slug="expert",
                display_name="Expert",
                owner_id="owner",
                visibility="private",
                lifecycle_status="active",
                latest_version=1,
                draft_revision=0,
                storage_kind="filesystem",
                storage_key="agents/agent-id",
                system_owned=False,
                authz_revision=1,
            )
        )
        source = storage.resources_root / "agents/agent-id/versions/1"
        source.mkdir(parents=True)
        if config_text is None:
            # Record the hash of an intact version, then remove config.yaml to
            # simulate stored-content corruption after publication.
            (source / "config.yaml").write_text("name: expert\n", encoding="utf-8")
            (source / "SOUL.md").write_text("You are the expert.\n", encoding="utf-8")
            content_hash = storage.inspect_directory("agent", source).content_hash
            (source / "config.yaml").unlink()
        else:
            (source / "config.yaml").write_text(config_text, encoding="utf-8")
            (source / "SOUL.md").write_text("You are the expert.\n", encoding="utf-8")
            content_hash = storage.inspect_directory("agent", source).content_hash
        session.add(
            ResourceVersion(
                id="agent-version-1",
                resource_id="agent-id",
                version=1,
                content_hash=content_hash,
                storage_key="agents/agent-id/versions/1",
                scan_result={},
                content={},
                created_by="owner",
            )
        )
        await session.commit()

    monkeypatch.setattr(resources, "_factory", lambda: factory)
    monkeypatch.setattr(
        "app.gateway.routers.resources.get_paths",
        lambda: SimpleNamespace(base_dir=tmp_path / "runtime"),
    )

    with pytest.raises(HTTPException) as caught:
        await resources.get_published_resource(
            "agent-id",
            version=None,
            current_user=UserModel(
                id="owner",
                username="owner@test.com",
                role=UserRole.SUPER_ADMIN,
                disabled=False,
            ),
        )

    assert caught.value.status_code == 500
    detail = str(caught.value.detail)
    assert expected_message in detail
    assert str(tmp_path) not in detail
    assert "/tmp/" not in detail
    await engine.dispose()


# --- Canonical run record download ---


def _record_host(tmp_path: Path, run_id: str, created_by: str, ext: str) -> Path:
    from app.agentplatform.workflows.v2.file_roots import make_host_resolver, workflow_record_path

    host = make_host_resolver(run_id, created_by)(workflow_record_path(ext))
    assert host is not None, "record virtual path must resolve under the workspace"
    path = Path(host)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


class TestCanonicalRunRecordDownload:
    @pytest.fixture
    def client(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from app.gateway.authz import get_current_rbac_user
        from app.gateway.routers.resources import router as resources_router

        app = FastAPI()
        app.include_router(resources_router)

        async def _stub_user():
            return SimpleNamespace(id="user-1", role="user", department_id=None, username="u@test.com")

        app.dependency_overrides[get_current_rbac_user] = _stub_user

        from deerflow.config.paths import Paths

        async def _stub_run(_resource_id: str, _run_id: str, _user) -> SimpleNamespace:
            return SimpleNamespace(run_id="run-1", workflow_resource_id="workflow-id", created_by="user-1", status="completed")

        monkeypatch.setattr(resources, "_get_canonical_run", _stub_run)
        monkeypatch.setattr(
            "app.agentplatform.workflows.v2.file_roots.get_paths",
            lambda: Paths(str(tmp_path / "runtime")),
        )
        monkeypatch.setattr("app.agentplatform.workflows.v2.file_roots._get_custom_mounts", lambda: [])

        with TestClient(app) as test_client:
            yield test_client

    def test_record_download_rejects_unknown_format(self, client) -> None:
        response = client.get("/api/resources/workflow-id/workflow-runs/run-1/record?format=pdf")
        assert response.status_code == 400

    def test_record_download_is_404_when_not_persisted(self, client, tmp_path: Path) -> None:
        response = client.get("/api/resources/workflow-id/workflow-runs/run-1/record?format=jsonl")
        assert response.status_code == 404

    def test_record_download_jsonl_returns_ndjson(self, client, tmp_path: Path) -> None:
        record = _record_host(tmp_path, "run-1", "user-1", "jsonl")
        record.write_text('{"event": "started"}\n', encoding="utf-8")

        response = client.get("/api/resources/workflow-id/workflow-runs/run-1/record?format=jsonl")

        assert response.status_code == 200
        assert response.headers["content-type"] == "application/x-ndjson"
        assert response.headers["content-disposition"].endswith('filename="run_run-1.jsonl"')
        assert response.text == '{"event": "started"}\n'

    def test_record_download_md_returns_markdown(self, client, tmp_path: Path) -> None:
        record = _record_host(tmp_path, "run-1", "user-1", "md")
        record.write_text("# 运行记录 `run-1`\n", encoding="utf-8")

        response = client.get("/api/resources/workflow-id/workflow-runs/run-1/record?format=md")

        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/markdown")
        assert response.headers["content-disposition"].endswith('filename="run_run-1.md"')
        assert response.text == "# 运行记录 `run-1`\n"


@pytest.mark.asyncio
async def test_resources_offline_hides_and_blocks_internet_skills(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'offline-skills.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    base_dir = tmp_path / "runtime"
    storage = ResourceStorage(base_dir)
    skills = {
        "skill-local": "name: local-skill\ndescription: Works offline\nrequires-internet: false\n",
        "skill-internet": "name: image-generation\ndescription: Needs internet\nrequires-internet: true\n",
    }
    async with factory() as session:
        session.add(UserModel(id="owner", username="owner@test.com", role=UserRole.SUPER_ADMIN, disabled=False))
        for resource_id, frontmatter in skills.items():
            _write_skill_md(storage, resource_id, frontmatter)
            source = storage.resources_root / f"skills/{resource_id}/versions/1"
            session.add(
                Resource(
                    id=resource_id,
                    type="skill",
                    slug=frontmatter.split("name: ", 1)[1].split("\n", 1)[0],
                    display_name=resource_id,
                    owner_id="owner",
                    visibility="private",
                    lifecycle_status="active",
                    latest_version=1,
                    draft_revision=0,
                    storage_kind="filesystem",
                    storage_key=f"skills/{resource_id}",
                    system_owned=False,
                    authz_revision=1,
                )
            )
            session.add(
                ResourceVersion(
                    id=f"version-{resource_id}",
                    resource_id=resource_id,
                    version=1,
                    content_hash=storage.inspect_directory("skill", source).content_hash,
                    storage_key=f"skills/{resource_id}/versions/1",
                    scan_result={},
                    content={},
                    created_by="owner",
                )
            )
        await session.commit()

    monkeypatch.setattr(resources, "_factory", lambda: factory)
    monkeypatch.setattr(resources, "get_paths", lambda: SimpleNamespace(base_dir=base_dir))
    monkeypatch.setattr("deerflow.config.paths.get_paths", lambda: SimpleNamespace(base_dir=base_dir))
    user = UserModel(id="owner", username="owner@test.com", role=UserRole.SUPER_ADMIN, disabled=False)

    monkeypatch.setenv("IDEER_NETWORK_MODE", "offline")
    offline = await resources.list_resources(
        resource_type="skill",
        offset=0,
        limit=50,
        current_user=user,
    )
    assert [item["slug"] for item in offline["items"]] == ["local-skill"]
    assert offline["total"] == 1
    assert (await resources.get_resource("skill-local", current_user=user))["slug"] == "local-skill"
    with pytest.raises(HTTPException) as detail_error:
        await resources.get_resource("skill-internet", current_user=user)
    assert detail_error.value.status_code == 404
    with pytest.raises(HTTPException) as published_error:
        await resources.get_published_resource("skill-internet", version=None, current_user=user)
    assert published_error.value.status_code == 404

    monkeypatch.setenv("IDEER_NETWORK_MODE", "online")
    online = await resources.list_resources(
        resource_type="skill",
        offset=0,
        limit=50,
        current_user=user,
    )
    assert {item["slug"] for item in online["items"]} == {"local-skill", "image-generation"}
    assert online["total"] == 2
    published = await resources.get_published_resource("skill-internet", version=None, current_user=user)
    assert published["content"]["requires_internet"] is True
    await engine.dispose()
