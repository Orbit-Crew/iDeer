"""Focused tests for the management-side RAGFlow client (PATCH-001 externalization).

The harness client stays the upstream read-only client; these tests pin the
write/management endpoint shapes externalized to
`app.agentplatform.knowledge.ragflow_admin_client` (Wave 0-C item 70) and
the `document_ids` retrieval contract shared with the extension-side
compat client (PR #233 review fix).
"""

import inspect
import json

import httpx
import pytest
from agentplatform_extension.knowledge.ragflow_compat import RAGFlowDocumentScopedClient

from app.agentplatform.knowledge.ragflow_admin_client import RAGFlowAdminClient, RAGFlowAPIError, RAGFlowConnectionError, RAGFlowProtocolError
from deerflow.community.ragflow.client import RAGFlowClient


def _admin_client(handler) -> RAGFlowAdminClient:
    return RAGFlowAdminClient(
        base_url="http://ragflow.test",
        api_key="ragflow-secret",
        transport=httpx.MockTransport(handler),
    )


def test_harness_client_stays_read_only() -> None:
    """The externalized endpoints must not creep back into the harness client."""
    admin_only = (
        "upload_document",
        "create_dataset",
        "parse_document",
        "get_document_status",
        "delete_document",
        "list_dataset_documents",
    )
    for name in admin_only:
        assert not hasattr(RAGFlowClient, name), f"harness client must not own {name}"
        assert hasattr(RAGFlowAdminClient, name), f"admin client must own {name}"


def test_retrieve_document_ids_contract() -> None:
    """Every retrieve entry point accepts `document_ids` (default None).

    Upstream v2.2.0 added the parameter to the harness `retrieve` itself
    (the scoped provider path passes it through), so the harness, app-side
    and extension-side clients all accept it; None keeps the request body
    identical to the unscoped form.
    """
    for client in (RAGFlowClient, RAGFlowAdminClient, RAGFlowDocumentScopedClient):
        parameters = inspect.signature(client.retrieve).parameters
        assert "document_ids" in parameters, f"{client.__name__} must accept document_ids"
        assert parameters["document_ids"].default is None


@pytest.mark.anyio
async def test_admin_client_retrieve_sends_document_ids() -> None:
    """The inherited document-scoped retrieve writes document_ids into the body."""
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "POST"
        assert request.url == httpx.URL("http://ragflow.test/api/v1/retrieval")
        assert json.loads(request.content) == {
            "question": "annual leave",
            "dataset_ids": ["dataset-1"],
            "page_size": 8,
            "similarity_threshold": 0.2,
            "vector_similarity_weight": 0.3,
            "top_k": 256,
            "document_ids": ["doc-1", "doc-2"],
        }
        return httpx.Response(200, json={"code": 0, "data": {"chunks": [], "total": 0}})

    client = _admin_client(handler)

    result = await client.retrieve("annual leave", dataset_ids=["dataset-1"], document_ids=["doc-1", "doc-2"])

    assert result == {"chunks": [], "total": 0}
    assert len(requests) == 1


@pytest.mark.anyio
async def test_admin_client_retrieve_without_document_ids_matches_upstream_body() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert "document_ids" not in json.loads(request.content)
        return httpx.Response(200, json={"code": 0, "data": {"chunks": [], "total": 0}})

    client = _admin_client(handler)

    await client.retrieve("annual leave", dataset_ids=["dataset-1"])


@pytest.mark.anyio
async def test_admin_client_inherits_read_methods() -> None:
    """Read methods stay on the inherited upstream path (no files seam)."""

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url == httpx.URL("http://ragflow.test/api/v1/datasets?ids=dataset-1")
        return httpx.Response(200, json={"code": 0, "data": [{"id": "dataset-1", "name": "HR Policies"}], "total": 1})

    client = _admin_client(handler)
    assert await client.list_datasets(dataset_id="dataset-1") == [{"id": "dataset-1", "name": "HR Policies"}]


@pytest.mark.anyio
async def test_upload_document_posts_multipart_and_returns_id() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "POST"
        assert request.url == httpx.URL("http://ragflow.test/api/v1/datasets/dataset-1/documents")
        assert request.headers["content-type"].startswith("multipart/form-data")
        body = request.read()
        assert b"guide.txt" in body
        assert b"hello" in body
        return httpx.Response(200, json={"code": 0, "data": [{"id": "doc-1"}]})

    client = _admin_client(handler)

    assert await client.upload_document("dataset-1", filename="guide.txt", content=b"hello", mime_type="text/plain") == "doc-1"
    assert len(requests) == 1


