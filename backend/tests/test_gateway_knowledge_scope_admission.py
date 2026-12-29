from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from langchain_core.messages import AIMessage, HumanMessage

from app.gateway.knowledge_scope_admission import admit_message_knowledge_scope
from app.gateway.services import strip_internal_context_keys
from deerflow.config.tool_config import ToolConfig
from deerflow.knowledge_scope import KNOWLEDGE_SCOPE_KEY, KNOWLEDGE_SCOPE_RUNTIME_KEY


def _app_config(provider: str = "deerflow.community.ragflow.tools:knowledge_search_tool"):
    tool_config = ToolConfig(
        name="knowledge_search",
        group="knowledge",
        use=provider,
    )
    return SimpleNamespace(
        knowledge_base=SimpleNamespace(enabled=True),
        get_tool_config=lambda name: tool_config if name == "knowledge_search" else None,
    )


def _agent_config(tool_groups=None):
    return SimpleNamespace(tool_groups=tool_groups)


def _input(message):
    return {"messages": [message]}


def test_admission_canonicalizes_custom_agent_human_message() -> None:
    graph_input = _input(
        HumanMessage(
            content="question",
            additional_kwargs={
                KNOWLEDGE_SCOPE_KEY: {
                    "version": 1,
                    "mode": "selected",
                    "dataset_ids": [" dataset-a ", "dataset-a"],
                }
            },
        )
    )

    admitted = admit_message_knowledge_scope(
        graph_input,
        assistant_id="agriculture-agent",
        app_config=_scope_enabled_config(),
        agent_config=_agent_config(None),
        authorized_dataset_ids=frozenset({"dataset-a"}),
    )

    assert admitted == {
        "version": 1,
        "mode": "selected",
        "dataset_ids": ["dataset-a"],
    }
    assert graph_input["messages"][0].additional_kwargs[KNOWLEDGE_SCOPE_KEY] == admitted


@pytest.mark.parametrize(
    ("assistant_id", "provider", "tool_groups"),
    [
        (None, "deerflow.community.ragflow.tools:knowledge_search_tool", None),
        ("agent", "unknown:knowledge_search_tool", None),
        ("agent", "deerflow.community.ragflow.tools:knowledge_search_tool", []),
        ("agent", "deerflow.community.ragflow.tools:knowledge_search_tool", ["web"]),
    ],
)
def test_scope_is_rejected_outside_supported_custom_agent(
    assistant_id: str | None,
    provider: str,
    tool_groups: list[str] | None,
) -> None:
    graph_input = _input(
        HumanMessage(
            content="question",
            additional_kwargs={KNOWLEDGE_SCOPE_KEY: {"version": 1, "mode": "all"}},
        )
    )

    with pytest.raises(HTTPException) as exc_info:
        admit_message_knowledge_scope(
            graph_input,
            assistant_id=assistant_id,
            app_config=_app_config(provider),
            agent_config=_agent_config(tool_groups) if assistant_id not in {None, "lead_agent"} else None,
        )

    assert exc_info.value.status_code == 422


def test_admission_accepts_main_agent_with_configured_ragflow_provider() -> None:
    graph_input = _input(
        HumanMessage(
            content="question",
            additional_kwargs={KNOWLEDGE_SCOPE_KEY: {"version": 1, "mode": "all"}},
        )
    )

    admitted = admit_message_knowledge_scope(
        graph_input,
        assistant_id="lead_agent",
        app_config=_app_config(),
        agent_config=None,
    )

    assert admitted == {"version": 1, "mode": "all"}


def test_scope_on_non_human_or_multiple_humans_is_rejected() -> None:
    invalid_ai = _input(
        AIMessage(
            content="answer",
            additional_kwargs={KNOWLEDGE_SCOPE_KEY: {"version": 1, "mode": "all"}},
        )
    )
    with pytest.raises(HTTPException, match="HumanMessage"):
        admit_message_knowledge_scope(
            invalid_ai,
            assistant_id="agent",
            app_config=_app_config(),
            agent_config=_agent_config(),
        )

    duplicate = {
        "messages": [
            HumanMessage(
                content="one",
                additional_kwargs={KNOWLEDGE_SCOPE_KEY: {"version": 1, "mode": "all"}},
            ),
            HumanMessage(
                content="two",
                additional_kwargs={KNOWLEDGE_SCOPE_KEY: {"version": 1, "mode": "all"}},
            ),
        ]
    }
    with pytest.raises(HTTPException, match="one new HumanMessage"):
        admit_message_knowledge_scope(
            duplicate,
            assistant_id="agent",
            app_config=_app_config(),
            agent_config=_agent_config(),
        )


