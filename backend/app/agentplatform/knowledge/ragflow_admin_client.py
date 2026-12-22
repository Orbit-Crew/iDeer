"""Management-side RAGFlow client for the knowledge domain.

The harness client (`deerflow.community.ragflow.client`) is the upstream
read-only retrieval client and stays at zero diff against the pinned
upstream baseline (PATCH-001 retired, Wave 0-C item 70). The write and
management endpoints — document upload/parse, dataset creation, document
status/delete, and document listing — are AgentPlatform capabilities and
live here, outside the harness.

Retrieval runs through the extension-side
`RAGFlowDocumentScopedClient`, which restores the `document_ids`
request-body parameter the scoped-search and retrieval-test callers
depend on; the upstream harness `retrieve` has no such parameter.
"""

from __future__ import annotations

from typing import Any

import httpx
from agentplatform_extension.knowledge.ragflow_compat import RAGFlowDocumentScopedClient

from deerflow.community.ragflow.client import (
    RAGFlowAPIError,
    RAGFlowConnectionError,
    RAGFlowProtocolError,
)

_DATASET_PAGE_SIZE = 100
_MAX_DATASET_PAGES = 100

__all__ = [
    "RAGFlowAdminClient",
    "RAGFlowAPIError",
    "RAGFlowConnectionError",
    "RAGFlowProtocolError",
]