@pytest.mark.anyio
async def test_upload_document_accepts_object_data_shape() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 0, "data": {"id": "doc-2"}})

    client = _admin_client(handler)

    assert await client.upload_document("dataset-1", filename="guide.txt", content=b"hello", mime_type="text/plain") == "doc-2"


@pytest.mark.anyio
async def test_upload_document_requires_a_document_id() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 0, "data": {"name": "no-id"}})

    client = _admin_client(handler)

    with pytest.raises(RAGFlowProtocolError, match="no document ID"):
        await client.upload_document("dataset-1", filename="guide.txt", content=b"hello", mime_type="text/plain")


@pytest.mark.anyio
async def test_upload_document_error_body_redacts_api_key() -> None:
    """The multipart branch keeps the harness error normalization contract."""

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 102, "message": "invalid credential ragflow-secret"})

    client = _admin_client(handler)

    with pytest.raises(RAGFlowAPIError) as exc_info:
        await client.upload_document("dataset-1", filename="guide.txt", content=b"hello", mime_type="text/plain")

    assert "ragflow-secret" not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)


@pytest.mark.anyio
async def test_multipart_timeout_is_english_and_does_not_leak_api_key() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out with ragflow-secret", request=request)

    client = RAGFlowAdminClient(
        base_url="http://ragflow.test",
        api_key="ragflow-secret",
        timeout=2,
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(RAGFlowConnectionError) as exc_info:
        await client.upload_document("dataset-1", filename="guide.txt", content=b"hello", mime_type="text/plain")

    assert str(exc_info.value) == "RAGFlow request timed out after 2 seconds."
    assert "ragflow-secret" not in str(exc_info.value)


@pytest.mark.anyio
async def test_multipart_connection_error_redacts_api_key() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused ragflow-secret", request=request)

    client = _admin_client(handler)

    with pytest.raises(RAGFlowConnectionError) as exc_info:
        await client.upload_document("dataset-1", filename="guide.txt", content=b"hello", mime_type="text/plain")

    assert "ConnectError" in str(exc_info.value)
    assert "ragflow-secret" not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)


@pytest.mark.anyio
async def test_multipart_http_error_body_cannot_echo_api_key() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="unauthorized: ragflow-secret")

    client = _admin_client(handler)

    with pytest.raises(RAGFlowProtocolError) as exc_info:
        await client.upload_document("dataset-1", filename="guide.txt", content=b"hello", mime_type="text/plain")

    assert str(exc_info.value) == "RAGFlow request failed (HTTP 401)."
    assert "ragflow-secret" not in str(exc_info.value)


@pytest.mark.anyio
async def test_multipart_http_error_json_code_is_normalized_and_redacted() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"code": 109, "message": "server fault with ragflow-secret"})

    client = _admin_client(handler)

    with pytest.raises(RAGFlowAPIError) as exc_info:
        await client.upload_document("dataset-1", filename="guide.txt", content=b"hello", mime_type="text/plain")

    assert exc_info.value.code == 109
    assert "ragflow-secret" not in str(exc_info.value)
    assert "[REDACTED]" in str(exc_info.value)


@pytest.mark.anyio
async def test_multipart_invalid_json_response_is_normalized_in_english() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not-json")

    client = _admin_client(handler)

    with pytest.raises(RAGFlowProtocolError, match="RAGFlow returned invalid JSON"):
        await client.upload_document("dataset-1", filename="guide.txt", content=b"hello", mime_type="text/plain")


@pytest.mark.anyio
async def test_parse_uses_chunks_endpoint_with_document_ids() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url == httpx.URL("http://ragflow.test/api/v1/datasets/dataset-1/chunks")
        assert json.loads(request.content) == {"document_ids": ["document-1"]}
        return httpx.Response(200, json={"code": 0, "data": {}})

    client = _admin_client(handler)
    await client.parse_document("dataset-1", "document-1")


@pytest.mark.anyio
async def test_delete_sends_nonempty_ids_json_array() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "DELETE"
        assert request.url == httpx.URL("http://ragflow.test/api/v1/datasets/dataset-1/documents")
        assert json.loads(request.content) == {"ids": ["document-1"]}
        return httpx.Response(200, json={"code": 0, "data": {}})

    client = _admin_client(handler)
    await client.delete_document("dataset-1", "document-1")

    with pytest.raises(ValueError, match="document_id must not be empty"):
        await client.delete_document("dataset-1", "")


