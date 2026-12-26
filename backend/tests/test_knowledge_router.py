from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from _router_auth_helpers import make_authed_test_app
from fastapi.testclient import TestClient

from app.gateway.auth.models import User
from app.gateway.deps import get_config
from app.gateway.routers import knowledge
from deerflow.community.ragflow import provider as ragflow_provider


def _config(
    *,
    enabled: bool = True,
    api_key: str | None = "ragflow-secret",
    scope_selection_enabled: bool = False,
    datasets: list[str] | None = None,
    provider: str = "deerflow.community.ragflow.tools:knowledge_search_tool",
) -> SimpleNamespace:
    tool = SimpleNamespace(
        use=provider,
        model_extra={
            "base_url": "http://ragflow.test",
            "api_key": api_key,
            "timeout": 30,
            **({"datasets": datasets} if datasets is not None else {}),
        },
    )
    return SimpleNamespace(
        knowledge_base=SimpleNamespace(
            enabled=enabled,
            scope_selection_enabled=scope_selection_enabled,
        ),
        get_tool_config=lambda name: tool if name == "knowledge_search" else None,
    )


def _user() -> User:
    return User(
        email="router-test@example.com",
        password_hash="x",
        system_role="user",
    )


def _app(
    monkeypatch: pytest.MonkeyPatch,
    client: object,
    *,
    config: SimpleNamespace | None = None,
):
    app = make_authed_test_app(user_factory=_user)
    app.include_router(knowledge.router)
    app.dependency_overrides[get_config] = lambda: config or _config()
    monkeypatch.setattr(
        ragflow_provider,
        "build_ragflow_retrieval_client",
        lambda settings: client,
    )
    return app


def _enable_scope_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        knowledge,
        "load_agent_config",
        lambda name, *, user_id: SimpleNamespace(
            name=name,
            tool_groups=["knowledge"],
        ),
    )


def _assert_catalog_governance_denied(response, ragflow: SimpleNamespace) -> None:
    """iDeer fails closed on raw provider catalog enumeration.

    ``routers/knowledge.py`` raises 403 before ``_scope_catalog``/provider
    resolution, until Resource Governance visibility filtering is attached
    (use ``/api/resources``). The upstream 200/404/409 catalog behaviour is
    therefore intentionally unreachable; pin the gate and that no provider
    call leaks past it, mirroring ``test_weknora_extension.py``.
    """
    assert response.status_code == 403
    assert "Resource Governance" in response.json()["detail"]
    ragflow.list_datasets.assert_not_awaited()
    if hasattr(ragflow, "list_documents"):
        ragflow.list_documents.assert_not_awaited()


def test_retrieval_catalog_datasets_is_governance_denied_before_allowlist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_scope_catalog(monkeypatch)
    ragflow = SimpleNamespace(
        list_datasets=AsyncMock(
            side_effect=[
                [
                    {
                        "id": "dataset-1",
                        "name": "Policies",
                        "embedding_model": "embed-a",
                        "chunk_count": 3,
                    }
                ],
                [
                    {
                        "id": "dataset-2",
                        "name": "Empty",
                        "embedding_model": "",
                        "chunk_count": 0,
                    }
                ],
            ]
        )
    )
    config = _config(
        scope_selection_enabled=True,
        datasets=["dataset-1", "dataset-2"],
    )

    with TestClient(_app(monkeypatch, ragflow, config=config)) as client:
        response = client.get(
            "/api/knowledge/retrieval-catalog/datasets",
            params={"agent_name": "researcher", "page": 1, "page_size": 20},
        )

    _assert_catalog_governance_denied(response, ragflow)


