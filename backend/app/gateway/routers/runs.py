"""Stateless runs endpoints -- stream and wait without a pre-existing thread.

These endpoints auto-create a temporary thread when no ``thread_id`` is
supplied in the request body.  When a ``thread_id`` **is** provided, it
is reused so that conversation history is preserved across calls.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from app.agentplatform.resource_models import Resource
from app.gateway.authz import (
    check_resource_access,
    get_optional_rbac_user,
    require_permission,
)
from app.gateway.deps import (
    get_feedback_repo,
    get_run_event_store,
    get_run_manager,
    get_run_store,
    get_stream_bridge,
)
from app.gateway.pagination import trim_run_message_page
from app.gateway.run_models import RunCreateRequest
from app.gateway.services import (
    abuild_checkpoint_state_accessor,
    serialize_wait_run_status,
    sse_consumer,
    start_run,
    wait_for_run_completion,
)
from app.gateway.sse_headers import sse_response_headers
from deerflow.runtime import RunStatus, serialize_channel_values_for_api
from deerflow.utils.thread_id import resolve_thread_id

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/runs", tags=["runs"])


def _restricted_receipt(receipt: dict) -> dict:
    """Return a generic denial without exposing the resource identity."""
    return {
        "receipt_id": receipt.get("receipt_id"),
        "receipt_kind": "retrieval",
        "result_status": "access_restricted",
        "returned_count": 0,
        "truncated": False,
        "items": [],
    }


async def _readable_knowledge_base_ids(current_user, knowledge_base_ids: set[str]) -> set[str] | None:
    """Resolve current read access without contacting a knowledge provider.

    ``None`` means that the request has no RBAC user (auth-disabled/test mode),
    so the legacy endpoint behavior should be retained.
    """
    if current_user is None:
        return None
    from deerflow.persistence.engine import get_session_factory

    if not knowledge_base_ids:
        return set()
    session_factory = get_session_factory()
    if session_factory is None:
        return set()
    try:
        async with session_factory() as session:
            resources = (
                await session.execute(
                    select(Resource).where(
                        Resource.id.in_(knowledge_base_ids),
                        Resource.type == "knowledge_base",
                        Resource.lifecycle_status == "active",
                    )
                )
            ).scalars()
            return {
                resource.id
                for resource in resources
                if check_resource_access(
                    current_user,
                    resource.owner_id,
                    resource.scope_department_id,
                    resource.visibility,
                )
            }
    except Exception:
        logger.exception("Failed to authorize historical retrieval evidence")
        return set()


async def _authorize_receipts(receipts: list[dict], current_user) -> list[dict]:
    """Apply current KB visibility while retaining only frozen receipt fields."""
    if current_user is None:
        return receipts
    knowledge_base_ids = {str(receipt["knowledge_base_id"]) for receipt in receipts if receipt.get("knowledge_base_id")}
    readable_ids = await _readable_knowledge_base_ids(current_user, knowledge_base_ids)
    if readable_ids is None:
        return receipts
    return [receipt if str(receipt.get("knowledge_base_id")) in readable_ids else _restricted_receipt(receipt) for receipt in receipts]


def _resolve_thread_id(body: RunCreateRequest) -> str:
    """Return the thread_id from the request body, or generate a new one."""
    configurable = (body.config or {}).get("configurable")
    thread_id = configurable.get("thread_id") if isinstance(configurable, Mapping) else None
    return resolve_thread_id(str(thread_id) if thread_id else None)


def _has_requested_thread(body: RunCreateRequest) -> bool:
    configurable = (body.config or {}).get("configurable")
    return isinstance(configurable, Mapping) and bool(configurable.get("thread_id"))


@router.post("/stream")
@require_permission("runs", "create")
async def stateless_stream(body: RunCreateRequest, request: Request) -> StreamingResponse:
    """Create a run and stream events via SSE.

    If ``config.configurable.thread_id`` is provided, the run is created
    on the given thread so that conversation history is preserved.
    Otherwise a new temporary thread is created.
    """
    thread_id = _resolve_thread_id(body)
    bridge = get_stream_bridge(request)
    run_mgr = get_run_manager(request)
    record = await start_run(body, thread_id, request, require_existing_thread=_has_requested_thread(body))

    return StreamingResponse(
        sse_consumer(bridge, record, request, run_mgr),
        media_type="text/event-stream",
        headers=sse_response_headers(content_location=f"/api/threads/{thread_id}/runs/{record.run_id}"),
    )


@router.post("/wait", response_model=dict)
@require_permission("runs", "create")
async def stateless_wait(body: RunCreateRequest, request: Request) -> dict:
    """Create a run and block until completion.

    If ``config.configurable.thread_id`` is provided, the run is created
    on the given thread so that conversation history is preserved.
    Otherwise a new temporary thread is created.
    """
    thread_id = _resolve_thread_id(body)
    bridge = get_stream_bridge(request)
    run_mgr = get_run_manager(request)
    record = await start_run(body, thread_id, request, require_existing_thread=_has_requested_thread(body))

    completed = True
    if record.task is not None:
        completed = await wait_for_run_completion(bridge, record, request, run_mgr)

    if completed and record.status == RunStatus.error:
        return serialize_wait_run_status(record)

    if completed:
        try:
            accessor, config = await abuild_checkpoint_state_accessor(
                request,
                thread_id=thread_id,
                assistant_id=body.assistant_id,
            )
            snapshot = await accessor.aget(config)
            snapshot_config = snapshot.config or {}
            if snapshot_config.get("configurable", {}).get("checkpoint_id"):
                return serialize_channel_values_for_api(snapshot.values)
        except Exception:
            logger.exception("Failed to fetch final state for run %s", record.run_id)

    return {"status": record.status.value, "error": record.error}


# ---------------------------------------------------------------------------
# Run-scoped read endpoints
# ---------------------------------------------------------------------------


async def _resolve_run(run_id: str, request: Request) -> dict:
    """Fetch run by run_id with user ownership check. Raises 404 if not found."""
    run_store = get_run_store(request)
    record = await run_store.get(run_id)  # user_id=AUTO filters by contextvar
    if record is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    return record


@router.get("/{run_id}/messages")
@require_permission("runs", "read")
async def run_messages(
    run_id: str,
    request: Request,
    limit: int = Query(default=50, le=200, ge=1),
    before_seq: int | None = Query(default=None, ge=1),
    after_seq: int | None = Query(default=None, ge=1),
) -> dict:
    """Return paginated messages for a run (cursor-based).

    Pagination:
    - after_seq: messages with seq > after_seq (forward)
    - before_seq: messages with seq < before_seq (backward)
    - neither: latest messages

    Response: { data: [...], has_more: bool }
    """
    run = await _resolve_run(run_id, request)
    event_store = get_run_event_store(request)
    rows = await event_store.list_messages_by_run(
        run["thread_id"],
        run_id,
        limit=limit + 1,
        before_seq=before_seq,
        after_seq=after_seq,
    )
    data, has_more = trim_run_message_page(rows, limit=limit, after_seq=after_seq)
    return {"data": data, "has_more": has_more}


@router.get("/{run_id}/evidence")
@require_permission("runs", "read")
async def run_evidence(
    run_id: str,
    request: Request,
    receipt_id: str | None = Query(default=None, max_length=64),
    evidence_id: str | None = Query(default=None, max_length=128),
    current_user=Depends(get_optional_rbac_user),
) -> dict:
    """Return archived, caller-safe retrieval evidence for an owned Run."""
    run = await _resolve_run(run_id, request)
    metadata = run.get("metadata") if isinstance(run.get("metadata"), dict) else {}
    evidence = metadata.get("run_evidence") if isinstance(metadata.get("run_evidence"), dict) else {}
    receipts = evidence.get("retrieval_receipts") if isinstance(evidence.get("retrieval_receipts"), list) else []
    receipts = [item for item in receipts if isinstance(item, dict) and item.get("receipt_kind") == "retrieval"]
    knowledge_scope = evidence.get("knowledge_scope") if isinstance(evidence.get("knowledge_scope"), dict) else {}
    bindings = knowledge_scope.get("bindings") if isinstance(knowledge_scope.get("bindings"), dict) else None
    if bindings is not None:
        receipts = [item for item in receipts if item.get("logical_knowledge_base") in bindings]
    # Direct callers in the embedded test/runtime path may invoke the wrapped
    # function without FastAPI resolving Query defaults.
    if not isinstance(evidence_id, str):
        evidence_id = None
    if receipt_id is not None:
        receipts = [item for item in receipts if item.get("receipt_id") == receipt_id]
    if evidence_id is not None:
        receipts = [item for item in receipts if any(isinstance(candidate, dict) and candidate.get("evidence_id") == evidence_id for candidate in item.get("items", []))]
    receipts = await _authorize_receipts(receipts, current_user)
    has_more = len(receipts) > 50
    return {
        "run_id": run_id,
        "thread_id": run["thread_id"],
        "receipts": receipts[:50],
        "has_more": has_more,
    }


@router.get("/{run_id}/feedback")
@require_permission("runs", "read")
async def run_feedback(run_id: str, request: Request) -> list[dict]:
    """Return all feedback for a run."""
    run = await _resolve_run(run_id, request)
    feedback_repo = get_feedback_repo(request)
    return await feedback_repo.list_by_run(run["thread_id"], run_id)