class RAGFlowAdminClient(RAGFlowDocumentScopedClient):
    """Document-scoped read client plus the v0.27+ write/management endpoints.

    `list_datasets` and the error contract are inherited from the harness
    client; `retrieve(document_ids=...)` comes from the extension-side
    document-scoped client shared with the scoped-search legacy path. The
    write methods carry the endpoint shapes validated against a real
    RAGFlow v0.27.1 isolated stack (M4 ticket 06): batch parse via
    `/datasets/{id}/chunks`, single-document status resolved through the
    list endpoint (single-document GET returns non-JSON), and delete with a
    JSON body (the legacy `ids` query-parameter form is rejected).
    """

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, object] | list[tuple[str, str]] | None = None,
        json: dict[str, Any] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
    ) -> dict[str, Any]:
        if files is None:
            return await super()._request(method, path, params=params, json=json)

        # Multipart branch: the upstream `_request` has no seam for `files`,
        # so this mirrors its request construction and error normalization.
        # If upstream changes its normalization, update both.
        request_headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }
        client_kwargs: dict[str, Any] = {
            "base_url": f"{self.base_url}/api/v1",
            "headers": request_headers,
            "timeout": self.timeout,
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        try:
            async with httpx.AsyncClient(**client_kwargs) as client:
                response = await client.request(method, path, params=params, json=json, files=files)
        except httpx.TimeoutException:
            raise RAGFlowConnectionError(f"RAGFlow request timed out after {self.timeout:g} seconds.") from None
        except httpx.RequestError as exc:
            detail = self._redact(exc)
            raise RAGFlowConnectionError(f"{type(exc).__name__}: {detail}") from None

        if response.is_error:
            try:
                error_payload = response.json()
            except ValueError:
                error_payload = None
            if isinstance(error_payload, dict) and error_payload.get("code") not in (None, 0):
                message = self._redact(error_payload.get("message") or f"RAGFlow API error (HTTP {response.status_code})")
                raise RAGFlowAPIError(message, code=error_payload.get("code"))
            raise RAGFlowProtocolError(f"RAGFlow request failed (HTTP {response.status_code}).")

        try:
            payload = response.json()
        except ValueError:
            raise RAGFlowProtocolError("RAGFlow returned invalid JSON.") from None
        if not isinstance(payload, dict):
            raise RAGFlowProtocolError("RAGFlow returned a non-object JSON payload.")

        code = payload.get("code")
        if code != 0:
            message = self._redact(payload.get("message") or "RAGFlow request failed.")
            raise RAGFlowAPIError(message, code=code)
        return payload

    async def upload_document(
        self,
        dataset_id: str,
        *,
        filename: str,
        content: bytes,
        mime_type: str,
    ) -> str:
        payload = await self._request(
            "POST",
            f"/datasets/{dataset_id}/documents",
            files={"file": (filename, content, mime_type)},
        )
        data = payload.get("data")
        if isinstance(data, list) and data and isinstance(data[0], dict):
            document_id = data[0].get("id")
        elif isinstance(data, dict):
            document_id = data.get("id")
        else:
            document_id = None
        if not isinstance(document_id, str) or not document_id:
            raise RAGFlowProtocolError("RAGFlow returned no document ID.")
        return document_id

    async def create_dataset(self, name: str, *, embedding_model: str | None = None) -> str:
        body: dict[str, Any] = {"name": name}
        if embedding_model:
            body["embedding_model"] = embedding_model
        payload = await self._request("POST", "/datasets", json=body)
        data = payload.get("data")
        dataset_id = data.get("id") if isinstance(data, dict) else None
        if not isinstance(dataset_id, str) or not dataset_id:
            raise RAGFlowProtocolError("RAGFlow returned no dataset ID.")
        return dataset_id

    async def parse_document(self, dataset_id: str, document_id: str) -> None:
        if not isinstance(document_id, str) or not document_id.strip():
            raise ValueError("document_id must not be empty")
        await self._request("POST", f"/datasets/{dataset_id}/chunks", json={"document_ids": [document_id]})

    async def get_document_status(self, dataset_id: str, document_id: str) -> str:
        payload = await self._request(
            "GET",
            f"/datasets/{dataset_id}/documents",
            params={"id": document_id, "page": 1, "page_size": 1},
        )
        data = payload.get("data")
        items = data.get("docs") if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise RAGFlowProtocolError("RAGFlow returned an invalid document list.")
        document = next((item for item in items if isinstance(item, dict) and str(item.get("id")) == document_id), None)
        if document is None:
            raise RAGFlowProtocolError("RAGFlow returned no matching document.")
        value = str(document.get("run") or document.get("status") or "").upper()
        if value in {"DONE", "READY", "SUCCESS", "3"}:
            return "ready"
        if value in {"FAIL", "FAILED", "ERROR", "4"}:
            return "failed"
        return "processing"

    async def delete_document(self, dataset_id: str, document_id: str) -> None:
        if not isinstance(document_id, str) or not document_id.strip():
            raise ValueError("document_id must not be empty")
        # RAGFlow v0.27+ expects a JSON body on this DELETE endpoint; the
        # legacy `ids` query-parameter form is rejected (real-provider
        # acceptance, M4 ticket 06).
        await self._request("DELETE", f"/datasets/{dataset_id}/documents", json={"ids": [document_id]})

    async def list_dataset_documents(self, dataset_id: str) -> list[dict[str, Any]]:
        """Enumerate every document page of one dataset."""
        if not dataset_id.strip():
            raise ValueError("dataset_id must not be empty")
        documents: list[dict[str, Any]] = []
        for page in range(1, _MAX_DATASET_PAGES + 1):
            payload = await self._request(
                "GET",
                f"/datasets/{dataset_id}/documents",
                params={"page": page, "page_size": _DATASET_PAGE_SIZE},
            )
            data = payload.get("data")
            if isinstance(data, dict):
                items = data.get("docs")
                total = data.get("total")
            elif isinstance(data, list):
                items = data
                total = len(data)
            else:
                raise RAGFlowProtocolError("RAGFlow returned an invalid document list.")
            if not isinstance(items, list):
                raise RAGFlowProtocolError("RAGFlow returned an invalid document list.")
            documents.extend(item for item in items if isinstance(item, dict))
            has_valid_total = isinstance(total, int) and not isinstance(total, bool) and total >= 0
            if has_valid_total:
                if len(documents) >= total:
                    return documents
                if not items:
                    raise RAGFlowProtocolError("RAGFlow document listing ended before the reported total.")
            elif len(items) < _DATASET_PAGE_SIZE:
                return documents
        raise RAGFlowProtocolError(f"RAGFlow document listing exceeded {_MAX_DATASET_PAGES} pages.")
