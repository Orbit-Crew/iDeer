"""HTTP-side companion of the knowledge seam.

The knowledge domain raises domain errors; this module owns the one
domain-error to HTTP-status mapping shared by the ``/api/resources`` routers,
the session-factory resolution both routers need, and the FastAPI dependency
that produces the gateway's :class:`KnowledgeFacade`. Routes stay free of
error-translation copies and never import each other's private helpers.
"""

from __future__ import annotations

from functools import wraps

from fastapi import HTTPException

from app.agentplatform.knowledge.evaluation import KnowledgeEvaluationValidationError
from app.agentplatform.knowledge.facade import KnowledgeFacade
from app.agentplatform.knowledge.provider import KnowledgeProviderUnavailable
from app.agentplatform.knowledge.retrieval_test import (
    KnowledgeRetrievalTestValidationError,
    RetrievalTestStorageUnavailable,
    RetrievalTestUnavailable,
)
from app.agentplatform.resource_runtime import PublishedResourceReadError, ResourceRuntimeError, StorageConflict, StorageValidationError
from app.agentplatform.resource_service import (
    ResourceApprovalRequired,
    ResourceConflict,
    ResourceNotFound,
    ResourcePermissionDenied,
    VisibilityClosureError,
)
from app.agentplatform.workflow_runtime import WorkflowRunError
from app.device_control.broker import get_device_broker
from app.gateway.audit import record_audit
from deerflow.persistence.engine import get_session_factory


def persistence_factory():
    """Resolve the gateway session factory; persistence absence is a 503."""
    session_factory = get_session_factory()
    if session_factory is None:
        raise HTTPException(503, "Resource persistence is unavailable")
    return session_factory


def knowledge_facade() -> KnowledgeFacade:
    """Wire the knowledge-domain seam with this gateway's session factory,
    audit sink, and the real device broker.

    #169: without a ``graph_broker_factory`` the graph/wiki/ask material
    source raised ``GRAPH_DEVICE_UNAVAILABLE`` for every locally imported
    revision even when its device was online — the production factory now
    hands over the same ``DeviceBroker`` the device socket registers with,
    so an authorized local revision reaches its importing device through
    ``local.knowledge.material`` instead of failing before dispatch.
    """
    return KnowledgeFacade(persistence_factory(), audit=record_audit, graph_broker_factory=get_device_broker)


def translate_resource_errors(handler):
    """The single knowledge/resource domain-error to HTTP-status mapping."""

    @wraps(handler)
    async def wrapped(*args, **kwargs):
        try:
            return await handler(*args, **kwargs)
        except ResourceNotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except ResourcePermissionDenied as exc:
            raise HTTPException(403, str(exc)) from exc
        except VisibilityClosureError as exc:
            raise HTTPException(
                409,
                detail={
                    "code": "visibility_closure_violation",
                    "message": str(exc),
                    "violations": exc.violations,
                },
            ) from exc
        except (ResourceConflict, ResourceApprovalRequired, StorageConflict) as exc:
            raise HTTPException(409, str(exc)) from exc
        except PublishedResourceReadError as exc:
            # A read of an already-stored published resource that fails or
            # validates as corrupt is a server-side storage problem, not a
            # client content mistake; keep it out of the 400 mapping above.
            # The subclass must be matched before ResourceRuntimeError.
            raise HTTPException(500, str(exc)) from exc
        except ResourceRuntimeError as exc:
            # Deterministic rejections of invalid resource content (a
            # malformed agent config, credential fields, a suspended or
            # tampered runtime state) are client-visible 400s, not opaque 500s.
            raise HTTPException(400, str(exc)) from exc
        except KnowledgeProviderUnavailable as exc:
            # Environment readiness, not a client mistake: align with the admin
            # reconciliation endpoint's 503 semantics.
            raise HTTPException(503, str(exc)) from exc
        except RetrievalTestUnavailable as exc:
            raise HTTPException(status_code=503, detail={"code": "retrieval_test_unavailable", "message": str(exc)}) from exc
        except RetrievalTestStorageUnavailable as exc:
            raise HTTPException(status_code=503, detail={"code": "retrieval_test_storage_unavailable", "message": str(exc)}) from exc
        except KnowledgeRetrievalTestValidationError as exc:
            raise HTTPException(status_code=422, detail={"code": "invalid_retrieval_test", "message": str(exc)}) from exc
        except KnowledgeEvaluationValidationError as exc:
            raise HTTPException(status_code=422, detail={"code": "invalid_evaluation", "message": str(exc)}) from exc
        except WorkflowRunError as exc:
            raise HTTPException(400, detail=exc.api_detail()) from exc
        except (StorageValidationError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc

    return wrapped