def test_retrieval_catalog_datasets_denies_main_assistant_at_governance_gate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_scope_catalog(monkeypatch)
    ragflow = SimpleNamespace(
        list_datasets=AsyncMock(
            return_value=[
                {
                    "id": "dataset-1",
                    "name": "Policies",
                    "embedding_model": "embed-a",
                    "chunk_count": 3,
                }
            ]
        )
    )
    config = _config(scope_selection_enabled=True, datasets=["dataset-1"])

    with TestClient(_app(monkeypatch, ragflow, config=config)) as client:
        response = client.get(
            "/api/knowledge/retrieval-catalog/datasets",
            params={"agent_name": "lead_agent"},
        )

    _assert_catalog_governance_denied(response, ragflow)


def test_retrieval_catalog_documents_is_governance_denied_without_provider_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_scope_catalog(monkeypatch)
    ragflow = SimpleNamespace(
        list_datasets=AsyncMock(),
        list_documents=AsyncMock(),
    )
    config = _config(scope_selection_enabled=True, datasets=["dataset-1"])

    with TestClient(_app(monkeypatch, ragflow, config=config)) as client:
        response = client.get(
            "/api/knowledge/retrieval-catalog/datasets/dataset-2/documents",
            params={"agent_name": "researcher"},
        )

    _assert_catalog_governance_denied(response, ragflow)


def test_retrieval_catalog_documents_denies_before_provider_listing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _enable_scope_catalog(monkeypatch)
    ragflow = SimpleNamespace(
        list_datasets=AsyncMock(
            return_value=[
                {
                    "id": "dataset-1",
                    "name": "Policies",
                    "embedding_model": "embed-a",
                    "chunk_count": 3,
                }
            ]
        ),
        list_documents=AsyncMock(
            return_value={
                "code": 0,
                "data": {
                    "total": 3,
                    "docs": [
                        {
                            "id": "doc-1",
                            "name": "Ready.pdf",
                            "run": "DONE",
                            "chunk_count": 2,
                        },
                        {
                            "id": "doc-2",
                            "name": "Parsing.pdf",
                            "run": "RUNNING",
                            "chunk_count": 0,
                        },
                        {
                            "id": "doc-3",
                            "name": "Empty.pdf",
                            "run": "DONE",
                            "chunk_count": 0,
                        },
                    ],
                },
            }
        ),
    )
    config = _config(scope_selection_enabled=True, datasets=["dataset-1"])

    with TestClient(_app(monkeypatch, ragflow, config=config)) as client:
        response = client.get(
            "/api/knowledge/retrieval-catalog/datasets/dataset-1/documents",
            params={
                "agent_name": "researcher",
                "search": "ready",
                "page": 2,
                "page_size": 10,
            },
        )

    _assert_catalog_governance_denied(response, ragflow)


@pytest.mark.parametrize(
    "config",
    [
        _config(enabled=False, scope_selection_enabled=True),
        _config(scope_selection_enabled=False),
        _config(
            scope_selection_enabled=True,
            provider=("deerflow.community.lightrag.tools:knowledge_search_tool"),
        ),
    ],
)
def test_retrieval_catalog_governance_gate_precedes_capability_checks(
    monkeypatch: pytest.MonkeyPatch,
    config: SimpleNamespace,
) -> None:
    _enable_scope_catalog(monkeypatch)
    ragflow = SimpleNamespace(list_datasets=AsyncMock())

    with TestClient(_app(monkeypatch, ragflow, config=config)) as client:
        response = client.get(
            "/api/knowledge/retrieval-catalog/datasets",
            params={"agent_name": "researcher"},
        )

    # The governance gate precedes capability checks, so unavailable
    # capabilities still surface as 403, not the upstream 409.
    _assert_catalog_governance_denied(response, ragflow)


def test_management_routes_are_not_exposed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with TestClient(_app(monkeypatch, SimpleNamespace())) as client:
        assert client.get("/api/knowledge/datasets").status_code == 404
        assert (
            client.post(
                "/api/knowledge/datasets",
                json={"name": "Deferred"},
            ).status_code
            == 404
        )
        assert client.get("/api/knowledge/events").status_code == 404
