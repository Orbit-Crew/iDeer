"""Regression for the `document_ids` retrieval capability (PR #233 review fix).

The harness RAGFlow client stays at zero diff against the upstream baseline
(PATCH-001 retired), so its `retrieve` has no `document_ids` parameter. The
extension-side compat client and the app-side management client restore it.
These tests drive the REAL call chains (`tools._retrieve_dataset_groups` and
`runtime_adapter._search_legacy_ragflow`) against a real client with
MockTransport, so a signature regression fails here instead of being masked
by test doubles (the FakeRAGFlowClient `**kwargs` shape that let the
original regression through).
"""

from __future__ import annotations

import json

import httpx
import pytest
from agentplatform_extension.knowledge import ragflow_compat
from agentplatform_extension.knowledge.ragflow_compat import RAGFlowDocumentScopedClient
from agentplatform_extension.knowledge.runtime_adapter import _search_legacy_ragflow

from deerflow.community.ragflow import tools as ragflow_tools

DATASET_ID = "dataset-1"
API_KEY = "ragflow-secret"


def _settings() -> ragflow_tools._RAGFlowRetrievalSettings:
    return ragflow_tools._RAGFlowRetrievalSettings.model_validate(
        {
            "base_url": "http://ragflow.test",
            "api_key": API_KEY,
            "timeout": 5,
        }
    )


def _dataset_payload(chunk_count: int = 3) -> list[dict]:
    return [{"id": DATASET_ID, "name": "HR Policies", "chunk_count": chunk_count, "embedding_model": "bge-m3"}]


def _record_retrieval_body(requests: list[httpx.Request]) -> dict:
    retrieval = [request for request in requests if request.url.path == "/api/v1/retrieval"]
    assert retrieval, "expected a POST /api/v1/retrieval request"
    return json.loads(retrieval[-1].content)


def _compat_client(handler) -> RAGFlowDocumentScopedClient:
    return RAGFlowDocumentScopedClient(
        base_url="http://ragflow.test",
        api_key=API_KEY,
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.anyio
async def test_compat_retrieve_writes_document_ids_into_request_body() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"code": 0, "data": {"chunks": [{"content": "hit"}], "total": 1}})

    client = _compat_client(handler)

    result = await client.retrieve("annual leave", dataset_ids=[DATASET_ID], document_ids=["doc-1", "doc-2"])

    assert result == {"chunks": [{"content": "hit"}], "total": 1}
    body = _record_retrieval_body(requests)
    assert body["document_ids"] == ["doc-1", "doc-2"]
    assert body["dataset_ids"] == [DATASET_ID]
    assert body["question"] == "annual leave"


@pytest.mark.anyio
async def test_compat_retrieve_without_document_ids_matches_upstream_body() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"code": 0, "data": {"chunks": [], "total": 0}})

    client = _compat_client(handler)

    await client.retrieve("annual leave", dataset_ids=[DATASET_ID])

    assert "document_ids" not in _record_retrieval_body(requests)


@pytest.mark.anyio
async def test_tools_retrieve_dataset_groups_passes_document_ids_to_real_client() -> None:
    """The harness `_retrieve_dataset_groups` contract must accept a client
    that carries `document_ids` through to the request body."""
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"code": 0, "data": {"chunks": [{"content": "hit"}], "total": 1}})

    client = _compat_client(handler)
    settings = _settings()
    groups = ragflow_tools._group_searchable_datasets([ragflow_tools._resolved_dataset(item) for item in _dataset_payload()])

    result = await ragflow_tools._retrieve_dataset_groups(
        client,
        settings,
        "annual leave",
        groups,
        document_ids_by_dataset={DATASET_ID: ["doc-1", "doc-2"]},
    )

    assert result["total"] == 1
    body = _record_retrieval_body(requests)
    assert body["document_ids"] == ["doc-1", "doc-2"]


@pytest.mark.anyio
async def test_search_legacy_ragflow_end_to_end_with_document_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    """The extension legacy search chain must reach a real retrieval request
    carrying the frozen document allowlist, without a TypeError."""
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/v1/datasets":
            return httpx.Response(200, json={"code": 0, "data": _dataset_payload(), "total": 1})
        if request.url.path == "/api/v1/retrieval":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "chunks": [{"content": "annual leave hit", "document_id": "doc-1", "similarity": 0.9}],
                        "doc_aggs": [{"doc_id": "doc-1", "doc_name": "guide.txt"}],
                        "total": 1,
                    },
                },
            )
        pytest.fail(f"unexpected request path {request.url.path}")

    settings = _settings()
    monkeypatch.setattr(ragflow_tools, "_settings_or_error", lambda: (settings, None))
    monkeypatch.setattr(
        ragflow_compat,
        "build_document_scoped_client",
        lambda _settings: _compat_client(handler),
    )

    async def provider_search(query: str) -> str:  # module name carries "ragflow"
        return query

    result = await _search_legacy_ragflow(
        provider_search,
        "annual leave",
        DATASET_ID,
        document_ids=("doc-1", "doc-2"),
    )

    assert isinstance(result, dict)
    assert not str(result).startswith("Error:")
    assert result["__agentplatform_model_text"]
    body = _record_retrieval_body(requests)
    assert body["document_ids"] == ["doc-1", "doc-2"]
    assert body["dataset_ids"] == [DATASET_ID]


@pytest.mark.anyio
async def test_search_legacy_ragflow_without_document_ids_still_works(monkeypatch: pytest.MonkeyPatch) -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/api/v1/datasets":
            return httpx.Response(200, json={"code": 0, "data": _dataset_payload(), "total": 1})
        return httpx.Response(200, json={"code": 0, "data": {"chunks": [], "total": 0}})

    settings = _settings()
    monkeypatch.setattr(ragflow_tools, "_settings_or_error", lambda: (settings, None))
    monkeypatch.setattr(
        ragflow_compat,
        "build_document_scoped_client",
        lambda _settings: _compat_client(handler),
    )

    async def provider_search(query: str) -> str:
        return query

    result = await _search_legacy_ragflow(provider_search, "annual leave", DATASET_ID)

    assert isinstance(result, dict)
    assert not str(result).startswith("Error:")
    assert "document_ids" not in _record_retrieval_body(requests)
