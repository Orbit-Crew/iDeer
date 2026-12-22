"""``document_ids`` retrieval compatibility for the unpatched harness RAGFlow client.

The harness ``deerflow.community.ragflow.client`` is kept at zero diff
against the pinned upstream baseline (PATCH-001 retired), and its
``retrieve`` carries no ``document_ids`` parameter. Scoped knowledge
search freezes a per-dataset document allowlist and passes it through
``tools._retrieve_dataset_groups`` into ``client.retrieve``, so the
extension side restores that parameter here instead of patching the
harness. The app-side management client
(``app.agentplatform.knowledge.ragflow_admin_client``) inherits from
``RAGFlowDocumentScopedClient`` so both retrieval paths share one
implementation of the request body.
"""

from __future__ import annotations

from typing import Any

from deerflow.community.ragflow.client import RAGFlowClient, RAGFlowProtocolError


class RAGFlowDocumentScopedClient(RAGFlowClient):
    """Harness read-only client with ``document_ids`` retrieval support."""

    async def retrieve(
        self,
        query: str,
        *,
        dataset_ids: list[str],
        page_size: int = 8,
        similarity_threshold: float = 0.2,
        vector_similarity_weight: float = 0.3,
        top_k: int = 256,
        document_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Retrieve chunks from an explicit, non-empty dataset allowlist.

        Mirrors the upstream ``retrieve`` request body; ``document_ids``
        (when not None) narrows retrieval to the frozen provider-document
        allowlist. ``None`` keeps the request byte-identical to upstream.
        """
        if not dataset_ids or not all(isinstance(dataset_id, str) and dataset_id.strip() for dataset_id in dataset_ids):
            raise ValueError("dataset_ids must contain at least one dataset ID")

        request_body: dict[str, object] = {
            "question": query,
            "dataset_ids": dataset_ids,
            "page_size": page_size,
            "similarity_threshold": similarity_threshold,
            "vector_similarity_weight": vector_similarity_weight,
            "top_k": top_k,
        }
        if document_ids is not None:
            request_body["document_ids"] = document_ids

        payload = await self._request("POST", "/retrieval", json=request_body)
        data = payload.get("data")
        if not isinstance(data, dict):
            raise RAGFlowProtocolError("RAGFlow returned an invalid retrieval result.")
        return data


def build_document_scoped_client(settings: Any) -> RAGFlowDocumentScopedClient:
    """Build the compat client from validated RAGFlow retrieval settings.

    Mirrors ``deerflow.community.ragflow.tools._build_client`` wiring
    (base_url/api_key/timeout) so the compat path shares the harness
    tools' credential handling.
    """
    from deerflow.community.ragflow import tools as provider

    api_key = provider._api_key(settings)
    if api_key is None:  # Guarded by _settings_or_error; keeps this helper total.
        raise ValueError("RAGFlow API key is missing")
    return RAGFlowDocumentScopedClient(
        base_url=str(settings.base_url).rstrip("/"),
        api_key=api_key,
        timeout=settings.timeout,
    )
