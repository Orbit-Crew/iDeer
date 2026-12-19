"""Visibility applications API routes — HTTP compatibility adapter.

The :class:`~app.agentplatform.resources.service.ResourceService` owns the
entire ``VisibilityApplication`` lifecycle (submit, review, withdraw, list);
this module only maps HTTP requests onto those service calls, translates
domain errors onto the historical status-code contract, and keeps the audit
trail.  The legacy ``ResourceMetadata`` dual-write is gone per the canonical-only
ADR (docs/decisions/2026-08-14-resource-governance-v2.md): every application
now targets a canonical resource and approval mutates that resource through the
service.

Endpoints:
  POST   /api/visibility-applications          — submit a new application
  PUT    /api/visibility-applications/{id}      — approve or reject (optimistic lock)
  PUT    /api/visibility-applications/{id}/withdraw — withdraw own pending application
  GET    /api/visibility-applications           — list applications (admin view)
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError

from app.agentplatform.rbac_models import ResourceVisibility, UserModel, UserRole
from app.agentplatform.resource_service import (
    ResourceConflict,
    ResourceNotFound,
    ResourcePermissionDenied,
    ResourceService,
    VisibilityClosureError,
)
from app.agentplatform.resources.actors import actor_from_user
from app.agentplatform.visibility_models import VisibilityApplication, VisibilityApplicationStatus
from app.gateway.audit import record_visibility_review_audit, record_visibility_withdrawal_audit
from app.gateway.authz import get_current_rbac_user, require_role
from deerflow.persistence.engine import get_session_factory

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/visibility-applications", tags=["visibility-applications"])


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------


class CreateApplicationRequest(BaseModel):
    # resource_type is accepted for schema compatibility only: the canonical
    # lifecycle resolves the target resource by its canonical id, so the field
    # no longer participates in lookup (tool-typed requests fail with 404
    # because tools are not canonical resources).
    resource_type: str = Field(..., pattern="^(tool|skill|workflow|agent)$")
    resource_id: str
    target_visibility: ResourceVisibility
    reason: str = ""


class ReviewApplicationRequest(BaseModel):
    action: str = Field(..., pattern="^(approved|rejected)$")
    comment: str = ""
    version: int


class ApplicationResponse(BaseModel):
    id: str
    resource_type: str
    resource_id: str
    # Canonical binding marker: null identifies a legacy (pre-governance)
    # row that stays visible/withdrawable for cleanup but is not reviewable.
    canonical_resource_id: str | None = None
    applicant_id: str
    current_visibility: str
    target_visibility: str
    department_id: str | None = None
    reason: str
    status: str
    submitted_at: str | None = None
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    review_comment: str | None = None
    version: int


class ApplicationsResponse(BaseModel):
    applications: list[ApplicationResponse]
    total: int
    page: int
    page_size: int


class WithdrawRequest(BaseModel):
    version: int = Field(..., description="Current version for optimistic locking")


def _to_response(app: VisibilityApplication) -> ApplicationResponse:
    return ApplicationResponse(
        id=app.id,
        resource_type=app.resource_type,
        resource_id=app.resource_id,
        canonical_resource_id=app.canonical_resource_id,
        applicant_id=app.applicant_id,
        current_visibility=app.current_visibility,
        target_visibility=app.target_visibility,
        department_id=app.department_id,
        reason=app.reason,
        status=app.status,
        submitted_at=str(app.submitted_at) if app.submitted_at else None,
        reviewed_by=app.reviewed_by,
        reviewed_at=str(app.reviewed_at) if app.reviewed_at else None,
        review_comment=app.review_comment,
        version=app.version,
    )


def _closure_detail(exc: VisibilityClosureError) -> dict:
    return {
        "code": "visibility_closure_violation",
        "message": str(exc),
        "violations": exc.violations,
    }


# ---------------------------------------------------------------------------
# POST /api/visibility-applications — submit application
# ---------------------------------------------------------------------------


@router.post("", response_model=ApplicationResponse, status_code=201)
async def create_application(
    request: CreateApplicationRequest,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> ApplicationResponse:
    sf = get_session_factory()
    if sf is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    try:
        async with sf() as session:
            application = await ResourceService(
                session,
                actor_from_user(current_user),
            ).request_visibility(
                request.resource_id,
                target_visibility=request.target_visibility.value,
                scope_department_id=str(current_user.department_id) if current_user.department_id is not None else None,
                reason=request.reason,
            )
            await session.commit()
            await session.refresh(application)
            return _to_response(application)
    except HTTPException:
        raise
    except ResourceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ResourcePermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except VisibilityClosureError as exc:
        raise HTTPException(status_code=409, detail=_closure_detail(exc)) from exc
    except ResourceConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except IntegrityError as e:
        orig_msg = str(getattr(e, "orig", e)).lower()
        if "unique constraint" in orig_msg:
            raise HTTPException(
                status_code=409,
                detail="A pending application already exists for this resource",
            )
        if "foreign key" in orig_msg:
            logger.warning("FK violation creating visibility application: %s", orig_msg)
            raise HTTPException(
                status_code=400,
                detail="Referenced record not found. Please check the resource data.",
            )
        if "not null constraint" in orig_msg:
            logger.error("NOT NULL constraint creating visibility application: %s", orig_msg)
            raise HTTPException(
                status_code=400,
                detail="A required field is missing. Please try again or contact support.",
            )
        logger.error("Unexpected IntegrityError creating visibility application: %s", orig_msg)
        raise HTTPException(
            status_code=400,
            detail="A data constraint was violated. Please try again or contact support.",
        )
    except Exception as e:
        logger.error("Failed to create visibility application: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


# ---------------------------------------------------------------------------
# PUT /api/visibility-applications/{id}/withdraw — withdraw own application
# ---------------------------------------------------------------------------


@router.put("/{application_id}/withdraw")
async def withdraw_application(
    application_id: str,
    body: WithdrawRequest,
    http_request: Request,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> dict:
    sf = get_session_factory()
    if sf is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    try:
        async with sf() as session:
            withdrawn = await ResourceService(
                session,
                actor_from_user(current_user),
            ).withdraw_visibility_application(
                application_id,
                expected_version=body.version,
            )
            await session.commit()
            await record_visibility_withdrawal_audit(
                withdrawn,
                actor_id=str(current_user.id),
                ip_address=http_request.client.host if http_request.client else None,
            )
            return {"success": True}
    except HTTPException:
        raise
    except ResourceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ResourcePermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResourceConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as e:
        logger.error("Failed to withdraw visibility application %s: %s", application_id, e, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


# ---------------------------------------------------------------------------
# PUT /api/visibility-applications/{id} — approve or reject (optimistic lock)
# ---------------------------------------------------------------------------


@router.put("/{application_id}", response_model=ApplicationResponse)
@require_role(UserRole.SUPER_ADMIN, UserRole.DEPARTMENT_ADMIN)
async def review_application(
    application_id: str,
    request: ReviewApplicationRequest,
    http_request: Request,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> ApplicationResponse:
    sf = get_session_factory()
    if sf is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    try:
        async with sf() as session:
            reviewed = await ResourceService(
                session,
                actor_from_user(current_user),
            ).review_visibility_application(
                application_id,
                approve=request.action == VisibilityApplicationStatus.APPROVED.value,
                comment=request.comment,
                expected_version=request.version,
            )
            await session.commit()
            await session.refresh(reviewed)
            await record_visibility_review_audit(
                reviewed,
                actor_id=str(current_user.id),
                ip_address=http_request.client.host if http_request.client else None,
            )
            return _to_response(reviewed)
    except HTTPException:
        raise
    except ResourceNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ResourcePermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except VisibilityClosureError as exc:
        raise HTTPException(status_code=409, detail=_closure_detail(exc)) from exc
    except ResourceConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as e:
        logger.error("Failed to review visibility application %s: %s", application_id, e, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")


# ---------------------------------------------------------------------------
# GET /api/visibility-applications — list applications (admin view)
# ---------------------------------------------------------------------------


@router.get("", response_model=ApplicationsResponse)
@require_role(UserRole.SUPER_ADMIN, UserRole.DEPARTMENT_ADMIN)
async def list_applications(
    status: str | None = None,
    resource_type: str | None = None,
    target_visibility: ResourceVisibility | None = None,
    applicant_id: str | None = None,
    page: int = 1,
    page_size: int = 20,
    current_user: UserModel = Depends(get_current_rbac_user),
) -> ApplicationsResponse:
    sf = get_session_factory()
    if sf is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    try:
        include_all = status == "all"
        async with sf() as session:
            page_result = await ResourceService(
                session,
                actor_from_user(current_user),
            ).list_visibility_applications(
                status=None if include_all else status,
                include_all_statuses=include_all,
                resource_type=resource_type,
                target_visibility=target_visibility.value if target_visibility is not None else None,
                applicant_id=applicant_id,
                # The compatibility view still surfaces legacy (pre-canonical)
                # rows for cleanup; review of those rows fails closed in the
                # service.
                canonical_only=False,
                offset=(page - 1) * page_size,
                limit=page_size,
                order="desc",
            )
            return ApplicationsResponse(
                applications=[_to_response(app) for app in page_result.items],
                total=page_result.total,
                page=page,
                page_size=page_size,
            )
    except HTTPException:
        raise
    except ResourcePermissionDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as e:
        logger.error("Failed to list visibility applications: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail="Internal server error")
