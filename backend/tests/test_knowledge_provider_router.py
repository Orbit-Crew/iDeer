from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import quote

import pytest
from _router_auth_helpers import make_authed_test_app
from fastapi.testclient import TestClient

from app.gateway.auth.models import User
from app.gateway.deps import get_config
from app.gateway.routers import knowledge
from deerflow.extensions import ExtensionRegistry, reset_loaded_extensions
from deerflow.knowledge import KnowledgeCapabilities, RetrievalCatalogPage
from deerflow.knowledge.providers import GENERIC_KNOWLEDGE_TOOL


def setup_provider(operations):
    provider = SimpleNamespace(
        capabilities=KnowledgeCapabilities(operations=frozenset(operations)),
        search=AsyncMock(),
        search_scoped=AsyncMock(),
        catalog=AsyncMock(return_value=RetrievalCatalogPage(items=[{"id": "tenant:private/kb", "name": "Private", "selectable": True}], page=1, page_size=20, total=1)),
        documents=AsyncMock(return_value=RetrievalCatalogPage(items=[], page=1, page_size=20, total=0)),
    )
    registry = ExtensionRegistry()
    with registry.attributed_to("test:install"):
        registry.knowledge_provider("test", provider)
    user = User(email="catalog@example.com", password_hash="x", system_role="user")
    app = make_authed_test_app(user_factory=lambda: user, bind_current_user=True)
    app.state.extensions = registry.build()
    app.include_router(knowledge.router)
    tool = SimpleNamespace(use=GENERIC_KNOWLEDGE_TOOL, model_extra={"provider": "test"})
    config = SimpleNamespace(knowledge_base=SimpleNamespace(enabled=True, scope_selection_enabled=True), get_tool_config=lambda _: tool)
    app.dependency_overrides[get_config] = lambda: config
    return app, provider, user


@pytest.fixture(autouse=True)
def no_singleton_provider():
    reset_loaded_extensions()
    yield
    reset_loaded_extensions()


def _assert_catalog_governance_denied(response, provider) -> None:
    """iDeer fails closed on raw provider catalog enumeration.

    ``routers/knowledge.py`` raises 403 before ``_scope_catalog``/provider
    resolution, until Resource Governance visibility filtering is attached
    (use ``/api/resources``). Provider error/status mapping in
    ``_catalog_result`` is therefore unreachable from these routes; pin the
    gate and that no provider method is called past it.
    """
    assert response.status_code == 403
    assert "Resource Governance" in response.json()["detail"]
    provider.catalog.assert_not_awaited()
    provider.documents.assert_not_awaited()


def test_capabilities_omit_catalog_and_catalog_route_is_governance_denied():
    app, provider, user = setup_provider({"search", "catalog", "dataset_filter"})
    with TestClient(app) as client:
        cap = client.get("/api/knowledge/capabilities?agent_name=lead_agent")
        response = client.get("/api/knowledge/retrieval-catalog/datasets?agent_name=lead_agent&user_id=mallory")
    assert cap.json() == {"operations": ["dataset_filter", "search"], "scope_selection_enabled": False}
    # The catalog itself is governance-denied before identity is projected
    # into a provider context, so a client-supplied user_id never reaches
    # the provider at all.
    _assert_catalog_governance_denied(response, provider)


def test_search_only_provider_capabilities_and_governance_denied_catalog():
    app, provider, _ = setup_provider({"search"})
    with TestClient(app) as client:
        response = client.get("/api/knowledge/capabilities?agent_name=lead_agent")
        assert response.json() == {"operations": ["search"], "scope_selection_enabled": False}
        catalog = client.get("/api/knowledge/retrieval-catalog/datasets?agent_name=lead_agent")
    _assert_catalog_governance_denied(catalog, provider)


def test_capabilities_exclude_catalog_and_documents_until_governance():
    app, _, _ = setup_provider({"search", "catalog", "documents", "dataset_filter", "document_filter"})
    with TestClient(app) as client:
        response = client.get("/api/knowledge/capabilities?agent_name=lead_agent")
    assert response.status_code == 200
    assert response.json() == {
        "operations": ["dataset_filter", "document_filter", "search"],
        "scope_selection_enabled": False,
    }


def test_catalog_without_document_capability_never_calls_documents():
    app, provider, _ = setup_provider({"search", "catalog", "dataset_filter"})
    with TestClient(app) as client:
        response = client.get("/api/knowledge/retrieval-catalog/datasets/private/documents?agent_name=lead_agent")
    _assert_catalog_governance_denied(response, provider)


def test_document_route_accepts_opaque_id_and_denies_at_governance_gate():
    app, provider, _ = setup_provider({"search", "catalog", "documents", "dataset_filter", "document_filter"})
    dataset_id = "tenant:private/kb with spaces"
    with TestClient(app) as client:
        response = client.get(f"/api/knowledge/retrieval-catalog/datasets/{quote(dataset_id, safe='')}/documents?agent_name=lead_agent")
    # Opaque IDs still reach the route (no UUID-syntax rejection), but the
    # governance gate denies enumeration before the provider sees the ID.
    _assert_catalog_governance_denied(response, provider)


@pytest.mark.parametrize(("length", "status"), [(256, 403), (257, 422)])
def test_document_route_preserves_bounded_opaque_id_or_rejects_it(length, status):
    app, provider, _ = setup_provider({"search", "catalog", "documents", "dataset_filter", "document_filter"})
    dataset_id = "😀" * length
    with TestClient(app) as client:
        response = client.get(f"/api/knowledge/retrieval-catalog/datasets/{quote(dataset_id, safe='')}/documents?agent_name=lead_agent")
    assert response.status_code == status
    # 256 chars passes path validation and reaches the governance gate;
    # 257 chars is rejected by validation first. Neither reaches the provider.
    if status == 403:
        assert "Resource Governance" in response.json()["detail"]
    provider.documents.assert_not_awaited()


def test_catalog_governance_denial_is_safe_and_never_calls_provider():
    app, provider, _ = setup_provider({"search", "catalog", "dataset_filter"})
    provider.catalog.side_effect = RuntimeError("credential=secret")
    with TestClient(app) as client:
        response = client.get("/api/knowledge/retrieval-catalog/datasets?agent_name=lead_agent")
    assert response.status_code == 403
    assert "Resource Governance" in response.json()["detail"]
    assert "secret" not in response.text
    provider.catalog.assert_not_awaited()
    provider.search.assert_not_awaited()


def test_governance_denial_never_reaches_malformed_provider_catalog():
    app, provider, _ = setup_provider({"search", "catalog", "dataset_filter"})
    provider.catalog.return_value = {"items": [], "page": 1, "page_size": 20, "total": 0, "api_key": "secret"}
    with TestClient(app) as client:
        response = client.get("/api/knowledge/retrieval-catalog/datasets?agent_name=lead_agent")
    _assert_catalog_governance_denied(response, provider)
    assert "secret" not in response.text