def test_scope_on_an_earlier_human_message_is_rejected() -> None:
    graph_input = {
        "messages": [
            HumanMessage(
                content="historical",
                additional_kwargs={KNOWLEDGE_SCOPE_KEY: {"version": 1, "mode": "all"}},
            ),
            HumanMessage(content="current"),
        ]
    }

    with pytest.raises(HTTPException, match="current HumanMessage"):
        admit_message_knowledge_scope(
            graph_input,
            assistant_id="agent",
            app_config=_app_config(),
            agent_config=_agent_config(),
        )


def test_recovery_scope_replaces_client_forgery_and_legacy_removes_it() -> None:
    graph_input = _input(
        HumanMessage(
            content="question",
            additional_kwargs={KNOWLEDGE_SCOPE_KEY: {"version": 1, "mode": "all"}},
        )
    )
    recovered = admit_message_knowledge_scope(
        graph_input,
        assistant_id="agent",
        app_config=_app_config(),
        agent_config=_agent_config(),
        recovery_scope={"version": 1, "mode": "disabled"},
        recovery=True,
    )
    assert recovered == {"version": 1, "mode": "disabled"}
    assert graph_input["messages"][0].additional_kwargs[KNOWLEDGE_SCOPE_KEY] == recovered

    admitted = admit_message_knowledge_scope(
        graph_input,
        assistant_id="agent",
        app_config=_app_config(),
        agent_config=_agent_config(),
        recovery_scope=None,
        recovery=True,
    )
    assert admitted is None
    assert KNOWLEDGE_SCOPE_KEY not in graph_input["messages"][0].additional_kwargs


def test_free_form_runtime_scope_fields_are_scrubbed() -> None:
    config = {
        "context": {
            KNOWLEDGE_SCOPE_KEY: {"version": 1, "mode": "all"},
            KNOWLEDGE_SCOPE_RUNTIME_KEY: {"version": 1, "mode": "disabled"},
        },
        "configurable": {
            KNOWLEDGE_SCOPE_KEY: {"version": 1, "mode": "all"},
            KNOWLEDGE_SCOPE_RUNTIME_KEY: {"version": 1, "mode": "disabled"},
        },
    }

    strip_internal_context_keys(config)

    assert config == {"context": {}, "configurable": {}}


def _scope_enabled_config(provider: str = "deerflow.community.ragflow.tools:knowledge_search_tool"):
    tool_config = ToolConfig(
        name="knowledge_search",
        group="knowledge",
        use=provider,
    )
    return SimpleNamespace(
        knowledge_base=SimpleNamespace(enabled=True, scope_selection_enabled=True),
        get_tool_config=lambda name: tool_config if name == "knowledge_search" else None,
    )


def test_selected_scope_rejected_when_scope_selection_disabled() -> None:
    graph_input = _input(
        HumanMessage(
            content="question",
            additional_kwargs={
                KNOWLEDGE_SCOPE_KEY: {
                    "version": 1,
                    "mode": "selected",
                    "dataset_ids": ["private-dept-dataset"],
                }
            },
        )
    )

    with pytest.raises(HTTPException) as exc_info:
        admit_message_knowledge_scope(
            graph_input,
            assistant_id="lead_agent",
            app_config=_app_config(),  # scope_selection_enabled unset -> False
            agent_config=None,
        )

    assert exc_info.value.status_code == 403


def test_selected_scope_rejected_without_visibility_verification() -> None:
    graph_input = _input(
        HumanMessage(
            content="question",
            additional_kwargs={
                KNOWLEDGE_SCOPE_KEY: {
                    "version": 1,
                    "mode": "selected",
                    "dataset_ids": ["private-dept-dataset"],
                }
            },
        )
    )

    with pytest.raises(HTTPException) as exc_info:
        admit_message_knowledge_scope(
            graph_input,
            assistant_id="lead_agent",
            app_config=_scope_enabled_config(),
            agent_config=None,
        )

    assert exc_info.value.status_code == 403


