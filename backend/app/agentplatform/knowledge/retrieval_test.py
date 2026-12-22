"""Management retrieval tests against published Knowledge Revisions (M6 ticket 01).

An authorized user can probe a published (or superseded) Knowledge Revision
with a question and see the actual hits — without generating a chat answer.
This module reuses the official ``knowledge_search`` mechanics end to end:

- version mapping: the revision's own per-revision provider dataset plus the
  frozen per-revision document allowlist (``provider_doc_map_json``), exactly
  like run preparation freezes them;
- provider adaptation / parameter application: the ``knowledge_search`` tool
  settings (thresholds, candidate ``top_k``, timeout) feed the same retrieval
  call the tool makes; the test's ``top_k`` only bounds how many hits are
  requested and shown;
- projection: hits are projected through the same bounded, canonical-identity
  item projection as run retrieval receipts.

Everything is explicit: unsupported parameters are rejected, unknown
identifiers are indistinguishable from invisible ones, and every execution is
archived so it can be replayed later under the reader's *current* permission
without re-running the retrieval. No Agent Run, Tool Call, or chat citation is
fabricated.
"""

from __future__ import annotations

import asyncio
import inspect
import time
import uuid
from collections.abc import Callable
from typing import Any

from agentplatform_extension.knowledge.retrieval_receipts import project_retrieval_items
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agentplatform.knowledge.integrity import UNUSABLE_INTEGRITY
from app.agentplatform.knowledge.models import KnowledgeBase, KnowledgeRetrievalTest, KnowledgeRevision
from app.agentplatform.knowledge.revisions import can_manage_knowledge_revision
from app.agentplatform.resource_models import Resource
from app.agentplatform.resources.service import ResourceAction, ResourceActor, ResourceConflict, ResourceNotFound, ResourcePermissionDenied, ResourceService

MAX_TEST_QUERY_CHARS = 500
MAX_TEST_TOP_K = 20
DEFAULT_TEST_TOP_K = 8
MAX_TEST_PAGE_SIZE = 50
RETRIEVABLE_REVISION_STATUSES = frozenset({"published", "superseded", "ready"})

_SUPPORTED_PROFILE_KEYS = frozenset(("similarity_threshold", "vector_similarity_weight", "top_k"))
SUPPORTED_PROFILE_IDS = ("frozen", "configured")
_APPLIED_PARAMETER_KEYS = ("page_size", "similarity_threshold", "vector_similarity_weight", "top_k", "timeout")


class RetrievalTestUnavailable(RuntimeError):
    """The retrieval tooling is not configured in this deployment."""


class RetrievalTestStorageUnavailable(RuntimeError):
    """The retrieval test executed but storage refused to archive it."""


class KnowledgeRetrievalTestValidationError(ValueError):
    """Raised when a retrieval test request violates documented bounds."""


async def _official_retrieval_settings() -> Any | None:
    """Read the official knowledge_search tool settings (None if unconfigured)."""

    try:
        from deerflow.community.ragflow import tools as ragflow_tools
    except ImportError as exc:
        raise RetrievalTestUnavailable("knowledge retrieval is not available in this deployment") from exc
    settings, _error = ragflow_tools._settings_or_error()
    return settings


async def _ragflow_search(query: str, *, settings: Any, dataset_id: str, document_ids: list[str], applied: dict[str, Any]) -> dict[str, Any]:
    """Execute the retrieval through the official tool client and parameters."""

    from app.agentplatform.knowledge.ragflow import build_admin_client_from_settings

    # The management client keeps the `document_ids` retrieval parameter the
    # frozen allowlist needs; the upstream harness `retrieve` has none.
    client = build_admin_client_from_settings(settings)
    return await client.retrieve(
        query,
        dataset_ids=[dataset_id],
        page_size=int(applied["page_size"]),
        similarity_threshold=float(applied["similarity_threshold"]),
        vector_similarity_weight=float(applied["vector_similarity_weight"]),
        top_k=int(applied["top_k"]),
        document_ids=document_ids,
    )