@pytest.mark.anyio
async def test_document_status_uses_id_filtered_documents_list() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url == httpx.URL("http://ragflow.test/api/v1/datasets/dataset-1/documents?id=document-1&page=1&page_size=1")
        return httpx.Response(200, json={"code": 0, "data": {"docs": [{"id": "document-1", "run": "DONE"}]}})

    client = _admin_client(handler)
    assert await client.get_document_status("dataset-1", "document-1") == "ready"


@pytest.mark.anyio
async def test_create_dataset_posts_name_and_returns_id() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "POST"
        assert request.url.path == "/api/v1/datasets"
        assert json.loads(request.content) == {"name": "ideer-kb-abc12234-rev1-ef567890"}
        return httpx.Response(200, json={"code": 0, "data": {"id": "dataset-9", "name": "ideer-kb-abc12234-rev1-ef567890"}})

    client = _admin_client(handler)

    assert await client.create_dataset(name="ideer-kb-abc12234-rev1-ef567890") == "dataset-9"
    assert len(requests) == 1


@pytest.mark.anyio
async def test_create_dataset_requires_a_dataset_id() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 0, "data": {"name": "no-id"}})

    client = _admin_client(handler)

    with pytest.raises(RAGFlowProtocolError, match="no dataset ID"):
        await client.create_dataset(name="ideer-kb-abc12234-rev1-ef567890")


@pytest.mark.anyio
async def test_list_dataset_documents_fetches_every_page() -> None:
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        page = int(request.url.params["page"])
        if page == 1:
            docs = [{"id": f"doc-{index}", "name": f"doc-{index}.txt"} for index in range(100)]
        elif page == 2:
            docs = [{"id": "doc-100", "name": "doc-100.txt"}]
        else:
            pytest.fail(f"unexpected page {page}")
        return httpx.Response(200, json={"code": 0, "data": {"docs": docs, "total": 101}})

    client = _admin_client(handler)

    documents = await client.list_dataset_documents("dataset-1")

    assert len(documents) == 101
    assert documents[0] == {"id": "doc-0", "name": "doc-0.txt"}
    assert [request.url.params["page"] for request in requests] == ["1", "2"]


@pytest.mark.anyio
async def test_list_dataset_documents_accepts_plain_list_shape() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 0, "data": [{"id": "doc-1", "name": "doc-1.txt"}]})

    client = _admin_client(handler)

    assert await client.list_dataset_documents("dataset-1") == [{"id": "doc-1", "name": "doc-1.txt"}]


@pytest.mark.anyio
async def test_parse_document_uses_the_batch_endpoint() -> None:
    """Parsing uses the provider's chunks batch endpoint."""
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "POST"
        assert request.url.path == "/api/v1/datasets/dataset-1/chunks"
        assert json.loads(request.content) == {"document_ids": ["doc-9"]}
        return httpx.Response(200, json={"code": 0, "data": True})

    client = _admin_client(handler)

    await client.parse_document("dataset-1", "doc-9")
    assert len(requests) == 1


@pytest.mark.anyio
async def test_document_status_resolves_through_the_list_endpoint() -> None:
    """RAGFlow v0.27+ single-document GET returns non-JSON; statuses come
    from the list endpoint (real-provider acceptance, M4 ticket 06)."""
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.url.path == "/api/v1/datasets/dataset-1/documents"
        return httpx.Response(
            200,
            json={
                "code": 0,
                "data": {"docs": [{"id": "doc-9", "run": "DONE"}], "total": 1},
            },
        )

    client = _admin_client(handler)

    assert await client.get_document_status("dataset-1", "doc-9") == "ready"
    assert len(requests) == 1


@pytest.mark.anyio
async def test_document_status_reports_missing_document_without_guessing() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 0, "data": {"docs": [], "total": 0}})

    client = _admin_client(handler)

    with pytest.raises(RAGFlowProtocolError, match="no matching document"):
        await client.get_document_status("dataset-1", "doc-missing")


@pytest.mark.anyio
async def test_delete_document_sends_a_json_body() -> None:
    """RAGFlow v0.27+ rejects the legacy query-parameter DELETE form
    (real-provider acceptance, M4 ticket 06)."""
    requests: list[httpx.Request] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "DELETE"
        assert request.url.path == "/api/v1/datasets/dataset-1/documents"
        assert json.loads(request.content) == {"ids": ["doc-9"]}
        return httpx.Response(200, json={"code": 0, "data": True})

    client = _admin_client(handler)

    await client.delete_document("dataset-1", "doc-9")
    assert len(requests) == 1