def test_selected_scope_rejected_for_unauthorized_dataset_id() -> None:
    graph_input = _input(
        HumanMessage(
            content="question",
            additional_kwargs={
                KNOWLEDGE_SCOPE_KEY: {
                    "version": 1,
                    "mode": "selected",
                    "dataset_ids": ["allowed-ds", "other-dept-ds"],
                }
            },
        )
    )

    with pytest.raises(HTTPException) as exc_info:
        admit_message_knowledge_scope(
            graph_input,
            assistant_id="lead_agent",
            app_config=_scope_enabled_config(),
            agent_config=None,
            authorized_dataset_ids=frozenset({"allowed-ds"}),
        )

    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_resolve_visible_knowledge_dataset_ids_enforces_resource_governance(tmp_path, monkeypatch) -> None:
    """SPEC-H4: resolve_visible_knowledge_dataset_ids returns only owner/public/same-dept KB datasets."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.agentplatform.knowledge.models import KnowledgeBase
    from app.agentplatform.rbac_models import UserModel
    from app.agentplatform.resource_models import Resource
    from app.gateway.knowledge_scope_admission import resolve_visible_knowledge_dataset_ids
    from deerflow.persistence.base import Base

    db_path = tmp_path / "rg_visibility.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        session.add_all(
            [
                UserModel(id="alice", username="alice", role="user", department_id="dept-a", disabled=False),
                UserModel(id="bob", username="bob", role="user", department_id="dept-b", disabled=False),
                Resource(
                    id="kb-own",
                    type="knowledge_base",
                    slug="own",
                    display_name="Own",
                    owner_id="alice",
                    visibility="private",
                    scope_department_id="dept-a",
                    storage_kind="database",
                    storage_key="kb-own",
                    lifecycle_status="active",
                ),
                Resource(
                    id="kb-public",
                    type="knowledge_base",
                    slug="pub",
                    display_name="Pub",
                    owner_id="bob",
                    visibility="public",
                    scope_department_id="dept-b",
                    storage_kind="database",
                    storage_key="kb-pub",
                    lifecycle_status="active",
                ),
                Resource(
                    id="kb-dept-a",
                    type="knowledge_base",
                    slug="dept-a",
                    display_name="DeptA",
                    owner_id="carol",
                    visibility="department",
                    scope_department_id="dept-a",
                    storage_kind="database",
                    storage_key="kb-da",
                    lifecycle_status="active",
                ),
                Resource(
                    id="kb-dept-b",
                    type="knowledge_base",
                    slug="dept-b",
                    display_name="DeptB",
                    owner_id="bob",
                    visibility="department",
                    scope_department_id="dept-b",
                    storage_kind="database",
                    storage_key="kb-db",
                    lifecycle_status="active",
                ),
                Resource(
                    id="kb-bob-priv",
                    type="knowledge_base",
                    slug="bob-priv",
                    display_name="BobPriv",
                    owner_id="bob",
                    visibility="private",
                    scope_department_id="dept-b",
                    storage_kind="database",
                    storage_key="kb-bp",
                    lifecycle_status="active",
                ),
                KnowledgeBase(resource_id="kb-own", provider_type="ragflow", provider_dataset_id="ds-own"),
                KnowledgeBase(resource_id="kb-public", provider_type="ragflow", provider_dataset_id="ds-public"),
                KnowledgeBase(resource_id="kb-dept-a", provider_type="ragflow", provider_dataset_id="ds-dept-a"),
                KnowledgeBase(resource_id="kb-dept-b", provider_type="ragflow", provider_dataset_id="ds-dept-b"),
                KnowledgeBase(resource_id="kb-bob-priv", provider_type="ragflow", provider_dataset_id="ds-bob-priv"),
            ]
        )
        await session.commit()

    monkeypatch.setattr("deerflow.persistence.engine.get_session_factory", lambda: session_factory)
    try:
        alice_visible = await resolve_visible_knowledge_dataset_ids(SimpleNamespace(state=SimpleNamespace()), user_id="alice")
        assert alice_visible == frozenset({"ds-own", "ds-public", "ds-dept-a"})
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_mode", ["open", "execute"])
async def test_resolve_visible_knowledge_dataset_ids_fails_closed_on_db_error(monkeypatch, failure_mode: str) -> None:
    """G-STD-M4: persistence errors must return an empty set so admission fails closed with 403."""
    from unittest.mock import AsyncMock

    from app.gateway.knowledge_scope_admission import resolve_visible_knowledge_dataset_ids

    class _FailingSessionCtx:
        async def __aenter__(self):
            if failure_mode == "open":
                raise RuntimeError("db unavailable")
            return SimpleNamespace(execute=AsyncMock(side_effect=RuntimeError("query failed")))

        async def __aexit__(self, *_args):
            return False

    monkeypatch.setattr("deerflow.persistence.engine.get_session_factory", lambda: lambda: _FailingSessionCtx())

    visible = await resolve_visible_knowledge_dataset_ids(SimpleNamespace(state=SimpleNamespace()), user_id="alice")
    assert visible == frozenset()

    graph_input = _input(
        HumanMessage(
            content="question",
            additional_kwargs={
                KNOWLEDGE_SCOPE_KEY: {
                    "version": 1,
                    "mode": "selected",
                    "dataset_ids": ["ds-any"],
                }
            },
        )
    )
    with pytest.raises(HTTPException) as exc_info:
        admit_message_knowledge_scope(
            graph_input,
            assistant_id="lead_agent",
            app_config=_scope_enabled_config(),
            agent_config=None,
            authorized_dataset_ids=visible,
        )
    assert exc_info.value.status_code == 403