def _provider_error_code(exc: Exception) -> str:
    if isinstance(exc, TimeoutError):
        return "timeout"
    from deerflow.community.ragflow.client import RAGFlowAPIError, RAGFlowConnectionError, RAGFlowProtocolError

    if isinstance(exc, RAGFlowConnectionError):
        return "connection_error"
    if isinstance(exc, RAGFlowProtocolError):
        return "protocol_error"
    if isinstance(exc, RAGFlowAPIError):
        return "provider_api_error"
    return "unexpected_error"


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


class KnowledgeRetrievalTestService:
    def __init__(
        self,
        session: AsyncSession,
        actor: ResourceActor,
        *,
        search: Callable[..., Any] | None = None,
        settings_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.session = session
        self.resource_service = ResourceService(session, actor)
        self._search = search or _ragflow_search
        self._settings_factory = settings_factory or _official_retrieval_settings

    async def _knowledge_base(self, resource_id: str, *, require_use: bool = False) -> Resource:
        resource = await self.resource_service.get_visible(resource_id)
        if require_use and not self.resource_service.actor.can(ResourceAction.USE):
            raise ResourcePermissionDenied(f"Permission denied: {ResourceAction.USE.value}")
        if resource.type != "knowledge_base":
            raise ResourceNotFound(f"KnowledgeBase {resource_id} not found")
        return resource

    async def _resolved_profile(self, revision: KnowledgeRevision, profile_id: str) -> dict[str, object]:
        """Resolve either the revision-frozen or current configured profile."""

        kb_row = await self.session.get(KnowledgeBase, revision.knowledge_base_id)
        if profile_id == "configured":
            return dict(kb_row.retrieval_profile_json or {}) if kb_row and isinstance(kb_row.retrieval_profile_json, dict) else {}

        profiles = next(
            (entry.get("knowledge_profiles") for entry in revision.manifest_json or [] if isinstance(entry, dict) and isinstance(entry.get("knowledge_profiles"), dict)),
            None,
        )
        if profiles:
            retrieval = profiles.get("retrieval") if isinstance(profiles, dict) else None
            return dict(retrieval) if isinstance(retrieval, dict) else {}
        if kb_row is not None and isinstance(kb_row.retrieval_profile_json, dict):
            return dict(kb_row.retrieval_profile_json)
        return {}

    async def _retrievable_revision(self, resource_id: str, revision_id: str) -> KnowledgeRevision:
        revision = await self.session.get(KnowledgeRevision, revision_id)
        if revision is None or revision.knowledge_base_id != resource_id:
            raise ResourceNotFound(f"Knowledge revision {revision_id} not found")
        if revision.status not in RETRIEVABLE_REVISION_STATUSES:
            raise ResourceConflict(f"Revision {revision_id} is not retrievable (status={revision.status})")
        if revision.integrity_status in UNUSABLE_INTEGRITY:
            raise ResourceConflict(f"Revision {revision_id} failed reconciliation and is not retrievable")
        if not revision.provider_dataset_id:
            raise ResourceConflict(f"Revision {revision_id} has no published dataset")
        return revision

    @staticmethod
    def _revision_metadata(revision: KnowledgeRevision) -> dict[str, object]:
        manifest_by_id = {str(entry.get("document_id")): entry for entry in revision.manifest_json or [] if isinstance(entry, dict)}
        documents = {
            str(provider_document_id): {
                "logical_document_id": logical_document_id,
                "display_name": manifest_by_id.get(logical_document_id, {}).get("filename"),
                "content_hash": manifest_by_id.get(logical_document_id, {}).get("content_hash"),
            }
            for logical_document_id, provider_document_id in (revision.provider_doc_map_json or {}).items()
        }
        return {"documents": documents}

    @staticmethod
    def revision_metadata(revision: KnowledgeRevision) -> dict[str, object]:
        """Return caller-safe metadata for projecting retrieval evidence."""
        return KnowledgeRetrievalTestService._revision_metadata(revision)

    @staticmethod
    def _applied_parameters(settings: Any, profile: dict[str, object], top_k: int) -> dict[str, Any]:
        unsupported = set(profile) - _SUPPORTED_PROFILE_KEYS
        if unsupported:
            raise KnowledgeRetrievalTestValidationError(f"unsupported retrieval profile parameters: {', '.join(sorted(unsupported))}")

        def profile_or_setting(name: str) -> Any:
            return profile[name] if name in profile else getattr(settings, name)

        return {
            "page_size": top_k,
            "similarity_threshold": profile_or_setting("similarity_threshold"),
            "vector_similarity_weight": profile_or_setting("vector_similarity_weight"),
            "top_k": profile_or_setting("top_k"),
            "timeout": settings.timeout,
        }

    @staticmethod
    def applied_parameters(settings: Any, profile: dict[str, object], top_k: int) -> dict[str, Any]:
        """Build the official search parameters for a frozen request."""
        return KnowledgeRetrievalTestService._applied_parameters(settings, profile, top_k)

    async def execute(
        self,
        resource_id: str,
        revision_id: str,
        *,
        query: str,
        top_k: int | None = None,
        profile_id: str = "frozen",
    ) -> dict[str, object]:
        """Execute and archive one bounded retrieval probe."""
        await self._knowledge_base(resource_id, require_use=True)
        revision = await self._retrievable_revision(resource_id, revision_id)
        if revision.status == "ready":
            resource = await self._knowledge_base(resource_id)
            if not can_manage_knowledge_revision(resource, self.resource_service.actor):
                raise ResourceNotFound(f"Retrieval revision {revision_id} not found")
            self.resource_service.assert_modify(resource)
        if profile_id not in SUPPORTED_PROFILE_IDS:
            raise KnowledgeRetrievalTestValidationError("unsupported retrieval profile")
        normalized_query = (query or "").strip()
        if not normalized_query:
            raise KnowledgeRetrievalTestValidationError("query must not be empty")
        if len(normalized_query) > MAX_TEST_QUERY_CHARS:
            raise KnowledgeRetrievalTestValidationError(f"query must be at most {MAX_TEST_QUERY_CHARS} characters")
        requested_top_k = DEFAULT_TEST_TOP_K if top_k is None else top_k
        if not isinstance(requested_top_k, int) or isinstance(requested_top_k, bool) or not 1 <= requested_top_k <= MAX_TEST_TOP_K:
            raise KnowledgeRetrievalTestValidationError(f"top_k must be between 1 and {MAX_TEST_TOP_K}")

        try:
            settings = await _maybe_await(self._settings_factory())
        except ImportError as exc:
            raise RetrievalTestUnavailable("knowledge retrieval is not available in this deployment") from exc
        if settings is None:
            raise RetrievalTestUnavailable("knowledge retrieval is not configured in this deployment")
        profile = await self._resolved_profile(revision, profile_id)
        applied = self._applied_parameters(settings, profile, requested_top_k)

        document_ids = [str(provider_document_id) for provider_document_id in (revision.provider_doc_map_json or {}).values()]
        started = time.monotonic()
        error_code: str | None = None
        try:
            result = await asyncio.wait_for(
                _maybe_await(self._search(normalized_query, settings=settings, dataset_id=revision.provider_dataset_id, document_ids=document_ids, applied=applied)),
                timeout=float(settings.timeout),
            )
        except TimeoutError as exc:
            result = {"chunks": []}
            error_code = _provider_error_code(exc)
        except Exception as exc:
            result = {"chunks": []}
            error_code = _provider_error_code(exc)
        duration_ms = int((time.monotonic() - started) * 1000)

        chunks = result.get("chunks") if isinstance(result, dict) and isinstance(result.get("chunks"), list) else []
        # Projection skips non-dict chunks, so pre-filter to keep the raw
        # chunk index aligned 1:1 with the projected items for rerank scores.
        raw_chunks = [chunk for chunk in chunks if isinstance(chunk, dict)]
        items = [] if error_code else project_retrieval_items({"chunks": raw_chunks}, self._revision_metadata(revision))[:requested_top_k]
        for rank, item in enumerate(items, start=1):
            item["rank"] = rank
            item["rerank_score"] = _rerank_score(raw_chunks[rank - 1])
        result_status = "provider_error" if error_code else ("empty_hit" if not items else "success")
        truncated = not error_code and len(raw_chunks) > len(items)

        record = KnowledgeRetrievalTest(
            id=str(uuid.uuid4()),
            knowledge_base_id=resource_id,
            revision_id=revision.id,
            revision_no=revision.revision_no,
            manifest_hash=revision.manifest_hash,
            query=normalized_query,
            requested_top_k=requested_top_k,
            retrieval_profile_json=profile,
            applied_parameters_json={key: applied[key] for key in _APPLIED_PARAMETER_KEYS},
            result_status=result_status,
            error_code=error_code,
            results_json=items,
            returned_count=len(items),
            truncated=truncated,
            duration_ms=duration_ms,
            created_by=self.resource_service.actor.user_id,
        )
        self.session.add(record)
        await self.session.flush()
        return _test_payload(record, include_items=True)

    async def list_tests(self, resource_id: str, *, offset: int = 0, limit: int = 20) -> dict[str, object]:
        """List archived retrieval probes visible to the current actor."""
        resource = await self._knowledge_base(resource_id)
        if limit < 1 or limit > MAX_TEST_PAGE_SIZE or offset < 0:
            raise KnowledgeRetrievalTestValidationError("pagination is out of bounds")
        query = select(KnowledgeRetrievalTest).where(KnowledgeRetrievalTest.knowledge_base_id == resource_id).order_by(KnowledgeRetrievalTest.created_at.desc(), KnowledgeRetrievalTest.id.desc())
        can_modify = can_manage_knowledge_revision(resource, self.resource_service.actor)
        if not can_modify:
            query = query.join(KnowledgeRevision, KnowledgeRevision.id == KnowledgeRetrievalTest.revision_id).where(KnowledgeRevision.status.in_(("published", "superseded")))
        total = await self.session.scalar(select(func.count()).select_from(query.subquery()))
        rows = await self.session.execute(query.offset(offset).limit(limit))
        return {"items": [_test_payload(record, include_items=False) for record in rows.scalars()], "total": int(total or 0), "offset": offset, "limit": limit}

    async def get_test(self, resource_id: str, test_id: str) -> dict[str, object]:
        """Load one archived retrieval probe after rechecking visibility."""
        resource = await self._knowledge_base(resource_id)
        record = await self.session.get(KnowledgeRetrievalTest, test_id)
        if record is None or record.knowledge_base_id != resource_id:
            raise ResourceNotFound(f"Retrieval test {test_id} not found")
        revision = await self.session.get(KnowledgeRevision, record.revision_id)
        if revision is not None and revision.status == "ready" and not can_manage_knowledge_revision(resource, self.resource_service.actor):
            raise ResourceNotFound(f"Retrieval test {test_id} not found")
        if revision is not None and revision.status == "ready":
            self.resource_service.assert_modify(resource)
        return _test_payload(record, include_items=True)


def _rerank_score(chunk: object) -> float | None:
    """Surface a provider rerank score when one exists; never synthesize one."""

    if not isinstance(chunk, dict):
        return None
    for key in ("rerank_similarity", "rerank_score"):
        value = chunk.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def _test_payload(record: KnowledgeRetrievalTest, *, include_items: bool) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": record.id,
        "resource_id": record.knowledge_base_id,
        "revision_id": record.revision_id,
        "revision_no": record.revision_no,
        "manifest_hash": record.manifest_hash,
        "query": record.query,
        "requested_top_k": record.requested_top_k,
        "retrieval_profile": dict(record.retrieval_profile_json or {}),
        "result_status": record.result_status,
        "error_code": record.error_code,
        "returned_count": record.returned_count,
        "truncated": record.truncated,
        "duration_ms": record.duration_ms,
        "created_by": record.created_by,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }
    if include_items:
        payload["items"] = [dict(item) for item in record.results_json or []]
        payload["applied_parameters"] = dict(record.applied_parameters_json or {})
    return payload
